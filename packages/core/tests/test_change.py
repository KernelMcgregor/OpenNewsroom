"""Change detection (docs/memory.md Part 1; ADR 0079; #306)."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta

from newsroom_core.change import changes
from newsroom_memory.claims import Fact
from newsroom_memory.evidence import EvidenceItem, StoredEvidence

THEN = datetime(2026, 11, 10, tzinfo=UTC)
NOW = datetime(2026, 11, 24, tzinfo=UTC)
VOTE = "event/transit-budget-vote"
DATE = Fact(story_id="st_1", position=0, beat="city-hall",
            text="The full council vote on the transit budget is set for March 5", kind="fact",
            entity=VOTE, attribute_key="date", value="March 5", valid_at=THEN, id=1,
            evidence=("ev_old",))  # fmt: skip
SCORE = replace(
    DATE,
    id=2,
    position=1,
    attribute_key="result",
    value="7-2",
    text="The transit budget plan cleared the committee vote 7-2",
)


def ev(text: str, when: datetime = NOW, evidence_id: str = "ev_new") -> StoredEvidence:
    item = EvidenceItem("https://x.com/c/status/1", "x_post", "high", text, "@CityCouncil",
                        None, when)  # fmt: skip
    return StoredEvidence(evidence_id, item, when)


def test_a_date_that_moved_is_a_change() -> None:
    news = ev("Big news. The full council vote on the transit budget moves from March 5 to "
              "March 12. More soon.")  # fmt: skip
    [change] = changes([DATE], news)
    assert change.fact == DATE and change.now_says == "March 12"
    assert (
        change.sentence.startswith("The full council vote") and "More soon" not in change.sentence
    )


def test_a_score_that_changed_is_a_change() -> None:
    [change] = changes([SCORE], ev("On a recount the transit budget plan cleared the committee "
                                   "vote 8-1."))  # fmt: skip
    assert change.fact == SCORE and change.now_says == "8-1"


def test_the_same_value_or_unrelated_text_is_no_change() -> None:
    assert (
        list(changes([DATE], ev("The full council vote on the transit budget is March 5."))) == []
    )
    # A date in a sentence about something else: never the vote's date
    assert list(changes([DATE], ev("The library opens on March 12 after budget talks."))) == []
    assert list(changes([DATE], ev("The council will meet soon on the transit budget vote."))) == []


def test_what_is_never_compared() -> None:
    news = ev("The full council vote on the transit budget moves to March 12.")
    # Older than what we said, or the very evidence it rests on
    assert list(changes([DATE], ev(news.item.text, when=THEN - timedelta(days=1)))) == []
    assert list(changes([DATE], ev(news.item.text, evidence_id="ev_old"))) == []
    # An attributed statement or an opinion, a fact with no key, a number, a retracted one
    for fact in (replace(DATE, kind="attributed"), replace(DATE, kind="opinion"),
                 replace(DATE, attribute_key=None), replace(DATE, entity=None),
                 replace(DATE, value="12 members"), replace(DATE, retracted=True),
                 replace(DATE, expired_at=NOW)):  # fmt: skip
        assert list(changes([fact], news)) == [], fact


def test_a_second_value_in_the_sentence_is_never_a_change_by_itself() -> None:
    """Review (#306): trust over volume. Each of these states our value and another one, and
    none says anything changed, or the other is history."""
    dated = replace(DATE, value="March 5, 2026")
    for text in (
        "The full council vote on the transit budget stays March 5, officials said at a Dec 2 "
        "briefing.",
        "As we reported, the full council vote on the transit budget, first set for March 1, is "
        "March 5.",
        "The full council vote on the transit budget was March 5, 2025 last year.",
    ):
        assert list(changes([dated], ev(text))) == [], text
    for text in (
        "The 2026-27 transit budget plan cleared the committee vote 7-2.",
        "The transit budget plan cleared the committee vote 7-2 after a 5-4 vote on amendments.",
    ):
        assert list(changes([SCORE], ev(text))) == [], text


def test_our_own_older_value_is_never_news() -> None:
    """Review (#306): once we reported the move, a post saying "moved from March 5 to March 12"
    never makes the old date a change against our new one."""
    ours = replace(DATE, value="March 12", text="The full council vote on the transit budget "
                   "moves to March 12")  # fmt: skip
    news = ev("The full council vote on the transit budget moved from March 5 to March 12.")
    assert list(changes([ours], news, {1: ["March 5"]})) == []


def test_an_abbreviated_month_never_splits_the_sentence() -> None:
    for text, says in (
        ("The full council vote on the transit budget moves to Nov. 17.", "Nov. 17"),
        ("The full council vote on the transit budget moves from Mar. 5 to Mar. 12.", "Mar. 12"),
    ):
        [change] = changes([DATE], ev(text))
        assert change.now_says == says, text


def test_undated_evidence_is_never_newer() -> None:
    text = "The full council vote on the transit budget moves to March 12."
    item = EvidenceItem("https://example.org/old", "article", "high", text)
    assert list(changes([DATE], StoredEvidence("ev_page", item, NOW))) == []
