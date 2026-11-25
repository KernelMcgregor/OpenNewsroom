"""The per-story pipeline (spec: Architecture). One candidate at a time:

    desk -> planned -> researched -> drafted -> verified/fixable (up to two revisions) -> queued

Every transition is logged with its reason, so a run can be replayed. A story always ends
`queued` for a person while the verifier is v1 (ADR 0008), whatever the beat's approval mode:
`approved` and `published` only ever come from a human action. A story still failing after two
revisions is queued as blocked, with the verifier's report in the story file's `review` block
(ADR 0009). If anything fails mid-run, the chain ends with a `rejected` event and no file is left.
The log also records sub-steps the spec's status list doesn't name (`fixable`, `revised`).
"""

import contextlib
import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from sqlalchemy import Engine

from newsroom_agents.desk import Coverage, Desk, DeskDecision
from newsroom_agents.models import Model
from newsroom_agents.prompts import load_prompt
from newsroom_agents.quotes import extract_quotes, quote_in
from newsroom_agents.scout import Candidate
from newsroom_agents.verifier import Verification, Verifier
from newsroom_agents.writer import Brief, Draft, Writer, split_style
from newsroom_connectors import FactSource, open_fact_source
from newsroom_core.beatpack import BeatPack
from newsroom_core.ids import new_story_id, slugify
from newsroom_core.storyfile import StoryFile, save_story
from newsroom_memory.events import EventLog
from newsroom_memory.evidence import EvidenceStore, StoredEvidence
from newsroom_memory.ledger import StoryLedger
from newsroom_schema import Story

MAX_REVISIONS = 2
DEFAULT_DISCLOSURE = "Researched and drafted with AI agents, checked by the newsroom's verifier."


@dataclass(frozen=True)
class Result:
    action: Literal["skipped", "queued", "blocked"]
    story_id: str | None
    path: Path | None
    verification: Verification | None
    reason: str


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
        stories_dir: Path,
    ) -> None:
        self.pack, self.facts, self.store, self.ledger = pack, facts, store, ledger
        self.events, self.desk, self.writer, self.verifier = events, desk, writer, verifier
        self.stories_dir = stories_dir

    @classmethod
    def open(
        cls, pack: BeatPack, engine: Engine, stories_dir: Path, small: Model, strong: Model
    ) -> "Pipeline":
        """A pipeline for one run. The fact source is opened fresh, so data is read as of now."""
        facts = open_fact_source(pack.root, pack.beat, pack.entities)
        return cls(
            pack,
            facts,
            EvidenceStore(engine),
            StoryLedger(engine),
            EventLog(engine),
            Desk(small, load_prompt("desk"), pack.beat.beat),
            Writer(strong, load_prompt("writer"), load_prompt("writer-revise")),
            Verifier(facts),
            stories_dir,
        )

    def process(self, candidate: Candidate, now: datetime) -> Result:
        if now.tzinfo is None:
            raise ValueError("pass a time with a time zone (UTC), not a naive datetime")
        now = now.astimezone(UTC).replace(microsecond=0)
        evidence = [e for e in map(self.store.get, candidate.evidence_ids) if e is not None]
        coverage, cited, threads = self._coverage(candidate.entities)
        decision = self.desk.decide(candidate, evidence, coverage, cited)
        if decision.action == "skip":
            self.events.record(_candidate_key(candidate), "rejected", now, reason=decision.reason)
            return Result("skipped", None, None, None, decision.reason)
        if not (decision.story_type and decision.angle):
            raise ValueError("the desk pitched a story without a type or angle")

        story_id = new_story_id(now)
        self.events.record(story_id, "planned", now, action=decision.action,
                           angle=decision.angle, reason=decision.reason,
                           follows=decision.follows)  # fmt: skip
        try:
            return self._write_and_check(story_id, now, candidate, decision, evidence, coverage,
                                         threads)  # fmt: skip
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
        threads: dict[str, str | None],
    ) -> Result:
        assert decision.story_type and decision.angle  # checked by the caller; for mypy
        log = self.events.record
        material = [e for e in evidence if e.id in decision.evidence_ids]
        records = [r for e in candidate.entities if (r := self.facts.get_entity(e)) is not None]
        brief = Brief(self.pack.beat.beat, decision.story_type, decision.angle, material,
                      records, coverage, self.pack.style)  # fmt: skip
        log(story_id, "researched", now, evidence=[e.id for e in material],
            records=[r.via for r in records])  # fmt: skip

        draft = self.writer.write(brief)
        log(story_id, "drafted", now, headline=draft.headline)
        by_id = {e.id: e for e in material}
        verification = self.verifier.verify(draft, by_id)
        for _ in range(MAX_REVISIONS):
            if verification.outcome != "fixable":
                break
            log(story_id, "fixable", now, problems=list(verification.problems))
            draft = self.writer.revise(brief, draft, list(verification.problems))
            log(story_id, "revised", now, headline=draft.headline)
            verification = self.verifier.verify(draft, by_id)
        blocked = verification.outcome != "pass"
        if not blocked:
            log(story_id, "verified", now)

        follows = decision.follows
        story = self._story(story_id, now, candidate, decision.story_type, draft, verification,
                            by_id, follows, threads.get(follows) if follows else None)  # fmt: skip
        path = self._path(now, draft.headline)
        save_story(story, path)
        saved = False
        try:
            self.ledger.save(story.frontmatter, story.body)
            saved = True
            log(story_id, "queued", now, outcome=verification.outcome, blocked=blocked,
                problems=list(verification.problems),
                human_reasons=list(verification.human_reasons),
                path=path.relative_to(self.stories_dir).as_posix())  # fmt: skip
        except Exception:
            # File, ledger row and queued event stand or fall together.
            path.unlink(missing_ok=True)
            if saved:
                self.ledger.delete(story_id)
            raise
        reason = "blocked: " + "; ".join(verification.problems) if blocked else decision.reason
        return Result("blocked" if blocked else "queued", story_id, path, verification, reason)

    def _coverage(
        self, entities: tuple[str, ...]
    ) -> tuple[list[Coverage], set[str], dict[str, str | None]]:
        """Our stories on these entities (newest first), the evidence they cite, their threads."""
        # No time window yet (spec: "the past N days"): the ledger is small until slice 5.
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
        threads = {s.frontmatter.id: s.frontmatter.thread for s in stories}
        return coverage, cited, threads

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
    ) -> StoryFile:
        cited = dict.fromkeys(ref for c in draft.claims for ref in c.via if ref in evidence)
        # Evidence a quote comes from is always a listed source, cited by a claim or not, so the
        # reader sees where every quote is from and approval re-checks against the same items.
        for quote in extract_quotes(f"{draft.headline}\n{draft.dek}\n{draft.body}"):
            cited |= dict.fromkeys(
                e for e, item in evidence.items() if quote_in(quote, [item.item.text])
            )
        _, disclosure = split_style(self.pack.style)
        data: dict[str, Any] = {
            "schema_version": 1,
            "id": story_id,
            "beat": self.pack.beat.beat,
            "type": story_type,
            "headline": draft.headline,
            "dek": draft.dek,
            "status": "queued",  # v1: a person approves every story (ADR 0008)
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
                for c in verification.claims
            ],
            "ai_disclosure": disclosure or DEFAULT_DISCLOSURE,
            "review": {
                "outcome": "pass" if verification.outcome == "pass" else "block",
                "problems": list(verification.problems),
                "needs_human": list(verification.human_reasons),
            },
        }
        if follows:
            data["related"] = [follows]
        if thread:
            data["thread"] = thread
        return StoryFile(Story.model_validate(data), f"\n{draft.body.strip()}\n")

    def _path(self, now: datetime, headline: str) -> Path:
        folder = self.stories_dir / now.strftime("%Y/%m/%d")
        slug = slugify(headline)
        path, n = folder / f"{slug}.md", 2
        while path.exists():
            path, n = folder / f"{slug}-{n}.md", n + 1
        return path


def _candidate_key(candidate: Candidate) -> str:
    """Events for a candidate the desk skipped, which never got a story id."""
    digest = hashlib.sha256("+".join(candidate.evidence_ids).encode()).hexdigest()[:16]
    return f"cand_{digest}"
