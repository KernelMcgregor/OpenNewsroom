"""The voice fingerprint (ADR 0054): a custom voice's samples, measured in code, and a 0 to 100
score for how close copy sits to them."""

import pytest
from jsonschema import Draft202012Validator

from newsroom_agents.fingerprint import FingerprintError, build_fingerprint, score
from newsroom_schema import load_schema

# Three made-up samples in one plain, short-sentence voice that leans on "but" and "so".
PLAIN = [
    "The council met on Tuesday. It voted on the bus plan. The vote was close, but it passed. "
    "So the buses run later now. Riders asked for this for years.\n\n"
    "But the money is tight. The city has to find it somewhere. So the parks budget shrinks.",
    "Nobody likes a cut. But this one was coming. The mayor said so in March, and again in May. "
    "So nobody should be surprised.\n\nStill, the parks crowd is angry. They packed the room. "
    "They will be back next month.",
    "Here is the short version. The plan passed. The buses run later. The parks pay for it. "
    "But there is a catch, and it is a big one.\n\nThe plan lasts one year. So the fight comes "
    "back next spring.",
]

# The opposite: long winding sentences, dashes everywhere, none of the samples' connectors.
WINDING = (
    "In a development that observers across the region had been anticipating for a considerable "
    "period of time — and one that will doubtless reshape the conversation about municipal "
    "priorities for the foreseeable future — the governing body, after lengthy deliberations "
    "stretching late into the evening, ultimately elected to approve the measure — a decision "
    "whose consequences, both intended and unintended, will unfold gradually over the coming "
    "months as residents, advocates, and officials alike come to terms with its implications — "
    "though precisely how remains to be seen."
)


def test_a_fingerprint_measures_the_samples() -> None:
    fp = build_fingerprint(PLAIN)
    assert fp.samples == 3 and fp.words > 100
    assert 4 <= fp.sentence_length.mean <= 9  # short sentences
    assert fp.sentence_length.p25 <= fp.sentence_length.p50 <= fp.sentence_length.p75
    assert fp.punctuation.dashes_per_100_words == 0
    top = list(fp.connectors_per_1000_words)
    assert {"but", "so"} <= set(top[:4])  # their most used connectors lead
    assert "the" in fp.openers or "but" in fp.openers or "so" in fp.openers
    assert fp.ttr is None  # no sample has the 50 words it takes
    whole = build_fingerprint(["\n\n".join(PLAIN)]).ttr
    assert whole is not None and 0 < whole <= 1
    # It matches its schema: what a pack's voice.json holds.
    data = fp.model_dump(mode="json")
    assert list(Draft202012Validator(load_schema("voice_fingerprint")).iter_errors(data)) == []


def test_a_fingerprint_keeps_no_sample_text() -> None:
    named = [f"Mayor Lurie spoke first.\n\nSan Francisco listened.\n\n{s}" for s in PLAIN]
    data = str(build_fingerprint(named).model_dump(mode="json")).casefold()
    for word in ("council", "parks", "buses", "mayor", "lurie", "san", "francisco"):
        assert word not in data


def test_the_connectors_scored_are_the_most_used_whatever_the_file_order() -> None:
    fp = build_fingerprint(PLAIN)
    shuffled = fp.model_copy(update={"connectors_per_1000_words": dict(
        sorted(fp.connectors_per_1000_words.items()))})  # fmt: skip
    copy = "The vote was close, but it passed. So the buses run later. Riders wanted it."
    assert score(copy, shuffled) == score(copy, fp)


def test_quotes_and_markdown_are_not_the_voice() -> None:
    quoted = [
        s + '\n\n"This is a very long quotation from somebody else, with commas, clauses, and '
        "a great many words that are theirs and not the writer's at all, said the mayor.\""
        for s in PLAIN
    ]
    marked = ["# A heading\n\n**" + s.replace(". ", ".** ", 1) for s in PLAIN]
    plain = build_fingerprint(PLAIN)
    assert build_fingerprint(quoted).sentence_length.mean <= plain.sentence_length.mean + 1.5
    assert build_fingerprint(marked) == plain  # the headings dropped, the asterisks gone


def test_a_quote_that_ends_a_sentence_still_ends_it() -> None:
    from newsroom_agents.fingerprint import _measure

    measured = _measure('The mayor called it "a disaster." The council disagreed. It voted anyway.')
    assert measured.sentences == [4, 3, 3]


def test_a_section_break_is_not_a_dash() -> None:
    fp = build_fingerprint(["Plain words here. " * 10 + "\n\n---\n\n" + "More plain words. " * 10])
    assert fp.punctuation.dashes_per_100_words == 0
    dashes = "It passed -- just. " * 10 + "It passed \u2014 just. " * 10 + "So \u2013 fine. " * 10
    two = build_fingerprint([dashes])
    assert two.punctuation.dashes_per_100_words == round(30 * 100 / two.words, 3)  # each one


def test_too_little_writing_makes_no_fingerprint() -> None:
    with pytest.raises(FingerprintError, match="words"):
        build_fingerprint(["Too short. Far too short."])
    with pytest.raises(FingerprintError, match="sample"):
        build_fingerprint([])


def test_copy_in_the_voice_scores_high_and_copy_out_of_it_low() -> None:
    fp = build_fingerprint(PLAIN)
    near = (
        "The board met on Monday. It voted on the school plan. The vote was close, but it "
        "passed. So classes start later now. Parents asked for this.\n\nBut the money is short. "
        "So the library pays for it."
    )
    close, far = score(near, fp), score(WINDING, fp)
    assert close.total >= 80, close
    assert far.total < 60, far
    assert 0 <= far.sentence_length <= 1 and 0 <= far.connectors <= 1 and 0 <= far.punctuation <= 1
    assert far.sentence_length < close.sentence_length and far.punctuation < close.punctuation


def test_the_samples_score_high_against_their_own_fingerprint() -> None:
    fp = build_fingerprint(PLAIN)
    assert all(score(s, fp).total >= 80 for s in PLAIN)


def test_a_story_s_quotes_dont_count_against_its_voice() -> None:
    fp = build_fingerprint(PLAIN)
    near = "The vote was close, but it passed. So the buses run later. Riders wanted it."
    quoted = near + ' "' + WINDING.replace('"', "") + '" the clerk said.'
    assert abs(score(quoted, fp).total - score(near, fp).total) <= 10


def test_copy_with_no_sentences_scores_zero() -> None:
    assert score("", build_fingerprint(PLAIN)).total == 0


def test_the_schema_holds_a_voice_json_to_the_closed_word_lists() -> None:
    """ADR 0054: a hand-made voice.json can't smuggle sample text in as a key."""
    from newsroom_agents.fingerprint import CONNECTORS, OPENERS

    schema = load_schema("voice_fingerprint")["properties"]
    assert schema["connectors_per_1000_words"]["propertyNames"]["enum"] == list(CONNECTORS)
    assert set(schema["openers"]["propertyNames"]["enum"]) == OPENERS
    data = build_fingerprint(PLAIN).model_dump(mode="json")
    data["openers"]["Lurie"] = 1
    errors = list(Draft202012Validator(load_schema("voice_fingerprint")).iter_errors(data))
    assert errors and "Lurie" in errors[0].message


def test_the_profile_lists_what_the_samples_use_most_whatever_the_file_order() -> None:
    from newsroom_agents.fingerprint import profile

    fp = build_fingerprint(PLAIN)
    shuffled = fp.model_copy(update={
        "connectors_per_1000_words": dict(sorted(fp.connectors_per_1000_words.items())),
        "openers": dict(sorted(fp.openers.items()))})  # fmt: skip
    assert profile(shuffled) == profile(fp)
    assert "leans on: so, but" in profile(fp)


def test_the_profile_holds_no_sample_text() -> None:
    from newsroom_agents.fingerprint import profile

    text = profile(build_fingerprint(PLAIN)).casefold()
    for word in ("council", "parks", "buses", "library", "mayor", "riders", "budget"):
        assert word not in text
