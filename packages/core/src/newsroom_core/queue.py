"""The approval queue (spec: Output format and publishers). A person moves a story past `queued`,
or the publish gate does for a clean story when the beat turns it on (ADR 0022), through the
same approve: approve re-verifies it against today's data (spec: Freshness) and publishes it to
the beat's publishers; reject marks it rejected, which frees its evidence for future stories. A
story the verifier still fails needs an explicit override, recorded with who gave it. Each
publish is logged as it happens; an approved story whose channels didn't all publish can be
approved again, which re-checks it and retries only those channels. One person at a time: two
simultaneous approvals aren't guarded against yet (the API and worker will need that).

The story's ledger row is the story (ADR 0033): every change is validated and saved there.
When a story goes live it is also exported as a markdown file to the home's `stories/`, the
portable copy other tools read; the export never feeds back into the row.
"""

import logging
import os
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import Engine

from newsroom_agents.verifier import ANSWER_NEEDS_HUMAN, Answer, Verification, Verifier
from newsroom_agents.writer import Draft, DraftClaim
from newsroom_connectors import open_fact_source
from newsroom_core.beatpack import BeatPack
from newsroom_core.home import Home
from newsroom_core.queries import BeatQueries
from newsroom_core.settings import redact
from newsroom_core.storyfile import StoryFile, StoryFileError, export_story, validate_story
from newsroom_memory.claims import Fact, FactLedger
from newsroom_memory.events import EventLog
from newsroom_memory.evidence import EvidenceStore
from newsroom_memory.ledger import StoryLedger
from newsroom_publishers.site_markdown import PublishError, SiteMarkdown
from newsroom_publishers.webhook import Webhook
from newsroom_publishers.x_thread import XCredentials, XThread, XThreadPartial
from newsroom_schema.story import QueryAnswer, Story

_log = logging.getLogger(__name__)


class QueueError(ValueError):
    pass


# Reads a beat's database answers again now (ADR 0071): BeatQueries(home, beat).recheck
RecheckAnswers = Callable[[str, list[QueryAnswer], datetime], dict[str, Answer]]


def open_queue(home: Home, warn: Callable[[str], None] = lambda note: None) -> "Queue":
    """The approval queue with the channels this machine is set up for: x_thread when the
    posting account's OAuth 1.0a keys are all set (ADR 0019), the webhook when WEBHOOK_URL and
    WEBHOOK_SECRET are (ADR 0020). A bad webhook setting is passed to `warn` and the channel
    left off, so the queue's other actions still work."""
    names = ("X_API_KEY", "X_API_SECRET", "X_ACCESS_TOKEN", "X_ACCESS_SECRET")
    keys = [os.environ.get(n, "").strip() for n in names]
    x_thread = XThread(XCredentials(*keys)) if all(keys) else None
    webhook = None
    url, secret = os.environ.get("WEBHOOK_URL", "").strip(), os.environ.get("WEBHOOK_SECRET", "")
    if url:
        try:
            webhook = Webhook(url, secret)
        except PublishError as exc:
            warn(f"webhook not set up: {exc}")

    def answers(beat: str, given: list[QueryAnswer], now: datetime) -> dict[str, Answer]:
        return BeatQueries(home, beat).recheck(given, now)

    return Queue(home.engine, home.stories, home.site, os.environ.get("NEWSROOM_SITE_URL"),
                 x_thread=x_thread, webhook=webhook, answers=answers)  # fmt: skip


# Who approves for the publish gate (ADR 0022): never a person, so never a person's story.
AUTO_APPROVER = "newsroom (auto)"


@dataclass(frozen=True)
class QueueItem:
    story_id: str
    headline: str
    created: datetime
    blocked: bool
    problems: list[str]
    needs_human: list[str]


@dataclass(frozen=True)
class Approval:
    published: list[str]
    failed: list[str]
    skipped: list[str]  # publishers the beat names that aren't set up
    errors: dict[str, str] = field(default_factory=dict)  # why each failed channel failed
    export: Path | None = None  # the markdown copy, once the story is live


class Queue:
    def __init__(
        self,
        engine: Engine,
        exports_dir: Path,
        site_dir: Path,
        site_url: str | None = None,
        x_thread: XThread | None = None,
        webhook: Webhook | None = None,
        answers: RecheckAnswers | None = None,
    ) -> None:
        self._exports = exports_dir
        # Reads a story's database answers again before approval (ADR 0071)
        self._answers = answers
        self._ledger = StoryLedger(engine)
        self._events = EventLog(engine)
        self._store = EvidenceStore(engine)
        self._facts = FactLedger(engine)  # what we've said, dated (ADR 0074)
        self._engine = engine
        self._publishers: dict[str, Any] = {"site_markdown": SiteMarkdown(site_dir, site_url)}
        if x_thread is not None:  # only with the posting account's keys (ADR 0019)
            self._publishers["x_thread"] = x_thread
        if webhook is not None:  # only with WEBHOOK_URL and WEBHOOK_SECRET (ADR 0020)
            self._publishers["webhook"] = webhook

    def pending(self) -> list[QueueItem]:
        items = []
        for story_id in self._ledger.ids_with_status("queued"):
            front = self.story(story_id).frontmatter
            review = front.review
            items.append(QueueItem(
                story_id, front.headline, front.created,
                blocked=review is not None and review.outcome == "block",
                problems=list(review.problems) if review else [],
                needs_human=list(review.needs_human) if review else [],
            ))  # fmt: skip
        return items

    def story(self, story_id: str) -> StoryFile:
        """The story as stored: its row is the source of truth (ADR 0033)."""
        row = self._ledger.get(story_id)
        if row is None:
            raise QueueError(f"no story {story_id}")
        return StoryFile(row.frontmatter, row.body)

    def approve(
        self, story_id: str, pack: BeatPack, now: datetime, by: str, despite_problems: bool = False
    ) -> Approval:
        now = _utc(now)
        story = self.story(story_id)
        status = story.frontmatter.status
        done = {n for n, c in (story.frontmatter.channels or {}).items() if c.status == "published"}
        # A retry: approved before, and a channel the beat names that's set up here hasn't gone out.
        waiting = [n for n in pack.beat.publish if n in self._publishers and n not in done]
        retry = status in ("approved", "published") and bool(waiting)
        if status != "queued" and not retry:
            raise QueueError(f"{story_id} is {status}, not queued")
        if story.frontmatter.author == "human":
            # A person's story (ADR 0046): a person's approval is the check. Nothing is
            # re-verified and nothing is overridden; its claims stay needs_review as saved.
            if by == AUTO_APPROVER:
                raise QueueError(f"{story_id} was written by a person: it publishes only on a "
                                 "person's approval, never through the publish gate")  # fmt: skip
            if status != "published":
                story = _with(story, status="approved")
            self._save(story)
            self._events.record(story_id, "approved", now, by=by, despite_problems=False,
                                outcome="unchecked", retry=retry, author="human")  # fmt: skip
            return self._publish(story_id, story, pack, now)
        check = self._reverify(story, pack, now)
        # Approval re-verifies with code only (no model here). Problems found when the story was
        # written, such as the claim judge's (ADR 0016), stay on the record. A retry of an
        # approval that already overrode them doesn't ask again.
        stored_block = (
            story.frontmatter.review is not None and story.frontmatter.review.outcome != "pass"
        )
        check = _with_stored(check, story)
        if check.outcome != "pass" and not despite_problems and not (retry and stored_block):
            self._events.record(story_id, "approval_refused", now, by=by,
                                problems=list(check.problems))  # fmt: skip
            raise QueueError(
                "the verifier still fails this story against today's data: "
                + "; ".join(check.problems)
                + " (approve with --despite-problems to override)"
            )
        # Approval checks with code only, so a claim code can't judge alone is no reason here;
        # one resting on a database answer the re-read now doubts is.
        doubted = [f"{c.text}: {'; '.join(c.problems)}" for c in check.claims
                   if c.verdict != "pass" and any(r.startswith("q_") for r in c.via)]  # fmt: skip
        if by == AUTO_APPROVER and (doubted or ANSWER_NEEDS_HUMAN in check.human_reasons):
            # The gate judged the pipeline's check; this re-read is newer. A claim it finds
            # needs a person (a database answer now resting on what isn't confirmed, say) keeps
            # the story for a person, never published alone (ADR 0022, ADR 0071).
            self._events.record(story_id, "approval_refused", now, by=by, problems=doubted)
            raise QueueError(f"{story_id}: re-read now, a claim needs a person: it can't "
                             "publish alone")  # fmt: skip
        override = check.outcome != "pass"  # reaching here while failing means an override
        if status == "published":  # live already: its record stays as the page shows it
            story = _with(story, status="approved")
        else:
            story = _with(story, status="approved", review=_review(check),
                          claims=_claims(check, story))  # fmt: skip
        self._save(story)
        self._events.record(story_id, "approved", now, by=by, despite_problems=override,
                            outcome=check.outcome, retry=retry)  # fmt: skip

        return self._publish(story_id, story, pack, now)

    def _publish(self, story_id: str, story: StoryFile, pack: BeatPack, now: datetime) -> Approval:
        """Post an approved story to the beat's channels, record each, and export it if live."""
        channels: dict[str, Any] = dict(
            story.frontmatter.model_dump(mode="json").get("channels") or {}
        )
        published, failed, skipped = [], [], []
        errors: dict[str, str] = {}
        went_out = self._went_out(story_id)  # what the log says was posted, row or no row
        for name in pack.beat.publish:
            publisher = self._publishers.get(name)
            if publisher is None:
                skipped.append(name)
                continue
            if channels.get(name, {}).get("status") == "published":
                continue  # a retry publishes only what didn't go out
            if name in went_out:  # posted, but the row never heard: record, don't repost
                channels[name] = went_out[name]
                published.append(name)
                continue
            earlier = channels.get(name, {})
            if earlier.get("status") == "failed" and earlier.get("remote_id"):
                failed.append(name)
                errors[name] = (f"{name} partly went out earlier (first post "
                                f"{earlier['remote_id']}): finish or delete it by hand; to post it "
                                f"again, run: newsroom queue clear-channel {story_id} "
                                f"{name}")  # fmt: skip
                continue
            try:
                # Rendered with the channels as they stand: x_thread links to the site's page.
                now_story = _with(story, channels=channels or None)
                result = publisher.publish(publisher.render(now_story.frontmatter, story.body))
            except (PublishError, OSError) as exc:
                channels[name] = {"status": "failed"}
                if isinstance(exc, XThreadPartial) and (exc.posted or exc.uncertain):
                    # Posts can't be taken back: remember them, so nothing reposts on its own.
                    channels[name]["remote_id"] = exc.posted[0] if exc.posted else "unconfirmed"
                failed.append(name)
                errors[name] = str(exc)
                self._events.record(story_id, "publish_failed", now, channel=name, error=str(exc),
                                    posted=getattr(exc, "posted", []))  # fmt: skip
                continue
            channels[name] = {"status": "published", "remote_id": result.remote_id,
                              "published_at": _stamp(now)}  # fmt: skip
            if result.url:
                channels[name]["url"] = result.url
            published.append(name)
            # Logged before the row is saved, so a live page is never unrecorded.
            self._events.record(story_id, "published", now, channel=name,
                                remote_id=result.remote_id, url=result.url,
                                published_at=_stamp(now))  # fmt: skip
        live = any(c.get("status") == "published" for c in channels.values())
        story = _with(story, status="published" if live else "approved", channels=channels or None)
        try:
            self._save(story)
        except Exception as exc:
            self._events.record(story_id, "save_failed", now, error=str(exc), channels=channels)
            raise
        if live:
            self._remember(story_id, story, now)
        export = None
        if live:
            # The portable copy; a failure here never undoes a publish that happened.
            try:
                export = export_story(story, self._exports)
            except (OSError, StoryFileError) as exc:
                self._events.record(story_id, "export_failed", now, error=str(exc))
        return Approval(published, failed, skipped, errors, export)

    def _remember(
        self, story_id: str, story: StoryFile, now: datetime, only_missing: bool = False
    ) -> None:
        """A story that went out: each claim kept in the facts ledger (ADR 0074), with its label
        from when it was written, so a newer fact on the same key closes the older one. When it
        was true is worked out in code, never by the model (`_said_at`). Only what agents wrote
        and the verifier checked: a person's claims never count as checked facts (ADR 0046).
        Kept once, so a retry adds nothing; a claim that fails is logged and the rest are still
        kept; nothing here undoes a publish that happened. A claim left out has no fact, so the
        consistency judge still reads it: the safe way round. `only_missing`: a retry (#263),
        never touching a claim already kept (one edited since it went out would only fail)."""
        front = story.frontmatter
        if front.author == "human":
            return
        kept = self._facts.of_stories([story_id]) if only_missing else {}
        for position in range(len(front.claims)):
            if (story_id, position) in kept:
                continue
            try:
                self._facts.record(self._fact(story_id, story, position, now), now)
            except Exception as exc:  # memory, never the publish: the page is live already
                # Its type only: a database error's text can carry its host, user or SQL, and
                # this is shown on the story page and in `queue show` (#263)
                self._events.record(story_id, "facts_failed", now, position=position,
                                    error=type(exc).__name__)  # fmt: skip
                # The detail for whoever runs the newsroom: the server's log, secrets masked
                _log.warning("%s claim %d not recorded: %s: %s", story_id, position,
                             type(exc).__name__, redact(str(exc))[:500])  # fmt: skip

    def record_facts(self, story_id: str, now: datetime) -> list[int]:
        """A story that went out, its claims recorded in the facts ledger again (#263): after a
        `facts_failed`, say. Each claim is kept once, so a claim already recorded is left as
        it is. The positions still unrecorded (a failure is logged again for each)."""
        from newsroom_core.fact_history import unrecorded  # it imports the ledger this uses

        now = _utc(now)
        story = self.story(story_id)
        front = story.frontmatter
        if not _went_live(front):
            raise QueueError(f"{story_id} is {front.status}: only a story that went out has "
                             "facts to record")  # fmt: skip
        if front.author == "human":
            raise QueueError(f"{story_id} was written by a person: its claims never count as "
                             "checked facts (ADR 0046)")  # fmt: skip
        self._remember(story_id, story, now, only_missing=True)
        return [u.position for u in unrecorded(self._engine, story_id)]

    def retract(self, story_id: str, position: int, now: datetime, by: str, reason: str) -> Fact:
        """Retract one claim of a story that went out (docs/memory.md, Corrections in memory;
        ADR 0074): never current again, so it never reaches the consistency judge or the writer
        as something to agree with, and what it alone had closed is current again. A claim with
        no fact yet (its story went out before the ledger) is recorded first. The story's copy
        isn't changed: correcting what was published is the corrections workflow. Recording,
        retracting and logging who and why are separate writes: a claim recorded first is
        current for a moment, and a log that fails leaves the retraction without its reason."""
        now = _utc(now)
        story = self.story(story_id)
        front = story.frontmatter
        if not _went_live(front):
            raise QueueError(f"{story_id} is {front.status}: only a claim of a story that went "
                             "out can be retracted (reject a queued story instead)")  # fmt: skip
        if front.author == "human":
            raise QueueError(f"{story_id} was written by a person: its claims never count as "
                             "checked facts, so there's nothing to retract (ADR 0046)")  # fmt: skip
        if not 0 <= position < len(front.claims):
            raise QueueError(f"{story_id} has no claim at position {position} (it has "
                             f"{len(front.claims)})")  # fmt: skip
        kept = self._facts.of_stories([story_id]).get((story_id, position))
        if kept is None:
            try:
                kept = self._facts.record(self._fact(story_id, story, position, now), now)
            except ValueError as exc:  # recorded already, differently, by another writer
                raise QueueError(f"{story_id}: {exc}") from exc
        if kept.text != front.claims[position].text:  # never retract another claim's fact
            raise QueueError(f"{story_id}: the fact kept for claim {position} isn't that claim")
        assert kept.id is not None
        if not self._facts.retract(kept.id, now):
            raise QueueError(f"{story_id} claim {position} is already retracted")
        self._events.record(story_id, "claim_retracted", now, position=position, by=by,
                            reason=reason, text=kept.text)  # fmt: skip
        retracted = self._facts.get(kept.id)
        assert retracted is not None
        return retracted

    def _fact(self, story_id: str, story: StoryFile, position: int, now: datetime) -> Fact:
        """A claim of a story that went out, as a fact. A claim published over a failing check
        keeps no key: retractable, but it never closes a fact the verifier did check."""
        front = story.frontmatter
        claim = front.claims[position]
        label = claim.fact if claim.verdict == "pass" else None
        return Fact(
            story_id=story_id, position=position, beat=front.beat, text=claim.text,
            kind=label.kind if label else "fact",
            entity=label.entity if label else None,
            attribute_key=label.attribute if label else None,
            value=label.value if label else None,
            valid_at=self._said_at(claim.via, front.created, now),
            evidence=tuple(claim.via),
        )  # fmt: skip

    def _said_at(self, via: list[str], written: datetime, now: datetime) -> datetime:
        """When a claim was true from: its newest evidence, when it became known, never after
        now; when the story was written, for a claim on the beat's data alone. The newest, not
        the oldest: a story citing old background beside today's news is today's news, never a
        late report. A publish time is the source's own metadata, untrusted: one set far back
        can make only a claim resting wholly on it look old, and one in the future reads as
        now."""
        times = [e.item.published_at for e in map(self._store.get, via)
                 if e is not None and e.item.published_at is not None]  # fmt: skip
        return min(max(times) if times else written, now)

    def export(self, story_id: str) -> Path:
        """Write a live story's markdown copy again (after an `export_failed`, say)."""
        story = self.story(story_id)
        if not any(c.status == "published" for c in (story.frontmatter.channels or {}).values()):
            raise QueueError(f"{story_id} hasn't gone live: only live stories are exported")
        return export_story(story, self._exports)

    def clear_channel(self, story_id: str, channel: str, now: datetime, by: str) -> None:
        """Forget a failed channel, so the next approval posts to it again. For a thread that
        partly went out: a person finishes or deletes it by hand first (ADR 0019). A channel
        that published can't be cleared: what readers saw stays on the record."""
        story = self.story(story_id)
        if story.frontmatter.status not in ("approved", "published"):
            raise QueueError(f"{story_id} is {story.frontmatter.status}: only an approved story's "
                             "channels can be cleared")  # fmt: skip
        channels = dict(story.frontmatter.model_dump(mode="json").get("channels") or {})
        state = channels.get(channel)
        if state is None:
            raise QueueError(f"{story_id} has no {channel} channel to clear")
        if state.get("status") != "failed":
            raise QueueError(f"{story_id}'s {channel} channel published: it stays on the record")
        del channels[channel]
        self._save(_with(story, channels=channels or None))
        self._events.record(story_id, "channel_cleared", _utc(now), by=by, channel=channel,
                            was=state)  # fmt: skip

    def reject(self, story_id: str, now: datetime, by: str, reason: str) -> None:
        story = self.story(story_id)
        front = story.frontmatter
        never_live = front.status == "approved" and not any(
            c.status == "published" for c in (front.channels or {}).values()
        )
        # A story waiting to be written (ADR 0044) can be let go too, freeing its evidence.
        if front.status not in ("queued", "ready_to_write") and not never_live:
            raise QueueError(f"{story_id} is {front.status}: only a queued story, one waiting "
                             "to be written, or an approved one that never went live, can be "
                             "rejected")  # fmt: skip
        self._save(_with(story, status="rejected"))
        self._events.record(story_id, "rejected", _utc(now), by=by, reason=reason)

    def _went_out(self, story_id: str) -> dict[str, dict[str, Any]]:
        """Channels the event log says were published, as channel states."""
        states: dict[str, dict[str, Any]] = {}
        for event in self._events.history(story_id):
            if event.status == "published" and event.note.get("channel"):
                state = {"status": "published", "remote_id": event.note.get("remote_id"),
                         "published_at": event.note.get("published_at")
                         or _stamp(event.at)}  # fmt: skip
                if event.note.get("url"):
                    state["url"] = event.note["url"]
                states[str(event.note["channel"])] = state
        return states

    def _reverify(self, story: StoryFile, pack: BeatPack, now: datetime) -> Verification:
        """The verifier again, with data read now, its database answers read again now, and
        the evidence the story cites."""
        facts = open_fact_source(pack.root, pack.beat, pack.entities)
        front = story.frontmatter
        beat_store = self._store.for_beat(front.beat)  # the beat's own trust (issue #22)
        evidence = {s.id: e for s in front.sources if (e := beat_store.get(s.id)) is not None}
        claims = tuple(DraftClaim(c.text, tuple(c.via)) for c in front.claims)
        draft = Draft(front.headline, front.dek or "", story.body.strip(), claims)
        return Verifier(facts).verify(draft, evidence, answers=self._read_again(front, now))

    def _read_again(self, front: Story, now: datetime) -> dict[str, Answer]:
        """The story's database answers read again now; with no way to read them here, every
        one is gone, so nothing resting on one is approved unread."""
        given = list(front.queries or [])
        if not given:
            return {}
        if self._answers is None:
            return {a.id: Answer(a.id, (), (), gone="its database can't be read here")
                    for a in given}  # fmt: skip
        return self._answers(front.beat, given, now)

    def _save(self, story: StoryFile) -> None:
        validate_story(story)
        self._ledger.save(story.frontmatter, story.body)


def _with(story: StoryFile, **changes: Any) -> StoryFile:
    data = story.frontmatter.model_dump(mode="json", exclude_none=True) | changes
    data = {k: v for k, v in data.items() if v is not None}
    return StoryFile(type(story.frontmatter).model_validate(data), story.body)


def _with_stored(check: Verification, story: StoryFile) -> Verification:
    """The re-verify, still failing with the stored review's problems if that review failed,
    and each claim no better than its stored verdict."""
    front = story.frontmatter
    stored = {(c.text, tuple(c.via)): c.verdict for c in front.claims}
    rank = {"pass": 0, "needs_review": 1, "fail": 2}
    claims = tuple(
        replace(
            c, verdict=max(c.verdict, stored.get((c.text, c.via), c.verdict), key=rank.__getitem__)
        )
        for c in check.claims
    )
    # The reasons a person was given (consistency flags, extractor doubts) stay on the record.
    stored_reasons = front.review.needs_human if front.review else []
    human = tuple(dict.fromkeys((*check.human_reasons, *stored_reasons)))
    if front.review is None or front.review.outcome == "pass":
        return replace(check, claims=claims, human_reasons=human)
    problems = tuple(dict.fromkeys((*front.review.problems, *check.problems)))
    return replace(check, outcome="block", claims=claims, problems=problems, human_reasons=human)


def _went_live(front: Any) -> bool:
    """Published, or approved with a channel that went out."""
    return front.status == "published" or (front.status == "approved" and any(
        c.status == "published" for c in (front.channels or {}).values()))  # fmt: skip


def _review(check: Verification) -> dict[str, Any]:
    # The file's review says pass or block: at approval, "fixable" can't go back to the writer,
    # so it means the same as block (still failing), and needs the override.
    return {
        "outcome": "pass" if check.outcome == "pass" else "block",
        "problems": list(check.problems),
        "needs_human": list(check.human_reasons),
    }


def _claims(check: Verification, story: StoryFile) -> list[dict[str, Any]]:
    """The re-checked claims, each keeping the fact label it was written with (ADR 0074): the
    same claim is the same text from the same sources (two such claims say the same, so share
    one label); approval never labels anew."""
    facts = {(c.text, tuple(c.via)): c.fact for c in story.frontmatter.claims if c.fact}
    out: list[dict[str, Any]] = []
    for c in check.claims:
        claim: dict[str, Any] = {"text": c.text, "verdict": c.verdict, "via": list(c.via)}
        if (fact := facts.get((c.text, tuple(c.via)))) is not None:
            claim["fact"] = fact.model_dump(mode="json")
        out.append(claim)
    return out


def _utc(moment: datetime) -> datetime:
    if moment.tzinfo is None:
        raise ValueError("pass a time with a time zone (UTC), not a naive datetime")
    return moment.astimezone(UTC).replace(microsecond=0)


def _stamp(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")
