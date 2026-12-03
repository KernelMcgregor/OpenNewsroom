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
