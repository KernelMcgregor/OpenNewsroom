"""Check a beat's configuration and build the pack the agents read (spec: Beat packs). A beat's
row is the source of truth (ADR 0034); a pack folder is how a beat is shared, imported and
exported. Both go through `build_pack`, so they're held to the same rules. Every problem is
collected and reported together, each with its file and field."""

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from jsonschema import Draft202012Validator
from pydantic import BaseModel, ValidationError

from newsroom_agents.desk import STORY_TYPES as DESK_TYPES
from newsroom_agents.style import style_section
from newsroom_core.cadence import CadenceError, QuietHours, zone
from newsroom_core.cron import Cron, CronError
from newsroom_core.safeyaml import safe_load
from newsroom_memory.entities import EntityIndex, collisions
from newsroom_schema import load_schema
from newsroom_schema.beat import Beat
from newsroom_schema.entities import Entities, Entity
from newsroom_schema.sources import Sources
from newsroom_schema.voice_fingerprint import VoiceFingerprint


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
    voice: VoiceFingerprint | None = None  # voice.json: a custom voice's fingerprint (ADR 0054)

    @property
    def editorial_line(self) -> str:
        """style.md's `## Editorial line`, for the desk (ADR 0040); "" if the beat states none."""
        return style_section(self.style, "Editorial line")


def find_pack(name: str, search: tuple[Path, ...]) -> Path | None:
    """A beat pack's folder. A bare name is only looked up in the beats folders, so a stray
    local folder can't shadow a real pack. Anything with a path separator is a path."""
    is_path = os.sep in name or "/" in name or name in (".", "..")
    candidates = [Path(name)] if is_path else [d / name for d in search]
    return next((c for c in candidates if (c / "beat.yaml").is_file()), None)


@dataclass(frozen=True)
class PackSource:
    """A beat's configuration before it's checked, in its pack files' shapes: what a folder holds
    and what a beat's row stores (ADR 0034). `build_pack` checks it the same way for both."""

    beat: Any  # beat.yaml
    sources: Any  # sources.yaml
    entities: Any  # entities.yaml
    style: str  # style.md
    news: str = ""  # news.md
    templates: dict[str, str] = field(default_factory=dict)  # story_types/<type>.md
    voice: Any = None  # voice.json, parsed; None when the beat has none


def load_beat(root: Path) -> BeatPack:
    """A pack folder, read and checked: every problem is reported together."""
    if not (root / "beat.yaml").is_file():
        raise BeatPackError([f"{root}: no beat.yaml"])
    root = root.resolve()  # so Path(".") has a name, and containment checks are exact
    problems: list[str] = []
    source = read_pack(root, problems)
    beat = source.beat
    if isinstance(beat, dict) and isinstance(beat.get("beat"), str) and beat["beat"] != root.name:
        problems.append(
            f"beat.yaml: beat: {beat['beat']!r} must match the folder name {root.name!r}"
        )
    return build_pack(root, source, problems)


def read_pack(root: Path, problems: list[str]) -> PackSource:
    """A pack folder's files, unchecked. Problems reading them are added to `problems`."""
    raw = _read_yaml(root / "beat.yaml", "beat.yaml", problems)

    def ref(field: str, default: str) -> Path | None:
        value = raw.get(field, default) if isinstance(raw, dict) else default
        if not isinstance(value, str):
            return None  # the schema check reports it
        return _pack_path(root, value, f"beat.yaml: {field}", problems, must_exist=True)

    sources_path, entities_path, style_path = (
        ref("sources", "sources.yaml"),
        ref("entities", "entities.yaml"),
        ref("style", "style.md"),
    )
    sources = entities = None
    if sources_path is not None:
        sources = _read_yaml(sources_path, sources_path.relative_to(root).as_posix(), problems)
    if entities_path is not None:
        entities = _read_yaml(entities_path, entities_path.relative_to(root).as_posix(), problems)
    style = ""
    if style_path is not None:
        try:
            style = style_path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            problems.append(f"{style_path.relative_to(root).as_posix()}: not valid UTF-8")
    return PackSource(raw, sources, entities, style, _news(root, problems),
                      _templates(root, problems), _voice(root, problems))  # fmt: skip


def build_pack(root: Path, source: PackSource, problems: list[str] | None = None) -> BeatPack:
    """Check a beat's configuration and build its pack. `root` is where its data files live (a
    pack folder, or the beat's folder in the home): the fact source's folder, recorded posts and
    documents must be inside it. Raises BeatPackError with every problem found."""
    problems = [] if problems is None else problems
    raw = source.beat
    beat = _validate("beat.yaml", "beat", Beat, raw, problems)
    if beat is not None:
        try:
            Cron.parse(beat.schedule)
        except CronError as exc:
            problems.append(f"beat.yaml: schedule: {exc}")
        try:
            zone(beat.timezone)
        except CadenceError as exc:
            problems.append(f"beat.yaml: timezone: {exc}")
        if beat.quiet_hours is not None:
            try:
                QuietHours.parse(beat.quiet_hours.start, beat.quiet_hours.end)
            except CadenceError as exc:
                problems.append(f"beat.yaml: quiet_hours: {exc}")
    if beat is not None and beat.data_connector is not None:
        label = "beat.yaml: data_connector.dir"
        folder = _pack_path(root, beat.data_connector.dir, label, problems)
        if folder is not None and not folder.is_dir():
            problems.append(f"{label}: {beat.data_connector.dir} is not a folder")
    names = raw if isinstance(raw, dict) else {}
    sources_name = str(names.get("sources", "sources.yaml"))
    entities_name = str(names.get("entities", "entities.yaml"))
    style_name = str(names.get("style", "style.md"))
    for label, value in (("sources", sources_name), ("entities", entities_name),
                         ("style", style_name)):  # fmt: skip
        _pack_path(root, value, f"beat.yaml: {label}", problems)  # names, kept inside the pack
    for name, part in ((sources_name, source.sources), (entities_name, source.entities)):
        if part is None and not any(p.startswith(f"{name}:") for p in problems):
            problems.append(f"{name}: missing")

    sources = _validate(sources_name, "sources", Sources, source.sources, problems)
    for i, doc in enumerate(sources.document_sources or [] if sources else []):
        _pack_path(root, doc.path, f"{sources_name}: document_sources.{i}.path", problems)
    if sources and sources.x_fixture:
        _pack_path(root, sources.x_fixture, f"{sources_name}: x_fixture", problems,
                   must_exist=True)  # fmt: skip

    entities: list[Entity] | None = None
    model = _validate(entities_name, "entities", Entities, source.entities, problems)
    if model is not None:
        entities = model.root
        seen: set[str] = set()
        for entity in entities:
            if entity.id in seen:
                problems.append(f"{entities_name}: duplicate id {entity.id}")
            seen.add(entity.id)
        problems.extend(f"{entities_name}: {p}" for p in collisions(entities))

    if not source.style.strip():
        problems.append(f"{style_name}: is empty")
    for kind, text in source.templates.items():
        if kind not in STORY_TYPES:
            problems.append(f"story_types/{kind}.md: not a story type ({', '.join(STORY_TYPES)})")
        elif not text.strip():
            problems.append(f"story_types/{kind}.md: is empty")
    voice = None
    if source.voice is not None:
        voice = _validate("voice.json", "voice_fingerprint", VoiceFingerprint, source.voice,
                          problems)  # fmt: skip
    if problems or beat is None or sources is None or entities is None:
        raise BeatPackError(problems)
    templates = {k: v.strip() for k, v in source.templates.items()}
    return BeatPack(root, beat, sources, entities, source.style, EntityIndex(entities), templates,
                    source.news.strip(), voice)  # fmt: skip


def display_name(beat: Beat) -> str:
    """How the desk shows a beat: its name, or its slug in title case."""
    return beat.name or " ".join(w.capitalize() for w in beat.beat.split("-") if w)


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


def _voice(root: Path, problems: list[str]) -> Any:
    """voice.json, optional: a custom voice's fingerprint (ADR 0054), measured from its samples
    in code. Numbers about how the samples are written; never their text."""
    path = root / "voice.json"
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text("utf-8"), parse_constant=_no_constant)
    except UnicodeDecodeError:
        problems.append("voice.json: not valid UTF-8")
    except json.JSONDecodeError as exc:
        problems.append(f"voice.json: not valid JSON: {exc}")
    return None


def _no_constant(name: str) -> Any:
    """NaN and Infinity aren't JSON: refused, so they never reach a database that rejects them."""
    raise json.JSONDecodeError(f"{name} is not a number JSON allows", name, 0)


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
