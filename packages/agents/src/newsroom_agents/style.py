"""Reading a beat's style.md: the house style is markdown the owner writes, with one `##`
section per subject (voice, rules, editorial line). Pack configuration, never scraped text."""

import re
from dataclasses import dataclass
from typing import Literal


def style_section(style: str, heading: str) -> str:
    """The text under one `## <heading>` of a style.md, up to the next `#` or `##` heading; ""
    if it has none. Headings match regardless of case, as owners write them."""
    pattern = rf"^##[ \t]*{re.escape(heading)}[ \t]*\r?\n(.*?)(?=^##?\s|\Z)"
    match = re.search(pattern, style, re.MULTILINE | re.DOTALL | re.IGNORECASE)
    return match.group(1).strip() if match else ""


def with_style_section(style: str, heading: str, body: str) -> str:
    """The style.md with one `## <heading>` section's text replaced, its heading kept as the
    owner wrote it; added at the end if it has none, removed if `body` is blank. Everything
    else is left exactly as it was (beat settings, ADR 0067)."""
    body = body.strip()
    pattern = rf"^##[ \t]*{re.escape(heading)}[ \t]*(?:\r?\n|\Z).*?(?=^##?\s|\Z)"
    match = re.search(pattern, style, re.MULTILINE | re.DOTALL | re.IGNORECASE)
    if match is None:
        return f"{style.rstrip()}\n\n## {heading}\n{body}\n" if body else style
    before, after = style[: match.start()], style[match.end() :]
    if not body:
        return before + after if after else before.rstrip() + "\n"
    title = match.group(0).splitlines()[0].rstrip()
    return f"{before}{title}\n{body}\n" + (f"\n{after}" if after else "")


@dataclass(frozen=True)
class VoiceFields:
    """The three lines a beat's `## Voice` may set (docs/beat-settings.md; ADR 0050). Each is
    None when the voice doesn't say; the writer still reads the whole section as prose."""

    point_of_view: Literal["first", "third"] | None
    formality: str | None  # free words: "plain", "conversational"
    opinion: Literal["none", "analysis", "opinion"] | None


# One line each: [ \t], never \s, so a field left empty can't take the next line as its value.
_FIELD = re.compile(
    r"^[ \t]*[-*]?[ \t]*(point of view|formality|opinion)[ \t]*:[ \t]*(\S.*?)[ \t]*$",
    re.IGNORECASE | re.MULTILINE,
)


def sets_voice_field(line: str) -> bool:
    """Would this line, under `## Voice`, set one of the three fields?"""
    return _FIELD.match(line) is not None


def voice_fields(style: str) -> VoiceFields:
    """`Point of view:`, `Formality:` and `Opinion:` under `## Voice`, read leniently: "first
    person" or "first", "third", and "none", "analysis" or "opinion"."""
    found = {
        k.casefold(): v.strip().rstrip(".")
        for k, v in _FIELD.findall(style_section(style, "Voice"))
    }
    pov_words = found.get("point of view", "").casefold()
    pov: Literal["first", "third"] | None = (
        "first"
        if pov_words.startswith("first")
        else "third"
        if pov_words.startswith("third")
        else None
    )
    opinion_words = found.get("opinion", "").casefold()
    opinion: Literal["none", "analysis", "opinion"] | None = next(
        (o for o in ("none", "analysis", "opinion") if opinion_words.startswith(o)), None
    )
    return VoiceFields(pov, found.get("formality") or None, opinion)


def label_for(fields: VoiceFields) -> Literal["Opinion", "Analysis"] | None:
    """The label a story in this voice carries (spec: Editorial control, labels). It says what
    kind of story it is, not how it was made (ADR 0038)."""
    if fields.opinion == "opinion":
        return "Opinion"
    if fields.opinion == "analysis":
        return "Analysis"
    return None
