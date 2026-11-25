"""Slice 2 done-when: a hand-written story file validates, saves to the ledger and reloads
identically (docs/build-plan.md)."""

import os
from pathlib import Path

import pytest

from newsroom_core.storyfile import StoryFile, load_story, render_story
from newsroom_memory.db import create_engine, downgrade, migrate
from newsroom_memory.ledger import StoryLedger

EXAMPLE = Path(__file__).parents[1] / "packages/schema/examples/transit-budget-vote-delayed.md"


@pytest.mark.parametrize(
    "backend", ["sqlite", pytest.param("postgres", marks=pytest.mark.postgres)]
)
def test_story_file_to_ledger_and_back(backend: str, tmp_path: Path) -> None:
    if backend == "sqlite":
        url = f"sqlite:///{tmp_path / 'ledger.db'}"
    else:
        url = os.environ.get("TEST_DATABASE_URL", "")
        assert url, "TEST_DATABASE_URL must point at a throwaway Postgres + pgvector database"
    engine = create_engine(url)
    downgrade(engine)
    migrate(engine)
    try:
        story = load_story(EXAMPLE)
        StoryLedger(engine).save(story.frontmatter, story.body)
        stored = StoryLedger(engine).get(story.frontmatter.id)
        assert stored is not None
        reloaded = StoryFile(frontmatter=stored.frontmatter, body=stored.body)
        assert render_story(reloaded) == EXAMPLE.read_text()
    finally:
        downgrade(engine)
        engine.dispose()
