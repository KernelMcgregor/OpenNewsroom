"""Example stories to react to (docs/beat-probe.md, Example stories to react to; ADR 0036).

When the questions end, the probe shows about ten example stories for a quick reaction each:

1. A dry run of the scout (`DryRun`) with the profile as it stands, made into a draft pack, finds
   real candidates. It runs against its own in-memory database, never the newsroom's, so nothing
   is stored, drafted, queued or published, and it has its own small budget: at most
   MAX_X_READS X reads (only with X_BEARER_TOKEN) and MAX_SEARCHES web searches (only with
   TAVILY_API_KEY). With neither it reads the profile's feeds only; `offline` reads nothing.
   It reads only the feeds the owner named (not `unverified`), at most MAX_FEEDS, each with a
   short timeout: a feed the model proposed is never fetched before the owner has seen it.
2. `probe.classify` labels each candidate want, skip or unsure by the profile; code picks a
   spread (SPREAD: 4 wants to confirm, 3 skips to catch wrong exclusions, 3 unsures, the most
   informative), filling from the others when one label runs short.
3. If fewer than EXAMPLES are real, `probe.hypothetical` writes the rest from the profile. They
   are always kind "hypothetical", never presented as news.

Nothing here dead-ends the probe: a sweep that fails or finds nothing falls back to hypothetical
examples, and if those fail too there are simply none (the session goes on to the playback).

Real examples are scraped text. They are shown as plain text and reach a model only as untrusted
data; a proposal copying six words in a row from one is dropped, nothing reaches style.md,
and what a reaction changes stays inferred until the owner confirms the playback
(newsroom_agents.probe.apply_reaction).
"""

import os
import urllib.parse
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal, Protocol

from newsroom_agents.models import ModelError
from newsroom_agents.probe import (
    LABEL_VALUES,
    MAX_EXCERPT,
    MAX_HEADLINE,
    ExampleStory,
    Label,
    Labelled,
    Prober,
    Reaction,
)
from newsroom_agents.scout import FeedFetcher, HttpFeedFetcher, Scout, XSource
from newsroom_agents.web_search import SearchError, TavilySearch, WebSearch
from newsroom_agents.x_api import XApiSource
from newsroom_core.beatpack import BeatPack, BeatPackError, build_pack
from newsroom_core.probe.generate import ProfileError, pack_from_profile
from newsroom_memory.db import create_engine, migrate
from newsroom_memory.evidence import EvidenceStore, StoredEvidence
from newsroom_memory.usage import UsageLedger
from newsroom_schema import BeatProfile

EXAMPLES = 10
SPREAD: dict[Label, int] = {"want": 4, "skip": 3, "unsure": 3}
MAX_X_READS = 50
MAX_SEARCHES = 5
MAX_CANDIDATES = 30  # real candidates the model labels, newest first
MAX_FEEDS = 5  # feeds read in a dry run: it runs while the owner waits
FEED_TIMEOUT = 5.0  # seconds per feed, for the same reason
LOOKBACK = timedelta(days=3)  # a new beat's feeds: a few days give enough to choose from

Kind = Literal["real", "hypothetical"]


@dataclass(frozen=True)
class Sighting:
    """A real candidate from the dry run, ready to show: plain scraped text."""

    headline: str
    source: str | None  # who published it: an X handle, a feed's title, a site
    url: str | None
    published_at: datetime | None
    excerpt: str | None
    # The beat's own name for its source, for the trust rules: the X handle or the feed URL.
    source_ref: str | None = None


@dataclass(frozen=True)
class Found:
    sightings: list[Sighting]
    problems: list[str] = field(default_factory=list)


class Sweep(Protocol):
    """Finds real candidates for a profile. `DryRun` is the real one; tests pass their own."""

    def __call__(self, profile: BeatProfile, now: datetime) -> Found: ...


@dataclass
class Example:
    id: str
    kind: Kind
    headline: str
    source: str | None
    url: str | None
    published_at: str | None  # ISO 8601, UTC
    excerpt: str | None
    label: Label | None  # what the profile made of it (probe.classify or probe.hypothetical)
    slot: str | None  # the slot it bears on most
    source_ref: str | None = None
    reaction: Reaction | None = None
    reasons: list[str] = field(default_factory=list)
    follow_up: str | None = None  # the follow-up question its reaction raised, if any

    def story(self) -> ExampleStory:
        """As a model sees it: data only, without what the profile made of it."""
        return ExampleStory(self.id, self.kind, self.headline, self.source, self.excerpt,
                            self.published_at)  # fmt: skip

    def to_json(self) -> dict[str, Any]:
        return {k: v for k, v in self.__dict__.items() if v is not None}

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> "Example":
        return cls(
            data["id"],
            data["kind"],
            data["headline"],
            data.get("source"),
            data.get("url"),
            data.get("published_at"),
            data.get("excerpt"),
            data.get("label"),
            data.get("slot"),
            data.get("source_ref"),
            data.get("reaction"),
            list(data.get("reasons", [])),
            data.get("follow_up"),
        )


@dataclass(frozen=True)
class DryRun:
    """A scout sweep for a profile that stores nothing in the newsroom: its own in-memory
    database (evidence and the budget's usage both live and die there), no inbox, no desk, no
    writer, and no full-article fetches. `x`, `feeds` and `search` replace the live sources
    (tests); `offline` uses no network at all; `env` is where the keys are read (os.environ)."""

    offline: bool = False
    x: XSource | None = None
    feeds: FeedFetcher | None = None
    search: WebSearch | None = None
    env: Mapping[str, str] | None = None

    def __call__(self, profile: BeatProfile, now: datetime) -> Found:
        try:
            content = pack_from_profile(profile)
            pack = build_pack(Path("/"), content.source())
        except (ProfileError, BeatPackError) as exc:
            return Found([], [f"no trial sweep: the profile isn't a beat yet ({exc.problems[0]})"])
        engine = create_engine("sqlite://")  # in memory: gone when this returns
        try:
            migrate(engine)
            return self._sweep(pack, engine, now, _named(profile))
        finally:
            engine.dispose()

    def _sweep(self, pack: BeatPack, engine: Any, now: datetime, named: set[str]) -> Found:
        env = os.environ if self.env is None else self.env
        usage = UsageLedger(engine)  # the trial's own budget, in its own database
        slug, problems = pack.beat.beat, []
        x, search = self.x, self.search
        token, key = env.get("X_BEARER_TOKEN"), env.get("TAVILY_API_KEY")
        # Only what the owner named is read: never a handle or feed the model proposed.
        watch = [w for w in pack.sources.x_watchlist or [] if w.handle.casefold() in named]
        if x is None and not self.offline and token and watch:
            x = XApiSource(token, slug, MAX_X_READS, usage, now=lambda: now)
        if search is None and not self.offline and key and pack.sources.search_seeds:
            try:
                search = TavilySearch(key, slug, MAX_SEARCHES, usage, now=lambda: now)
            except SearchError as exc:
                problems.append(f"search: {exc}")
        feeds = self.feeds or (None if self.offline else HttpFeedFetcher(FEED_TIMEOUT))
        rss = [f for f in pack.sources.rss or [] if f.url.casefold() in named][:MAX_FEEDS]
        # Search seeds stay: they're phrases to search for, not accounts or addresses to read,
        # and a search result is only ever a lead (ADR 0015) inside the trial's own budget.
        sources = pack.sources.model_copy(update={"rss": rss or None, "x_watchlist": watch or None})
        store = EvidenceStore(engine)
        scout = Scout(sources, pack.index, store, x=x, feeds=feeds, search=search)
        result = scout.sweep(now - LOOKBACK, now)
        problems += result.errors
        feeds_by_host = {_host(f.url): f.url for f in pack.sources.rss or []}
        # Every item the sweep kept, not one per candidate: a beat's main entity can group a
        # whole sweep into one candidate, and each item is a story to react to on its own.
        found = [
            stored
            for ev in dict.fromkeys(e for c in result.candidates for e in c.evidence_ids)
            if (stored := store.get(ev)) is not None and stored.item.text.strip()
        ]
        found.sort(key=lambda s: s.item.published_at or s.fetched_at or now, reverse=True)
        sightings = [_sighting(s, feeds_by_host) for s in found[:MAX_CANDIDATES]]
        return Found(sightings, problems)


def _named(profile: BeatProfile) -> set[str]:
    """The X handles and feed URLs the owner named (not the model's unverified proposals),
    lower case."""
    sources = profile.sources.value
    if not sources:
        return set()
    feeds = {f.url.casefold() for f in sources.rss or [] if not f.unverified}
    return feeds | {w.handle.casefold() for w in sources.x_watchlist or [] if not w.unverified}


def find_examples(
    prober: Prober, profile: BeatProfile, sweep: Sweep, now: datetime
) -> tuple[list[Example], list[str]]:
    """About EXAMPLES examples to react to, and the problems met finding them. Never raises
    for a failed sweep or model: it falls back, and in the end returns what it has."""
    try:
        found = sweep(profile, now)
    except Exception as exc:  # a trial sweep failing must not stop the probe
        found = Found([], [f"the trial sweep failed: {exc}"])
    real = found.sightings[:MAX_CANDIDATES]
    # Sweep troubles only matter when they left nothing to show.
    problems = [] if real else list(found.problems)
    stories = [
        ExampleStory(f"c{i}", "real", s.headline, s.source, s.excerpt, _stamp(s.published_at))
        for i, s in enumerate(real, 1)
    ]
    labels: dict[str, Labelled] = {}
    if stories:
        try:
            labels = prober.classify(profile, stories)
        except ModelError as exc:  # unlabelled, they're still worth a reaction
            problems.append(f"the model couldn't sort the example stories: {exc}")
    chosen = pick_spread([s.id for s in stories], labels)
    examples = []
    for story_id in chosen:
        sighting = real[int(story_id[1:]) - 1]
        label = labels.get(story_id)
        examples.append(Example(
            "", "real", sighting.headline, sighting.source, sighting.url,
            _stamp(sighting.published_at), sighting.excerpt,
            label.label if label else None, label.slot if label else None, sighting.source_ref,
        ))  # fmt: skip
    missing = EXAMPLES - len(examples)
    if missing > 0:
        have = {lab: sum(e.label == lab for e in examples) for lab in LABEL_VALUES}
        try:
            imagined = prober.hypothetical(profile, still_needed(have, missing))
        except ModelError as exc:
            problems.append(f"the model couldn't write hypothetical examples: {exc}")
            imagined = []
        examples += [
            Example("", "hypothetical", i.headline, None, None, None, i.excerpt, i.label, i.slot)
            for i in imagined[:missing]
        ]
    for n, example in enumerate(examples, 1):
        example.id = f"e{n}"
    return examples, problems


def pick_spread(ids: list[str], labels: dict[str, Labelled], total: int = EXAMPLES) -> list[str]:
    """Not the best matches but a spread (docs/beat-probe.md, Which ten): SPREAD of each label,
    first come first, then any others to fill up to `total`. In the order given."""
    chosen: list[str] = []
    for label, count in SPREAD.items():
        chosen += [i for i in ids if (found := labels.get(i)) and found.label == label][:count]
    chosen += [i for i in ids if i not in chosen][: max(0, total - len(chosen))]
    return sorted(chosen[:total], key=ids.index)


def still_needed(have: dict[Label, int], missing: int) -> dict[Label, int]:
    """How many hypothetical examples of each label make up the spread: what SPREAD still
    lacks, trimmed or topped up (with unsures, the most informative) to `missing`."""
    need = {lab: max(0, SPREAD[lab] - have.get(lab, 0)) for lab in LABEL_VALUES}
    while sum(need.values()) > missing:
        biggest = max(LABEL_VALUES, key=lambda lab: need[lab])
        need[biggest] -= 1
    need["unsure"] += missing - sum(need.values())
    return need


def _sighting(lead: StoredEvidence, feeds_by_host: dict[str, str]) -> Sighting:
    item = lead.item
    text = " ".join(item.text.split())
    title = " ".join((item.title or "").split())
    excerpt: str | None
    if item.kind == "x_post" or not title:
        headline, excerpt = _cut(text, MAX_HEADLINE), _cut(text, MAX_EXCERPT)
    else:
        rest = text.removeprefix(title).strip()
        headline, excerpt = _cut(title, MAX_HEADLINE), _cut(rest, MAX_EXCERPT) or None
    ref = None
    if item.kind == "x_post":
        ref = item.source
    elif item.kind == "article":
        host = _host(item.url)
        ref = next((url for h, url in feeds_by_host.items() if h and (host == h or
                    host.endswith(f".{h}") or h.endswith(f".{host}"))), None)  # fmt: skip
    return Sighting(headline, item.source, item.url, item.published_at, excerpt, ref)


def _cut(text: str, limit: int) -> str:
    """At most `limit` characters, at a word break, marked when cut."""
    if len(text) <= limit:
        return text
    return text[: limit - 1].rsplit(" ", 1)[0].rstrip(" ,;:") + "…"


def _host(url: str) -> str:
    return (urllib.parse.urlsplit(url).hostname or "").removeprefix("www.")


def _stamp(moment: datetime | None) -> str | None:
    if moment is None:
        return None
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
