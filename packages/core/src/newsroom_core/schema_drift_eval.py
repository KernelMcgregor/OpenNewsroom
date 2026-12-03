"""The schema-drift eval (docs/memory.md, Evals; ADR 0072): changes made to the city-hall
fixture under an answer a story already cites. Every change must be found and kept for review,
and the gate's read of the answer must hold the claim: gone when it can't run, review when a
person must confirm it. Code only, no model: it runs in CI as a test too.

It lives in core, like the db-claims eval, because it needs a real home with a connection.
"""

import hashlib
import sqlite3
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import yaml

from newsroom_agents.evals import CaseResult, Report
from newsroom_core.connections import Connections
from newsroom_core.home import open_home
from newsroom_core.queries import BeatQueries
from newsroom_memory.beats import BeatRecords, BeatRow
from newsroom_schema.connection import Connection

FIXTURE = Path(__file__).resolve().parents[4] / "beats/examples/city-hall/data/city-hall.sql"
CONFIRMED = {
    "members": ("records", "council members", {"name": "full name", "ward": "council ward"}),
    "votes": ("records", "council votes", {"title": "what was voted on", "result": "outcome"}),
}


def load_cases(folder: Path) -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []
    for path in sorted((folder / "cases").glob("*.yaml")):
        cases += yaml.safe_load(path.read_text("utf-8"))
    return cases


def run_schema_drift(cases: list[dict[str, Any]], folder: Path) -> Report:
    return Report("schema-drift", "code", cases_version(folder), [_case(c) for c in cases])


def _case(case: dict[str, Any]) -> CaseResult:
    now = datetime.now(UTC)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        db = root / "hall.db"
        with sqlite3.connect(db) as conn:
            conn.executescript(FIXTURE.read_text())
        home = open_home(root / "home")
        try:
            connections = Connections(home)
            connections.add(Connection(name="hall", kind="sqlite", path=str(db)), None, now)
            connections.read_schema("hall", now)
            connections.set_sampling("hall", True, now)
            for table, (kind, about, columns) in CONFIRMED.items():
                connections.describe("hall", table, now, kind=kind, description=about)
                for column, meaning in columns.items():
                    connections.describe("hall", f"{table}.{column}", now, meaning=meaning)
            BeatRecords(home.engine).save(BeatRow("city-hall", {}, {}, [], ""), now)
            connections.attach("hall", "city-hall", now)
            queries = BeatQueries(home, "city-hall")
            answer = queries.ask("hall", case["query"], now).answer
            (before,) = queries.recheck([answer], now).values()
            failures = [f"before the change: {r}" for r in before.review] + (
                [f"before the change: gone ({before.gone})"] if before.gone else [])  # fmt: skip
            with sqlite3.connect(db) as conn:
                conn.executescript(case["change"])
            later = now + timedelta(minutes=1)
            (after,) = queries.recheck([answer], later).values()
            found: dict[str, set[str]] = {}
            for change in connections.changes("hall", open_only=True):
                for kind, names in change.changes.items():
                    found.setdefault(kind, set()).update(names)
            for kind, names in case["found"].items():
                missing = set(names) - found.get(kind, set())
                if missing:
                    failures.append(f"not found as {kind}: {', '.join(sorted(missing))}")
            gate = "gone" if after.gone else "review" if after.review else "pass"
            if gate != case["gate"]:
                failures.append(f"the gate said {gate}, expected {case['gate']}")
            touched = any("structure changed under" in r for r in after.review)
            if "touched" in case and touched != case["touched"]:
                failures.append(f"touched {touched}, expected {case['touched']}")
            output = {"gate": gate, "gone": after.gone, "review": list(after.review),
                      "found": {k: sorted(v) for k, v in found.items()}}  # fmt: skip
            return CaseResult(case["name"], not failures, failures, output)
        except Exception as exc:  # a failed case fails; the eval goes on
            return CaseResult(case["name"], False, [f"error: {exc}"])
        finally:
            home.engine.dispose()


def cases_version(folder: Path) -> str:
    """Changes when the cases, the fixture or the code they test change."""
    hashed = hashlib.sha256()
    here = Path(__file__).with_name
    for path in [*sorted(folder.rglob("*.yaml")), FIXTURE, Path(__file__),
                 here("queries.py"), here("connections.py")]:  # fmt: skip
        hashed.update(path.read_bytes())
    return hashed.hexdigest()[:12]
