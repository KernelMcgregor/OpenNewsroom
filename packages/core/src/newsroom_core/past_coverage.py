"""Past coverage imported into memory (docs/memory.md Part 5, Interfaces; ADR 0078).

`newsroom memory import <beat> --from <feed or folder>`: a beat's earlier stories, published
somewhere else, so memory isn't empty on day one. A feed (an http(s) URL or a local file, RSS or
Atom) or a folder of Markdown, text and HTML files. Each item becomes a memory item of kind
`imported`: the beat's, as of its own date (undated when it has none), from the feed's title or
the folder's name, tagged with the entities it names through the beat's aliases.

Imported coverage is our past copy, never checked by our verifier: Recall only ever shows it as
informing, never as corroboration, it's never embedded (only what was used is), and no agent
cites it. Importing the same item again replaces what was kept (the ref is a hash of its link or
path), so a feed can be imported twice. Everything read is untrusted text, kept as data.
"""

import calendar
import hashlib
import os
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import feedparser
import yaml

from newsroom_agents.scout import HttpFeedFetcher, plain_text
from newsroom_core.beatpack import BeatPack
from newsroom_core.home import Home
from newsroom_core.safeyaml import safe_load
from newsroom_memory.items import MemoryIndex, MemoryItem

MAX_ITEMS = 2000  # what one import keeps
MAX_FILE_BYTES = 1024 * 1024  # a file in a folder; a feed has the fetcher's own cap
TEXT_SUFFIXES = {".md": "markdown", ".markdown": "markdown", ".txt": "text", ".html": "html",
                 ".htm": "html"}  # fmt: skip
FEED_SUFFIXES = {".xml", ".rss", ".atom"}
MAX_PROBLEMS = 50  # what one import says it skipped, then how many more
_TITLE = re.compile(r"<title\b[^>]*>(.*?)</title\s*>", re.IGNORECASE | re.DOTALL)


class CoverageImportError(ValueError):
    pass


@dataclass
class ImportReport:
    imported: int = 0
    problems: list[str] = field(default_factory=list)
    unsaid: int = 0  # problems past MAX_PROBLEMS, counted

    def note(self, problem: str) -> None:
        if len(self.problems) < MAX_PROBLEMS:
            self.problems.append(problem)
        else:
            self.unsaid += 1


@dataclass(frozen=True)
class _Piece:
    key: str  # its link or its path in the folder: what makes it the same item next time
    title: str
    text: str
    as_of: datetime | None


def import_coverage(home: Home, pack: BeatPack, source: str, now: datetime) -> ImportReport:
    """Import a feed or a folder of past coverage into the beat's memory."""
    if now.tzinfo is None:
        raise ValueError("pass a time with a time zone (UTC), not a naive datetime")
    source = source.strip()
    report = ImportReport()
    if source.startswith(("https://", "http://")):
        name, pieces = _feed(HttpFeedFetcher().fetch(source), source, report)
    else:
        path = Path(source).expanduser()
        if path.is_dir():
            name, pieces = path.resolve().name, _folder(path, report)
        elif path.is_file() and path.suffix.lower() in FEED_SUFFIXES:
            name, pieces = _feed(_read(path), path.name, report)
        else:
            raise CoverageImportError(f"no feed or folder at {source}")
    index = MemoryIndex(home.engine)
    beat = pack.beat.beat
    for piece in pieces:
        if report.imported >= MAX_ITEMS:  # what's past it is never read, so never counted
            report.note(f"stopped at {MAX_ITEMS} items: the rest weren't read; import them "
                        "separately")  # fmt: skip
            break
        if not (piece.title or piece.text):
            report.note(f"skipped {piece.key[:200]!r}: nothing in it")
            continue
        named = pack.index.find_mentions(f"{piece.title}\n{piece.text}")
        entities = tuple(dict.fromkeys(m.entity_id for m in named))
        ref = "imp_" + hashlib.sha256(f"{beat}\n{piece.key}".encode()).hexdigest()[:16]
        index.put(MemoryItem(kind="imported", ref=ref, beat=beat, title=piece.title,
                             text=piece.text, as_of=piece.as_of, source=name,
                             entities=entities), now)  # fmt: skip
        report.imported += 1
    if report.unsaid:
        report.problems.append(f"and {report.unsaid} more skipped")
    return report


def _feed(body: bytes, where: str, report: ImportReport) -> tuple[str, Iterator[_Piece]]:
    parsed = feedparser.parse(body)
    if not parsed.entries:
        raise CoverageImportError(f"{where} has no feed items this can read")
    if parsed.get("bozo"):  # read in part: say so, since items may be missing
        report.note(f"the feed isn't well formed, so some items may be missing: "
                    f"{str(parsed.get('bozo_exception', ''))[:200]}")  # fmt: skip
    name = plain_text(parsed.feed.get("title", "")) or where

    def pieces() -> Iterator[_Piece]:
        for entry in parsed.entries:
            link = entry.get("link") or ""
            if not link.startswith(("https://", "http://")):  # no javascript:, data:, ...
                report.note(f"skipped an item without a web link: {link[:80]!r}")
                continue
            stamp = entry.get("published_parsed") or entry.get("updated_parsed")
            when = datetime.fromtimestamp(calendar.timegm(stamp), UTC) if stamp else None
            content = entry.get("content") or []
            body = content[0].get("value", "") if content else entry.get("summary", "")
            # Its feed id when it has one: a link can change (https, a new slug) and the item
            # is still the same one
            key = str(entry.get("id") or link)
            yield _Piece(key, plain_text(entry.get("title", "")), plain_text(body), when)

    return name, pieces()


def _folder(root: Path, report: ImportReport) -> Iterator[_Piece]:
    """Its text files, in order, walked as they're read (an import stops at MAX_ITEMS, so a
    big tree is never listed whole); never a hidden folder or file, never a symlink."""
    for top, folders, files in os.walk(root):
        folders[:] = sorted(f for f in folders if not f.startswith("."))
        for name in sorted(files):
            path = Path(top) / name
            kind = TEXT_SUFFIXES.get(path.suffix.lower())
            if kind is None or name.startswith(".") or path.is_symlink() or not path.is_file():
                continue
            key = path.relative_to(root).as_posix()
            if path.stat().st_size > MAX_FILE_BYTES:
                report.note(f"skipped {key!r}: too large")
                continue
            yield _piece(kind, key, _read(path).decode("utf-8-sig", errors="replace"))


def _piece(kind: str, key: str, raw: str) -> _Piece:
    if kind == "markdown":
        return _markdown(key, raw)
    if kind == "html":
        return _html(key, raw)
    title, _, rest = raw.strip().partition("\n")
    return _Piece(key, title.strip(), rest.strip(), None)


def _markdown(key: str, raw: str) -> _Piece:
    """A Markdown file: its frontmatter's title and date when it has them, else its first
    heading or line. Frontmatter is untrusted: read without aliases, dates kept as written."""
    meta: dict[str, Any] = {}
    body = raw
    if raw.startswith("---"):
        _, _, rest = raw.partition("\n")
        body = rest  # never the opening line as a title, whatever follows
        head, sep, tail = rest.partition("\n---")
        if sep:  # closed: what follows is the body, whether the frontmatter reads or not
            body = tail.partition("\n")[2]
            try:
                loaded = safe_load(head)
            except (yaml.YAMLError, ValueError):
                loaded = None
            if isinstance(loaded, dict):
                meta = loaded
    body = body.strip()
    title = str(meta.get("title") or "").strip()
    if not title:
        first, _, rest = body.partition("\n")
        title, body = first.lstrip("# ").strip(), rest.strip()
    return _Piece(key, title, body, _when(meta.get("date")))


def _html(key: str, raw: str) -> _Piece:
    found = _TITLE.search(raw)
    title = plain_text(found[1]) if found else ""
    lower = raw.lower()
    body_at = lower.find("<body")
    body = raw[body_at:] if body_at >= 0 else raw
    return _Piece(key, title, plain_text(body), None)


def _when(value: Any) -> datetime | None:
    """A frontmatter date as a UTC time: a date is its midnight; anything else, undated."""
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day, tzinfo=UTC)
    if isinstance(value, str):
        try:
            return _when(date.fromisoformat(value.strip()[:10]))
        except ValueError:
            return None
    return None


def _read(path: Path) -> bytes:
    with path.open("rb") as handle:
        body = handle.read(MAX_FILE_BYTES * 5 + 1)
    if len(body) > MAX_FILE_BYTES * 5:
        raise CoverageImportError(f"{path.name} is larger than {MAX_FILE_BYTES * 5} bytes")
    return body
