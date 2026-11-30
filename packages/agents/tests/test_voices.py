"""The voice presets (ADR 0051): style.md files, read and versioned like prompts."""

from pathlib import Path

import pytest

from newsroom_agents.quotes import extract_quotes
from newsroom_agents.style import style_section
from newsroom_agents.voices import list_voices, load_voice


def test_the_shipped_presets_load_in_order_with_their_fields() -> None:
    voices = list_voices()
    assert [v.slug for v in voices] == ["wire", "columnist"]  # the others are drafts (ADR 0051)
    by = {v.slug: v for v in voices}
    assert (by["wire"].fields.point_of_view, by["wire"].fields.opinion) == ("third", "none")
    columnist = by["columnist"].fields
    assert (columnist.point_of_view, columnist.opinion) == ("first", "opinion")


@pytest.mark.parametrize("slug", ["wire", "columnist"])
def test_every_preset_is_a_complete_style_with_three_examples(slug: str) -> None:
    voice = load_voice(slug)
    assert voice.name and voice.summary and len(voice.version) == 12
    for section in ("Voice", "Rules", "Banned phrasings", "Example articles"):
        assert style_section(voice.style, section), f"{slug} has no {section}"
    examples = [p for p in style_section(voice.style, "Example articles").split("\n\n") if p]
    assert len(examples) == 3 and voice.example == examples[0].strip()
    # Examples show a voice, never someone's words: no quotes to be copied into a story.
    assert extract_quotes(style_section(voice.style, "Example articles")) == []


def test_a_preset_name_cant_leave_the_folder(tmp_path: Path) -> None:
    for bad in ("../writer", ".hidden", "nope"):
        with pytest.raises(FileNotFoundError):
            load_voice(bad)


def test_a_preset_without_a_title_still_loads(tmp_path: Path) -> None:
    (tmp_path / "voices" / "plain").mkdir(parents=True)
    (tmp_path / "voices" / "plain" / "style.md").write_text("Just plain.\n\n## Voice\nPlain.\n")
    voice = load_voice("plain", tmp_path)
    assert voice.name == "plain" and voice.summary == "Just plain."
