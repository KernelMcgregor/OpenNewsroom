"""Embedders (ADR 0076): LiteLLM only (owner's decision, 2026-12-03), off unless a model is set,
and a fixed fake for CI. Keyword and entity recall never need one."""

import math
import sys
from types import SimpleNamespace
from typing import Any

import pytest

from newsroom_agents.embeddings import FakeEmbedder, LiteLLMEmbedder, open_embedder
from newsroom_agents.models import ModelError, ModelUnavailable


def cosine(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True))


def test_the_fake_is_fixed_unit_length_and_closer_for_shared_words() -> None:
    fake = FakeEmbedder(dims=64)
    assert fake.model == "fake/64"
    rematch, again, parks = fake.embed(["the title rematch is off", "Rematch off: the title",
                                        "parks crews plant trees"])  # fmt: skip
    assert fake.embed(["the title rematch is off"])[0] == rematch  # the same every time
    assert math.isclose(sum(x * x for x in rematch), 1.0, rel_tol=1e-6)
    assert cosine(rematch, again) > cosine(rematch, parks)
    assert fake.embed([""])[0] == [0.0] * 64  # no words: no direction


def test_litellm_embeds_in_batches_in_order(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[list[str]] = []

    def embedding(model: str, input: list[str], timeout: float) -> Any:
        assert timeout == 60.0  # a hung provider never holds a sweep up
        calls.append(list(input))
        return SimpleNamespace(data=[{"index": i, "embedding": [float(len(t)), 1.0]}
                                     for i, t in reversed(list(enumerate(input)))])  # fmt: skip

    monkeypatch.setitem(sys.modules, "litellm", SimpleNamespace(embedding=embedding))
    embedder = LiteLLMEmbedder("ollama/nomic-embed-text", batch=2)
    out = embedder.embed(["a", "bb", "ccc"])
    assert calls == [["a", "bb"], ["ccc"]]
    assert [v[0] for v in out] == [1.0, 2.0, 3.0]  # in the order asked, whatever came back
    assert embedder.model == "ollama/nomic-embed-text"


def test_a_provider_failure_is_unavailable_and_a_bad_reply_an_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def down(model: str, input: list[str], timeout: float) -> Any:
        raise RuntimeError("connection refused")

    monkeypatch.setitem(sys.modules, "litellm", SimpleNamespace(embedding=down))
    with pytest.raises(ModelUnavailable, match="connection refused"):
        LiteLLMEmbedder("ollama/x").embed(["a"])

    def short(model: str, input: list[str], timeout: float) -> Any:
        return SimpleNamespace(data=[])

    monkeypatch.setitem(sys.modules, "litellm", SimpleNamespace(embedding=short))
    with pytest.raises(ModelError, match="1 texts, 0 vectors"):
        LiteLLMEmbedder("ollama/x").embed(["a"])


def test_off_unless_a_model_is_set() -> None:
    assert open_embedder({}) is None
    assert open_embedder({"NEWSROOM_EMBEDDING_MODEL": "  "}) is None
    chosen = open_embedder({"NEWSROOM_EMBEDDING_MODEL": "openai/text-embedding-3-small"})
    assert isinstance(chosen, LiteLLMEmbedder) and chosen.model == "openai/text-embedding-3-small"
    fake = open_embedder({"NEWSROOM_EMBEDDING_MODEL": "fake/32"})
    assert isinstance(fake, FakeEmbedder) and fake.model == "fake/32"


def test_a_request_that_was_wrong_is_an_error_never_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class BadRequestError(Exception):
        pass

    def refused(model: str, input: list[str], timeout: float) -> Any:
        raise BadRequestError("input too long")

    monkeypatch.setitem(sys.modules, "litellm", SimpleNamespace(embedding=refused))
    with pytest.raises(ModelError) as caught:
        LiteLLMEmbedder("ollama/x").embed(["a"])
    assert not isinstance(caught.value, ModelUnavailable)
    assert open_embedder({"NEWSROOM_EMBEDDING_MODEL": "fake/0"}).__class__ is LiteLLMEmbedder


def test_the_fake_gives_text_with_no_words_a_direction() -> None:
    """Code review: a note that's only a dash or an emoji must still be embeddable."""
    dash, emoji = FakeEmbedder(16).embed(["—", "🥊"])
    assert any(dash) and any(emoji)


def test_a_wrong_model_or_key_is_a_setup_error(monkeypatch: pytest.MonkeyPatch) -> None:
    from newsroom_agents.embeddings import EmbedderSetupError

    class AuthenticationError(Exception):
        pass

    def denied(model: str, input: list[str], timeout: float) -> Any:
        raise AuthenticationError("bad key")

    monkeypatch.setitem(sys.modules, "litellm", SimpleNamespace(embedding=denied))
    with pytest.raises(EmbedderSetupError):
        LiteLLMEmbedder("openai/x").embed(["a"])


def test_a_search_waits_only_a_short_time_for_its_query_vector() -> None:
    """PR review: the search's own timeout reaches the embedder (a sweep's is 60 s)."""
    from newsroom_agents.embeddings import QUERY_TIMEOUT_S

    env = {"NEWSROOM_EMBEDDING_MODEL": "ollama/nomic-embed-text"}
    quick = open_embedder(env, timeout=QUERY_TIMEOUT_S)
    assert isinstance(quick, LiteLLMEmbedder) and quick.timeout == QUERY_TIMEOUT_S == 5.0
    sweep = open_embedder(env)
    assert isinstance(sweep, LiteLLMEmbedder) and sweep.timeout == 60.0
