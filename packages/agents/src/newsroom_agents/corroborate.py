"""Corroboration (ADR 0030): before a story with only one outlet is written, look for the same
news at the beat's other known outlets.

First, articles the beat's feeds already brought in, published (or, undated, first read) in the
last few days, from another of its outlets, whose headline and lede name who the story is
about: free, and already read in full. Then, only if none is found and there's web search, one
search for the story's angle, limited to the hosts those outlets publish on: a feed's own host,
and the site behind a feed-only host (never a whole shared-hosting domain). Each hit on one
of those hosts is read in full (newsroom_agents.articles, checked against the outlet's own feed
address, with all its limits), kept only if its opening names who the story is about, and
stored as an article with that feed's trust. A hit anywhere else is ignored. At research depth
Deep, the perspective step's searches follow the angle's, each under the same limits, until two
outlets are added, every outlet the story lacked is found, or the budget is spent; at Quick,
nothing is searched (ADR 0060). Pure code, no model. What's found never makes a story better
sourced by itself: the verifier decides, claim by claim, whether each outlet states what the
story says (ADR 0027).
"""

import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Protocol

from newsroom_agents.articles import site
from newsroom_agents.scout import ArticleSource
from newsroom_agents.web_search import SearchError, SearchResult, WebSearch
from newsroom_memory.entities import EntityIndex
from newsroom_memory.evidence import EvidenceItem, EvidenceStore, StoredEvidence, Trust
from newsroom_schema.sources import Sources

MAX_ADDED = 2  # outlets added to one story
DAYS = 3  # how recent a corroborating report must be
MAX_QUERY_CHARS = 300
OPENING = 300  # an article's headline and lede: what it's about (ADR 0028)
_FEED_LABELS = frozenset({"feeds", "feed", "rss"})  # a feed-only host in front of the site


@dataclass(frozen=True)
class Corroboration:
    evidence_ids: tuple[str, ...]
    notes: tuple[str, ...]  # what didn't work, for the run's log
    searched: tuple[str, ...] = ()  # the searches that ran, in order


class Corroborates(Protocol):
    def find(
        self,
        angle: str,
        subjects: tuple[str, ...],
        have: list[StoredEvidence],
        now: datetime,
        exclude: frozenset[str] = frozenset(),
        searches: Callable[[], tuple[str, ...]] | None = None,
        search: bool = True,
    ) -> Corroboration: ...


@dataclass(frozen=True)
class _Outlet:
    feed_url: str
    trust: Trust


class Corroborator:
    def __init__(
        self,
        search: WebSearch | None,
        articles: ArticleSource | None,
        sources: Sources,
        index: EntityIndex,
        store: EvidenceStore,
    ) -> None:
        self._search, self._articles, self._index, self._store = search, articles, index, store
        # The beat's outlets that can be a second source, by site.
        self._outlets: dict[str, _Outlet] = {}
        # What the beat's feeds say each host is worth now (ADR 0073), every feed counted: a
        # host whose feeds disagree (a medium and a low tenant on one shared host) says nothing.
        self._host_trust: dict[str, set[Trust]] = {}
        self._site_trust: dict[str, set[Trust]] = {}  # every feed on a site: the most it's worth
        for feed in sources.rss or []:
            self._site_trust.setdefault(_site(feed.url), set()).add(feed.trust)
            if feed.trust != "low" and feed.full_text is not False:
                self._outlets.setdefault(_site(feed.url), _Outlet(feed.url, feed.trust))
            host = _host(feed.url)
            self._host_trust.setdefault(host, set()).add(feed.trust)
            label, _, rest = host.partition(".")
            if label in _FEED_LABELS and "." in rest:  # feeds.bbc.co.uk serves bbc.co.uk
                self._host_trust.setdefault(rest, set()).add(feed.trust)

    def find(
        self,
        angle: str,
        subjects: tuple[str, ...],
        have: list[StoredEvidence],
        now: datetime,
        exclude: frozenset[str] = frozenset(),
        searches: Callable[[], tuple[str, ...]] | None = None,
        search: bool = True,
    ) -> Corroboration:
        """At most MAX_ADDED articles from outlets the story lacks. `exclude`: evidence our
        stories already cite, which can't corroborate a new one. `searches`: gives the
        perspective step's searches (Deep, ADR 0060), called only once a search is about to
        run, so stored articles that suffice, or no search provider, cost no model call; they
        run after the angle's, each held to the same limits, until enough is found. `search`
        False (Quick): stored articles only."""
        owned = {_site(e.item.url) for e in have}
        wanted = [s for s in self._outlets if s not in owned]
        if not wanted:
            return Corroboration((), ())
        cutoff = now - timedelta(days=DAYS)
        hosts = self._hosts(wanted)
        stored = self._store.recent_articles(cutoff - timedelta(days=DAYS))
        recent = [self._rated(e) for e in stored  # as this beat rates the outlet
                  if (e.item.published_at or e.fetched_at or now) >= cutoff
                  and _site(e.item.url) in wanted]  # fmt: skip
        # First what the beat's feeds already brought in: free, and already read in full.
        found = [self._kept(e) for e in self._usable(recent, subjects, owned, wanted, exclude)]
        if found or not search or self._search is None or self._articles is None:
            return Corroboration(tuple(found), ())
        notes: list[str] = []
        searched: list[str] = []
        more = searches() if searches is not None else ()
        queries = dict.fromkeys(" ".join(q.split())[:MAX_QUERY_CHARS] for q in (angle, *more))
        for query in (q for q in queries if q):
            if len(found) >= MAX_ADDED or owned >= set(wanted):
                break  # enough, or every outlet it lacked is found: spend no more searches
            try:
                hits = self._search.search(query, DAYS, domains=sorted(set(hosts) - {""}))
            except SearchError as exc:  # out of budget, or the provider failed: stop searching
                notes.append(f"corroboration search: {exc}")
                break
            searched.append(query)
            self._take(hits, hosts, owned, wanted, subjects, exclude, found, notes, now)
        return Corroboration(tuple(found), tuple(notes), tuple(searched))

    def _take(
        self,
        hits: list[SearchResult],
        hosts: dict[str, str],
        owned: set[str],
        wanted: list[str],
        subjects: tuple[str, ...],
        exclude: frozenset[str],
        found: list[str],
        notes: list[str],
        now: datetime,
    ) -> None:
        """The hits from one search that corroborate, added to `found` (and their outlets to
        `owned`), up to MAX_ADDED."""
        assert self._articles is not None  # only searched with an article reader
        for hit in hits:
            outlet = hosts.get(_host(hit.url))
            if outlet is None or outlet in owned or len(found) >= MAX_ADDED:
                continue  # not a host one of the outlets publishes on (shared hosting, strangers)
            if (ev := self._store.by_url(hit.url)) is not None:
                # Stored already, its kind fixed (ADR 0015) and read as this beat rates it (ADR
                # 0073): an outlet's article can corroborate; a search lead stays a lead.
                stored = self._store.get(ev)
                stored = self._rated(stored) if stored else None
                if stored and self._usable([stored], subjects, owned, wanted, exclude):
                    found.append(self._kept(stored))
                continue
            try:
                text = self._articles.read(hit.url, self._outlets[outlet].feed_url)
            except Exception as exc:  # one outlet failing never stops the story
                notes.append(f"{hit.url}: article not read: {exc}")
                continue
            if not self._names(text[:OPENING], subjects):
                continue  # about something else, or a paywall
            # The page's own words only: never the search provider's title for it.
            item = EvidenceItem(hit.url, "article", self._outlets[outlet].trust, text, outlet,
                                None, hit.published_at)  # fmt: skip
            found.append(self._store.add(item, fetched_at=now))
            owned.add(outlet)

    def _rated(self, stored: StoredEvidence) -> StoredEvidence:
        """As this beat rates it now (ADR 0073): an article on a host the beat's feeds all rate
        the same takes that rating, up or down, so a change to its sources applies; anywhere
        else (no feed there, or feeds of different trust sharing it) the beat's stored rating,
        a lead if it never rated it, never above the most its feeds on the site give now. In
        memory: kept only if it corroborates."""
        item = stored.item
        if item.kind != "article" or not item.text.strip():
            return stored
        trusts = self._host_trust.get(_host(item.url), set())
        if len(trusts) == 1:
            (now,) = trusts
        else:  # never above what the beat's feeds on the site give now (a feed removed since)
            most = max(self._site_trust.get(_site(item.url), {"low"}), key=_RANK.__getitem__)
            now = min(item.trust, most, key=_RANK.__getitem__)
        return stored if item.trust == now else replace(stored, item=replace(item, trust=now))

    def _kept(self, used: StoredEvidence) -> str:
        """A stored article that corroborates: its rating, as this beat read it, kept as the
        beat's own (ADR 0073), so the story is checked with it."""
        self._store.rate(used.id, used.item.trust)
        return used.id

    def _usable(
        self,
        items: list[StoredEvidence],
        subjects: tuple[str, ...],
        owned: set[str],
        wanted: list[str],
        exclude: frozenset[str],
    ) -> list[StoredEvidence]:
        """Articles from wanted outlets the story lacks, not already cited, not low trust,
        whose opening names who the story is about. `owned` gains each outlet used."""
        out: list[StoredEvidence] = []
        for e in items:
            outlet = _site(e.item.url)
            if len(out) >= MAX_ADDED or outlet not in wanted or outlet in owned:
                continue
            if e.id in exclude or e.item.kind != "article" or e.item.trust == "low":
                continue
            if self._names(e.item.text[:OPENING], subjects):
                out.append(e)
                owned.add(outlet)
        return out

    def _hosts(self, wanted: list[str]) -> dict[str, str]:
        """host -> outlet: each wanted outlet's feed host, and the site behind a feed-only host
        (feeds.bbc.co.uk serves bbc.co.uk's news). Never a host learned from stored pages: on
        shared hosting another feed's pages, of another trust, live on sibling hosts."""
        hosts: dict[str, str] = {}
        for outlet in wanted:
            feed = _host(self._outlets[outlet].feed_url)
            hosts[feed] = outlet
            label, _, rest = feed.partition(".")
            if label in _FEED_LABELS and "." in rest:
                hosts.setdefault(rest, outlet)
        return hosts

    def _names(self, text: str, subjects: tuple[str, ...]) -> bool:
        """Does the text name who the story is about (two of its subjects, or its one)?"""
        named = {m.entity_id for m in self._index.find_mentions(text)}
        return len(named & set(subjects)) >= min(2, len(subjects))


_RANK: dict[Trust, int] = {"low": 0, "medium": 1, "high": 2}


def _host(url: str) -> str:
    return (urllib.parse.urlsplit(url).hostname or "").casefold().removeprefix("www.")


def _site(url: str) -> str:
    return site(urllib.parse.urlsplit(url).hostname or "")
