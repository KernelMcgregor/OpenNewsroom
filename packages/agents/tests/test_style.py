"""Reading sections of a beat's style.md."""

from newsroom_agents.style import style_section


def test_a_style_section_is_read_by_its_heading() -> None:
    style = (
        "# House style\n\n## Voice\nPlain.\n\n## editorial line\n- Transit-first.\n- Riders come"
        " first.\n\n### Detail\n- Kept.\n\n## Rules\n- Short.\n"
    )
    line = style_section(style, "Editorial line")
    assert line == "- Transit-first.\n- Riders come first.\n\n### Detail\n- Kept."
    assert style_section(style, "Rules") == "- Short."
    assert style_section(style, "Audience") == ""
    assert style_section("## Editorial line\n\n## Rules\n- Short.\n", "Editorial line") == ""


def test_windows_line_endings_are_read_too() -> None:
    assert style_section("## Editorial line\r\n- Neutral.\r\n", "Editorial line") == "- Neutral."


def test_a_top_level_heading_ends_a_section() -> None:
    style = "## Editorial line\n- Neutral.\n\n# Appendix\nNot the line.\n"
    assert style_section(style, "Editorial line") == "- Neutral."


def test_voice_fields_are_read_leniently_from_the_voice_section() -> None:
    from newsroom_agents.style import VoiceFields, label_for, voice_fields

    style = (
        "## Voice\n- Argued, personal.\n- Point of view: First person\n"
        "- Formality: conversational\n- Opinion: opinion.\n\n## Rules\n- Opinion: none\n"
    )
    fields = voice_fields(style)
    assert fields == VoiceFields("first", "conversational", "opinion")  # Rules' line isn't read
    assert label_for(fields) == "Opinion"
    assert voice_fields("## Voice\nPoint of view: third\nOpinion: Analysis\n").opinion == "analysis"
    assert label_for(voice_fields("## Voice\nPlain.\n")) is None
    assert voice_fields("## Voice\nPoint of view: sideways\n").point_of_view is None


def test_an_empty_voice_field_never_takes_the_next_line() -> None:
    from newsroom_agents.style import voice_fields

    fields = voice_fields("## Voice\nPoint of view:\nOpinion: opinion\n")
    assert fields.point_of_view is None and fields.opinion == "opinion"
