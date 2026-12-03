"""The supersession eval (docs/memory.md, Evals; ADR 0074): facts recorded in order on a fresh
ledger, then what must be current and what must be history. A fact replaced by a newer one is
history, never current; opposing opinions and attributed statements never invalidate each
other; a retracted fact is never current. Code only, no model: it runs in CI as a test too.
"""

import hashlib
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine

from newsroom_agents.evals import CaseResult, Report
from newsroom_core.db_claims_eval import load_cases
from newsroom_memory import claims as claims_module
from newsroom_memory.claims import Fact, FactLedger
from newsroom_memory.db import migrate

__all__ = ["load_cases", "run_supersession"]

NOW = datetime(2026, 12, 4, tzinfo=UTC)


def run_supersession(cases: list[dict[str, Any]], folder: Path) -> Report:
    return Report("supersession", "code", cases_version(folder), [_case(c) for c in cases])


def _case(case: dict[str, Any]) -> CaseResult:
    engine = create_engine("sqlite://")
    migrate(engine)
    ledger, ids = FactLedger(engine), dict[str, int]()
    try:
        for step in case["steps"]:
            if isinstance(step, str):
                ledger.retract(ids[step.split()[1]], NOW)
                continue
            story, kind, entity, key, value, day = step
            kept = ledger.record(Fact(story, 0, "mma", f"{entity} {key} {value}", kind, entity,
                                      key, str(value), datetime(2026, 11, int(day), tzinfo=UTC)),
                                 NOW)  # fmt: skip
            ids[story] = kept.id or 0
        current = sorted(f.story_id for f in ledger.current())
        failures = []
        # History from the ledger itself: every fact still kept, the closed ones as closed
        found = {s: ledger.get(i) for s, i in ids.items()}
        failures += [f"{s} was deleted" for s, row in found.items() if row is None]
        stored = {s: row for s, row in found.items() if row is not None}
        history = sorted(s for s, row in stored.items()
                         if row.expired_at is not None or row.retracted)  # fmt: skip
        failures += [f"{s} is closed with no end to when it was true"
                     for s, row in stored.items()
                     if row.superseded_by is not None and row.invalid_at is None]  # fmt: skip
        if current != sorted(case["current"]):
            failures.append(f"current {current}, expected {sorted(case['current'])}")
        if history != sorted(case["history"]):
            failures.append(f"history {history}, expected {sorted(case['history'])}")
        return CaseResult(case["name"], not failures, failures, {"current": current})
    except Exception as exc:  # a failed case fails; the eval goes on
        return CaseResult(case["name"], False, [f"error: {exc}"])
    finally:
        engine.dispose()


def cases_version(folder: Path) -> str:
    hashed = hashlib.sha256()
    claims = Path(claims_module.__file__ or "")
    for path in [*sorted(folder.rglob("*.yaml")), Path(__file__), claims]:
        hashed.update(path.read_bytes())
    return hashed.hexdigest()[:12]
