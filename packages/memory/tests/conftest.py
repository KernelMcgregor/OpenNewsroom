import os
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml
from sqlalchemy import Engine

from newsroom_memory.db import create_engine, downgrade
from newsroom_schema import Story

EXAMPLE = Path(__file__).parents[2] / "schema" / "examples" / "transit-budget-vote-delayed.md"


@pytest.fixture(params=["sqlite", pytest.param("postgres", marks=pytest.mark.postgres)])
def engine(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Engine]:
    """An empty database on each backend. The Postgres one is wiped before and after, so it
    must be a throwaway test database (TEST_DATABASE_URL), never a real ledger."""
    if request.param == "sqlite":
        url = f"sqlite:///{tmp_path / 'ledger.db'}"
    else:
        url = os.environ.get("TEST_DATABASE_URL", "")
        assert url, "TEST_DATABASE_URL must point at a throwaway Postgres + pgvector database"
    eng = create_engine(url)
    downgrade(eng)
    yield eng
    downgrade(eng)
    eng.dispose()


MakeStory = Callable[..., tuple[Story, str]]


@pytest.fixture
def make_story() -> MakeStory:
    """Build the example story (frontmatter, body), with optional field changes."""

    def make(**changes: Any) -> tuple[Story, str]:
        _, frontmatter, body = EXAMPLE.read_text().split("---\n", 2)
        data: dict[str, Any] = yaml.safe_load(frontmatter)
        data.update(changes)
        return Story.model_validate(data), body

    return make
