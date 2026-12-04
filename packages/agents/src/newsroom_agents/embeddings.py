"""Embedders for meaning search (docs/memory.md Part 2, embeddings are optional; ADR 0076).

LiteLLM only (owner's decision, 2026-12-03): no bundled model and no new dependency; a local
model goes through LiteLLM too (for example "ollama/nomic-embed-text"). Off unless
NEWSROOM_EMBEDDING_MODEL is set: keyword and entity recall always work without one, offline and
on the Claude Code backend, which has no embeddings. "fake/N" is a fixed embedder for tests and
the recall eval in CI: hashed words, so texts that share words are near, never paraphrases.
"""

import hashlib
import math
import os
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from newsroom_agents.models import ModelError, ModelUnavailable

_WORD = re.compile(r"[^\W_]+")
# LiteLLM's errors for a setup that's wrong (no such model, a bad key): nothing will embed
_SETUP = frozenset({"NotFoundError", "AuthenticationError", "PermissionDeniedError"})
# ... and for one request that was wrong (too long, say): that item, not the rest
_REFUSED = frozenset({"BadRequestError", "ContextWindowExceededError",
                      "UnprocessableEntityError"})  # fmt: skip


class EmbedderSetupError(ModelError):
    """The model name, its key or its permissions are wrong: no item will embed until fixed."""


class Embedder(Protocol):
    @property
    def model(self) -> str:
        """What made a vector: recorded with it, so a change re-embeds."""
        ...

    def embed(self, texts: Sequence[str]) -> list[list[float]]: ...


@dataclass(frozen=True)
class FakeEmbedder:
    """Fixed and offline: each lower-cased word hashed into one of `dims` slots, unit length."""

    dims: int = 64

    @property
    def model(self) -> str:
        return f"fake/{self.dims}"

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        return [self._one(text) for text in texts]

    def _one(self, text: str) -> list[float]:
        vector = [0.0] * self.dims
        # Words; text with none (a dash, an emoji) by its characters, so it still has a direction
        for word in _WORD.findall(text.lower()) or [c for c in text if not c.isspace()]:
            slot = int.from_bytes(hashlib.sha256(word.encode()).digest()[:4], "big")
            vector[slot % self.dims] += 1.0
        norm = math.sqrt(sum(x * x for x in vector))
        return [x / norm for x in vector] if norm else vector


@dataclass(frozen=True)
class LiteLLMEmbedder:
    """Any embedding model LiteLLM reaches, local or hosted, with its keys in the environment."""

    model: str
    batch: int = 32
    timeout: float = 60.0  # a hung provider is "unavailable", never a sweep held up

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        try:
            import litellm
        except ImportError as exc:
            raise ModelUnavailable("install the litellm extra: uv sync --extra litellm") from exc
        out: list[list[float]] = []
        for start in range(0, len(texts), self.batch):
            part = list(texts[start : start + self.batch])
            try:
                response = litellm.embedding(model=self.model, input=part, timeout=self.timeout)
            except Exception as exc:  # provider errors come in many types
                kinds = {k.__name__ for k in type(exc).__mro__}
                if _SETUP & kinds:
                    raise EmbedderSetupError(f"embed: {self.model}: {exc}") from exc
                if _REFUSED & kinds:  # this request was wrong: never "retry later"
                    raise ModelError(f"embed: {self.model}: {exc}") from exc
                raise ModelUnavailable(f"embed: {self.model}: {exc}") from exc
            out += _in_order(response, len(part), self.model)
        return out


def _in_order(response: Any, asked: int, model: str) -> list[list[float]]:
    """The reply's vectors in the order the texts were asked, whatever order they came back."""
    data = list(getattr(response, "data", None) or [])
    if len(data) != asked:
        raise ModelError(f"embed: {model}: {asked} texts, {len(data)} vectors")
    try:
        ordered = sorted(data, key=lambda d: int(_field(d, "index")))
        return [[float(x) for x in _field(d, "embedding")] for d in ordered]
    except (KeyError, TypeError, ValueError) as exc:
        raise ModelError(f"embed: {model}: a reply that isn't vectors: {exc}") from exc


def _field(entry: Any, name: str) -> Any:
    return entry[name] if isinstance(entry, Mapping) else getattr(entry, name)


QUERY_TIMEOUT_S = 5.0  # a search waits this long for its query's vector, then goes without


def open_embedder(env: Mapping[str, str] | None = None, timeout: float = 60.0) -> Embedder | None:
    """The embedder the user set (NEWSROOM_EMBEDDING_MODEL), or None: meaning search is off.
    `timeout`: a sweep's 60 seconds, or QUERY_TIMEOUT_S for a search a person waits on."""
    env = os.environ if env is None else env
    model = env.get("NEWSROOM_EMBEDDING_MODEL", "").strip()
    if not model:
        return None
    if re.fullmatch(r"fake/[1-9]\d*", model):
        return FakeEmbedder(int(model.split("/")[1]))
    return LiteLLMEmbedder(model, timeout=timeout)
