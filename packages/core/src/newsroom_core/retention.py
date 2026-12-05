"""Retention for uncited X posts (docs/memory.md Part 1: "An optional retention setting can trim
raw scraped X posts that were never cited after N months, off by default"; ADR 0078).

Off unless NEWSROOM_UNCITED_X_MONTHS is a whole number of months (1 to 120). Then, at most once
a day from a full sweep, an X post fetched longer ago than that, that nothing uses, has its raw
text cleared and leaves memory. Nothing uses it: no story of any status names it (its sources,
its claims, anywhere in its frontmatter), no dated fact rests on it, no research note, outline or
waiting plan names it, no assignment's pitch offers it, and no beat's inbox still waits to
decide on it. Trimmed in batches, so the first run on a big newsroom never holds the database
for long. Its row stays
(id, URL, who posted it, when), so every reference to it and the scout's dedupe still hold; if
it's fetched again, its text comes back. Text is the cost; the record of it isn't.
"""

import json
import os
import re
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

from sqlalchemy import Connection, Engine, select, update

from newsroom_core.home import Home
from newsroom_memory.items import remove
from newsroom_memory.tables import (
    assignments,
    evidence,
    facts,
    inbox,
    stories,
    story_research,
    story_sources,
)

MONTHS_KEY = "NEWSROOM_UNCITED_X_MONTHS"
MAX_MONTHS = 120
MONTH = timedelta(days=30)  # a retention month: near enough, and the same every time
DAILY = timedelta(hours=20)  # "once a day", with room for a sweep that runs a little early
BATCH = 200  # trimmed per transaction
_EVIDENCE_ID = re.compile(r"ev_[0-9a-f]{16}")


def months_kept() -> int | None:
    """The setting, or None when it's off (unset, empty, or not a whole number of months)."""
    raw = os.environ.get(MONTHS_KEY, "").strip()
    if not raw.isdecimal():
        return None
    months = int(raw)
    return months if 1 <= months <= MAX_MONTHS else None


def trim_uncited(engine: Engine, now: datetime, months: int, dry_run: bool = False) -> list[str]:
    """The X posts fetched before `now - months` that nothing uses and still have their text:
    trimmed (text cleared, gone from memory) unless `dry_run`. Their ids, oldest first."""
    if now.tzinfo is None:
        raise ValueError("pass a time with a time zone (UTC), not a naive datetime")
    cutoff = now.astimezone(UTC) - months * MONTH
    with engine.connect() as conn:
        old = [r.id for r in conn.execute(
            select(evidence.c.id).where(
                evidence.c.kind == "x_post", evidence.c.fetched_at < cutoff,
                evidence.c.raw_text.is_not(None), evidence.c.raw_text != "",
            ).order_by(evidence.c.fetched_at, evidence.c.id))]  # fmt: skip
        if not old:
            return []
        used = _used(conn)
    unused = [ev for ev in old if ev not in used]
    if dry_run:
        return unused
    trimmed: list[str] = []
    for start in range(0, len(unused), BATCH):
        with engine.begin() as conn:
            now_used = _used(conn)  # a story saved since the list was made keeps its posts
            for ev in unused[start : start + BATCH]:
                if ev in now_used:
                    continue
                # No text, as a placeholder has: the store fills it when it's fetched again
                conn.execute(update(evidence).where(evidence.c.id == ev).values(raw_text=None))
                remove(conn, "evidence", ev)
                trimmed.append(ev)
    return trimmed


def _used(conn: Connection) -> set[str]:
    """Every evidence id something kept still names."""
    used = set(conn.execute(select(story_sources.c.evidence_id).distinct()).scalars())
    used |= set(conn.execute(select(inbox.c.evidence_id).where(
        inbox.c.considered_at.is_(None))).scalars())  # fmt: skip
    for frontmatter in conn.execute(select(stories.c.frontmatter)).scalars():
        used |= _named(frontmatter)
    for refs in conn.execute(select(facts.c.evidence)).scalars():
        used |= _named(refs)
    for row in conn.execute(select(story_research.c.notes, story_research.c.outline,
                                   story_research.c.plan)):  # fmt: skip
        used |= _named(row.notes, row.outline, row.plan)
    for pitch in conn.execute(select(assignments.c.pitch)).scalars():
        used |= _named(pitch)
    return used


def trim_due(home: Home, now: datetime) -> list[str]:
    """From a full sweep: the trim, when it's on and hasn't run in the last day, under a
    newsroom-wide lock (two beats' sweeps never run it twice). What it did, said."""
    months = months_kept()
    if months is None:
        return []
    with _lock(home) as held:
        if not held:
            return []
        stamp = home.root / "locks" / "trim.last"
        try:
            last = datetime.fromisoformat(stamp.read_text("utf-8").strip())
            last = last if last.tzinfo else last.replace(tzinfo=UTC)  # hand-edited: as UTC
        except (OSError, ValueError):
            last = None
        if last is not None and now - last < DAILY:
            return []
        trimmed = trim_uncited(home.engine, now, months)
        stamp.write_text(now.astimezone(UTC).isoformat(), "utf-8")
    if not trimmed:
        return []
    posts = "post" if len(trimmed) == 1 else "posts"
    return [f"retention: trimmed {len(trimmed)} uncited X {posts} older than {months} months"]


def _named(*values: object) -> set[str]:
    """Every evidence id named anywhere in some stored JSON."""
    found: set[str] = set()
    for value in values:
        if value is not None:
            found.update(_EVIDENCE_ID.findall(json.dumps(value)))
    return found


@contextmanager
def _lock(home: Home) -> Iterator[bool]:
    """Held while the newsroom's trim runs; yields whether this process got it."""
    from newsroom_core.scheduler import _try_lock, _unlock

    folder = home.root / "locks"
    folder.mkdir(exist_ok=True)
    with (folder / "trim.lock").open("a+") as handle:
        if not _try_lock(handle):
            yield False
            return
        try:
            yield True
        finally:
            _unlock(handle)
