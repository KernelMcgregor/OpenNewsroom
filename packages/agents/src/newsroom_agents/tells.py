"""AI tells in copy, found and scored in code with no model (ADR 0048).

Adapts methods from conorbronsdon/avoid-ai-writing (Copyright (c) 2026 Conor Bronsdon) and
adelaidasofia/humanizer (Copyright (c) 2025 Siqi Chen), both MIT; see NOTICE.

The humanize step uses it to choose how hard to rewrite (a density pre-check), and the evals use
it to score copy before and after. It looks for words and phrases that machine-written prose
leans on, structures it repeats ("not just X, but Y", a closing "In conclusion,"), chatbot
leftovers and knowledge-cutoff disclaimers, and em dashes crowding the copy.

What's adapted: the weighted, length-normalised score (avoid-ai-writing) and the light / mixed /
full pass by density (adelaidasofia/humanizer). The lists here are our own, kept short and
conservative for news copy: a word that news uses honestly ("foster", "landscape") isn't on them.

Quoted words are a source's, never the writer's: anything inside quotation marks, and
blockquote lines, are left out before anything is counted.
"""

import math
import re
from dataclasses import dataclass
from typing import Literal

from newsroom_agents.quotes import decode, quote_spans

Pass = Literal["light", "mixed", "full"]

# Words machine prose overuses: each one counts on sight. Word forms included.
_AI_WORDS = (
    r"delv(?:e|es|ed|ing)", r"tapestr(?:y|ies)", r"pivotal", r"underscor(?:e|es|ed|ing)",
    r"multifaceted", r"realms?", r"intricate(?:ly)?", r"vibrant", r"bustling", r"nestled",
    r"unwavering", r"seamless(?:ly)?", r"meticulous(?:ly)?", r"paramount",
)  # fmt: skip
# Stock phrases: also on sight.
_STOCK = (
    r"(?:a|an|the) testament to", r"testament to", r"in today's fast-paced", r"fast-paced world",
    r"in a world where", r"plays? a (?:crucial|pivotal|vital) role",
    r"it(?:'s| is) worth noting", r"navigat(?:e|es|ing) the (?:complex )?landscape",
    r"game[- ]changer", r"serves as a (?:reminder|testament)", r"only time will tell",
    r"at the end of the day", r"a rich (?:history|tapestry)",
)  # fmt: skip
_CHATBOT = (
    r"i hope this helps", r"let me know if", r"great question", r"as an ai\b",
    r"i(?:'d| would) be happy to", r"certainly!",
)  # fmt: skip
_CUTOFF = (
    r"as of my (?:last|latest)(?: \w+)?", r"knowledge cut-?off",
    r"i (?:don't|do not) have access to real-time",
)  # fmt: skip
# "Not only the mayor but the council" is honest news; "not just a vote, but a moment" isn't.
_NOT_JUST = re.compile(r"\bnot just [^.?!]{1,80}?,? but\b", re.IGNORECASE)
# Explicit summing-up openers only: "Overall," and "Ultimately," start honest news sentences.
_SUMMARY = re.compile(
    r"(?:^|[.!?]\s+)((?:in conclusion|in summary|to sum up),)", re.IGNORECASE | re.MULTILINE
)
_DASH = re.compile(r"—|\s--\s")

# Weights after avoid-ai-writing: what's surest weighs most.
WEIGHTS = {"ai_word": 5, "stock_phrase": 5, "not_just_but": 3, "summary_ending": 3,
           "chatbot": 8, "cutoff": 10, "em_dashes": 3}  # fmt: skip
# Kinds that set the density: the on-sight tells (adelaidasofia/humanizer's "tier 1").
_ON_SIGHT = {"ai_word", "stock_phrase", "chatbot", "cutoff"}
MIN_WORDS = 10  # shorter copy isn't scored


@dataclass(frozen=True)
class Hit:
    kind: str
    text: str  # as matched in the decoded copy (entities and look-alike marks normalised)
    weight: int


@dataclass(frozen=True)
class Tells:
    score: int  # 0 (none) to 100
    hits: tuple[Hit, ...]  # in the order they appear
    words: int
    density: float  # on-sight tells per 100 words
    pass_: Pass  # how hard humanize should rewrite


def _words(phrases: tuple[str, ...]) -> re.Pattern[str]:
    return re.compile(r"(?<![\w-])(?:" + "|".join(phrases) + r")(?![\w-])", re.IGNORECASE)


_PATTERNS = (("ai_word", _words(_AI_WORDS)), ("stock_phrase", _words(_STOCK)),
             ("chatbot", _words(_CHATBOT)), ("cutoff", _words(_CUTOFF)))  # fmt: skip


def detect(copy: str) -> Tells:
    """The tells in some copy, with its score and the pass it needs."""
    text = _unquoted(copy)
    words = len(text.split())  # the writer's own words: quotes are a source's
    found: list[tuple[int, Hit]] = []
    for kind, pattern in _PATTERNS:
        found += [(m.start(), Hit(kind, m.group(0), WEIGHTS[kind]))
                  for m in pattern.finditer(text)
                  if not (kind == "ai_word" and _a_name(m))]  # fmt: skip
    found += [(m.start(), Hit("not_just_but", m.group(0), WEIGHTS["not_just_but"]))
              for m in _NOT_JUST.finditer(text)]  # fmt: skip
    found += [(m.start(1), Hit("summary_ending", m.group(1).rstrip(","), WEIGHTS["summary_ending"]))
              for m in _SUMMARY.finditer(text)]  # fmt: skip
    dashes = list(_DASH.finditer(text))
    if len(dashes) >= 3 and words and len(dashes) * 100 / words > 2:
        hit = Hit("em_dashes", f"{len(dashes)} em dashes", WEIGHTS["em_dashes"])
        found.append((dashes[0].start(), hit))
    hits = tuple(hit for _, hit in sorted(found, key=lambda pair: pair[0]))
    if words < MIN_WORDS:
        return Tells(0, hits, words, 0.0, "light")
    raw = sum(h.weight for h in hits)
    score = min(100, round(raw / max(1.0, math.log2(words / 50))))
    density = sum(h.kind in _ON_SIGHT for h in hits) * 100 / words
    pass_: Pass = "light" if density < 1 else "full" if density >= 3 else "mixed"
    return Tells(score, hits, words, round(density, 2), pass_)


def _unquoted(copy: str) -> str:
    """The decoded copy with every quoted span and blockquote line blanked out, by position, so
    a source's own words are never counted against the writer, and the writer's are."""
    text = decode(copy)
    chars = list(text)
    for start, end in quote_spans(text):
        chars[start:end] = " " * (end - start)
    return "".join(chars)


def _a_name(match: re.Match[str]) -> bool:
    """A capitalised word from the list is taken for a name (Paramount Global, Seamless,
    Pivotal Software): machine prose uses these words mid-sentence, in lower case. A rare
    sentence-opening tell is missed rather than a company flagged."""
    return match.group(0)[:1].isupper()
