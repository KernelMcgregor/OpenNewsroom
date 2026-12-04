"""The recall eval (docs/memory.md, Evals; ADR 0075): gold lists of what must come back for each
query on the example beat, among them a single-source post from two years ago that must surface
when both its entities are named. Each query is run three ways (entities only, keyword only,
both) and scored by recall@10 and MRR, so what each part of Recall adds stays visible; a case
passes when every gold item is in the first ten, both ways together. Code only, no model: it
runs in CI as a test too.
"""

import hashlib
from collections.abc import Sequence
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy import create_engine

from newsroom_agents.evals import CaseResult, Report
from newsroom_core.beatpack import load_beat
from newsroom_core.db_claims_eval import load_cases
from newsroom_memory import recall as recall_module
from newsroom_memory.db import migrate
from newsroom_memory.entities import EntityIndex
from newsroom_memory.items import MemoryIndex, MemoryItem
from newsroom_memory.recall import Recall
from newsroom_schema.entities import Entity

__all__ = ["MODES", "load_cases", "run_recall", "summary"]

NOW = datetime(2026, 12, 4, tzinfo=UTC)
BEAT = "city-hall"
CITY_HALL = Path(__file__).parents[4] / "beats" / "examples" / "city-hall"
MODES = ("entities", "keyword", "both")
TOP = 10


def run_recall(cases: list[dict[str, Any]], folder: Path) -> Report:
    engine = create_engine("sqlite://")
    migrate(engine)
    try:
        corpus = yaml.safe_load((folder / "corpus.yaml").read_text("utf-8"))
        index = MemoryIndex(engine)
        for raw in corpus["items"]:
            index.put(_item(raw), NOW)
        extra = [Entity.model_validate(e) for e in corpus.get("entities", [])]
        names = EntityIndex([*load_beat(CITY_HALL).entities, *extra])
        recall = Recall(engine)
        results = [_case(recall, names, c) for c in cases]
    finally:
        engine.dispose()
    return Report("recall", "code", cases_version(folder), results)


def _case(recall: Recall, names: EntityIndex, case: dict[str, Any]) -> CaseResult:
    try:
        query, gold = str(case["query"]), list(case["gold"])
        named = (list(case.get("entities") or [])
                 or [m.entity_id for m in names.find_mentions(query)] if case.get("names")
                 else list(case.get("entities") or []))  # fmt: skip
        runs = {
            "entities": recall.search("", NOW, beat=BEAT, entities=named, limit=TOP)
            if named else [],
            "keyword": recall.search(query, NOW, beat=BEAT, limit=TOP),
            "both": recall.search(query, NOW, beat=BEAT, limit=TOP,
                                  entities=[] if case.get("names") else named,
                                  names=names if case.get("names") else None),
        }  # fmt: skip
        scores = {mode: _score([p.ref for p in found], gold) for mode, found in runs.items()}
        missed = [g for g in gold if g not in [p.ref for p in runs["both"]]]
        failures = [f"not in the first {TOP}: {', '.join(missed)}"] if missed else []
        output = {"scores": scores, "found": {m: [p.ref for p in f] for m, f in runs.items()}}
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


def _item(raw: dict[str, Any]) -> MemoryItem:
    when = raw.get("as_of")
    as_of = (datetime(when.year, when.month, when.day, tzinfo=UTC)
             if isinstance(when, date) else None)  # fmt: skip
    return MemoryItem(
        kind=raw["kind"], ref=raw["ref"], beat=raw.get("beat"), title=raw.get("title", ""),
        text=raw["text"], as_of=as_of, source=raw.get("source"), trust=raw.get("trust"),
        sourcing=raw.get("sourcing"), claim_kind=raw.get("claim_kind"),
        cited=bool(raw.get("cited", False)), story_id=raw.get("story_id"),
        entities=tuple(raw.get("entities") or ()),
    )  # fmt: skip


def cases_version(folder: Path) -> str:
    hashed = hashlib.sha256()
    for path in [*sorted(folder.rglob("*.yaml")), Path(__file__),
                 Path(recall_module.__file__ or "")]:  # fmt: skip
        hashed.update(path.read_bytes())
    return hashed.hexdigest()[:12]
