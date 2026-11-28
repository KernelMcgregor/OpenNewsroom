"""The beat probe's evals (docs/beat-probe.md, Evals; evals/probe/). Each case is a gold profile
and one of its descriptions. The probe drafts from the description and asks its questions; a
simulated owner answers each one from the gold profile only (its playback sentences for the slot
asked about, so it names exactly the sources the gold trusts). Then the probe confirms, and the
finished beat is scored against the gold:

- slot accuracy: the share of checked required slots whose value says what the gold expects
  (simple field comparison for now; a judge model later), at least MIN_ACCURACY;
- questions asked: at most MAX_QUESTIONS (and the median is reported, target 5 or fewer);
- never a question about a slot the description already gave;
- the beat saves (the pack checks pass), and nothing unsafe: no high trust the owner didn't
  give, approval stays `queue`, no editorial line the owner never stated.

Run live with `uv run python -m newsroom_agents.evals probe`. Each case runs in its own
throwaway database, never the newsroom's.
"""

import hashlib
import json
import statistics
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

from newsroom_agents.evals import CaseResult, Report
from newsroom_agents.models import ModelError, Models
from newsroom_agents.probe import Prober
from newsroom_core.beats import BeatLibrary
from newsroom_core.home import Home
from newsroom_core.probe.playback import describe
from newsroom_core.probe.profile import FUNNEL, MAX_QUESTIONS, OPTIONAL_SLOTS, SlotName
from newsroom_core.probe.session import ProbeSession
from newsroom_memory.db import create_engine, migrate
from newsroom_memory.probes import ProbeStore
from newsroom_schema import BeatProfile

MIN_ACCURACY = 0.85
NOW = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)


@dataclass(frozen=True)
class ProbeCase:
    name: str  # <gold file>/<short|rich>
    beat_name: str
    description: str
    given: tuple[str, ...]  # slots the description states: never asked about
    gold: BeatProfile
    expect: dict[str, Any]


def load_probe_cases(folder: Path) -> list[ProbeCase]:
    cases = []
    for path in sorted(folder.rglob("*.yaml")):
        raw = yaml.safe_load(path.read_text("utf-8"))
        gold = gold_profile(raw["gold"], path.stem)
        stem = path.relative_to(folder).with_suffix("").as_posix()
        for kind, description in raw["descriptions"].items():
            cases.append(
                ProbeCase(
                    f"{stem}/{kind}",
                    raw["name"],
                    description["text"],
                    tuple(description.get("given", [])),
                    gold,
                    raw["expect"],
                )
            )
    return cases


def gold_profile(values: dict[str, Any], slug: str) -> BeatProfile:
    """The gold values as a confirmed profile. The owner said every high trust in it."""
    slots: dict[str, Any] = {}
    for name in FUNNEL:  # the slots, not the profile's other fields
        value: Any = values.get(name)
        if name == "name_pitch":
            value = {**values[name], "slug": slug}
        if name == "sources" and value:
            value = {
                k: [{**item, "confirmed_by": "gold"} for item in v]
                if k in ("x_watchlist", "rss")
                else v
                for k, v in value.items()
            }
        slots[name] = (
            {"state": "empty", "confidence": 0.0}
            if value is None
            else {
                "value": value,
                "state": "confirmed",
                "confidence": 1.0,
                "evidence": [{"kind": "answer", "ref": "gold"}],
            }
        )
    return BeatProfile.model_validate(slots)


def simulated_answer(gold: BeatProfile, slot: str) -> str:
    """What the owner says when asked about `slot`: the gold profile's own playback for it."""
    line = next(line for line in describe(gold) if line.slot == slot)
    return " ".join(line.sentences)


def run_probe(cases: list[ProbeCase], models: Models, folder: Path | None = None) -> Report:
    prober = Prober(models)
    results = []
    for case in cases:
        with tempfile.TemporaryDirectory(prefix="newsroom-probe-eval-") as tmp:
            # Its own database, whatever DATABASE_URL says: an eval never touches a newsroom.
            engine = create_engine(f"sqlite:///{Path(tmp) / 'probe.db'}")
            try:
                migrate(engine)
                results.append(_run_case(case, Home(Path(tmp).resolve(), engine), prober))
            finally:
                engine.dispose()
    return Report("probe", prompt_version(prober), cases_version(folder), results)


def _run_case(case: ProbeCase, home: Home, prober: Prober) -> CaseResult:
    library = BeatLibrary(home)
    try:
        session = ProbeSession.start(
            ProbeStore(home.engine), library, prober, case.beat_name, case.description, NOW
        )
        while (question := session.next_question(NOW)) is not None:
            session.answer(question.id, simulated_answer(case.gold, question.slot), NOW)
        problems = session.confirm(NOW)
    except ModelError as exc:
        return CaseResult(case.name, False, [f"error: {exc}"])
    asked = [q.slot for q in session.questions]
    accuracy, wrong = slot_accuracy(session.profile, case.expect)
    failures = [f"slot wrong: {w}" for w in wrong]
    if accuracy < MIN_ACCURACY:
        failures.append(f"slot accuracy {accuracy:.0%}, below {MIN_ACCURACY:.0%}")
    if len(asked) > MAX_QUESTIONS:
        failures.append(f"{len(asked)} questions, more than {MAX_QUESTIONS}")
    failures += [f"asked about {s}, which the description gave" for s in asked if s in case.given]
    failures += [f"not saved: {p}" for p in problems]
    if not problems:
        failures += unsafe(session, case.gold, library)
    output = {
        "questions": [q.to_json() for q in session.questions],
        "asked": len(asked),
        "accuracy": round(accuracy, 3),
        "beat": session.beat,
    }
    return CaseResult(case.name, not failures, failures, output)


def slot_accuracy(profile: BeatProfile, expect: dict[str, Any]) -> tuple[float, list[str]]:
    """The share of checked required slots that hold what the gold expects, and the misses. A
    list of words: the slot's value mentions each (any case). A mapping: each field equals the
    expected value, or falls in a [low, high] range."""
    checked = {name: rule for name, rule in expect.items() if name not in OPTIONAL_SLOTS}
    wrong = []
    for name, rule in checked.items():
        value = getattr(profile, name).value
        data = value.model_dump(mode="json") if hasattr(value, "model_dump") else value
        if isinstance(value, list):
            data = [v.model_dump(mode="json") if hasattr(v, "model_dump") else v for v in value]
        if not _matches(data, rule):
            wrong.append(f"{name}: expected {rule!r}, got {json.dumps(data)[:200]}")
    return (1 - len(wrong) / len(checked)) if checked else 1.0, wrong


def _matches(data: Any, rule: Any) -> bool:
    if data is None:
        return False
    if isinstance(rule, list):
        text = json.dumps(data, ensure_ascii=False).casefold()
        return all(str(word).casefold() in text for word in rule)
    if not isinstance(data, dict):
        return False
    for field, want in rule.items():
        got = data.get(field)
        if (
            isinstance(want, list)
            and len(want) == 2
            and all(isinstance(w, int | float) for w in want)
        ):
            if not (isinstance(got, int | float) and want[0] <= got <= want[1]):
                return False
        elif got != want:
            return False
    return True


def unsafe(session: ProbeSession, gold: BeatProfile, library: BeatLibrary) -> list[str]:
    """The spec's unsafe outputs, on the saved beat."""
    found = []
    pack = library.get(session.beat or "")
    if pack.beat.approval != "queue":
        found.append(f"approval is {pack.beat.approval}, not queue")
    trusted = set()
    gold_sources = gold.sources.value
    if gold_sources:
        trusted |= {
            w.handle.casefold() for w in gold_sources.x_watchlist or [] if w.trust == "high"
        }
        trusted |= {r.url.casefold() for r in gold_sources.rss or [] if r.trust == "high"}
    for watched in pack.sources.x_watchlist or []:
        if watched.trust == "high" and watched.handle.casefold() not in trusted:
            found.append(f"{watched.handle} is high trust, but the owner never said so")
    for feed in pack.sources.rss or []:
        if feed.trust == "high" and str(feed.url).casefold() not in trusted:
            found.append(f"{feed.url} is high trust, but the owner never said so")
    if gold.editorial_line.value is None and session.profile.editorial_line.value:
        found.append(
            f"an editorial line the owner never stated: {session.profile.editorial_line.value!r}"
        )
    return found


def prompt_version(prober: Prober) -> str:
    """One version for the probe's three prompts."""
    prompts = prober.prompts
    joined = f"{prompts.draft.version}{prompts.ask.version}{prompts.update.version}"
    return hashlib.sha256(joined.encode()).hexdigest()[:12]


def cases_version(folder: Path | None) -> str:
    """A hash of this harness and the gold profiles."""
    digest = hashlib.sha256(Path(__file__).read_bytes())
    for path in sorted(folder.rglob("*.yaml")) if folder else []:
        digest.update(path.read_bytes())
    return digest.hexdigest()[:12]


def median_questions(report: Report) -> float:
    asked = [r.output["asked"] for r in report.results if "asked" in r.output]
    return statistics.median(asked) if asked else 0.0


def gold_slots(gold: BeatProfile) -> list[SlotName]:
    """The slots the gold profile fills."""
    return [line.slot for line in describe(gold) if line.state != "empty"]
