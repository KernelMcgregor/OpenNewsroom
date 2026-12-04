"""The research step between the outline and the writing (docs/memory.md Part 2, Research from
your data; the middle step of RaPID, reimplemented from the paper only; ADR 0071).

The outline names, for each point, what it still lacks that the beat's own data could state
(`Point.needs`). Each need is asked of the beat's databases first, routed like a claim; an
answer becomes material the outline is redone with, and the writer drafts from (`q_`, never the
rows in the story). A need they don't answer is asked of memory (ADR 0077): evidence we kept
that's about it becomes material too. A need nothing answers is an open question: the outline
leaves it out rather than guess. One round, to bound cost.

Plain code: what to ask is the outline's, how to ask it is the database checker's.
"""

from collections.abc import Callable
from dataclasses import dataclass

from newsroom_agents.db_check import Found
from newsroom_agents.outline import Outline

MAX_ASKED = 4  # needs asked per story: each one is a model call and a query


@dataclass(frozen=True)
class Gaps:
    asked: tuple[str, ...]  # the needs asked, in the outline's order
    found: tuple[Found, ...]  # what answered one (a query that held rows)
    open: tuple[str, ...]  # needs asked that nothing answered
    unasked: tuple[str, ...] = ()  # needs over the cap: never asked, so never called open
    remembered: tuple[tuple[str, tuple[str, ...]], ...] = ()  # need, the evidence memory gave


def needs_of(outline: Outline) -> list[str]:
    """Every need the outline names, in its order, each once (case and spacing aside)."""
    seen: dict[str, str] = {}
    for point in outline.points:
        for need in point.needs:
            seen.setdefault(" ".join(need.casefold().split()), need)
    return list(seen.values())


def fill(
    outline: Outline,
    find: Callable[[str], Found | None] | None,
    remember: Callable[[str], list[str]] | None = None,
) -> Gaps:
    """Ask each need, at most MAX_ASKED: of the databases (`find`, None when no usable table is
    about it), then, unanswered, of memory (`remember`: the evidence ids it gives)."""
    needs = needs_of(outline)
    asked, open_ = needs[:MAX_ASKED], []
    found: dict[str, Found] = {}  # by answer: two needs the same query answers are one answer
    remembered: list[tuple[str, tuple[str, ...]]] = []
    for need in asked:
        got = find(need) if find is not None else None
        if got is not None and got.answer is not None and got.shown:
            found.setdefault(got.answer.id, got)
            continue
        kept = remember(need) if remember is not None else []
        if kept:
            remembered.append((need, tuple(kept)))
        else:
            open_.append(need)
    return Gaps(tuple(asked), tuple(found.values()), tuple(open_), tuple(needs[MAX_ASKED:]),
                tuple(remembered))  # fmt: skip
