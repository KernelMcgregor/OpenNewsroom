"""The beat probe's model tasks (docs/beat-probe.md, ADR 0035).

- probe.draft: fill every profile slot it can from the beat's name and the owner's description.
- probe.ask: one question about one slot, in a mode the caller chose in code, with quick replies.
- probe.update: the slots an answer (or the owner's correction of one slot) bears on.

The owner's words, and the profile built from them, reach the model only as untrusted data.
Every answer is checked against a schema made from beat_profile.schema.json, then applied here in
code under the probe's trust rules, so the model can never:

- set a source's trust above medium, or confirm one: a source is confirmed (`confirmed_by`) only
  when the owner's own answer names its handle or URL literally, and high trust needs that;
- mark a handle or feed as seen: what the owner didn't type is `unverified`;
- change the beat's slug, or a slot the owner confirmed (except by the owner's own edit of it).
"""

import json
import re
from copy import deepcopy
from dataclasses import dataclass
from typing import Any, Literal

from newsroom_agents.models import Models, ModelTask, Untrusted
from newsroom_agents.prompts import Prompt, load_prompt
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


@dataclass(frozen=True)
class ProbePrompts:
    draft: Prompt
    ask: Prompt
    update: Prompt


def load_probe_prompts() -> ProbePrompts:
    return ProbePrompts(
        load_prompt("probe-draft"), load_prompt("probe-ask"), load_prompt("probe-update")
    )


class Prober:
    """Drafting and updating use the strong model; phrasing a question, the small one."""

    def __init__(self, models: Models, prompts: ProbePrompts | None = None) -> None:
        self._models = models
        self._prompts = prompts or load_probe_prompts()

    @property
    def prompts(self) -> ProbePrompts:
        return self._prompts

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
    }
    return json.dumps(view, indent=1, ensure_ascii=False)


def _slot_list(slots: tuple[str, ...]) -> str:
    return "\n".join(f"- {s}: {LABELS[s]}" for s in slots)


def _known(slot: str) -> None:
    if slot not in LABELS:
        raise ValueError(f"no profile slot {slot!r}")


def _one_line(text: str) -> str:
    return " ".join(text.split())
