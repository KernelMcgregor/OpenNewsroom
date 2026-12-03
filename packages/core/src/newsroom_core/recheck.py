"""The nightly re-check of published claims (docs/memory.md Part 3, When data changes under us;
ADR 0072): for each connection the owner turned it on for, the database answers recent
published stories rest on are read again, and one whose rows changed since the story went out
becomes a suggestion for a person: a correction when the table holds records, a follow-up when
it holds changing state (the world moved on). A model's output is never a fact (ADR 0070), so a
change in one is ignored. Nothing here writes to a story: a person decides.

Off unless the owner turns it on for a connection (owner's decision, 2026-12-03). It runs at
most once a day per connection, from a sweep, under a newsroom-wide lock; or now, from
`newsroom connect recheck NAME`.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta

from newsroom_connectors.dictionary import table_of
from newsroom_core.connections import ConnectionProblem, Connections
from newsroom_core.home import Home
from newsroom_core.queries import BeatQueries
from newsroom_memory.ledger import StoryLedger
from newsroom_memory.suggestions import Kind, Suggestions
from newsroom_schema.story import Story

RECENT = timedelta(days=30)  # how far back a published story is read again
MAX_STORIES = 2000  # published stories read per run, newest first
DAILY = timedelta(hours=20)  # "once a day", with room for a sweep that runs a little early


def recheck_due(home: Home, now: datetime) -> list[str]:
    """From a sweep: each connection with the re-check on and not run in the last day, under a
    newsroom-wide lock (two beats' sweeps never run it twice). What it found, said."""
    with _newsroom_lock(home) as held:
        if not held:
            return []
        connections, kept = Connections(home), Suggestions(home.engine)
        said: list[str] = []
        for name in connections.names():
            if not connections.get(name).recheck:
                continue
            last = kept.last_ran(name)
            if last is not None and now - last < DAILY:
                continue
            try:
                said += recheck(home, name, now)
            except Exception as exc:  # tried again tomorrow, not at every sweep
                kept.ran(name, now)
                said.append(f"{name}: the nightly re-check failed ({type(exc).__name__})")
        return said


def recheck_now(home: Home, name: str, now: datetime) -> list[str] | None:
    """`newsroom connect recheck NAME`: now, under the same newsroom-wide lock; None when a
    sweep is running it."""
    with _newsroom_lock(home) as held:
        return recheck(home, name, now) if held else None


def recheck(home: Home, name: str, now: datetime) -> list[str]:
    """Read again every answer from `name` that a story published in the last RECENT rests
    on; suggest a correction or follow-up where its rows changed. Kept as run, whatever it
    found, so it waits a day before running again."""
    connections, kept = Connections(home), Suggestions(home.engine)
    try:
        settings = connections.get(name)
        dictionary = connections.dictionary(name)
    except ConnectionProblem as exc:
        kept.ran(name, now)  # said once a day, not at every sweep
        return [f"{name}: the nightly re-check couldn't run ({exc.problems[0]})"]
    fold = settings.kind == "sqlite"
    said, suggested, unread = [], 0, 0
    by_beat: dict[str, BeatQueries] = {}  # one per beat: its structure read once this run
    published = StoryLedger(home.engine).recent(["published"], limit=MAX_STORIES)
    for row in published:
        front = row.frontmatter
        if _published_at(front) < now - RECENT:
            continue  # published over a month ago (a story drafted long before still counts)
        answers = [q for q in front.queries or [] if q.connection == name]
        if not answers:
            continue
        queries = by_beat.setdefault(front.beat, BeatQueries(home, front.beat))
        read = queries.recheck(answers, now)
        for answer in answers:
            got = read[answer.id]
            if got.gone:
                unread += 1  # can't be read now: said in the run's report
                continue
            if not got.changed:
                kept.settle_unchanged(front.id, answer.id, now)  # back as published: settled
                continue
            tables = {r.rpartition(".")[0] for r in answer.reads}
            # Only the owner's confirmed kind counts: a draft's guess never drops a correction
            kinds = {(m.kind if (m := table_of(dictionary, t, fold)) and m.state == "confirmed"
                      else None) for t in tables}  # fmt: skip
            if kinds and kinds <= {"model_output"}:
                continue  # a model's output was never a fact: a newer run changes nothing
            kind: Kind = "follow_up" if "state" in kinds else "correction"
            what = ", ".join(sorted(tables)) or "the database"
            detail = (f"{answer.id} reads {what}: its rows changed since the story was "
                      f"published, so a claim resting on it may no longer hold")  # fmt: skip
            if kept.add(front.id, kind, name, answer.id, got.rows_hash, now, detail):
                suggested += 1
    kept.ran(name, now)
    if len(published) == MAX_STORIES:
        said.append(f"{name}: only the newest {MAX_STORIES} published stories were read again")
    if suggested:
        said.append(f"{name}: the nightly re-check suggests {suggested} correction or "
                    f"follow-up(s): newsroom connect recheck {name} --list")  # fmt: skip
    if unread:
        said.append(f"{name}: {unread} published answer(s) couldn't be read again")
    return said


def _published_at(front: Story) -> datetime:
    """When it went out: its first channel's publish time, or, with none kept, when it was
    made."""
    times = [c.published_at for c in (front.channels or {}).values() if c.published_at]
    return min(times) if times else front.created


@contextmanager
def _newsroom_lock(home: Home) -> Iterator[bool]:
    """Held while the newsroom's re-check runs; yields whether this process got it."""
    from newsroom_core.scheduler import _try_lock, _unlock

    folder = home.root / "locks"
    folder.mkdir(exist_ok=True)
    with (folder / "recheck.lock").open("a+") as handle:
        if not _try_lock(handle):
            yield False
            return
        try:
            yield True
        finally:
            _unlock(handle)
