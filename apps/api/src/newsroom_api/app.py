"""The desk API: what the web UI reads and the queue actions it takes (ADR 0031).

A thin layer over `packages/*`: it lists and shows stories from the ledger, with each claim's
verdict, the evidence each source points to and the story's event trace, and it approves or
rejects through the same `Queue` the CLI uses, so the same checks apply (a failing story needs
`despite_problems`, approval re-verifies against today's data). Its answers follow
`desk_api.schema.json` (newsroom_schema.desk_api).

It's for one person on their own machine: it's served on 127.0.0.1 only (`newsroom serve`),
answers only requests addressed to localhost (so a web page can't reach it by pointing its own
domain at 127.0.0.1), lets only the local web app's origin read its answers, and takes an
action only as JSON from that origin. Approvals and rejections run one at a time, so a double
click can't publish a story twice. There are no accounts yet; anything hosted will need them.

It also runs the beat probe (ADR 0035, ADR 0036): a probe is a session resource, drafted from the
owner's name and description, then asked, answered, shown example stories to react to, played
back, edited and confirmed into a beat, one step at a time under the same lock. The example
stories come from a dry-run sweep against its own in-memory database, with its own small
budget. The models open on the first probe step, so nothing else needs them; a model that fails
answers 502 with a plain message, and the step changes nothing.
"""

import logging
import os
import threading
from collections import Counter
from collections.abc import Awaitable, Callable, Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi import Path as InPath
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, model_validator

from newsroom_agents.connection import check_connection
from newsroom_agents.embeddings import QUERY_TIMEOUT_S, open_embedder
from newsroom_agents.models import (
    Model,
    ModelError,
    ModelResult,
    Models,
    ModelTask,
    open_models,
)
from newsroom_agents.outline import Outline
from newsroom_agents.probe import REASONS, AskedQuestion, Prober
from newsroom_agents.voices import list_voices
from newsroom_connectors import FactSourceError
from newsroom_connectors.dictionary import to_review
from newsroom_connectors.sql.introspect import table_name
from newsroom_core.beat_details import BeatDetails as ShownDetails
from newsroom_core.beat_details import Details, change_details, details
from newsroom_core.beat_settings import BeatSettings as ShownSettings
from newsroom_core.beat_settings import change, view
from newsroom_core.beatpack import BeatPackError, display_name
from newsroom_core.beats import BeatLibrary, StaleBeat
from newsroom_core.connections import (
    BeatAccess,
    ConnectionProblem,
    Connections,
    StaleDictionary,
    needs_read_only_user,
    read_only_role_sql,
    where,
)
from newsroom_core.connections import DatabaseCheck as ShownCheck
from newsroom_core.fact_history import ClaimState, claim_states, unrecorded
from newsroom_core.home import Home
from newsroom_core.needs import needs, settle_lead
from newsroom_core.pipeline import quote_warnings
from newsroom_core.probe.examples import DryRun, Example, Sweep
from newsroom_core.probe.playback import describe, setting_lines
from newsroom_core.probe.profile import MAX_QUESTIONS
from newsroom_core.probe.session import ProbeError, ProbeSession, Ready, UnknownProbe
from newsroom_core.probe.settings import SettingsError as BeatSettingsError
from newsroom_core.queue import Queue, QueueError, open_queue
from newsroom_core.run import GATE_ON, write_by_hand, write_ready
from newsroom_core.scheduler import BeatLocked, beat_lock
from newsroom_core.settings import (
    GROUPS,
    SettingsError,
    claude_code,
    current,
    hint,
    redact,
    redact_database,
    save_settings,
)
from newsroom_core.storyfile import StoryFileError
from newsroom_core.work import Step, data_work
from newsroom_memory.events import EventLog
from newsroom_memory.evidence import EvidenceStore
from newsroom_memory.ledger import StoredStory, StoryLedger
from newsroom_memory.probes import ProbeStore
from newsroom_memory.recall import Recall
from newsroom_memory.research import ResearchStore
from newsroom_memory.suggestions import Suggestions
from newsroom_schema.beat_profile import Settings as BeatSettings
from newsroom_schema.connection import Connection
from newsroom_schema.desk_api import (
    Approval,
    Beat,
    BeatBudget,
    BeatConnectionAccess,
    BeatDetailsChange,
    BeatDetailsPage,
    BeatEntity,
    BeatSettingsChange,
    BeatSettingsPage,
    BeatSources,
    BeatVoice,
    ChangesReviewed,
    ClaimFactState,
    ClaudeCodeStatus,
    ConnectionAttach,
    ConnectionCheck,
    ConnectionColumn,
    ConnectionColumnChoice,
    ConnectionDetach,
    ConnectionDetail,
    ConnectionForeignKey,
    ConnectionSample,
    ConnectionSamples,
    ConnectionSampling,
    ConnectionTable,
    ConnectionTableChoice,
    CoverageImport,
    CoverageImported,
    DataAnswer,
    DatabaseCheck,
    DatabaseConnection,
    DatabaseConnectionAdd,
    DatabaseConnectionAdded,
    DatabaseConnectionRemoved,
    DatabaseConnectionSettings,
    DataMeaning,
    DataStep,
    DictionaryPage,
    Event,
    ExampleChange,
    FactRef,
    FactRetraction,
    FactsRecorded,
    HandDraft,
    HandWritten,
    LeadSettled,
    MeaningChange,
    MemoryPassage,
    Need,
    Probe,
    ProbeAnswered,
    ProbeExample,
    ProbeQuestion,
    ProbeSetting,
    ProbeSlot,
    QuoteCheck,
    RecheckSwitch,
    Rejection,
    Research,
    RetractRequest,
    SettingField,
    SettingGroup,
    SettingOption,
    Settings,
    Source,
    StepSettings,
    StoryDetail,
    StorySummary,
    StructureChange,
    Suggestion,
    SuggestionSettled,
    UnrecordedClaim,
    Verdicts,
    Voice,
    WriteRequest,
    Writing,
)
from newsroom_schema.desk_api import Dictionary as DeskDictionary

LOCAL_HOSTS = ("localhost", "127.0.0.1")
# The desk's web app has its own port, so another local app on a common one (3000) is never
# trusted to approve.
WEB_PORT = 3210
WEB_ORIGINS = (f"http://localhost:{WEB_PORT}", f"http://127.0.0.1:{WEB_PORT}")
STATUSES = ("ready_to_write", "queued", "approved", "published", "rejected")
# What an approval or rejection can run into, as the CLI reports them: answered as 409, never 500.
ACTION_ERRORS = (QueueError, BeatPackError, FactSourceError, StoryFileError, OSError)

Status = Literal["ready_to_write", "queued", "approved", "published", "rejected", "all"]
log = logging.getLogger("newsroom.api")


class ApproveRequest(BaseModel):
    despite_problems: bool = False


class RejectRequest(BaseModel):
    reason: str = Field(min_length=1, max_length=500)


class ProbeStart(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    description: str = Field(default="", max_length=4000)
    # The owner's step-1 choices (ADR 0052); each key present is theirs.
    settings: BeatSettings | None = None


class ProbeAnswer(BaseModel):
    question_id: str = Field(min_length=1, max_length=40)
    answer: str = Field(min_length=1, max_length=4000)


class ProbeEdit(BaseModel):
    slot: str = Field(min_length=1, max_length=40)
    text: str = Field(min_length=1, max_length=4000)


class ProbeReaction(BaseModel):
    example_id: str = Field(min_length=1, max_length=40)
    reaction: Literal["cover", "maybe", "skip"]
    reasons: list[str] = Field(default_factory=list, max_length=4)

    @model_validator(mode="after")
    def reasons_are_the_reactions_chips(self) -> "ProbeReaction":
        wrong = [r for r in self.reasons if r not in REASONS[self.reaction]]
        if wrong:
            chips = ", ".join(REASONS[self.reaction])
            raise ValueError(f"not a reason to {self.reaction}: {', '.join(wrong)} ({chips})")
        return self


class SettingsChange(BaseModel):
    """Settings to save, by key; "" clears one. Values are checked by newsroom_core.settings,
    whose refusals never repeat the value (a 422 here must not echo a secret)."""

    values: dict[str, str]


class NoFields(BaseModel):
    """An action that takes nothing but its JSON body, `{}`."""


def create_app(
    home: Home,
    beats_dirs: tuple[Path, ...],
    editor: str = "editor (web)",
    hosts: tuple[str, ...] = LOCAL_HOSTS,
    docs: bool = False,
    models: Models | None = None,
    sweep: Sweep | None = None,
) -> FastAPI:
    """`sweep` finds a probe's example stories: by default a live dry run (DryRun), inside its
    own budget; tests pass their own."""
    examples_sweep: Sweep = sweep if sweep is not None else DryRun()
    app = FastAPI(title="newsroom desk", docs_url="/api/docs" if docs else None, redoc_url=None,
                  openapi_url="/api/openapi.json" if docs else None)  # fmt: skip
    app.add_middleware(CORSMiddleware, allow_origins=list(WEB_ORIGINS),
                       allow_methods=["GET", "POST"], allow_headers=["Content-Type"])  # fmt: skip
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(hosts))
    ledger = StoryLedger(home.engine)
    events = EventLog(home.engine)
    library = BeatLibrary(home)  # beats come from Add a beat, or `newsroom beat import`
    connections = Connections(home)  # database connections, read-only (ADR 0068)
    store = EvidenceStore(home.engine)
    research = ResearchStore(home.engine)
    one_at_a_time = threading.Lock()  # approvals, rejections and probe steps: one at a time
    probes = ProbeStore(home.engine)
    opened: list[Models] = [models] if models is not None else []

    @app.middleware("http")
    async def actions_only_from_the_web_app(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        """An action must be JSON, and from the web app when the browser says where it's from:
        a cross-site form or a no-preflight fetch can't approve or reject anything."""
        if request.method == "POST":
            kind = request.headers.get("content-type", "").split(";")[0].strip().casefold()
            origin = request.headers.get("origin")
            if kind != "application/json":
                return JSONResponse({"detail": "actions take a JSON body"}, status_code=415)
            if origin is not None and origin not in WEB_ORIGINS:
                return JSONResponse({"detail": "not from the desk's web app"}, status_code=403)
        return await call_next(request)

    @app.exception_handler(RequestValidationError)
    async def refused_without_echo(request: Request, exc: RequestValidationError) -> Response:
        """A malformed body is refused with where and why, never what was sent: a settings
        save carries keys, and FastAPI's default answer repeats the input."""
        errors = [
            {"loc": list(e.get("loc", ())), "msg": e.get("msg", ""), "type": e.get("type", "")}
            for e in exc.errors()
        ]
        return JSONResponse({"detail": errors}, status_code=422)

    def queue() -> Queue:
        """The queue, with its channels as this machine is set up for them now."""
        return open_queue(home, warn=log.warning)

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/beats")
    def beats() -> list[Beat]:
        """The newsroom's beats, oldest first. A beat whose configuration doesn't check out is
        left out: `newsroom beat list` reports it."""
        return [
            Beat(
                beat=e.slug,
                name=e.name,
                description=e.description,
                approval=e.pack.beat.approval,
                max_stories_per_day=e.pack.beat.max_stories_per_day,
                single_source_briefs=bool(e.pack.beat.single_source_briefs),
            )
            for e in library.entries()
            if e.pack is not None
        ]

    @app.get("/api/beats/{slug}/settings")
    def beat_settings(slug: str) -> BeatSettingsPage:
        """Every step-1 setting of a beat, defaults filled in (ADR 0067). A beat whose stored
        configuration no longer checks out answers 422 with its problems, as the beat list
        reports them: fix it with `newsroom beat import --replace`."""
        if slug not in library.slugs():
            raise HTTPException(404, f"no beat {slug}")
        try:
            return _settings_page(library, view(library, slug))
        except BeatPackError as exc:
            raise HTTPException(422, "; ".join(exc.problems)) from exc

    @app.post("/api/beats/{slug}/settings")
    def save_beat_settings(slug: str, request: BeatSettingsChange) -> BeatSettingsPage:
        """Save every step-1 setting at once, after the probe's checks, the pack's and the
        data check (422 with the problems); 409 if the beat was saved since `updated`."""
        updated = _version(request.updated)
        chosen = BeatSettings.model_validate(request.settings.model_dump(exclude_none=True))
        with one_at_a_time:
            if slug not in library.slugs():
                raise HTTPException(404, f"no beat {slug}")
            try:
                shown = change(library, slug, chosen, datetime.now(UTC), updated=updated)
            except StaleBeat as exc:
                raise HTTPException(409, str(exc)) from exc
            except (BeatSettingsError, BeatPackError) as exc:
                raise HTTPException(422, "; ".join(exc.problems)) from exc
        return _settings_page(library, shown)

    @app.get("/api/beats/{slug}/details")
    def beat_details(slug: str) -> BeatDetailsPage:
        """The rest of a beat: name, description, news.md, sources, entities, budgets (ADR
        0067). A beat that no longer checks out answers 422 with its problems."""
        if slug not in library.slugs():
            raise HTTPException(404, f"no beat {slug}")
        try:
            return _details_page(slug, details(library, slug), news_changed=False)
        except BeatPackError as exc:
            raise HTTPException(422, "; ".join(exc.problems)) from exc

    @app.post("/api/beats/{slug}/details")
    def save_beat_details(slug: str, request: BeatDetailsChange) -> BeatDetailsPage:
        """Save the rest of a beat whole, after every pack check and the data check (422 with
        the problems); 409 if the beat was saved since `updated`."""
        updated = _version(request.updated)
        changed = Details(
            name=request.name,
            description=request.description,
            news=request.news,
            sources=request.sources.model_dump(mode="json", exclude_none=True),
            entities=[e.model_dump(mode="json", exclude_none=True) for e in request.entities],
            budget=request.budget.model_dump(mode="json", exclude_none=True),
        )
        with one_at_a_time:
            if slug not in library.slugs():
                raise HTTPException(404, f"no beat {slug}")
            try:
                shown, news_changed = change_details(
                    library, slug, changed, datetime.now(UTC), updated
                )
            except StaleBeat as exc:
                raise HTTPException(409, str(exc)) from exc
            except BeatPackError as exc:
                raise HTTPException(422, "; ".join(exc.problems)) from exc
        return _details_page(slug, shown, news_changed)

    @app.get("/api/desk/needs", response_model_exclude_none=True)
    def desk_needs(beat: str | None = None) -> list[Need]:
        """What needs the owner that isn't a story (ADR 0072), oldest first; with a beat, only
        what concerns it."""
        return [Need(kind=n.kind, title=n.title, detail=n.detail, href=n.href, at=n.at,
                     connection=n.connection, suggestion=n.suggestion, lead=n.lead,
                     lead_kind=n.lead_kind, evidence=n.evidence, beat=n.beat)
                for n in needs(home, beat)]  # fmt: skip

    @app.post("/api/leads/{id}/settle")
    def settle_a_lead(id: int, request: LeadSettled) -> dict[str, bool]:
        """A person used a follow-up lead, or dismissed it; dismissing an answer reopens its
        question (ADR 0079). A lead settled already, or unknown, is a 404."""
        with one_at_a_time:
            if not settle_lead(home, id, request.how):
                raise HTTPException(404, f"no lead {id} waits")
        return {"settled": True}

    @app.post("/api/suggestions/{id}/settle")
    def settle_suggestion(id: int, request: SuggestionSettled) -> dict[str, bool]:
        """A person acted on what the nightly re-check suggested, or dismissed it (ADR 0072).
        A suggestion settled already, or unknown, is a 404."""
        if not Suggestions(home.engine).settle(id, request.how, datetime.now(UTC)):
            raise HTTPException(404, f"no suggestion {id} waits")
        return {"settled": True}

    @app.post("/api/connections/{name}/recheck", response_model_exclude_none=True)
    def switch_recheck(name: str, request: RecheckSwitch) -> ConnectionDetail:
        """The nightly re-check of published stories' answers, on or off (ADR 0072)."""
        return changed(name, lambda: connections.set_recheck(name, request.on, datetime.now(UTC)))

    @app.get("/api/stories")
    def stories(
        status: Status = "queued", beat: str | None = None, limit: int = 100
    ) -> list[StorySummary]:
        statuses = STATUSES if status == "all" else (status,)
        rows = ledger.recent(statuses, beat=beat, limit=max(1, min(limit, 500)))
        writing = in_flight()
        return [_summary(row, row.frontmatter.id in writing) for row in rows]

    @app.get("/api/voices")
    def voices() -> list[Voice]:
        """The voice presets a beat can start from (ADR 0051)."""
        return [Voice(slug=v.slug, name=v.name, summary=v.summary,
                      point_of_view=v.fields.point_of_view, opinion=v.fields.opinion,
                      example=v.example, version=v.version) for v in list_voices()]  # fmt: skip

    @app.get("/api/memory/search")
    def memory_search(
        response: Response,
        q: Annotated[str, Query(max_length=500)] = "",
        beat: str | None = None,
        entity: Annotated[list[str] | None, Query(max_length=20)] = None,
        limit: Annotated[int, Query(ge=1, le=100)] = 10,
    ) -> list[MemoryPassage]:
        """What memory has on a question, each passage with its labels (ADR 0075). `beat`: the
        asking beat, whose aliases resolve names and whose trust decides what only informs;
        without one, everything only informs. Meaning joins with an embedding model set
        (ADR 0076); when it's left out, the X-Recall-Note header says why."""
        names = None
        if beat is not None:
            if beat not in library.slugs():
                raise HTTPException(404, f"no beat {beat}")
            names = library.get(beat).index
        recall = Recall(home.engine, embedder=open_embedder(timeout=QUERY_TIMEOUT_S))
        found = recall.search(
            q, datetime.now(UTC), beat=beat, entities=entity or [],
            names=names if not entity else None, limit=limit,
        )  # fmt: skip
        if recall.last_note:
            response.headers["X-Recall-Note"] = recall.last_note
        return [MemoryPassage(
            kind=p.kind, ref=p.ref, beat=p.beat, title=p.title, snippet=p.snippet,
            as_of=p.as_of, stored_at=p.stored_at, source=p.source, trust=p.trust,
            sourcing=p.sourcing, claim_kind=p.claim_kind, cited=p.cited, story_id=p.story_id,
            entities=list(p.entities), found_by=list(p.found_by),
            informs_only=p.informs_only, history=p.history,
        ) for p in found]  # fmt: skip

    @app.post("/api/beats/{beat}/memory/import")
    def memory_import(beat: str, body: CoverageImport) -> CoverageImported:
        """Past coverage into the beat's memory (ADR 0078): from a feed (an http(s) URL or a
        local feed file) or a folder, as `newsroom memory import` does."""
        from newsroom_core.past_coverage import CoverageImportError, import_coverage

        if beat not in library.slugs():
            raise HTTPException(404, f"no beat {beat}")
        try:
            report = import_coverage(home, library.get(beat), body.source, datetime.now(UTC))
        except (CoverageImportError, ValueError, OSError) as exc:  # a bad source, said plainly
            raise HTTPException(400, f"can't import {body.source}: {exc}") from exc
        return CoverageImported(imported=report.imported, problems=report.problems)

    @app.get("/api/stories/{story_id}")
    def story(story_id: str) -> StoryDetail:
        row = ledger.get(story_id)
        if row is None:
            raise HTTPException(404, f"no story {story_id}")
        sources = []
        beat_store = store.for_beat(row.frontmatter.beat)  # the beat's own trust (issue #22)
        for source in row.frontmatter.sources:
            stored = beat_store.get(source.id)
            item = stored.item if stored else None
            sources.append(Source(
                id=source.id, url=source.url, kind=source.kind,
                trust=item.trust if item else source.trust,  # the beat's rating now
                outlet=item.source if item else None, title=item.title if item else None,
                published_at=_stamp(item.published_at) if item else None,
                text=item.text if item else None,
            ))  # fmt: skip
        trace = [Event(at=_stamp(e.at) or "", status=e.status, note=e.note)
                 for e in events.history(story_id)]  # fmt: skip
        return StoryDetail(
            summary=_summary(row, story_id in in_flight()),
            story=row.frontmatter.model_dump(mode="json", exclude_none=True),
            body=row.body,
            sources=sources,
            events=trace,
            research=_research(research, store, story_id),
            data=_data(home, row, events.history(story_id)),
            facts=[_fact_state(s) for s in claim_states(home.engine, story_id)],
            unrecorded=_unrecorded(home.engine, story_id),
            suggestions=[
                Suggestion(
                    id=w.id,
                    kind=w.kind,
                    connection=w.connection,
                    query=w.query,
                    found=w.found,
                    detail=w.detail,
                )
                for w in Suggestions(home.engine).open(story_id)
            ],
        )

    @app.post("/api/stories/{story_id}/approve")
    def approve(story_id: str, request: ApproveRequest) -> Approval:
        with one_at_a_time:  # a write starts under this lock too, so the check can't race it
            not_while_writing(story_id)
            desk = queue()
            try:
                # The beat comes from the story's row, the source of truth (ADR 0033).
                beat = desk.story(story_id).frontmatter.beat
                done = desk.approve(story_id, library.get(beat), datetime.now(UTC), by=editor,
                                    despite_problems=request.despite_problems)  # fmt: skip
            except ACTION_ERRORS as exc:
                raise HTTPException(409, str(exc)) from exc
        return Approval(published=done.published, failed=done.failed, skipped=done.skipped,
                        errors=done.errors)  # fmt: skip

    @app.post("/api/stories/{story_id}/facts/record")
    def record_facts(story_id: str, body: NoFields) -> FactsRecorded:
        """A story's claims recorded in the facts ledger again, after one failed to record
        (#263; ADR 0074). A claim already kept is left as it is."""
        if ledger.get(story_id) is None:
            raise HTTPException(404, f"no story {story_id}")
        with one_at_a_time:
            try:
                queue().record_facts(story_id, datetime.now(UTC))
            except ACTION_ERRORS as exc:
                raise HTTPException(409, str(exc)) from exc
        return FactsRecorded(unrecorded=_unrecorded(home.engine, story_id))

    @app.post("/api/stories/{story_id}/claims/{position}/retract")
    def retract(
        story_id: str, position: Annotated[int, InPath(ge=0)], request: RetractRequest
    ) -> ClaimFactState:
        """Retract a claim of a story that went out (ADR 0074): never current again, kept as
        history. The story's copy isn't changed."""
        if ledger.get(story_id) is None:
            raise HTTPException(404, f"no story {story_id}")
        with one_at_a_time:
            try:
                queue().retract(story_id, position, datetime.now(UTC), by=editor,
                                reason=request.reason)  # fmt: skip
            except ACTION_ERRORS as exc:
                raise HTTPException(409, str(exc)) from exc
        state = next((s for s in claim_states(home.engine, story_id) if s.position == position),
                     None)  # fmt: skip
        if state is None:  # retracted, but its state can't be read back: say so, plainly
            raise HTTPException(500, f"{story_id} claim {position} was retracted, but its "
                                "state couldn't be read back: reload the story")  # fmt: skip
        return _fact_state(state)

    @app.post("/api/stories/{story_id}/reject")
    def reject(story_id: str, request: RejectRequest) -> Rejection:
        with one_at_a_time:
            not_while_writing(story_id)
            try:
                queue().reject(story_id, datetime.now(UTC), by=editor, reason=request.reason)
            except ACTION_ERRORS as exc:
                raise HTTPException(409, str(exc)) from exc
        return Rejection(status="rejected")

    # Write article (ADR 0045): one story at a time, in the background, since writing and
    # checking take minutes; the page polls the story until it isn't writing any more.
    writers = ThreadPoolExecutor(max_workers=1, thread_name_prefix="write-article")
    writes: dict[str, Future[None]] = {}
    writes_lock = threading.Lock()
    app.state.writes = writes  # for tests: wait for a write to finish

    def in_flight() -> set[str]:
        """Stories being written now; finished writes are forgotten."""
        with writes_lock:
            for story_id in [s for s, job in writes.items() if job.done()]:
                del writes[story_id]
            return set(writes)

    def not_while_writing(story_id: str) -> None:
        """A story being written can't be approved or rejected until it's done: the write
        saves it and may still publish it through the gate (ADR 0045)."""
        if story_id in in_flight():
            raise HTTPException(409, f"{story_id} is being written; wait for it to finish")

    def write_in_background(story_id: str, beat: str, outline: dict[str, Any] | None) -> None:
        """Write a waiting story. A failure lands on its record as `write_failed` with the
        reason, whether the pipeline got to log it (it does once writing starts) or not (a
        sweep holding the beat, an outline citing what it can't), so the page can show it."""
        now = datetime.now(UTC)
        try:
            pack = library.get(beat)
            with beat_lock(home, beat):
                gate = queue() if pack.beat.approval in GATE_ON else None
                write_ready(pack, home, opened_models(), story_id, now, outline, queue=gate)
        except Exception as exc:
            log.warning("write %s: %s", story_id, exc)
            history = events.history(story_id)
            logged = history and history[-1].status == "write_failed"
            if not logged and ledger.get(story_id) is not None:
                events.record(story_id, "write_failed", now, reason=str(exc)[:300])

    @app.post("/api/stories/{story_id}/write", status_code=202)
    def write_article(story_id: str, request: WriteRequest) -> Writing:
        """Write article for a story waiting as ready_to_write (ADR 0045): starts writing and
        answers at once. A person's edit of the outline is checked for shape here and against
        the story's own sources and quotes when writing starts."""
        outline = request.outline.model_dump() if request.outline is not None else None
        if outline is not None:
            try:
                Outline.from_json(outline)
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
        with one_at_a_time, writes_lock:
            row = ledger.get(story_id)
            if row is None:
                raise HTTPException(404, f"no story {story_id}")
            if row.frontmatter.status != "ready_to_write":
                raise HTTPException(
                    409, f"{story_id} is {row.frontmatter.status}, not ready to write"
                )
            job = writes.get(story_id)
            if job is not None and not job.done():
                raise HTTPException(409, f"{story_id} is being written")
            # Each try starts its own record, so its failure (or not) is its own.
            events.record(story_id, "write_requested", datetime.now(UTC), by=editor,
                          edited_outline=outline is not None)  # fmt: skip
            writes[story_id] = writers.submit(write_in_background, story_id,
                                              row.frontmatter.beat, outline)  # fmt: skip
        return Writing(status="writing")

    def hand_copy(draft: HandDraft) -> str:
        return "\n".join(p for p in (draft.headline, draft.dek or "", draft.body) if p.strip())

    @app.post("/api/stories/{story_id}/human-draft/check")
    def check_hand_draft(story_id: str, draft: HandDraft) -> QuoteCheck:
        """I'll write it (ADR 0046), while the person writes: which of their quotes don't match
        the story's stored evidence. The verifier's own matcher; no model, nothing saved."""
        try:
            return QuoteCheck(warnings=quote_warnings(ledger, store, story_id, hand_copy(draft)))
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from exc

    @app.post("/api/stories/{story_id}/human-draft")
    def save_hand_draft(story_id: str, draft: HandDraft) -> HandWritten:
        """I'll write it (ADR 0046): the person's own story for one waiting to be written, saved
        exactly as written, queued for a person's approval, not fact-checked. Its claims are
        listed (a model call, inside the beat's budget) as needs_review; if that fails, it's
        saved anyway. Only one writer of a waiting story wins: the ledger checks it's waiting."""
        row = ledger.get(story_id)
        if row is None:
            raise HTTPException(404, f"no story {story_id}")
        if story_id in in_flight():
            raise HTTPException(409, f"{story_id} is being written; wait for it to finish")
        beat = row.frontmatter.beat
        try:
            pack = library.get(beat)
            with beat_lock(home, beat):
                done = write_by_hand(pack, home, opened_models(), story_id, datetime.now(UTC),
                                     draft.headline, draft.dek, draft.body, by=editor)  # fmt: skip
        except BeatLocked as exc:
            message = "The beat is being swept; try again in a minute. Your draft is still here."
            raise HTTPException(409, message) from exc
        except (ValueError, BeatPackError) as exc:
            raise HTTPException(409, str(exc)) from exc
        saved = ledger.get(story_id)
        assert saved is not None  # just saved
        return HandWritten(summary=_summary(saved), warnings=done.warnings, claims=done.claims,
                           claims_listed=done.claims_listed)  # fmt: skip

    def opened_models() -> Models:
        if not opened:
            opened.append(open_models())
        return opened[0]

    probers: list[Prober] = []

    def prober() -> Prober:
        """The probe's models open on its first model call: reading a probe needs none."""
        if not probers:
            small = _OnFirstCall(lambda: opened_models().small)
            probers.append(Prober(Models(small, _OnFirstCall(lambda: opened_models().strong))))
        return probers[0]

    @contextmanager
    def probe_step() -> Iterator[None]:
        """One probe step at a time, with its errors as plain answers. A step whose model call
        fails has changed nothing."""
        with one_at_a_time:
            try:
                yield
            except UnknownProbe as exc:
                raise HTTPException(404, str(exc)) from exc
            except ProbeError as exc:
                raise HTTPException(409, str(exc)) from exc
            except ModelError as exc:
                log.warning("probe: %s", exc)
                message = f"The model couldn't answer, so nothing changed; try again. ({exc})"
                raise HTTPException(502, message) from exc

    WRITE_AHEAD_WAIT = 120.0  # seconds to wait for a question still being written
    # The next question, written while the owner answers this one (ProbeSession.upcoming).
    ahead = ThreadPoolExecutor(max_workers=2, thread_name_prefix="probe-ahead")
    written: dict[str, tuple[str, str, str, Future[AskedQuestion]]] = {}
    written_lock = threading.Lock()

    def write_ahead(session: ProbeSession) -> None:
        """Start writing the question likely to come next. A guess: if the answer changes what
        should be asked, it's simply not used."""
        guess, question = session.upcoming(), session.question
        if guess is None or question is None:
            return
        slot, mode = guess
        profile = session.profile.model_copy(deep=True)
        writing = ahead.submit(prober().ask, profile, slot, mode)
        with written_lock:
            written[session.id] = (question.id, slot, mode, writing)

    def ready_after(session: ProbeSession, answered: str) -> Ready | None:
        """The question written ahead after `answered`, if any, waiting for it if it's still
        being written."""
        with written_lock:
            entry = written.pop(session.id, None)
        if entry is None or entry[0] != answered:
            return None
        _, slot, mode, writing = entry

        def ready(name: str, now_mode: str) -> AskedQuestion | None:
            if (name, now_mode) != (slot, mode):
                writing.cancel()
                return None
            try:
                return writing.result(timeout=WRITE_AHEAD_WAIT)
            except Exception:
                return None

        return ready

    def forget_ahead(probe_id: str) -> None:
        with written_lock:
            entry = written.pop(probe_id, None)
        if entry is not None:
            entry[3].cancel()

    def load(probe_id: str) -> ProbeSession:
        return ProbeSession.load(probes, library, prober(), probe_id, sweep=examples_sweep)

    @app.post("/api/probes")
    def start_probe(request: ProbeStart) -> Probe:
        """Draft a profile from the owner's name and description, with the first question."""
        with probe_step():
            try:
                session = ProbeSession.start(
                    probes, library, prober(), request.name, request.description,
                    sweep=examples_sweep, settings=request.settings,
                )  # fmt: skip
            except BeatSettingsError as exc:
                raise HTTPException(422, "; ".join(exc.problems)) from exc
        try:
            with probe_step():
                session.next_question()
        except HTTPException:
            # The draft is saved: answer with it, no question yet, so the page keeps the probe
            # and can ask again (POST /api/probes/{id}/next).
            return _probe(session, ["The model couldn't write the first question; try again."])
        write_ahead(session)
        return _probe(session)

    @app.post("/api/probes/{probe_id}/next")
    def next_question(probe_id: str, request: NoFields) -> Probe:
        """Ask the next question again, after asking it failed."""
        with probe_step():
            session = load(probe_id)
            if session.status == "asking" and session.question is None:
                session.next_question()
        write_ahead(session)
        return _probe(session)

    @app.get("/api/probes/{probe_id}")
    def probe(probe_id: str) -> Probe:
        """The probe as it stands; reading it never changes it."""
        with probe_step():
            session = load(probe_id)
        return _probe(session)

    @app.post("/api/probes/{probe_id}/answers")
    def answer_probe(probe_id: str, request: ProbeAnswer) -> Probe:
        """The owner's answer, then the next question. If asking the next one failed, send
        the same answer again: it isn't applied twice, and the question is asked again."""
        with probe_step():
            session = load(probe_id)
            session.answer(request.question_id, request.answer)
            session.next_question(ready=ready_after(session, request.question_id))
        write_ahead(session)
        return _probe(session)

    @app.post("/api/probes/{probe_id}/enough")
    def enough(probe_id: str, request: NoFields) -> Probe:
        """The owner has had enough of this step: from the questions on to the example stories,
        from the example stories on to the playback."""
        with probe_step():
            forget_ahead(probe_id)
            session = load(probe_id)
            session.enough()
        return _probe(session)

    @app.post("/api/probes/{probe_id}/reactions")
    def react(probe_id: str, request: ProbeReaction) -> Probe:
        """The owner's reaction to one example story. One that contradicts an earlier answer
        brings a follow-up question (status back to asking); answering it returns here."""
        with probe_step():
            session = load(probe_id)
            session.react(request.example_id, request.reaction, request.reasons)
        return _probe(session)

    @app.post("/api/probes/{probe_id}/edits")
    def edit_probe(probe_id: str, request: ProbeEdit) -> Probe:
        """The owner corrected one line of the playback."""
        with probe_step():
            forget_ahead(probe_id)
            session = load(probe_id)
            session.edit(request.slot, request.text)
        return _probe(session)

    @app.post("/api/probes/{probe_id}/confirm")
    def confirm_probe(probe_id: str, request: NoFields) -> Probe:
        """Save the beat, or say what stops it (`problems`, still in the playback)."""
        with probe_step():
            forget_ahead(probe_id)
            session = load(probe_id)
            session.confirm()
        return _probe(session)

    settings_lock = threading.Lock()  # saves one at a time; never the approvals' lock

    @app.get("/api/connections", response_model_exclude_none=True)
    def database_connections() -> list[DatabaseConnection]:
        """The newsroom's database connections (ADR 0068). A secret is never sent, only
        whether one is saved."""
        listed = []
        for name in connections.names():
            try:
                listed.append(_connection(connections, name))
            except ConnectionProblem:  # removed while the list was read
                continue
        return listed

    @app.post("/api/connections", response_model_exclude_none=True)
    def add_database_connection(request: DatabaseConnectionAdd) -> DatabaseConnectionAdded:
        """Keep a connection, its secret in settings.env, then test it. A refusal (422) says
        why in plain words and never repeats the secret."""
        settings = Connection.model_validate(request.settings.model_dump(exclude_none=True))
        with one_at_a_time:
            try:
                connections.add(settings, request.secret, datetime.now(UTC))
            except ConnectionProblem as exc:
                said = redact_database(home.root, "; ".join(exc.problems))
                if request.secret and len(request.secret) >= 4:  # the one just sent, too
                    said = said.replace(request.secret, "••••")
                raise HTTPException(422, said) from exc
        check = connections.test(settings.name)
        role_sql = read_only_role_sql(settings) if needs_read_only_user(settings) else None
        try:
            kept = _connection(connections, settings.name)
        except ConnectionProblem as exc:
            raise HTTPException(
                409, f"{settings.name} was removed while it was being added"
            ) from exc
        return DatabaseConnectionAdded(connection=kept, check=_check(check), role_sql=role_sql)

    @app.post("/api/connections/{name}/test")
    def test_database_connection(name: str, request: NoFields) -> DatabaseCheck:
        """Open it, list what it sees, say why it could write if it could."""
        if name not in connections.names():
            raise HTTPException(404, f"no connection {name}")
        return _check(connections.test(name))

    @app.post("/api/connections/{name}/remove")
    def remove_database_connection(name: str, request: NoFields) -> DatabaseConnectionRemoved:
        """Forget a connection and its secret."""
        with one_at_a_time:
            if not connections.remove(name):
                raise HTTPException(404, f"no connection {name}")
        return DatabaseConnectionRemoved(removed=True)

    def known_connection(name: str) -> None:
        if name not in connections.names():
            raise HTTPException(404, f"no connection {name}")

    def refused(exc: ConnectionProblem) -> HTTPException:
        return HTTPException(422, redact_database(home.root, "; ".join(exc.problems)))

    def page(name: str) -> ConnectionDetail:
        try:
            return _detail(connections, name)
        except ConnectionProblem as exc:  # removed while it was being read
            raise HTTPException(404, f"no connection {name}") from exc

    def changed(name: str, change: Callable[[], object]) -> ConnectionDetail:
        """Make one change of the owner's (ADR 0069), one at a time, and send the result."""
        known_connection(name)
        with one_at_a_time:
            try:
                change()
            except ConnectionProblem as exc:
                raise refused(exc) from exc
        return page(name)

    @app.get("/api/connections/{name}/detail", response_model_exclude_none=True)
    def connection_detail(name: str) -> ConnectionDetail:
        """A connection's structure as last read, the owner's usage policy over it, its latest
        samples of what's usable, and the beats that use it (ADR 0069). Never a secret."""
        known_connection(name)
        return page(name)

    @app.post("/api/connections/{name}/reviewed", response_model_exclude_none=True)
    def review_connection_changes(name: str, request: ChangesReviewed) -> ConnectionDetail:
        """The owner has reviewed the open changes they were shown, up to `through` (ADR
        0072): claims on what they touched can pass again, once their meanings are
        confirmed. A change found since stays open."""
        now = datetime.now(UTC)
        return changed(name, lambda: connections.review_changes(name, now, request.through))

    @app.post("/api/connections/{name}/check", response_model_exclude_none=True)
    def check_connection_structure(name: str, request: NoFields) -> ConnectionDetail:
        """Read its structure again, keep it if it changed, and say what changed. New names
        wait for review once sampling has ever been on. Under the lock, so a read and a choice
        of the owner's never cross: catalog reads are short, and time out."""
        known_connection(name)
        with one_at_a_time:
            try:
                report = connections.read_schema(name, datetime.now(UTC))
            except ConnectionProblem as exc:
                raise refused(exc) from exc
        if report.changes is None:  # a first read: nothing to compare with
            return page(name)
        return page(name).model_copy(update={"changes": report.changes.described()})

    @app.post("/api/connections/{name}/sampling", response_model_exclude_none=True)
    def set_connection_sampling(name: str, request: ConnectionSampling) -> ConnectionDetail:
        return changed(name, lambda: connections.set_sampling(name, request.on, datetime.now(UTC)))

    @app.post("/api/connections/{name}/table", response_model_exclude_none=True)
    def choose_connection_table(name: str, request: ConnectionTableChoice) -> ConnectionDetail:
        now = datetime.now(UTC)
        if request.included:
            return changed(name, lambda: connections.include_table(name, request.table, now))
        return changed(name, lambda: connections.exclude_table(name, request.table, now))

    @app.post("/api/connections/{name}/column", response_model_exclude_none=True)
    def choose_connection_column(name: str, request: ConnectionColumnChoice) -> ConnectionDetail:
        now = datetime.now(UTC)
        return changed(
            name, lambda: connections.switch_column(name, request.column, request.on, now)
        )

    @app.post("/api/connections/{name}/include-all", response_model_exclude_none=True)
    def include_whole_connection(name: str, request: NoFields) -> ConnectionDetail:
        """Every table included and every column back on, names waiting for review too."""
        return changed(name, lambda: connections.include_everything(name, datetime.now(UTC)))

    @app.post("/api/connections/{name}/sample", response_model_exclude_none=True)
    def sample_connection(name: str, request: NoFields) -> ConnectionDetail:
        """Sample its usable columns now: a few values, min and max (ADR 0069). It can take a
        while on a big database, so not under the lock approvals wait on: it only reads, then
        replaces its own samples, filtered by the policy as it is when they're saved."""
        known_connection(name)
        try:
            connections.take_samples(name, datetime.now(UTC))
        except ConnectionProblem as exc:
            raise refused(exc) from exc
        return page(name)

    @app.post("/api/connections/{name}/attach", response_model_exclude_none=True)
    def attach_connection(name: str, request: ConnectionAttach) -> ConnectionDetail:
        """Let a beat use it. What its choice leaves out is said with the beat's access."""
        known_connection(name)
        with one_at_a_time:
            try:
                attached = connections.attach(name, request.beat, datetime.now(UTC),
                                              request.tables, request.schemas)  # fmt: skip
            except ConnectionProblem as exc:
                raise refused(exc) from exc
        shown = page(name)
        said = {"notes": list(attached.notes) or None}
        beats = [b.model_copy(update=said) if b.beat == request.beat else b for b in shown.beats]
        return shown.model_copy(update={"beats": beats})

    @app.post("/api/connections/{name}/detach", response_model_exclude_none=True)
    def detach_connection(name: str, request: ConnectionDetach) -> ConnectionDetail:
        known_connection(name)
        with one_at_a_time:
            if not connections.detach(name, request.beat):
                raise HTTPException(404, f"{name} isn't attached to {request.beat}")
        return page(name)

    def meanings(name: str, notes: list[str] | None = None) -> DictionaryPage:
        try:
            kept = connections.dictionary(name)
        except ConnectionProblem as exc:
            raise HTTPException(404, f"no connection {name}") from exc
        return DictionaryPage(
            dictionary=DeskDictionary.model_validate(kept.model_dump(mode="json")),
            review=to_review(kept),
            notes=notes or None,
        )

    @app.get("/api/connections/{name}/dictionary", response_model_exclude_none=True)
    def connection_dictionary(name: str) -> DictionaryPage:
        """What each table and column means, inferred or confirmed (ADR 0070), and what waits
        for review, flagged first."""
        known_connection(name)
        return meanings(name)

    @app.post("/api/connections/{name}/meaning", response_model_exclude_none=True)
    def change_meaning(name: str, request: MeaningChange) -> DictionaryPage:
        """One change to one meaning, from the version read: a save since is a 409, never
        overwritten."""
        known_connection(name)
        now = datetime.now(UTC)
        fields = request.model_dump(include={"meaning", "unit", "null_means", "description",
                                             "kind"}, exclude_unset=True)  # fmt: skip
        if fields and request.action != "edit":
            # Only an edit says what something means: words sent with another action would be
            # dropped unseen, so they're refused instead
            raise HTTPException(422, f"{request.action} takes no words: edit says what it means")
        try:
            if request.action == "edit":
                connections.describe(name, request.target, now, request.version, **fields)
            elif request.action == "confirm":
                connections.confirm_meaning(name, request.target, now, request.version)
            else:
                connections.settle_suggestion(name, request.target, request.action == "accept",
                                              now, request.version)  # fmt: skip
        except StaleDictionary as exc:
            raise HTTPException(409, str(exc)) from exc
        except ConnectionProblem as exc:
            raise refused(exc) from exc
        return meanings(name)

    @app.post("/api/connections/{name}/examples", response_model_exclude_none=True)
    def change_examples(name: str, request: ExampleChange) -> DictionaryPage:
        """Add an example claim with its SQL, kept only once the checker passes it, or remove
        one (ADR 0071), from the version read: a save since is a 409."""
        known_connection(name)
        now = datetime.now(UTC)
        try:
            if request.action == "add":
                if not request.claim or not request.sql:
                    raise HTTPException(422, "an example needs both a claim and its SQL")
                connections.add_example(name, request.claim, request.sql, now, request.version)
            else:
                if request.number is None:
                    raise HTTPException(422, "say which example to remove: its number")
                connections.remove_example(name, request.number, now, request.version)
        except StaleDictionary as exc:
            raise HTTPException(409, str(exc)) from exc
        except ConnectionProblem as exc:
            raise refused(exc) from exc
        return meanings(name)

    @app.post("/api/connections/{name}/describe", response_model_exclude_none=True)
    def describe_connection(name: str, request: NoFields) -> DictionaryPage:
        """Have the model draft what each usable table and column means (ADR 0070). It can take
        minutes, and only reads, so not under the lock approvals wait on; the draft is merged
        under the dictionary's own lock, never overwriting a confirmed meaning."""
        known_connection(name)
        try:
            _, described = connections.draft_meanings(name, opened_models().strong,
                                                      datetime.now(UTC))  # fmt: skip
        except StaleDictionary as exc:
            raise HTTPException(409, str(exc)) from exc
        except ConnectionProblem as exc:
            raise refused(exc) from exc
        except ModelError as exc:
            # Its text can echo a provider's key or the model's answer (sampled data): logged,
            # redacted, and never sent back.
            log.warning("describe: %s", redact(redact_database(home.root, str(exc))))
            message = "The model couldn't answer, so nothing changed; try again."
            raise HTTPException(502, message) from exc

        def few(names: tuple[str, ...]) -> str:
            shown = ", ".join(names[:10])
            return f"{shown} and {len(names) - 10} more" if len(names) > 10 else shown

        notes = []
        if described.missing:
            notes.append(f"Left out by the model: {few(described.missing)}")
        if described.dropped:
            notes.append("Described what it wasn't shown, so dropped (a sign of text in the data "
                         f"giving it orders): {few(described.dropped)}")  # fmt: skip
        if described.quoted:
            notes.append("Named a value from the data, so dropped for you to write: "
                         f"{few(described.quoted)}")  # fmt: skip
        return meanings(name, notes)

    @app.post("/api/connections/{name}/reinterpret", response_model_exclude_none=True)
    def reinterpret_connection(name: str, request: NoFields) -> DictionaryPage:
        """Redraft only what open schema changes touched, and the tables joined to it (ADR
        0072): the Reinterpret button. As describe: minutes, not under the lock, never
        overwriting a confirmed meaning. Nothing to redraft says so."""
        known_connection(name)
        try:
            done = connections.reinterpret(name, opened_models().strong, datetime.now(UTC))
            if done is None:
                nothing = (
                    "Nothing usable to redraft: no open change touches a usable table "
                    "(new names wait for your review)."
                )
                return meanings(name, [nothing])
            _, described = done
        except StaleDictionary as exc:
            raise HTTPException(409, str(exc)) from exc
        except ConnectionProblem as exc:
            raise refused(exc) from exc
        except ModelError as exc:
            # Its text can echo a provider's key or the model's answer (sampled data): logged,
            # redacted, and never sent back.
            log.warning("reinterpret: %s", redact(redact_database(home.root, str(exc))))
            message = "The model couldn't answer, so nothing changed; try again."
            raise HTTPException(502, message) from exc

        def few(names: tuple[str, ...]) -> str:
            shown = ", ".join(names[:10])
            return f"{shown} and {len(names) - 10} more" if len(names) > 10 else shown

        notes = []
        if described.missing:
            notes.append(f"Left out by the model: {few(described.missing)}")
        if described.dropped:
            notes.append("Described what it wasn't shown, so dropped (a sign of text in the data "
                         f"giving it orders): {few(described.dropped)}")  # fmt: skip
        if described.quoted:
            notes.append("Named a value from the data, so dropped for you to write: "
                         f"{few(described.quoted)}")  # fmt: skip
        return meanings(name, notes)

    @app.get("/api/beats/{slug}/connections", response_model_exclude_none=True)
    def beat_connections(slug: str) -> list[BeatConnectionAccess]:
        """The connections a beat may use, and what it can read on each now (ADR 0069)."""
        if slug not in library.slugs():
            raise HTTPException(404, f"no beat {slug}")
        return [_access(connections, access) for access in connections.access(slug)]

    @app.get("/api/settings")
    def get_settings() -> Settings:
        """Every known setting (ADR 0037). A secret's value is never sent, only a hint."""
        return _settings(home.root)

    @app.post("/api/settings")
    def post_settings(request: SettingsChange) -> Settings:
        """Save to the home's settings.env (0600). A key the environment sets is saved too, but
        the environment still wins: the answer keeps its source "environment"."""
        with settings_lock:
            try:
                save_settings(home.root, request.values)
            except SettingsError as exc:
                raise HTTPException(422, str(exc)) from exc
            if models is None:
                opened.clear()  # the next model call opens the models as now configured
        return _settings(home.root)

    @app.post("/api/settings/test-model")
    def test_model(request: NoFields) -> ConnectionCheck:
        """One tiny task on the configured small model. Never a paid call to X or Tavily."""
        backend = os.environ.get("NEWSROOM_MODEL_BACKEND") or "claude_code"
        if backend == "claude_code" and not claude_code().installed:
            return ConnectionCheck(ok=False, message=NO_CLAUDE)
        try:
            small = models.small if models is not None else open_models().small
            check_connection(small)
        except (ModelError, OSError) as exc:
            log.warning("settings: model check failed: %s", redact(str(exc)))
            return ConnectionCheck(ok=False, message=_failed(backend, exc))
        name = getattr(small, "model", None)
        where = f" ({name})" if isinstance(name, str) else ""
        if backend == "claude_code":
            return ConnectionCheck(ok=True, message=f"Claude Code answered on your login{where}.")
        return ConnectionCheck(ok=True, message=f"The model answered{where}.")

    return app


NO_CLAUDE = (
    "Claude Code isn't installed on this machine (no `claude` on the PATH). Install it from "
    "https://claude.com/claude-code, run `claude` once in a terminal to log in, then restart "
    "the desk and test again. Or choose An API key."
)


def _failed(backend: str, exc: Exception) -> str:
    reason = redact(str(exc))[:400]
    if backend == "claude_code":
        return (
            f"Claude Code didn't answer: {reason}. If it isn't logged in, run `claude` in a "
            "terminal and log in, then test again."
        )
    return f"The model didn't answer: {reason}"


def _settings_page(library: BeatLibrary, shown: ShownSettings) -> BeatSettingsPage:
    return BeatSettingsPage(
        beat=shown.slug,
        name=display_name(library.get(shown.slug).beat),
        settings=StepSettings.model_validate(shown.settings.model_dump(exclude_none=True)),
        voice=BeatVoice(kind=shown.voice.kind, preset=shown.voice.preset),
        kept=list(shown.kept),
        # The exact time, microseconds and zone: it's sent back to match the row's (ADR 0067).
        updated=_saved(shown).isoformat(),
    )


def _connection(connections: Connections, name: str) -> DatabaseConnection:
    settings = connections.get(name)
    return DatabaseConnection(
        settings=DatabaseConnectionSettings.model_validate(settings.model_dump(exclude_none=True)),
        where=where(settings),
        secret_saved=connections.secret_saved(name),
        beats=[access.beat for access in connections.beats(name)],
        to_review=sum(
            len(Connections.described(c)) for c in connections.changes(name, open_only=True)
        ),
    )


def _detail(connections: Connections, name: str) -> ConnectionDetail:
    """The connection's page (ADR 0069): every table and column of its last read structure,
    with what the owner's policy makes of each."""
    settings = connections.get(name)
    usage = connections.usage(name)
    policy = usage.policy
    schema = connections.schema(name)

    def key(table: str) -> str:
        return table.lower() if settings.kind == "sqlite" else table

    # SQLite ignores case in names: a choice kept as `wards` is the table `Wards`.
    out = frozenset(key(n) for n in policy.excluded_tables)
    off = frozenset(key(n) for n in policy.off_columns)
    waiting = frozenset(key(n) for n in policy.pending)

    tables = []
    for table in schema.tables if schema else []:
        full = table_name(table)
        readable = set(usage.usable.get(key(full), ()))
        state = _state(key(full), out, waiting, key(full) in usage.usable)
        columns = []
        for column in table.columns:
            named = f"{full}.{column.name}"
            shown = _state(key(named), off, waiting, column.name in readable)
            shown = "off" if shown == "excluded" else shown
            columns.append(ConnectionColumn(
                name=column.name, type=column.type, nullable=column.nullable,
                primary_key=column.primary_key, generated=bool(column.generated),
                comment=column.comment, state=shown))  # fmt: skip
        keys = [ConnectionForeignKey(columns=fk.columns, references=fk.references,
                                     table=f"{fk.schema_}.{fk.table}" if fk.schema_ else fk.table)
                for fk in table.foreign_keys]  # fmt: skip
        tables.append(ConnectionTable.model_validate({
            "name": full, "schema": table.schema_, "kind": table.kind, "rows": table.rows,
            "comment": table.comment, "reads": table.reads, "columns": columns,
            "foreign_keys": keys, "state": state}))  # fmt: skip
    kept = connections.samples(name)
    samples = None
    if kept is not None:
        taken, found = kept
        samples = ConnectionSamples(taken=taken, columns=[
            ConnectionSample(table=c.table, column=c.column, values=c.values, more=bool(c.more),
                             min=c.min, max=c.max, failed=c.failed)
            for c in found.columns])  # fmt: skip
    return ConnectionDetail(
        connection=_connection(connections, name),
        read=connections.read_at(name),
        sampling=policy.sampling,
        tables=tables,
        broken_joins=usage.broken_joins,
        notes=usage.notes,
        samples=samples,
        beats=[_access(connections, access) for access in connections.beats(name)],
        history=[
            StructureChange(
                id=c.id, found=c.found, changes=Connections.described(c), reviewed=c.reviewed
            )
            for c in connections.changes(name)
        ],
    )


UsageState = Literal["usable", "off", "excluded", "pending", "hidden"]


def _state(
    name: str, chosen_out: frozenset[str], pending: frozenset[str], usable: bool
) -> UsageState:
    """What the owner's policy makes of one table or column: left out by the owner, waiting for
    review, usable, or hidden by something else (a view over something hidden, say)."""
    if name in chosen_out:
        return "excluded"
    if name in pending:
        return "pending"
    return "usable" if usable else "hidden"


def _access(connections: Connections, access: BeatAccess) -> BeatConnectionAccess:
    """A beat's access, by each table's name as the catalog gives it: SQLite's are folded to
    lower case for the checker, and shown as the owner named them."""
    schema = connections.schema(access.connection)
    fold = connections.get(access.connection).kind == "sqlite"
    shown = {table_name(t).lower(): table_name(t) for t in schema.tables} if schema else {}

    def named(table: str) -> str:
        return shown.get(table.lower(), table) if fold else table

    return BeatConnectionAccess(
        beat=access.beat, connection=access.connection,
        tables=None if access.tables is None else [named(t) for t in access.tables],
        schemas=None if access.schemas is None else list(access.schemas),
        usable=sorted(named(t) for t in access.usable), notes=list(access.notes) or None,
    )  # fmt: skip


def _check(check: ShownCheck) -> DatabaseCheck:
    return DatabaseCheck(ok=check.ok, problems=check.problems, tables=check.tables,
                         notes=check.notes)  # fmt: skip


def _version(updated: str) -> datetime:
    """A page's `updated`, sent back: the row's exact save time, or 422 (never a 409 for a value
    that could never match)."""
    try:
        moment = datetime.fromisoformat(updated)
    except ValueError:
        moment = None
    if moment is None or moment.tzinfo is None:
        raise HTTPException(422, "updated: send back the page's `updated` as read")
    return moment


def _details_page(slug: str, shown: ShownDetails, news_changed: bool) -> BeatDetailsPage:
    return BeatDetailsPage(
        beat=slug,
        name=shown.name,
        description=shown.description,
        news=shown.news,
        sources=BeatSources.model_validate(shown.sources),
        entities=[BeatEntity.model_validate(e) for e in shown.entities],
        budget=BeatBudget.model_validate(shown.budget),
        updated=shown.updated.isoformat(),
        news_changed=news_changed,
    )


def _saved(shown: ShownSettings) -> datetime:
    if shown.updated is None:  # a stored row always has one (beats.updated is not null)
        raise HTTPException(500, f"{shown.slug}: the beat's row has no save time")
    return shown.updated


def _settings(root: Path) -> Settings:
    """The settings as they stand, for the page: secrets only ever as a hint."""
    rows = {row.key: row for row in current(root)}
    groups = []
    for group in GROUPS:
        fields = []
        for setting in group.fields:
            row = rows[setting.key]
            fields.append(SettingField(
                key=setting.key, label=setting.label, help=setting.help, secret=setting.secret,
                kind=setting.kind,
                options=[SettingOption(value=o.value, label=o.label) for o in setting.options]
                if setting.options else None,
                value=None if setting.secret else row.value,
                hint=hint(row.value, setting.key) if setting.secret and row.value else None,
                source=row.source,
            ))  # fmt: skip
        groups.append(SettingGroup(id=group.id, label=group.label, fields=fields))
    found = claude_code()
    return Settings(groups=groups, claude_code=ClaudeCodeStatus(installed=found.installed,
                                                                path=found.path))  # fmt: skip


class _OnFirstCall:
    """A model opened on its first call, so the API starts, and serves probes, without one."""

    def __init__(self, open_model: Callable[[], Model]) -> None:
        self._open = open_model

    def complete(self, task: ModelTask) -> ModelResult:
        return self._open().complete(task)


def _probe(session: ProbeSession, problems: list[str] | None = None) -> Probe:
    question = session.question
    return Probe(
        id=session.id,
        name=session.name,
        description=session.description,
        status=session.status,
        asked=session.asked,
        max_questions=MAX_QUESTIONS,
        answered=[
            ProbeAnswered(question=q.text, answer=q.answer)
            for q in session.questions
            if q.answer is not None
        ],
        question=None
        if question is None
        else ProbeQuestion(
            id=question.id,
            slot=question.slot,
            mode=question.mode,
            text=question.text,
            chips=list(question.chips),
        ),
        examples=[_example(e) for e in session.examples] if session.status == "reacting" else [],
        settings=[
            ProbeSetting(name=line.name, sentence=line.sentence, chosen=line.chosen)
            for line in setting_lines(session.profile)
        ],
        publishes_alone=(
            session.profile.settings is not None
            and session.profile.settings.approval == "auto_after_checks"
        ),
        slots=[
            ProbeSlot(
                name=line.slot,
                label=line.label,
                required=line.required,
                state=line.state,
                confidence=line.confidence,
                sentences=list(line.sentences),
            )
            for line in describe(session.profile)
        ],
        beat=session.beat,
        problems=[*session.problems, *(problems or [])],
    )


def _web_link(url: str | None) -> str | None:
    if url is None:
        return None
    scheme = url.strip().split(":", 1)[0].casefold()
    return url.strip() if scheme in ("http", "https") and "://" in url else None


def _example(example: Example) -> ProbeExample:
    """What the owner sees of an example: never what the profile made of it."""
    return ProbeExample(
        id=example.id,
        kind=example.kind,
        headline=example.headline,
        source=example.source,
        url=_web_link(example.url),  # scraped: only an http(s) link ever reaches the page
        published_at=example.published_at,
        excerpt=example.excerpt,
        reaction=example.reaction,
        reasons=list(example.reasons),
    )


def _research(research: ResearchStore, store: EvidenceStore, story_id: str) -> Research | None:
    """See `_read_research`. A row it can't read is left out (logged): it never costs the story."""
    try:
        return _read_research(research, store, story_id)
    except (KeyError, TypeError, AttributeError, ValueError) as exc:  # ValidationError too
        log.warning("research for %s is unreadable: %s", story_id, exc)
        return None


def _read_research(research: ResearchStore, store: EvidenceStore, story_id: str) -> Research | None:
    """The story's notes and outline (ADRs 0041, 0042), with a name for every id they cite:
    the outlet for evidence, the table and key for a record. Notes kept before corroboration
    was recorded read as not knowing whether it looked."""
    kept = research.get(story_id)
    if kept is None:
        return None
    # Only the known keys, with defaults for notes kept before a key existed: one odd row never
    # costs the whole story page.
    defaults: dict[str, Any] = {"sources": [], "summary": "", "dropped_quotes": [],
                                "corroborated": [], "corroboration_tried": None,
                                "questions": []}  # fmt: skip
    notes = None if kept.notes is None else {k: kept.notes.get(k, v) for k, v in defaults.items()}
    if notes is not None:  # an odd question is left out; the rest of the panel stays
        notes["questions"] = [q for q in notes["questions"] if isinstance(q, dict)
                              and isinstance(q.get("question"), str)
                              and isinstance(q.get("answered"), bool)]  # fmt: skip
    ids: list[str] = [s["id"] for s in (notes or defaults)["sources"]]
    ids += (notes or defaults)["corroborated"]
    ids += [v for p in (kept.outline or {}).get("points", []) for v in p["via"]]
    labels = {}
    for source_id in dict.fromkeys(ids):
        if source_id.startswith("data:"):
            labels[source_id] = source_id.removeprefix("data:").replace("/", " ")
            continue
        if source_id.startswith("q_"):  # its query and rows are in the story's data steps
            labels[source_id] = "database answer"
            continue
        stored = store.get(source_id)  # names only: never its trust, which is a beat's
        item = stored.item if stored else None
        labels[source_id] = (item.source or item.title or source_id) if item else source_id
    outline = None if kept.outline is None else {
        "lede": kept.outline.get("lede", ""), "points": kept.outline.get("points", [])
    }  # fmt: skip
    return Research.model_validate({"notes": notes, "outline": outline, "labels": labels})


def _data(home: Home, row: StoredStory, history: list[Any]) -> list[DataStep]:
    """The story's database steps (ADR 0071). Steps it can't read are left out (logged): they
    never cost the story page, as research doesn't."""
    checked = {q.id: q.rows_hash for q in row.frontmatter.queries or []}
    try:
        return [_data_step(step) for step in data_work(home, history, checked)]
    except Exception as exc:  # a bad row, a SQL it can't label: the page still loads
        log.warning("database steps for %s are unreadable: %s", row.frontmatter.id, exc)
        return []


def _data_step(step: Step) -> DataStep:
    """A database step for the desk (ADR 0071)."""
    shown = step.answer
    answer = None if shown is None else DataAnswer(
        id=shown.id, connection=shown.connection, sql=shown.sql,
        first_ran=_stamp(shown.first_ran) or "", last_ran=_stamp(shown.last_ran) or "",
        runs=shown.runs, columns=list(shown.columns), rows=[list(r) for r in shown.rows],
        more=shown.more, truncated=shown.truncated, scope=shown.scope,
        as_checked=shown.as_checked, changed_since=shown.changed_since,
        meanings=[DataMeaning(column=m.column, meaning=m.meaning, state=m.state)
                  for m in shown.meanings],
    )  # fmt: skip
    return DataStep.model_validate({"kind": step.kind, "text": step.text, "label": step.label,
                                    "at": _stamp(step.at) or "", "sql": step.sql,
                                    "tries": list(step.tries), "why": step.why,
                                    "answer": answer, "span": step.span,
                                    "rests_on": list(step.rests_on),
                                    "read_rows": step.read_rows})  # fmt: skip


def _summary(row: StoredStory, writing: bool = False) -> StorySummary:
    front = row.frontmatter
    review = front.review
    verdicts = Counter(c.verdict for c in front.claims)
    return StorySummary(
        id=front.id,
        beat=front.beat,
        type=front.type,
        status=front.status,
        headline=front.headline,
        dek=front.dek,
        created=_stamp(front.created) or "",
        outcome=review.outcome if review else None,
        claims=Verdicts.model_validate(
            {
                "pass": verdicts["pass"],
                "fail": verdicts["fail"],
                "needs_review": verdicts["needs_review"],
            }
        ),
        sources=len(front.sources),
        problems=list(review.problems) if review else [],
        needs_human=list(review.needs_human) if review else [],
        writing=writing,
        author=front.author or "agent",
    )


def _unrecorded(engine: Any, story_id: str) -> list[UnrecordedClaim]:
    """The story's claims the facts ledger couldn't keep (#263)."""
    return [UnrecordedClaim(position=u.position, at=u.at, error=u.error)
            for u in unrecorded(engine, story_id)]  # fmt: skip


def _fact_state(state: ClaimState) -> ClaimFactState:
    """A claim as the facts ledger holds it, for the story page (ADR 0074)."""

    def ref(fact: Any) -> FactRef:
        return FactRef(story_id=fact.story_id, position=fact.position, kind=fact.kind,
                       text=fact.text,
                       value=fact.value, valid_at=fact.valid_at,
                       state=fact.state)  # fmt: skip

    gone = state.retracted
    return ClaimFactState(
        position=state.position, kind=state.kind, entity=state.entity, attribute=state.attribute,
        value=state.value, valid_at=state.valid_at, state=state.state,
        superseded_by=ref(state.superseded_by) if state.superseded_by else None,
        retracted=FactRetraction(at=gone.at, by=gone.by, reason=gone.reason)
        if gone else None,
        history=[ref(f) for f in state.history],
    )  # fmt: skip


def _stamp(moment: datetime | None) -> str | None:
    if moment is None:
        return None
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
