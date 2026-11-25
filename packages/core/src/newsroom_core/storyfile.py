"""Story markdown files: YAML frontmatter validated against the story schema, then a body.

The file is the source of truth (spec: Output format). Loading checks the JSON Schema, the
generated model and cross-field rules; saving checks the same before anything touches disk.
The body is kept exactly as written. Saving does not enforce the publish gate: only the
verifier or a human approval may move a story to approved (CLAUDE.md hard rules).
"""

import os
import tempfile
from collections.abc import Hashable
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

import yaml
from jsonschema import Draft202012Validator
from pydantic import ValidationError

from newsroom_schema import Story, load_schema

DELIMITER = "---\n"


class StoryFileError(ValueError):
    """A story file is malformed or breaks the story schema."""


@dataclass(frozen=True)
class StoryFile:
    frontmatter: Story
    body: str


class _Loader(yaml.SafeLoader):
    """Safe YAML that keeps timestamps as strings and refuses aliases and duplicate keys."""

    def compose_node(self, parent: yaml.Node | None, index: Any) -> yaml.Node | None:
        if self.check_event(yaml.AliasEvent):
            mark = self.peek_event().start_mark  # type: ignore[no-untyped-call]
            raise yaml.composer.ComposerError(None, None, "aliases are not allowed", mark)
        return super().compose_node(parent, index)

    def construct_mapping(self, node: yaml.MappingNode, deep: bool = False) -> dict[Hashable, Any]:
        seen: set[Hashable] = set()
        for key_node, _ in node.value:
            key = self.construct_object(key_node, deep=deep)
            if isinstance(key, Hashable):
                if key in seen:
                    raise yaml.constructor.ConstructorError(
                        None, None, f"duplicate key {key!r}", key_node.start_mark
                    )
                seen.add(key)
        return super().construct_mapping(node, deep)


_Loader.yaml_implicit_resolvers = {
    first: [(tag, regexp) for tag, regexp in resolvers if tag != "tag:yaml.org,2002:timestamp"]
    for first, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
}


class _Dumper(yaml.SafeDumper):
    """Block-style YAML, list items indented under their key, double quotes when quoting."""

    def increase_indent(self, flow: bool = False, indentless: bool = False) -> None:
        super().increase_indent(flow, False)

    def ignore_aliases(self, data: Any) -> bool:
        return True

    def choose_scalar_style(self) -> str:
        style: str = super().choose_scalar_style()
        return '"' if style == "'" else style


def parse_story(text: str) -> StoryFile:
    """Parse and validate a story file's text."""
    if text.startswith("\ufeff"):
        raise StoryFileError("remove the byte-order mark at the start of the file")
    if not text.startswith(DELIMITER):
        raise StoryFileError("story file must start with '---' frontmatter")
    rest = text[len(DELIMITER) :]
    head, sep, body = rest.partition("\n" + DELIMITER)
    if not sep:
        if not rest.endswith("\n---"):
            raise StoryFileError("frontmatter is not closed with '---'")
        head, body = rest.removesuffix("\n---"), ""  # closing '---' at end of file
    try:
        data = yaml.load(head + "\n", Loader=_Loader)  # _Loader is a SafeLoader
    except yaml.YAMLError as exc:
        raise StoryFileError(f"frontmatter is not valid YAML: {exc}") from exc
    if not isinstance(data, dict):
        raise StoryFileError("frontmatter must be a YAML mapping")
    return StoryFile(frontmatter=_validate(data), body=body)


def render_story(story: StoryFile) -> str:
    """Render a story file's text in canonical form."""
    frontmatter = yaml.dump(
        _as_data(story.frontmatter),
        Dumper=_Dumper,
        sort_keys=False,
        allow_unicode=True,
        width=1_000_000,
    )
    return DELIMITER + frontmatter + DELIMITER + story.body


def load_story(path: Path) -> StoryFile:
    try:
        # Decode bytes directly: read_text() would rewrite \r\n and \r in the body.
        return parse_story(path.read_bytes().decode("utf-8"))
    except UnicodeDecodeError as exc:
        raise StoryFileError(f"{path}: not valid UTF-8: {exc}") from exc
    except StoryFileError as exc:
        raise StoryFileError(f"{path}: {exc}") from exc


def save_story(story: StoryFile, path: Path) -> None:
    """Validate, then write atomically. An invalid story leaves the disk untouched."""
    _validate(_as_data(story.frontmatter))
    text = render_story(story)
    path = path.resolve()  # write through a symlink to its target
    path.parent.mkdir(parents=True, exist_ok=True)
    # mkstemp creates 0600 files; keep an existing file's mode, else a normal 0644.
    mode = path.stat().st_mode & 0o777 if path.exists() else 0o644
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        os.chmod(tmp, mode)
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    _fsync_dir(path.parent)


def _fsync_dir(directory: Path) -> None:
    """Make the rename durable. Not possible on Windows, where it's skipped."""
    if not hasattr(os, "O_DIRECTORY"):
        return
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _as_data(story: Story) -> dict[str, Any]:
    return story.model_dump(mode="json", exclude_none=True)


@cache
def _validator() -> Draft202012Validator:
    return Draft202012Validator(load_schema("story"))


def _validate(data: dict[str, Any]) -> Story:
    errors = sorted(
        _validator().iter_errors(data),
        key=lambda e: list(map(str, e.absolute_path)),
    )
    if errors:
        raise StoryFileError(
            "; ".join(
                f"{'.'.join(map(str, e.absolute_path)) or '<root>'}: {e.message}" for e in errors
            )
        )
    try:
        story = Story.model_validate(data)
    except ValidationError as exc:
        raise StoryFileError(str(exc)) from exc
    listed = {source.id for source in story.sources}
    for i, claim in enumerate(story.claims):
        missing = [ref for ref in claim.via if ref.startswith("ev_") and ref not in listed]
        if missing:
            raise StoryFileError(
                f"claims.{i}.via: evidence {', '.join(missing)} is not listed in sources"
            )
    return story
