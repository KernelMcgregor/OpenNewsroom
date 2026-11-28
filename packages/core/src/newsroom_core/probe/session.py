"""A beat probe session (docs/beat-probe.md steps 1-4, playback and confirm; ADR 0035).

The loop: draft the profile from the owner's name and description, then ask one question at a
time about the slot an answer would change most (`profile.next_slot`), in a mode chosen here in
code, and update the profile from each answer. It stops when every required slot is settled,
after MAX_QUESTIONS, or when the owner says "enough"; then it plays the profile back as plain
sentences (`playback.describe`), takes the owner's edits, and on confirm saves the beat.

The session lives in the database (`probe_sessions`) between steps, so the web desk and the CLI
can drive the same loop. A step whose model call fails changes nothing.
"""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

from newsroom_agents.probe import Mode, Prober
from newsroom_core.beatpack import BeatPackError
from newsroom_core.beats import BeatLibrary
from newsroom_core.ids import new_story_id, slugify
from newsroom_core.probe.generate import ProfileError, save_profile
from newsroom_core.probe.profile import (
    FUNNEL,
    READY_CONFIDENCE,
    SlotName,
    has_value,
    next_slot,
    slot,
)
from newsroom_memory.probes import ProbeRow, ProbeStore
from newsroom_schema import BeatProfile

Status = Literal["asking", "playback", "confirmed"]
OPEN_BELOW = 0.3  # under this confidence a guess isn't worth confirming: ask openly
MAX_PER_SLOT = 2  # a slot is asked about twice at most; then the probe moves on
MAX_NAME = 80
MAX_TEXT = 4000  # a description, an answer or an edit


class ProbeError(ValueError):
    """A step that doesn't fit the session as it stands (answering after "enough", say)."""


class UnknownProbe(ProbeError):
    pass


@dataclass
class Question:
    id: str
    slot: SlotName
    mode: Mode
    text: str
    chips: list[str]
    answer: str | None = None

    def to_json(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "id": self.id,
            "slot": self.slot,
            "mode": self.mode,
            "text": self.text,
            "chips": list(self.chips),
        }
        if self.answer is not None:
            data["answer"] = self.answer
        return data

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> "Question":
        return cls(
            data["id"],
            data["slot"],
            data["mode"],
            data["text"],
            list(data["chips"]),
            data.get("answer"),
        )


def mode_for(profile: BeatProfile, name: SlotName) -> Mode:
    """Open when there's nothing worth confirming, confirm a middling guess, else probe the
    slot's edge (docs/beat-probe.md, step 3)."""
    current = slot(profile, name)
    if current.state == "empty" or not has_value(profile, name) or current.confidence < OPEN_BELOW:
        return "open"
    if current.confidence < READY_CONFIDENCE:
        return "confirm"
    return "edge_case"


@dataclass
class ProbeSession:
    id: str
    name: str
    description: str
    status: Status
    profile: BeatProfile
    questions: list[Question]
    beat: str | None
    created: datetime
    updated: datetime
    store: ProbeStore = field(repr=False)
    library: BeatLibrary = field(repr=False)
    prober: Prober = field(repr=False)
    problems: list[str] = field(default_factory=list)  # from the last confirm; not stored

    @classmethod
    def start(
        cls,
        store: ProbeStore,
        library: BeatLibrary,
        prober: Prober,
        name: str,
        description: str,
        now: datetime | None = None,
    ) -> "ProbeSession":
        """Draft a profile from the owner's words and store the new session. The beat's slug
        comes from its name and never clashes with a beat this newsroom has, or had."""
        now = now or datetime.now(UTC)
        name, description = " ".join(name.split()), description.strip()
        if not name:
            raise ProbeError("a beat needs a name")
        if len(name) > MAX_NAME or len(description) > MAX_TEXT:
            raise ProbeError(
                f"keep the name under {MAX_NAME} characters and the description under {MAX_TEXT}"
            )
        base = slugify(name)
        if base == "story" and "story" not in name.casefold():  # nothing to make a slug from
            base = "beat"
        profile = prober.draft(name, description, _free_slug(library, base))
        session = cls(
            "pr_" + new_story_id(now)[3:],
            name,
            description,
            "asking",
            profile,
            [],
            None,
            now,
            now,
            store,
            library,
            prober,
        )
        store.add(session._row())
        return session

    @classmethod
    def load(
        cls, store: ProbeStore, library: BeatLibrary, prober: Prober, probe_id: str
    ) -> "ProbeSession":
        row = store.get(probe_id)
        if row is None:
            raise UnknownProbe(f"no probe {probe_id}")
        return cls(
            row.id,
            row.name,
            row.description,
            _status(row.status),
            BeatProfile.model_validate(row.profile),
            [Question.from_json(q) for q in row.questions],
            row.beat,
            row.created,
            row.updated,
            store,
            library,
            prober,
        )

    @property
    def question(self) -> Question | None:
        """The question waiting for an answer, if any."""
        if self.status == "asking" and self.questions and self.questions[-1].answer is None:
            return self.questions[-1]
        return None

    @property
    def asked(self) -> int:
        """Questions the owner has answered."""
        return sum(q.answer is not None for q in self.questions)

    def next_question(self, now: datetime | None = None) -> Question | None:
        """The open question, or a new one; None once there's nothing left to ask, which moves
        the session to the playback."""
        if self.status != "asking":
            return None
        if self.question is not None:
            return self.question
        name = self._next_slot()
        if name is None:
            self.status = "playback"
            self._save(now)
            return None
        mode = mode_for(self.profile, name)
        asked = self.prober.ask(self.profile, name, mode)
        question = Question(
            f"q{len(self.questions) + 1}", name, mode, asked.text, list(asked.chips)
        )
        self.questions.append(question)
        self._save(now)
        return question

    def answer(self, question_id: str, text: str, now: datetime | None = None) -> None:
        """Update the profile from the owner's answer to the open question. The same answer to
        the last question again changes nothing (a retry, after the next question failed)."""
        text = _text(text, "an answer")
        last = self.questions[-1] if self.questions else None
        if (
            last is not None
            and self.question is None
            and (last.id, last.answer)
            == (
                question_id,
                text,
            )
        ):
            return
        if self.status != "asking":
            raise ProbeError(f"this probe isn't asking questions now ({self.status})")
        question = self.question
        if question is None or question.id != question_id:
            raise ProbeError(f"{question_id} isn't the question waiting for an answer")
        # A tapped quick reply is the model's words: it never vouches for a source.
        typed = text.casefold() not in {chip.casefold() for chip in question.chips}
        self.profile = self.prober.update(
            self.profile,
            question.slot,
            question.text,
            text,
            question.id,
            typed=typed,
            offered=tuple(question.chips),
        )
        question.answer = text
        self._save(now)

    def enough(self, now: datetime | None = None) -> None:
        """The owner has answered enough ("show me stories"): straight to the playback."""
        if self.status == "confirmed":
            raise ProbeError("this probe is already confirmed")
        if self.question is not None:
            self.questions.pop()  # never answered, so never asked
        self.status = "playback"
        self._save(now)

    def edit(self, name: str, text: str, now: datetime | None = None) -> None:
        """The owner corrected one line of the playback: that slot is rewritten from their text
        and confirmed."""
        if self.status != "playback":
            raise ProbeError(f"edits happen in the playback; this probe is {self.status}")
        if name not in FUNNEL:
            raise ProbeError(f"no profile slot {name!r}")
        text = _text(text, "an edit")
        refs = [e.ref for s in FUNNEL for e in slot(self.profile, s).evidence or []]
        ref = f"edit-{sum(r.startswith('edit-') for r in refs) + 1}"
        self.profile = self.prober.edit(self.profile, name, text, ref)
        self._save(now)

    def confirm(self, now: datetime | None = None) -> list[str]:
        """Confirm every slot and save the beat. Returns the problems that stop it, if any; then
        the session stays in the playback, unchanged, for the owner to fix them."""
        if self.status != "playback":
            raise ProbeError(f"only a playback can be confirmed; this probe is {self.status}")
        now = now or datetime.now(UTC)
        profile = self.profile.model_copy(deep=True)
        for name in FUNNEL:
            slot_value = getattr(profile, name)
            slot_value.state = "confirmed"
        if profile.name_pitch.value is not None:  # a beat may have taken the slug meanwhile
            slug = profile.name_pitch.value.slug
            if slug in self.library.known():
                profile.name_pitch.value.slug = _free_slug(self.library, slug)
        try:
            pack = save_profile(self.library, profile, now)
        except (ProfileError, BeatPackError) as exc:
            self.problems = list(exc.problems)
            return self.problems
        self.profile, self.status, self.beat, self.problems = (
            profile,
            "confirmed",
            pack.beat.beat,
            [],
        )
        self._save(now)
        return []

    def _next_slot(self) -> SlotName | None:
        """profile.next_slot, leaving out slots already asked about MAX_PER_SLOT times."""
        counts: dict[str, int] = {}
        for q in self.questions:
            counts[q.slot] = counts.get(q.slot, 0) + 1
        view = self.profile.model_copy(deep=True)
        for name, count in counts.items():
            if count >= MAX_PER_SLOT:
                getattr(view, name).state = "confirmed"  # next_slot never asks a confirmed slot
        return next_slot(view, len(self.questions))

    def _row(self) -> ProbeRow:
        return ProbeRow(
            self.id,
            self.name,
            self.description,
            self.status,
            self.profile.model_dump(mode="json", exclude_none=True),
            [q.to_json() for q in self.questions],
            self.beat,
            self.created,
            self.updated,
        )

    def _save(self, now: datetime | None) -> None:
        self.updated = now or datetime.now(UTC)
        self.store.save(self._row())


def _free_slug(library: BeatLibrary, base: str) -> str:
    """`base`, or base-2, base-3...: never a beat this newsroom has, or had and removed."""
    taken = set(library.known())
    if base not in taken:
        return base
    n = 2
    while f"{base}-{n}" in taken:
        n += 1
    return f"{base}-{n}"


def _text(text: str, what: str) -> str:
    text = text.strip()
    if not text:
        raise ProbeError(f"{what} can't be empty")
    if len(text) > MAX_TEXT:
        raise ProbeError(f"keep {what} under {MAX_TEXT} characters")
    return text


_STATUSES: dict[str, Status] = {"asking": "asking", "playback": "playback",
                                 "confirmed": "confirmed"}  # fmt: skip


def _status(value: str) -> Status:
    if value not in _STATUSES:
        raise ProbeError(f"unknown probe status {value!r}")
    return _STATUSES[value]
