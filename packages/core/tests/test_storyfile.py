"""Story markdown files: load, validate, save, round-trip."""

from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest

from newsroom_core.storyfile import (
    StoryFile,
    StoryFileError,
    export_story,
    load_story,
    parse_story,
    render_story,
    save_story,
    validate_story,
)

EXAMPLE = Path(__file__).parents[2] / "schema" / "examples" / "transit-budget-vote-delayed.md"


def example_text() -> str:
    return EXAMPLE.read_text()


def test_example_round_trips_byte_for_byte() -> None:
    text = example_text()
    assert render_story(parse_story(text)) == text


def test_load_then_save_reproduces_the_file(tmp_path: Path) -> None:
    out = tmp_path / "stories" / "2026" / "11" / "24" / "story.md"
    save_story(load_story(EXAMPLE), out)
    assert out.read_text() == example_text()


def test_render_is_idempotent() -> None:
    once = render_story(parse_story(example_text()))
    assert render_story(parse_story(once)) == once


def test_a_version_1_file_loads_and_saves_without_its_disclosure(tmp_path: Path) -> None:
    old = example_text().replace("schema_version: 3\n", "schema_version: 1\n", 1)
    old = old.replace("channels:\n", "ai_disclosure: Drafted with AI agents.\nchannels:\n", 1)
    assert "ai_disclosure" in old and "schema_version: 1" in old
    story = parse_story(old)
    assert story == parse_story(example_text())  # ADR 0038: only the line is dropped
    out = tmp_path / "story.md"
    save_story(story, out)
    assert out.read_text() == example_text()


def test_parsed_story_has_typed_frontmatter_and_exact_body() -> None:
    story = parse_story(example_text())
    assert story.frontmatter.id == "st_01JD8K3Q5Z7X9V2B4N6M8P0R1T"
    assert story.frontmatter.created == datetime(2026, 11, 24, 14, 5, tzinfo=UTC)
    assert story.body.startswith("\nThe City Council has pushed")


def _replace_body(text: str, body: str) -> str:
    head, _ = text.split("\n---\n", 1)
    return head + "\n---\n" + body


@pytest.mark.parametrize(
    "body",
    [
        "",
        "\nNo trailing newline",
        "\nA horizontal rule\n\n---\n\nmust not end the frontmatter.\n",
        "\nUnicode and quotes stay exact: \u201cWe\u2019re not done yet,\u201d she said.  \n\n",
        "\n\tTabs, trailing spaces   \nand CRLF\r\n",
    ],
)
def test_body_is_preserved_exactly(body: str) -> None:
    text = _replace_body(example_text(), body)
    story = parse_story(text)
    assert story.body == body
    assert render_story(story) == text


def test_unquoted_timestamp_stays_a_string() -> None:
    # YAML would turn this into a datetime; the loader keeps it as written.
    text = example_text().replace(
        'created: "2026-11-24T14:05:00Z"', "created: 2026-11-24T14:05:00Z"
    )
    assert text != example_text()
    assert parse_story(text).frontmatter.created == datetime(2026, 11, 24, 14, 5, tzinfo=UTC)


BROKEN = {
    "no frontmatter": "Just a body.\n",
    "unclosed frontmatter": "---\nschema_version: 1\n",
    "frontmatter is a list": "---\n- a\n- b\n---\nbody\n",
    "invalid yaml": "---\nheadline: [unclosed\n---\nbody\n",
    "python object tag": "---\nheadline: !!python/object/apply:os.system ['echo hi']\n---\n",
}


@pytest.mark.parametrize("text", BROKEN.values(), ids=BROKEN.keys())
def test_malformed_files_raise_story_file_error(text: str) -> None:
    with pytest.raises(StoryFileError):
        parse_story(text)


def test_schema_violations_name_the_field() -> None:
    text = example_text().replace("verdict: pass", "verdict: probably", 1)
    with pytest.raises(StoryFileError, match=r"claims\.0\.verdict"):
        parse_story(text)


def test_schema_only_rules_are_enforced() -> None:
    # Duplicate entities pass the Pydantic model but not the JSON Schema.
    text = example_text().replace("- org/city-council", "- person/maria-alvarez", 1)
    with pytest.raises(StoryFileError, match="entities"):
        parse_story(text)


def test_claim_evidence_must_be_listed_in_sources() -> None:
    text = example_text().replace("- ev_124\n", "- ev_999\n", 1)
    with pytest.raises(StoryFileError, match="ev_999"):
        parse_story(text)


def test_save_refuses_an_invalid_story_and_writes_nothing(tmp_path: Path) -> None:
    story = parse_story(example_text())
    bad = StoryFile(
        frontmatter=story.frontmatter.model_copy(
            update={"created": datetime(2026, 11, 24, 14, 5, 0, 500000, tzinfo=UTC)}
        ),
        body=story.body,
    )
    out = tmp_path / "story.md"
    with pytest.raises(StoryFileError, match="created"):
        save_story(bad, out)
    assert not out.exists()
    assert list(tmp_path.iterdir()) == []


def test_saved_files_are_world_readable_and_keep_their_mode(tmp_path: Path) -> None:
    out = tmp_path / "story.md"
    save_story(load_story(EXAMPLE), out)
    assert out.stat().st_mode & 0o777 == 0o644
    out.chmod(0o640)
    save_story(load_story(EXAMPLE), out)
    assert out.stat().st_mode & 0o777 == 0o640


def test_line_endings_survive_load_and_save(tmp_path: Path) -> None:
    # A quote spanning CRLF or a lone CR must not be rewritten on the way through.
    raw = _replace_body(example_text(), '\nShe said "a\r\nb" and c\rd.\r\n').encode()
    src, out = tmp_path / "in.md", tmp_path / "out.md"
    src.write_bytes(raw)
    story = load_story(src)
    assert story.body == '\nShe said "a\r\nb" and c\rd.\r\n'
    save_story(story, out)
    assert out.read_bytes() == raw


def test_duplicate_keys_are_rejected() -> None:
    text = example_text().replace("status: approved\n", "status: approved\nstatus: rejected\n")
    with pytest.raises(StoryFileError, match="duplicate key 'status'"):
        parse_story(text)


def test_yaml_aliases_are_rejected() -> None:
    text = example_text().replace("beat: city-hall\n", "beat: &b city-hall\n")
    text = text.replace("thread: thread/transit-budget\n", "thread: *b\n")
    with pytest.raises(StoryFileError, match="alias"):
        parse_story(text)


def test_save_through_a_symlink_writes_the_target(tmp_path: Path) -> None:
    target, link = tmp_path / "target.md", tmp_path / "link.md"
    target.write_text("old")
    link.symlink_to(target)
    save_story(load_story(EXAMPLE), link)
    assert link.is_symlink()
    assert target.read_text() == example_text()


@pytest.mark.parametrize(
    "raw", [b"\xff\xfe not utf-8", b"\xef\xbb\xbf---\nschema_version: 1\n---\n"], ids=["bad", "bom"]
)
def test_undecodable_or_bom_files_raise_story_file_error(tmp_path: Path, raw: bytes) -> None:
    src = tmp_path / "story.md"
    src.write_bytes(raw)
    with pytest.raises(StoryFileError, match=str(src)):
        load_story(src)


def test_closing_delimiter_at_end_of_file_means_empty_body() -> None:
    head, _ = example_text().split("\n---\n", 1)
    assert parse_story(head + "\n---").body == ""


def test_validate_story_is_the_check_before_any_row_is_stored() -> None:
    story = parse_story(example_text())
    validate_story(story)  # a valid story passes quietly
    bad = story.frontmatter.model_copy(
        update={"claims": [story.frontmatter.claims[0].model_copy(update={"via": ["ev_missing"]})]}
    )
    with pytest.raises(StoryFileError, match="ev_missing"):
        validate_story(type(story)(bad, story.body))


def test_export_writes_by_day_and_slug_and_overwrites_only_its_own_copy(tmp_path: Path) -> None:
    story = parse_story(example_text())
    first = export_story(story, tmp_path)
    assert first.relative_to(tmp_path).parts[:3] == tuple(
        story.frontmatter.created.strftime("%Y/%m/%d").split("/")
    )
    assert export_story(story, tmp_path) == first  # the same story: the same file
    assert parse_story(first.read_text()).frontmatter.id == story.frontmatter.id
    other = story.frontmatter.model_copy(update={"id": "st_01JB0000000000000000000099"})
    second = export_story(type(story)(other, story.body), tmp_path)
    assert second != first and second.name.endswith("-2.md")
    assert parse_story(first.read_text()).frontmatter.id == story.frontmatter.id  # untouched


def test_only_a_persons_story_has_claims_with_no_sources() -> None:
    """ADR 0046: a person's claims are kept, checked by nothing; an agent's always cite."""
    from newsroom_core.storyfile import StoryFileError, parse_story, validate_story
    from newsroom_schema import Story

    story = parse_story(example_text())
    claims = [{"text": "Something", "verdict": "needs_review", "via": []}]
    data = {**story.frontmatter.model_dump(mode="json", exclude_none=True), "claims": claims}
    with pytest.raises(StoryFileError, match=r"claims\.0\.via"):  # the schema's if/then
        validate_story(replace(story, frontmatter=Story.model_validate(data)))
    human = Story.model_validate({**data, "author": "human"})
    validate_story(replace(story, frontmatter=human))
