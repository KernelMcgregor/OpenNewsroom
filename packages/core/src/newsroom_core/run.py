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
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import Any

from newsroom_agents.articles import ArticleReader
from newsroom_agents.budget import BudgetedModel, BudgetReached
from newsroom_agents.corroborate import Corroborator
from newsroom_agents.embeddings import QUERY_TIMEOUT_S, Embedder, LiteLLMEmbedder
from newsroom_agents.models import Models, ModelUnavailable
from newsroom_agents.scout import FixtureXSource, HttpFeedFetcher, Scout, XSource
from newsroom_agents.web_search import SearchError, TavilySearch
from newsroom_agents.x_api import XApiSource
from newsroom_core.beatpack import BeatPack
from newsroom_core.embedding import embed_due
from newsroom_core.home import Home
from newsroom_core.pipeline import HandWritten, Pipeline, Result
from newsroom_core.queries import check_structures, wire_database
from newsroom_core.queue import AUTO_APPROVER, Queue, QueueError
from newsroom_core.recheck import recheck_due
from newsroom_core.retention import trim_due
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
    ready: int = 0  # waiting for Write article: auto-write off (ADR 0044)
    skipped: int = 0
    published: int = 0  # by the publish gate, with no person (ADR 0022)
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
    queue: Queue | None = None,
    embedder: Embedder | None = None,
) -> RunReport:
    """One sweep. `since` overrides the X cursor (and the feeds' one-day window); `offline`
    skips RSS and the live X API; `x` replaces the X source. With `queue` and a beat whose
    `approval` is `auto` or `auto_after_checks`, a story that passed every check with no doubt,
    backed by more than one source, publishes on its own through the queue's approval (ADR 0022);
    anything else waits for a person. With `embedder`, what memory kept and was used is embedded
    once the sweep's stories are queued (ADR 0076): never on the publish path. The CLI passes
    none offline."""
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
        # The fast lane searches memory by keyword only: no query waits on a provider
        full = lane == "full"  # the fast lane stays fast: no embedding wait, no answers call
        pipeline = _pipeline(pack, home, models, usage, now, embedder if full else None,
                             answers=full)  # fmt: skip
        # Drift found first, and what it touched redrafted on the beat's budget (ADR 0072)
        strong = BudgetedModel(models.strong, usage, pack.beat.beat,
                               pack.beat.budget.llm_usd_per_day, now=lambda: now)  # fmt: skip
        lines += check_structures(home, pack.beat.beat, now, model=strong)
        feeds = None if offline else HttpFeedFetcher()
        search_key = os.environ.get("TAVILY_API_KEY")
        search = None
        if not offline and search_key and budget.searches_per_day:
            try:
                search = TavilySearch(search_key, pack.beat.beat, budget.searches_per_day, usage,
                                      now=lambda: now)  # fmt: skip
            except SearchError as exc:  # a bad optional key costs the search, not the sweep
                lines_errors.append(f"search: {exc}")
        store = EvidenceStore(home.engine, beat=pack.beat.beat)  # this beat's trust (#22)
        inbox = Inbox(home.engine)
        expired = inbox.expire(pack.beat.beat, now - LOOKBACK, now)
        if expired:
            lines.append(f"{expired} item(s) waited more than a day undecided (daily cap, budget "
                         "or outage) and were dropped from the inbox")  # fmt: skip
        articles = None if offline else ArticleReader()
        # Search seeds run on full sweeps only (ADR 0014); corroboration on any lane (ADR 0030),
        # both inside the same daily search budget.
        scout = Scout(pack.sources, pack.index, store, x=x, feeds=feeds,
                      inbox=(inbox, pack.beat.beat), search=search if lane == "full" else None,
                      articles=articles)  # fmt: skip
        # Stored articles first (free, offline too); web search only with a key (ADR 0030).
        pipeline.corroborator = Corroborator(search, articles, pack.sources, pack.index, store)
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
            report.ready += result.action == "ready"
            made_today += 1
            label = _label(result)
            report.lines.append(f"{label} {result.story_id}")
            if queue is not None and result.story_id and _may_publish_alone(pack, result, report):
                _publish_alone(queue, pack, result.story_id, now, report)
    # Once a day, the newsroom's published answers read again where the owner asked (ADR 0072)
    try:
        report.lines += recheck_due(home, now)
    except Exception as exc:  # never the sweep's record: said, and tried again tomorrow
        report.errors.append(f"nightly re-check: {type(exc).__name__}")
    # Uncited X posts past the owner's retention lose their text, once a day (ADR 0078)
    if lane == "full":
        try:
            report.lines += trim_due(home, now)
        except Exception as exc:  # never the sweep's record: tried again next sweep
            report.errors.append(f"retention: {type(exc).__name__}")
    # Meaning search's vectors, for what was used, last of all (ADR 0076)
    if embedder is not None and lane == "full":  # the fast lane stays fast
        try:
            report.lines += embed_due(home, embedder, now)
        except Exception as exc:  # never the sweep's record: tried again next sweep
            report.errors.append(f"embedding: {type(exc).__name__}")  # its text may hold data
    _record(log, pack, lane, now, report, clean)
    return report


def _pipeline(
    pack: BeatPack,
    home: Home,
    models: Models,
    usage: UsageLedger,
    now: datetime,
    embedder: Embedder | None = None,
    answers: bool = True,
) -> Pipeline:
    """The pipeline a sweep or Write article runs, inside the beat's daily model budget. With
    `embedder`, the desk's related stories are found by meaning too (ADR 0077), waiting only a
    search's few seconds for each query's vector. `answers`: whether new evidence is checked
    against open questions (ADR 0079), a model call the fast lane goes without."""
    small, strong = (
        BudgetedModel(m, usage, pack.beat.beat, pack.beat.budget.llm_usd_per_day, now=lambda: now)
        for m in (models.small, models.strong)
    )
    # The strong model also judges claims (ADR 0016), outlines each story (ADR 0042) and
    # humanizes a draft with tells (ADR 0049), inside the same budget; the small one writes
    # the research notes (ADR 0041).
    pipeline = Pipeline.open(pack, home.engine, small, strong, judge=strong, editor=strong,
                             notes=small, outline=strong, humanize=strong,
                             perspectives=strong, embedder=_for_queries(embedder))  # fmt: skip
    # The beat's databases (ADR 0071): claims checked against them on the strong model, and
    # their answers read again before every check
    wire_database(pipeline, home, pack.beat.beat, strong)
    if not answers:
        pipeline.answerer = None
    return pipeline


def write_ready(
    pack: BeatPack,
    home: Home,
    models: Models,
    story_id: str,
    now: datetime,
    outline: dict[str, Any] | None = None,
    queue: Queue | None = None,
) -> RunReport:
    """Write article (ADR 0044): a story waiting as ready_to_write is written from its stored
    research and outline (or a person's edit of the outline), checked and queued as in a
    sweep, inside the same model budget. With `queue`, the beat's publish gate then applies,
    exactly as it would have in the sweep (ADR 0022). A refusal or failure raises; the story
    keeps waiting."""
    if now.tzinfo is None:
        raise ValueError("pass a time with a time zone (UTC), not a naive datetime")
    now = now.astimezone(UTC)
    result = _pipeline(pack, home, models, UsageLedger(home.engine), now).write_ready(
        story_id, now, outline
    )
    report = RunReport(queued=int(result.action == "queued"),
                       blocked=int(result.action == "blocked"))  # fmt: skip
    report.lines.append(f"{_label(result)} {result.story_id}")
    if queue is not None and _may_publish_alone(pack, result, report):
        _publish_alone(queue, pack, story_id, now, report)
    return report


def write_by_hand(
    pack: BeatPack,
    home: Home,
    models: Models,
    story_id: str,
    now: datetime,
    headline: str,
    dek: str | None,
    body: str,
    by: str,
) -> HandWritten:
    """I'll write it (ADR 0046): a person's copy for a waiting story, saved for a person to
    approve. The extractor lists its claims inside the beat's model budget; nothing else runs
    on it, and the publish gate never sees it."""
    pipeline = _pipeline(pack, home, models, UsageLedger(home.engine), now)
    return pipeline.write_by_hand(story_id, now, headline, dek, body, by)


def _for_queries(embedder: Embedder | None) -> Embedder | None:
    """The sweep's embedder, with a search's short timeout: a query waits seconds, not a
    minute, then the search goes on without meaning."""
    if isinstance(embedder, LiteLLMEmbedder):
        return replace(embedder, timeout=QUERY_TIMEOUT_S)
    return embedder


def _label(result: Result) -> str:
    return {"blocked": "BLOCKED", "ready": "ready to write"}.get(result.action, "queued")


def _record(
    log: SweepLog, pack: BeatPack, lane: str, now: datetime, report: RunReport, clean: bool
) -> None:
    report.clean = clean
    note = {"candidates": report.candidates, "queued": report.queued, "blocked": report.blocked,
            "ready": report.ready, "published": report.published,
            "skipped": report.skipped, "errors": report.errors}  # fmt: skip
    log.record(pack.beat.beat, lane, now, datetime.now(UTC), clean=clean, note=note)


GATE_ON = ("auto", "auto_after_checks")


def _may_publish_alone(pack: BeatPack, result: Result, report: RunReport) -> bool:
    """The publish gate (ADR 0022): off unless the beat turns it on, and then only for a story
    that passed every check, fully set up, with nothing a person should look at, and with more
    than one source behind it (spec: nothing publishes on one source without a person). A
    breaking story also waits, unless the beat's `breaking.approval` is follow_beat (ADR 0064)."""
    if pack.beat.approval not in GATE_ON or result.action != "queued":
        return False
    if result.verification is None or not result.verification.auto_publishable:
        return False
    if result.thin:
        report.lines.append(f"  {result.story_id} waits for a person: it rests on one source")
        return False
    if result.story_type is None:  # unknown: never assume it isn't breaking news
        report.lines.append(f"  {result.story_id} waits for a person: its story type is unknown")
        return False
    breaking = pack.beat.breaking.approval if pack.beat.breaking else None
    if result.story_type == "breaking" and (breaking or "queue") != "follow_beat":
        # Breaking news rests on early reports: it waits unless the owner says (ADR 0064).
        report.lines.append(f"  {result.story_id} waits for a person: breaking stories always do")
        return False
    return True


def _publish_alone(
    queue: Queue, pack: BeatPack, story_id: str, now: datetime, report: RunReport
) -> None:
    """Approve through the queue, which re-verifies and publishes like a person's approval.
    A refusal leaves the story queued; any other failure is reported and the sweep goes on."""
    try:
        approval = queue.approve(story_id, pack, now, by=AUTO_APPROVER)
    except QueueError as exc:
        report.lines.append(f"  {story_id} stays queued: {exc}")
        return
    except Exception as exc:  # one story's trouble must not stop the sweep
        report.errors.append(f"{story_id}: publishing on its own failed: {exc}; check its "
                             "channels and retry with `newsroom queue approve`")  # fmt: skip
        return
    report.queued -= 1
    if not approval.published:  # approved, but live nowhere: a person must retry it
        why = "; ".join(f"{n}: {approval.errors.get(n, 'failed')}" for n in approval.failed)
        retry = "retry with `newsroom queue approve`"
        report.errors.append(f"{story_id} was approved on its own but reached no channel "
                             f"({why or 'none set up'}); {retry}")  # fmt: skip
        return
    report.published += 1
    report.lines.append(f"  {story_id} published on its own to {', '.join(approval.published)}")
    for name in approval.failed:
        why = approval.errors.get(name, "failed")
        report.errors.append(f"{story_id} didn't reach {name} ({why}); retry with "
                             "`newsroom queue approve`")  # fmt: skip


def _quietly(action: Callable[..., None], *args: object) -> None:
    """Bookkeeping after a failure must not hide the failure."""
    with contextlib.suppress(Exception):
        action(*args)


def _stamp(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%d %H:%MZ")


def _stories_today(home: Home, beat: str, now: datetime) -> int:
    """The beat's stories made today (UTC), rejected ones excluded. One waiting to be written
    counts too, so turning auto-write off never makes the desk pitch more (ADR 0044)."""
    ledger = StoryLedger(home.engine)
    today = now.date()
    count = 0
    for status in ("ready_to_write", "queued", "approved", "published"):
        for story_id in ledger.ids_with_status(status):
            stored = ledger.get(story_id)
            if (
                stored
                and stored.frontmatter.beat == beat
                and stored.frontmatter.created.astimezone(UTC).date() == today
            ):
                count += 1
    return count
