"""Embedding what was used, after a sweep (docs/memory.md Part 1, keep everything, embed what
was used; ADR 0076). Never on the publish path: a sweep's stories are queued, and published or
not, before this runs, and nothing waits on it.

Under a newsroom-wide lock, so two beats' sweeps never embed the same items twice. At most
BATCH items a sweep. A provider that can't be reached stops it until the next sweep; an item it
refuses (too long, say) is skipped, and the rest go on.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime

from newsroom_agents.embeddings import Embedder
from newsroom_agents.models import ModelError, ModelUnavailable
from newsroom_core.home import Home
from newsroom_memory.vectors import VectorStore

BATCH = 100  # items a sweep: an archive catches up over a few sweeps, never holds one up


def embed_due(home: Home, embedder: Embedder, now: datetime, limit: int = BATCH) -> list[str]:
    """What was used and waits for this embedder's model, embedded: what happened, said. Empty
    when nothing waited, or another sweep is embedding now."""
    with _embed_lock(home) as held:
        if not held:
            return []
        store = VectorStore(home.engine)
        done, refused, said = 0, [], []
        for item in store.pending(embedder.model, limit=limit):
            try:
                vectors = embedder.embed(item.chunks)
                store.save(item.item_id, embedder.model, vectors, item.text_hash, now)
            except ModelUnavailable as exc:
                said.append(f"embedding: {embedder.model} can't be reached ({exc}); tried again "
                            "next sweep")  # fmt: skip
                break
            except (ModelError, ValueError) as exc:  # this item, not the provider
                refused.append(f"item {item.item_id}: {exc}")
                continue
            done += 1
        if done:
            said.insert(0, f"embedded {done} item{'s' if done != 1 else ''} in memory "
                           f"({embedder.model})")  # fmt: skip
        if refused:
            said.append(f"embedding: {len(refused)} refused ({'; '.join(refused[:3])})")
        return said


@contextmanager
def _embed_lock(home: Home) -> Iterator[bool]:
    """Held while the newsroom embeds; yields whether this process got it."""
    from newsroom_core.scheduler import _try_lock, _unlock

    folder = home.root / "locks"
    folder.mkdir(exist_ok=True)
    with (folder / "embed.lock").open("a+") as handle:
        if not _try_lock(handle):
            yield False
            return
        try:
            yield True
        finally:
            _unlock(handle)
