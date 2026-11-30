"""Quote extraction and exact matching (CLAUDE.md: quotes must match stored evidence exactly)."""

import pytest

from newsroom_agents.quotes import LDQ, LSQ, RDQ, RSQ, extract_quotes, quote_in, quote_problems

SOURCE = (
    "We're not done yet. The transit budget deserves a full hearing, and residents will get one."
)


@pytest.mark.parametrize(
    ("text", "quotes"),
    [
        ('She said "We\'re not done yet," and left.', ["We're not done yet,"]),
        (f"She said {LDQ}We{RSQ}re not done yet.{RDQ}", [f"We{RSQ}re not done yet."]),
        ("Headline: 'We're not done yet' says mayor", ["We're not done yet"]),
        (f"{LSQ}We{RSQ}re not done yet{RSQ}, she said", [f"We{RSQ}re not done yet"]),
        ("It's the mayor's plan, isn't it", []),  # apostrophes are not quotes
        ('Two: "one thing" and "another thing".', ["one thing", "another thing"]),
        ("No quotes here.", []),
    ],
)
def test_extract_quotes(text: str, quotes: list[str]) -> None:
    assert extract_quotes(text) == quotes


@pytest.mark.parametrize(
    "quote",
    [
        "We're not done yet,",  # US style puts the comma inside the quotation marks
        f"We{RSQ}re not done yet.",  # typographic apostrophe
        "deserves a full   hearing",  # whitespace differs
        "We're not done yet. The transit budget",
    ],
)
def test_exact_quotes_match(quote: str) -> None:
    assert quote_in(quote, [SOURCE])


@pytest.mark.parametrize(
    "quote",
    [
        "We will win this vote",  # fabricated
        "We are not done yet",  # paraphrase: "We're" became "We are"
        "We're not done... a full hearing",  # elision is not allowed
        "we're not done yet",  # case changed
        "residents will get one before March",  # runs past the source
        "",  # empty
        ",",  # only punctuation
    ],
)
def test_anything_else_does_not(quote: str) -> None:
    assert not quote_in(quote, [SOURCE])


def test_a_quote_cannot_be_stitched_from_two_sources() -> None:
    assert not quote_in(
        "not done yet. Vote moves", ["We're not done yet.", "Vote moves to March 12."]
    )


# --- fail closed: any quotation mark that isn't part of a checked, matching quote is a problem ---

FAKE = "We will win this vote"


@pytest.mark.parametrize(
    "copy",
    [
        f"She said «{FAKE}» today.",  # guillemets
        f"She said „{FAKE}“ today.",  # German low-high
        f"She said {chr(0x2039)}{FAKE}{chr(0x203A)} today.",
        f"She said ″{FAKE}″ today.",  # double prime
        f"She said `{FAKE}` today.",
        f"She said {chr(0xFF02)}{FAKE}{chr(0xFF02)} today.",  # full-width
        f"She said 「{FAKE}」 today.",
        f'She said "{FAKE}” today.',  # mixed straight and curly
        f"She said ”{FAKE}“ today.",  # reversed curly
        f'"{FAKE}, she said.',  # unterminated
        f"&ldquo;{FAKE}&rdquo; she said.",  # HTML entities
        f"<q>{FAKE}</q> she said.",
        f"> {FAKE}",  # markdown blockquote
    ],
)
def test_unrecognised_or_unpaired_quotes_fail(copy: str) -> None:
    assert quote_problems(copy, [SOURCE]), copy


def test_a_quote_may_span_a_single_line_break() -> None:
    assert quote_problems('She said "We will win\nthis vote," again.', [SOURCE])
    assert not quote_problems('She said "We\'re not done\nyet," again.', [SOURCE])


def test_a_real_blockquote_passes() -> None:
    assert not quote_problems("> We're not done yet.", [SOURCE])


def test_quotes_must_start_and_end_on_word_boundaries() -> None:
    assert not quote_in("e're not done ye", [SOURCE])
    assert quote_in("not done yet", [SOURCE])


@pytest.mark.parametrize(
    "copy",
    [
        "It's the mayor's plan, isn't it.",
        "The councils' vote and the members' views.",  # plural possessives
        "No quotation marks at all.",
        '"We\'re not done yet," the mayor said.',
    ],
)
def test_apostrophes_and_real_quotes_are_fine(copy: str) -> None:
    assert quote_problems(copy, [SOURCE]) == []


@pytest.mark.parametrize(
    ("open_", "close"),
    [(0x275D, 0x275E), (0x275B, 0x275C), (0x2032, 0x2032), (0x02BC, 0x02BC), (0x00B4, 0x00B4),
     (0xFF07, 0xFF07), (0xFF62, 0xFF63), (0xFE41, 0xFE42)],
)  # fmt: skip
def test_any_quotation_like_character_fails_closed(open_: int, close: int) -> None:
    copy = f"Alvarez said {chr(open_)}{FAKE}{chr(close)} and left."
    assert quote_problems(copy, [SOURCE]), copy


@pytest.mark.parametrize(
    "copy",
    [
        f"<blockquote>{FAKE}</blockquote>",
        f"Alvarez said'{FAKE}' and left.",  # no space before the opening mark
        "Alvarez wrote'We'll win all the members' votes' today.",
    ],
)
def test_html_and_disguised_single_quotes_fail(copy: str) -> None:
    assert quote_problems(copy, [SOURCE]), copy


@pytest.mark.parametrize(
    "copy", ["O'Brien and D'Angelo spoke.", "We'll see; they've won; it's done."]
)
def test_names_and_contractions_are_not_quotes(copy: str) -> None:
    assert quote_problems(copy, [SOURCE]) == []


@pytest.mark.parametrize("code", [0x05F4, 0x05F3, 0x02DD, 0x3003, 0xA78C, 0x02C8, 0x02CB])
def test_lookalike_marks_fail_closed(code: int) -> None:
    copy = f"Alvarez said {chr(code)}{FAKE}{chr(code)} today."
    assert quote_problems(copy, [SOURCE]), hex(code)


def test_a_capitalised_contraction_is_not_an_apostrophe() -> None:
    assert quote_problems("Alvarez said'Re-election is ours, we have the votes' today.", [SOURCE])


@pytest.mark.parametrize(
    "copy",
    [
        "Costs rose 5% (about $40) - see [the report](https://example.com/r?id=4&x=1).",
        "Residents\u2019 concerns, the mayor\u2019s plan; it\u2019s done\u2026 #transit "
        "@council * _x_",
        "Temperatures fell to -3\u00b0, a 2\u20131 vote, \u00a7 4, 3 \u00d7 4 = 12, "
        "\u20ac5 and \u00a35.",
    ],
)
def test_ordinary_punctuation_is_fine(copy: str) -> None:
    assert quote_problems(copy, [SOURCE]) == []


@pytest.mark.parametrize(
    ("open_", "close"),
    [(0x226A, 0x226B), (0x2223, 0x2223), (0x144A, 0x144A), (0x16CC, 0x16CC), (0x05D9, 0x05D9)],
)
def test_symbols_and_letters_from_other_scripts_fail_closed(open_: int, close: int) -> None:
    copy = f"Alvarez said {chr(open_)}{FAKE}{chr(close)} today."
    assert quote_problems(copy, [SOURCE]), hex(open_)


@pytest.mark.parametrize("code", [0x200B, 0x00AD, 0x202E, 0x2066, 0x0007, 0xE000])
def test_invisible_and_control_characters_are_refused(code: int) -> None:
    problems = quote_problems(f"The budget is $1{chr(code)}2 million.", [SOURCE])
    assert any("invisible or control character" in p for p in problems), hex(code)


def test_copy_in_another_script_is_fine_on_its_own() -> None:
    greek = "".join(
        map(chr, [0x39F, 0x20, 0x3B4, 0x3AE, 0x3BC, 0x3B1, 0x3C1, 0x3C7, 0x3BF, 0x3C2, 0x2E])
    )
    assert quote_problems(greek, [SOURCE]) == []


@pytest.mark.parametrize("code", [0x200A, 0x2009, 0x2006, 0x202F, 0x2002, 0x3000])
def test_odd_spaces_are_refused_so_checked_text_is_displayed_text(code: int) -> None:
    assert quote_problems(f"The budget is $1{chr(code)}2 million.", [SOURCE]), hex(code)


@pytest.mark.parametrize(
    "copy",
    ["The budget is $1&#8202;2 million.", "Costs fell by ﬁve.", "Area 5² grew.", "Up ½ point."],
)
def test_entities_and_characters_that_normalise_differently_are_refused(copy: str) -> None:
    assert quote_problems(copy, [SOURCE]), copy


@pytest.mark.parametrize("copy", [f"<<¡{FAKE}!>> she said.", f",,{FAKE},, she said."])
def test_ascii_stand_ins_for_quote_marks_are_refused(copy: str) -> None:
    assert quote_problems(copy, [SOURCE]), copy


def test_no_break_space_and_ellipsis_are_fine() -> None:
    assert quote_problems(f"Mayor{chr(0xA0)}Alvarez paused{chr(0x2026)} then left.", [SOURCE]) == []


GERMAN = "Wir sind noch nicht fertig, sagte sie am Montag."
FRENCH = "Nous ne sommes pas encore prêts, a-t-elle dit."


@pytest.mark.parametrize(
    ("copy", "source"),
    [
        ("„Wir sind noch nicht fertig“, sagte sie.", GERMAN),
        ("«Nous ne sommes pas encore prêts», a-t-elle dit.", FRENCH),
        ("»Wir sind noch nicht fertig«, sagte sie.", GERMAN),
    ],
)
def test_german_and_french_quote_pairs_are_checked_quotes(copy: str, source: str) -> None:
    assert quote_problems(copy, [source]) == []
    fake = copy.replace("noch nicht", "schon").replace("pas encore", "déjà")
    assert quote_problems(fake, [source])


def test_combining_marks_in_the_main_script_are_fine() -> None:
    hindi = "".join(
        map(chr, [0x92E, 0x947, 0x92F, 0x930, 0x20, 0x928, 0x947, 0x20, 0x915, 0x939, 0x93E])
    )
    assert quote_problems(hindi, [hindi]) == []


def test_sentence_punctuation_of_the_main_script_is_fine() -> None:
    hindi = "".join(map(chr, [0x92C, 0x91C, 0x91F, 0x20, 0x92A, 0x930, 0x20, 0x92E, 0x924, 0x964]))
    assert quote_problems(hindi, [hindi]) == []


@pytest.mark.parametrize("copy", ["The vote was &#55-2.", "Fish &amp chips.", "He said &laquo hi"])
def test_entities_without_semicolons_are_refused(copy: str) -> None:
    assert any("HTML entities" in p for p in quote_problems(copy, [SOURCE])), copy


def test_quote_spans_are_positions_of_a_sources_words() -> None:
    from newsroom_agents.quotes import decode, quote_spans

    text = decode('He said it went seamlessly. She called it "seamless".\n> A whole line.\n')
    spans = quote_spans(text)
    assert [text[a:b] for a, b in spans] == ['"seamless"', "> A whole line."]
