"""The AI-tells detector: scored in code, no model (ADR 0048)."""

from newsroom_agents.tells import detect

CLEAN = (
    "The City Council voted 7-2 on Tuesday to move the full vote on the transit budget to "
    "March 12. Council member Ana Ruiz, who voted no, said the plan leans too hard on a fare "
    "increase. The committee had cleared the plan the week before."
)
SLOPPY = (
    "In today's fast-paced world, the council's decision is a testament to the city's "
    "unwavering commitment to transit. It's not just a vote, but a pivotal moment that "
    "underscores the intricate tapestry of local politics. Let's delve into what this means "
    "for riders. In conclusion, this landmark decision showcases a vibrant democracy."
)


def test_clean_news_copy_has_no_tells() -> None:
    tells = detect(CLEAN)
    assert tells.score == 0 and tells.hits == () and tells.pass_ == "light"


def test_sloppy_copy_is_full_of_them_and_gets_a_full_pass() -> None:
    tells = detect(SLOPPY)
    kinds = {h.kind for h in tells.hits}
    found = {h.text.casefold() for h in tells.hits}
    assert {"ai_word", "not_just_but", "summary_ending", "stock_phrase"} <= kinds
    assert {"delve", "a testament to", "tapestry", "in conclusion"} <= found
    assert tells.score >= 40 and tells.pass_ == "full"


def test_quoted_words_are_a_sources_and_never_flagged() -> None:
    copy = 'The mayor said: "We will delve into this tapestry of issues." The vote is March 12.'
    assert detect(copy).hits == ()
    blockquote = (
        "The mayor wrote:\n\n> A pivotal, vibrant moment for the city.\n\nThe vote is March 12."
    )
    assert detect(blockquote).hits == ()


def test_word_forms_and_case_count_but_not_parts_of_other_words() -> None:
    assert [h.text for h in detect("They delved into it, delving further.").hits] == [
        "delved",
        "delving",
    ]
    assert detect("The realmax company and the pivotally placed bench.").hits == ()


def test_chatbot_leftovers_and_cutoff_disclaimers_weigh_most() -> None:
    copy = CLEAN + " I hope this helps! As of my last update, the vote was set for March 12."
    kinds = {h.kind: h.weight for h in detect(copy).hits}
    assert kinds["chatbot"] > kinds.get("ai_word", 0) and kinds["cutoff"] >= kinds["chatbot"]


def test_em_dashes_count_only_when_they_crowd_the_copy() -> None:
    one = CLEAN.replace(" on Tuesday", " — on Tuesday —")
    assert not any(h.kind == "em_dashes" for h in detect(one).hits)
    crowded = "The vote — moved — is March 12 — the council — said — on Tuesday — again."
    assert any(h.kind == "em_dashes" for h in detect(crowded).hits)


def test_the_pass_follows_density_per_hundred_words() -> None:
    one_tell = " ".join([CLEAN] * 3) + " It was a pivotal vote."
    tells = detect(one_tell)
    assert tells.words > 100 and tells.density < 1 and tells.pass_ == "light"
    two_tells = " ".join([CLEAN] * 2) + " It was a pivotal vote that underscores the debate."
    assert 1 <= detect(two_tells).density < 3 and detect(two_tells).pass_ == "mixed"
    assert detect(CLEAN + " A pivotal, vibrant, intricate vote.").pass_ == "full"


def test_empty_and_tiny_copy_score_nothing() -> None:
    assert detect("").score == 0 and detect("Vote moved.").score == 0


def test_quotes_dont_dilute_the_density_and_only_the_quoted_span_is_blanked() -> None:
    long_quote = '"' + " ".join(["The plan cleared the committee last week"] * 10) + '"'
    padded = detect(f"The mayor said: {long_quote}. It was a pivotal vote, she said.")
    assert padded.words < 20 and padded.pass_ == "full"  # quotes aren't the writer's words
    copy = 'She said "a vibrant city" twice. The vibrant city voted on Tuesday, the council said.'
    assert [h.text for h in detect(copy).hits] == ["vibrant"]  # the writer's own use counts


def test_a_quote_after_the_writers_own_use_is_still_the_sources() -> None:
    copy = (
        "The board said the rollout went seamlessly for riders on Tuesday. Ruiz called it "
        '"seamless" and said the vote was set.'
    )
    assert [h.text for h in detect(copy).hits] == ["seamlessly"]


def test_names_and_honest_news_words_are_not_tells() -> None:
    names = (
        "Paramount Global said on Monday it would cut 300 jobs. Seamless and Grubhub drivers "
        "were not affected, the company said, and Pivotal Software declined to comment."
    )
    assert detect(names).hits == ()
    honest = (
        "Overall, 12 people were hurt in the crash, police said. Ultimately, the council voted "
        "7-2. The festival will showcase local bands, and passengers embarked at noon. The "
        "port plays a key role in the city's economy."
    )
    assert detect(honest).hits == ()


def test_a_stock_phrase_that_opens_a_sentence_still_counts() -> None:
    copy = "The vote was close. In today's fast-paced world, the council moved on."
    assert [h.kind for h in detect(copy).hits] == ["stock_phrase"]


def test_not_only_is_honest_news_and_not_just_is_a_tell() -> None:
    assert detect("Not only the mayor but the council backed the plan on Tuesday night.").hits == ()
    framed = "It was not just a vote, but a moment for the city, the council said on Tuesday."
    assert [h.kind for h in detect(framed).hits] == ["not_just_but"]


def test_a_sentence_opening_list_word_is_missed_by_design() -> None:
    """ADR 0048: a capitalised list word is taken for a name, so this tell isn't counted."""
    assert detect("The vote was close. Pivotal to the plan, it passed 7-2 on Tuesday.").hits == ()
