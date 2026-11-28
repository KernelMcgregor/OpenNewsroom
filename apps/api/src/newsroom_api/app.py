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
import threading
from collections import Counter
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, model_validator

from newsroom_agents.models import (
    Model,
    ModelError,
    ModelResult,
    Models,
    ModelTask,
    open_models,
)
from newsroom_agents.probe import REASONS, Prober
from newsroom_connectors import FactSourceError
from newsroom_core.beatpack import BeatPackError
from newsroom_core.beats import BeatLibrary, import_new_beats
from newsroom_core.home import Home
from newsroom_core.probe.examples import DryRun, Example, Sweep
from newsroom_core.probe.playback import describe
from newsroom_core.probe.profile import MAX_QUESTIONS
from newsroom_core.probe.session import ProbeError, ProbeSession, UnknownProbe
from newsroom_core.queue import Queue, QueueError, open_queue
from newsroom_core.storyfile import StoryFileError
from newsroom_memory.events import EventLog
from newsroom_memory.evidence import EvidenceStore
from newsroom_memory.ledger import StoredStory, StoryLedger
from newsroom_memory.probes import ProbeStore
from newsroom_schema.desk_api import (
    Approval,
    Beat,
    Event,
    Probe,
    ProbeExample,
    ProbeQuestion,
    ProbeSlot,
    Rejection,
    Source,
    StoryDetail,
    StorySummary,
    Verdicts,
)

LOCAL_HOSTS = ("localhost", "127.0.0.1")
# The desk's web app has its own port, so another local app on a common one (3000) is never
# trusted to approve.
WEB_PORT = 3210
WEB_ORIGINS = (f"http://localhost:{WEB_PORT}", f"http://127.0.0.1:{WEB_PORT}")
STATUSES = ("queued", "approved", "published", "rejected")
# What an approval or rejection can run into, as the CLI reports them: answered as 409, never 500.
ACTION_ERRORS = (QueueError, BeatPackError, FactSourceError, StoryFileError, OSError)

Status = Literal["queued", "approved", "published", "rejected", "all"]
log = logging.getLogger("newsroom.api")


class ApproveRequest(BaseModel):
    despite_problems: bool = False


class RejectRequest(BaseModel):
    reason: str = Field(min_length=1, max_length=500)


class ProbeStart(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    description: str = Field(default="", max_length=4000)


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
    library = BeatLibrary(home)
    # The first time this newsroom sees a pack folder, it becomes a beat (ADR 0034).
    import_new_beats(library, beats_dirs, warn=log.warning)
    store = EvidenceStore(home.engine)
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

    @app.get("/api/stories")
    def stories(
        status: Status = "queued", beat: str | None = None, limit: int = 100
    ) -> list[StorySummary]:
        statuses = STATUSES if status == "all" else (status,)
        rows = ledger.recent(statuses, beat=beat, limit=max(1, min(limit, 500)))
        return [_summary(row) for row in rows]

    @app.get("/api/stories/{story_id}")
    def story(story_id: str) -> StoryDetail:
        row = ledger.get(story_id)
        if row is None:
            raise HTTPException(404, f"no story {story_id}")
        sources = []
        for source in row.frontmatter.sources:
            stored = store.get(source.id)
            item = stored.item if stored else None
            sources.append(Source(
                id=source.id, url=source.url, kind=source.kind, trust=source.trust,
                outlet=item.source if item else None, title=item.title if item else None,
                published_at=_stamp(item.published_at) if item else None,
                text=item.text if item else None,
            ))  # fmt: skip
        trace = [Event(at=_stamp(e.at) or "", status=e.status, note=e.note)
                 for e in events.history(story_id)]  # fmt: skip
        return StoryDetail(
            summary=_summary(row),
            story=row.frontmatter.model_dump(mode="json", exclude_none=True),
            body=row.body,
            sources=sources,
            events=trace,
        )

    @app.post("/api/stories/{story_id}/approve")
    def approve(story_id: str, request: ApproveRequest) -> Approval:
        with one_at_a_time:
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

    @app.post("/api/stories/{story_id}/reject")
    def reject(story_id: str, request: RejectRequest) -> Rejection:
        with one_at_a_time:
            try:
                queue().reject(story_id, datetime.now(UTC), by=editor, reason=request.reason)
            except ACTION_ERRORS as exc:
                raise HTTPException(409, str(exc)) from exc
        return Rejection(status="rejected")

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

    def load(probe_id: str) -> ProbeSession:
        return ProbeSession.load(probes, library, prober(), probe_id, sweep=examples_sweep)

    @app.post("/api/probes")
    def start_probe(request: ProbeStart) -> Probe:
        """Draft a profile from the owner's name and description, with the first question."""
        with probe_step():
            session = ProbeSession.start(
                probes, library, prober(), request.name, request.description,
                sweep=examples_sweep,
            )  # fmt: skip
        try:
            with probe_step():
                session.next_question()
        except HTTPException:
            # The draft is saved: answer with it, no question yet, so the page keeps the probe
            # and can ask again (POST /api/probes/{id}/next).
            return _probe(session, ["The model couldn't write the first question; try again."])
        return _probe(session)

    @app.post("/api/probes/{probe_id}/next")
    def next_question(probe_id: str, request: NoFields) -> Probe:
        """Ask the next question again, after asking it failed."""
        with probe_step():
            session = load(probe_id)
            if session.status == "asking" and session.question is None:
                session.next_question()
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
            session.next_question()
        return _probe(session)

    @app.post("/api/probes/{probe_id}/enough")
    def enough(probe_id: str, request: NoFields) -> Probe:
        """The owner has had enough of this step: from the questions on to the example stories,
        from the example stories on to the playback."""
        with probe_step():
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
            session = load(probe_id)
            session.edit(request.slot, request.text)
        return _probe(session)

    @app.post("/api/probes/{probe_id}/confirm")
    def confirm_probe(probe_id: str, request: NoFields) -> Probe:
        """Save the beat, or say what stops it (`problems`, still in the playback)."""
        with probe_step():
            session = load(probe_id)
            session.confirm()
        return _probe(session)

    return app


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


def _summary(row: StoredStory) -> StorySummary:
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
    )


def _stamp(moment: datetime | None) -> str | None:
    if moment is None:
        return None
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
