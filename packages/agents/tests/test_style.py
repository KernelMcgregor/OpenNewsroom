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
