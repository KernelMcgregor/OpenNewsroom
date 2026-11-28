"""Load and validate a beat pack: the folder that teaches the newsroom one topic (spec: Beat
packs). Every problem is collected and reported together, each with its file and field."""

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from jsonschema import Draft202012Validator
from pydantic import BaseModel, ValidationError

from newsroom_agents.desk import STORY_TYPES as DESK_TYPES
from newsroom_core.cron import Cron, CronError
from newsroom_core.safeyaml import safe_load
from newsroom_memory.entities import EntityIndex, collisions
from newsroom_schema import load_schema
from newsroom_schema.beat import Beat
from newsroom_schema.entities import Entities, Entity
from newsroom_schema.sources import Sources


class BeatPackError(ValueError):
    def __init__(self, problems: list[str]) -> None:
        self.problems = problems
        super().__init__("\n".join(problems))


@dataclass(frozen=True)
class BeatPack:
    root: Path
    beat: Beat
    sources: Sources
    entities: list[Entity]
    style: str
    index: EntityIndex
    templates: dict[str, str] = field(default_factory=dict)  # story_types/<type>.md
    news: str = ""  # news.md: what counts as news on this beat, for the desk (ADR 0026)


def find_pack(name: str, search: tuple[Path, ...]) -> Path | None:
    """A beat pack's folder. A bare name is only looked up in the beats folders, so a stray
    local folder can't shadow a real pack. Anything with a path separator is a path."""
    is_path = os.sep in name or "/" in name or name in (".", "..")
    candidates = [Path(name)] if is_path else [d / name for d in search]
    return next((c for c in candidates if (c / "beat.yaml").is_file()), None)


def load_beat(root: Path) -> BeatPack:
    if not (root / "beat.yaml").is_file():
        raise BeatPackError([f"{root}: no beat.yaml"])
    root = root.resolve()  # so Path(".") has a name, and containment checks are exact
    problems: list[str] = []
    raw = _read_yaml(root / "beat.yaml", "beat.yaml", problems)
    beat = _validate("beat.yaml", "beat", Beat, raw, problems)
    if beat is not None and beat.beat != root.name:
        problems.append(f"beat.yaml: beat: {beat.beat!r} must match the folder name {root.name!r}")
    if beat is not None:
        try:
            Cron.parse(beat.schedule)
        except CronError as exc:
            problems.append(f"beat.yaml: schedule: {exc}")

    def ref(field: str, default: str) -> Path | None:
        value = raw.get(field, default) if isinstance(raw, dict) else default
        if not isinstance(value, str):
            return None  # the schema check has already reported it
        return _pack_path(root, value, f"beat.yaml: {field}", problems, must_exist=True)

    sources_path, entities_path, style_path = (
        ref("sources", "sources.yaml"),
        ref("entities", "entities.yaml"),
        ref("style", "style.md"),
    )
    if beat is not None and beat.data_connector is not None:
        label = "beat.yaml: data_connector.dir"
        folder = _pack_path(root, beat.data_connector.dir, label, problems)
        if folder is not None and not folder.is_dir():
            problems.append(f"{label}: {beat.data_connector.dir} is not a folder")

    sources = None
    if sources_path is not None:
        name = sources_path.relative_to(root).as_posix()
        data = _read_yaml(sources_path, name, problems)
        sources = _validate(name, "sources", Sources, data, problems)
        for i, doc in enumerate(sources.document_sources or [] if sources else []):
            _pack_path(root, doc.path, f"{name}: document_sources.{i}.path", problems)
        if sources and sources.x_fixture:
            _pack_path(root, sources.x_fixture, f"{name}: x_fixture", problems, must_exist=True)

    entities: list[Entity] | None = None
    if entities_path is not None:
        name = entities_path.relative_to(root).as_posix()
        data = _read_yaml(entities_path, name, problems)
        model = _validate(name, "entities", Entities, data, problems)
        if model is not None:
            entities = model.root
            seen: set[str] = set()
            for entity in entities:
                if entity.id in seen:
                    problems.append(f"{name}: duplicate id {entity.id}")
                seen.add(entity.id)
            problems.extend(f"{name}: {p}" for p in collisions(entities))

    style = ""
    if style_path is not None:
        name = style_path.relative_to(root).as_posix()
        try:
            style = style_path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            problems.append(f"{name}: not valid UTF-8")
        else:
            if not style.strip():
                problems.append(f"{name}: is empty")

    templates = _templates(root, problems)
    news = _news(root, problems)
    if problems or beat is None or sources is None or entities is None:
        raise BeatPackError(problems)
    return BeatPack(root, beat, sources, entities, style, EntityIndex(entities), templates, news)


# The desk's types, and the brief the pipeline makes of single-source news (ADR 0021).
STORY_TYPES = (*DESK_TYPES, "brief")


def _news(root: Path, problems: list[str]) -> str:
    """news.md, optional: the beat's own idea of what counts as news (ADR 0026). Pack
    configuration, so the desk takes it as instructions, like the writer takes the house style."""
    path = root / "news.md"
    if not path.is_file():
        return ""
    try:
        text = path.read_text("utf-8").strip()
    except UnicodeDecodeError:
        problems.append("news.md: not valid UTF-8")
        return ""
    if not text:
        problems.append("news.md: is empty")
    return text


def _templates(root: Path, problems: list[str]) -> dict[str, str]:
    """story_types/<type>.md: how each story type is built (spec: Writing quality, item 2). Pack
    configuration, so the writer takes it as instructions, like the house style."""
    templates: dict[str, str] = {}
    folder = root / "story_types"
    if not folder.is_dir():
        return templates
    for path in sorted(folder.iterdir()):
        name = f"story_types/{path.name}"
        if path.name.startswith("."):
            continue
        if path.suffix != ".md" or path.stem not in STORY_TYPES or not path.is_file():
            problems.append(f"{name}: not a story type ({', '.join(STORY_TYPES)})")
            continue
        try:
            text = path.read_text("utf-8").strip()
        except UnicodeDecodeError:
            problems.append(f"{name}: not valid UTF-8")
            continue
        if not text:
            problems.append(f"{name}: is empty")
            continue
        templates[path.stem] = text
    return templates


def _read_yaml(path: Path, name: str, problems: list[str]) -> Any:
    try:
        data = safe_load(path.read_text(encoding="utf-8"))
    except (yaml.YAMLError, UnicodeDecodeError) as exc:
        problems.append(f"{name}: not valid YAML: {exc}")
        return None
    if data is None:
        problems.append(f"{name}: is empty")
    return data


def _validate[M: BaseModel](
    name: str, schema: str, model: type[M], data: Any, problems: list[str]
) -> M | None:
    if data is None:  # unreadable or empty; _read_yaml already reported it
        return None
    errors = sorted(
        Draft202012Validator(load_schema(schema)).iter_errors(data),
        key=lambda e: list(map(str, e.absolute_path)),
    )
    for e in errors:
        problems.append(f"{name}: {'.'.join(map(str, e.absolute_path)) or '<root>'}: {e.message}")
    if errors:
        return None
    try:
        return model.model_validate(data)
    except ValidationError as exc:
        problems.append(f"{name}: {exc}")
        return None


def _pack_path(
    root: Path, value: str, label: str, problems: list[str], must_exist: bool = False
) -> Path | None:
    try:
        path = (root / value).resolve()
        exists = path.is_file()
    except (OSError, ValueError):  # e.g. an embedded NUL
        problems.append(f"{label}: {value!r} is not a valid path")
        return None
    if not path.is_relative_to(root):
        problems.append(f"{label}: {value} is outside the pack")
        return None
    if must_exist and not exists:
        problems.append(f"{label}: {value} does not exist")
        return None
    return path
