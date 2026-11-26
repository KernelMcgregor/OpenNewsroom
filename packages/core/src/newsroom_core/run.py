"""One sweep of a beat (spec: Architecture; build plan slice 4): the scout finds candidates since
`since`, and each goes through the pipeline until the beat's daily story cap is reached. X posts
come from the live API when X_BEARER_TOKEN is set (inside the beat's daily read budget), else from
the pack's recorded posts; every model call counts against the beat's daily model budget. A
candidate that fails (a model error, say) is reported and the sweep carries on, except that a
spent model budget ends the sweep (every later candidate would fail the same way); a source that
can't even be opened (a broken fixture or data file) is reported and ends the sweep cleanly. The
scheduler that runs this on a timetable comes in slice 5.

The daily cap counts today's stories (the UTC day) that are queued, approved or published:
blocked stories wait in the queue, so they count too (trust over volume, and it bounds model
spend). Rejected stories don't count.
"""

import os
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from newsroom_agents.budget import BudgetedModel, BudgetReached
from newsroom_agents.models import Models
from newsroom_agents.scout import FixtureXSource, HttpFeedFetcher, Scout, XSource
from newsroom_agents.x_api import XApiSource
from newsroom_core.beatpack import BeatPack
from newsroom_core.home import Home
from newsroom_core.pipeline import Pipeline
from newsroom_memory.evidence import EvidenceStore
from newsroom_memory.ledger import StoryLedger
from newsroom_memory.usage import UsageLedger


@dataclass
class RunReport:
    candidates: int = 0
    queued: int = 0
    blocked: int = 0
    skipped: int = 0
    capped: bool = False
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
) -> RunReport:
    """One sweep. `offline` skips RSS; X comes from the pack's recorded posts until the live
    client (slice 5) unless `x` is given."""
    if now.tzinfo is None:
        raise ValueError("pass a time with a time zone (UTC), not a naive datetime")
    now = now.astimezone(UTC)
    since = since or now - timedelta(days=1)
    usage = UsageLedger(home.engine)
    budget = pack.beat.budget
    token = os.environ.get("X_BEARER_TOKEN")
    try:
        if x is None and token and not offline and pack.sources.x_watchlist:
            x = XApiSource(token, pack.beat.beat, budget.x_reads_per_day, usage, now=lambda: now)
        elif x is None and pack.sources.x_fixture:
            x = FixtureXSource(pack.root / pack.sources.x_fixture)
        small, strong = (
            BudgetedModel(m, usage, pack.beat.beat, budget.llm_usd_per_day, now=lambda: now)
            for m in (models.small, models.strong)
        )
        pipeline = Pipeline.open(pack, home.engine, home.stories, small, strong)
        feeds = None if offline else HttpFeedFetcher()
        store = EvidenceStore(home.engine)
        sweep = Scout(pack.sources, pack.index, store, x=x, feeds=feeds).sweep(since, now)
        made_today = _stories_today(home, now)
    except Exception as exc:  # a broken fixture, data file or database: report it, don't crash
        return RunReport(errors=[f"source: {exc}"])
    report = RunReport(candidates=len(sweep.candidates))
    report.errors += [f"source: {e}" for e in sweep.errors]
    cap = pack.beat.max_stories_per_day
    for i, candidate in enumerate(sweep.candidates):
        if made_today >= cap:
            report.capped = True
            left = len(sweep.candidates) - i
            report.lines.append(f"daily cap of {cap} reached; {left} candidate(s) not processed")
            break
        try:
            result = pipeline.process(candidate, now)
        except BudgetReached as exc:  # every later candidate would fail the same way
            report.errors.append(str(exc))
            left = len(sweep.candidates) - i
            report.lines.append(f"model budget reached; {left} candidate(s) not processed")
            break
        except Exception as exc:  # one bad candidate must not stop the sweep
            label = ", ".join(candidate.entities or candidate.evidence_ids) or "a candidate"
            report.errors.append(f"{label}: {exc}")
            continue
        if result.action == "skipped":
            report.skipped += 1
            report.lines.append(f"skipped ({', '.join(candidate.entities)}): {result.reason}")
        else:
            report.queued += result.action == "queued"
            report.blocked += result.action == "blocked"
            made_today += 1
            label = "BLOCKED" if result.action == "blocked" else "queued"
            report.lines.append(f"{label} {result.story_id}: {result.path}")
    return report


def _stories_today(home: Home, now: datetime) -> int:
    """Stories the newsroom made today (UTC), rejected ones excluded."""
    ledger = StoryLedger(home.engine)
    today = now.date()
    count = 0
    for status in ("queued", "approved", "published"):
        for story_id in ledger.ids_with_status(status):
            stored = ledger.get(story_id)
            if stored and stored.frontmatter.created.astimezone(UTC).date() == today:
                count += 1
    return count
