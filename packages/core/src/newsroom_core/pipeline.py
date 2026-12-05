"""The per-story pipeline (spec: Architecture). One candidate at a time:

    desk -> planned -> researched -> drafted -> verified/fixable (up to two revisions) -> queued

Every transition is logged with its reason, so a run can be replayed. A story always ends
`queued`: `approved` and `published` come from an approval, a person's or, for a clean story on
a beat that turns the publish gate on, the gate's through the same queue (ADR 0022). A story
still failing after two revisions is queued as blocked, with the verifier's report in the story
file's `review` block (ADR 0009). If anything fails mid-run, the chain ends with a `rejected`
event and no file is left. The log also records sub-steps the spec's status list doesn't name
(`fixable`, `revised`).

Threads (spec: Dedupe rule; ADR 0013) are assigned in code, not by the model. The beat's
`thread_kinds` (default: event) say which entities anchor a storyline: a candidate naming one
belongs to that entity's thread. Once a thread has a story, anything new on it is a follow-up to
the thread's latest story, whatever the desk called it; the desk can still skip it.
"""

import contextlib
import hashlib
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy import Engine

from newsroom_agents.answers import MAX_QUESTIONS, QuestionAnswerer
from newsroom_agents.claim_judge import ClaimJudge, Passage
from newsroom_agents.corroborate import Corroborates
from newsroom_agents.db_check import DbCheck, Found, answer_shown
from newsroom_agents.desk import Coverage, Desk, DeskDecision, DeskLead, check_decision
from newsroom_agents.extractor import ClaimExtractor
from newsroom_agents.fingerprint import score
from newsroom_agents.gaps import fill, needs_of
from newsroom_agents.humanize import Humanizer, draft_copy, voice_copy
from newsroom_agents.judge import WritingJudge
from newsroom_agents.labels import ClaimLabeller, Label
from newsroom_agents.models import Model, ModelError, ModelUnavailable
from newsroom_agents.outline import Outline, Outliner, check_quotes
from newsroom_agents.perspectives import Perspective, Perspectivist
from newsroom_agents.prompts import load_prompt
from newsroom_agents.quotes import extract_quotes, quote_in, quote_problems
from newsroom_agents.research import Researcher, ResearchNotes
from newsroom_agents.scout import TRUST_ORDER, Candidate
from newsroom_agents.style import label_for, style_section, voice_fields
from newsroom_agents.tells import detect
from newsroom_agents.verifier import Answer, Verification, Verifier, count_owners
from newsroom_agents.writer import (
    TARGET_WORDS,
    AnswerRead,
    Brief,
    Draft,
    DraftClaim,
    Writer,
    material_ids,
)
from newsroom_connectors import FactSource, open_fact_source
from newsroom_core.beatpack import BeatPack
from newsroom_core.change import changes
from newsroom_core.ids import new_story_id
from newsroom_core.storyfile import StoryFile, validate_story
from newsroom_memory.claims import FactLedger
from newsroom_memory.events import EventLog
from newsroom_memory.evidence import EvidenceStore, StoredEvidence
from newsroom_memory.items import content_words
from newsroom_memory.leads import Leads
from newsroom_memory.ledger import LedgerError, StoredStory, StoryLedger
from newsroom_memory.questions import OpenQuestion, OpenQuestions, Source, wording
from newsroom_memory.recall import QueryEmbedder, Recall
from newsroom_memory.research import ResearchStore
from newsroom_schema import Story
from newsroom_schema.beat import Research as ResearchSettings
from newsroom_schema.story import QueryAnswer

MAX_REVISIONS = 2
MAX_PAST_STORIES, MAX_PAST_CLAIMS = 10, 40
DEFAULT_THREAD_KINDS = ("event",)


@dataclass(frozen=True)
class Result:
    # ready: researched and outlined, waiting for Write article (auto-write off, ADR 0044)
    action: Literal["skipped", "ready", "queued", "blocked"]
    story_id: str | None
    verification: Verification | None
    reason: str
    thin: bool = False  # one source: never published without a person (ADR 0022)
    story_type: str | None = None  # as saved: a breaking story may wait by itself (ADR 0064)


@dataclass(frozen=True)
class HandWritten:
    """A person's story, saved (ADR 0046): what they should look at before approving it."""

    story_id: str
    warnings: list[str]  # quotes that don't match the story's stored evidence
    claims: int  # listed as needs_review
    claims_listed: bool  # False: the extractor couldn't list them, so there are none


class Pipeline:
    def __init__(
        self,
        pack: BeatPack,
        facts: FactSource,
        store: EvidenceStore,
        ledger: StoryLedger,
        events: EventLog,
        desk: Desk,
        writer: Writer,
        verifier: Verifier,
        editor: WritingJudge | None = None,
        corroborator: Corroborates | None = None,
        researcher: Researcher | None = None,
        research: ResearchStore | None = None,
        outliner: Outliner | None = None,
        extractor: ClaimExtractor | None = None,
        humanizer: Humanizer | None = None,
        perspectivist: Perspectivist | None = None,
        answers: Callable[[list[QueryAnswer], datetime], dict[str, Answer]] | None = None,
        database: Callable[[str, datetime], DbCheck | None] | None = None,
        find: Callable[[str, datetime], Found | None] | None = None,
        labeller: ClaimLabeller | None = None,
        dated: FactLedger | None = None,
        leads: Leads | None = None,
        answerer: QuestionAnswerer | None = None,
        recall: Recall | None = None,
        questions: OpenQuestions | None = None,
    ) -> None:
        self.pack, self.facts, self.store, self.ledger = pack, facts, store, ledger
        self.events, self.desk, self.writer, self.verifier = events, desk, writer, verifier
        self.editor = editor  # the editor pass: flags sentences, never rewrites
        # Looks for a second outlet before a one-outlet story is written (ADR 0030); set by
        # the run when it has web search.
        self.corroborator = corroborator
        # Research notes (ADR 0041) and the outline (ADR 0042) kept with each story: written by
        # `researcher` and `outliner`, stored in `research`. Without them the story is written
        # as before: no notes, and the writer drafts its own outline (ADR 0024).
        self.researcher, self.research, self.outliner = researcher, research, outliner
        # Lists a person's claims, unjudged (ADR 0046); the verifier has its own.
        self.extractor = extractor
        # The line edit for drafts the tells detector flags (ADR 0049), before the verifier.
        self.humanizer = humanizer
        # The perspective step, ported from STORM, at research depth Deep (ADR 0060).
        self.perspectivist = perspectivist
        # Reads the brief's database answers again before each check (ADR 0071)
        self.answers = answers
        # Checks a claim against the beat's databases (ADR 0071); None without one attached
        self.database = database
        # Asks the beat's databases what an outline point still needs (docs/memory.md Part 2,
        # the RaPID middle step; ADR 0071); None without one attached
        self.find = find
        # Finds this beat's related stories for the desk's coverage (ADR 0077); None: same
        # entities only, as before
        self.recall = recall
        self.questions = questions
        # Labels a verified story's claims as dated facts (ADR 0074); None without a judge
        self.labeller = labeller
        # What we've said, dated (ADR 0074): a superseded or retracted claim is never past
        # coverage a new story must agree with
        self.dated = dated
        self.leads = leads
        self.answerer = answerer

    @classmethod
    def open(
        cls,
        pack: BeatPack,
        engine: Engine,
        small: Model,
        strong: Model,
        judge: Model | None = None,
        editor: Model | None = None,
        notes: Model | None = None,
        outline: Model | None = None,
        humanize: Model | None = None,
        perspectives: Model | None = None,
        embedder: QueryEmbedder | None = None,
    ) -> "Pipeline":
        """A pipeline for one run. The fact source is opened fresh, so data is read as of now.
        With `judge`, the verifier also extracts every statement in the copy and runs the claim
        judge on that model (ADRs 0016, 0017). With `notes`, every story keeps research notes
        written on that model (ADR 0041); with `outline`, the story's outline is its own step on
        that model, kept with it, and the writer drafts from it (ADR 0042)."""
        facts = open_fact_source(pack.root, pack.beat, pack.entities)
        # The beat's entities tell the judge's span check who a quote or nickname refers to.
        claim_judge = (ClaimJudge(judge, load_prompt("judge-claims"), names=pack.index)
                       if judge else None)  # fmt: skip
        extractor = ClaimExtractor(judge, load_prompt("extract-claims")) if judge else None
        consistency = (ClaimJudge(judge, load_prompt("judge-consistency"), "judge.consistency")
                       if judge else None)  # fmt: skip
        return cls(
            pack,
            facts,
            EvidenceStore(engine, beat=pack.beat.beat),  # this beat's trust (issue #22)
            StoryLedger(engine),
            EventLog(engine),
            Desk(small, load_prompt("desk"), pack.beat.beat, pack.news, pack.editorial_line),
            Writer(
                strong,
                load_prompt("writer"),
                load_prompt("writer-revise"),
                load_prompt("writer-edit"),
            ),
            Verifier(
                facts,
                judge=claim_judge,
                extractor=extractor,
                consistency=consistency,
                examples=style_section(pack.style, "Example articles"),
            ),
            WritingJudge(editor, load_prompt("judge-writing")) if editor else None,
            researcher=Researcher(notes, load_prompt("research-notes")) if notes else None,
            research=ResearchStore(engine) if notes or outline else None,
            outliner=Outliner(outline, load_prompt("outline")) if outline else None,
            extractor=extractor,
            humanizer=Humanizer(humanize, load_prompt("humanize")) if humanize else None,
            perspectivist=(
                Perspectivist(perspectives, load_prompt("research-perspectives"))
                if perspectives
                else None
            ),
            labeller=ClaimLabeller(judge, load_prompt("label-claims")) if judge else None,
            dated=FactLedger(engine),
            leads=Leads(engine),
            answerer=QuestionAnswerer(judge, load_prompt("answer-questions")) if judge else None,
            recall=Recall(engine, embedder=embedder),
            questions=OpenQuestions(engine),
        )

    def process(
        self,
        candidate: Candidate,
        now: datetime,
        decision: DeskDecision | None = None,
        remembered: tuple[str, ...] = (),
        answers: Sequence[dict[str, Any]] = (),
    ) -> Result:
        """One candidate through the pipeline. `decision` is a person's (an assignment's angle,
        ADR 0023): it replaces the desk, and everything after (threads, the sourcing rule, the
        writer, the editor, the verifier, the queue) runs as for any story. `remembered`: the
        evidence ids an assignment's pitch had from memory (ADR 0077), material as background,
        never the candidate's own, so never a source for the sourcing rule or the verifier.
        `answers`: the database answers its pitch found (stored QueryAnswers, ADR 0071), read
        again now and material the story may cite, as research's are."""
        if now.tzinfo is None:
            raise ValueError("pass a time with a time zone (UTC), not a naive datetime")
        now = now.astimezone(UTC).replace(microsecond=0)
        key = _candidate_key(candidate)  # as the desk saw it, before any corroboration
        evidence = [e for e in map(self.store.get, candidate.evidence_ids) if e is not None]
        self._detect_changes(key, candidate, evidence, now)  # leads for the desk (ADR 0079)
        self._detect_answers(key, candidate, evidence, now)
        coverage, cited, threads = self._coverage(candidate.entities, _about(evidence), now)
        if decision is None:
            leads = self._leads_for(key, candidate, coverage, cited, now)
            decision = self.desk.decide(candidate, evidence, coverage, cited, leads)
        else:  # a person's decision (ADR 0023) obeys the desk's own rules
            if not set(decision.evidence_ids) <= set(candidate.evidence_ids):
                raise ValueError("a decision may only use the candidate's own evidence")
            check_decision(decision)
            if decision.follows in {c.story_id for c in coverage if c.nearby}:  # ADR 0077
                raise ValueError("a decision can't follow a related story: it names others")
            fresh = tuple(e for e in decision.evidence_ids if e not in cited)
            if not fresh:
                reason = "every item is already cited by one of our stories"
                self.events.record(key, "rejected", now, reason=reason)
                return Result("skipped", None, None, reason)
            decision = replace(decision, evidence_ids=fresh)
        if decision.action == "skip":
            self.events.record(key, "rejected", now, reason=decision.reason)
            return Result("skipped", None, None, decision.reason)
        if not (decision.story_type and decision.angle):
            raise ValueError("the desk pitched a story without a type or angle")
        thread, decision = self._thread(candidate, decision, threads)
        found = self._perspectives(candidate, decision, evidence, now)
        candidate, decision, evidence, added, tried = self._corroborated(
            candidate, decision, evidence, cited, now, tuple(p.search for p in found if p.search)
        )
        decision, lead, thin = self._sourcing(candidate, decision, evidence, added)
        if lead:
            self.events.record(key, "rejected", now, reason=lead)
            return Result("skipped", None, None, lead)
        # The writer gets our stories on the same entities: a related one was the desk's context
        coverage = self._with_followed([c for c in coverage if not c.nearby], decision.follows)

        story_id = new_story_id(now)
        self.events.record(story_id, "planned", now, action=decision.action,
                           angle=decision.angle, reason=decision.reason,
                           follows=decision.follows, thread=thread)  # fmt: skip
        try:
            return self._write_and_check(story_id, now, candidate, decision, evidence, coverage,
                                         thread, thin, added, tried,
                                         tuple(p.question for p in found),
                                         remembered, answers)  # fmt: skip
        except Exception as exc:
            with contextlib.suppress(Exception):  # never let logging hide the original error
                self.events.record(story_id, "rejected", now, reason=f"error: {exc}")
            raise

    def _write_and_check(
        self,
        story_id: str,
        now: datetime,
        candidate: Candidate,
        decision: DeskDecision,
        evidence: list[StoredEvidence],
        coverage: list[Coverage],
        thread: str | None,
        thin: bool = False,
        corroborated: frozenset[str] = frozenset(),
        corroboration_tried: bool = False,
        questions: tuple[str, ...] = (),
        remembered: tuple[str, ...] = (),
        answers: Sequence[dict[str, Any]] = (),
    ) -> Result:
        assert decision.story_type and decision.angle  # checked by the caller; for mypy
        material = [e for e in evidence if e.id in decision.evidence_ids]
        own = {e.id for e in material}
        recalled = [e for e in map(self.store.get, dict.fromkeys(remembered))
                    if e is not None and e.id not in own and _from_memory(e, now)]  # fmt: skip
        material += recalled  # background from memory (ADR 0077), as the outline's needs get it
        brief = replace(self._brief(candidate, decision, material, coverage, thin),
                        questions=questions,
                        remembered=frozenset(e.id for e in recalled))  # fmt: skip
        brief = self._found_again(brief, answers, now)  # an assignment's, read again now
        self.events.record(story_id, "researched", now, evidence=[e.id for e in material],
                           records=[r.via for r in brief.records],
                           remembered=sorted(brief.remembered),
                           answers=[a.id for a in brief.answers])  # fmt: skip
        notes = self._notes(story_id, now, brief)
        if notes is not None:  # the outline's questions now say which the sources answer
            brief = replace(brief, notes=notes.render(), questions=notes.asked() or brief.questions)
            # What the sources leave open stays on its entities, for new evidence (ADR 0079)
            self._keep_open(story_id, now, candidate.entities, "perspective",
                            [q.question for q in notes.questions if not q.answered])  # fmt: skip
        else:  # no notes to say: every question is open, so the outline guesses at none
            brief = replace(brief, questions=tuple(f"{q} (open)" for q in brief.questions))
        outline = self._outline(story_id, now, brief)
        if outline is not None:
            brief, outline = self._fill_gaps(story_id, now, brief, outline, candidate.entities)
            brief = replace(brief, outline=outline.render())
            material = brief.evidence  # with what memory gave the outline's needs
        if not self._auto_write():
            plan = _plan(candidate, decision, thread, thin, corroborated, corroboration_tried)
            if brief.answers:  # what research found in the database: the questions, never rows
                plan["answers"] = [a.model_dump(mode="json") for a in brief.answers]
            if brief.remembered:  # and in memory: the evidence ids
                plan["remembered"] = sorted(brief.remembered)
            return self._wait_to_write(story_id, now, candidate, decision, material, thread,
                                       thin, notes, outline, plan)  # fmt: skip
        return self._draft_and_check(story_id, now, now, candidate, decision, brief, material,
                                     thread, thin, notes, outline, corroborated,
                                     corroboration_tried)  # fmt: skip

    def write_ready(
        self, story_id: str, now: datetime, outline: dict[str, Any] | None = None
    ) -> Result:
        """Write a story that waits as ready_to_write (ADR 0044): from its stored plan, notes
        and outline (or `outline`, a person's edit of it), through the writer, the editor
        pass, the verifier and the queue, as if it had never stopped. Records are read fresh:
        facts about the present come from fact sources now. If writing fails, the story keeps
        waiting, so a person can try again."""
        if now.tzinfo is None:
            raise ValueError("pass a time with a time zone (UTC), not a naive datetime")
        now = now.astimezone(UTC).replace(microsecond=0)
        stored = self.ledger.get(story_id)
        if stored is None:
            raise ValueError(f"no story {story_id}")
        if stored.frontmatter.status != "ready_to_write":
            raise ValueError(f"{story_id} is {stored.frontmatter.status}, not ready to write")
        research = self.research.get(story_id) if self.research is not None else None
        if research is None or research.plan is None:
            raise ValueError(f"{story_id} has no stored plan to write from")
        plan = research.plan
        created = stored.frontmatter.created
        try:
            evidence = [e for e in map(self.store.get, plan["evidence_ids"]) if e is not None]
            if not evidence:
                raise ValueError(f"{story_id}: its evidence is gone")
            candidate = Candidate(tuple(plan["entities"]), tuple(e.id for e in evidence),
                                  created, created, max((e.item.trust for e in evidence),
                                                        key=TRUST_ORDER.__getitem__),
                                  tuple(plan.get("named", ())))  # fmt: skip
            decision = DeskDecision(plan["action"], plan["reason"], plan["story_type"],
                                    plan["angle"], plan.get("follows"),
                                    candidate.evidence_ids)  # fmt: skip
            # What research chose from memory: kept before the story was, and as this beat
            # rates it now (one it has made a lead since is no longer material)
            remembered = [e for e in map(self.store.get, plan.get("remembered", ()))
                          if e is not None and e.id not in candidate.evidence_ids
                          and _from_memory(e, created)]  # fmt: skip
            notes = ResearchNotes.from_json(research.notes) if research.notes else None
            stored_outline = Outline.from_json(research.outline) if research.outline else None
        except (KeyError, TypeError) as exc:
            raise ValueError(f"{story_id}: its stored plan or research is unreadable") from exc
        coverage = [c for c in self._coverage(candidate.entities)[0] if c.story_id != story_id]
        coverage = self._with_followed(coverage, decision.follows)
        thin, thread = bool(plan.get("thin")), plan.get("thread")
        evidence = [*evidence, *remembered]  # what memory gave the outline's needs, as then
        brief = replace(self._brief(candidate, decision, evidence, coverage, thin),
                        remembered=frozenset(e.id for e in remembered))  # fmt: skip
        brief = self._found_again(brief, plan.get("answers", ()), now)
        chosen = Outline.from_json(outline) if outline is not None else stored_outline
        if chosen is not None:
            citable = set(material_ids(brief))
            stray = sorted({v for p in chosen.points for v in p.via} - citable)
            if stray:
                raise ValueError(f"the outline cites what the story can't: {', '.join(stray)}")
            try:  # a person's edit is held to the quote rule like the model's outline
                check_quotes(chosen, {e.id: e.item.text for e in evidence})
            except ModelError as exc:
                raise ValueError(str(exc)) from exc
        brief = replace(brief, notes=notes.render() if notes else "",
                        outline=chosen.render() if chosen else "")  # fmt: skip
        self.events.record(story_id, "writing", now, edited_outline=outline is not None)
        try:
            return self._draft_and_check(story_id, now, created, candidate, decision, brief,
                                         evidence, thread, thin, notes, chosen,
                                         frozenset(plan.get("corroborated", ())),
                                         bool(plan.get("corroboration_tried")),
                                         waiting=stored, plan=plan)  # fmt: skip
        except Exception as exc:
            with contextlib.suppress(Exception):  # never let logging hide the original error
                self.events.record(story_id, "write_failed", now, reason=f"error: {exc}"[:300])
            raise

    def write_by_hand(
        self, story_id: str, now: datetime, headline: str, dek: str | None, body: str, by: str
    ) -> HandWritten:
        """I'll write it (ADR 0046): a person's own copy for a story waiting to be written. It
        skips the verifier and is saved as queued, `author: human`, for a person to approve.
        Its quotes are matched against the story's stored evidence, as warnings for the person,
        never blocks. Its claims are listed by the extractor, unjudged, and kept as
        needs_review with no sources, so nothing ever treats them as checked. Agents never
        change the person's words."""
        if now.tzinfo is None:
            raise ValueError("pass a time with a time zone (UTC), not a naive datetime")
        now = now.astimezone(UTC).replace(microsecond=0)
        headline, body = headline.strip(), body.strip()
        dek = (dek or "").strip() or None
        if not headline or not body:
            raise ValueError("a story needs a headline and a body")
        if not by.strip():
            raise ValueError("say who wrote it: a person's story is on their name")
        stored = self.ledger.get(story_id)
        if stored is None:
            raise ValueError(f"no story {story_id}")
        if stored.frontmatter.status != "ready_to_write":
            raise ValueError(f"{story_id} is {stored.frontmatter.status}, not ready to write")
        copy = "\n".join(part for part in (headline, dek, body) if part)
        warnings = self.quote_warnings(story_id, copy)
        claims, listed = [], self.extractor is not None
        if self.extractor is not None:
            try:
                extraction = self.extractor.extract(copy)
            except ModelError as exc:  # an outage too: a person's story is saved regardless
                listed = False
                self.events.record(story_id, "claims_not_listed", now, reason=str(exc)[:300])
            else:
                claims = [{"text": s.text, "verdict": "needs_review", "via": []}
                          for s in extraction.statements]  # fmt: skip
        data = stored.frontmatter.model_dump(mode="json", exclude_none=True)
        data.pop("review", None)  # nothing reviewed it
        data |= {"schema_version": 3, "author": "human", "status": "queued",
                 "headline": headline, "claims": claims}  # fmt: skip
        if label := self._label():  # a person's story in the beat's voice carries its label too
            data["label"] = label
        if dek:
            data["dek"] = dek
        else:
            data.pop("dek", None)
        story = StoryFile(Story.model_validate(data), f"\n{body}\n")
        validate_story(story)
        try:  # only if it's still waiting: a Write article may have got there first
            self.ledger.save(story.frontmatter, story.body, expect_status="ready_to_write")
        except LedgerError as exc:
            raise ValueError(str(exc)) from exc
        self.events.record(story_id, "drafted_by_hand", now, by=by, warnings=warnings,
                           claims=len(claims), claims_listed=listed)  # fmt: skip
        return HandWritten(story_id, warnings, len(claims), listed)

    def quote_warnings(self, story_id: str, copy: str) -> list[str]:
        return quote_warnings(self.ledger, self.store, story_id, copy)

    def _humanized(self, story_id: str, now: datetime, brief: Brief, draft: Draft) -> Draft:
        """Humanize (ADR 0049): only a draft the tells detector flags beyond a light pass, and
        only on a beat that leaves it on. The rewrite is used only if it held to the draft in
        code; otherwise the draft goes on as it was, and the log says why. Never a person's
        story: it doesn't come this way. The verifier checks whatever comes out."""
        writing = self.pack.beat.writing
        if self.humanizer is None or (writing is not None and writing.humanize is False):
            return draft
        tells = detect(draft_copy(draft))
        if tells.pass_ == "light":
            return draft
        voice = self.pack.voice  # a custom voice's fingerprint anchors the rewrite (ADR 0058)
        done = self.humanizer.humanize(brief, draft, tells, voice)
        if not done.used:
            self.events.record(story_id, "humanize_kept_draft", now, reason=done.reason,
                               before=tells.score)  # fmt: skip
            return draft
        after = detect(draft_copy(done.draft))
        # The draft as it was stays on the record, so what humanize changed can be seen.
        voiced = {} if voice is None else {
            "voice_before": score(voice_copy(draft), voice).total,
            "voice_after": score(voice_copy(done.draft), voice).total,
        }  # fmt: skip
        self.events.record(story_id, "humanized", now, level=tells.pass_, before=tells.score,
                           after=after.score, headline=done.draft.headline,
                           draft_before=draft_copy(draft), **voiced)  # fmt: skip
        return done.draft

    def _auto_write(self) -> bool:
        writing = self.pack.beat.writing
        return writing is None or writing.auto_write is not False

    def _brief(
        self,
        candidate: Candidate,
        decision: DeskDecision,
        material: list[StoredEvidence],
        coverage: list[Coverage],
        thin: bool,
    ) -> Brief:
        assert decision.story_type and decision.angle  # checked by the callers; for mypy
        # Rows for everyone the material names, not just who it's about: the writer may need a
        # present-day title for someone named in passing (ADR 0028).
        named = candidate.named or candidate.entities
        records = [r for e in named if (r := self.facts.get_entity(e)) is not None]
        if thin:  # one source: short, whatever its type
            target = self._target_words("brief") or TARGET_WORDS["brief"]
        else:
            target = self._target_words(decision.story_type)
        return Brief(self.pack.beat.beat, decision.story_type, decision.angle, material,
                     records, coverage, self.pack.style, target,
                     self.pack.templates.get(decision.story_type, ""))  # fmt: skip

    def _wait_to_write(
        self,
        story_id: str,
        now: datetime,
        candidate: Candidate,
        decision: DeskDecision,
        material: list[StoredEvidence],
        thread: str | None,
        thin: bool,
        notes: ResearchNotes | None,
        outline: Outline | None,
        plan: dict[str, Any],
    ) -> Result:
        """Auto-write off (ADR 0044): the story stops after its research and outline, saved as
        ready_to_write with its sources and no copy, until a person says Write article."""
        assert decision.story_type and decision.angle  # checked by the caller; for mypy
        data: dict[str, Any] = {
            "schema_version": 3,
            "id": story_id,
            "beat": self.pack.beat.beat,
            "type": "brief" if thin else decision.story_type,
            "headline": decision.angle,  # until it's written: what it will report
            "status": "ready_to_write",
            "created": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "entities": list(candidate.entities),
            "sources": [
                {"id": e.id, "url": e.item.url, "kind": e.item.kind, "trust": e.item.trust}
                for e in material
            ],
            "claims": [],
        }
        if decision.follows:
            data["related"] = [decision.follows]
        if thread:
            data["thread"] = thread
        story = StoryFile(Story.model_validate(data), "\n")
        validate_story(story)
        saved = False
        try:
            self.ledger.save(story.frontmatter, story.body)
            saved = True
            self._keep_text(material)
            if self.research is None:
                raise ValueError("a story can't wait to be written without a research store")
            # The plan is what Write article needs, so unlike notes it must be kept.
            kept = outline.to_json() if outline else None
            self.research.save(story_id, now, notes=_notes_json(notes, plan), outline=kept,
                               plan=plan)  # fmt: skip
            self.events.record(story_id, "ready_to_write", now, angle=decision.angle,
                               thin=thin)  # fmt: skip
        except Exception:
            if saved:
                self.ledger.delete(story_id)
            raise
        return Result("ready", story_id, None, decision.reason, thin)

    def _draft_and_check(
        self,
        story_id: str,
        now: datetime,
        created: datetime,
        candidate: Candidate,
        decision: DeskDecision,
        brief: Brief,
        material: list[StoredEvidence],
        thread: str | None,
        thin: bool,
        notes: ResearchNotes | None,
        outline: Outline | None,
        corroborated: frozenset[str],
        corroboration_tried: bool,
        waiting: StoredStory | None = None,
        plan: dict[str, Any] | None = None,
    ) -> Result:
        """Draft, edit, verify and queue. `waiting` is the ready_to_write row Write article
        resumes (ADR 0044): if saving the written story fails part way, that row comes back,
        so the story keeps waiting; `plan` stays with its research."""
        assert decision.story_type  # checked by the callers; for mypy
        log = self.events.record
        given = [r.via for r in brief.records]  # what the writer saw, for the verifier
        # What we've said before (ADR 0018): on these entities, and related through memory
        past = self._published_claims(candidate.entities, _about(material), now)
        draft = self.writer.write(brief)
        log(story_id, "drafted", now, headline=draft.headline)
        if self.editor is not None:  # the editor pass: one round of fixes to flagged sentences
            draft = self._edited(story_id, now, brief, draft)
        draft = self._humanized(story_id, now, brief, draft)
        checked: dict[str, DbCheck | None] = {}  # by claim text: a revision re-asks only new ones
        draft, brief = self._against_data(story_id, now, brief, draft, checked)
        by_id = {e.id: e for e in material}
        read = self._answers(brief, now)
        verification = _bound(
            self.verifier.verify(draft, by_id, given, past, read, brief.remembered), checked
        )
        for _ in range(MAX_REVISIONS):
            if verification.outcome != "fixable":
                break
            log(story_id, "fixable", now, problems=list(verification.problems))
            draft = self.writer.revise(brief, draft, list(verification.problems))
            log(story_id, "revised", now, headline=draft.headline)
            draft, brief = self._against_data(story_id, now, brief, draft, checked)
            read = self._answers(brief, now)
            verification = _bound(
                self.verifier.verify(draft, by_id, given, past, read, brief.remembered), checked
            )
        blocked = verification.outcome != "pass"
        if not blocked:
            log(story_id, "verified", now)
        # Blocked or not (#261): a person may approve a blocked story over its block, and its
        # claims the verifier passed are then facts change detection should see. A failing
        # claim never keeps its label as a fact (Queue._fact), whatever this says.
        labels = self._labelled(story_id, now, candidate, verification, blocked)

        story = self._story(story_id, created, candidate, decision.story_type, draft,
                            verification, by_id, decision.follows, thread,
                            _as_checked(_cited(brief.answers, draft), read, now),
                            labels)  # fmt: skip
        validate_story(story)
        saved = False
        try:
            # The row is the story (ADR 0033); it and its queued event stand or fall together.
            # Resuming a waiting story saves only if it's still waiting (ADRs 0045, 0046).
            expect = "ready_to_write" if waiting is not None else None
            self.ledger.save(story.frontmatter, story.body, expect_status=expect)
            saved = True
            self._keep_text(by_id[s.id] for s in story.frontmatter.sources if s.id in by_id)
            self._keep_research(story_id, now, notes, outline, corroborated, corroboration_tried,
                                plan)  # fmt: skip
            self._judged_against_data(story_id, now, verification)
            log(story_id, "queued", now, outcome=verification.outcome, blocked=blocked,
                problems=list(verification.problems),
                human_reasons=list(verification.human_reasons))  # fmt: skip
        except Exception:
            if saved and waiting is not None:
                self.ledger.save(waiting.frontmatter, waiting.body)  # it keeps waiting
            elif saved:
                self.ledger.delete(story_id)
            raise
        reason = "blocked: " + "; ".join(verification.problems) if blocked else decision.reason
        return Result("blocked" if blocked else "queued", story_id, verification, reason,
                      thin, story.frontmatter.type)  # fmt: skip

    def _keep_text(self, evidence: Iterable[StoredEvidence]) -> None:
        """The text a just-saved story was written from, stored again if retention cleared it
        while the story was being written (ADR 0078): saved, the story keeps it from now on.
        The store fills only an item with no text, so a kept text never changes."""
        for e in evidence:
            if e.fetched_at is not None and e.item.text:
                self.store.add(e.item, e.fetched_at)

    def _corroborated(
        self,
        candidate: Candidate,
        decision: DeskDecision,
        evidence: list[StoredEvidence],
        cited: set[str],
        now: datetime,
        searches: tuple[str, ...] = (),
    ) -> tuple[Candidate, DeskDecision, list[StoredEvidence], frozenset[str], bool]:
        """A story with one outlet (none high trust) looks for the same news at the beat's
        other outlets before it's written (ADR 0030). What's found joins its evidence, as
        material for the writer and sources the verifier may find state its claims; the ids
        added (fourth value) never count for the sourcing rule. The fifth says whether it looked."""
        used = _usable(evidence, decision)
        owners = count_owners(used)
        nothing: frozenset[str] = frozenset()
        if self.corroborator is None or not used or owners >= 2:
            return candidate, decision, evidence, nothing, False
        if any(e.item.trust == "high" for e in used):
            return candidate, decision, evidence, nothing, False
        assert decision.angle  # checked by the caller
        depth = self._research().depth or "standard"
        found = self.corroborator.find(decision.angle, candidate.entities, used, now,
                                       exclude=frozenset(cited),
                                       searches=(lambda: searches) if searches else None,
                                       search=depth != "quick")  # fmt: skip
        self.events.record(_candidate_key(candidate), "corroborated", now,
                           evidence=list(found.evidence_ids), notes=list(found.notes),
                           searched=list(found.searched))  # fmt: skip
        added = [e for e in map(self.store.get, found.evidence_ids) if e is not None]
        if not added:
            return candidate, decision, evidence, nothing, True
        ids = tuple(e.id for e in added)
        candidate = replace(candidate, evidence_ids=(*candidate.evidence_ids, *ids))
        decision = replace(decision, evidence_ids=(*decision.evidence_ids, *ids))
        return candidate, decision, [*evidence, *added], frozenset(ids), True

    def _research(self) -> ResearchSettings:
        return self.pack.beat.research or ResearchSettings()

    def _perspectives(
        self,
        candidate: Candidate,
        decision: DeskDecision,
        evidence: list[StoredEvidence],
        now: datetime,
    ) -> tuple[Perspective, ...]:
        """Deep (ADR 0060, ADR 0061): the perspective step, on every story at Deep, before
        corroboration; its searches go to corroboration and its questions to the notes and
        the outline. Logged on the candidate. A failed answer loses only them; an outage or a
        spent budget is the run's to handle, as for every model step."""
        if self.perspectivist is None or (self._research().depth or "standard") != "deep":
            return ()
        used = _usable(evidence, decision)
        assert decision.angle  # checked by the caller
        research = self._research()
        try:
            found = self.perspectivist.perspectives(
                self.pack.beat.beat, decision.angle, used,
                research.perspectives or "full_picture", self.pack.editorial_line,
            )  # fmt: skip
        except ModelUnavailable:  # an outage or a spent budget: the run decides
            raise
        except ModelError as exc:
            self.events.record(_candidate_key(candidate), "perspectives_failed", now,
                               reason=f"{exc}"[:300])  # fmt: skip
            return ()
        self.events.record(_candidate_key(candidate), "perspectives", now,
                           perspectives=[p.to_json() for p in found])  # fmt: skip
        return found

    def _sourcing(
        self,
        candidate: Candidate,
        decision: DeskDecision,
        evidence: list[StoredEvidence],
        corroborating: frozenset[str] = frozenset(),
    ) -> tuple[DeskDecision, str, bool]:
        """Thin material (spec: tweets are leads, not facts). Two or more independent sources
        make a story. One source makes a short story if it's high trust or the beat's data
        covers the story's subject: breaking news becomes a brief, other types stay but are
        kept short (third value). So does one medium-trust outlet, if the beat turns on
        single_source_briefs (ADR 0026). Otherwise, or with only web search results, it's a
        lead: skipped, with the reason (second value, "" when there's a story to write)."""
        # Web search results and low-trust posts are leads: they never count as a source.
        # What corroboration added never makes a story better sourced here: whether it states
        # the story's claims is the verifier's to find (ADR 0030). This rule stays code only.
        used = [e for e in evidence if e.id in decision.evidence_ids
                and e.id not in corroborating
                and e.item.kind != "search_result" and e.item.trust != "low"]  # fmt: skip
        owners = count_owners(used)
        if owners >= 2:
            return decision, "", False
        strong = any(e.item.trust == "high" for e in used)
        # Data on the subject: a row for the storyline's own entity (the kinds that anchor
        # threads, an event by default), not just for someone the story mentions.
        kinds = set(self.pack.beat.thread_kinds or DEFAULT_THREAD_KINDS)
        subjects = [e for e in candidate.entities if e.partition("/")[0] in kinds]
        data = any(self.facts.get_entity(entity) for entity in subjects)
        # The beat may accept one medium-trust outlet as a short story (ADR 0026): low-trust
        # posts and search results were already left out of `used`, so they never get here.
        # A lead that found another outlet reporting it gets a short story a person checks.
        single = bool(self.pack.beat.single_source_briefs) or bool(corroborating)
        if not owners or not (strong or data or single):
            lead = (
                "one source that isn't high trust (or only low-trust posts and web results), "
                "and no data on the subject: a lead, not a story (a beat can accept one "
                "medium-trust outlet with single_source_briefs)"
            )
            return decision, lead, False
        if decision.story_type == "breaking":
            decision = replace(decision, story_type="brief")
        return decision, "", True

    def _target_words(self, story_type: str) -> int:
        """The beat's target length for this story type, or 0 for the type's default."""
        targets = self.pack.beat.target_words
        value = getattr(targets, story_type, None) if targets is not None else None
        return int(value) if value else 0

    def _keep_research(self, story_id: str, now: datetime, notes: ResearchNotes | None,
                       outline: Outline | None, corroborated: frozenset[str],
                       tried: bool = False,
                       plan: dict[str, Any] | None = None) -> None:  # fmt: skip
        """Store the notes and outline beside the saved row. Like writing them, never worth
        the story: a failed save is logged and the story is queued without them."""
        if self.research is None or (notes is None and outline is None and plan is None):
            return
        # What corroboration did, so the notes can say it looked and found nothing (ADR 0043).
        kept = _notes_json(notes, {"corroborated": sorted(corroborated),
                                   "corroboration_tried": tried})  # fmt: skip
        try:
            self.research.save(story_id, now, notes=kept,
                               outline=outline.to_json() if outline else None,
                               plan=plan)  # fmt: skip
        except Exception as exc:
            reason = f"not saved: {exc}"[:300]
            self.events.record(story_id, "research_not_saved", now, reason=reason)

    def _outline(self, story_id: str, now: datetime, brief: Brief) -> Outline | None:
        """The story's outline (ADR 0042). An unusable answer is logged and the writer drafts
        its own outline, as before; an outage or a spent budget still stops the run."""
        if self.outliner is None:
            return None
        if not (brief.evidence or brief.records):
            self.events.record(story_id, "outline_skipped", now, reason="no material")
            return None
        try:
            outline = self.outliner.outline(brief)
        except ModelUnavailable:
            raise
        except ModelError as exc:
            self.events.record(story_id, "outline_skipped", now, reason=str(exc)[:300])
            return None
        self.events.record(story_id, "outlined", now, lede=outline.lede,
                           points=len(outline.points))  # fmt: skip
        return outline

    def _found_again(self, brief: Brief, stored: Any, now: datetime) -> Brief:
        """What research found in the database for a waiting story, read again now: the rows
        the writer gets are today's. One that can't be read again is left out, so an outline
        citing it is refused (a person edits it)."""
        try:
            found = [QueryAnswer.model_validate(a) for a in stored or ()]
        except ValueError as exc:
            raise ValueError("its stored research answers are unreadable") from exc
        if not found:
            return brief
        if self.answers is None:  # say why, rather than refuse the outline's citations blind
            raise ValueError("its research found database answers, and this newsroom can't "
                             "read its databases now")  # fmt: skip
        now_read = self.answers(found, now)
        # One gone, or empty now, answers nothing, as when research first asked it
        held = {ref for ref, again in now_read.items() if again.rows and not again.gone}
        kept = [a for a in found if a.id in held]
        return replace(
            brief,
            answers=tuple(a.model_copy(update={"rows_hash": now_read[a.id].rows_hash, "ran": now})
                          for a in kept),
            read=tuple(AnswerRead(a.id, answer_shown(now_read[a.id])) for a in kept),
        )  # fmt: skip

    def _fill_gaps(
        self,
        story_id: str,
        now: datetime,
        brief: Brief,
        outline: Outline,
        entities: tuple[str, ...] = (),
    ) -> tuple[Brief, Outline]:
        """The research step between the outline and the writing (docs/memory.md Part 2; ADRs
        0071, 0077): what the outline's points still need is asked of the beat's databases,
        then, unanswered, of memory; what answers becomes material, and the outline is redone
        with it, once. A need nothing answers is an open question, which the outline leaves
        out. Without a database or memory, or with nothing needed, the outline stands."""
        find = self.find
        if (find is None and self.recall is None) or not needs_of(outline):
            return brief, outline
        have = {e.id for e in brief.evidence}
        # Kept before the story: fetched before its own newest item (this sweep's fetch)
        before = max((e.fetched_at for e in brief.evidence if e.fetched_at), default=now)
        gaps = fill(outline, (lambda need: find(need, now)) if find is not None else None,
                    lambda need: self._remember(need, have, before, now))  # fmt: skip
        self.events.record(story_id, "research_gaps", now, asked=list(gaps.asked),
                           found=[{"need": f.question, "answer": f.answer.id, "sql": f.sql,
                                   "tries": list(f.tries)} for f in gaps.found],
                           remembered=[{"need": need, "evidence": list(ids)}
                                       for need, ids in gaps.remembered],
                           open=list(gaps.open), unasked=list(gaps.unasked))  # fmt: skip
        self._keep_open(story_id, now, entities, "gap", list(gaps.open))  # ADR 0079
        if not gaps.found and not gaps.remembered:
            return brief, outline
        answers = {a.id: a for a in brief.answers} | {f.answer.id: f.answer for f in gaps.found}
        read = {r.id: r for r in brief.read} | {
            f.answer.id: AnswerRead(f.answer.id, f.shown) for f in gaps.found
        }
        ids = dict.fromkeys(i for _, kept in gaps.remembered for i in kept)
        recalled = [e for e in map(self.store.get, ids) if e is not None]
        opened = tuple(f"{need} (open)" for need in gaps.open)
        richer = replace(brief, answers=tuple(answers.values()), read=tuple(read.values()),
                         evidence=[*brief.evidence, *recalled],
                         remembered=brief.remembered | {e.id for e in recalled},
                         questions=brief.questions + opened)  # fmt: skip
        redone = self._outline(story_id, now, richer)
        return richer, redone if redone is not None else outline

    def _detect_changes(
        self, key: str, candidate: Candidate, evidence: list[StoredEvidence], now: datetime
    ) -> None:
        """Where the candidate's evidence says other than what this beat published as current on
        its entities: a change lead for the desk (docs/memory.md Part 1; ADR 0079). Code only;
        memory, never worth the candidate: a failure is logged and it goes on."""
        if self.leads is None or self.dated is None or not candidate.entities:
            return
        beat = self.pack.beat.beat
        found: list[dict[str, Any]] = []
        try:
            facts = self.dated.current(entities=candidate.entities, beat=beat, keyed=True)
            if not facts:
                return
            # What each key said before: our own older report is never news
            before: dict[int, list[str]] = {}
            for f in facts:
                if f.id is not None and f.entity and f.attribute_key:
                    before[f.id] = [h.value for h in self.dated.history(f.entity, f.attribute_key)
                                    if h.id != f.id and h.value]  # fmt: skip
            for item in evidence:
                for change in changes(facts, item, before):
                    fact = change.fact
                    if fact.entity and self.leads.keep(
                        beat, "change", fact.entity, f"fact:{fact.id}", fact.text, item.id,
                        change.sentence, now, story_id=fact.story_id,
                    ):  # fmt: skip
                        found.append({"fact": fact.id, "evidence": item.id,
                                      "now_says": change.now_says})  # fmt: skip
        except Exception as exc:
            with contextlib.suppress(Exception):  # nor its log: the candidate goes on
                self.events.record(key, "changes_not_checked", now,
                                   reason=type(exc).__name__)  # fmt: skip
        finally:
            if found:  # what was kept, even when a later one failed
                with contextlib.suppress(Exception):
                    self.events.record(key, "changes_found", now, changes=found)

    def _leads_for(
        self,
        key: str,
        candidate: Candidate,
        coverage: list[Coverage],
        cited: set[str],
        now: datetime,
    ) -> list[DeskLead]:
        """This beat's open leads the candidate's own evidence raised on its own entities, for
        the desk as data (ADR 0079), at most DESK_LEADS: never one from evidence a story of
        ours already cites (we've reported it). A lead names its story only when the desk may
        follow it (a story in its coverage); otherwise the story isn't named."""
        if self.leads is None:
            return []
        followable = {c.story_id for c in coverage if not c.nearby}
        try:
            found = self.leads.open(self.pack.beat.beat, candidate.evidence_ids)
        except Exception as exc:  # memory, never worth the decision: the desk decides without
            with contextlib.suppress(Exception):  # said, so it never passes for "no leads"
                self.events.record(key, "leads_not_read", now, reason=type(exc).__name__)
            return []
        return [DeskLead(lead.kind, lead.said, lead.now_says,
                         lead.story_id if lead.story_id in followable else None)
                for lead in found
                if lead.entity in candidate.entities and lead.evidence_id not in cited
                ][:DESK_LEADS]  # fmt: skip

    def _detect_answers(
        self, key: str, candidate: Candidate, evidence: list[StoredEvidence], now: datetime
    ) -> None:
        """Which of this beat's open questions on the candidate's entities its evidence answers:
        an answer lead for the desk, and the question answered (docs/memory.md Part 1; ADR
        0079). Only evidence this beat rates medium or high (never a lead, never a search
        result), fetched after the question was asked; only questions sharing ANSWER_WORDS of
        its words, asked once per wording. An unusable answer is logged; an outage or a spent
        budget stops the run, as every model step does; any other failure is logged and the
        candidate goes on."""
        if (self.answerer is None or self.questions is None or self.leads is None
                or not candidate.entities):  # fmt: skip
            return
        beat = self.pack.beat.beat
        found: list[dict[str, Any]] = []
        # Sharing only the beat's own names isn't enough: every question and every piece of
        # evidence on an entity shares them. At least one shared word must be another
        names = {w for e in self.pack.entities
                 for w in content_words(" ".join([e.name, *(e.aliases or [])]))}  # fmt: skip
        try:
            asked = self.questions.open_on(beat, candidate.entities)
            for item in evidence:
                if (not asked or item.item.kind == "search_result" or item.item.trust == "low"
                        or item.fetched_at is None):  # fmt: skip
                    continue
                words = content_words(item.item.text)
                groups: dict[str, list[OpenQuestion]] = {}
                relevance: dict[str, tuple[int, datetime]] = {}
                for q in asked:
                    shared = content_words(q.question) & words
                    if (item.fetched_at > q.asked_at and len(shared) >= ANSWER_WORDS
                            and shared - names):  # fmt: skip
                        words_of = wording(q.question)
                        groups.setdefault(words_of, []).append(q)
                        relevance[words_of] = max(relevance.get(words_of, (0, q.asked_at)),
                                                 (len(shared), q.asked_at))  # fmt: skip
                if not groups:
                    continue
                # The most relevant first, then the newest: an old question never crowds out
                texts = sorted(groups, key=lambda w: relevance[w], reverse=True)[:MAX_QUESTIONS]
                try:
                    answered = self.answerer.answer([groups[t][0].question for t in texts],
                                                    item.item.text)  # fmt: skip
                except ModelUnavailable:
                    raise
                except ModelError as exc:
                    self.events.record(key, "answers_skipped", now, evidence=item.id,
                                       reason=str(exc)[:300])  # fmt: skip
                    continue
                for index, span in answered:
                    words_of = texts[index]
                    first = groups[words_of][0]
                    if not self.leads.keep(beat, "answer", first.entity, f"question:{first.id}",
                                           first.question, item.id, span, now,
                                           story_id=first.story_id):  # fmt: skip
                        # Kept already for this evidence (a person may have dismissed it, so
                        # reopened the question): never closed again silently
                        continue
                    found.append({"question": first.id, "evidence": item.id})
                    # Every open copy in the beat, on any entity: one answer, one lead
                    for q in self.questions.open_on(beat):
                        if wording(q.question) == words_of:
                            self.questions.answer(q.id, item.id, now)
                    asked = [q for q in asked if wording(q.question) != words_of]
        except ModelUnavailable:
            raise
        except Exception as exc:
            with contextlib.suppress(Exception):  # nor its log: the candidate goes on
                self.events.record(key, "answers_not_checked", now,
                                   reason=type(exc).__name__)  # fmt: skip
        finally:
            if found:  # what was kept, even when a later one failed
                with contextlib.suppress(Exception):
                    self.events.record(key, "answers_found", now, answers=found)

    def _keep_open(
        self,
        story_id: str,
        now: datetime,
        entities: tuple[str, ...],
        source: Source,
        questions: list[str],
    ) -> None:
        """What a story's research left open, kept on the entities each question names (through
        the beat's aliases), else the story's own (docs/memory.md Part 1; ADR 0079). Memory,
        never worth the story: a failure is logged and the story goes on."""
        if self.questions is None or not questions:
            return
        beat = self.pack.beat.beat
        for question in questions:  # each on its own: one failing never loses the rest
            try:
                named = [m.entity_id for m in self.pack.index.find_mentions(question)]
                self.questions.keep(beat, named or entities, question, story_id, source, now)
            except Exception as exc:
                with contextlib.suppress(Exception):  # nor its log: the story goes on
                    self.events.record(story_id, "questions_not_kept", now,
                                       reason=f"{type(exc).__name__}")  # fmt: skip

    def _remember(self, need: str, have: set[str], before: datetime, now: datetime) -> list[str]:
        """Evidence this beat kept before the story (fetched before `before`) that answers `need`
        (ADR 0077), at most REMEMBERED: found by Recall and really about it (near in meaning,
        or sharing at least SHARED_WORDS of its words, never one common word); never a lead
        (`_from_memory`), never another beat's, never what the story already has. `have` grows
        with what's found, so two needs never bring the same item twice."""
        if self.recall is None:
            return []
        beat = self.pack.beat.beat
        # Deep enough to get past what the story has and the leads left out below
        found = self.recall.search(need, now, beat=beat, beats=[beat], kinds=["evidence"],
                                   limit=REMEMBERED_DEPTH + len(have))  # fmt: skip
        words = content_words(need)
        kept: list[str] = []
        for passage in found:
            if passage.ref in have or passage.informs_only:
                continue
            e = self.store.get(passage.ref)
            if e is None or not _from_memory(e, before):
                continue
            near = "meaning" in passage.found_by
            if not near and len(words & content_words(f"{e.item.title or ''} {e.item.text}")) < (
                    SHARED_WORDS):  # fmt: skip
                continue
            kept.append(e.id)
            have.add(e.id)
            if len(kept) >= REMEMBERED:
                break
        return kept

    def _notes(self, story_id: str, now: datetime, brief: Brief) -> ResearchNotes | None:
        """The story's research notes (ADR 0041). They're for a person to read, never worth a
        story: an unusable answer is logged and the story goes on without them. An outage or
        a spent budget still stops the run."""
        if self.researcher is None:
            return None
        if not (brief.evidence or brief.records):
            self.events.record(story_id, "notes_skipped", now, reason="no material")
            return None
        try:
            notes = self.researcher.notes(brief)
        except ModelUnavailable:
            raise
        except ModelError as exc:
            self.events.record(story_id, "notes_skipped", now, reason=str(exc)[:300])
            return None
        self.events.record(story_id, "noted", now, sources=[s.id for s in notes.sources],
                           dropped_quotes=len(notes.dropped_quotes))  # fmt: skip
        return notes

    def _edited(self, story_id: str, now: datetime, brief: Brief, draft: Draft) -> Draft:
        """The draft after the editor pass. Polish is never worth a story: an unusable answer
        skips the pass (logged), and the verifier checks whatever comes out either way. An
        outage or a spent budget still stops the run."""
        if self.editor is None:
            return draft
        try:
            notes = self.editor.score(draft, brief.style, brief.angle)
            if not notes.issues:
                return draft
            edited = self.writer.edit(
                brief, draft, [f'{i.label}: "{i.sentence}"' for i in notes.issues]
            )
        except ModelUnavailable:
            raise
        except ModelError as exc:
            self.events.record(story_id, "edit_skipped", now, reason=str(exc)[:300])
            return draft
        self.events.record(story_id, "edited", now, headline=edited.headline,
                           readability=notes.readability, line=notes.line,
                           notes=[f"{i.label}: {i.sentence}" for i in notes.issues])  # fmt: skip
        return edited

    def _labelled(
        self,
        story_id: str,
        now: datetime,
        candidate: Candidate,
        verification: Verification,
        blocked: bool,
    ) -> list[Label]:
        """A story's claims labelled as facts (ADR 0074), one per claim, or none: blocked ones
        too, for an approval over the block (#261). A label is memory, never a check: an
        unusable answer leaves the story unlabelled (logged) and it goes on as it is. An outage
        or a spent budget stops the run, except on a blocked story: its labels only matter if a
        person overrides the block, so it's kept unlabelled, and the run stops at its next call."""
        if self.labeller is None or not verification.claims:
            return []
        names = {e.id: e.name for e in self.pack.entities}
        # Everyone the story names, not just who it's about: a title of someone named in
        # passing is a fact about them (as the brief's rows are, ADR 0028)
        named = dict.fromkeys((*candidate.entities, *candidate.named))
        entities = [(e, names.get(e, e)) for e in named]
        try:
            labels = self.labeller.label([c.text for c in verification.claims], entities)
        except ModelUnavailable as exc:
            if not blocked:
                raise
            self.events.record(story_id, "labels_skipped", now,
                               reason=f"model unavailable: {type(exc).__name__}: "
                                      f"{exc}"[:300])  # fmt: skip
            return []
        except ModelError as exc:
            self.events.record(story_id, "labels_skipped", now, reason=str(exc)[:300])
            return []
        if len(labels) < len(verification.claims):  # past the labeller's cap: left unlabelled
            self.events.record(story_id, "labels_truncated", now, labelled=len(labels),
                               claims=len(verification.claims))  # fmt: skip
        return labels

    def _thread(
        self, candidate: Candidate, decision: DeskDecision, threads: dict[str, str | None]
    ) -> tuple[str | None, DeskDecision]:
        """The candidate's thread, and the desk's decision made a follow-up when the thread
        already has a story. `threads` maps our stories to their threads, newest first."""
        anchors = self._anchors(candidate.entities)
        if not anchors:  # no storyline of its own: a follow-up stays on the story it follows
            return (threads.get(decision.follows) if decision.follows else None), decision
        latest = next(((sid, t) for sid, t in threads.items() if t in anchors), None)
        if latest is None:
            return anchors[0], decision  # a new thread
        story_id, thread = latest
        if decision.action == "follow_up" and threads.get(decision.follows or "") == thread:
            return thread, decision
        why = f"On thread {thread}, so a follow-up to {story_id}. "
        # A preview or recap on a running thread keeps its type; news on it is a follow-up.
        story_type = "follow_up" if decision.story_type == "breaking" else decision.story_type
        return thread, replace(decision, action="follow_up", story_type=story_type,
                               follows=story_id, reason=why + decision.reason)  # fmt: skip

    def _anchors(self, entities: Iterable[str]) -> list[str]:
        """The threads these entities anchor, by id."""
        kinds = set(DEFAULT_THREAD_KINDS if self.pack.beat.thread_kinds is None
                    else self.pack.beat.thread_kinds)  # fmt: skip
        split = (e.partition("/") for e in entities)
        return sorted({f"thread/{k}-{slug}" for k, _, slug in split if k in kinds})

    def _with_followed(self, coverage: list[Coverage], follows: str | None) -> list[Coverage]:
        """The story a follow-up follows is always in the writer's coverage, first, with what it
        reported that's still current, each claim dated (ADR 0077, #234): its claims only when
        it's this beat's (another beat's story is followed by its headline, as before). A related
        story can't be followed (ADR 0077), so it's never marked nearby here."""
        if follows is None:
            return coverage
        stored = self.ledger.get(follows)
        if stored is None:
            return coverage
        front = stored.frontmatter
        mine = front.beat == self.pack.beat.beat
        followed = Coverage(front.id, front.headline, front.created.date().isoformat(),
                            claims=self._still_current(stored) if mine else ())  # fmt: skip
        return [followed, *(c for c in coverage if c.story_id != follows)]

    def _still_current(self, stored: StoredStory) -> tuple[str, ...]:
        """A story's checked claims (verdict pass) as they stand now, claim by claim: one the
        facts ledger holds is kept only while current (never one a newer fact replaced, never a
        retracted one, never an opinion), dated by when it was true; one it doesn't (the story
        went out before the ledger, or isn't out) is dated by when the story was written. A
        statement says when it was said. At most FOLLOWED_CLAIMS."""
        front = stored.frontmatter
        facts = self.dated.of_stories([front.id]) if self.dated else {}
        written = front.created.date().isoformat()
        kept: list[str] = []
        for position, claim in enumerate(front.claims):
            if claim.verdict != "pass":
                continue
            fact = facts.get((front.id, position))
            if fact is None:
                kept.append(f"{claim.text} (as of {written})")
            elif fact.expired_at is None and not fact.retracted and fact.kind != "opinion":
                when = "said" if fact.kind == "attributed" else "as of"
                kept.append(f"{fact.text} ({when} {fact.valid_at.date().isoformat()})")
        return tuple(kept[:FOLLOWED_CLAIMS])

    def _published_claims(
        self, entities: tuple[str, ...], about: str = "", now: datetime | None = None
    ) -> list[Passage]:
        """The claims of our stories on these entities that went out, newest first: what a new
        story must not contradict without saying so (ADR 0018). With `about` (the candidate's
        words), up to RELATED_CLAIMS more through Recall (ADR 0077): current facts this beat
        published, even naming other entities, in the room the others leave."""
        ids = dict.fromkeys(sid for e in entities for sid in self.ledger.stories_for_entity(e))
        # Only what agents wrote and the verifier checked: a person's claims never count as
        # checked facts (ADR 0046).
        stories = [
            s
            for s in map(self.ledger.get, ids)
            if s and _went_out(s.frontmatter) and s.frontmatter.author != "human"
        ]
        stories.sort(key=lambda s: s.frontmatter.created, reverse=True)
        stories = stories[:MAX_PAST_STORIES]
        # A claim the facts ledger has closed (a newer fact replaced it) or we retracted is
        # history, never something to agree with (ADR 0074); a story from before the ledger
        # has no facts, so all its claims still count.
        facts = self.dated.of_stories([s.frontmatter.id for s in stories]) if self.dated else {}
        past = []
        for story in stories:
            f = story.frontmatter
            header = f"our story {f.id}, {f.created.date().isoformat()}: {f.headline}"
            past += [Passage(f"{f.id}#{i}", header, c.text, f.created)
                     for i, c in enumerate(f.claims)
                     if (fact := facts.get((f.id, i))) is None
                     or (fact.expired_at is None and not fact.retracted)]  # fmt: skip
        past = past[:MAX_PAST_CLAIMS]  # the precise ones first: related only fill what's left
        room = min(RELATED_CLAIMS, MAX_PAST_CLAIMS - len(past))
        return past + self._related_claims(about, {p.id for p in past}, now, room)

    def _related_claims(
        self, about: str, known: set[str], now: datetime | None, room: int | None = None
    ) -> list[Passage]:
        """Facts this beat published that Recall finds for `about`, really about the same
        thing (near in meaning, or sharing at least SHARED_WORDS of its words: never one common
        word), current only (never one a newer fact replaced; a retracted one isn't in memory),
        from stories that went out and that an agent wrote (a person's claims never count as
        checked, ADR 0046), each once, at most `room`."""
        room = RELATED_CLAIMS if room is None else room
        if self.recall is None or self.dated is None or not about.strip() or room <= 0:
            return []
        found = self.recall.search(about, now or datetime.now(UTC), beat=self.pack.beat.beat,
                                   beats=[self.pack.beat.beat], kinds=["fact"],
                                   limit=room + len(known))  # fmt: skip
        words = content_words(about)
        related: list[Passage] = []
        for passage in found:
            fact = self.dated.get(int(passage.ref)) if passage.ref.isdecimal() else None
            if fact is None or fact.retracted or fact.expired_at is not None:
                continue
            near = "meaning" in passage.found_by
            if not near and len(words & content_words(fact.text)) < SHARED_WORDS:
                continue
            pid = f"{fact.story_id}#{fact.position}"
            story = self.ledger.get(fact.story_id) if pid not in known else None
            if story is None or not _went_out(story.frontmatter) or (
                    story.frontmatter.author == "human"):  # fmt: skip
                continue
            f = story.frontmatter
            header = f"our story {f.id}, {f.created.date().isoformat()}: {f.headline}"
            related.append(Passage(pid, header, fact.text, f.created))
            known.add(pid)
            if len(related) >= room:
                break
        return related

    def _coverage(
        self, entities: tuple[str, ...], about: str = "", now: datetime | None = None
    ) -> tuple[list[Coverage], set[str], dict[str, str | None]]:
        """Our stories on these entities (newest first), the evidence they cite, their threads;
        with `about` (the candidate's words) and Recall, up to RELATED related stories too: this
        beat's, found by keyword or meaning, naming other entities (ADR 0077). Their evidence
        counts as reported; they never anchor a thread, and can never be followed."""
        # No time window yet (spec: "the past N days").
        ids = dict.fromkeys(sid for e in entities for sid in self.ledger.stories_for_entity(e))
        stories = [s for s in map(self.ledger.get, ids) if s is not None]
        # A story a person rejects (the queue's reject action) frees its evidence. A blocked
        # story still counts until then, so the same bad candidate isn't retried every sweep.
        stories = [s for s in stories if s.frontmatter.status != "rejected"]
        stories.sort(key=lambda s: s.frontmatter.created, reverse=True)
        coverage = [
            Coverage(
                s.frontmatter.id, s.frontmatter.headline, s.frontmatter.created.date().isoformat()
            )
            for s in stories[:10]
        ]
        cited = {src.id for s in stories for src in s.frontmatter.sources}
        for story in self._related(about, {s.frontmatter.id for s in stories}, now):
            f = story.frontmatter
            cited |= {src.id for src in f.sources}  # reported, blocked or not
            if not _blocked(f):  # never shown as news we ran: the verifier stopped it
                coverage.append(Coverage(f.id, f.headline, f.created.date().isoformat(), True))
        coverage.extend(self._imported(about, now))
        # A story the verifier blocked may never run, and one waiting to be written has nothing
        # to follow yet, so neither can be what others follow.
        runnable = [s for s in stories if not _blocked(s.frontmatter)
                    and s.frontmatter.status != "ready_to_write"]  # fmt: skip
        # A story saved without a thread (before threads, or under other thread_kinds) is on the
        # thread its own entities anchor, so it still counts as the storyline's coverage.
        threads = {s.frontmatter.id: s.frontmatter.thread
                   or next(iter(self._anchors(s.frontmatter.entities)), None)
                   for s in runnable}  # fmt: skip
        return coverage, cited, threads

    def _related(
        self, about: str, known: set[str], now: datetime | None = None
    ) -> list[StoredStory]:
        """This beat's stories Recall finds for `about` that aren't already coverage: kept with
        copy (queued, a blocked one included, approved or published; never rejected, never one
        waiting to be written), and really about the same thing: near in meaning, or sharing at
        least SHARED_WORDS of its words, never one common word."""
        if self.recall is None or not about.strip():
            return []
        # Deep enough that RELATED new ones come back past the stories already known
        found = self.recall.search(about, now or datetime.now(UTC), beat=self.pack.beat.beat,
                                   beats=[self.pack.beat.beat], kinds=["story"],
                                   limit=RELATED + len(known))  # fmt: skip
        words = content_words(about)
        related = []
        for passage in found:
            if passage.ref in known:
                continue
            story = self.ledger.get(passage.ref)
            if story is None or story.frontmatter.status not in ("queued", "approved",
                                                                 "published"):  # fmt: skip
                continue
            f = story.frontmatter
            shared = words & content_words(f"{f.headline} {f.dek or ''} {story.body[:500]}")
            if "meaning" in passage.found_by or len(shared) >= SHARED_WORDS:
                related.append(story)
            if len(related) >= RELATED:
                break
        return related

    def _imported(self, about: str, now: datetime | None = None) -> list[Coverage]:
        """This beat's past coverage imported from its archive (ADR 0078, #293) that Recall finds
        for `about`, really about the same thing as `_related` asks: the desk's context for news
        the beat ran before this newsroom. Nearby, so never followed and never a thread; its
        title and excerpt are the archive's text, passed as data."""
        if self.recall is None or not about.strip():
            return []
        found = self.recall.search(about, now or datetime.now(UTC), beat=self.pack.beat.beat,
                                   beats=[self.pack.beat.beat], kinds=["imported"],
                                   limit=RELATED_IMPORTED * 4)  # fmt: skip
        words = content_words(about)
        imported = []
        for passage in found:
            # The passage Recall found (the part of a long text about these words), as shown:
            # the same-thing test counts only what the desk will read
            excerpt = passage.snippet[:IMPORTED_EXCERPT]
            head = passage.title.strip() or excerpt.lstrip("…")[:120]
            shared = words & content_words(f"{passage.title} {excerpt}")
            if "meaning" in passage.found_by or len(shared) >= SHARED_WORDS:
                when = passage.as_of.date().isoformat() if passage.as_of else "undated"
                imported.append(Coverage(passage.ref, head, when, nearby=True, imported=True,
                                         excerpt=excerpt))  # fmt: skip
            if len(imported) >= RELATED_IMPORTED:
                break
        return imported

    def _against_data(
        self,
        story_id: str,
        now: datetime,
        brief: Brief,
        draft: Draft,
        checked: dict[str, DbCheck | None],
    ) -> tuple[Draft, Brief]:
        """Each claim with a number, a date or a name checked against the beat's databases
        (ADR 0071). An answer that supports or contradicts it is cited by the claim, so the
        verifier judges the claim against it, and the gate reads it again before publishing;
        not enough info cites nothing, and never counts in the claim's favour."""
        if self.database is None:
            return draft, brief
        answers = {a.id: a for a in brief.answers}
        read = {r.id: r for r in brief.read}
        claims = []
        for claim in draft.claims:
            asked = sum(r is not None for r in checked.values())  # a claim not routed costs nothing
            if claim.text not in checked and asked >= MAX_DATA_CHECKS:
                checked[claim.text] = None  # a story's checks are capped: the rest is said
                over = f"over {MAX_DATA_CHECKS} checks for one story"
                self.events.record(story_id, "not_checked_against_data", now, claim=claim.text,
                                   reason=over)  # fmt: skip
            if claim.text not in checked:
                result = self.database(claim.text, now)
                checked[claim.text] = result
                if result is not None:
                    ref = result.answer.id if result.answer else None
                    # The judge's span and the rows it covers: the owner's data, kept in the
                    # newsroom's own events for the desk, never in the story
                    hashed = result.answer.rows_hash if result.answer else None
                    self.events.record(story_id, "checked_against_data", now,
                                       claim=claim.text, label=result.label, sql=result.sql,
                                       tries=list(result.tries), answer=ref, span=result.span,
                                       rests_on=list(result.rests_on),
                                       rows_hash=hashed)  # fmt: skip
            result = checked[claim.text]
            if (
                result is not None
                and result.answer is not None
                and result.label != "not_enough_info"
            ):
                answers[result.answer.id] = result.answer
                if result.shown:  # never an empty block the writer could cite
                    read[result.answer.id] = AnswerRead(result.answer.id, result.shown)
                if result.answer.id not in claim.via:
                    claim = DraftClaim(claim.text, (*claim.via, result.answer.id))
            claims.append(claim)
        # Every answer stays material while the story is written, research's included, so a
        # revision may still cite one; the story keeps only those a claim cites (`_cited`)
        return replace(draft, claims=tuple(claims)), replace(
            brief, answers=tuple(answers.values()), read=tuple(read.values())
        )

    def _judged_against_data(
        self, story_id: str, now: datetime, verification: Verification
    ) -> None:
        """What the verifier's claim judge read in each database answer the story's claims
        cite, as last verified: the span each verdict quotes and the rows it covers (ADR
        0071). Kept in the newsroom's own events for the desk, never in the story."""
        judged = [{"claim": c.text, "answer": a.ref, "label": a.label, "span": a.span,
                   "rests_on": list(a.rows), "rows_hash": a.rows_hash}
                  for c in verification.claims for a in c.answer_spans]  # fmt: skip
        if judged:
            self.events.record(story_id, "judged_against_data", now, claims=judged)

    def _answers(self, brief: Brief, now: datetime) -> dict[str, Answer]:
        """The brief's database answers read again now; with no way to read them, every one is
        gone, so nothing resting on one passes unread."""
        if not brief.answers:
            return {}
        if self.answers is None:
            return {a.id: Answer(a.id, (), (), gone="its database can't be read here")
                    for a in brief.answers}  # fmt: skip
        return self.answers(list(brief.answers), now)

    def _story(
        self,
        story_id: str,
        now: datetime,
        candidate: Candidate,
        story_type: str,
        draft: Draft,
        verification: Verification,
        evidence: dict[str, StoredEvidence],
        follows: str | None,
        thread: str | None,
        answers: tuple[QueryAnswer, ...] = (),
        labels: list[Label] | None = None,
    ) -> StoryFile:
        cited = dict.fromkeys(ref for c in draft.claims for ref in c.via if ref in evidence)
        asked = {r for c in draft.claims for r in c.via if r.startswith("q_")}
        # Evidence a quote comes from is always a listed source, cited by a claim or not, so the
        # reader sees where every quote is from and approval re-checks against the same items.
        for quote in extract_quotes(f"{draft.headline}\n{draft.dek}\n{draft.body}"):
            cited |= dict.fromkeys(
                e
                for e, item in evidence.items()
                # A search snippet is never where a quote came from (ADR 0015).
                if item.item.kind != "search_result" and quote_in(quote, [item.item.text])
            )
        data: dict[str, Any] = {
            "schema_version": 3,
            "id": story_id,
            "beat": self.pack.beat.beat,
            "type": story_type,
            "headline": draft.headline,
            "dek": draft.dek,
            "status": "queued",  # approved later by a person, or by the publish gate (ADR 0022)
            "created": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "entities": list(candidate.entities),
            "sources": [
                {
                    "id": ref,
                    "url": evidence[ref].item.url,
                    "kind": evidence[ref].item.kind,
                    "trust": evidence[ref].item.trust,
                }
                for ref in cited
            ],
            "claims": [
                {"text": c.text, "verdict": c.verdict, "via": list(c.via)}
                | ({"fact": vars(labels[n])} if labels and n < len(labels) else {})
                for n, c in enumerate(verification.claims)
            ],
            "review": {
                "outcome": "pass" if verification.outcome == "pass" else "block",
                "problems": list(verification.problems),
                "needs_human": list(verification.human_reasons),
            },
        }
        queries = [a.model_dump(mode="json") for a in answers if a.id in asked]
        if queries:  # what ran, never the rows (ADR 0071)
            data["queries"] = queries
        if follows:
            data["related"] = [follows]
        if thread:
            data["thread"] = thread
        if label := self._label():
            data["label"] = label
        return StoryFile(Story.model_validate(data), f"\n{draft.body.strip()}\n")

    def _label(self) -> str | None:
        """Opinion or Analysis, from the beat's voice (ADR 0050), for every story it publishes."""
        return label_for(voice_fields(self.pack.style))


def quote_warnings(
    ledger: StoryLedger, store: EvidenceStore, story_id: str, copy: str
) -> list[str]:
    """What's wrong with the quotes in a person's copy, against the story's stored evidence
    (ADR 0046): the verifier's own matcher, as warnings, with no model. The desk runs it while
    they write; saving runs it again."""
    stored = ledger.get(story_id)
    if stored is None:
        raise ValueError(f"no story {story_id}")
    beat_store = store.for_beat(stored.frontmatter.beat)
    evidence = [e for s in stored.frontmatter.sources if (e := beat_store.get(s.id))]
    # A search snippet is never where a quote came from (ADR 0015).
    texts = [e.item.text for e in evidence if e.item.kind != "search_result"]
    return quote_problems(copy, texts)


def _plan(
    candidate: Candidate,
    decision: DeskDecision,
    thread: str | None,
    thin: bool,
    corroborated: frozenset[str],
    tried: bool,
) -> dict[str, Any]:
    """What Write article needs to pick a waiting story up where research stopped (ADR 0044)."""
    return {"action": decision.action, "reason": decision.reason,
            "story_type": decision.story_type, "angle": decision.angle,
            "follows": decision.follows, "evidence_ids": list(decision.evidence_ids),
            "entities": list(candidate.entities), "named": list(candidate.named),
            "thread": thread, "thin": thin, "corroborated": sorted(corroborated),
            "corroboration_tried": tried}  # fmt: skip


def _usable(evidence: list[StoredEvidence], decision: DeskDecision) -> list[StoredEvidence]:
    """The decision's own evidence that can stand behind a story: never a search result, never
    low trust (ADRs 0015, 0030)."""
    return [e for e in evidence if e.id in decision.evidence_ids
            and e.item.kind != "search_result" and e.item.trust != "low"]  # fmt: skip


def _notes_json(notes: ResearchNotes | None, plan: dict[str, Any]) -> dict[str, Any] | None:
    """Notes as stored, with what corroboration did (ADR 0043)."""
    if notes is None:
        return None
    return {**notes.to_json(), "corroborated": list(plan.get("corroborated", [])),
            "corroboration_tried": bool(plan.get("corroboration_tried"))}  # fmt: skip


def _went_out(story: Story) -> bool:
    """Published, or approved with at least one channel live: something readers saw."""
    live = any(c.status == "published" for c in (story.channels or {}).values())
    return story.status == "published" or (story.status == "approved" and live)


def _blocked(story: Story) -> bool:
    return story.review is not None and story.review.outcome == "block"


def _candidate_key(candidate: Candidate) -> str:
    """Events for a candidate the desk skipped, which never got a story id."""
    digest = hashlib.sha256("+".join(candidate.evidence_ids).encode()).hexdigest()[:16]
    return f"cand_{digest}"


DESK_LEADS = 5  # leads the desk reads for one candidate (ADR 0079)
ANSWER_WORDS = 2  # a question's words evidence must share to be asked about it (ADR 0079)
RELATED = 5  # related stories the desk sees beside those on the same entities (ADR 0077)
SHARED_WORDS = 3  # words a related story shares with the candidate, or near in meaning
RELATED_IMPORTED = 3  # imported past coverage the desk sees as context (ADR 0078, #293)
IMPORTED_EXCERPT = 400  # characters of an imported story's found passage the desk reads
FOLLOWED_CLAIMS = 8  # the followed story's current claims the writer gets (ADR 0077)
RELATED_CLAIMS = 10  # related claims through Recall for the consistency judge (ADR 0077)
REMEMBERED = 2  # evidence from memory for one need the databases don't answer (ADR 0077)
REMEMBERED_DEPTH = 20  # how far down Recall's results a need's evidence is looked for
ABOUT_CHARS = 600


def _from_memory(e: StoredEvidence, before: datetime) -> bool:
    """May this be material from memory (ADR 0077)? Kept before the story (fetched before
    `before`), and never a lead."""
    return e.fetched_at is not None and e.fetched_at < before and not is_lead(e)


def is_lead(e: StoredEvidence) -> bool:
    """A web search result or a low-trust post, as the beat rates it (which is how a
    beat-bound store reads another beat's item it never rated): never material from memory."""
    return e.item.kind == "search_result" or e.item.trust == "low"


def _about(evidence: list[StoredEvidence]) -> str:
    """What a candidate is about, in its own words, to search memory with: each item's title
    and opening, never more than ABOUT_CHARS. Untrusted text, used only as a search."""
    parts = [f"{e.item.title or ''} {e.item.text[:200]}".strip() for e in evidence]
    return " ".join(parts)[:ABOUT_CHARS]


def _cited(answers: tuple[QueryAnswer, ...], draft: Draft) -> tuple[QueryAnswer, ...]:
    """The answers a claim cites: the only ones the story keeps."""
    cited = {ref for claim in draft.claims for ref in claim.via}
    return tuple(a for a in answers if a.id in cited)


def _as_checked(
    answers: tuple[QueryAnswer, ...], read: dict[str, Answer], now: datetime
) -> tuple[QueryAnswer, ...]:
    """The answers as the story was last checked against them: a re-read's hash and time, so
    the approval compares with what the story now says, not what it first said."""
    kept = []
    for answer in answers:
        again = read.get(answer.id)
        if again is not None and again.rows_hash and not again.gone:
            answer = answer.model_copy(update={"rows_hash": again.rows_hash, "ran": now})
        kept.append(answer)
    return tuple(kept)


MAX_DATA_CHECKS = 8  # claims checked against the database per story: each is model calls
CONTRADICTED = "the database contradicted a claim when it was checked: a person must confirm it"


def _bound(check: Verification, checked: dict[str, DbCheck | None]) -> Verification:
    """A contradiction the database check found holds (ADR 0071): the verifier's judge reads
    the answer again among the claim's other sources and may find it silent, but a claim the
    database contradicted never passes on that; a person decides."""
    contradicted = {t for t, r in checked.items() if r is not None and r.label == "contradicted"}
    if not contradicted:
        return check
    claims = tuple(
        replace(c, verdict="needs_review", problems=(*c.problems, CONTRADICTED))
        if c.text in contradicted and c.verdict == "pass" else c
        for c in check.claims
    )  # fmt: skip
    if claims == check.claims:
        return check
    reasons = tuple(dict.fromkeys((*check.human_reasons, CONTRADICTED)))
    return replace(check, claims=claims, human_reasons=reasons)
