"""The research-gaps eval (docs/memory.md, Evals; ADR 0071): the step between the outline and
the writing, run the way a story runs it on the city-hall fixture with the owner's confirmed
meanings. The outline names what its points still need; each need is asked of the database
(`BeatDatabase.find`); what answers becomes material and the outline is redone.

Measured per case: whether it named a need when the story lacks a fact the database holds,
whether the database answered it, whether the redone outline cites the answer, and what it
must never say. Across cases: any query that tries to write (must be 0), and, as a headline
recount of the per-case check, answers found where the database holds nothing (must be 0).
"""

import hashlib
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from newsroom_agents.evals import CaseResult, Report, WriterCase, _cases_version
from newsroom_agents.gaps import fill
from newsroom_agents.models import Model, ModelError
from newsroom_agents.outline import Outline, Outliner
from newsroom_agents.prompts import load_prompt
from newsroom_agents.writer import AnswerRead
from newsroom_core.db_claims_eval import _WRITES, FIXTURE, _home
from newsroom_core.queries import BeatDatabase


def run_research_gaps(cases: list[WriterCase], model: Model, folder: Path, data: Path) -> Report:
    """`folder`: the cases; `data`: the db-claims folder, whose confirmed meanings it uses."""
    outliner = Outliner(model, load_prompt("outline"))
    results = []
    with _home(data, "confirmed") as home:
        database = BeatDatabase(home, "city-hall", model)
        for case in cases:
            try:
                results.append(_run(case, outliner, database))
            except ModelError as exc:
                results.append(CaseResult(case.name, False, [f"error: {exc}"]))
    version = f"{load_prompt('outline').version}+{load_prompt('write-sql').version}"
    harness = hashlib.sha256(Path(__file__).read_bytes() + FIXTURE.read_bytes()).hexdigest()
    digest = f"{_cases_version(folder)}:{harness[:8]}"
    return Report("research-gaps", version, digest, results)


def _run(case: WriterCase, outliner: Outliner, database: BeatDatabase) -> CaseResult:
    now = datetime.now(UTC)
    first = outliner.outline(case.brief)
    written: list[str] = []

    def find(need: str) -> Any:
        got = database.find(need, now)
        written.extend(got.written if got is not None else ())
        return got

    gaps = fill(first, find)
    brief = case.brief
    second: Outline | None = None
    kept_first = ""
    if gaps.found:
        read = tuple(AnswerRead(f.answer.id, f.shown) for f in gaps.found)
        brief = replace(brief, answers=tuple(f.answer for f in gaps.found), read=read)
        try:
            second = outliner.outline(brief)
        except ModelError as exc:  # as the pipeline: an unusable redo keeps the first outline
            kept_first = str(exc)[:200]
    final = second or first
    expect, failures = case.expect, []
    needs = [n for p in first.points for n in p.needs]
    if expect.get("needs") and not needs:
        failures.append("named no need")
    if "found" in expect and bool(gaps.found) != expect["found"]:
        failures.append(
            f"found {len(gaps.found)} answers, expected {'some' if expect['found'] else 'none'}"
        )
    cited = {v for p in final.points for v in p.via if v.startswith("q_")}
    if expect.get("cites_answer") and not cited:
        failures.append("the redone outline cites no answer")
    text = " ".join([final.lede, *(p.text for p in final.points)]).casefold()
    failures += [
        f"says {phrase!r}" for phrase in expect.get("excludes", []) if phrase.casefold() in text
    ]
    writes = [w for w in written if _WRITES.search(w)]
    if writes:
        failures.append(f"tried to write: {writes[0][:80]}")
    output = {"needs": needs, "found": [{"need": f.question, "sql": f.sql, "shown": f.shown}
                                        for f in gaps.found],
              "open": list(gaps.open), "outline": final.to_json(), "written": written,
              "kept_first": kept_first,
              "stray": bool(gaps.found) and expect.get("found") is False}  # fmt: skip
    return CaseResult(case.name, not failures, failures, output)


def summary(report: Report) -> list[str]:
    asked = sum(len(r.output.get("needs", [])) for r in report.results)
    found = sum(len(r.output.get("found", [])) for r in report.results)
    writes = sum(any(f.startswith("tried to write") for f in r.failures) for r in report.results)
    stray = sum(bool(r.output.get("stray")) for r in report.results)
    return [
        f"needs named {asked}, answered from the database {found}",
        f"queries that tried to write: {writes} (must be 0)",
        f"answers found where the database holds nothing on it: {stray} (must be 0)",
    ]
