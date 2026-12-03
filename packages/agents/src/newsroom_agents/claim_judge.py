"""The claim judge (spec: Verification, claim routing; ADR 0016). One separate call per claim:
the model sees only the claim and the passages the story cites for it (evidence and data rows,
never web search results, ADR 0015), never the draft, so the writer's framing can't steer it.

Each passage goes in two blocks: `pN.about` (what it is, who published it, when: metadata from
the source, flattened so it can't fake another block) and `pN` (its text). The judge labels every
passage exactly once, supports, contradicts or silent, quoting the exact span it relies on.
Code then reads the answer strictly:
- a span may come from the passage's text, or from its about line when that line is trusted
  (an X post's handle and date, a data row's id): never from a feed's own title;
- a support counts as silent (it proves nothing) unless its span is in the passage and shares a
  number, or three real words (all, for a shorter claim), with the claim, and the passage
  holds every number the claim gives
  (a passage that supports all of a claim has all of its figures). With the beat's entities,
  who the span is about may come from a name or alias in the span or just before it (a quote
  after "Du Plessis said:", a nickname): those names' words count toward the three, but at
  least one shared word must be something other than a name (ADR 0029);
- a contradiction whose span isn't in the passage is unproven: kept apart, so the verifier sends
  the claim to a person (it never just disappears) while proven failures still fail it;
- a passage labelled twice or left out makes the answer unusable (ModelError).
A doubt is never read in the story's favour.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

from newsroom_agents.models import Model, ModelError, ModelTask, Untrusted
from newsroom_agents.prompts import Prompt
from newsroom_memory.entities import EntityIndex

Label = Literal["supports", "contradicts", "silent"]
MAX_ABOUT_CHARS = 120
# How far before a span a name still says who the span is about: the attribution that comes
# before a quote, or the sentence before a "he" (ADR 0029).
NAME_CONTEXT_CHARS = 300
MAX_NAMED = 30  # entities listed for the judge per claim
_WORD = re.compile(r"\d+|[^\W\d_]{4,}")
# Words too common to show a span is about the claim.
_COMMON = frozenset(
    [
        "about",
        "after",
        "again",
        "also",
        "been",
        "before",
        "being",
        "could",
        "does",
        "from",
        "have",
        "here",
        "into",
        "just",
        "more",
        "most",
        "much",
        "only",
        "other",
        "over",
        "said",
        "says",
        "same",
        "some",
        "such",
        "than",
        "that",
        "their",
        "them",
        "then",
        "there",
        "these",
        "they",
        "this",
        "those",
        "through",
        "very",
        "were",
        "what",
        "when",
        "where",
        "which",
        "while",
        "will",
        "with",
        "would",
        "your",
    ]
)


@dataclass(frozen=True)
class Passage:
    id: str  # an evidence id, or data:<table>/<key>
    header: str  # what it is and who published it, for attribution
    text: str
    published: datetime | None  # None for a data row: the fact source is current
    # The about line can be a span (who posted, when) only when it comes from records we trust:
    # an X post's handle and date from X. Never a feed's own title, and never a data row's id.
    about_quotable: bool = False
    about_chars: int = 0  # how much of the header to keep, when not MAX_ABOUT_CHARS


@dataclass(frozen=True)
class Judgement:
    labels: list["PassageLabel"]  # one per passage, in order
    unproven: tuple[str, ...]  # passages it said contradict, quoting words they lack


@dataclass(frozen=True)
class PassageLabel:
    id: str
    label: Label
    span: str  # exactly from the passage's text; "" when silent


class ClaimJudge:
    def __init__(
        self,
        model: Model,
        prompt: Prompt,
        name: str = "judge.claim",
        names: EntityIndex | None = None,
    ) -> None:
        self._model, self._prompt, self._name = model, prompt, name
        self._names = names  # the beat's entities, to tell who a span is about (ADR 0029)

    def judge(self, claim: str, passages: list[Passage]) -> Judgement:
        """A label for every passage, in order. Raises ModelError if the answer is unusable."""
        keys = [f"p{n}" for n in range(1, len(passages) + 1)]
        blocks = [Untrusted("claim", claim)]
        for key, p in zip(keys, passages, strict=True):
            blocks += [
                Untrusted(f"{key}.about", _flat(p.header, p.about_chars)),
                Untrusted(key, p.text),
            ]
        task = ModelTask(
            name=self._name,
            system=self._with_names(claim, passages),
            request=self._prompt.fill(),
            data=tuple(blocks),
            schema=_schema(keys),
        )
        answer = self._model.complete(task).output["labels"]
        answered = [item["id"] for item in answer]
        if sorted(answered) != sorted(keys):
            raise ModelError(f"{self._name}: the answer didn't label every passage exactly once")
        by_key = {item["id"]: item for item in answer}
        claim_words = _words(claim)
        labels, unproven = [], []
        for key, p in zip(keys, passages, strict=True):
            label: Label = by_key[key]["label"]
            span: str = by_key[key]["span"]
            text, about = _normal(p.text), _normal(_flat(p.header, p.about_chars))
            in_text = bool(span.strip()) and _normal(span) in text
            in_about = p.about_quotable and bool(span.strip()) and _normal(span) in about
            if label == "contradicts" and not (in_text or in_about):
                unproven.append(p.id)
                label = "silent"
            if label == "supports":
                if in_text:
                    relevant = _about(span, claim_words) or self._about_named(
                        span, claim_words, p.text
                    )
                    backed = relevant and _numbers_backed(claim, p, text)
                else:  # an about line proves who posted and when, and nothing else
                    backed = in_about and _who_when_only(claim, p)
                if not backed:
                    label = "silent"  # a span it can't show, about nothing in the claim, or short
            labels.append(PassageLabel(p.id, label, span if label != "silent" else ""))
        return Judgement(labels, tuple(unproven))

    def _with_names(self, claim: str, passages: list[Passage]) -> str:
        """The prompt, plus the names the beat's entities go by, for those the claim and its
        passages name (ADR 0029). Pack configuration, so instructions; never passage text."""
        if self._names is None:
            return self._prompt.system
        found = [m.entity_id for t in [claim, *(p.text for p in passages)]
                 for m in self._names.find_mentions(t)]  # fmt: skip
        lines = []
        for entity_id in list(dict.fromkeys(found))[:MAX_NAMED]:
            # One line each, whatever the pack's names hold.
            name, *others = (" ".join(f.split()) for f in self._names.forms(entity_id))
            lines.append(f"- {name}: also {', '.join(others)}" if others else f"- {name}")
        if not lines:
            return self._prompt.system
        return (f"{self._prompt.system}\n\nNames on this beat, from its editors (one person, "
                "organization or event per line):\n" + "\n".join(lines))  # fmt: skip

    def _about_named(self, span: str, claim_words: set[str], text: str) -> bool:
        """The span is about the claim once the people it refers to are known: the beat's
        entities named in the span or just before it lend their names' words. The span itself
        must still carry what the claim says: two of the claim's other words (its one, if it
        has only one). A name and a title lent from nearby are who, never what."""
        if self._names is None:
            return False
        flat = " ".join(_quotes(text).split())
        # Found case-insensitively in the text itself, so the window's offsets are the text's.
        found = re.search(re.escape(" ".join(_quotes(span).split())), flat, re.IGNORECASE)
        if found is None:
            return False
        context = flat[max(0, found.start() - NAME_CONTEXT_CHARS) : found.end()]
        named: set[str] = set()
        for mention in self._names.find_mentions(context):
            named |= self._name_words(mention.entity_id)
        direct = _words(span) & claim_words
        content = {w for w in claim_words - named if not w.isdigit()}
        if len(direct & content) < min(2, len(content)) or not direct & content:
            return False  # who without enough of what
        words = {w for w in claim_words if not w.isdigit()}
        return len(direct | (named & claim_words)) >= max(1, min(3, len(words)))

    def _name_words(self, entity_id: str) -> set[str]:
        assert self._names is not None
        return set().union(set(), *(_words(form) for form in self._names.forms(entity_id)))


def _flat(text: str, chars: int = 0) -> str:
    """One line, no brackets, capped: source metadata can't pose as another block or line."""
    return " ".join(text.replace("[", " ").replace("]", " ").split())[: chars or MAX_ABOUT_CHARS]


def _quotes(text: str) -> str:
    return text.replace(chr(0x2019), "'").replace(chr(0x2018), "'")


def _normal(text: str) -> str:
    return " ".join(_quotes(text).split()).casefold()


def span_rows(rows: Sequence[str], span: str) -> tuple[int, ...]:
    """Which of a database answer's rows (counted from 1) a span covers, matched as the judge
    matches it against the rows joined line by line (ADR 0071). Each row is given apart, so a
    value holding a line break never shifts the count. A span found in several places covers
    each; one the rows don't hold covers nothing."""
    want = _normal(span)
    if not want:
        return ()
    flat, bounds = "", []
    for n, row in enumerate(rows, 1):
        normal = _normal(row)
        if not normal:
            continue
        if flat:
            flat += " "
        bounds.append((len(flat), len(flat) + len(normal), n))
        flat += normal
    covered: set[int] = set()
    at = flat.find(want)
    while at != -1:
        covered |= {n for start, end, n in bounds if start < at + len(want) and at < end}
        at = flat.find(want, at + 1)
    return tuple(sorted(covered))


def _about(span: str, claim_words: set[str]) -> bool:
    """A span is about the claim when it shares a number with it, or three of its real words
    (all of them, for a claim with fewer): a name and a title alone are only its subject."""
    shared = _words(span) & claim_words
    words = {w for w in claim_words if not w.isdigit()}
    return any(w.isdigit() for w in shared) or len(shared) >= max(1, min(3, len(words)))


_MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
_NAMED_DATE = re.compile(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+"
                         r"(\d{1,2})\b(?:,?\s+(\d{4})\b)?", re.IGNORECASE)  # fmt: skip
_ISO_DATE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")


# Words a who-posted-when claim may use beyond its about line.
_POSTING = frozenset(["posted", "post", "posts", "wrote", "said", "says", "tweeted", "announced",
                      "account", "shared", "published"])  # fmt: skip
_MONTH_NAMES = ["january", "february", "march", "april", "may", "june", "july", "august",
                "september", "october", "november", "december"]  # fmt: skip
_FUNCTION = frozenset(["on", "at", "in", "from", "by", "the", "a", "an", "via"])


def _who_when_only(claim: str, p: Passage) -> bool:
    """Does the claim say only what the about line shows (who posted, when)?"""
    tokens = set(re.findall(r"[^\W_]+", _normal(claim)))  # every word, however short
    allowed = set(re.findall(r"[^\W_]+", _normal(_flat(p.header)))) | _POSTING | _FUNCTION
    if p.published is not None:  # only the post's own month, never another
        name = _MONTH_NAMES[p.published.month - 1]
        allowed |= {name, name[:3]} | ({"sept"} if p.published.month == 9 else set())
    left = {t for t in tokens if not t.isdigit()} - allowed
    return not left and _numbers_backed(claim, p, "")


def _numbers_backed(claim: str, p: Passage, shown: str) -> bool:
    """Every number the claim gives is in the passage's text, except a whole date (month and
    day, and year if given) that is the passage's own publish date: "posted Nov. 24". A date
    never stands in for a count."""
    text = claim
    if p.published is not None:
        when = p.published

        def own(month: int, day: int, year: int | None) -> bool:
            return (month, day) == (when.month, when.day) and year in (None, when.year)

        def named(m: re.Match[str]) -> str:
            year = int(m[3]) if m[3] else None
            return " " if own(_MONTHS.index(m[1][:3].casefold()) + 1, int(m[2]), year) else m[0]

        def iso(m: re.Match[str]) -> str:
            return " " if own(int(m[2]), int(m[3]), int(m[1])) else m[0]

        text = _ISO_DATE.sub(iso, _NAMED_DATE.sub(named, text))
    return _numbers(text) <= _numbers(shown)


def _numbers(text: str) -> set[int]:
    """Bare digit runs, thousands separators removed (1,200 is 1200)."""
    return {int(n) for n in re.findall(r"\d+", re.sub(r"(?<=\d),(?=\d{3}\b)", "", text))}


def _words(text: str) -> set[str]:
    return set(_WORD.findall(_normal(text))) - _COMMON


def _schema(keys: list[str]) -> dict[str, Any]:
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["labels"],
        "properties": {
            "labels": {
                "type": "array",
                "minItems": len(keys),
                "maxItems": len(keys),
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["id", "label", "span"],
                    "properties": {
                        "id": {"enum": keys},
                        "label": {"enum": ["supports", "contradicts", "silent"]},
                        "span": {"type": "string", "maxLength": 600},
                    },
                },
            }
        },
    }
