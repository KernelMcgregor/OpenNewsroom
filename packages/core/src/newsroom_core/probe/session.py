"""A beat probe session (docs/beat-probe.md steps 1-4, example stories, playback and confirm;
ADR 0035, ADR 0036).

The loop: draft the profile from the owner's name and description, then ask one question at a
time about the slot an answer would change most (`profile.next_slot`), in a mode chosen here in
code, and update the profile from each answer. It stops when every required slot is settled,
after MAX_QUESTIONS, or when the owner says "enough". Then it shows example stories to react to
(`examples.find_examples`): each reaction proposes slot changes, only ever `inferred`, and can
only lower a source's trust; a reaction that contradicts an earlier answer brings one follow-up
question (one per probe) instead of overriding it. "Enough" again, and it plays the profile back
as plain sentences (`playback.describe`), takes the owner's edits, and on confirm saves the beat.

The session lives in the database (`probe_sessions`) between steps, so the web desk and the CLI
can drive the same loop. A step whose model call fails changes nothing.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

from newsroom_agents.probe import (
    REASONS,
    AskedQuestion,
    Mode,
    Prober,
    Reaction,
    apply_reaction,
    react_to_source,
)
from newsroom_agents.voice_draft import CHOICES, About, choice_for, settle
from newsroom_core.beatpack import BeatPackError
from newsroom_core.beats import BeatLibrary
from newsroom_core.ids import new_story_id, slugify
from newsroom_core.probe.examples import Example, Sweep, find_examples
from newsroom_core.probe.generate import ProfileError, save_profile
from newsroom_core.probe.profile import (
    FUNNEL,
    READY_CONFIDENCE,
    SlotName,
    has_value,
    next_slot,
    slot,
)
from newsroom_core.probe.settings import apply_settings, check_settings
from newsroom_memory.probes import ProbeRow, ProbeStore
from newsroom_schema import BeatProfile
from newsroom_schema.beat_profile import CustomVoice, Settings

Status = Literal["asking", "reacting", "playback", "confirmed"]
# A question's mode: the model's three, or "choice", a custom voice's question (ADR 0057).
QuestionMode = Mode | Literal["choice"]
# A question written ahead of time for this slot and mode, or None (see ProbeSession.upcoming).
Ready = Callable[[SlotName, Mode], AskedQuestion | None]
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
    mode: QuestionMode
    text: str
    chips: list[str]
    answer: str | None = None
    follow_up: bool = False  # asked because a reaction contradicted an earlier answer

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
        if self.follow_up:
            data["follow_up"] = True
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
            bool(data.get("follow_up", False)),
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
    examples: list[Example] = field(default_factory=list)
    # Finds the example stories; None: no examples, the questions lead straight to the playback.
    sweep: Sweep | None = field(default=None, repr=False)
    # From the last step (a confirm that failed, examples that couldn't be found); not stored.
    problems: list[str] = field(default_factory=list)

    @classmethod
    def start(
        cls,
        store: ProbeStore,
        library: BeatLibrary,
        prober: Prober,
        name: str,
        description: str,
        now: datetime | None = None,
        sweep: Sweep | None = None,
        settings: Settings | None = None,
    ) -> "ProbeSession":
        """Draft a profile from the owner's words and store the new session. `settings` are
        the owner's step-1 choices (ADR 0052): checked first, then put over the draft, so the
        probe asks only about what they left open. The beat's slug
        comes from its name and never clashes with a beat this newsroom has, or had. `sweep`
        finds example stories once the questions end (examples.DryRun); without one the
        questions lead straight to the playback."""
        now = now or datetime.now(UTC)
        name, description = " ".join(name.split()), description.strip()
        if not name:
            raise ProbeError("a beat needs a name")
        if len(name) > MAX_NAME or len(description) > MAX_TEXT:
            raise ProbeError(
                f"keep the name under {MAX_NAME} characters and the description under {MAX_TEXT}"
            )
        if settings is not None:
            check_settings(settings)  # before a model call: a bad setting costs nothing
        # A custom voice is drafted first: if its model call fails, nothing else was spent.
        voice = (
            prober.draft_voice(settings.voice_samples)
            if settings and settings.voice_samples
            else None
        )
        base = slugify(name)
        if base == "story" and "story" not in name.casefold():  # nothing to make a slug from
            base = "beat"
        profile = apply_settings(prober.draft(name, description, _free_slug(library, base)),
                                 settings)  # fmt: skip
        if voice is not None:
            custom = CustomVoice(style=voice.style, open=list(voice.open),
                                 fingerprint=voice.fingerprint.model_dump(mode="json"))  # fmt: skip
            profile = profile.model_copy(update={"custom_voice": custom})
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
            sweep=sweep,
        )
        store.add(session._row())
        return session

    @classmethod
    def load(
        cls,
        store: ProbeStore,
        library: BeatLibrary,
        prober: Prober,
        probe_id: str,
        sweep: Sweep | None = None,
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
            [Example.from_json(e) for e in row.examples],
            sweep,
        )

    @property
    def question(self) -> Question | None:
        """The question waiting for an answer, if any."""
        if self.status == "asking" and self.questions and self.questions[-1].answer is None:
            return self.questions[-1]
        return None

    @property
    def asked(self) -> int:
        """Questions the owner has answered, not counting a reaction's follow-up (it is
        extra to MAX_QUESTIONS)."""
        return sum(q.answer is not None and not q.follow_up for q in self.questions)

    def upcoming(self) -> tuple[SlotName, Mode] | None:
        """What would be asked next if the open question's slot were settled: so the next
        question can be written while the owner answers this one. A guess only:
        `next_question` uses it only if the answer leaves it the right question to ask."""
        question = self.question
        if self.status != "asking" or question is None:
            return None
        if question.mode == "choice":
            return None  # a custom voice's questions are code's: nothing to write ahead
        view = self.profile.model_copy(deep=True)
        slot = getattr(view, question.slot)
        # Settled for the guess only (this copy is thrown away): confirmed, and holding
        # something, since an empty slot is always asked again.
        slot.state, slot.confidence = "confirmed", 1.0
        if not has_value(view, question.slot):
            slot.value = "answered"
        saved, self.profile = self.profile, view
        try:
            # As if answered: one more question asked, the open one settled.
            name = self._next_slot()
        finally:
            self.profile = saved
        if name is None or name == question.slot:
            return None
        return name, mode_for(self.profile, name)

    def next_question(
        self, now: datetime | None = None, ready: Ready | None = None
    ) -> Question | None:
        """The open question, or a new one; None once there's nothing left to ask, which moves
        the session on to the example stories (or, with none, the playback). `ready` offers a
        question written ahead of time for a slot and mode; it's used only when it's exactly
        what would be asked now."""
        if self.status != "asking":
            return None
        if self.question is not None:
            return self.question
        voice_open = self._voice_open()
        if voice_open:  # what the voice's samples left open comes first, in code's words
            text, chips = CHOICES[voice_open[0]]
            question = Question(f"q{len(self.questions) + 1}", "audience_voice", "choice", text,
                                list(chips))  # fmt: skip
            self.questions.append(question)
            self._save(now)
            return question
        name = self._next_slot()
        if name is None:
            self._show_examples(now)
            return None
        mode = mode_for(self.profile, name)
        asked = (ready(name, mode) if ready else None) or self.prober.ask(self.profile, name, mode)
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
        if question.mode == "choice":  # a custom voice's question, settled here (ADR 0057)
            self._settle_voice(text)
            question.answer = text
            self._save(now)
            return
        # A tapped quick reply is the model's words: it never vouches for a source.
        typed = text.casefold() not in {chip.casefold() for chip in question.chips}
        self.profile = apply_settings(  # the owner's settings always win (ADR 0052)
            self.prober.update(
                self.profile,
                question.slot,
                question.text,
                text,
                question.id,
                typed=typed,
                offered=tuple(question.chips),
            )
        )
        question.answer = text
        if question.follow_up:  # settled: back to the example stories
            self.status = "reacting"
        self._save(now)

    def enough(self, now: datetime | None = None) -> None:
        """The owner has had enough of this step. Asking ("show me stories"): on to the example
        stories (back to them, from a follow-up). Reacting: on to the playback."""
        if self.status == "confirmed":
            raise ProbeError("this probe is already confirmed")
        if self.status == "asking":
            if self.question is not None:
                self.questions.pop()  # never answered, so never asked
            if not self.examples:
                self._show_examples(now)
                return
            self.status = "reacting"
        elif self.status == "reacting":
            self.status = "playback"
        self._save(now)

    def react(
        self,
        example_id: str,
        reaction: str,
        reasons: list[str],
        now: datetime | None = None,
    ) -> None:
        """The owner's reaction to one example story, with reasons from its fixed chips. The
        model proposes slot changes from it, applied as `inferred`; the trust rules are code's
        (they only lower trust). A reaction that contradicts an earlier answer leaves that
        answer's slot alone and, once per probe, asks a follow-up question. The same reaction
        again changes nothing."""
        if self.status != "reacting":
            raise ProbeError(f"this probe isn't showing example stories now ({self.status})")
        example = next((e for e in self.examples if e.id == example_id), None)
        if example is None:
            raise ProbeError(f"no example story {example_id}")
        chosen = _REACTIONS.get(reaction)
        if chosen is None:
            raise ProbeError(f"a reaction is cover, maybe or skip, not {reaction!r}")
        reasons = list(dict.fromkeys(reasons))
        wrong = [r for r in reasons if r not in REASONS[chosen]]
        if wrong:
            raise ProbeError(f"not a reason to {reaction}: {', '.join(wrong)}")
        if (example.reaction, example.reasons) == (chosen, reasons):
            return  # the same reaction again (a retry) changes nothing
        if example.reaction is not None:
            raise ProbeError(f"{example_id} already has a reaction; a reaction is final")
        # A custom voice's answers are settled in code like a step-1 setting (ADR 0057): a
        # reaction can't contradict them into a follow-up whose answer the voice would ignore.
        answers = [
            {"id": q.id, "slot": q.slot, "question": q.text, "answer": q.answer}
            for q in self.questions
            if q.answer is not None and q.mode != "choice"
        ]
        reading = self.prober.react(self.profile, example.story(), chosen, reasons, answers)
        note = chosen + (f": {', '.join(reasons)}" if reasons else "")
        keep: set[str] = set()
        follow_up = None
        if reading.contradicts is not None:
            contradicted = next(q for q in self.questions if q.id == reading.contradicts)
            keep.add(contradicted.slot)  # never a silent override of the owner's answer
            if reading.follow_up is not None and not any(e.follow_up for e in self.examples):
                follow_up = Question(
                    f"q{len(self.questions) + 1}",
                    contradicted.slot,
                    "edge_case",
                    reading.follow_up.text,
                    list(reading.follow_up.chips),
                    follow_up=True,
                )
        profile, _ = apply_reaction(
            self.profile, reading.changes, example.id, note, example.story(), frozenset(keep)
        )
        self.profile = apply_settings(
            react_to_source(profile, example.source_ref, chosen, reasons, example.id, note)
        )
        example.reaction, example.reasons = chosen, reasons
        if follow_up is not None:
            self.questions.append(follow_up)
            example.follow_up = follow_up.id
            self.status = "asking"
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
        # The owner's newer word on this slot replaces their step-1 setting for it (ADR 0052).
        # Unlike answer and react, no apply_settings afterwards: the settings this slot held are
        # dropped first, and the rest don't touch it.
        self.profile = self.prober.edit(_without_settings_for(self.profile, name), name, text, ref)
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

    def _show_examples(self, now: datetime | None) -> None:
        """Find the example stories and move on to them; with none, on to the playback with
        the reason noted. Never fails: a failed sweep or model falls back (examples.py)."""
        moment = now or datetime.now(UTC)
        if self.sweep is None:
            self.status = "playback"
            self._save(moment)
            return
        self.examples, self.problems = find_examples(self.prober, self.profile, self.sweep, moment)
        self.status = "reacting" if self.examples else "playback"
        if not self.examples:
            self.problems.append("No example stories to react to this time: on to the playback.")
        self._save(moment)

    def _voice_open(self) -> list[About]:
        """The custom voice's fields still to ask about, in order (answering one settles it)."""
        voice = self.profile.custom_voice
        return list(voice.open) if voice is not None else []

    def _settle_voice(self, text: str) -> None:
        voice = self.profile.custom_voice
        if voice is None or not voice.open:  # nothing left to settle: a stale question
            raise ProbeError("this voice question has nothing left to settle")
        about: About = voice.open[0]
        value = choice_for(about, text)
        if value is None:
            raise ProbeError("choose one (a choice on its own always works): "
                             + ", ".join(CHOICES[about][1]))  # fmt: skip
        settled = voice.model_copy(update={"style": settle(voice.style, about, value),
                                           "open": voice.open[1:]})  # fmt: skip
        self.profile = self.profile.model_copy(update={"custom_voice": settled})

    def _next_slot(self) -> SlotName | None:
        """profile.next_slot, leaving out slots already asked about MAX_PER_SLOT times."""
        counts: dict[str, int] = {}
        for q in self.questions:
            if q.mode != "choice":  # a voice question leaves the slot's audience to ask about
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
            [e.to_json() for e in self.examples],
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


_STATUSES: dict[str, Status] = {"asking": "asking", "reacting": "reacting",
                                 "playback": "playback", "confirmed": "confirmed"}  # fmt: skip
_REACTIONS: dict[str, Reaction] = {"cover": "cover", "maybe": "maybe", "skip": "skip"}


def _status(value: str) -> Status:
    if value not in _STATUSES:
        raise ProbeError(f"unknown probe status {value!r}")
    return _STATUSES[value]


# Which settings each slot holds (ADR 0052): an edit to the slot replaces them.
_SLOT_SETTINGS = {
    "editorial_line": ("editorial_line",),
    "thin_sourcing": ("single_source_briefs",),
    "volume_cadence": ("max_stories_per_day", "schedule", "fast_lane", "fast_lane_minutes"),
    # A preset or custom voice has its own line in the playback: an audience edit keeps it.
    "audience_voice": ("audience",),
}


def _without_settings_for(profile: BeatProfile, name: str) -> BeatProfile:
    if profile.settings is None or name not in _SLOT_SETTINGS:
        return profile
    kept = profile.settings.model_copy(update=dict.fromkeys(_SLOT_SETTINGS[name]))
    return profile.model_copy(update={"settings": kept})
