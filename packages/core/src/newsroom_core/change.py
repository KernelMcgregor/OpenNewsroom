"""Change detection (docs/memory.md Part 1: "When new evidence names an entity, compare it with
the newest verified claims on that entity. A difference (a date moved, a figure changed) is a
strong follow-up lead"; ADR 0079).

In code, never by a model, and strict: a false lead costs a person's attention. A current fact
on the entity (ADR 0074) is compared only when it's a fact (never an attributed statement or an
opinion: two people saying different things is no change), it has a key (entity and attribute),
its value reads as exactly one date or score (numbers are left out: any text has unrelated
ones), the evidence isn't what the fact rests on, and the evidence was published after the fact
was true (undated evidence never is: an old page fetched today isn't news).

A change is a sentence of the evidence that shares at least SHARED_WORDS of the claim's words
and states a date (or score) other than ours. When the sentence also states our value ("moves
from March 5 to March 12"), the other value must come after ours and the sentence must say
something changed (CHANGE_WORDS): "stays March 5, officials said at a Dec 2 briefing" is no
change, nor is our own story quoted back. A value the same key held before (our own older
report) never counts as new, a date in a year before ours never does, and a fiscal year
("2026-27") is never a score.
"""

import re
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass

from newsroom_agents.verifier import Fact as Stated
from newsroom_agents.verifier import facts_in, same_fact
from newsroom_memory.claims import Fact
from newsroom_memory.evidence import StoredEvidence
from newsroom_memory.items import content_words

SHARED_WORDS = 3  # the claim's words a sentence must share to be about the same thing
KINDS = ("date", "score")
CHANGE_WORDS = frozenset({
    "moved", "moves", "move", "moving", "postponed", "postpones", "delayed", "delays",
    "rescheduled", "reschedules", "pushed", "changed", "changes", "now", "instead", "revised",
    "corrected", "overturned", "recount", "amended", "updated", "brought", "advanced",
})  # fmt: skip
_BREAK = re.compile(r"(?<=[.!?])\s+|\n+")
# An abbreviation's full stop never ends a sentence: "Nov. 17", "Dr. Ruiz"
_ABBREVIATION = re.compile(
    r"\b(?:Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec|Mr|Mrs|Ms|Dr|St|No|Gov|Sen|Rep|"
    r"Gen|Lt|Sgt|Jr|Sr|vs|[A-Z])\.$"
)
_FISCAL = re.compile(r"(?:19|20)\d\d")


@dataclass(frozen=True)
class Change:
    fact: Fact  # what we said, current
    evidence_id: str
    sentence: str  # where the evidence says otherwise: scraped text, plain text only
    now_says: str  # the date or score it gives, as written


def changes(
    facts: Iterable[Fact],
    evidence: StoredEvidence,
    before: Mapping[int, Iterable[str]] | None = None,
) -> Iterator[Change]:
    """Where `evidence` says other than a current fact, at most one change per fact. `before`:
    by fact id, the values its key held earlier (its history), never new."""
    when = evidence.item.published_at
    if when is None:
        return
    sentences = [(s, content_words(s), facts_in(s)) for s in sentences_of(evidence.item.text)]
    for fact in facts:
        if (fact.kind != "fact" or not fact.entity or not fact.attribute_key or not fact.value
                or fact.retracted or fact.expired_at is not None or fact.id is None
                or evidence.id in fact.evidence or when <= fact.valid_at):  # fmt: skip
            continue
        ours = [f for f in facts_in(fact.value) if f.kind in KINDS]
        if len(ours) != 1:
            continue
        old = [f for v in (before or {}).get(fact.id, ()) for f in facts_in(v)]
        said = content_words(fact.text)
        for sentence, words, stated in sentences:
            if len(said & words) < SHARED_WORDS:
                continue
            other = _new(ours[0], stated, old, words)
            if other is not None:
                yield Change(fact, evidence.id, sentence, other.text)
                break


def _new(ours: Stated, stated: list[Stated], old: list[Stated], words: set[str]) -> Stated | None:
    """The first value of ours's kind the sentence states that's neither ours nor one held
    before; past ours, with a word of change, when the sentence states ours too."""
    at = next((i for i, f in enumerate(stated) if same_fact(f, ours)), None)
    if at is not None and not (words & CHANGE_WORDS):
        return None
    for f in stated[at + 1 if at is not None else 0 :]:
        if f.kind != ours.kind or same_fact(f, ours) or any(same_fact(f, o) for o in old):
            continue
        if f.kind == "score" and _FISCAL.fullmatch(f.value[0]):
            continue  # "2026-27" is a year, never a score
        if f.kind == "date" and ours.value[2] and f.value[2] and f.value[2] < ours.value[2]:
            continue  # an earlier year is history, never a change
        return f
    return None


def sentences_of(text: str) -> list[str]:
    """The text's sentences, never split after an abbreviation ("Nov. 17")."""
    pieces = [p.strip() for p in _BREAK.split(text) if p.strip()]
    joined: list[str] = []
    for piece in pieces:
        if joined and _ABBREVIATION.search(joined[-1]):
            joined[-1] = f"{joined[-1]} {piece}"
        else:
            joined.append(piece)
    return joined
