"""One sweep of a beat (spec: Architecture; build plan slice 4): the scout finds candidates since
`since`, and each goes through the pipeline until the beat's daily story cap is reached. X posts
come from the live API when X_BEARER_TOKEN is set (inside the beat's daily read budget), else from
the pack's recorded posts; every model call counts against the beat's daily model budget. A
candidate that fails (a model error, say) is reported and the sweep carries on, except that a
spent model budget ends the sweep (every later candidate would fail the same way); a source that
can't even be opened (a broken fixture or data file) is reported and ends the sweep cleanly.

What to read, and what to write about, are kept apart (ADR 0012):

- Candidates come from the beat's inbox: evidence the desk hasn't decided on yet. A candidate
  leaves it once it has been through the pipeline (or failed three times). One left over by the
  daily cap or the model budget waits for the next sweep (for up to a day).
- X costs money per post, so X is read from a cursor: the start of the last sweep that read
  live X in full, less a minute for posts X indexes late, and never more than a day back. Only
  such a sweep moves the cursor, and only if it read from at or before it. Feeds are free, so
  they're read over the last day every time; the inbox keeps them from repeating.
- Full sweeps (not the fast lane) also run the pack's search seeds through web search when
  TAVILY_API_KEY is set and the beat has a `searches_per_day` budget (ADR 0014).
- A sweep that can't write anything (the model budget or the daily cap already spent) reads
  nothing, so no X reads are paid for.

Every sweep is logged (`SweepLog`).

The daily cap counts today's stories (the UTC day) that are queued, approved or published:
blocked stories wait in the queue, so they count too (trust over volume, and it bounds model
spend). Rejected stories don't count.
"""

import contextlib
import os
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from newsroom_agents.budget import BudgetedModel, BudgetReached
from newsroom_agents.models import Models, ModelUnavailable
from newsroom_agents.scout import FixtureXSource, HttpFeedFetcher, Scout, XSource
from newsroom_agents.web_search import SearchError, TavilySearch
from newsroom_agents.x_api import XApiSource
from newsroom_core.beatpack import BeatPack
from newsroom_core.home import Home
from newsroom_core.pipeline import Pipeline
from newsroom_memory.evidence import EvidenceStore
from newsroom_memory.inbox import Inbox
from newsroom_memory.ledger import StoryLedger
from newsroom_memory.sweeps import SweepLog
from newsroom_memory.usage import UsageLedger

LOOKBACK = timedelta(days=1)
OVERLAP = timedelta(minutes=1)  # X can index a post a little after it was made


@dataclass
class RunReport:
    candidates: int = 0
    queued: int = 0
    blocked: int = 0
    skipped: int = 0
    capped: bool = False
    clean: bool = False  # live X was read in full from the cursor, which now moves here
    lines: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def run_once(
    pack: BeatPack,
    home: Home,
    models: Models,
    now: datetime,
    since: datetime | None = None,
    offline: bool = False,
    x: XSource | None = None,
    lane: str = "full",
) -> RunReport:
    """One sweep. `since` overrides the X cursor (and the feeds' one-day window); `offline`
    skips RSS and the live X API; `x` replaces the X source."""
    if now.tzinfo is None:
        raise ValueError("pass a time with a time zone (UTC), not a naive datetime")
    now = now.astimezone(UTC)
    usage = UsageLedger(home.engine)
    budget = pack.beat.budget
    token = os.environ.get("X_BEARER_TOKEN")
    log = SweepLog(home.engine)
    lines: list[str] = []
    lines_errors: list[str] = []
    try:
        cursor = log.last_clean(pack.beat.beat)
    except Exception as exc:
        return RunReport(errors=[f"source: {exc}"])
    from_cursor = max(cursor - OVERLAP, now - LOOKBACK) if cursor else now - LOOKBACK
    if cursor and cursor - OVERLAP < now - LOOKBACK:
        lines.append(f"X: the last full read was {_stamp(cursor)}, older than a day; "
                     "reading the last day only")  # fmt: skip
    x_since = since or from_cursor
    spent = usage.today(pack.beat.beat, "llm_usd", now)
    if spent >= budget.llm_usd_per_day:
        reason = (f"daily model budget for {pack.beat.beat} reached (${spent:.2f} of "
                  f"${budget.llm_usd_per_day:.2f}); nothing read")  # fmt: skip
        log.record(pack.beat.beat, lane, now, now, clean=False, note={"skipped": reason})
        return RunReport(errors=[reason])
    cap = pack.beat.max_stories_per_day
    try:
        made_today = _stories_today(home, pack.beat.beat, now)
    except Exception as exc:
        report = RunReport(errors=[f"source: {exc}"])
        _record(log, pack, lane, now, report, clean=False)
        return report
    if made_today >= cap:
        reason = f"daily cap of {cap} reached; nothing read"
        log.record(pack.beat.beat, lane, now, now, clean=False, note={"skipped": reason})
        return RunReport(capped=True, lines=[reason])
    try:
        if x is None and token and not offline and pack.sources.x_watchlist:
            x = XApiSource(token, pack.beat.beat, budget.x_reads_per_day, usage, now=lambda: now)
        elif x is None and pack.sources.x_fixture:
            x = FixtureXSource(pack.root / pack.sources.x_fixture)
        small, strong = (
            BudgetedModel(m, usage, pack.beat.beat, budget.llm_usd_per_day, now=lambda: now)
            for m in (models.small, models.strong)
        )
        # The strong model also judges claims (ADR 0016), inside the same budget.
        pipeline = Pipeline.open(pack, home.engine, home.stories, small, strong, judge=strong,
                                 editor=strong)  # fmt: skip
        feeds = None if offline else HttpFeedFetcher()
        search_key = os.environ.get("TAVILY_API_KEY")
        search = None
        if lane == "full" and not offline and search_key and budget.searches_per_day:
            try:
                search = TavilySearch(search_key, pack.beat.beat, budget.searches_per_day, usage,
                                      now=lambda: now)  # fmt: skip
            except SearchError as exc:  # a bad optional key costs the search, not the sweep
                lines_errors.append(f"search: {exc}")
        store = EvidenceStore(home.engine)
        inbox = Inbox(home.engine)
        expired = inbox.expire(pack.beat.beat, now - LOOKBACK, now)
        if expired:
            lines.append(f"{expired} item(s) waited more than a day undecided (daily cap, budget "
                         "or outage) and were dropped from the inbox")  # fmt: skip
        scout = Scout(pack.sources, pack.index, store, x=x, feeds=feeds,
                      inbox=(inbox, pack.beat.beat), search=search)  # fmt: skip
        sweep = scout.sweep(x_since, now, feeds_since=since or now - LOOKBACK,
                            inbox_since=now - LOOKBACK)  # fmt: skip
    except Exception as exc:  # a broken fixture, data file or database: report it, don't crash
        report = RunReport(errors=[f"source: {exc}"])
        _record(log, pack, lane, now, report, clean=False)
        return report
    report = RunReport(candidates=len(sweep.candidates), lines=lines, errors=lines_errors)
    report.errors += [f"source: {e}" for e in sweep.errors]
    live_x = x is not None and not isinstance(x, FixtureXSource)
    clean = live_x and sweep.x_complete and x_since <= from_cursor
    for i, candidate in enumerate(sweep.candidates):
        if made_today >= cap:
            report.capped = True
            left = len(sweep.candidates) - i
            report.lines.append(f"daily cap of {cap} reached; {left} candidate(s) not processed")
            break
        try:
            result = pipeline.process(candidate, now)
        except (BudgetReached, ModelUnavailable) as exc:  # the rest would fail the same way
            report.errors.append(str(exc))
            left = len(sweep.candidates) - i
            why = "model budget reached" if isinstance(exc, BudgetReached) else "model unavailable"
            report.lines.append(f"{why}; {left} candidate(s) not processed")
            break  # they stay in the inbox, and an outage counts against none of them
        except Exception as exc:  # one bad candidate must not stop the sweep
            label = ", ".join(candidate.entities or candidate.evidence_ids) or "a candidate"
            report.errors.append(f"{label}: {exc}")
            _quietly(inbox.record_failure, pack.beat.beat, list(candidate.evidence_ids), now)
            continue
        inbox.mark_considered(pack.beat.beat, list(candidate.evidence_ids), now)
        if result.action == "skipped":
            report.skipped += 1
            report.lines.append(f"skipped ({', '.join(candidate.entities)}): {result.reason}")
        else:
            report.queued += result.action == "queued"
            report.blocked += result.action == "blocked"
            made_today += 1
            label = "BLOCKED" if result.action == "blocked" else "queued"
            report.lines.append(f"{label} {result.story_id}: {result.path}")
    _record(log, pack, lane, now, report, clean)
    return report


def _record(
    log: SweepLog, pack: BeatPack, lane: str, now: datetime, report: RunReport, clean: bool
) -> None:
    report.clean = clean
    note = {"candidates": report.candidates, "queued": report.queued, "blocked": report.blocked,
            "skipped": report.skipped, "errors": report.errors}  # fmt: skip
    log.record(pack.beat.beat, lane, now, datetime.now(UTC), clean=clean, note=note)


def _quietly(action: Callable[..., None], *args: object) -> None:
    """Bookkeeping after a failure must not hide the failure."""
    with contextlib.suppress(Exception):
        action(*args)


def _stamp(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%d %H:%MZ")


def _stories_today(home: Home, beat: str, now: datetime) -> int:
    """The beat's stories made today (UTC), rejected ones excluded."""
    ledger = StoryLedger(home.engine)
    today = now.date()
    count = 0
    for status in ("queued", "approved", "published"):
        for story_id in ledger.ids_with_status(status):
            stored = ledger.get(story_id)
            if (
                stored
                and stored.frontmatter.beat == beat
                and stored.frontmatter.created.astimezone(UTC).date() == today
            ):
                count += 1
    return count
