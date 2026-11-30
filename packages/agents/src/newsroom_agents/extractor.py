"""Claim extraction (spec: Verification, check 1; ADR 0017). One call that sees only the copy and
splits it into atomic factual statements, each with the sentence it comes from, plus one
statement per quotation saying who said it. The claim judge then checks every statement against
the story's own sources, so a fact the writer didn't list as a claim, or a quote put in the wrong
mouth, can't slip through.

Code reads the answer strictly. It reports a gap when:
- a sentence it names isn't in the copy;
- any character of any sentence of the copy (code splits them, blockquote lines included) isn't
  covered by a named sentence or no-fact entry with a real word in it, so a one-letter entry or
  half of a merged sentence covers nothing;
- a number in a sentence isn't in a statement drawn from that sentence;
- a quotation (or blockquote) isn't in a statement drawn from the sentence that holds it.
Any gap goes to the person who approves.
"""

import re
from dataclasses import dataclass
from typing import Any

from newsroom_agents.models import Model, ModelTask, Untrusted
from newsroom_agents.prompts import Prompt
from newsroom_agents.quotes import extract_quotes

MAX_STATEMENTS = 60
_MARKER = re.compile(r"^(?:[-*+]|\d+[.)]|#{1,6})\s+")
_REAL = re.compile(r"\d|[^\W\d_]{4,}")  # an entry must hold a number or a real word to count
# Abbreviations a sentence doesn't end on.
_ABBREVIATIONS = frozenset(
    ["mr", "mrs", "ms", "dr", "st", "jr", "sr", "no", "vs", "gov", "rep", "sen", "prof", "gen",
     "lt", "col", "sgt", "jan", "feb", "mar", "apr", "jun", "jul", "aug", "sep", "sept", "oct",
     "nov", "dec", "inc", "co", "corp"]
)  # fmt: skip
_HEDGE = re.compile(
    r"\b(?:i think|i believe|i suspect|i'?m told|in my (?:view|opinion)|many (?:believe|say)|"
    r"some (?:believe|say)|it seems|reportedly|allegedly)\b",
    re.IGNORECASE,
)
_NAMED = re.compile(r"\s(?!I\b|I'm\b|I've\b)[A-Z][\w'\u2019-]+")  # a capital past the first word
_DIGIT = re.compile(r"\d")
_END = re.compile("[.!?][\"\u201d\u2019')\\]]*(?=\\s)")


@dataclass(frozen=True)
class Statement:
    text: str
    sentence: str  # exactly from the copy


@dataclass(frozen=True)
class Extraction:
    statements: list[Statement]
    gaps: list[str]  # why the extraction can't be trusted to be complete; empty when it can


class ClaimExtractor:
    def __init__(self, model: Model, prompt: Prompt) -> None:
        self._model, self._prompt = model, prompt

    def extract(self, copy: str) -> Extraction:
        task = ModelTask(
            name="extract.claims",
            system=self._prompt.system,
            request=self._prompt.fill(),
            data=(Untrusted("copy", copy),),
            schema=_SCHEMA,
        )
        out = self._model.complete(task).output
        statements = [Statement(st["statement"], st["sentence"]) for st in out["statements"]]
        named = [st.sentence for st in statements] + list(out["no_facts"])
        normal_copy = _normal(copy)
        gaps = [f'names a sentence the copy doesn\'t have: "{n[:80]}"'
                for n in named if _normal(n) not in normal_copy]  # fmt: skip
        # The opinion rule's backstop (ADR 0050): a hedged sentence that names someone or a
        # number and was filed as opinion may hide a claim, so a person checks it.
        hedged = [n for n in out["no_facts"]
                  if _HEDGE.search(n) and (_NAMED.search(n) or _DIGIT.search(n))]  # fmt: skip
        gaps += [f'filed a hedged sentence that names someone or a number as opinion: "{n[:80]}"'
                 for n in hedged]  # fmt: skip
        entries = [_normal(n) for n in named if _REAL.search(n)]
        drawn = [(_normal(st.sentence), _normal(st.text)) for st in statements]
        for sentence in sentences(copy):
            ns = _normal(sentence)
            if not _covered(ns, entries):
                gaps.append(f'skipped part of the sentence "{sentence[:80]}"')
                continue
            said = " ".join(text for sent, text in drawn if sent in ns or ns in sent)
            missing = _numbers(ns) - _numbers(said)
            if missing:
                gaps.append(f'left {", ".join(map(str, sorted(missing)))} in "{sentence[:60]}" '
                            "out of every statement")  # fmt: skip
        for quote in [*extract_quotes(copy), *_blockquotes(copy)]:
            nq = _normal(quote).rstrip(",.")
            if not any(nq in text and nq in sent for sent, text in drawn):
                gaps.append(f'gave no speaker for the quote "{quote[:60]}"')
        return Extraction(statements, gaps)


def sentences(copy: str) -> list[str]:
    """The copy's sentences: each line on its own (headline, dek, paragraphs), split after . ! ?
    unless the word before is a known abbreviation or a single letter."""
    found = []
    for line in (ln.strip() for ln in copy.splitlines()):
        line = line.removeprefix(">").strip()  # a blockquote line is a sentence too
        line = _MARKER.sub("", line)  # list bullets, numbers and headings aren't copy
        if not line:
            continue
        start = 0
        for match in _END.finditer(line):
            before = line[start : match.start()]
            word = before.rsplit(" ", 1)[-1].casefold()
            if word in _ABBREVIATIONS or len(word) == 1:
                continue
            found.append(line[start : match.end()].strip())
            start = match.end()
        if line[start:].strip():
            found.append(line[start:].strip())
    return found


def _covered(sentence: str, entries: list[str]) -> bool:
    """Is every non-space character of the sentence inside some named entry?"""
    if any(sentence in e for e in entries):
        return True
    hit = [ch.isspace() for ch in sentence]
    for entry in entries:
        start = sentence.find(entry)
        while start != -1:
            hit[start : start + len(entry)] = [True] * len(entry)
            start = sentence.find(entry, start + 1)
    return all(hit)


def _blockquotes(copy: str) -> list[str]:
    return [ln.strip().removeprefix(">").strip() for ln in copy.splitlines()
            if ln.strip().startswith(">") and ln.strip().removeprefix(">").strip()]  # fmt: skip


def _numbers(text: str) -> set[int]:
    return {int(n) for n in re.findall(r"\d+", re.sub(r"(?<=\d),(?=\d{3}\b)", "", text))}


def _normal(text: str) -> str:
    text = text.replace(chr(0x2019), "'").replace(chr(0x2018), "'")
    text = text.replace(chr(0x201C), '"').replace(chr(0x201D), '"')
    return " ".join(text.split()).casefold()


_TEXT: dict[str, Any] = {"type": "string", "minLength": 1, "maxLength": 1000}
_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["statements", "no_facts"],
    "properties": {
        "statements": {
            "type": "array",
            "maxItems": MAX_STATEMENTS,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["statement", "sentence"],
                "properties": {"statement": _TEXT, "sentence": _TEXT},
            },
        },
        "no_facts": {"type": "array", "maxItems": MAX_STATEMENTS, "items": _TEXT},
    },
}
