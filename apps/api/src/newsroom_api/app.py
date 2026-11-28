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
"""

import logging
import threading
from collections import Counter
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from newsroom_connectors import FactSourceError
from newsroom_core.beatpack import BeatPackError, find_pack, load_beat
from newsroom_core.home import Home
from newsroom_core.queue import Queue, QueueError, open_queue
from newsroom_core.storyfile import StoryFileError, load_story
from newsroom_memory.events import EventLog
from newsroom_memory.evidence import EvidenceStore
from newsroom_memory.ledger import StoredStory, StoryLedger
from newsroom_schema.desk_api import (
    Approval,
    Beat,
    Event,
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


def create_app(
    home: Home,
    beats_dirs: tuple[Path, ...],
    editor: str = "editor (web)",
    hosts: tuple[str, ...] = LOCAL_HOSTS,
    docs: bool = False,
) -> FastAPI:
    app = FastAPI(title="newsroom desk", docs_url="/api/docs" if docs else None, redoc_url=None,
                  openapi_url="/api/openapi.json" if docs else None)  # fmt: skip
    app.add_middleware(CORSMiddleware, allow_origins=list(WEB_ORIGINS),
                       allow_methods=["GET", "POST"], allow_headers=["Content-Type"])  # fmt: skip
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(hosts))
    ledger = StoryLedger(home.engine)
    events = EventLog(home.engine)
    store = EvidenceStore(home.engine)
    one_at_a_time = threading.Lock()  # approvals and rejections: never two at once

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
        found: dict[str, Beat] = {}
        for folder in beats_dirs:
            for pack in sorted(folder.glob("*/beat.yaml")) if folder.is_dir() else []:
                try:
                    beat = load_beat(pack.parent).beat
                except BeatPackError:
                    continue  # a broken pack is `newsroom beat validate`'s to report
                found.setdefault(beat.beat, Beat(
                    beat=beat.beat, approval=beat.approval,
                    max_stories_per_day=beat.max_stories_per_day,
                    single_source_briefs=bool(beat.single_source_briefs),
                ))  # fmt: skip
        return list(found.values())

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
                # The beat comes from the story file, the source of truth, as in the CLI.
                beat = load_story(desk.path(story_id)).frontmatter.beat
                root = find_pack(beat, beats_dirs)
                if root is None:
                    raise QueueError(f"no beat pack {beat!r} on this machine")
                done = desk.approve(story_id, load_beat(root), datetime.now(UTC), by=editor,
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

    return app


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
