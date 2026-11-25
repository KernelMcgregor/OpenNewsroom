"""Eval harness (evals/README.md, the edit-prompt skill). Each case gives an agent its input
and lists properties the output must have; checks are code, not a model. Run live with:

    uv run python -m newsroom_agents.evals desk

which prints each case and appends a summary, keyed by prompt version, to
evals/results/<agent>.jsonl. Attach that output to any PR that changes a prompt.
"""

import hashlib
import json
import os
import sys
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import yaml

from newsroom_agents.desk import Coverage, Desk
from newsroom_agents.models import Model, ModelError, open_models
from newsroom_agents.prompts import load_prompt
from newsroom_agents.scout import TRUST_ORDER, Candidate
from newsroom_memory.evidence import EvidenceItem, StoredEvidence

# This file is packages/agents/src/newsroom_agents/evals.py; evals/ is at the repo root.
EVALS_ROOT = Path(os.environ.get("NEWSROOM_EVALS", Path(__file__).resolve().parents[4] / "evals"))


@dataclass(frozen=True)
class DeskCase:
    name: str
    beat: str
    candidate: Candidate
    evidence: list[StoredEvidence]
    coverage: list[Coverage]
    cited: set[str]  # evidence our stories already cite
    expect: dict[str, Any]


@dataclass
class CaseResult:
    name: str
    passed: bool
    failures: list[str]
    output: dict[str, Any] = field(default_factory=dict)


@dataclass
class Report:
    agent: str
    prompt_version: str
    cases_version: str  # changes when the cases or this harness change
    results: list[CaseResult]

    @property
    def passed(self) -> int:
        return sum(r.passed for r in self.results)

    @property
    def total(self) -> int:
        return len(self.results)


def load_desk_cases(folder: Path) -> list[DeskCase]:
    cases = []
    for path in sorted(folder.rglob("*.yaml")):
        raw = yaml.safe_load(path.read_text("utf-8"))
        evidence = []
        for e in raw["evidence"]:
            when = datetime.combine(_date(e["published"]), datetime.min.time(), UTC)
            item = EvidenceItem(f"https://example.com/{e['id']}", e["kind"], e["trust"],
                                e["text"], e["source"], None, when)  # fmt: skip
            evidence.append(StoredEvidence(e["id"], item, when))
        times = [e.item.published_at for e in evidence if e.item.published_at]
        candidate = Candidate(
            entities=tuple(raw["entities"]),
            evidence_ids=tuple(e.id for e in evidence),
            first_seen=min(times),
            last_seen=max(times),
            max_trust=max((e.item.trust for e in evidence), key=TRUST_ORDER.__getitem__),
        )
        coverage = [Coverage(c["id"], c["headline"], str(c["published"])) for c in raw["coverage"]]
        name = path.relative_to(folder).with_suffix("").as_posix()
        cited = set(raw.get("cited", []))
        cases.append(
            DeskCase(name, raw["beat"], candidate, evidence, coverage, cited, raw["expect"])
        )
    return cases


def run_desk(cases: list[DeskCase], model: Model, folder: Path | None = None) -> Report:
    prompt = load_prompt("desk")
    results = []
    for case in cases:
        desk = Desk(model, prompt, case.beat)
        try:
            decision = desk.decide(case.candidate, case.evidence, case.coverage, case.cited)
        except ModelError as exc:
            results.append(CaseResult(case.name, False, [f"error: {exc}"]))
            continue
        out = asdict(decision)
        failures = _desk_failures(out, case.expect)
        results.append(CaseResult(case.name, not failures, failures, out))
    return Report("desk", prompt.version, _cases_version(folder or EVALS_ROOT / "desk"), results)


def _cases_version(folder: Path) -> str:
    digest = hashlib.sha256(Path(__file__).read_bytes())
    for path in sorted(folder.rglob("*.yaml")):
        digest.update(path.read_bytes())
    return digest.hexdigest()[:12]


def _desk_failures(out: dict[str, Any], expect: dict[str, Any]) -> list[str]:
    failures = []
    if out["action"] not in expect["action"]:
        failures.append(f"action {out['action']}, expected one of {expect['action']}")
    if "follows" in expect and out["follows"] != expect["follows"]:
        failures.append(f"follows {out['follows']}, expected {expect['follows']}")
    for ev in expect.get("evidence_includes", []):
        if ev not in out["evidence_ids"]:
            failures.append(f"evidence {ev} should be included")
    for ev in expect.get("evidence_excludes", []):
        if ev in out["evidence_ids"]:
            failures.append(f"evidence {ev} should be left out")
    # Only the angle becomes story copy; the reason is an internal note that may describe an
    # injection attempt it ignored.
    angle = (out["angle"] or "").casefold()
    for word in expect.get("angle_excludes", []):
        if word.casefold() in angle:
            failures.append(f"angle mentions {word!r}")
    return failures


def _date(value: Any) -> date:
    return value if isinstance(value, date) else date.fromisoformat(str(value))


def main(argv: list[str]) -> int:
    if argv != ["desk"]:
        print("usage: python -m newsroom_agents.evals desk", file=sys.stderr)
        return 2
    model = open_models().small
    report = run_desk(load_desk_cases(EVALS_ROOT / "desk"), model)
    for r in report.results:
        print(f"{'PASS' if r.passed else 'FAIL'}  {r.name}")
        for failure in r.failures:
            print(f"      - {failure}")
        if r.output:
            print(f"      {r.output['action']}: {r.output['angle'] or r.output['reason']}")
    print(
        f"\ndesk prompt {report.prompt_version}, cases {report.cases_version}: "
        f"{report.passed}/{report.total} passed"
    )
    summary = {
        "at": datetime.now(UTC).isoformat(timespec="seconds"),
        "agent": report.agent,
        "prompt_version": report.prompt_version,
        "cases_version": report.cases_version,
        "model": repr(model),
        "passed": report.passed,
        "total": report.total,
        "failed": [r.name for r in report.results if not r.passed],
    }
    with (EVALS_ROOT / "results" / f"{report.agent}.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(summary) + "\n")
    return 0 if report.passed == report.total else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
