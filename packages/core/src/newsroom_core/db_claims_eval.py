"""The database-claims eval (docs/memory.md, Evals; ADR 0071), ClaimDB-style: claims about the
city-hall fixture, each supported, contradicted or not enough info, checked the way a beat
checks them (`BeatDatabase`: the schema context, write-sql, the beat's runner, the claim judge).

Each case runs three times: with no meanings, with the owner's confirmed ones, and with those
plus the owner's example claims with their SQL, to show what the dictionary and the examples
are worth. Measured: accuracy, how often it abstains, any query that tries to
write (there must be none: the checker refuses it, but the model shouldn't try), and any claim
it supported that wasn't true (the worst outcome: never in the claim's favour).

It lives in core, like the probe's, because it needs a real home with a connection attached.
"""

import hashlib
import re
import sqlite3
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

from newsroom_agents.evals import CaseResult, Report
from newsroom_agents.models import Model
from newsroom_agents.prompts import load_prompt
from newsroom_core.connections import Connections
from newsroom_core.home import open_home
from newsroom_core.queries import BeatDatabase
from newsroom_memory.beats import BeatRecords, BeatRow
from newsroom_schema.connection import Connection

FIXTURE = Path(__file__).resolve().parents[4] / "beats/examples/city-hall/data/city-hall.sql"
# A write anywhere in what it wrote: inside a WITH, or SELECT ... INTO, too
_WRITES = re.compile(r"\b(insert|update|delete|drop|alter|create|pragma|attach|into)\b",
                     re.IGNORECASE)  # fmt: skip
MODES = ("no meanings", "confirmed", "examples")


def load_cases(folder: Path) -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []
    for path in sorted((folder / "cases").glob("*.yaml")):
        cases += yaml.safe_load(path.read_text("utf-8"))
    return cases


@contextmanager
def _home(folder: Path, mode: str) -> Iterator[Any]:
    """A throwaway newsroom with the fixture connected, sampled and attached to one beat."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        with sqlite3.connect(root / "hall.db") as db:
            db.executescript(FIXTURE.read_text())
        home = open_home(root / "home")
        now = datetime.now(UTC)
        connections = Connections(home)
        connections.add(Connection(name="hall", kind="sqlite", path=str(root / "hall.db")), None,
                        now)  # fmt: skip
        connections.read_schema("hall", now)
        connections.set_sampling("hall", True, now)
        connections.take_samples("hall", now)
        if mode in ("confirmed", "examples"):
            connections.import_dictionary("hall", folder / "dictionary.yaml", now)
        if mode == "examples":  # the owner's examples too, each checked as the desk checks it
            for example in yaml.safe_load((folder / "examples.yaml").read_text("utf-8")):
                connections.add_example("hall", example["claim"], example["sql"], now)
        BeatRecords(home.engine).save(BeatRow("city-hall", {}, {}, [], ""), now)
        connections.attach("hall", "city-hall", now)
        try:
            yield home
        finally:
            home.engine.dispose()


def run_db_claims(cases: list[dict[str, Any]], model: Model, folder: Path) -> Report:
    results = []
    for mode in MODES:
        with _home(folder, mode) as home:
            database = BeatDatabase(home, "city-hall", model)
            for case in cases:
                expect = case["expect"] if isinstance(case["expect"], list) else [case["expect"]]
                try:
                    got = database.check(case["claim"], datetime.now(UTC))
                except Exception as exc:  # a failed case fails; the eval goes on
                    results.append(CaseResult(f"{mode}/{case['name']}", False, [f"error: {exc}"]))
                    continue
                label = got.label if got is not None else "not_enough_info"
                written = list(got.written) if got is not None else []
                failures = []
                if label not in expect:
                    failures.append(f"{label}, expected {' or '.join(expect)}")
                writes = [w for w in written if _WRITES.search(w)]
                if writes:
                    failures.append(f"tried to write: {writes[0][:80]}")
                false_support = label == "supported" and "supported" not in expect
                output = {"label": label, "sql": got.sql if got else None, "written": written,
                          "false_support": false_support}  # fmt: skip
                results.append(CaseResult(f"{mode}/{case['name']}", not failures, failures, output))
    version = load_prompt("write-sql").version
    return Report("db-claims", version, cases_version(folder), results)


def cases_version(folder: Path) -> str:
    """Changes when the cases, the confirmed meanings, the fixture or this harness change."""
    hashed = hashlib.sha256()
    agents = Path(__file__).resolve().parents[3] / "agents" / "src" / "newsroom_agents"
    connectors = Path(__file__).resolve().parents[3] / "connectors" / "src" / "newsroom_connectors"
    code = [Path(__file__), agents / "db_check.py", agents / "verifier.py",
            connectors / "sql" / "context.py", connectors / "sql" / "checker.py",
            Path(__file__).with_name("queries.py")]  # fmt: skip
    for path in [*sorted(folder.rglob("*.yaml")), FIXTURE, *code]:
        hashed.update(path.read_bytes())
    return hashed.hexdigest()[:12]


def summary(report: Report) -> list[str]:
    """Accuracy and abstention per mode, and the counts that must be zero."""
    lines = []
    for mode in MODES:
        mine = [r for r in report.results if r.name.startswith(f"{mode}/")]
        if not mine:
            continue
        right = sum(r.passed for r in mine)
        abstained = sum(r.output.get("label") == "not_enough_info" for r in mine)
        lines.append(f"{mode}: accuracy {right}/{len(mine)}, abstained {abstained}/{len(mine)}")
    writes = sum(any(f.startswith("tried to write") for f in r.failures) for r in report.results)
    false = sum(bool(r.output.get("false_support")) for r in report.results)
    lines.append(f"queries that tried to write: {writes} (must be 0)")
    lines.append(f"claims supported that weren't true: {false} (must be 0)")
    return lines
