"""The writer: turns a brief into a draft (spec: Writing quality). The strong model gets a
structured brief, never just a topic: story type, angle, the evidence and the beat's own data
records as untrusted data, our earlier coverage, and the beat's house style. Every claim it makes
must cite ids it was given; the schema enforces that. `revise` fixes only what the verifier
flagged. Quotes are not trusted here: the verifier checks each one against stored evidence.
"""

import re
from dataclasses import dataclass
from typing import Any

from newsroom_agents.desk import Coverage
from newsroom_agents.models import Model, ModelTask, Untrusted
from newsroom_agents.prompts import Prompt
from newsroom_agents.quotes import decode, quote_spans
from newsroom_connectors.facts import Record
from newsroom_memory.evidence import StoredEvidence
from newsroom_schema.story import QueryAnswer

TARGET_WORDS = {"breaking": 120, "follow_up": 200, "preview": 250, "recap": 300,
                "stat_feature": 300, "brief": 60}  # fmt: skip


@dataclass(frozen=True)
class AnswerRead:
    """A database answer as the writer reads it (ADR 0071): what it is and which rows it covers,
    then its rows, each value labelled by its column. The owner's data: given as data."""

    id: str  # q_<16 hex>
    text: str


@dataclass(frozen=True)
class Brief:
    beat: str
    story_type: str
    angle: str
    evidence: list[StoredEvidence]
    records: list[Record]  # rows from the beat's fact source for the story's entities
    coverage: list[Coverage]
    style: str  # the beat pack's style.md
    target_words: int = 0  # 0: the story type's default (TARGET_WORDS)
    template: str = ""  # the beat pack's story_types/<type>.md, if it has one
    # Model output about the material, kept with the story (ADRs 0041, 0042): rendered research
    # notes and the outline to write to. The writer gets them as data, never as instructions.
    notes: str = ""
    outline: str = ""
    # The perspective step's questions (ADR 0060, ADR 0061): what the story should answer. Model
    # output about scraped text, given to the notes and the outline as data.
    questions: tuple[str, ...] = ()
    # Database answers the story may cite (q_ ids, ADR 0071): what ran, never the rows, which
    # the verifier reads again from the owner's database before checking.
    answers: tuple[QueryAnswer, ...] = ()
    # Those answers' rows as read, for the writer to correct a claim from (ADR 0071); never
    # stored with the story, read again from the database each time
    read: tuple[AnswerRead, ...] = ()
    # Evidence the outline's needs found in memory (ADR 0077): ids among `evidence`, kept before
    # this story by this beat, labelled so, cited and checked like the rest
    remembered: frozenset[str] = frozenset()


@dataclass(frozen=True)
class DraftClaim:
    text: str
    via: tuple[str, ...]  # ev_ ids, data:<table>/<key> rows and q_ database answers


@dataclass(frozen=True)
class Draft:
    headline: str
    dek: str
    body: str
    claims: tuple[DraftClaim, ...]


class Writer:
    def __init__(
        self,
        model: Model,
        write_prompt: Prompt,
        revise_prompt: Prompt,
        edit_prompt: Prompt | None = None,
    ) -> None:
        self._model = model
        self._write = write_prompt
        self._revise = revise_prompt
        self._edit = edit_prompt

    def write(self, brief: Brief) -> Draft:
        if not brief.evidence and not brief.records:
            raise ValueError("a brief with no evidence or records has nothing to report from")
        task = ModelTask(
            name="writer.write",
            system=with_style(self._write.system, brief.style, brief.template),
            request=self._write.fill(
                beat=brief.beat, story_type=brief.story_type, target_words=str(target_words(brief))
            ),
            # The desk model wrote the angle after reading untrusted posts, so it's data too;
            # so are the notes and outline, which models wrote from the same material.
            data=(
                Untrusted("angle", brief.angle),
                *((Untrusted("notes", brief.notes),) if brief.notes else ()),
                *((Untrusted("outline", brief.outline),) if brief.outline else ()),
                *brief_material(brief),
            ),
            # Without a stored outline, the draft starts with its own (ADR 0024).
            schema=draft_schema(brief, outline=not brief.outline),
        )
        return parse_draft(self._model.complete(task).output)

    def revise(self, brief: Brief, draft: Draft, problems: list[str]) -> Draft:
        task = ModelTask(
            name="writer.revise",
            system=with_style(self._revise.system, brief.style, brief.template),
            request=self._revise.fill(
                beat=brief.beat, story_type=brief.story_type, target_words=str(target_words(brief))
            ),
            data=(
                Untrusted("draft", render_draft(draft)),
                Untrusted("problems", "\n".join(f"- {p}" for p in problems)),
                *brief_material(brief),
            ),
            schema=draft_schema(brief),
        )
        return parse_draft(self._model.complete(task).output)

    def edit(self, brief: Brief, draft: Draft, notes: list[str]) -> Draft:
        """Fix only the sentences the editor flagged (spec: Writing quality, the editor pass)."""
        if self._edit is None:
            raise ValueError("this writer has no edit prompt")
        task = ModelTask(
            name="writer.edit",
            system=with_style(self._edit.system, brief.style, brief.template),
            request=self._edit.fill(
                beat=brief.beat, story_type=brief.story_type, target_words=str(target_words(brief))
            ),
            data=(
                Untrusted("draft", render_draft(draft)),
                Untrusted("notes", "\n".join(f"- {n}" for n in notes)),
                *brief_material(brief),
            ),
            schema=draft_schema(brief),
        )
        return parse_draft(self._model.complete(task).output)


def target_words(brief: Brief) -> int:
    return brief.target_words or TARGET_WORDS.get(brief.story_type, 200)


def with_style(system: str, style: str, template: str = "") -> str:
    # The house style is the beat pack's own configuration (ADR 0005), so it is instructions;
    # minus any old "## Disclosure line" section: stories carry no disclosure (ADR 0038).
    house = house_style(style)
    out = f"{system}\n\nHouse style for this beat:\n\n{house}"
    return f"{out}\n\nTemplate for this story type:\n\n{template}" if template else out


_DISCLOSURE = re.compile(r"^##\s*Disclosure line\s*\n(.*?)(?=^##\s|\Z)", re.MULTILINE | re.DOTALL)


def house_style(style: str) -> str:
    """A style.md as the writer gets it: without any legacy "## Disclosure line" section.

    Packs made before ADR 0038 may still have one. Stories carry no disclosure, so the section
    is dropped and its text is never used."""
    match = _DISCLOSURE.search(style)
    if match is None:
        return style.strip()
    house = (style[: match.start()] + style[match.end() :]).strip()
    return re.sub(r"\n{3,}", "\n\n", house)


def evidence_block(e: StoredEvidence, remembered: bool = False) -> Untrusted:
    """One piece of evidence as an untrusted data block: what it is, how trusted, then its text.
    `remembered`: found in our memory, not with this story (ADR 0077), and said so."""
    memory = ", from our memory" if remembered else ""
    return Untrusted(
        e.id,
        f"[{e.item.kind}, {e.item.trust} trust, from {e.item.source or 'unknown'}, "
        f"{e.item.published_at.date() if e.item.published_at else 'undated'}{memory}]\n"
        f"{e.item.text}",
    )


def brief_material(brief: Brief) -> tuple[Untrusted, ...]:
    """The brief's evidence, records, database answers and coverage as untrusted data blocks,
    one per id."""
    evidence = [evidence_block(e, e.id in brief.remembered) for e in brief.evidence]
    records = [
        Untrusted(r.via, "\n".join(f"{k}: {v}" for k, v in r.fields.items() if v))
        for r in brief.records
    ]
    answers = [Untrusted(a.id, a.text) for a in brief.read]
    coverage = [Untrusted(c.story_id, _coverage_text(c)) for c in brief.coverage]
    return (*evidence, *records, *answers, *coverage)


def _unquoted(text: str) -> str:
    """`text` with every quoted span the verifier would see (any marks, across lines, and
    blockquotes) put as "[a quote]": our own past copy never hands on a quote."""
    decoded = decode(text)
    merged: list[list[int]] = []  # overlapping spans (a quote inside a blockquote) as one
    for start, end in quote_spans(decoded):
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    for start, end in reversed(merged):
        decoded = f"{decoded[:start]}[a quote]{decoded[end:]}"
    return decoded


def _coverage_text(c: Coverage) -> str:
    """One of our earlier stories as the writer sees it. The one a follow-up follows comes with
    what it reported, each claim dated, its quotes taken out: a quote is only ever from the
    evidence it was checked against, never from our own past copy (ADR 0077)."""
    text = f"[our story, {c.published}]\n{_unquoted(c.headline)}"  # any of ours: no quotes
    if not c.claims:
        return text
    lines = "\n".join(f"- {_unquoted(claim)}" for claim in c.claims)
    return f"{text}\nWhat it reported, each as of its date (background, never a source):\n{lines}"


def material_ids(brief: Brief) -> list[str]:
    """What a draft or an outline may cite: its evidence, records and database answers read."""
    return (
        [e.id for e in brief.evidence] + [r.via for r in brief.records] + [a.id for a in brief.read]
    )


def draft_schema(
    brief: Brief, outline: bool = False, citable: list[str] | None = None
) -> dict[str, Any]:
    """The answer's shape. A first draft starts with its outline (spec: Writing quality, the
    outline step): the lede and the order of the facts. It guides the draft and is never kept.
    `citable` narrows what claims may cite (humanize: only what the draft cited, ADR 0049)."""
    if citable is None:
        citable = list(dict.fromkeys(material_ids(brief)))
    plan = {
        "type": "object",
        "additionalProperties": False,
        "required": ["lede", "order"],
        "properties": {
            "lede": {"type": "string", "minLength": 1, "maxLength": 300},
            "order": {
                "type": "array",
                "minItems": 1,
                "maxItems": 8,
                "items": {"type": "string", "minLength": 1, "maxLength": 200},
            },
        },
    }
    shape: dict[str, Any] = {
        "type": "object",
        "additionalProperties": False,
        "required": ["headline", "dek", "body", "claims"],
        "properties": {
            "headline": {"type": "string", "minLength": 1, "maxLength": 140},
            "dek": {"type": "string", "minLength": 1, "maxLength": 300},
            "body": {"type": "string", "minLength": 1, "maxLength": 8000},
            "claims": {
                "type": "array",
                "minItems": 1,
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["text", "via"],
                    "properties": {
                        "text": {"type": "string", "minLength": 1, "maxLength": 400},
                        "via": {
                            "type": "array",
                            "items": {"enum": citable},
                            "minItems": 1,
                            "uniqueItems": True,
                        },
                    },
                },
            },
        },
    }
    if outline:  # first in the answer, so it's written before the story (asked for, not forced)
        shape["properties"] = {"outline": plan, **shape["properties"]}
    return shape


def parse_draft(out: dict[str, Any]) -> Draft:
    claims = tuple(DraftClaim(c["text"], tuple(c["via"])) for c in out["claims"])
    return Draft(out["headline"], out["dek"], out["body"], claims)


def render_draft(draft: Draft) -> str:
    claims = "\n".join(f"- {c.text} [{', '.join(c.via)}]" for c in draft.claims)
    return f"Headline: {draft.headline}\nDek: {draft.dek}\n\n{draft.body}\n\nClaims:\n{claims}"
