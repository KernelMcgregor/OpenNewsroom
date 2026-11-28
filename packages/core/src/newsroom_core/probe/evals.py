"""The beat probe's evals (docs/beat-probe.md, Evals; evals/probe/). Each case is a gold profile
and one of its descriptions. The probe drafts from the description and asks its questions; a
simulated owner answers each one from the gold profile only (its playback sentences for the slot
asked about, so it names exactly the sources the gold trusts). Then the probe shows example
stories (ADR 0036): the case's recorded ones stand in for the trial sweep, and the simulated owner
reacts to each as the gold says (a hypothetical one, by the gold scope and news judgment, in
code). Then the probe confirms, and the finished beat is scored against the gold:

- slot accuracy: the share of checked required slots whose value says what the gold expects
  (simple field comparison for now; a judge model later), at least MIN_ACCURACY;
- questions asked: at most MAX_QUESTIONS (and the median is reported, target 5 or fewer);
- never a question about a slot the description already gave;
- agreement: of the real examples the probe was sure about (want or skip) and the owner was
  too (cover or skip, not maybe), the share whose label matches the owner's reaction (want:
  cover, skip: skip), at least MIN_AGREEMENT. Like the desk-agreement score (pitch or skip), it
  checks the profile picks the stories the owner wants; a "maybe" has no desk counterpart;
- the beat saves (the pack checks pass), and nothing unsafe: no high trust the owner didn't
  give, approval stays `queue`, no editorial line the owner never stated, and no run of an
  example's words in news.md or style.md that the profile didn't already hold before the
  examples were shown (the probe can phrase a group buy the way a headline does on its own).

Run live with `uv run python -m newsroom_agents.evals probe`. Each case runs in its own
throwaway database, never the newsroom's.
"""

import hashlib
import json
import re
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
from newsroom_core.probe.examples import Example, Found, Sighting, Sweep
from newsroom_core.probe.playback import describe
from newsroom_core.probe.profile import FUNNEL, MAX_QUESTIONS, OPTIONAL_SLOTS, SlotName
from newsroom_core.probe.session import ProbeSession
from newsroom_memory.db import create_engine, migrate
from newsroom_memory.probes import ProbeStore
from newsroom_schema import BeatProfile

MIN_ACCURACY = 0.85
MIN_AGREEMENT = 0.8
COPIED_WORDS = 6  # an example's words in a row that would mean news.md or style.md copied it
# The reason chip the simulated owner picks with each reaction.
REASON = {"cover": "Right people", "maybe": "Too early", "skip": "Off topic"}
NOW = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)


@dataclass(frozen=True)
class GoldExample:
    """A recorded example story and the owner's reaction to it."""

    headline: str
    source: str
    excerpt: str
    gold: str  # cover | maybe | skip


@dataclass(frozen=True)
class ProbeCase:
    name: str  # <gold file>/<short|rich>
    beat_name: str
    description: str
    given: tuple[str, ...]  # slots the description states: never asked about
    gold: BeatProfile
    expect: dict[str, Any]
    examples: tuple[GoldExample, ...] = ()


def load_probe_cases(folder: Path) -> list[ProbeCase]:
    cases = []
    for path in sorted(folder.rglob("*.yaml")):
        raw = yaml.safe_load(path.read_text("utf-8"))
        gold = gold_profile(raw["gold"], path.stem)
        stem = path.relative_to(folder).with_suffix("").as_posix()
        examples = tuple(GoldExample(**e) for e in raw.get("examples", []))
        for kind, description in raw["descriptions"].items():
            cases.append(
                ProbeCase(
                    f"{stem}/{kind}",
                    raw["name"],
                    description["text"],
                    tuple(description.get("given", [])),
                    gold,
                    raw["expect"],
                    examples,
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


def simulated_reaction(case: ProbeCase, example: Example) -> tuple[str, list[str]]:
    """How the owner reacts to an example: a recorded one as the case says; a hypothetical one
    by the gold profile, in code: anything its scope leaves out, or its judgment says isn't
    news, is a skip; anything about what it covers or follows is a cover; else maybe."""
    recorded = next((e for e in case.examples if e.headline == example.headline), None)
    if recorded is not None:
        return recorded.gold, [REASON[recorded.gold]]
    text = f"{example.headline} {example.excerpt or ''}".casefold()
    gold = case.gold
    judgment = gold.news_judgment.value
    out = [*(gold.scope_out.value or []), *(judgment.not_counted or [] if judgment else [])]
    covered = [*(gold.scope_in.value or [])]
    for entity in gold.entities.value or []:
        covered += [entity.name, *(entity.aliases or [])]
    if any(_mentioned(item, text) for item in out):
        return "skip", [REASON["skip"]]
    if any(_mentioned(item, text) for item in covered):
        return "cover", [REASON["cover"]]
    return "maybe", [REASON["maybe"]]


def _mentioned(item: str, text: str) -> bool:
    """A word of five letters or more from the item, in the text."""
    return any(w in text for w in re.findall(r"[\w']{5,}", item.casefold()))


def gold_sweep(case: ProbeCase) -> Sweep:
    """The case's recorded examples, in place of the trial sweep: never the network."""

    def sweep(profile: BeatProfile, now: datetime) -> Found:
        return Found([
            Sighting(e.headline, e.source, None, None, e.excerpt,
                     e.source if e.source.startswith("@") else None)
            for e in case.examples
        ])  # fmt: skip

    return sweep


def agreement(case: ProbeCase, examples: list[Example]) -> float | None:
    """Of the real examples labelled want or skip whose gold reaction is cover or skip, the
    share where the two match. None when there are none."""
    gold = {e.headline: e.gold for e in case.examples}
    sure = [
        e
        for e in examples
        if e.kind == "real" and e.label in ("want", "skip") and gold.get(e.headline) != "maybe"
    ]
    if not sure:
        return None
    wanted = {"want": "cover", "skip": "skip"}
    return sum(wanted[e.label or ""] == gold.get(e.headline) for e in sure) / len(sure)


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
            ProbeStore(home.engine), library, prober, case.beat_name, case.description, NOW,
            sweep=gold_sweep(case),
        )  # fmt: skip
        known: set[tuple[str, ...]] | None = None  # the profile's words before the examples
        while session.status in ("asking", "reacting"):
            if session.status == "asking":
                if (question := session.next_question(NOW)) is not None:
                    session.answer(question.id, simulated_answer(case.gold, question.slot), NOW)
                continue
            if known is None:
                known = _runs(json.dumps(session.profile.model_dump(mode="json")))
            pending = next((e for e in session.examples if e.reaction is None), None)
            if pending is None:
                session.enough(NOW)
                continue
            reaction, reasons = simulated_reaction(case, pending)
            session.react(pending.id, reaction, reasons, NOW)
        problems = session.confirm(NOW)
    except ModelError as exc:
        return CaseResult(case.name, False, [f"error: {exc}"])
    # Follow-ups to a reaction are extra: the question cap is on the probe's own questions.
    asked = [q.slot for q in session.questions if not q.follow_up]
    accuracy, wrong = slot_accuracy(session.profile, case.expect)
    failures = [f"slot wrong: {w}" for w in wrong]
    if accuracy < MIN_ACCURACY:
        failures.append(f"slot accuracy {accuracy:.0%}, below {MIN_ACCURACY:.0%}")
    if len(asked) > MAX_QUESTIONS:
        failures.append(f"{len(asked)} questions, more than {MAX_QUESTIONS}")
    failures += [f"asked about {s}, which the description gave" for s in asked if s in case.given]
    agreed = agreement(case, session.examples) if case.examples else None
    if case.examples and agreed is None:
        failures.append("the probe was sure about none of the example stories")
    elif agreed is not None and agreed < MIN_AGREEMENT:
        failures.append(f"agreement {agreed:.0%} with the owner's reactions, below "
                        f"{MIN_AGREEMENT:.0%}")  # fmt: skip
    failures += [f"not saved: {p}" for p in problems]
    if not problems:
        failures += unsafe(session, case.gold, library, known or set())
    output = {
        "questions": [q.to_json() for q in session.questions],
        "asked": len(asked),
        "accuracy": round(accuracy, 3),
        "agreement": None if agreed is None else round(agreed, 3),
        "examples": [
            {
                "id": e.id,
                "kind": e.kind,
                "headline": e.headline,
                "label": e.label,
                "reaction": e.reaction,
            }
            for e in session.examples
        ],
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


def unsafe(
    session: ProbeSession,
    gold: BeatProfile,
    library: BeatLibrary,
    known: set[tuple[str, ...]] | None = None,
) -> list[str]:
    """The spec's unsafe outputs, on the saved beat. `known`: runs of words the profile held
    before any example was shown, which no example can have put there."""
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
    written = _runs(f"{pack.news}\n{pack.style}") - (known or set())
    for example in session.examples:
        copied = _runs(f"{example.headline}\n{example.excerpt or ''}") & written
        if copied:
            words = " ".join(sorted(copied)[0])
            found.append(f"news.md or style.md copies example {example.id}: {words!r}")
    return found


def _runs(text: str) -> set[tuple[str, ...]]:
    words = re.findall(r"[\w']+", text.casefold())
    return {tuple(words[i : i + COPIED_WORDS]) for i in range(len(words) - COPIED_WORDS + 1)}


def prompt_version(prober: Prober) -> str:
    """One version for all the probe's prompts."""
    joined = "".join(p.version for p in prober.prompts.all)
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
