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


def test_a_style_section_is_replaced_in_place_and_the_rest_kept() -> None:
    from newsroom_agents.style import with_style_section

    style = "# House style\n\n## Voice\nPlain.\n\n## Rules\n- Short.\n"
    changed = with_style_section(style, "voice", "Warm.\n- Point of view: first")
    assert (
        changed
        == "# House style\n\n## Voice\nWarm.\n- Point of view: first\n\n## Rules\n- Short.\n"
    )
    assert style_section(changed, "Rules") == "- Short."


def test_a_missing_style_section_is_added_and_an_empty_one_removed() -> None:
    from newsroom_agents.style import with_style_section

    style = "# House style\n\n## Voice\nPlain.\n"
    added = with_style_section(style, "Audience", "- Riders.")
    assert added == "# House style\n\n## Voice\nPlain.\n\n## Audience\n- Riders.\n"
    assert with_style_section(added, "Audience", "") == style
    assert with_style_section(style, "Rules", "  ") == style  # nothing to remove, nothing added


def test_replacing_a_section_stops_at_the_next_heading() -> None:
    from newsroom_agents.style import with_style_section

    style = "## Editorial line\n- Old.\n\n# Appendix\nKept.\n"
    assert with_style_section(style, "Editorial line", "- New.") == (
        "## Editorial line\n- New.\n\n# Appendix\nKept.\n"
    )


def test_a_heading_on_the_last_line_is_found() -> None:
    from newsroom_agents.style import with_style_section

    assert with_style_section("# H\n\n## Audience", "Audience", "- Riders.") == (
        "# H\n\n## Audience\n- Riders.\n"
    )
