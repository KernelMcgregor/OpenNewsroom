"""The recall eval (docs/memory.md, Evals; ADR 0075): gold lists of what must come back for each
query on the example beat, among them a single-source post from two years ago that must surface
when both its entities are named. Each query is run three ways (entities only, keyword only,
both) and scored by recall@10 and MRR, so what each part of Recall adds stays visible. A case
passes when every gold item is in the first ten, both ways together, and each mode alone finds
(or, to prove the case hard, misses) what the case says; when what may only inform does, and
what should count does; and when no name is taken for another. Code only, no model: it runs in
CI as a test, on SQLite and (-m postgres) on Postgres.
"""

import hashlib
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy import Engine

from newsroom_agents.embeddings import Embedder, FakeEmbedder
from newsroom_agents.evals import CaseResult, Report
from newsroom_core.beatpack import load_beat
from newsroom_core.db_claims_eval import load_cases
from newsroom_memory import entities as entities_module
from newsroom_memory import items as items_module
from newsroom_memory import recall as recall_module
from newsroom_memory.db import create_engine, downgrade, migrate
from newsroom_memory.entities import EntityIndex
from newsroom_memory.items import MemoryIndex, MemoryItem
from newsroom_memory.recall import Recall
from newsroom_memory.tables import beat_evidence, evidence
from newsroom_memory.vectors import VectorStore
from newsroom_schema.entities import Entity

__all__ = ["MODES", "load_cases", "run_recall", "summary"]

NOW = datetime(2026, 12, 4, tzinfo=UTC)
BEAT = "city-hall"
CITY_HALL = Path(__file__).parents[4] / "beats" / "examples" / "city-hall"
MODES = ("entities", "keyword", "both", "meaning", "all")
FAKE = FakeEmbedder(64)  # fixed and offline (ADR 0076): CI never calls a model
TOP = 10


def run_recall(
    cases: list[dict[str, Any]],
    folder: Path,
    url: str = "sqlite://",
    embedder: Embedder = FAKE,
) -> Report:
    """On a fresh database (SQLite in memory; Postgres in the -m postgres test). `embedder`
    makes the meaning modes: the fixed fake in CI (hashed words: it can't show paraphrases), a
    real model in a live run."""
    engine = create_engine(url)
    downgrade(engine)
    migrate(engine)
    try:
        corpus = yaml.safe_load((folder / "corpus.yaml").read_text("utf-8"))
        _load(engine, corpus)
        _embed(engine, embedder)
        extra = [Entity.model_validate(e) for e in corpus.get("entities", [])]
        names = EntityIndex([*load_beat(CITY_HALL).entities, *extra])
        recall, meaning = Recall(engine), Recall(engine, embedder=embedder)
        results = [_case(engine, embedder, recall, meaning, names, c) for c in cases]
    finally:
        downgrade(engine)
        engine.dispose()
    return Report("recall", "code", cases_version(folder), results)


def _load(engine: Engine, corpus: dict[str, Any]) -> None:
    """The corpus into memory, the noise generated; evidence the beat rates gets its rating
    (and the evidence row a rating hangs on)."""
    raws = list(corpus["items"])
    for spec in corpus.get("noise", []):
        start = _day(spec["from"])
        assert start is not None
        for n in range(int(spec["count"])):
            raws.append({**spec, "ref": f"{spec['ref']}_{n}", "kind": "evidence",
                         "as_of": (start + timedelta(days=n)).date(),
                         "text": str(spec["text"]).format(n=n)})  # fmt: skip
    index = MemoryIndex(engine)
    with engine.begin() as conn:
        for raw in raws:
            if raw.get("rated"):
                conn.execute(evidence.insert().values(
                    id=raw["ref"], url=f"https://eval.example/{raw['ref']}", kind="article",
                    trust=raw["rated"], raw_text=raw["text"]))  # fmt: skip
                conn.execute(beat_evidence.insert().values(
                    beat=BEAT, evidence_id=raw["ref"], trust=raw["rated"]))  # fmt: skip
    for raw in raws:
        index.put(_item(raw), NOW)


def _embed(engine: Engine, embedder: Embedder) -> None:
    """The corpus's used items, embedded, as a sweep would."""
    store = VectorStore(engine)
    for item in store.pending(embedder.model, limit=10_000):
        store.save(item.item_id, embedder.model, embedder.embed(item.chunks), item.text_hash,
                   NOW)  # fmt: skip


def _nearest(engine: Engine, embedder: Embedder, query: str) -> list[str]:
    """Meaning alone: the used items nearest the query, by their refs."""
    near = VectorStore(engine).nearest(embedder.embed([query])[0], embedder.model, limit=TOP)
    stored = {s.id: s.item.ref for s in MemoryIndex(engine).load([i for i, _ in near])}
    return [stored[i] for i, _ in near if i in stored]


def _case(
    engine: Engine,
    embedder: Embedder,
    recall: Recall,
    meaning: Recall,
    names: EntityIndex,
    case: dict[str, Any],
) -> CaseResult:
    try:
        query, gold = str(case["query"]), list(case["gold"])
        if case.get("names"):  # resolved from the query, as Recall resolves them
            named = list(dict.fromkeys(m.entity_id for m in names.find_mentions(query)))
        else:
            named = list(case.get("entities") or [])
        runs = {
            "entities": recall.search("", NOW, beat=BEAT, entities=named, limit=TOP)
            if named else [],
            "keyword": recall.search(query, NOW, beat=BEAT, limit=TOP),
            "both": recall.search(query, NOW, beat=BEAT, limit=TOP,
                                  entities=[] if case.get("names") else named,
                                  names=names if case.get("names") else None),
            "all": meaning.search(query, NOW, beat=BEAT, limit=TOP,
                                  entities=[] if case.get("names") else named,
                                  names=names if case.get("names") else None),
        }  # fmt: skip
        found = {mode: [p.ref for p in results] for mode, results in runs.items()}
        found["meaning"] = _nearest(engine, embedder, query)
        scores = {mode: _score(refs, gold) for mode, refs in found.items()}
        failures = []
        for mode in ("both", "all"):  # meaning joining never pushes gold out
            missed = [g for g in gold if g not in found[mode]]
            if missed:
                failures.append(f"{mode}: not in the first {TOP}: {', '.join(missed)}")
        for mode, bounds in (case.get("modes") or {}).items():
            at10 = scores[mode]["recall@10"]
            if "min" in bounds and at10 < bounds["min"]:
                failures.append(f"{mode} alone: recall@10 {at10}, at least {bounds['min']}")
            if "max" in bounds and at10 > bounds["max"]:
                failures.append(f"{mode} alone: recall@10 {at10}, at most {bounds['max']}: "
                                "the case is too easy to show what the rest adds")  # fmt: skip
        both = {p.ref: p for p in runs["both"]}
        labelled = [*(case.get("informs_only") or []), *(case.get("counts") or [])]
        failures += [f"{r} not in the first {TOP}: its label can't be checked"
                     for r in labelled if r not in both]  # fmt: skip
        failures += [f"{r} counts as corroboration here: it may only inform"
                     for r in case.get("informs_only") or [] if r in both
                     and not both[r].informs_only]  # fmt: skip
        failures += [f"{r} only informs: it should count for {BEAT}"
                     for r in case.get("counts") or []
                     if r in both and both[r].informs_only]  # fmt: skip
        failures += [f"{r} found by entity links: a name was taken for another"
                     for r in case.get("not_by_entities") or []
                     if r in both and "entities" in both[r].found_by]  # fmt: skip
        output = {"scores": scores, "found": found}
        return CaseResult(str(case["name"]), not failures, failures, output)
    except Exception as exc:  # a failed case fails; the eval goes on
        return CaseResult(str(case.get("name", "?")), False, [f"error: {exc}"])


def _score(found: Sequence[str], gold: Sequence[str]) -> dict[str, float]:
    """recall@10: the share of gold items in the first ten; MRR: 1 / the rank of the first."""
    top = list(found)[:TOP]
    hits = [top.index(g) + 1 for g in gold if g in top]
    return {"recall@10": round(len(hits) / len(gold), 3) if gold else 1.0,
            "mrr": round(1 / min(hits), 3) if hits else 0.0}  # fmt: skip


def summary(report: Report) -> str:
    """Each mode's average recall@10 and MRR over the cases: what keyword and entity links add."""
    lines = []
    for mode in MODES:
        scored = [r.output["scores"][mode] for r in report.results if "scores" in r.output]
        if scored:
            at10 = sum(s["recall@10"] for s in scored) / len(scored)
            mrr = sum(s["mrr"] for s in scored) / len(scored)
            lines.append(f"{mode:>9}: recall@10 {at10:.2f}, MRR {mrr:.2f}")
    return "\n".join(lines)


def _day(when: Any) -> datetime | None:
    """A YAML date (as_of: 2026-11-24), or none at all; anything else is a corpus mistake."""
    if when is None:
        return None
    if not isinstance(when, date):
        raise ValueError(f"as_of {when!r} isn't a date (write it as 2026-11-24)")
    return datetime(when.year, when.month, when.day, tzinfo=UTC)


def _item(raw: dict[str, Any]) -> MemoryItem:
    as_of = _day(raw.get("as_of"))
    return MemoryItem(
        kind=raw["kind"], ref=raw["ref"], beat=raw.get("beat"), title=raw.get("title", ""),
        text=raw["text"], as_of=as_of, source=raw.get("source"), trust=raw.get("trust"),
        sourcing=raw.get("sourcing"), claim_kind=raw.get("claim_kind"),
        cited=bool(raw.get("cited", False)), story_id=raw.get("story_id"),
        entities=tuple(raw.get("entities") or ()),
    )  # fmt: skip


def cases_version(folder: Path) -> str:
    hashed = hashlib.sha256()
    measured = (recall_module, items_module, entities_module)  # Recall, its index, its names
    for path in [*sorted(folder.rglob("*.yaml")), Path(__file__),
                 *(Path(m.__file__ or "") for m in measured)]:  # fmt: skip
        hashed.update(path.read_bytes())
    return hashed.hexdigest()[:12]
