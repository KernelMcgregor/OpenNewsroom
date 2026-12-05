"""The scout: reads the beat's watchlist and feeds, stores what it finds as evidence, and
groups items into candidate events by the entities they name (spec: Sourcing, layer 1).

With an inbox (the beat's, from newsroom_memory.inbox), candidates are built from everything
in it that the desk hasn't decided on yet, not just from this read: re-reading a source makes
no second candidate, and evidence left over from a sweep cut short is picked up by the next.
Evidence the desk has already decided on (in the last day) joins a candidate about the same
entities as context, so a later post can corroborate one the desk skipped; on its own it never
makes a candidate.

For a new feed item that names the beat's entities, the scout reads the full article on the
feed's own site (ADR 0025, newsroom_agents.articles), falling back to the feed's teaser.

Pure code, no model: everything it reads is untrusted and goes into the evidence store as
data. Items that name none of the beat's entities are skipped. Items are grouped by who they are
about, the entities named in their headline and lede (everything they name, if the opening
names no one). Two items join when they share two of those, or one of them has only that one;
joined items form one candidate (ADR 0028). The
desk editor decides what the candidates are worth, splits any a common entity glued together,
and dedupes them against the ledger.
"""

import calendar
import json
import math
import urllib.parse
import urllib.request
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import Protocol

import feedparser
from jsonschema import Draft202012Validator
from pydantic import ValidationError

from newsroom_agents.web_search import SearchBudgetExceeded, WebSearch
from newsroom_memory.entities import EntityIndex
from newsroom_memory.evidence import EvidenceItem, EvidenceStore, Trust, evidence_id
from newsroom_memory.inbox import Inbox
from newsroom_schema import load_schema
from newsroom_schema.sources import Sources
from newsroom_schema.x_posts import XPosts

TRUST_ORDER: dict[Trust, int] = {"low": 0, "medium": 1, "high": 2}
MAX_FEED_BYTES = 5 * 1024 * 1024
# How much of an item's opening (headline and lede) says who it's about, for grouping.
SUBJECT_CHARS = 300
MAX_ARTICLES_PER_SWEEP = 20  # article pages read in one sweep (ADR 0025)
USER_AGENT = "newsroom/0.0 (+https://github.com/KernelMcgregor/OpenNewsroom)"


@dataclass(frozen=True)
class XPost:
    id: str
    handle: str
    text: str
    created_at: datetime

    @property
    def url(self) -> str:
        return f"https://x.com/{self.handle.removeprefix('@')}/status/{self.id}"


class XSource(Protocol):
    def posts(self, handles: list[str], since: datetime) -> list[XPost]: ...


class FeedFetcher(Protocol):
    def fetch(self, url: str) -> bytes: ...


class ArticleSource(Protocol):
    """Reads a feed item's article page on the feed's own site (newsroom_agents.articles)."""

    def read(self, url: str, feed_url: str) -> str: ...


@dataclass(frozen=True)
class Candidate:
    """A possible story: the entities it's about and the evidence that raised it."""

    entities: tuple[str, ...]  # who it's about: its items' subjects (ADR 0028)
    evidence_ids: tuple[str, ...]
    first_seen: datetime
    last_seen: datetime
    max_trust: Trust
    named: tuple[str, ...] = ()  # everyone its items name, subjects or not (for data rows)


@dataclass(frozen=True)
class SweepResult:
    candidates: list[Candidate]
    errors: list[str] = field(default_factory=list)
    x_complete: bool = False  # X was read in full, with no error or warning


class Scout:
    def __init__(
        self,
        sources: Sources,
        index: EntityIndex,
        store: EvidenceStore,
        x: XSource | None = None,
        feeds: FeedFetcher | None = None,
        inbox: tuple[Inbox, str] | None = None,
        search: WebSearch | None = None,
        articles: ArticleSource | None = None,
    ) -> None:
        self._sources = sources
        self._index = index
        self._store = store
        self._x = x
        self._feeds = feeds
        self._inbox = inbox  # the inbox and the beat it belongs to
        self._search = search
        self._articles = articles

    def sweep(
        self,
        since: datetime,
        now: datetime,
        feeds_since: datetime | None = None,
        inbox_since: datetime | None = None,
    ) -> SweepResult:
        """X since `since` and feeds since `feeds_since` (default `since`), grouped into
        candidates, oldest first. With an inbox, the candidates also take in anything left in it
        since `inbox_since` (default `since`)."""
        errors: list[str] = []
        x_items = self._x_items(since, errors)
        x_complete = self._x is not None and not errors
        items = [*x_items, *self._feed_items(feeds_since or since, now, errors),
                 *self._search_items(feeds_since or since, now, errors)]  # fmt: skip
        read: dict[str, datetime] = {}
        for item, seen in items:
            if mentions := self._mentions(item):  # kept in memory with what it names (ADR 0075)
                read.setdefault(self._store.add(item, fetched_at=now, entities=mentions), seen)
        context: list[str] = []
        if self._inbox is not None:
            inbox, beat = self._inbox
            inbox.add(beat, list(read), now)
            pending = inbox.pending(beat, inbox_since or since)
            context = inbox.considered_since(beat, inbox_since or since)
        else:
            pending = list(read)
        found: list[tuple[frozenset[str], datetime, str, Trust]] = []
        named: dict[str, set[str]] = {}
        for ev in [*pending, *context]:
            stored = self._store.get(ev)
            if stored is None:
                continue
            mentioned = self._subjects(stored.item)
            if not mentioned:  # the beat's entities changed since it was stored
                continue
            seen = read.get(ev) or _seen(stored.item.published_at, stored.fetched_at, now)
            found.append((frozenset(mentioned), seen, ev, stored.item.trust))
            named[ev] = self._mentions(stored.item)
        candidates = []
        new = set(pending)
        # Decided evidence is only context: a group needs something new to be a candidate.
        for group in (g for g in _connected(found) if any(f[2] in new for f in g)):
            candidates.append(
                Candidate(
                    entities=tuple(sorted(set().union(*(f[0] for f in group)))),
                    evidence_ids=tuple(
                        dict.fromkeys(ev for _, _, ev, _ in sorted(group, key=lambda f: f[1]))
                    ),
                    first_seen=min(f[1] for f in group),
                    last_seen=max(f[1] for f in group),
                    max_trust=max((f[3] for f in group), key=TRUST_ORDER.__getitem__),
                    named=tuple(sorted(set().union(*(named[f[2]] for f in group)))),
                )
            )
        candidates.sort(key=lambda c: (c.first_seen, c.entities))
        return SweepResult(candidates, errors, x_complete)

    def _stored(self, url: str) -> bool:
        """Fetched before (a row a story made before any fetch has no text yet)."""
        stored = self._store.get(evidence_id(url))
        return stored is not None and bool(stored.item.text)

    def _subjects(self, item: EvidenceItem) -> set[str]:
        """Who an item is about, for grouping: the entities its headline and lede name. A full
        article names many people in passing, and grouping by all of them would chain a whole
        beat into one candidate. An item whose opening names no one groups by everything."""
        head = self._mentions(replace(item, text=item.text[:SUBJECT_CHARS]))
        return head or self._mentions(item)

    def _mentions(self, item: EvidenceItem) -> set[str]:
        mentioned = {m.entity_id for m in self._index.find_mentions(item.text)}
        # A watched entity's own post is about it, named or not.
        if item.kind == "x_post" and item.source and (author := self._index.resolve(item.source)):
            mentioned.add(author)
        return mentioned

    def _x_items(
        self, since: datetime, errors: list[str]
    ) -> Iterable[tuple[EvidenceItem, datetime]]:
        handles = [w.handle for w in self._sources.x_watchlist or []]
        trust = {w.handle.casefold(): w.trust for w in self._sources.x_watchlist or []}
        if self._x is None or not handles:
            return []
        try:
            posts = self._x.posts(handles, since)
        except Exception as exc:  # a source failing must not stop the sweep
            errors.append(f"x: {exc}")
            return []
        errors += [f"x: {w}" for w in getattr(self._x, "warnings", [])]
        return [
            (
                EvidenceItem(
                    url=p.url,
                    kind="x_post",
                    trust=trust[p.handle.casefold()],
                    text=p.text,
                    source=p.handle,
                    published_at=p.created_at,
                ),
                p.created_at,
            )
            for p in posts
            if p.handle.casefold() in trust and p.created_at >= since
        ]

    def _search_items(
        self, since: datetime, now: datetime, errors: list[str]
    ) -> list[tuple[EvidenceItem, datetime]]:
        """The beat's search seeds. Results are low-trust leads from sites we don't know."""
        if self._search is None:
            return []
        days = max(1, math.ceil((now - since).total_seconds() / 86400))
        # Sites we read directly own their URLs: a search hit must not get there first and be
        # stored (for good) as a low-trust snippet of them.
        # A feed claims its own host and subdomains, never a parent: news.co.uk can't claim co.uk.
        claimed = {"x.com", "twitter.com", *(_host(f.url) for f in self._sources.rss or [])}
        items = []
        for seed in self._sources.search_seeds or []:
            try:
                results = self._search.search(seed, days)
            except Exception as exc:  # a failing search must not stop the sweep
                errors.append(f"search {seed!r}: {exc}")
                if isinstance(exc, SearchBudgetExceeded):
                    break
                continue
            for r in results:
                host = _host(r.url)
                if r.published_at is None or r.published_at < since or not host:
                    continue  # undated: no telling whether it's news
                if any(host == c or host.endswith(f".{c}") for c in claimed):
                    continue
                title, snippet = _plain(r.title), _plain(r.content)
                text = f"{title}\n\n{snippet}" if snippet else title
                if not text:
                    continue
                # A lead, never a source: the verifier checks no quote against it and doesn't
                # count it for the sourcing rule (ADR 0015). It can still raise a candidate.
                item = EvidenceItem(url=r.url, kind="search_result", trust="low", text=text,
                                    source=host, title=title or None,
                                    published_at=r.published_at)  # fmt: skip
                items.append((item, _seen(r.published_at, None, now)))
        return items

    def _feed_items(
        self, since: datetime, now: datetime, errors: list[str]
    ) -> list[tuple[EvidenceItem, datetime]]:
        if self._feeds is None:
            return []
        items = []
        fetches = 0  # article pages read this sweep (ADR 0025)
        for feed in self._sources.rss or []:
            try:
                parsed = feedparser.parse(self._feeds.fetch(feed.url))
            except Exception as exc:  # one bad feed must not stop the sweep
                errors.append(f"{feed.url}: {exc}")
                continue
            source = parsed.feed.get("title") or feed.url
            for entry in parsed.entries:
                link = entry.get("link") or ""
                if not link.startswith(("https://", "http://")):  # no javascript:, data:, ...
                    continue
                stamp = entry.get("published_parsed") or entry.get("updated_parsed")
                published = datetime.fromtimestamp(calendar.timegm(stamp), UTC) if stamp else None
                if published is not None and published < since:
                    continue
                title = _plain(entry.get("title", ""))
                summary = _plain(entry.get("summary", ""))
                text = f"{title}\n\n{summary}" if summary else title
                item = EvidenceItem(
                    url=link,
                    kind="article",
                    trust=feed.trust,
                    text=text,
                    source=source,
                    title=title or None,
                    published_at=published,
                )
                # The full article, for a new item on the beat: the teaser rarely holds the
                # facts and quotes. A stored URL keeps its first version, so it's never refetched.
                if (
                    self._articles is not None
                    and feed.full_text is not False
                    and fetches < MAX_ARTICLES_PER_SWEEP
                    and self._mentions(item)
                    and not self._stored(link)
                ):
                    fetches += 1
                    try:
                        article = self._articles.read(link, feed.url)
                    except Exception as exc:  # the teaser is still worth having
                        errors.append(f"{link}: article not read: {exc}")
                    else:
                        # The page's own words, past its headline, must name the beat: a
                        # paywall or a swapped page doesn't replace the feed's own teaser.
                        own = _without(article, title)
                        if self._mentions(replace(item, text=own)):
                            item = replace(item, text=f"{title}\n\n{own}" if title else own)
                # Undated or future-dated: treat as seen now. The desk dedupes repeats against
                # the ledger.
                seen = published if published is not None and published <= now else now
                items.append((item, seen))
        return items


def _without(article: str, title: str) -> str:
    """The article's paragraphs, less any that just repeat the headline."""
    headline = " ".join(title.casefold().split())
    return "\n\n".join(
        p for p in article.split("\n\n") if " ".join(p.casefold().split()) != headline
    )


def _host(url: str) -> str:
    """The site a URL is on, without a leading www.: who owns a search hit."""
    return (urllib.parse.urlsplit(url).hostname or "").removeprefix("www.")


def _seen(published: datetime | None, fetched: datetime | None, now: datetime) -> datetime:
    """When an item counts as seen: published, unless undated or future-dated."""
    if published is not None and published <= now:
        return published
    return fetched or now


def _connected[T: tuple[frozenset[str], datetime, str, Trust]](found: list[T]) -> list[list[T]]:
    """Group items about the same thing, directly or through other items (union-find). Two
    items are about the same thing when they share two of their subjects, or the only subject
    one of them has: one name in common between two multi-subject items (a fighter, a council
    member who's in everything) would chain a whole beat into one candidate."""
    parent = list(range(len(found)))

    def root(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i, (a, *_rest) in enumerate(found):
        for j in range(i):
            b = found[j][0]
            if a and b and len(a & b) >= min(2, len(a), len(b)):
                parent[root(i)] = root(j)
    groups: dict[int, list[T]] = defaultdict(list)
    for i, item in enumerate(found):
        groups[root(i)].append(item)
    return list(groups.values())


class FixtureXSource:
    """Recorded posts from a JSON file (x_posts.schema.json), until the live X client."""

    def __init__(self, path: Path) -> None:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ValueError(f"{path.name}: {exc}") from exc
        errors = list(Draft202012Validator(load_schema("x_posts")).iter_errors(data))
        if errors:
            where = ".".join(map(str, errors[0].absolute_path)) or "<root>"
            raise ValueError(f"{path.name}: {where}: {errors[0].message}")
        try:
            records = XPosts.model_validate(data).root
        except ValidationError as exc:
            raise ValueError(f"{path.name}: {exc}") from exc
        self._posts = [XPost(r.id, r.handle, r.text, r.created_at) for r in records]

    def posts(self, handles: list[str], since: datetime) -> list[XPost]:
        wanted = {h.casefold() for h in handles}  # X handles are case-insensitive
        return [p for p in self._posts if p.handle.casefold() in wanted and p.created_at >= since]

    def search(self, topic: str, since: datetime) -> list[XPost]:
        """Offline topic search (assignments): recorded posts naming any of the topic's words
        of four or more letters. Dates aren't checked: recorded posts are always "recent"."""
        words = {w.casefold().strip(".,!?\"'") for w in topic.split() if len(w) >= 4}
        return [
            p for p in self._posts if words & {w.casefold().strip(".,!?") for w in p.text.split()}
        ]


class HttpFeedFetcher:
    """Fetches a feed with a timeout and a size cap. Feeds come from the user's own beat
    config, so redirects are followed and private addresses aren't blocked; anything that
    fetches URLs found in scraped content needs stricter rules."""

    def __init__(self, timeout: float = 15.0) -> None:
        self._timeout = timeout

    def fetch(self, url: str) -> bytes:
        if not url.startswith(("https://", "http://")):
            raise ValueError("only http(s) feeds are fetched")
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(request, timeout=self._timeout) as response:
            body: bytes = response.read(MAX_FEED_BYTES + 1)
        if len(body) > MAX_FEED_BYTES:
            raise ValueError(f"feed is larger than {MAX_FEED_BYTES} bytes")
        return body


class _TextOnly(HTMLParser):
    """Collects text, skipping what's inside <script> and <style>: never content."""

    _SKIP = frozenset({"script", "style"})

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skipping = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self._SKIP:
            self._skipping += 1

    def handle_endtag(self, tag: str) -> None:
        if tag in self._SKIP and self._skipping:
            self._skipping -= 1

    def handle_data(self, data: str) -> None:
        if not self._skipping:
            self.parts.append(data)


def plain_text(html: str) -> str:
    """Text without markup or extra whitespace, never what's inside <script> or <style>."""
    return _plain(html)


def _plain(html: str) -> str:
    """Text without markup or extra whitespace. Feeds put HTML in titles and summaries."""
    parser = _TextOnly()
    parser.feed(html)
    parser.close()
    return " ".join("".join(parser.parts).split())
