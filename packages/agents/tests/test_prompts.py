"""Prompts load from prompts/<name>/, fill only trusted values, and carry a content version."""

from pathlib import Path

import pytest

from newsroom_agents.prompts import load_prompt


def write(root: Path, name: str, system: str, request: str) -> None:
    (root / name).mkdir(parents=True)
    (root / name / "system.md").write_text(system)
    (root / name / "request.md").write_text(request)


def test_load_and_fill(tmp_path: Path) -> None:
    write(tmp_path, "desk", "You edit.\n", "Beat: $beat\n")
    prompt = load_prompt("desk", tmp_path)
    assert prompt.system == "You edit."
    assert prompt.fill(beat="city-hall") == "Beat: city-hall"


def test_version_changes_with_content(tmp_path: Path) -> None:
    write(tmp_path, "a", "One.", "$x")
    write(tmp_path, "b", "Two.", "$x")
    a, b = load_prompt("a", tmp_path), load_prompt("b", tmp_path)
    assert len(a.version) == 12 and a.version != b.version


def test_missing_placeholder_value_is_an_error(tmp_path: Path) -> None:
    write(tmp_path, "desk", "You edit.", "Beat: $beat, entities: $entities")
    with pytest.raises(KeyError, match="entities"):
        load_prompt("desk", tmp_path).fill(beat="x")


def test_unknown_prompt(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="nope"):
        load_prompt("nope", tmp_path)


def test_the_repos_desk_prompt_loads() -> None:
    prompt = load_prompt("desk")
    assert "desk editor" in prompt.system
    assert "city-hall" in prompt.fill(beat="city-hall", entities="the mayor")
