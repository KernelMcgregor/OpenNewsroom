"""The copy guard (docs/beat-settings.md, ADR 0055): no run of six words from the voice's
example articles reaches a story, unless the evidence says it too."""

from newsroom_agents.copying import COPIED_WORDS, copied

EXAMPLES = (
    "The council met late on Tuesday and nobody left happy. The bus plan passed, but only "
    "just, and the parks crowd stayed in the room until the lights went out."
)


def test_six_words_in_a_row_from_an_example_are_copied() -> None:
    assert COPIED_WORDS == 6
    copy = "Commissioners argued. The bus plan passed, but only just, after a long night."
    assert copied(copy, EXAMPLES) == ["The bus plan passed, but only just"]


def test_five_words_are_not() -> None:
    assert copied("The bus plan passed, but nobody cheered.", EXAMPLES) == []


def test_case_punctuation_and_entities_dont_hide_a_copy() -> None:
    """Adversarial: the same words, disguised."""
    for disguised in (
        "THE BUS PLAN PASSED BUT ONLY JUST.",
        "The bus-plan passed... but only just!",
        "The&#32;bus plan passed, but&nbsp;only just.",
        "The bus plan passed, but only\njust.",
        "The bus pl\u200ban passed, but on\u00adly just.",  # zero-width space, soft hyphen
        "The bus plan passed, but \uff4fnly just.",  # a full-width letter
        "'The bus plan passed, but only just'",  # single quote marks around it
        "_The bus plan passed_, but only just.",  # underscore emphasis
        "The __bus plan__ passed, but only just.",
        "The bus [plan passed](https://example.org/x), but only just.",  # a link
        "The bus plan ![x](a.png) passed, but only just.",  # an image
        "The bus [plan](https://example.org (a title)) passed, but only just.",  # a link title
        'The bus [plan](https://e.org/a_(b) "t") passed, but only just.',  # nested parentheses
        "A photo: ![The bus plan passed, but only just](a.png)",  # in an image's alt text
        "The bus plan passe\u0301d, but only just.",  # a combining accent
    ):
        assert copied(disguised, EXAMPLES), disguised


def test_curly_and_straight_apostrophes_are_one_mark() -> None:
    """Adversarial: models often write a curly apostrophe; examples may have either."""
    straight = "The council's own vote went against the mayor that night."
    curly = "The council\u2019s own vote went against the mayor that night."
    assert copied(curly, straight) == [
        "The council\u2019s own vote went against the mayor that night"
    ]
    assert copied(straight, curly) == ["The council's own vote went against the mayor that night"]


def test_words_the_evidence_also_says_are_the_evidence_s() -> None:
    copy = "The bus plan passed, but only just, the clerk said."
    evidence = ["Clerk: the bus plan passed, but only just, 5-4."]
    assert copied(copy, EXAMPLES, evidence) == []
    # Only the runs the evidence has are excused: one that runs on into the example's own words
    # is still copied.
    longer = "The bus plan passed, but only just, and the parks crowd stayed in the room."
    assert copied(longer, EXAMPLES, evidence) == [
        "plan passed, but only just, and the parks crowd stayed in the room"
    ]


def test_overlapping_runs_are_reported_as_one_stretch() -> None:
    copy = "Late at night the parks crowd stayed in the room until the lights went out."
    assert copied(copy, EXAMPLES) == [
        "the parks crowd stayed in the room until the lights went out"
    ]


def test_no_examples_means_nothing_is_copied() -> None:
    assert copied("The bus plan passed, but only just.", "") == []


def test_reported_stretches_read_as_the_copy_wrote_them() -> None:
    """Without link targets: the stretch goes back to the writer, and a URL is no help there."""
    copy = "Then [the bus plan passed](https://example.org), but only just."
    assert copied(copy, EXAMPLES) == ["the bus plan passed, but only just"]
