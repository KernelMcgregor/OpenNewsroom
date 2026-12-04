"""The research step between the outline and the writing (docs/memory.md Part 2; ADR 0071)."""

from types import SimpleNamespace
from typing import Any

from newsroom_agents.db_check import Found
from newsroom_agents.gaps import MAX_ASKED, fill, needs_of
from newsroom_agents.outline import Outline, Point


def outline(*needs: tuple[str, ...]) -> Outline:
    return Outline("Lede", tuple(Point(f"p{i}", ("ev_1",), n) for i, n in enumerate(needs)))


def found(need: str, ref: str = "q_1") -> Found:
    return Found(need, "SELECT 1", SimpleNamespace(id=ref), "[database answer]\nrows")


def test_each_need_is_asked_once_in_the_outlines_order() -> None:
    plan = outline(("How did Brooks vote?", "When was it?"), ("how did  brooks VOTE?",))
    assert needs_of(plan) == ["How did Brooks vote?", "When was it?"]


def test_what_answers_is_found_and_the_rest_is_open() -> None:
    asked: list[str] = []

    def find(need: str) -> Any:
        asked.append(need)
        if need == "Unrelated?":
            return None  # no usable table is about it
        if need == "Empty?":
            return Found(need, "SELECT 1", why="the answer was empty")
        return found(need)

    gaps = fill(outline(("How did Brooks vote?",), ("Unrelated?", "Empty?")), find)
    assert asked == ["How did Brooks vote?", "Unrelated?", "Empty?"]
    assert [f.question for f in gaps.found] == ["How did Brooks vote?"]
    assert gaps.open == ("Unrelated?", "Empty?")


def test_two_needs_one_query_answers_are_one_answer_and_the_asking_is_capped() -> None:
    needs = tuple(f"Need {i}?" for i in range(MAX_ASKED + 2))
    gaps = fill(outline(needs[:2], needs[2:4], needs[4:]), lambda need: found(need))
    assert len(gaps.asked) == MAX_ASKED and len(gaps.found) == 1  # all answered by q_1
    assert gaps.open == () and gaps.unasked == needs[MAX_ASKED:]  # never asked: not "open"


def test_what_the_database_cant_answer_is_asked_of_memory() -> None:
    """ADR 0077 (#153): each need to the database first, then memory; only what's left is open.
    No database: memory alone."""

    def find(need: str) -> Any:
        return found(need) if need == "How did Brooks vote?" else None

    def remember(need: str) -> list[str]:
        return ["ev_old"] if "Okafor" in need else []

    plan = outline(("How did Brooks vote?", "What has Okafor said about the mayor?"),
                   ("Why was it moved?",))  # fmt: skip
    gaps = fill(plan, find, remember)
    assert [f.question for f in gaps.found] == ["How did Brooks vote?"]
    assert gaps.remembered == (("What has Okafor said about the mayor?", ("ev_old",)),)
    assert gaps.open == ("Why was it moved?",)
    alone = fill(plan, None, remember)
    assert alone.found == () and len(alone.remembered) == 1
    assert fill(plan, find).remembered == ()  # no memory: as before
