"""Embedding after the sweep (ADR 0076): what was used, under a newsroom-wide lock, never on the
publish path. A provider that can't be reached stops it until the next sweep; an item it
refuses is skipped, never blocking the rest."""

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from newsroom_agents.embeddings import FakeEmbedder
from newsroom_agents.models import ModelError, ModelUnavailable
from newsroom_core.embedding import embed_due
from newsroom_core.home import Home, open_home
from newsroom_memory.items import MemoryIndex, MemoryItem
from newsroom_memory.vectors import VectorStore

NOW = datetime(2026, 12, 4, tzinfo=UTC)


@pytest.fixture
def home(tmp_path: Path) -> Home:
    home = open_home(tmp_path / "home")
    index = MemoryIndex(home.engine)
    for n in range(3):
        index.put(MemoryItem(kind="story", ref=f"st_{n}", beat="mma", title=f"Story {n}",
                             text=f"the rematch, part {n}", as_of=NOW), NOW)  # fmt: skip
    index.put(MemoryItem(kind="evidence", ref="ev_uncited", beat="mma", title="",
                         text="never used", as_of=NOW), NOW)  # fmt: skip
    return home


def test_what_was_used_is_embedded_once(home: Home) -> None:
    said = embed_due(home, FakeEmbedder(16), NOW)
    assert said == ["embedded 3 items in memory (fake/16)"]
    assert VectorStore(home.engine).models() == {"fake/16": 3}
    assert embed_due(home, FakeEmbedder(16), NOW) == []  # nothing waits now


def test_a_provider_down_stops_until_the_next_sweep(home: Home) -> None:
    class Down:
        model = "remote/1"

        def embed(self, texts: Any) -> Any:
            raise ModelUnavailable("connection refused")

    said = embed_due(home, Down(), NOW)
    assert len(said) == 1 and "can't be reached" in said[0] and "connection refused" in said[0]
    assert VectorStore(home.engine).models() == {}


def test_an_item_the_provider_refuses_is_skipped_and_the_rest_go_on(home: Home) -> None:
    fake = FakeEmbedder(16)

    class Picky:
        model = "fake/16"

        def embed(self, texts: Any) -> Any:
            if any("part 0" in t for t in texts):
                raise ModelError("input refused")
            return fake.embed(texts)

    said = embed_due(home, Picky(), NOW)
    assert said[0] == "embedded 2 items in memory (fake/16)"
    assert "1 refused" in said[1] and "input refused" in said[1]


def test_another_sweep_embedding_now_is_left_to_it(home: Home) -> None:
    from newsroom_core.embedding import _embed_lock

    with _embed_lock(home) as held:
        assert held
        assert embed_due(home, FakeEmbedder(16), NOW) == []  # another sweep has it


def test_a_wrong_model_or_key_stops_at_once(home: Home) -> None:
    """Code review: a setup error is said as such, after one call; never blamed on items."""
    from newsroom_agents.embeddings import EmbedderSetupError

    calls: list[int] = []

    class Wrong:
        model = "remote/no-such-model"

        def embed(self, texts: Any) -> Any:
            calls.append(1)
            raise EmbedderSetupError("model not found")

    said = embed_due(home, Wrong(), NOW)
    assert len(calls) == 1 and "check the model name and its key" in said[0]


def test_refused_items_never_stop_the_rest(home: Home) -> None:
    """Code review: however many of the oldest are refused, the rest still embed."""
    fake = FakeEmbedder(16)

    class TooLong:
        model = "fake/16"

        def embed(self, texts: Any) -> Any:
            if any("part 0" in t or "part 1" in t for t in texts):
                raise ModelError("too long for this model")
            return fake.embed(texts)

    said = embed_due(home, TooLong(), NOW)
    assert said[0] == "embedded 1 item in memory (fake/16)" and "2 refused" in said[1]


def test_out_of_time_the_rest_wait(home: Home, monkeypatch: pytest.MonkeyPatch) -> None:
    import newsroom_core.embedding as embedding

    monkeypatch.setattr(embedding, "TIME_BUDGET_S", -1.0)
    said = embed_due(home, FakeEmbedder(16), NOW)
    assert said == ["embedding: out of time for this sweep; the rest next sweep"]
