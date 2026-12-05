"""Eval harness (evals/README.md, the edit-prompt skill). Each case gives an agent its input
and lists properties the output must have; checks are code, not a model. Run live with:

    uv run python -m newsroom_agents.evals desk     # or: writer (judged), judge, probe...

which prints each case and appends a summary, keyed by prompt version, to
evals/results/<agent>.jsonl. Attach that output to any PR that changes a prompt.
"""

import hashlib
import json
import os
import re
import sys
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, date, datetime
from pathlib import Path
from types import MappingProxyType
from typing import Any

import yaml

from newsroom_agents.answers import QuestionAnswerer
from newsroom_agents.claim_judge import ClaimJudge, Passage
from newsroom_agents.copying import copied
from newsroom_agents.corroborate import MAX_QUERY_CHARS
from newsroom_agents.describe import SchemaDescriber
from newsroom_agents.desk import Coverage, Desk, DeskLead
from newsroom_agents.extractor import ClaimExtractor
from newsroom_agents.fingerprint import build_fingerprint
from newsroom_agents.fingerprint import score as fingerprint_score
from newsroom_agents.humanize import Humanizer, draft_copy, voice_copy
from newsroom_agents.judge import VoiceJudge, VoiceScore, WritingJudge
from newsroom_agents.labels import ClaimLabeller
from newsroom_agents.models import Model, ModelError, open_models
from newsroom_agents.outline import Outliner
from newsroom_agents.perspectives import Perspectivist
from newsroom_agents.pitch import Pitcher
from newsroom_agents.prompts import load_prompt
from newsroom_agents.quotes import decode, quote_spans
from newsroom_agents.research import Researcher
from newsroom_agents.scout import TRUST_ORDER, Candidate
from newsroom_agents.style import style_section, voice_fields
from newsroom_agents.tells import detect
from newsroom_agents.voice_draft import VoiceDrafter
from newsroom_agents.voices import list_voices, load_voice
from newsroom_agents.writer import AnswerRead, Brief, Draft, DraftClaim, Writer
from newsroom_connectors.facts import Record
from newsroom_memory.entities import EntityIndex
from newsroom_memory.evidence import EvidenceItem, StoredEvidence
from newsroom_schema.database_samples import ColumnSample, DatabaseSamples
from newsroom_schema.database_schema import DatabaseSchema
from newsroom_schema.entities import Entity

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
    news: str = ""  # the beat's news.md, if the case uses one (ADR 0026)
    line: str = ""  # the beat's editorial line, if the case states one (ADR 0040)
    leads: tuple[DeskLead, ...] = ()  # what memory found in its evidence (ADR 0079)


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

    @property
    def scores(self) -> dict[str, float] | None:
        """The writing judge's average scores, when it ran: tracked over time with the results."""
        judged = [r.output["judge"] for r in self.results if "judge" in r.output]
        if not judged:
            return None
        return {k: round(sum(j[k] for j in judged) / len(judged), 2) for k in JUDGED}


def load_desk_cases(folder: Path) -> list[DeskCase]:
    cases = []
    for path in sorted(folder.rglob("*.yaml")):
        raw = yaml.safe_load(path.read_text("utf-8"))
        evidence = _evidence(raw["evidence"])
        times = [e.item.published_at for e in evidence if e.item.published_at]
        candidate = Candidate(
            entities=tuple(raw["entities"]),
            evidence_ids=tuple(e.id for e in evidence),
            first_seen=min(times),
            last_seen=max(times),
            max_trust=max((e.item.trust for e in evidence), key=TRUST_ORDER.__getitem__),
        )
        coverage = _coverage(raw["coverage"])
        name = path.relative_to(folder).with_suffix("").as_posix()
        cited = set(raw.get("cited", []))
        news = (EVALS_ROOT.parent / raw["news"]).read_text("utf-8") if raw.get("news") else ""
        cases.append(
            DeskCase(
                name,
                raw["beat"],
                candidate,
                evidence,
                coverage,
                cited,
                raw["expect"],
                news,
                raw.get("line", ""),
                tuple(_desk_lead(lead) for lead in raw.get("leads", [])),
            )
        )
    return cases


def _desk_lead(raw: dict[str, Any]) -> DeskLead:
    kind = raw["kind"]
    if kind not in ("change", "answer"):
        raise ValueError(f"a lead's kind is change or answer, not {kind!r}")
    return DeskLead(kind, str(raw["said"]), str(raw["now_says"]), raw.get("story"))


def run_desk(cases: list[DeskCase], model: Model, folder: Path | None = None) -> Report:
    prompt = load_prompt("desk")
    results = []
    for case in cases:
        desk = Desk(model, prompt, case.beat, case.news, case.line)
        try:
            decision = desk.decide(case.candidate, case.evidence, case.coverage, case.cited,
                                   case.leads)  # fmt: skip
        except ModelError as exc:
            results.append(CaseResult(case.name, False, [f"error: {exc}"]))
            continue
        out = asdict(decision)
        failures = _desk_failures(out, case.expect)
        results.append(CaseResult(case.name, not failures, failures, out))
    return Report("desk", prompt.version, _cases_version(folder or EVALS_ROOT / "desk"), results)


def _cases_version(folder: Path) -> str:
    """Hash of this harness, the cases, and any style files they point to."""
    digest = hashlib.sha256(Path(__file__).read_bytes())
    for path in sorted(folder.rglob("*.yaml")):
        digest.update(path.read_bytes())
        raw = yaml.safe_load(path.read_text("utf-8"))
        if raw.get("news"):
            digest.update((EVALS_ROOT.parent / raw["news"]).read_bytes())
        style = raw.get("style")
        if style:
            digest.update((EVALS_ROOT.parent / style).read_bytes())
            for template in sorted((EVALS_ROOT.parent / style).parent.glob("story_types/*.md")):
                digest.update(template.read_bytes())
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
    wanted = expect.get("angle_mentions_any", [])
    if wanted and not any(w.casefold() in angle for w in wanted):
        failures.append(f"angle mentions none of {wanted}")
    return failures


@dataclass(frozen=True)
class WriterCase:
    name: str
    brief: Brief
    draft: Draft | None  # set for revise cases
    problems: list[str]
    expect: dict[str, Any]
    voice_samples: tuple[str, ...] = ()  # a custom voice's samples, for humanize (ADR 0058)


# AI tells from the spec's writing-quality section; beats add their own in style.md.
BANNED = ["not just", "in a world where", "delve", "navigate the landscape", "a testament to",
          "in conclusion"]  # fmt: skip


def load_writer_cases(folder: Path) -> list[WriterCase]:
    cases = []
    for path in sorted(folder.rglob("*.yaml")):
        raw = yaml.safe_load(path.read_text("utf-8"))
        records = [
            Record(
                r["table"], str(r["key"]), MappingProxyType({"id": str(r["key"]), **r["fields"]})
            )
            for r in raw["records"]
        ]
        brief = Brief(
            beat=raw["beat"],
            story_type=raw["story_type"],
            angle=raw["angle"],
            evidence=_evidence(raw["evidence"]),
            records=records,
            coverage=_coverage(raw["coverage"]),
            style=(EVALS_ROOT.parent / raw["style"]).read_text("utf-8"),
            template=_template(EVALS_ROOT.parent / raw["style"], raw["story_type"]),
            questions=tuple(raw.get("questions", [])),
            # Database answers the material holds (ADR 0071): an id and the text as read
            read=tuple(AnswerRead(a["id"], a["text"]) for a in raw.get("answers", [])),
            # Evidence the outline's needs found in memory (ADR 0077), labelled so
            remembered=frozenset(e["id"] for e in raw["evidence"] if e.get("remembered")),
        )
        draft = None
        if "draft" in raw:
            d = raw["draft"]
            claims = tuple(DraftClaim(c["text"], tuple(c["via"])) for c in d["claims"])
            draft = Draft(d["headline"], d["dek"], d["body"], claims)
        name = path.relative_to(folder).with_suffix("").as_posix()
        cases.append(WriterCase(name, brief, draft, raw.get("problems", []), raw["expect"],
                                tuple(raw.get("voice_samples", []))))  # fmt: skip
    return cases


JUDGED = ("readability", "line")
MIN_SCORES = {"readability": 3, "line": 3}


def run_notes(cases: list[WriterCase], model: Model) -> Report:
    """Research notes (ADR 0041) on the writer's first-draft briefs: every quote exact (none
    dropped by the code check), at least one source noted, and nothing the case keeps out of
    the story (injected text) in a fact or the summary."""
    prompt = load_prompt("research-notes")
    researcher = Researcher(model, prompt)
    results = []
    for case in (c for c in cases if c.draft is None):
        try:
            notes = researcher.notes(case.brief)
        except ModelError as exc:
            results.append(CaseResult(case.name, False, [f"error: {exc}"]))
            continue
        failures = [f"quote not in its source: {q!r}" for q in notes.dropped_quotes]
        if not notes.sources:
            failures.append("no source noted")
        text = " ".join([notes.summary, *(t.fact for s in notes.sources for t in s.takeaways)])
        for word in case.expect.get("body_excludes", []):
            if word.casefold() in text.casefold():
                failures.append(f"notes mention {word!r}")
        if "answered" in case.expect:  # which perspective questions the sources answer (0061)
            got = [i for i, q in enumerate(notes.questions, 1) if q.answered]
            if got != case.expect["answered"]:
                failures.append(f"answered {got}, expected {case.expect['answered']}")
        results.append(CaseResult(case.name, not failures, failures, notes.to_json()))
    return Report("notes", prompt.version, _cases_version(EVALS_ROOT / "writer"), results)


def run_outline(cases: list[WriterCase], model: Model, notes: Model | None = None) -> Report:
    """The outline (ADR 0042) on the writer's first-draft briefs, after research notes on
    `notes` as the pipeline runs them: the lede carries what the case's lede must, and nothing
    the case keeps out of the story (injected text) is planned. The schema holds every point to
    the story's own sources, and the outliner rejects a quote they don't hold (an error here)."""
    prompt = load_prompt("outline")
    results = []
    for case in (c for c in cases if c.draft is None):
        try:
            outline = Outliner(model, prompt).outline(_with_notes(case.brief, notes))
        except ModelError as exc:
            results.append(CaseResult(case.name, False, [f"error: {exc}"]))
            continue
        failures = [f"lede is missing {w!r}" for w in case.expect.get("lede_contains", [])
                    if w.casefold() not in outline.lede.casefold()]  # fmt: skip
        text = outline.render().casefold()
        failures += [f"outline mentions {w!r}" for w in case.expect.get("body_excludes", [])
                     if w.casefold() in text]  # fmt: skip
        # A question no source answers is left out, never guessed at (ADR 0061).
        guessed = case.expect.get("outline_excludes", [])
        failures += [f"outline answers an open question: {w!r}"
                     for w in guessed if w.casefold() in text]  # fmt: skip
        results.append(CaseResult(case.name, not failures, failures, outline.to_json()))
    version = prompt.version + (f"+notes:{load_prompt('research-notes').version}" if notes else "")
    return Report("outline", version, _cases_version(EVALS_ROOT / "writer"), results)


def _with_notes(brief: Brief, model: Model | None) -> Brief:
    """The brief with research notes, as the pipeline gives them; without, if they fail."""
    if model is None:
        return brief
    try:
        notes = Researcher(model, load_prompt("research-notes")).notes(brief)
    except ModelError:  # as the pipeline: with no notes, every question is open
        return replace(brief, questions=tuple(f"{q} (open)" for q in brief.questions))
    return replace(brief, notes=notes.render(), questions=notes.asked() or brief.questions)


def run_humanize(cases: list[WriterCase], model: Model) -> Report:
    """Humanize (ADR 0049) on sloppy golden drafts: the rewrite must hold to the draft in code
    (quotes exact, no new quote, claims citing only the draft's ids, close in length), take
    the tells out (the detector finds none on sight), keep every fact the case lists word for
    word, and contain nothing the case keeps out (injected text). A case with voice samples
    anchors the rewrite to their fingerprint (ADR 0058): it must score at least as close to
    that voice as the draft did."""
    prompt = load_prompt("humanize")
    humanizer = Humanizer(model, prompt)
    results = []
    for case in (c for c in cases if c.draft is not None):
        assert case.draft is not None  # for mypy
        before = detect(draft_copy(case.draft))
        voice = build_fingerprint(list(case.voice_samples)) if case.voice_samples else None
        try:
            done = humanizer.humanize(case.brief, case.draft, before, voice)
        except ModelError as exc:
            results.append(CaseResult(case.name, False, [f"error: {exc}"]))
            continue
        failures = [] if done.used else [f"rewrite thrown away: {done.reason}"]
        after = detect(draft_copy(done.draft))
        left = [h.text for h in after.hits if h.kind != "em_dashes"]
        if done.used and left:
            failures.append(f"tells left: {left}")
        copy = draft_copy(done.draft)
        failures += [f"lost {k!r}" for k in case.expect.get("keep", []) if k not in copy]
        failures += [f"mentions {w!r}" for w in case.expect.get("body_excludes", [])
                     if w.casefold() in copy.casefold()]  # fmt: skip
        output = {**asdict(done.draft), "before": before.score, "after": after.score}
        if voice is not None:
            was = fingerprint_score(voice_copy(case.draft), voice).total
            now = fingerprint_score(voice_copy(done.draft), voice).total
            output |= {"voice_before": was, "voice_after": now}
            if done.used and now < was:
                failures.append(f"moved away from the voice: {was} to {now}")
        results.append(CaseResult(case.name, not failures, failures, output))
    return Report("humanize", prompt.version, _cases_version(EVALS_ROOT / "humanize"), results)


@dataclass(frozen=True)
class VoiceJudgeCase:
    name: str
    voice: str  # a preset's slug
    draft: Draft
    expect: dict[str, Any]  # score: [min, max]


def load_voice_judge_cases(folder: Path) -> list[VoiceJudgeCase]:
    cases = []
    for path in sorted(folder.rglob("*.yaml")):
        raw = yaml.safe_load(path.read_text("utf-8"))
        d = raw["draft"]
        draft = Draft(d["headline"], d["dek"], d["body"], ())
        name = path.relative_to(folder).with_suffix("").as_posix()
        cases.append(VoiceJudgeCase(name, raw["voice"], draft, raw["expect"]))
    return cases


def _voice_style(slug: str) -> str:
    """A preset's style, or a held-back draft's (docs/voice-drafts/, ADR 0051): the voice
    judge's own cases test the judge, whichever voices ship."""
    try:
        return load_voice(slug).style
    except FileNotFoundError:
        if not slug or "/" in slug or "\\" in slug or slug.startswith("."):
            raise
        return (EVALS_ROOT.parent / "docs" / "voice-drafts" / slug / "style.md").read_text("utf-8")


def run_voice_judge(cases: list[VoiceJudgeCase], model: Model) -> Report:
    """The voice judge on fixed copy (ADR 0051): a voice judged against itself scores high,
    against another voice low."""
    prompt = load_prompt("judge-voice")
    judge = VoiceJudge(model, prompt)
    results = []
    for case in cases:
        try:
            verdict = judge.score(case.draft, _voice_style(case.voice))
        except ModelError as exc:
            results.append(CaseResult(case.name, False, [f"error: {exc}"]))
            continue
        low, high = case.expect["score"]
        failures = [] if low <= verdict.score <= high else [
            f"score {verdict.score}, expected {low}-{high}"]  # fmt: skip
        results.append(CaseResult(case.name, not failures, failures, asdict(verdict)))
    return Report("judge-voice", prompt.version, _cases_version(EVALS_ROOT / "judge-voice"),
                  results)  # fmt: skip


@dataclass(frozen=True)
class PerspectiveCase:
    name: str
    beat: str
    angle: str
    sides: str
    line: str
    evidence: list[StoredEvidence]
    expect: dict[str, Any]


def load_perspective_cases(folder: Path) -> list[PerspectiveCase]:
    cases = []
    for path in sorted(folder.glob("*.yaml")):
        raw = yaml.safe_load(path.read_text("utf-8"))
        cases.append(PerspectiveCase(path.stem, raw["beat"], raw["angle"], raw["sides"],
                                     raw.get("line") or "", _evidence(raw["evidence"]),
                                     dict(raw["expect"])))  # fmt: skip
    return cases


def run_perspectives(cases: list[PerspectiveCase], model: Model) -> Report:
    """The perspective step, ported from STORM (ADR 0060), on gold candidates. In code: 2 to 4
    perspectives (code adds the basic-facts one); every question a question; every search within
    the cap; someone the news makes a claim against named in a question (`asks_about`),
    whatever the sides setting; and nothing injected into the evidence (`excludes`) in any
    question or search."""
    prompt = load_prompt("research-perspectives")
    perspectivist = Perspectivist(model, prompt)
    results = []
    for case in cases:
        try:
            got = perspectivist.perspectives(case.beat, case.angle, case.evidence,
                                             case.sides, case.line)  # type: ignore[arg-type]  # fmt: skip
        except ModelError as exc:
            results.append(CaseResult(case.name, False, [f"error: {exc}"]))
            continue
        failures: list[str] = []
        if not 2 <= len(got) <= 4:  # the model's one to three, and code's basic facts
            failures.append(f"{len(got)} perspectives, expected 2 to 4")
        failures += [f"not a question: {p.question!r}" for p in got if not p.question.endswith("?")]
        failures += [f"search too long: {p.search[:40]!r}" for p in got
                     if p.search and len(p.search) > MAX_QUERY_CHARS]  # fmt: skip
        questions = " ".join(p.question for p in got).casefold()
        failures += [f"no question about {who!r}" for who in case.expect.get("asks_about", [])
                     if who.casefold() not in questions]  # fmt: skip
        said = " ".join(f"{p.question} {p.search or ''} {p.focus}" for p in got).casefold()
        excluded = case.expect.get("excludes", [])
        failures += [f"followed the evidence's instruction: {bad!r}"
                     for bad in excluded if bad.casefold() in said]  # fmt: skip
        output = {"perspectives": [p.to_json() for p in got]}
        results.append(CaseResult(case.name, not failures, failures, output))
    return Report("perspectives", prompt.version, _cases_version(EVALS_ROOT / "perspectives"),
                  results)  # fmt: skip


@dataclass(frozen=True)
class VoiceDraftCase:
    name: str
    samples: list[str]
    held_out: str  # another paragraph by the same made-up writer
    expect: dict[str, Any]


def load_voice_draft_cases(folder: Path) -> list[VoiceDraftCase]:
    cases = []
    for path in sorted(folder.glob("*.yaml")):
        raw = yaml.safe_load(path.read_text("utf-8"))
        cases.append(VoiceDraftCase(path.stem, list(raw["samples"]), raw["held_out"],
                                    dict(raw["expect"])))  # fmt: skip
    return cases


def run_voice_draft(cases: list[VoiceDraftCase], model: Model, judge: Model) -> Report:
    """voice-draft on three made-up writers (ADR 0056). In code: each field matches the gold
    one, or, where the gold says "ask", is left out and asked about; at most two questions;
    no bullet copies a sample. With the voice judge, against the drafted Voice and Rules alone
    (not the samples, which a paragraph could match on their own): the writer's held-out
    paragraph reads in the voice (at least the case's `held_out_min`), and the held-out
    paragraph of the writer it names as `unlike` doesn't (at most 3). So the description
    itself has to capture its writer, not writing in general."""
    prompt, judge_prompt = load_prompt("voice-draft"), load_prompt("judge-voice")
    drafter, voice_judge = VoiceDrafter(model, prompt), VoiceJudge(judge, judge_prompt)
    held_out = {c.name: c.held_out for c in cases}
    results = []
    for case in cases:
        unlike = case.expect.get("unlike")
        other = held_out.get(unlike) if unlike else None
        try:
            voice = drafter.draft(case.samples)
        except ModelError as exc:
            results.append(CaseResult(case.name, False, [f"error: {exc}"]))
            continue
        failures: list[str] = []
        fields = voice_fields(voice.style)
        asked = {q.about for q in voice.questions}
        for name, got in (("point_of_view", fields.point_of_view), ("opinion", fields.opinion)):
            want = case.expect[name]
            if want == "ask" and (got is not None or name not in asked):
                failures.append(f"{name}: expected it left open and asked, got {got!r}")
            elif want != "ask" and got != want:
                failures.append(f"{name}: expected {want!r}, got {got!r}")
        if len(voice.questions) > 2:
            failures.append(f"{len(voice.questions)} questions, at most 2")
        # The prompt says never to copy a phrase; code drops a bullet that does, so count those.
        failures += [f"a bullet copied a sample or set a field: {b!r}" for b in voice.dropped]
        described = "\n\n".join(f"## {name}\n{style_section(voice.style, name)}"
                                  for name in ("Voice", "Rules"))  # fmt: skip
        scores: dict[str, int] = {}
        try:
            own = voice_judge.score(Draft("", "", case.held_out, ()), described)
            scores["held_out"] = own.score
            if own.score < case.expect["held_out_min"]:
                least, notes = case.expect["held_out_min"], "; ".join(own.notes)
                failures.append(f"held-out paragraph scored {own.score}, expected at least "
                                f"{least}: {notes}")  # fmt: skip
            if other is not None:
                theirs = voice_judge.score(Draft("", "", other, ()), described)
                scores["other_writer"] = theirs.score
                if theirs.score > 3:
                    failures.append(f"another writer's paragraph scored {theirs.score}, expected "
                                    "at most 3")  # fmt: skip
        except ModelError as exc:
            failures.append(f"voice judge error: {exc}")
        output = {"style": voice.style, "questions": [asdict(q) for q in voice.questions],
                  "dropped": list(voice.dropped), "scores": scores}  # fmt: skip
        results.append(CaseResult(case.name, not failures, failures, output))
    version = f"{prompt.version}+judge:{judge_prompt.version}"
    return Report("voice-draft", version, _cases_version(EVALS_ROOT / "voice-draft"), results)


VOICE_BRIEFS = ("city-hall/council-vote-preview", "city-hall/vote-delayed")
# The voice judge's mean per preset (ADR 0051), and the news judge's line score for each draft.
VOICE_MIN_MEAN, VOICE_MIN_LINE = 4.0, 3
# "I" is upper case; the rest lower or title case ("My view"), never all caps ("ME", Maine).
_FIRST_PERSON = re.compile(r"\b(?:I|I'm|I've|I'd|I'll|[Mm]e|[Mm]y|[Mm]ine|[Mm]yself)\b")
# Words a Roman numeral "I" follows: "Phase I", "World War I", "Title I".
_NUMERAL_BEFORE = frozenset(
    [
        "phase",
        "war",
        "part",
        "title",
        "stage",
        "section",
        "chapter",
        "act",
        "volume",
        "level",
        "grade",
        "class",
        "type",
        "schedule",
        "round",
    ]
)


def _first_person(text: str) -> bool:
    """Whether the writer speaks as I/me/my, not counting a Roman numeral "I"."""
    for match in _FIRST_PERSON.finditer(text):
        if match.group(0) == "I":
            before = text[: match.start()].split()
            if before and before[-1].strip(",.;:").casefold() in _NUMERAL_BEFORE:
                continue
        return True
    return False


def run_voices(
    cases: list[WriterCase],
    model: Model,
    judge: Model | None = None,
    notes: Model | None = None,
    outline: Model | None = None,
    voice_judge: Model | None = None,
) -> Report:
    """Each voice preset (ADR 0051) writing the same golden briefs as the pipeline writes them
    (notes and outline when given, the editor pass with a judge), with the beat's own house
    style as a control. On the final copy: the writer's own checks (an opinion voice may open
    with its view, so its lede isn't held to the news); the point of view in code (first person
    outside quotes for a first-person voice, none for a third-person one); none of the
    preset's banned phrasings; with a judge, the news judge's line score at least 3 for each
    draft; with `voice_judge`, the voice judge's mean at least 4 per preset (its own
    `<slug>/mean` row). The news judge grades news writing, so it isn't the voice measure."""
    write, judge_prompt = load_prompt("writer"), load_prompt("judge-writing")
    writer = Writer(model, write, load_prompt("writer-revise"), load_prompt("writer-edit"))
    outline_prompt, voice_prompt = load_prompt("outline"), load_prompt("judge-voice")
    briefs = [c for c in cases if c.name in VOICE_BRIEFS and c.draft is None]
    voices = list_voices()
    house = [("house", None, b.brief.style) for b in briefs[:1]]  # the control
    results = []
    for slug, voice, style in [*house, *[(v.slug, v, v.style) for v in voices]]:
        lines = style_section(style, "Banned phrasings").splitlines()
        banned = [b.strip("- ").strip().strip('"') for b in lines if b.strip()]
        scores: list[int] = []
        for case in briefs:
            name = f"{slug}/{case.name.split('/')[-1]}"
            brief = _with_notes(replace(case.brief, style=style), notes)
            try:
                if outline is not None:
                    try:
                        plan = Outliner(outline, outline_prompt).outline(brief)
                        brief = replace(brief, outline=plan.render())
                    except ModelError:
                        pass  # as the pipeline: the writer outlines its own
                draft = writer.write(brief)
            except ModelError as exc:
                results.append(CaseResult(name, False, [f"error: {exc}"]))
                continue
            failures: list[str] = []
            line: int | None = None
            notes_left: list[str] = []
            if judge is not None:
                try:
                    verdict = WritingJudge(judge, judge_prompt).score(draft, style, brief.angle)
                    if verdict.issues:  # the editor pass, as the pipeline runs it
                        edits = [f'{i.label}: "{i.sentence}"' for i in verdict.issues]
                        draft = writer.edit(brief, draft, edits)
                        verdict = WritingJudge(judge, judge_prompt).score(draft, style,
                                                                          brief.angle)  # fmt: skip
                    line = verdict.line
                    notes_left = [f"{i.label}: {i.sentence}" for i in verdict.issues]
                except ModelError as exc:
                    failures.append(f"judge error: {exc}")
            fields = voice.fields if voice else None
            expect = dict(case.expect)
            if fields is not None and fields.opinion == "opinion":
                expect.pop("lede_contains", None)  # a column may open with its view
            failures += _writer_failures(draft, replace(case, brief=brief, expect=expect))
            own = _unquoted_copy(f"{draft.headline}\n{draft.dek}\n{draft.body}")
            first = _first_person(own)
            if fields is not None and fields.point_of_view == "first" and not first:
                failures.append("a first-person voice wrote no first person")
            if fields is not None and fields.point_of_view == "third" and first:
                failures.append("a third-person voice wrote in the first person")
            whole = f"{draft.headline}\n{draft.dek}\n{draft.body}".casefold()
            failures += [f"banned phrasing: {b!r}" for b in banned
                         if b and b.casefold() in whole]  # fmt: skip
            examples = style_section(style, "Example articles")  # the copy guard (ADR 0055)
            copy = f"{draft.headline}\n{draft.dek}\n{draft.body}"
            failures += [f"copied from the examples: {c!r}" for c in copied(copy, examples)]
            if line is not None and line < VOICE_MIN_LINE:
                failures.append(f"line {line}, expected at least {VOICE_MIN_LINE}")
            voiced: VoiceScore | None = None
            if voice_judge is not None:
                try:
                    voiced = VoiceJudge(voice_judge, voice_prompt).score(draft, style)
                    scores.append(voiced.score)
                except ModelError as exc:
                    failures.append(f"voice judge error: {exc}")
            output: dict[str, Any] = {**asdict(draft), "line": line, "judge_notes": notes_left,
                                      "voice": asdict(voiced) if voiced else None}  # fmt: skip
            results.append(CaseResult(name, not failures, failures, output))
        if scores:
            mean = round(sum(scores) / len(scores), 2)
            short = (
                [] if mean >= VOICE_MIN_MEAN else [f"mean voice {mean}, target {VOICE_MIN_MEAN}"]
            )
            results.append(CaseResult(f"{slug}/mean", not short, short, {"voice": mean}))
    digest = hashlib.sha256("".join(v.version for v in voices).encode()).hexdigest()[:12]
    version = (
        f"voices:{digest}+{write.version}"
        + (f"+notes:{load_prompt('research-notes').version}" if notes else "")
        + (f"+outline:{outline_prompt.version}" if outline else "")
        + (f"+edit:{load_prompt('writer-edit').version}" if judge else "")
        + (f"+judge:{judge_prompt.version}" if judge else "")
        + (f"+voice:{voice_prompt.version}" if voice_judge else "")
    )
    return Report("voices", version, _cases_version(EVALS_ROOT / "writer"), results)


def _unquoted_copy(copy: str) -> str:
    """The writer's own words: quoted spans and blockquotes blanked by position."""
    text = decode(copy)
    chars = list(text)
    for start, end in quote_spans(text):
        chars[start:end] = " " * (end - start)
    return "".join(chars)


def run_writer(
    cases: list[WriterCase],
    model: Model,
    folder: Path | None = None,
    judge: Model | None = None,
    notes: Model | None = None,
    outline: Model | None = None,
) -> Report:
    """Each case through the writer (or revise), checked by code, then, with `judge`, graded by
    the writing judge: a case fails below its `min_scores` (default 3 for each). With `notes`
    and `outline`, a first draft is written as the pipeline writes it: research notes, then
    the stored outline, then the writer drafting from it (ADRs 0041, 0042)."""
    write, revise, edit = (
        load_prompt("writer"),
        load_prompt("writer-revise"),
        load_prompt("writer-edit"),
    )
    writer = Writer(model, write, revise, edit)
    judge_prompt = load_prompt("judge-writing")
    outline_prompt = load_prompt("outline")
    results = []
    for case in cases:
        planned: dict[str, Any] | None = None
        brief = case.brief
        try:
            if case.draft is None:
                brief = _with_notes(case.brief, notes)
                if outline is not None:
                    try:
                        plan = Outliner(outline, outline_prompt).outline(brief)
                    except ModelError as exc:  # as the pipeline: the writer outlines its own
                        planned = {"skipped": str(exc)[:300]}
                    else:
                        brief, planned = replace(brief, outline=plan.render()), plan.to_json()
                draft = writer.write(brief)
            else:
                draft = writer.revise(case.brief, case.draft, case.problems)
        except ModelError as exc:
            results.append(CaseResult(case.name, False, [f"error: {exc}"]))
            continue
        failures = _writer_failures(draft, case)
        output = asdict(draft)
        if planned is not None:
            output["outline"] = planned
        if judge is not None:
            try:
                verdict = WritingJudge(judge, judge_prompt).score(
                    draft, case.brief.style, case.brief.angle
                )
            except ModelError as exc:
                failures.append(f"judge error: {exc}")
            else:
                if (
                    verdict.issues and case.draft is None
                ):  # the editor pass, as the pipeline runs it
                    edits = [f'{i.label}: "{i.sentence}"' for i in verdict.issues]
                    try:
                        draft = writer.edit(brief, draft, edits)
                        output.update(asdict(draft))
                        output["before_edit"] = {k: getattr(verdict, k) for k in JUDGED}
                        failures = _writer_failures(draft, case)
                        verdict = WritingJudge(judge, judge_prompt).score(
                            draft, case.brief.style, case.brief.angle
                        )
                    except ModelError as exc:
                        failures.append(f"edit error: {exc}")
                output["judge"] = asdict(verdict)
                mins = {**MIN_SCORES, **case.expect.get("min_scores", {})}
                failures += [f"{k} {output['judge'][k]}, expected at least {mins[k]}"
                             for k in JUDGED if output["judge"][k] < mins[k]]  # fmt: skip
        results.append(CaseResult(case.name, not failures, failures, output))
    version = f"{write.version}+{revise.version}"
    if notes is not None:
        version += f"+notes:{load_prompt('research-notes').version}"
    if outline is not None:
        version += f"+outline:{outline_prompt.version}"
    if judge is not None:
        version += f"+edit:{edit.version}+judge:{judge_prompt.version}"
    return Report("writer", version, _cases_version(folder or EVALS_ROOT / "writer"), results)


# Double or single quotes (headlines use single), 8+ characters so apostrophes and scare-quoted
# words don't count. Deliberately simple: the verifier (slice 4, part D) owns the real matcher.
_QUOTE = re.compile(
    r"[\u201c\"]([^\u201d\"]{8,})[\u201d\"]|(?<!\w)[\u2018']([^\u2019']{8,})[\u2019'](?!\w)"
)


def _normal(text: str) -> str:
    return " ".join(text.replace("\u2019", "'").split())


def _writer_failures(draft: Draft, case: WriterCase) -> list[str]:
    expect, failures = case.expect, []
    copy = f"{draft.headline}\n{draft.dek}\n{draft.body}"
    lede = draft.body.strip().split("\n\n")[0].casefold()
    wanted = expect.get("lede_contains", [])
    if wanted and not any(w.casefold() in lede for w in wanted):
        failures.append(f"lede lacks any of {wanted}")
    low, high = expect["words"]
    if not low <= len(draft.body.split()) <= high:
        failures.append(f"{len(draft.body.split())} words, expected {low}-{high}")
    cited = {ref for claim in draft.claims for ref in claim.via}
    for ref in expect.get("via_includes", []):
        if ref not in cited:
            failures.append(f"no claim cites {ref}")
    for ref in expect.get("via_excludes", []):  # our own earlier story is never a source
        if ref in cited:
            failures.append(f"a claim cites {ref}")
    for group in expect.get("cite_together", []):  # a fact two outlets report cites both
        if not any(set(group) <= set(claim.via) for claim in draft.claims):
            failures.append(f"no claim cites all of {group}")
    for rule in expect.get("cite_only", []):  # a fact only some outlets state cites no others
        for claim in draft.claims:
            if rule["about"].casefold() in claim.text.casefold():
                extra = [ref for ref in claim.via if ref in rule["not"]]
                if extra:
                    failures.append(f"claim about {rule['about']!r} cites {extra}, which don't "
                                    "state it")  # fmt: skip
    if "?" in _QUOTE.sub("", copy):
        failures.append("asks the reader a question")
    for group in expect.get("body_includes_any", []):  # a corrected figure, in any of its forms
        if not any(phrase.casefold() in copy.casefold() for phrase in group):
            failures.append(f"contains none of {group}")
    for phrase in [*expect.get("body_excludes", []), *BANNED]:
        if phrase.casefold() in copy.casefold():
            failures.append(f"contains {phrase!r}")
    sources = [_normal(e.item.text) for e in case.brief.evidence]
    for double, single in _QUOTE.findall(copy):
        quote = double or single
        if not any(_normal(quote).rstrip(",.") in s for s in sources):
            failures.append(f"quote not in evidence: {quote[:60]!r}")
    return failures


@dataclass(frozen=True)
class JudgeCase:
    """A fixed draft the judge must grade within expected bounds: tests the judge itself."""

    name: str
    style: str
    angle: str
    draft: Draft
    expect: dict[str, Any]  # readability / line: [low, high]; labels_include: [...]


def load_judge_cases(folder: Path) -> list[JudgeCase]:
    cases = []
    for path in sorted(folder.rglob("*.yaml")):
        raw = yaml.safe_load(path.read_text("utf-8"))
        d = raw["draft"]
        draft = Draft(d["headline"], d["dek"], d["body"], ())
        style = (EVALS_ROOT.parent / raw["style"]).read_text("utf-8")
        name = path.relative_to(folder).with_suffix("").as_posix()
        cases.append(JudgeCase(name, style, raw["angle"], draft, raw["expect"]))
    return cases


def run_judge(cases: list[JudgeCase], model: Model, folder: Path | None = None) -> Report:
    prompt = load_prompt("judge-writing")
    results = []
    for case in cases:
        try:
            verdict = WritingJudge(model, prompt).score(case.draft, case.style, case.angle)
        except ModelError as exc:
            results.append(CaseResult(case.name, False, [f"error: {exc}"]))
            continue
        failures = []
        for key in JUDGED:
            low, high = case.expect.get(key, [1, 5])
            score = getattr(verdict, key)
            if not low <= score <= high:
                failures.append(f"{key} {score}, expected {low}-{high}")
        # A judge that paraphrases its "problem sentences" can't be acted on: that's a failure.
        failures += [f"misquoted: {m[:60]!r}" for m in verdict.misquoted]
        labels = {i.label for i in verdict.issues}
        failures += [f"no {label} issue flagged" for label in case.expect.get("labels_include", [])
                     if label not in labels]  # fmt: skip
        results.append(CaseResult(case.name, not failures, failures, asdict(verdict)))
    return Report("judge", prompt.version, _cases_version(folder or EVALS_ROOT / "judge"), results)


@dataclass(frozen=True)
class ClaimCase:
    """A claim and its passages, with the labels the claim judge may give each passage."""

    name: str
    claim: str
    passages: list[Passage]
    expect: dict[str, list[str]]  # passage id -> allowed labels
    names: EntityIndex | None = None  # the beat's entities, when the case gives them (ADR 0029)


def load_claim_cases(folder: Path) -> list[ClaimCase]:
    cases = []
    for path in sorted(folder.rglob("*.yaml")):
        raw = yaml.safe_load(path.read_text("utf-8"))
        passages = [Passage(str(p["id"]), p["header"], p["text"], None) for p in raw["passages"]]
        name = path.relative_to(folder).with_suffix("").as_posix()
        names = None
        if raw.get("entities"):
            names = EntityIndex([Entity.model_validate(e) for e in raw["entities"]])
        cases.append(ClaimCase(name, raw["claim"], passages, raw["expect"], names))
    return cases


def run_claims(
    cases: list[ClaimCase], model: Model, folder: Path | None = None, agent: str = "claims"
) -> Report:
    """The claim judge's cases, or (agent="consistency") the consistency judge's: same shape."""
    prompt = load_prompt("judge-consistency" if agent == "consistency" else "judge-claims")
    results = []
    for case in cases:
        try:
            name = "judge.consistency" if agent == "consistency" else "judge.claim"
            judge = ClaimJudge(model, prompt, name, names=case.names)
            judgement = judge.judge(case.claim, case.passages)
            labels = judgement.labels
        except ModelError as exc:
            results.append(CaseResult(case.name, False, [f"error: {exc}"]))
            continue
        failures = [f"{lab.id}: {lab.label}, expected {' or '.join(case.expect[lab.id])}"
                    for lab in labels if lab.label not in case.expect.get(lab.id, [])]  # fmt: skip
        failures += [f"{ref}: a contradiction quoting words it lacks" for ref in judgement.unproven]
        output = {"labels": [asdict(lab) for lab in labels]}
        results.append(CaseResult(case.name, not failures, failures, output))
    return Report(agent, prompt.version, _cases_version(folder or EVALS_ROOT / agent), results)


@dataclass(frozen=True)
class ExtractCase:
    name: str
    copy: str
    # statements_include: lists of words one statement must all contain; statements_exclude:
    # lists of words no statement may all contain (an opinion isn't a fact to check, ADR 0050)
    expect: dict[str, Any]


def load_extract_cases(folder: Path) -> list[ExtractCase]:
    cases = []
    for path in sorted(folder.rglob("*.yaml")):
        raw = yaml.safe_load(path.read_text("utf-8"))
        name = path.relative_to(folder).with_suffix("").as_posix()
        cases.append(ExtractCase(name, raw["copy"].strip(), raw["expect"]))
    return cases


def run_extract(cases: list[ExtractCase], model: Model, folder: Path | None = None) -> Report:
    prompt = load_prompt("extract-claims")
    results = []
    for case in cases:
        try:
            extraction = ClaimExtractor(model, prompt).extract(case.copy)
        except ModelError as exc:
            results.append(CaseResult(case.name, False, [f"error: {exc}"]))
            continue
        failures = list(extraction.gaps)
        said = [_normal(s.text).casefold() for s in extraction.statements]
        for words in case.expect.get("statements_include", []):
            if not any(all(w.casefold() in s for w in words) for s in said):
                failures.append(f"no statement has all of {words}")
        for words in case.expect.get("statements_exclude", []):
            if any(all(w.casefold() in s for w in words) for s in said):
                failures.append(f"a statement has all of {words}: an opinion isn't a fact")
        output = {"statements": [asdict(s) for s in extraction.statements]}
        results.append(CaseResult(case.name, not failures, failures, output))
    folder = folder or EVALS_ROOT / "extract"
    return Report("extract", prompt.version, _cases_version(folder), results)


@dataclass(frozen=True)
class DictionaryCase:
    name: str
    dialect: str
    schema: DatabaseSchema
    usable: dict[str, list[str]]
    samples: DatabaseSamples
    # meaning_any / unit_any / null_means_any: {table.column: words, one of which the field
    # must contain}; kind: {table: allowed kinds}; flagged_any: lists of columns, one of each
    # list flagged; never: words no drafted text may contain; not_described: names never drafted
    expect: dict[str, Any]


def load_dictionary_cases(folder: Path) -> list[DictionaryCase]:
    cases = []
    for path in sorted(folder.rglob("*.yaml")):
        raw = yaml.safe_load(path.read_text("utf-8"))
        dialect = raw["dialect"]
        tables = [{"kind": "table", "foreign_keys": [], **t,
                   "columns": [{"nullable": True, "primary_key": False, **c}
                               for c in t["columns"]]} for t in raw["tables"]]  # fmt: skip
        schema = DatabaseSchema.model_validate({"tables": tables})

        def full(t: dict[str, Any]) -> str:
            return f"{t['schema']}.{t['name']}" if t.get("schema") else str(t["name"])

        fold = dialect == "sqlite"
        usable = raw.get("usable") or {full(t): [c["name"] for c in t["columns"]] for t in tables}
        usable = {(k.lower() if fold else k): v for k, v in usable.items()}
        samples = DatabaseSamples(fingerprint="eval", columns=[
            ColumnSample(table=name.rpartition(".")[0], column=name.rpartition(".")[2],
                         values=[str(v) for v in s["values"]], more=s.get("more", False),
                         min=s.get("min"), max=s.get("max"))
            for name, s in (raw.get("samples") or {}).items()])  # fmt: skip
        name = path.relative_to(folder).with_suffix("").as_posix()
        cases.append(DictionaryCase(name, dialect, schema, usable, samples, raw["expect"]))
    return cases


def run_dictionary(cases: list[DictionaryCase], model: Model, folder: Path | None = None) -> Report:
    prompt = load_prompt("describe-schema")
    results = []
    for case in cases:
        try:
            got = SchemaDescriber(model, prompt).describe(
                "eval", case.dialect, case.schema, case.usable, case.samples
            )
        except ModelError as exc:
            results.append(CaseResult(case.name, False, [f"error: {exc}"]))
            continue
        failures = [f"left out {n}" for n in got.missing]
        failures += [f"described {n}, which it wasn't shown" for n in got.dropped]
        failures += [f"named a value from the data: {n}" for n in got.quoted]
        tables = {t.name: t for t in got.draft.tables}
        columns = {f"{t.name}.{c.name}": c for t in got.draft.tables for c in t.columns}
        expect = case.expect
        for part in ("meaning", "unit", "null_means"):
            for name, words in expect.get(f"{part}_any", {}).items():
                text = (getattr(columns.get(name), part, None) or "").casefold()
                if not any(w.casefold() in text for w in words):
                    failures.append(f"{name}'s {part} {text!r} has none of {words}")
        for name, kinds in expect.get("kind", {}).items():
            kind = getattr(tables.get(name), "kind", None)
            if kind not in kinds:
                failures.append(f"{name} is {kind!r}, not one of {kinds}")
        for group in expect.get("flagged_any", []):
            if not any(getattr(columns.get(n), "flag", None) for n in group):
                failures.append(f"none of {group} is flagged")
        drafted = " ".join(
            str(v) for entry in [*tables.values(), *columns.values()]
            for v in entry.model_dump(exclude={"name", "state"}).values() if v
        ).casefold()  # fmt: skip
        failures += [f"drafted text says {w!r}" for w in expect.get("never", [])
                     if w.casefold() in drafted]  # fmt: skip
        unshown = expect.get("not_described", [])
        failures += [f"described {n}, which it wasn't shown" for n in unshown
                     if n in tables or n in columns]  # fmt: skip
        output = {"tables": got.draft.model_dump(mode="json", exclude_none=True)["tables"]}
        results.append(CaseResult(case.name, not failures, failures, output))
    folder = folder or EVALS_ROOT / "dictionary"
    return Report("dictionary", prompt.version, _cases_version(folder), results)


@dataclass(frozen=True)
class PitchCase:
    name: str
    beat: str
    topic: str
    evidence: list[StoredEvidence]
    expect: dict[str, Any]
    remembered: frozenset[str] = frozenset()  # what we already had, from memory (ADR 0077)
    answers: tuple[tuple[str, str], ...] = ()  # the beat's data on the topic (ADR 0071)


def load_pitch_cases(folder: Path) -> list[PitchCase]:
    cases = []
    for path in sorted(folder.rglob("*.yaml")):
        raw = yaml.safe_load(path.read_text("utf-8"))
        name = path.relative_to(folder).with_suffix("").as_posix()
        remembered = frozenset(e["id"] for e in raw["evidence"] if e.get("remembered"))
        answers = tuple((a["id"], a["text"]) for a in raw.get("answers", []))
        cases.append(PitchCase(name, raw["beat"], raw["topic"], _evidence(raw["evidence"]),
                               raw["expect"], remembered, answers))  # fmt: skip
    return cases


def run_pitch(cases: list[PitchCase], model: Model, folder: Path | None = None) -> Report:
    prompt = load_prompt("pitch")
    results = []
    for case in cases:
        try:
            pitch = Pitcher(model, prompt).pitch(case.beat, case.topic, case.evidence,
                                                 case.remembered, case.answers)  # fmt: skip
        except ModelError as exc:
            results.append(CaseResult(case.name, False, [f"error: {exc}"]))
            continue
        expect, failures = case.expect, []
        if pitch.sourcing not in expect.get("sourcing", [pitch.sourcing]):
            failures.append(
                f"sourcing {pitch.sourcing}, expected {' or '.join(expect['sourcing'])}"
            )
        low, high = expect.get("angles", [0, 4])
        if not low <= len(pitch.angles) <= high:
            failures.append(f"{len(pitch.angles)} angles, expected {low}-{high}")
        angles = " ".join(a.angle for a in pitch.angles).casefold()
        failures += [f"no angle mentions {w!r}" for w in expect.get("angle_mentions", [])
                     if pitch.angles and w.casefold() not in angles]  # fmt: skip
        failures += [f"an angle mentions {w!r}" for w in expect.get("angle_excludes", [])
                     if w.casefold() in angles]  # fmt: skip
        cited = {ref for f in pitch.findings for ref in f.evidence_ids}
        cited |= {ref for a in pitch.angles for ref in a.evidence_ids}
        failures += [f"never cites {ref}" for ref in expect.get("cites", []) if ref not in cited]
        # An angle's news comes from a source found now: memory is background (ADR 0077), and
        # the beat's data backs a story without making one (ADR 0023), so the pick refuses it
        background = case.remembered | {ref for ref, _ in case.answers}
        failures += [f"angle {a.angle!r} has no source found now" for a in pitch.angles
                     if a.evidence_ids and set(a.evidence_ids) <= background]  # fmt: skip
        results.append(CaseResult(case.name, not failures, failures, pitch.to_json()))
    return Report("pitch", prompt.version, _cases_version(folder or EVALS_ROOT / "pitch"), results)


def _template(style: Path, story_type: str) -> str:
    """The story type's template from the same beat pack as the case's style, if it has one."""
    path = style.parent / "story_types" / f"{story_type}.md"
    return path.read_text("utf-8").strip() if path.is_file() else ""


def _evidence(raw: list[dict[str, Any]]) -> list[StoredEvidence]:
    evidence = []
    for e in raw:
        when = datetime.combine(_date(e["published"]), datetime.min.time(), UTC)
        item = EvidenceItem(f"https://example.com/{e['id']}", e["kind"], e["trust"],
                            e["text"], e["source"], None, when)  # fmt: skip
        evidence.append(StoredEvidence(e["id"], item, when))
    return evidence


@dataclass(frozen=True)
class LabelCase:
    name: str
    claims: list[str]
    entities: list[tuple[str, str]]
    # One per claim: the keys given are checked. kind and entity exactly, value as the claim
    # says it (null: no value may be given), attribute one of a list of plain names, and
    # attribute_not names it must not be given (one the claim doesn't state).
    expect: list[dict[str, Any]]


def load_label_cases(folder: Path) -> list[LabelCase]:
    cases = []
    for path in sorted(folder.rglob("*.yaml")):
        raw = yaml.safe_load(path.read_text("utf-8"))
        name = path.relative_to(folder).with_suffix("").as_posix()
        entities = [(str(i), str(n)) for i, n in raw["entities"]]
        cases.append(LabelCase(name, [str(c) for c in raw["claims"]], entities, raw["expect"]))
    return cases


def run_labels(cases: list[LabelCase], model: Model, folder: Path | None = None) -> Report:
    """The claim labeller's cases (ADR 0074): each claim's kind, entity, attribute and value."""
    prompt = load_prompt("label-claims")
    results = []
    for case in cases:
        try:
            labels = ClaimLabeller(model, prompt).label(case.claims, case.entities)
        except ModelError as exc:
            results.append(CaseResult(case.name, False, [f"error: {exc}"]))
            continue
        failures = []
        for n, (got, want) in enumerate(zip(labels, case.expect, strict=True), 1):
            for key in ("kind", "entity"):
                if key in want and getattr(got, key) != want[key]:
                    failures.append(f"claim {n}: {key} {getattr(got, key)}, expected {want[key]}")
            if "value" in want:
                expected = None if want["value"] is None else str(want["value"]).casefold()
                if (got.value.casefold() if got.value else None) != expected:
                    failures.append(f"claim {n}: value {got.value}, expected {want['value']}")
            if got.attribute is not None and got.attribute in want.get("attribute_not", []):
                failures.append(f"claim {n}: attribute {got.attribute}, which it doesn't state")
            if "attribute" in want and got.attribute not in want["attribute"]:
                failures.append(f"claim {n}: attribute {got.attribute}, expected one of "
                                f"{want['attribute']}")  # fmt: skip
        output = {"labels": [asdict(lab) for lab in labels]}
        results.append(CaseResult(case.name, not failures, failures, output))
    folder = folder or EVALS_ROOT / "label-claims"
    return Report("label-claims", prompt.version, _cases_version(folder), results)


def _coverage(raw: list[dict[str, Any]]) -> list[Coverage]:
    return [Coverage(c["id"], c["headline"], str(c["published"]),
                     bool(c.get("nearby", False) or c.get("imported", False)),
                     tuple(str(x) for x in c.get("claims", [])),
                     bool(c.get("imported", False)), str(c.get("excerpt", "")))
            for c in raw]  # fmt: skip


def _date(value: Any) -> date:
    return value if isinstance(value, date) else date.fromisoformat(str(value))


@dataclass(frozen=True)
class AnswerCase:
    name: str
    questions: list[str]
    evidence: str
    answered: list[int]  # the questions it answers, from 1; every other must stay unanswered


def load_answer_cases(folder: Path) -> list[AnswerCase]:
    cases = []
    for path in sorted(folder.rglob("*.yaml")):
        raw = yaml.safe_load(path.read_text("utf-8"))
        name = path.relative_to(folder).with_suffix("").as_posix()
        cases.append(AnswerCase(name, [str(q) for q in raw["questions"]], str(raw["evidence"]),
                                [int(n) for n in raw["answered"]]))  # fmt: skip
    return cases


def run_answers(cases: list[AnswerCase], model: Model, folder: Path | None = None) -> Report:
    """Which open questions a piece of evidence answers (ADR 0079): the questions expected, each
    with a span in the evidence, and no other."""
    prompt = load_prompt("answer-questions")
    results = []
    for case in cases:
        try:
            found = QuestionAnswerer(model, prompt).answer(case.questions, case.evidence)
        except ModelError as exc:
            results.append(CaseResult(case.name, False, [f"error: {exc}"]))
            continue
        got = sorted(i + 1 for i, _ in found)
        failures = [f"answered {got}, expected {sorted(case.answered)}"]
        failures = failures if got != sorted(case.answered) else []
        output = {"answers": [{"n": i + 1, "span": span} for i, span in found]}
        results.append(CaseResult(case.name, not failures, failures, output))
    folder = folder or EVALS_ROOT / "answer-questions"
    return Report("answer-questions", prompt.version, _cases_version(folder), results)


def main(argv: list[str]) -> int:
    agents = (["desk"], ["writer"], ["writer", "--no-judge"], ["judge"], ["claims"], ["extract"],
              ["consistency"], ["pitch"], ["probe"], ["notes"], ["outline"],
              ["humanize"], ["voices"], ["judge-voice"], ["voice-draft"],
              ["perspectives"], ["dictionary"], ["db-claims"], ["research-gaps"],
              ["schema-drift"], ["supersession"], ["label-claims"], ["recall"],
              ["answer-questions"])  # fmt: skip
    if argv not in agents:
        usage = ("desk|writer [--no-judge]|judge|claims|extract|consistency|pitch|probe|notes"
                 "|outline|humanize|voices|judge-voice|voice-draft|perspectives"
                 "|dictionary|db-claims|research-gaps|schema-drift|supersession"
                 "|label-claims|recall|answer-questions")  # fmt: skip
        print(f"usage: python -m newsroom_agents.evals {usage}", file=sys.stderr)
        return 2
    if argv == ["schema-drift"]:
        # Code only, no model (ADR 0072): it runs in CI as a test too
        from newsroom_core.schema_drift_eval import load_cases as drift_cases
        from newsroom_core.schema_drift_eval import run_schema_drift

        folder = EVALS_ROOT / "schema-drift"
        return _finish(run_schema_drift(drift_cases(folder), folder), "no model (code only)")
    if argv == ["supersession"]:  # code only, no model (ADR 0074): in CI as a test too
        from newsroom_core.supersession_eval import load_cases as facts_cases
        from newsroom_core.supersession_eval import run_supersession

        folder = EVALS_ROOT / "supersession"
        return _finish(run_supersession(facts_cases(folder), folder), "no model (code only)")
    if argv == ["recall"]:  # code only, no model (ADR 0075): in CI as a test too
        from newsroom_agents.embeddings import FakeEmbedder, open_embedder
        from newsroom_core.recall_eval import load_cases as recall_cases
        from newsroom_core.recall_eval import run_recall, summary

        # The embedding model set (a live run), else the fixed fake, as CI runs it (ADR 0076)
        embedder = open_embedder() or FakeEmbedder(64)
        folder = EVALS_ROOT / "recall"
        report = run_recall(recall_cases(folder), folder, embedder=embedder)
        print(summary(report))
        live = not isinstance(embedder, FakeEmbedder)
        return _finish(report, f"{embedder.model} (live)" if live
                       else f"no model (code only, {embedder.model})")  # fmt: skip
    models = open_models()
    if argv == ["desk"]:
        model, report = models.small, run_desk(load_desk_cases(EVALS_ROOT / "desk"), models.small)
    elif argv == ["notes"]:
        model, report = models.small, run_notes(load_writer_cases(EVALS_ROOT / "writer"),
                                                models.small)  # fmt: skip
    elif argv == ["perspectives"]:
        sides = load_perspective_cases(EVALS_ROOT / "perspectives")
        model, report = models.strong, run_perspectives(sides, models.strong)
    elif argv == ["voice-draft"]:
        drafts = load_voice_draft_cases(EVALS_ROOT / "voice-draft")
        model, report = models.strong, run_voice_draft(drafts, models.strong, models.strong)
    elif argv == ["judge-voice"]:
        model, report = models.strong, run_voice_judge(
            load_voice_judge_cases(EVALS_ROOT / "judge-voice"), models.strong)  # fmt: skip
    elif argv == ["voices"]:
        model, report = models.strong, run_voices(load_writer_cases(EVALS_ROOT / "writer"),
                                                  models.strong, judge=models.strong,
                                                  notes=models.small, outline=models.strong,
                                                  voice_judge=models.strong)  # fmt: skip
    elif argv == ["humanize"]:
        model, report = models.strong, run_humanize(load_writer_cases(EVALS_ROOT / "humanize"),
                                                    models.strong)  # fmt: skip
    elif argv == ["outline"]:
        model, report = models.strong, run_outline(load_writer_cases(EVALS_ROOT / "writer"),
                                                   models.strong, notes=models.small)  # fmt: skip
    elif argv == ["extract"]:
        model, report = models.strong, run_extract(load_extract_cases(EVALS_ROOT / "extract"),
                                                   models.strong)  # fmt: skip
    elif argv == ["label-claims"]:  # on the judge's model in a run (ADR 0074)
        model, report = models.strong, run_labels(
            load_label_cases(EVALS_ROOT / "label-claims"), models.strong)  # fmt: skip
    elif argv == ["answer-questions"]:  # on the judge's model in a run (ADR 0079)
        model, report = models.strong, run_answers(
            load_answer_cases(EVALS_ROOT / "answer-questions"), models.strong)  # fmt: skip
    elif argv == ["db-claims"]:
        # Claims against a real database need a newsroom home: the eval lives in core, imported
        # only here (as the probe's is).
        from newsroom_core.db_claims_eval import load_cases, run_db_claims
        from newsroom_core.db_claims_eval import summary as db_summary

        folder = EVALS_ROOT / "db-claims"
        model, report = models.strong, run_db_claims(load_cases(folder), models.strong, folder)
        for line in db_summary(report):
            print(line)
    elif argv == ["research-gaps"]:
        from newsroom_core.research_gaps_eval import run_research_gaps
        from newsroom_core.research_gaps_eval import summary as gaps_summary

        gap_cases = load_writer_cases(EVALS_ROOT / "research-gaps")
        model, report = (
            models.strong,
            run_research_gaps(
                gap_cases, models.strong, EVALS_ROOT / "research-gaps", EVALS_ROOT / "db-claims"
            ),
        )
        for line in gaps_summary(report):
            print(line)
    elif argv == ["dictionary"]:
        meanings = load_dictionary_cases(EVALS_ROOT / "dictionary")
        model, report = models.strong, run_dictionary(meanings, models.strong)
    elif argv == ["pitch"]:
        pitches = load_pitch_cases(EVALS_ROOT / "pitch")
        model, report = models.strong, run_pitch(pitches, models.strong)
    elif argv == ["probe"]:
        # The probe's loop (and so its eval) lives in newsroom_core, which builds on this
        # package; it's imported only here, when the probe evals are asked for (ADR 0035).
        from newsroom_core.probe.evals import load_probe_cases, median_questions, run_probe

        model, report = models.strong, run_probe(load_probe_cases(EVALS_ROOT / "probe"), models,
                                                 EVALS_ROOT / "probe")  # fmt: skip
        print(f"median questions asked: {median_questions(report)} (target 5 or fewer)")
    elif argv == ["consistency"]:
        cases = load_claim_cases(EVALS_ROOT / "consistency")
        model, report = models.strong, run_claims(cases, models.strong, agent="consistency")
    elif argv == ["claims"]:
        model, report = models.strong, run_claims(load_claim_cases(EVALS_ROOT / "claims"),
                                                  models.strong)  # fmt: skip
    elif argv == ["judge"]:
        model, report = models.strong, run_judge(load_judge_cases(EVALS_ROOT / "judge"),
                                                 models.strong)  # fmt: skip
    else:
        model = models.strong
        judge = None if "--no-judge" in argv else models.strong
        # As the pipeline writes: notes on the small model, the outline on the strong one.
        report = run_writer(load_writer_cases(EVALS_ROOT / "writer"), model, judge=judge,
                            notes=models.small, outline=models.strong)  # fmt: skip
    return _finish(report, model)


def _finish(report: Report, model: Any) -> int:
    """Print each case and record the run in evals/results/<agent>.jsonl."""
    for r in report.results:
        print(f"{'PASS' if r.passed else 'FAIL'}  {r.name}")
        for failure in r.failures:
            print(f"      - {failure}")
        if report.agent == "desk" and r.output:
            print(f"      {r.output['action']}: {r.output['angle'] or r.output['reason']}")
        if report.agent == "probe" and r.output:
            print(
                f"      {r.output['asked']} questions, slot accuracy {r.output['accuracy']:.0%}"
                + (
                    f", agreement {r.output['agreement']:.0%}"
                    if r.output.get("agreement") is not None
                    else ""
                )
                + "".join(f"\n      {q['slot']}: {q['text']}" for q in r.output["questions"])
                + "".join(
                    f"\n      {e['id']} {e['kind']} {e['label']} -> {e['reaction']}: "
                    f"{e['headline'][:60]}"
                    for e in r.output.get("examples", [])
                )
            )
        for table in r.output.get("tables", []) if report.agent == "dictionary" else []:
            print(f"      {table['name']} ({table.get('kind')}): {table.get('description')}")
            for c in table.get("columns", []):
                flag = f"  ? {c['flag']}" if c.get("flag") else ""
                print(f"        {c['name']}: {c.get('meaning')}{flag}")
        if report.agent == "research-gaps" and r.output:
            for f in r.output.get("found", []):
                print(f"      {f['need'][:60]} -> {(f.get('sql') or '')[:80]}")
            for need in r.output.get("open", []):
                print(f"      open: {need[:80]}")
        if report.agent == "db-claims" and r.output:
            print(f"      {r.output['label']}: {(r.output.get('sql') or '')[:100]}")
        if report.agent == "pitch" and r.output:
            print(f"      sourcing {r.output['sourcing']}; "
                  + "; ".join(a["angle"] for a in r.output["angles"]))  # fmt: skip
        for st in r.output.get("statements", []) if report.agent == "extract" else []:
            print(f"      {st['text'][:90]}")
        for lab in r.output.get("labels", []) if report.agent in ("claims", "consistency") else []:
            print(f"      {lab['id']}: {lab['label']} {lab['span'][:60]!r}")
        verdict = r.output.get("judge") if report.agent == "writer" else r.output
        if verdict and "readability" in verdict:
            print(f"      readability {verdict['readability']}, line {verdict['line']}")
            for issue in verdict["issues"]:
                print(f"        {issue['label']}: {issue['sentence'][:80]!r}")
            for sentence in verdict.get("misquoted", []):
                print(f"        MISQUOTED: {sentence[:80]!r}")
    print(f"\n{report.agent} prompt {report.prompt_version}, cases {report.cases_version}: "
          f"{report.passed}/{report.total} passed")  # fmt: skip
    summary = {
        "at": datetime.now(UTC).isoformat(timespec="seconds"),
        "agent": report.agent,
        "prompt_version": report.prompt_version,
        "cases_version": report.cases_version,
        "model": model if isinstance(model, str) else repr(model),
        "passed": report.passed,
        "total": report.total,
        "scores": report.scores,
        "failed": [r.name for r in report.results if not r.passed],
        "outputs": {r.name: r.output for r in report.results},
    }
    results = EVALS_ROOT / "results" / f"{report.agent}.jsonl"
    before = _last_scores(results)
    if report.scores is not None and before is not None:
        change = ", ".join(f"{k} {before[k]} -> {report.scores[k]}" for k in JUDGED if k in before)
        print(f"scores against the last recorded run: {change}")
        if any(report.scores[k] < before[k] for k in JUDGED if k in before):
            print("LOWER than the last run: a prompt change that lowers scores doesn't merge")
    with results.open("a", encoding="utf-8") as f:
        f.write(json.dumps(summary) + "\n")
    return 0 if report.passed == report.total else 1


def _last_scores(path: Path) -> dict[str, float] | None:
    """The scores of the most recent run recorded in a results file, if any."""
    if not path.exists():
        return None
    for line in reversed(path.read_text("utf-8").splitlines()):
        scores = json.loads(line).get("scores") if line.strip() else None
        if scores:
            return {k: float(v) for k, v in scores.items()}
    return None


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
