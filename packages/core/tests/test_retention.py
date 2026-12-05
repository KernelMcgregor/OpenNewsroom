"""Retention for uncited X posts (docs/memory.md Part 1; ADR 0078; #297)."""

import os
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine, insert, select

from newsroom_core.home import open_home
from newsroom_core.retention import MONTHS_KEY, months_kept, trim_due, trim_uncited
from newsroom_memory.db import create_engine, downgrade, migrate
from newsroom_memory.evidence import EvidenceItem, EvidenceStore
from newsroom_memory.items import MemoryIndex
from newsroom_memory.tables import (
    assignments,
    evidence,
    stories,
    story_research,
    story_sources,
)

NOW = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)
OLD = NOW - timedelta(days=200)  # past six months


@pytest.fixture(params=["sqlite", pytest.param("postgres", marks=pytest.mark.postgres)])
def engine(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Engine]:
    if request.param == "sqlite":
        made = create_engine(f"sqlite:///{tmp_path / 'home.db'}")
        migrate(made)
        yield made
        made.dispose()
        return
    url = os.environ.get("TEST_DATABASE_URL", "")
    assert url, "TEST_DATABASE_URL must point at a throwaway Postgres + pgvector database"
    made = create_engine(url)
    downgrade(made)
    migrate(made)
    yield made
    made.dispose()


def post(engine: Engine, n: str, when: datetime = OLD, kind: str = "x_post") -> str:
    item = EvidenceItem(
        f"https://x.com/someone/status/{n}",
        kind,  # type: ignore[arg-type]
        "medium",
        f"post {n} about the transit budget vote",
        "@someone",
        None,
        when,
    )
    return EvidenceStore(engine, beat="city-hall").add(item, when)


def story(engine: Engine, story_id: str, status: str = "rejected") -> None:
    with engine.begin() as conn:
        conn.execute(insert(stories).values(
            id=story_id, beat="city-hall", type="brief", status=status, headline="h",
            created=OLD, frontmatter={}, body=""))  # fmt: skip


def text_of(engine: Engine, evidence_id: str) -> Any:
    with engine.connect() as conn:
        return conn.execute(
            select(evidence.c.raw_text).where(evidence.c.id == evidence_id)
        ).scalar()


def test_an_old_uncited_post_is_trimmed_and_everything_used_is_kept(engine: Engine) -> None:
    gone = post(engine, "1")
    recent = post(engine, "2", when=NOW - timedelta(days=20))
    article = post(engine, "3", kind="article")  # only X posts are trimmed
    sourced = post(engine, "4")  # a story of any status lists it, even a rejected one
    story(engine, "st_a")
    with engine.begin() as conn:
        conn.execute(insert(story_sources).values(story_id="st_a", evidence_id=sourced, position=0))
    noted = post(engine, "5")  # a research note names it
    story(engine, "st_b", "ready_to_write")
    with engine.begin() as conn:
        conn.execute(insert(story_research).values(
            story_id="st_b", created=OLD, notes={"sources": [{"id": noted}]},
            plan={"remembered": []}))  # fmt: skip
    offered = post(engine, "6")  # an assignment's pitch offers it
    with engine.begin() as conn:
        conn.execute(insert(assignments).values(
            id="as_1", beat="city-hall", topic="t", created=OLD, status="pitched",
            pitch={"evidence_ids": [offered]}))  # fmt: skip

    assert trim_uncited(engine, NOW, 6, dry_run=True) == [gone]
    assert text_of(engine, gone)  # a dry run changes nothing
    assert trim_uncited(engine, NOW, 6) == [gone]
    assert text_of(engine, gone) is None
    assert MemoryIndex(engine).find("evidence", gone) is None  # gone from memory too
    for kept in (recent, article, sourced, noted, offered):
        assert text_of(engine, kept), kept
        assert MemoryIndex(engine).find("evidence", kept) is not None
    assert trim_uncited(engine, NOW, 6) == []  # nothing twice
    # Fetched again, it's back as it was
    post(engine, "1", when=NOW)
    assert text_of(engine, gone)


def test_months_kept_is_off_unless_set_to_a_whole_number(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(MONTHS_KEY, raising=False)
    assert months_kept() is None
    for bad in ("", "0", "-3", "six", "121", "2.5"):
        monkeypatch.setenv(MONTHS_KEY, bad)
        assert months_kept() is None, bad
    monkeypatch.setenv(MONTHS_KEY, " 6 ")
    assert months_kept() == 6


def test_the_trim_runs_once_a_day_only_when_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = open_home(tmp_path / "home")
    gone = post(home.engine, "1")
    monkeypatch.delenv(MONTHS_KEY, raising=False)
    assert trim_due(home, NOW) == []  # off by default: nothing trimmed
    assert text_of(home.engine, gone)
    monkeypatch.setenv(MONTHS_KEY, "6")
    assert trim_due(home, NOW) == ["retention: trimmed 1 uncited X post older than 6 months"]
    again = post(home.engine, "7")
    assert trim_due(home, NOW + timedelta(hours=2)) == []  # once a day
    assert text_of(home.engine, again)
    assert trim_due(home, NOW + timedelta(days=1)) == [
        "retention: trimmed 1 uncited X post older than 6 months"]  # fmt: skip
