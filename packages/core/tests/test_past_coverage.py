"""Past coverage imported into memory (docs/memory.md Part 5; ADR 0078)."""

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from newsroom_core.beatpack import load_beat
from newsroom_core.home import open_home
from newsroom_core.past_coverage import MAX_ITEMS, CoverageImportError, import_coverage
from newsroom_memory.items import MemoryIndex
from newsroom_memory.recall import Recall

CITY_HALL = Path(__file__).parents[3] / "beats" / "examples" / "city-hall"
NOW = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)

FEED = """<?xml version="1.0"?>
<rss version="2.0"><channel><title>Metro Ledger</title>
<item><title>Council sets transit budget vote</title>
<link>https://metroledger.example/2025/vote</link>
<pubDate>Tue, 17 Jun 2025 10:00:00 GMT</pubDate>
<description>&lt;p&gt;Mayor Alvarez says the transit budget vote is set.&lt;/p&gt;
</description></item>
<item><title>Parks director named</title>
<link>https://metroledger.example/2025/parks</link>
<description>A new parks director starts Monday.</description></item>
<item><title>Bad link</title><link>javascript:alert(1)</link><description>x</description></item>
</channel></rss>"""


def _imported(home: Any) -> list[Any]:
    from sqlalchemy import select

    from newsroom_memory.tables import memory_items

    with home.engine.connect() as conn:
        ids = conn.execute(select(memory_items.c.id).where(memory_items.c.kind == "imported"))
        found = [int(i) for i in ids.scalars()]
    return [MemoryIndex(home.engine).get(i) for i in found]


def test_a_feed_file_becomes_labelled_memory(tmp_path: Path) -> None:
    home = open_home(tmp_path / "home")
    feed = tmp_path / "ledger.xml"
    feed.write_text(FEED, "utf-8")
    report = import_coverage(home, load_beat(CITY_HALL), str(feed), NOW)
    assert report.imported == 2 and any("javascript" in p for p in report.problems)
    items = {s.item.title: s.item for s in _imported(home)}
    vote = items["Council sets transit budget vote"]
    assert vote.beat == "city-hall" and vote.source == "Metro Ledger"
    assert vote.as_of == datetime(2025, 6, 17, 10, 0, tzinfo=UTC)
    assert "Mayor Alvarez says" in vote.text and "<p>" not in vote.text  # plain text
    assert "person/maria-alvarez" in vote.entities  # tagged through the beat's aliases
    assert items["Parks director named"].as_of is None  # undated stays undated
    assert vote.trust is None and not vote.cited


def test_importing_again_updates_never_duplicates(tmp_path: Path) -> None:
    home = open_home(tmp_path / "home")
    feed = tmp_path / "ledger.xml"
    feed.write_text(FEED, "utf-8")
    import_coverage(home, load_beat(CITY_HALL), str(feed), NOW)
    import_coverage(home, load_beat(CITY_HALL), str(feed), NOW)
    assert len(_imported(home)) == 2


def test_a_folder_of_markdown_text_and_html(tmp_path: Path) -> None:
    home = open_home(tmp_path / "home")
    folder = tmp_path / "archive"
    (folder / "2024").mkdir(parents=True)
    (folder / "2024" / "vote.md").write_text(
        "---\ntitle: The council votes on the transit budget\ndate: 2024-03-05\n---\n\n"
        "The full council voted 5-4.\n", "utf-8")  # fmt: skip
    (folder / "note.txt").write_text("Office hours move\n\nOkafor moves office hours.", "utf-8")
    (folder / "page.html").write_text(
        "<html><head><title>Library opens</title><script>evil()</script></head>"
        "<body><p>The library branch opens.</p></body></html>", "utf-8")  # fmt: skip
    (folder / "photo.jpg").write_bytes(b"\xff\xd8")  # not text: skipped
    report = import_coverage(home, load_beat(CITY_HALL), str(folder), NOW)
    assert report.imported == 3
    items = {s.item.title: s.item for s in _imported(home)}
    assert items["The council votes on the transit budget"].as_of == datetime(
        2024, 3, 5, tzinfo=UTC
    )
    assert "5-4" in items["The council votes on the transit budget"].text
    assert items["Office hours move"].text.startswith("Okafor moves")
    assert "evil" not in items["Library opens"].text and items["Library opens"].source == "archive"


def test_imported_coverage_is_found_but_only_informs(tmp_path: Path) -> None:
    """Our past copy was never checked by our verifier: found by memory search, labelled
    imported, never corroboration."""
    home = open_home(tmp_path / "home")
    feed = tmp_path / "ledger.xml"
    feed.write_text(FEED, "utf-8")
    import_coverage(home, load_beat(CITY_HALL), str(feed), NOW)
    [found] = [
        p
        for p in Recall(home.engine).search("transit budget vote", NOW, beat="city-hall")
        if p.kind == "imported"
    ]
    assert found.informs_only


def test_a_missing_source_and_the_cap(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = open_home(tmp_path / "home")
    with pytest.raises(CoverageImportError, match="no feed or folder"):
        import_coverage(home, load_beat(CITY_HALL), str(tmp_path / "nope"), NOW)
    folder = tmp_path / "many"
    folder.mkdir()
    for n in range(5):
        (folder / f"{n}.txt").write_text(f"Story {n}\n\nText {n}.", "utf-8")
    monkeypatch.setattr("newsroom_core.past_coverage.MAX_ITEMS", 3)
    report = import_coverage(home, load_beat(CITY_HALL), str(folder), NOW)
    assert report.imported == 3 and any("3" in p for p in report.problems)
    assert MAX_ITEMS == 2000


def test_untrusted_frontmatter_never_stops_an_import(tmp_path: Path) -> None:
    """Review (#239): a bad date, an alias, no closing ---, frontmatter that isn't a mapping, a
    byte-order mark: each file still comes in, with a real title, and none stops the rest."""
    home = open_home(tmp_path / "home")
    folder = tmp_path / "archive"
    folder.mkdir()
    files = {
        "a.txt": "First story\n\nIt came first.",
        "bad-date.md": "---\ntitle: Bad date\ndate: 2024-13-45\n---\nBody.",
        "alias.md": "---\na: &x [1, 2]\ntitle: *x\n---\nAliased title\n\nBody.",
        "open.md": "---\ntitle: never closed\nOpen frontmatter body.",
        "list.md": "---\n- a\n- b\n---\nList title\n\nBody.",
        "bom.md": "﻿---\ntitle: With a BOM\n---\nBody.",
    }
    for name, text in files.items():
        (folder / name).write_text(text, "utf-8")
    report = import_coverage(home, load_beat(CITY_HALL), str(folder), NOW)
    assert report.imported == 6
    titles = {s.item.title: s.item for s in _imported(home)}
    assert titles["Bad date"].as_of is None  # a date that isn't one: undated
    assert "Aliased title" in titles and "With a BOM" in titles and "List title" in titles
    assert "title: never closed" in titles  # the opening --- is never a title
    assert "---" not in titles


def test_a_feed_item_keeps_its_id_when_its_link_changes(tmp_path: Path) -> None:
    home = open_home(tmp_path / "home")
    feed = tmp_path / "ledger.atom"
    entry = ("<entry><id>tag:ledger,2025:vote</id><title>Vote set</title>"
             '<link href="{link}"/><updated>2025-06-17T10:00:00Z</updated>'
             '<content type="html">&lt;p&gt;The full story.&lt;/p&gt;</content>'
             "</entry>")  # fmt: skip
    for link in ("http://metroledger.example/vote", "https://metroledger.example/vote-2"):
        atom = ('<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom">'
                f"<title>Ledger</title>{entry.format(link=link)}</feed>")  # fmt: skip
        feed.write_text(atom, "utf-8")
        import_coverage(home, load_beat(CITY_HALL), str(feed), NOW)
    [item] = _imported(home)
    assert item.item.text == "The full story."  # Atom content, as plain text


def test_what_a_folder_never_reads(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = open_home(tmp_path / "home")
    folder = tmp_path / "archive"
    (folder / ".git").mkdir(parents=True)
    (folder / ".git" / "notes.txt").write_text("Hidden\n\nNever.", "utf-8")
    (folder / ".draft.md").write_text("Hidden draft", "utf-8")
    outside = tmp_path / "secret.txt"
    outside.write_text("Secret\n\nNever.", "utf-8")
    (folder / "linked.txt").symlink_to(outside)
    (folder / "big.txt").write_text("Big\n\n" + "x" * 2000, "utf-8")
    (folder / "ok.txt").write_text("Fine\n\nKept.", "utf-8")
    monkeypatch.setattr("newsroom_core.past_coverage.MAX_FILE_BYTES", 1000)
    report = import_coverage(home, load_beat(CITY_HALL), str(folder), NOW)
    assert report.imported == 1 and [s.item.title for s in _imported(home)] == ["Fine"]
    assert report.problems == ["skipped 'big.txt': too large"]


def test_a_feed_from_the_web_and_a_file_that_isnt_a_feed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = open_home(tmp_path / "home")
    fetched: list[str] = []

    def fetch(self: Any, url: str) -> bytes:
        fetched.append(url)
        return FEED.encode()

    monkeypatch.setattr("newsroom_core.past_coverage.HttpFeedFetcher.fetch", fetch)
    report = import_coverage(home, load_beat(CITY_HALL), "https://metroledger.example/feed", NOW)
    assert fetched == ["https://metroledger.example/feed"] and report.imported == 2
    page = tmp_path / "page.xml"
    page.write_text("<html><body>hi</body></html>", "utf-8")
    with pytest.raises(CoverageImportError, match="no feed items"):
        import_coverage(home, load_beat(CITY_HALL), str(page), NOW)
    huge = tmp_path / "huge.xml"
    huge.write_bytes(b"x" * 200)
    monkeypatch.setattr("newsroom_core.past_coverage.MAX_FILE_BYTES", 10)
    with pytest.raises(CoverageImportError, match="larger than"):
        import_coverage(home, load_beat(CITY_HALL), str(huge), NOW)


def test_what_an_import_skipped_is_said_at_most_fifty_times(tmp_path: Path) -> None:
    home = open_home(tmp_path / "home")
    items = "".join(f"<item><title>T{n}</title><link>javascript:{n}</link></item>"
                    for n in range(60))  # fmt: skip
    feed = tmp_path / "many.xml"
    feed.write_text(f'<?xml version="1.0"?><rss version="2.0"><channel><title>L</title>'
                    f"<item><title>Ok</title><link>https://l.example/1</link></item>{items}"
                    "</channel></rss>", "utf-8")  # fmt: skip
    report = import_coverage(home, load_beat(CITY_HALL), str(feed), NOW)
    assert report.imported == 1 and len(report.problems) == 51
    assert report.problems[-1] == "and 10 more skipped"


def test_an_empty_file_and_a_broken_feed_are_said(tmp_path: Path) -> None:
    home = open_home(tmp_path / "home")
    folder = tmp_path / "archive"
    folder.mkdir()
    (folder / "empty.txt").write_text("", "utf-8")
    (folder / "ok.txt").write_text("Fine\n\nKept.", "utf-8")
    report = import_coverage(home, load_beat(CITY_HALL), str(folder), NOW)
    assert report.imported == 1 and report.problems == ["skipped 'empty.txt': nothing in it"]
    broken = tmp_path / "broken.xml"
    broken.write_text('<?xml version="1.0"?><rss version="2.0"><channel><title>L</title>'
                      "<item><title>Ok</title><link>https://l.example/1</link></item>"
                      "<item><title>Cut off", "utf-8")  # fmt: skip
    report = import_coverage(home, load_beat(CITY_HALL), str(broken), NOW)
    assert report.imported >= 1 and any("isn't well formed" in p for p in report.problems)


def test_removing_a_beat_keeps_its_memory_for_when_it_comes_back(tmp_path: Path) -> None:
    """#294: like its stories and data files (ADR 0034), a removed beat's memory is kept on
    purpose, imported coverage included, and it's there again when the beat is imported again."""
    from newsroom_core.beats import BeatLibrary

    home = open_home(tmp_path / "home")
    library = BeatLibrary(home)
    library.import_folder(CITY_HALL, NOW)
    feed = tmp_path / "ledger.xml"
    feed.write_text(FEED, "utf-8")
    import_coverage(home, library.get("city-hall"), str(feed), NOW)
    assert library.remove("city-hall")
    assert len(_imported(home)) == 2
    # Removal is a mark on the beat's row (ADR 0034): memory keeps the beat's label meanwhile.
    removed = Recall(home.engine).search("transit budget vote", NOW, beat="city-hall")
    assert any(p.kind == "imported" for p in removed)
    library.import_folder(CITY_HALL, NOW)
    found = Recall(home.engine).search("transit budget vote", NOW, beat="city-hall")
    assert any(p.kind == "imported" for p in found)
