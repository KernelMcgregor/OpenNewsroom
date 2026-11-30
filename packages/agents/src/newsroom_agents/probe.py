"""The beat probe's model tasks (docs/beat-probe.md, ADR 0035).

- probe.draft: fill every profile slot it can from the beat's name and the owner's description.
- probe.ask: one question about one slot, in a mode the caller chose in code, with quick replies.
- probe.update: the slots an answer (or the owner's correction of one slot) bears on.
- probe.classify: label example stories want / skip / unsure, each with the slot it bears on.
- probe.hypothetical: write labelled hypothetical examples from the profile, never news.
- probe.react: the slot changes an owner's reaction to an example suggests, and whether it
  contradicts an earlier answer (ADR 0036).

The owner's words, and the profile built from them, reach the model only as untrusted data.
Every answer is checked against a schema made from beat_profile.schema.json, then applied here in
code under the probe's trust rules, so the model can never:

- set a source's trust above medium, or confirm one: a source is confirmed (`confirmed_by`) only
  when the owner's own answer names its handle or URL literally, and high trust needs that;
- mark a handle or feed as seen: what the owner didn't type is `unverified`;
- change the beat's slug, or a slot the owner confirmed (except by the owner's own edit of it).

Example stories are scraped text (or model-written, for hypothetical ones): they too reach the
model only as untrusted data. A reaction's changes are only ever `inferred`; it never touches the
voice, the editorial line or the sources (code applies its trust rules, which only lower a
source's trust), and a change that copies a run of the example's words is dropped, so scraped text
never becomes the beat's news judgment.
"""

import json
import re
from copy import deepcopy
from dataclasses import dataclass
from typing import Any, Literal

from newsroom_agents.models import Models, ModelTask, Untrusted
from newsroom_agents.prompts import Prompt, load_prompt
from newsroom_agents.voice_draft import VoiceDraft, VoiceDrafter
from newsroom_schema import BeatProfile, load_schema
from newsroom_schema.beat_profile import (
    Evidence,
    ProfileEntity,
    ProfileSources,
    RssItem,
    XWatchlistItem,
)

Mode = Literal["open", "confirm", "edge_case"]

# The twelve slots, broad to narrow (docs/beat-probe.md, The beat profile).
SLOTS: tuple[str, ...] = (
    "name_pitch",
    "scope_in",
    "scope_out",
    "entities",
    "news_judgment",
    "story_types",
    "sources",
    "audience_voice",
    "editorial_line",
    "volume_cadence",
    "thin_sourcing",
    "fact_source",
)
LABELS: dict[str, str] = {
    "name_pitch": "Name and pitch",
    "scope_in": "What it covers",
    "scope_out": "What it leaves out",
    "entities": "Key people, groups and events",
    "news_judgment": "What counts as news",
    "story_types": "Story types",
    "sources": "Sources and trust",
    "audience_voice": "Audience and voice",
    "editorial_line": "Editorial line",
    "volume_cadence": "Volume and cadence",
    "thin_sourcing": "Single-source briefs",
    "fact_source": "Fact source",
}
# The value's shape for each slot, in beat_profile.schema.json.
_VALUE_DEFS = {
    "name_pitch": "NamePitch",
    "scope_in": "ScopeIn",
    "scope_out": "ScopeOut",
    "entities": "Entities",
    "news_judgment": "NewsJudgment",
    "story_types": "StoryTypes",
    "sources": "ProfileSources",
    "audience_voice": "AudienceVoice",
    "editorial_line": "EditorialLine",
    "volume_cadence": "VolumeCadence",
    "thin_sourcing": "ThinSourcing",
    "fact_source": "FactSource",
}
# A short question per slot, for when the model's runs long twice.
FALLBACK: dict[str, str] = {
    "name_pitch": "In one line, what is this beat about?",
    "scope_in": "What should this beat cover?",
    "scope_out": "What should this beat leave out?",
    "entities": "Which people, groups or events matter most here?",
    "news_judgment": "What makes something news on this beat?",
    "story_types": "Which kinds of stories do you want most?",
    "sources": "Whose word do you trust on this beat?",
    "audience_voice": "Who reads this beat, and how should it sound?",
    "editorial_line": "Does this beat take an editorial line, or stay neutral?",
    "volume_cadence": "How many stories a day, and how often should it check?",
    "thin_sourcing": "Can one trusted source be enough for a short brief?",
    "fact_source": "Is there a data source to check facts against?",
}


def _neutral(value: Any) -> bool:
    return isinstance(value, str) and (not value.strip() or "neutral" in value.casefold())


MODE_GUIDANCE: dict[str, str] = {
    "open": "Ask an open question: you have no good guess for this slot yet.",
    "confirm": "Confirm a guess: state the profile's current guess for this slot plainly and ask "
    "whether it's right (yes, no, or edit).",
    "edge_case": "Ask about an edge case: describe one specific, plausible situation at the "
    "boundary of this slot and ask whether it belongs.",
}
MAX_WORDS = 25
DESCRIPTION_REF = "description"


@dataclass(frozen=True)
class AskedQuestion:
    text: str
    chips: tuple[str, ...]


# Example stories (docs/beat-probe.md, Example stories to react to; ADR 0036).
Label = Literal["want", "skip", "unsure"]
Reaction = Literal["cover", "maybe", "skip"]
LABEL_VALUES: tuple[Label, ...] = ("want", "skip", "unsure")
# The fixed reason chips for each reaction: the only reasons an owner can give.
REASONS: dict[Reaction, tuple[str, ...]] = {
    "cover": ("Big news", "Right people", "Good source"),
    "maybe": ("Needs a second source", "Too early", "Better as a brief"),
    "skip": ("Off topic", "Not news", "Bad source", "Too minor"),
}
BAD_SOURCE = "Bad source"
# What a reaction may change: what's news and about whom. Never the name, the sources (code
# applies the trust rules), the voice or the editorial line (the writer reads them as
# instructions), the cadence or the fact source.
REACTABLE: tuple[str, ...] = (
    "scope_in",
    "scope_out",
    "entities",
    "news_judgment",
    "story_types",
    "thin_sourcing",
)
REACTION_CONFIDENCE = 0.8  # a tap is evidence, not the owner's words: never more sure than this
COPIED_WORDS = 6  # a change sharing this many words in a row with the example copies it
MAX_HEADLINE = 200
MAX_EXCERPT = 400


@dataclass(frozen=True)
class ExampleStory:
    """An example story as the model sees it: scraped (or model-written) text, so data only."""

    id: str
    kind: Literal["real", "hypothetical"]
    headline: str
    source: str | None = None
    excerpt: str | None = None
    published_at: str | None = None

    def data(self) -> dict[str, Any]:
        return {k: v for k, v in self.__dict__.items() if v is not None}

    def words(self) -> str:
        return f"{self.headline}\n{self.excerpt or ''}"


@dataclass(frozen=True)
class Labelled:
    label: Label
    slot: str


@dataclass(frozen=True)
class Imagined:
    """A hypothetical example: never news, always shown as hypothetical."""

    headline: str
    excerpt: str
    label: Label
    slot: str


@dataclass(frozen=True)
class ReactionReading:
    """What probe.react made of a reaction: slot proposals (not yet applied), the earlier
    answer it contradicts, if any (a question id), and the follow-up question to ask then."""

    changes: dict[str, Any]
    contradicts: str | None
    follow_up: AskedQuestion | None


@dataclass(frozen=True)
class ProbePrompts:
    draft: Prompt
    ask: Prompt
    update: Prompt
    classify: Prompt
    hypothetical: Prompt
    react: Prompt

    @property
    def all(self) -> tuple[Prompt, ...]:
        return (self.draft, self.ask, self.update, self.classify, self.hypothetical, self.react)


def load_probe_prompts() -> ProbePrompts:
    return ProbePrompts(
        load_prompt("probe-draft"),
        load_prompt("probe-ask"),
        load_prompt("probe-update"),
        load_prompt("probe-classify"),
        load_prompt("probe-hypothetical"),
        load_prompt("probe-react"),
    )


class Prober:
    """Drafting and updating use the strong model; phrasing a question, the small one."""

    def __init__(self, models: Models, prompts: ProbePrompts | None = None) -> None:
        self._models = models
        self._prompts = prompts or load_probe_prompts()

    @property
    def prompts(self) -> ProbePrompts:
        return self._prompts

    def draft_voice(self, samples: list[str]) -> VoiceDraft:
        """A custom voice from the owner's samples (voice-draft, ADR 0056), on the strong model.
        Its prompt isn't one of the probe's: it has its own evals."""
        return VoiceDrafter(self._models.strong, load_prompt("voice-draft")).draft(samples)

    def draft(self, name: str, description: str, slug: str) -> BeatProfile:
        """A profile from the owner's name and description: inferred where the model could
        guess, empty elsewhere. The owner's name is the beat's name; `slug` is its id."""
        task = ModelTask(
            name="probe.draft",
            system=self._prompts.draft.system,
            request=self._prompts.draft.fill(slots=_slot_list(SLOTS)),
            data=(Untrusted("beat_name", name), Untrusted("description", description)),
            schema=guess_schema(SLOTS, draft=True),
        )
        guesses = self._models.strong.complete(task).output
        profile = BeatProfile.model_validate(
            {s: {"state": "empty", "confidence": 0.0} for s in SLOTS}
        )
        evidence = Evidence(kind="description", ref=DESCRIPTION_REF)
        for slot, guess in guesses.items():
            if slot == "editorial_line" and _neutral(guess["value"]):
                continue  # neutral is the default, never a line the owner stated
            value = _clean(slot, guess["value"], profile, answer="", ref=None)
            if slot == "name_pitch":
                value = {"slug": slug, "display_name": _one_line(name), **value}
            _set(profile, slot, value, "inferred", float(guess["confidence"]), evidence)
        return profile

    def ask(self, profile: BeatProfile, slot: str, mode: Mode) -> AskedQuestion:
        """One question about `slot`, under MAX_WORDS words, with two or three quick replies. A
        question that runs long is asked for once more, then refused."""
        _known(slot)
        task = ModelTask(
            name="probe.ask",
            system=self._prompts.ask.system,
            request=self._prompts.ask.fill(
                slot=slot, label=LABELS[slot], mode=mode, mode_guidance=MODE_GUIDANCE[mode]
            ),
            data=(Untrusted("profile", _profile_data(profile)),),
            schema=ASK_SCHEMA,
        )
        chips: tuple[str, ...] = ()
        for _ in range(2):
            out = self._models.small.complete(task).output
            text = " ".join(out["text"].split())
            chips = tuple(" ".join(c.split()) for c in out["chips"])
            if len(text.split()) <= MAX_WORDS:
                return AskedQuestion(text, chips)
        # Long twice: a short question of our own, with the model's chips, never a dead end.
        return AskedQuestion(FALLBACK[slot], chips)

    def update(
        self,
        profile: BeatProfile,
        slot: str,
        question: str,
        answer: str,
        ref: str,
        typed: bool = True,
        offered: tuple[str, ...] = (),
    ) -> BeatProfile:
        """The profile after the owner's answer to a question about `slot`. Every slot the
        answer bears on is `asked`, with the answer as its evidence; confirmed slots stay.
        `typed` is False when the answer is a quick reply the owner tapped: the model wrote
        those words, so they never confirm a source. `offered` is the other text the model wrote
        for this question (its chips and the question itself): a source named there doesn't
        count as the owner's, even in an answer that edits a chip."""
        _known(slot)
        situation = f"The owner answered a question about the slot {slot} ({LABELS[slot]})."
        guesses = self._update(profile, situation, question, answer, SLOTS, required=False)
        after = profile.model_copy(deep=True)
        evidence = Evidence(kind="answer", ref=ref, text=answer)
        for name, guess in guesses.items():
            if getattr(after, name).state == "confirmed":
                continue  # the owner confirmed it in the playback: only their edit changes it
            value = _clean(name, guess["value"], after, answer=answer if typed else "", ref=ref,
                           offered=(question, *offered))  # fmt: skip
            _set(after, name, value, "asked", float(guess["confidence"]), evidence)
        return after

    def edit(self, profile: BeatProfile, slot: str, text: str, ref: str) -> BeatProfile:
        """The profile after the owner corrected one slot in the playback: that slot only,
        rewritten from their text, and confirmed."""
        _known(slot)
        situation = (
            f"The owner corrected what the profile says for the slot {slot} ({LABELS[slot]}). "
            "Their text replaces that slot's value."
        )
        line = f"What does the beat's {LABELS[slot].casefold()} come to?"
        guesses = self._update(profile, situation, line, text, (slot,), required=True)
        after = profile.model_copy(deep=True)
        value = _clean(slot, guesses[slot]["value"], after, answer=text, ref=ref)
        _set(after, slot, value, "confirmed", 1.0, Evidence(kind="answer", ref=ref, text=text))
        return after

    def classify(self, profile: BeatProfile, stories: list[ExampleStory]) -> dict[str, Labelled]:
        """Each example labelled want, skip or unsure by the profile as it stands, with the slot
        it bears on most. Examples the model leaves out, or ids it made up, get no label."""
        if not stories:
            return {}
        ids = [story.id for story in stories]
        task = ModelTask(
            name="probe.classify",
            system=self._prompts.classify.system,
            request=self._prompts.classify.fill(slots=_slot_list(SLOTS), count=str(len(ids))),
            data=(
                Untrusted("profile", _profile_data(profile)),
                Untrusted("examples", _stories_data(stories)),
            ),
            schema=classify_schema(ids),
        )
        out = self._models.small.complete(task).output
        labelled: dict[str, Labelled] = {}
        for item in out["labels"]:
            if item["id"] in ids and item["id"] not in labelled:
                labelled[item["id"]] = Labelled(item["label"], item["slot"])
        return labelled

    def hypothetical(self, profile: BeatProfile, spread: dict[Label, int]) -> list[Imagined]:
        """Hypothetical examples written from the profile: `spread` says how many of each
        label. They're never news, and are always shown as hypothetical."""
        count = sum(spread.values())
        if count <= 0:
            return []
        task = ModelTask(
            name="probe.hypothetical",
            system=self._prompts.hypothetical.system,
            request=self._prompts.hypothetical.fill(
                count=str(count),
                want=str(spread.get("want", 0)),
                skip=str(spread.get("skip", 0)),
                unsure=str(spread.get("unsure", 0)),
                slots=_slot_list(SLOTS),
            ),
            data=(Untrusted("profile", _profile_data(profile)),),
            schema=hypothetical_schema(count),
        )
        out = self._models.strong.complete(task).output
        return [
            Imagined(
                _one_line(item["headline"])[:MAX_HEADLINE],
                _one_line(item["excerpt"])[:MAX_EXCERPT],
                item["label"],
                item["slot"],
            )
            for item in out["examples"][:count]
        ]

    def react(
        self,
        profile: BeatProfile,
        story: ExampleStory,
        reaction: Reaction,
        reasons: list[str],
        answers: list[dict[str, str]],
    ) -> ReactionReading:
        """What the owner's reaction to an example suggests for the profile. `answers` are the
        owner's earlier answers ({id, slot, question, answer}): a reaction that contradicts one
        names it, with a follow-up question, instead of overriding it. Nothing is applied here:
        see `apply_reaction`."""
        unknown = [r for r in reasons if r not in REASONS[reaction]]
        if unknown:
            raise ValueError(f"not a reason for {reaction}: {', '.join(unknown)}")
        task = ModelTask(
            name="probe.react",
            system=self._prompts.react.system,
            # The reaction and its reasons are fixed chips, checked above: our own words.
            request=self._prompts.react.fill(
                reaction=reaction,
                reasons=", ".join(reasons) or "none given",
                slots=_slot_list(REACTABLE),
            ),
            data=(
                Untrusted("profile", _profile_data(profile)),
                Untrusted("answers", json.dumps(answers, indent=1, ensure_ascii=False)),
                Untrusted("example", json.dumps(story.data(), indent=1, ensure_ascii=False)),
            ),
            schema=react_schema(),
        )
        out = self._models.strong.complete(task).output
        known = {a["id"] for a in answers}
        contradicts = out.get("contradicts")
        follow_up = None
        raw = out.get("follow_up")
        if contradicts not in known:
            contradicts = None
        elif raw is not None:
            text = _one_line(raw["text"])
            if len(text.split()) <= MAX_WORDS:
                follow_up = AskedQuestion(text, tuple(_one_line(c) for c in raw["chips"]))
        return ReactionReading(dict(out.get("changes") or {}), contradicts, follow_up)

    def _update(
        self,
        profile: BeatProfile,
        situation: str,
        question: str,
        answer: str,
        slots: tuple[str, ...],
        required: bool,
    ) -> dict[str, Any]:
        task = ModelTask(
            name="probe.update",
            system=self._prompts.update.system,
            request=self._prompts.update.fill(situation=situation, slots=_slot_list(slots)),
            data=(
                Untrusted("profile", _profile_data(profile)),
                Untrusted("question", question),
                Untrusted("answer", answer),
            ),
            schema=guess_schema(slots, draft=False, required=required),
        )
        return self._models.strong.complete(task).output


ASK_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["text", "chips"],
    "properties": {
        "text": {"type": "string", "minLength": 1, "maxLength": 240},
        "chips": {
            "type": "array",
            "minItems": 2,
            "maxItems": 3,
            "items": {"type": "string", "minLength": 1, "maxLength": 60},
        },
    },
}


def guess_schema(slots: tuple[str, ...], draft: bool, required: bool = False) -> dict[str, Any]:
    """What the model may say about each slot: its value, in the profile's own shape, and how
    sure it is. Every slot is optional unless `required`, except a draft's pitch. The model
    never names the slug, marks a source confirmed or seen, or (in a draft) puts any source
    above medium trust; an update may clear a slot (but the name) with null."""
    defs = deepcopy(load_schema("beat_profile")["$defs"])
    defs["NamePitch"] = {
        "type": "object",
        "additionalProperties": False,
        "required": ["pitch"] if draft else ["display_name", "pitch"],
        "properties": {k: v for k, v in defs["NamePitch"]["properties"].items() if k != "slug"},
    }
    if draft:
        del defs["NamePitch"]["properties"]["display_name"]  # the owner named the beat
    trust = ["medium", "low"] if draft else ["high", "medium", "low"]
    sources = defs["ProfileSources"]["properties"]
    for kind in ("x_watchlist", "rss"):
        item = sources[kind]["items"]
        for flag in ("confirmed_by", "unverified"):
            item["properties"].pop(flag)
        item["properties"]["trust"] = {"enum": trust}
    defs["ProfileEntity"]["properties"].pop("unverified")
    properties = {}
    for slot in slots:
        value = _inline(defs[_VALUE_DEFS[slot]], defs)
        properties[slot] = {
            "type": "object",
            "additionalProperties": False,
            "required": ["value", "confidence"],
            "properties": {
                # The name always holds the beat's slug, so it's never cleared.
                "value": value
                if draft or slot == "name_pitch"
                else {"anyOf": [value, {"type": "null"}]},
                "confidence": {"type": "number", "minimum": 0, "maximum": 1},
            },
        }
    return {
        "type": "object",
        "additionalProperties": False,
        # A draft always pitches the beat, however thinly: the name slot carries the slug.
        "required": list(slots) if required else ["name_pitch"] if draft else [],
        "properties": properties,
    }


def classify_schema(ids: list[str]) -> dict[str, Any]:
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["labels"],
        "properties": {
            "labels": {
                "type": "array",
                "maxItems": 2 * len(ids),  # a repeat is ignored: the first label stands
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["id", "label", "slot"],
                    "properties": {
                        "id": {"enum": list(ids)},
                        "label": {"enum": list(LABEL_VALUES)},
                        "slot": {"enum": list(SLOTS)},
                    },
                },
            }
        },
    }


def hypothetical_schema(count: int) -> dict[str, Any]:
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["examples"],
        "properties": {
            "examples": {
                "type": "array",
                "minItems": 1,
                "maxItems": count,
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["headline", "excerpt", "label", "slot"],
                    "properties": {
                        "headline": {"type": "string", "minLength": 1, "maxLength": MAX_HEADLINE},
                        "excerpt": {"type": "string", "minLength": 1, "maxLength": MAX_EXCERPT},
                        "label": {"enum": list(LABEL_VALUES)},
                        "slot": {"enum": list(SLOTS)},
                    },
                },
            }
        },
    }


def react_schema() -> dict[str, Any]:
    """Slot proposals in the profile's own shapes, for the slots a reaction may change only
    (never cleared, no trust or confirmation flags), and the answer it contradicts, if any."""
    changes = guess_schema(REACTABLE, draft=True)
    changes["required"] = []
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["changes", "contradicts", "follow_up"],
        "properties": {
            "changes": changes,
            "contradicts": {"type": ["string", "null"], "maxLength": 40},
            "follow_up": {"anyOf": [ASK_SCHEMA, {"type": "null"}]},
        },
    }


def apply_reaction(
    profile: BeatProfile,
    changes: dict[str, Any],
    ref: str,
    note: str,
    story: ExampleStory,
    keep: frozenset[str] = frozenset(),
) -> tuple[BeatProfile, list[str]]:
    """The profile with a reaction's proposals applied, each `inferred` (never confirmed) and at
    most REACTION_CONFIDENCE sure, with the reaction as evidence (`ref` is the example's id,
    `note` the owner's reaction and chips). Slots in `keep`, outside REACTABLE, or confirmed are
    left alone. A proposal that copies a run of COPIED_WORDS words from the example is dropped:
    scraped text never becomes the beat's judgment. Returns the profile and the dropped slots."""
    after = profile.model_copy(deep=True)
    dropped = []
    evidence = Evidence(kind="reaction", ref=ref, text=note)
    for name, guess in changes.items():
        if name not in REACTABLE or name in keep or getattr(after, name).state == "confirmed":
            continue
        value = _clean(name, guess["value"], after, answer="", ref=None)
        before = getattr(after, name).model_dump(mode="json")["value"]
        if _copies(before, value, story.words()):
            dropped.append(name)
            continue
        confidence = min(float(guess["confidence"]), REACTION_CONFIDENCE)
        _set(after, name, value, "inferred", confidence, evidence)
    return after, dropped


def react_to_source(
    profile: BeatProfile,
    source: str | None,
    reaction: Reaction,
    reasons: list[str],
    ref: str,
    note: str,
) -> BeatProfile:
    """The trust rules for a reaction, in code (docs/beat-probe.md, Sources learn too). A reaction
    can only lower trust: "Bad source" on a skipped example puts its source down to low, if the
    beat watches it. Covering a post from an X account the beat doesn't watch adds it at medium,
    unverified. `source` is the example's X handle (with its @) or feed URL, if it has one."""
    if not source:
        return profile
    current = profile.sources.value
    data: dict[str, Any] = (
        current.model_dump(mode="json", exclude_none=True) if current is not None else {}
    )
    key = source.casefold()
    changed = False
    if reaction == "skip" and BAD_SOURCE in reasons:
        for kind, field in (("x_watchlist", "handle"), ("rss", "url")):
            for item in data.get(kind, []):
                if item[field].casefold() == key and item["trust"] != "low":
                    item["trust"], changed = "low", True
    watched = {w["handle"].casefold() for w in data.get("x_watchlist", [])}
    is_handle = re.fullmatch(r"@[A-Za-z0-9_]{1,15}", source) is not None
    if reaction == "cover" and is_handle and key not in watched:
        data.setdefault("x_watchlist", []).append(
            {"handle": source, "trust": "medium", "unverified": True}
        )
        changed = True
    if not changed:
        return profile
    after = profile.model_copy(deep=True)
    confidence = min(after.sources.confidence, REACTION_CONFIDENCE)
    _set(after, "sources", data, "inferred", confidence,
         Evidence(kind="reaction", ref=ref, text=note))  # fmt: skip
    return after


def _copies(before: Any, after: Any, text: str) -> bool:
    """Does a string `after` adds (one not already in `before`) share COPIED_WORDS words in a
    row with `text`?"""
    old = set(_strings(before))
    seen = _runs(text)
    return any(_runs(s) & seen for s in _strings(after) if s not in old)


def _strings(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for v in value.values() for s in _strings(v)]
    if isinstance(value, list):
        return [s for v in value for s in _strings(v)]
    return []


def _runs(text: str) -> set[tuple[str, ...]]:
    words = re.findall(r"[\w']+", text.casefold())
    return {tuple(words[i : i + COPIED_WORDS]) for i in range(len(words) - COPIED_WORDS + 1)}


def _stories_data(stories: list[ExampleStory]) -> str:
    return json.dumps([s.data() for s in stories], indent=1, ensure_ascii=False)


def _inline(schema: Any, defs: dict[str, Any]) -> Any:
    """The schema with every local $ref replaced by its definition, so it stands alone."""
    if isinstance(schema, dict):
        ref = schema.get("$ref")
        if isinstance(ref, str) and ref.startswith("#/$defs/"):
            return _inline(defs[ref.removeprefix("#/$defs/")], defs)
        return {k: _inline(v, defs) for k, v in schema.items() if k not in ("default",)}
    if isinstance(schema, list):
        return [_inline(v, defs) for v in schema]
    return schema


def mentions(text: str, source: str) -> bool:
    """Does the owner's text name this source literally: an X handle with its @ (any case), or a
    feed's URL, with or without its scheme?"""
    if source.startswith("@"):
        pattern = rf"(?<![A-Za-z0-9_]){re.escape(source)}(?![A-Za-z0-9_])"
        return re.search(pattern, text, re.IGNORECASE) is not None
    bare = re.sub(r"^https?://", "", source.casefold()).rstrip("/")
    # Not inside a longer address: "example.com/feed" doesn't name "example.com/feedback".
    pattern = rf"(?<![a-z0-9.-]){re.escape(bare)}(?![a-z0-9_/.-]*[a-z0-9_])"
    return bool(bare) and re.search(pattern, text.casefold()) is not None


def _clean(
    slot: str,
    value: Any,
    profile: BeatProfile,
    answer: str,
    ref: str | None,
    offered: tuple[str, ...] = (),
) -> Any:
    """The model's value under the probe's rules (see the module docstring). `answer` is the
    owner's own text for this update ("" for a draft), `ref` the id evidence will carry, and
    `offered` the model's own words the owner saw (a source named there isn't the owner's)."""
    if value is None:
        return None
    if slot == "name_pitch":
        current = profile.name_pitch.value
        if current is not None:
            value = {"display_name": current.display_name, **value, "slug": current.slug}
        return value
    if slot == "sources":
        return _clean_sources(value, profile.sources.value, answer, ref, offered)
    if slot == "entities":
        return _clean_entities(value, profile.entities.value, answer)
    return value


def _clean_sources(
    value: dict[str, Any],
    before: ProfileSources | None,
    answer: str,
    ref: str | None,
    offered: tuple[str, ...] = (),
) -> dict[str, Any]:

    def owner_named(source: str) -> bool:
        """In the owner's answer, and not something the model offered them to pick."""
        return (
            bool(answer)
            and mentions(answer, source)
            and not any(mentions(text, source) for text in offered)
        )

    out = dict(value)
    previous: dict[str, XWatchlistItem | RssItem] = {}
    for watched in (before.x_watchlist or []) if before else []:
        previous[watched.handle.casefold()] = watched
    for feed in (before.rss or []) if before else []:
        previous[feed.url.casefold()] = feed
    for kind, key in (("x_watchlist", "handle"), ("rss", "url")):
        if kind not in value:
            continue
        cleaned = []
        for raw in value[kind]:
            item: dict[str, Any] = {key: raw[key], "trust": raw["trust"]}
            old = previous.get(raw[key].casefold())
            if ref is not None and owner_named(raw[key]):
                item["confirmed_by"], item["unverified"] = ref, False  # the owner said so
            elif old is not None and old.confirmed_by and old.trust == raw["trust"]:
                item["confirmed_by"], item["unverified"] = old.confirmed_by, old.unverified
            else:
                item["unverified"] = old.unverified if old is not None else True
            if item["trust"] == "high" and "confirmed_by" not in item:
                item["trust"] = "medium"  # the model can't vouch for a source
            if item.get("unverified") is None:
                item.pop("unverified")
            cleaned.append(item)
        # A source the owner confirmed stays, unless they named it in this answer (to drop it):
        # the model alone never removes one.
        kept = {str(i[key]).casefold() for i in cleaned}
        for name, old in previous.items():
            if (
                isinstance(old, XWatchlistItem if kind == "x_watchlist" else RssItem)
                and old.confirmed_by
                and name not in kept
                and not mentions(answer, getattr(old, key))
            ):
                cleaned.append(old.model_dump(exclude_none=True))
        out[kind] = cleaned
    return out


def _clean_entities(
    value: list[dict[str, Any]], before: list[ProfileEntity] | None, answer: str
) -> list[dict[str, Any]]:
    seen = {h.casefold() for e in before or [] if not e.unverified for h in e.x_handles or []}
    cleaned = []
    for raw in value:
        handles = raw.get("x_handles") or []
        unknown = [h for h in handles if h.casefold() not in seen and not mentions(answer, h)]
        cleaned.append({**raw, "unverified": bool(unknown)})
    return cleaned


def _set(
    profile: BeatProfile,
    slot: str,
    value: Any,
    state: str,
    confidence: float,
    evidence: Evidence | None,
) -> None:
    """Replace one slot, validated as the profile's own model."""
    current = getattr(profile, slot)
    data = {
        "value": value,
        "state": state,
        "confidence": round(min(1.0, max(0.0, confidence)), 3),
        "evidence": [
            *(e.model_dump(exclude_none=True) for e in current.evidence or []),
            *([evidence.model_dump(exclude_none=True)] if evidence else []),
        ],
    }
    setattr(profile, slot, type(current).model_validate(data))


def _profile_data(profile: BeatProfile) -> str:
    """The profile as the model sees it: each slot's value, state and confidence."""
    view = {
        slot: {k: v for k, v in data.items() if k != "evidence"}
        for slot, data in profile.model_dump(mode="json", exclude_none=True).items()
        # The owner's choices (ADR 0052) and the custom voice drafted from them (ADR 0057): code
        # applies them, never the model, and the voice holds the owner's samples.
        if slot not in ("settings", "custom_voice")
    }
    return json.dumps(view, indent=1, ensure_ascii=False)


def _slot_list(slots: tuple[str, ...]) -> str:
    return "\n".join(f"- {s}: {LABELS[s]}" for s in slots)


def _known(slot: str) -> None:
    if slot not in LABELS:
        raise ValueError(f"no profile slot {slot!r}")


def _one_line(text: str) -> str:
    return " ".join(text.split())
