"""The rest of a beat, read back and changed later (docs/memory.md, Beat settings; ADR 0067):
its name and description, what counts as news (`news.md`: scope, out of scope, the news rules,
story types), its sources, entities and budgets. The step-1 settings are `beat_settings`.

The same guarantees as the settings: every pack check and the data check before anything is
stored, a save made on an old read refused in the write itself, and nothing the page doesn't
edit touched. What stays files (recorded posts, document folders) is the engine's, never sent
to the page and always kept. Each entity's link to its fact row (`data_key`) travels with it,
so renaming an entity keeps its row.
"""

from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any

from pydantic import BaseModel, TypeAdapter

from newsroom_core.beatpack import BeatPackError, build_pack, display_name
from newsroom_core.beats import BeatLibrary, StaleBeat, check_data
from newsroom_schema.beat import Budget
from newsroom_schema.entities import Entity
from newsroom_schema.sources import Sources

# The parts of sources.yaml the page edits; the rest (x_fixture, document_sources) are files.
SOURCE_KEYS = ("x_watchlist", "rss", "search_seeds")


@dataclass(frozen=True)
class Details:
    """What the page edits, as the pack files shape it."""

    name: str
    description: str
    news: str  # news.md
    sources: dict[str, Any]  # x_watchlist, rss, search_seeds
    entities: list[dict[str, Any]]  # entities.yaml, data_key included
    budget: dict[str, Any]


@dataclass(frozen=True)
class BeatDetails(Details):
    updated: datetime  # when the row was last saved: pass back to `change_details`


def details(library: BeatLibrary, slug: str) -> BeatDetails:
    row, pack = library.row(slug), library.get(slug)
    if row.updated is None:  # a stored row always has one (beats.updated is not null)
        raise BeatPackError([f"{slug}: the beat's row has no save time"])
    return BeatDetails(
        name=display_name(pack.beat),
        description=pack.beat.description or "",
        news=row.news,
        sources={k: row.sources[k] for k in SOURCE_KEYS if k in row.sources},
        entities=[dict(e) for e in row.entities],
        budget=dict(row.beat.get("budget") or {}),
        updated=row.updated,
    )


def change_details(
    library: BeatLibrary, slug: str, changed: Details, now: datetime, updated: datetime
) -> tuple[BeatDetails, bool]:
    """Save `changed` over the beat. Raises BeatPackError, storing nothing, if a check fails;
    StaleBeat if the beat was saved after `updated`. Also says whether `news.md` changed, so the
    page can suggest running the desk evals (docs/memory.md)."""
    row, pack = library.row(slug), library.get(slug)
    if row.updated != updated:
        raise StaleBeat(slug)  # first: a stale save is said to be stale, whatever else is wrong
    beat = dict(row.beat)
    # Written only when it differs, so saving as read leaves the files as they were.
    if changed.name != display_name(pack.beat):
        beat["name"] = changed.name
    if changed.description != (pack.beat.description or ""):
        if changed.description:
            beat["description"] = changed.description
        else:
            beat.pop("description", None)
    # A value that means what the stored one means (a default filled in, 5 read back as 5.0)
    # keeps the stored one, so saving as read leaves the files as they were.
    beat["budget"] = _same(Budget, row.beat.get("budget"), changed.budget)
    sources = {k: v for k, v in row.sources.items() if k not in SOURCE_KEYS}
    for key in SOURCE_KEYS:
        if changed.sources.get(key):
            sources[key] = _same(Sources, {key: row.sources.get(key)}, {key: changed.sources[key]})[
                key
            ]
    entities = _same(list[Entity], row.entities, [dict(e) for e in changed.entities])
    news = changed.news if changed.news.strip() != row.news.strip() else row.news
    source = replace(library.source(slug), beat=beat, sources=sources, entities=entities,
                     news=news)  # fmt: skip
    problems = check_data(build_pack(library.files(slug), source))
    if problems:
        raise BeatPackError(problems)
    library.replace(slug, source, now, expected=updated)
    return details(library, slug), news != row.news


def _same(shape: Any, stored: Any, given: Any) -> Any:
    """`stored` if `given` means the same once both are read as `shape`, else `given`."""
    try:
        adapter = TypeAdapter(shape)
        same = _plain(adapter.validate_python(stored)) == _plain(adapter.validate_python(given))
    except (ValueError, TypeError):
        return given  # the pack checks say what's wrong with it
    return stored if same else given


def _plain(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if isinstance(value, list):
        return [_plain(v) for v in value]
    return value
