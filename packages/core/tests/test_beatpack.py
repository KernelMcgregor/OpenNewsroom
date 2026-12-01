"""Loading and validating a beat pack folder."""

import shutil
from pathlib import Path

import pytest

from newsroom_core.beatpack import BeatPackError, load_beat

CITY_HALL = Path(__file__).parents[3] / "beats" / "examples" / "city-hall"


@pytest.fixture
def pack(tmp_path: Path) -> Path:
    """A writable copy of the city-hall pack."""
    return Path(shutil.copytree(CITY_HALL, tmp_path / "city-hall"))


def test_city_hall_loads() -> None:
    beat = load_beat(CITY_HALL)
    assert beat.beat.beat == "city-hall"
    assert beat.beat.approval == "queue"
    assert beat.beat.data_connector is not None
    assert beat.beat.data_connector.kind == "csv"
    assert beat.sources.x_watchlist and beat.sources.x_watchlist[0].handle == "@CityCouncil"
    assert [e.id for e in beat.entities][:2] == ["person/maria-alvarez", "org/city-council"]
    assert "## Example articles" in beat.style and "Disclosure" not in beat.style
    assert beat.index.resolve("the mayor") == "person/maria-alvarez"


def _problems(pack: Path) -> list[str]:
    with pytest.raises(BeatPackError) as exc:
        load_beat(pack)
    return exc.value.problems


def _edit(path: Path, old: str, new: str) -> None:
    text = path.read_text()
    assert old in text
    path.write_text(text.replace(old, new))


def test_missing_folder(tmp_path: Path) -> None:
    assert _problems(tmp_path / "nope") == [f"{tmp_path / 'nope'}: no beat.yaml"]


def test_every_problem_is_reported_with_its_file_and_field(pack: Path) -> None:
    _edit(pack / "beat.yaml", "approval: queue", "approval: yolo")
    _edit(pack / "beat.yaml", "llm_usd_per_day: 5", "llm_usd_per_day: -1")
    _edit(pack / "sources.yaml", "trust: high", "trust: total")
    problems = _problems(pack)
    assert any(p.startswith("beat.yaml: approval:") for p in problems)
    assert any(p.startswith("beat.yaml: budget.llm_usd_per_day:") for p in problems)
    assert any(p.startswith("sources.yaml: x_watchlist.0.trust:") for p in problems)


def test_beat_name_must_match_folder(pack: Path) -> None:
    _edit(pack / "beat.yaml", "beat: city-hall", "beat: parks")
    assert "beat.yaml: beat: 'parks' must match the folder name 'city-hall'" in _problems(pack)


def test_referenced_files_must_exist(pack: Path) -> None:
    (pack / "style.md").unlink()
    assert "beat.yaml: style: style.md does not exist" in _problems(pack)


def test_paths_may_not_leave_the_pack(pack: Path) -> None:
    _edit(pack / "beat.yaml", "style: style.md", "style: ../../etc/passwd")
    assert "beat.yaml: style: ../../etc/passwd is outside the pack" in _problems(pack)


def test_duplicate_entity_ids_and_alias_collisions(pack: Path) -> None:
    with (pack / "entities.yaml").open("a") as f:
        f.write(
            "\n- id: org/city-council\n  name: Council Two\n"
            "\n- id: org/county-council\n  name: County Council\n  aliases: [the council]\n"
        )
    problems = _problems(pack)
    assert "entities.yaml: duplicate id org/city-council" in problems
    assert "entities.yaml: 'council' names both org/city-council and org/county-council" in problems


def test_empty_style_guide(pack: Path) -> None:
    (pack / "style.md").write_text("  \n")
    assert "style.md: is empty" in _problems(pack)


def test_unsafe_yaml_is_rejected(pack: Path) -> None:
    (pack / "entities.yaml").write_text("- &a {id: org/x, name: X}\n- *a\n")
    assert any("aliases are not allowed" in p for p in _problems(pack))


def test_empty_yaml_file_is_reported_alongside_other_problems(pack: Path) -> None:
    _edit(pack / "beat.yaml", "approval: queue", "approval: yolo")
    (pack / "sources.yaml").write_text("")
    problems = _problems(pack)
    assert "sources.yaml: is empty" in problems
    assert any(p.startswith("beat.yaml: approval:") for p in problems)


def test_document_sources_must_stay_in_the_pack(pack: Path) -> None:
    _edit(pack / "sources.yaml", "path: ./archive", "path: /Users")
    assert "sources.yaml: document_sources.0.path: /Users is outside the pack" in _problems(pack)


def test_invalid_path_is_reported_not_raised(pack: Path) -> None:
    _edit(pack / "beat.yaml", "style: style.md", 'style: "a\\0b"')
    assert any("style:" in p for p in _problems(pack))


def test_style_guide_must_be_utf8(pack: Path) -> None:
    (pack / "style.md").write_bytes(b"\xff\xfe bad")
    assert "style.md: not valid UTF-8" in _problems(pack)


def test_non_string_field_is_reported_once(pack: Path) -> None:
    _edit(pack / "beat.yaml", "style: style.md", "style: 123")
    assert [p for p in _problems(pack) if "style" in p] == [
        "beat.yaml: style: 123 is not of type 'string'"
    ]


def test_load_from_current_directory(pack: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(pack)
    assert load_beat(Path(".")).beat.beat == "city-hall"


def test_data_folder_must_exist(pack: Path) -> None:
    shutil.rmtree(pack / "data")
    assert "beat.yaml: data_connector.dir: data is not a folder" in _problems(pack)


def test_x_fixture_must_exist_inside_the_pack(pack: Path) -> None:
    (pack / "fixtures" / "x_posts.json").unlink()
    assert "sources.yaml: x_fixture: fixtures/x_posts.json does not exist" in _problems(pack)


def test_story_type_templates_load_from_the_pack(tmp_path: Path) -> None:
    import shutil

    pack = load_beat(CITY_HALL)
    assert {"breaking", "follow_up", "preview", "recap", "stat_feature", "brief"} <= set(
        pack.templates
    )
    assert "first sentence" in pack.templates["breaking"]
    copy = Path(shutil.copytree(CITY_HALL, tmp_path / "city-hall"))
    (copy / "story_types" / "opinion.md").write_text("Say what you think.")
    with pytest.raises(BeatPackError, match=r"story_types/opinion\.md"):
        load_beat(copy)


@pytest.mark.parametrize(("name", "content", "problem"), [
    ("breaking.md", "", "is empty"),
    ("breaking.txt", "Lede first.", "not a story type"),
])  # fmt: skip
def test_a_bad_template_file_is_a_problem(tmp_path: Path, name: str, content: str,
                                          problem: str) -> None:  # fmt: skip
    copy = Path(shutil.copytree(CITY_HALL, tmp_path / "city-hall"))
    (copy / "story_types" / name).write_text(content)
    with pytest.raises(BeatPackError, match=problem):
        load_beat(copy)


def test_the_beats_news_judgment_is_optional(pack: Path) -> None:
    (pack / "news.md").unlink(missing_ok=True)
    assert load_beat(pack).news == ""
    (pack / "news.md").write_text("Sharp public exchanges between members are news here.\n")
    assert load_beat(pack).news == "Sharp public exchanges between members are news here."


@pytest.mark.parametrize(
    ("content", "problem"),
    [(b" \n", "news.md: is empty"), (b"\xff\xfe", "news.md: not valid UTF-8")],
)
def test_a_bad_news_judgment_file_is_a_problem(pack: Path, content: bytes, problem: str) -> None:
    (pack / "news.md").write_bytes(content)
    assert problem in _problems(pack)


def test_the_editorial_line_is_read_from_the_house_style(pack: Path) -> None:
    assert load_beat(pack).editorial_line == ""  # the example states none
    style = pack / "style.md"
    style.write_text(style.read_text() + "\n## Editorial line\n- Transit-first.\n")
    assert load_beat(pack).editorial_line == "- Transit-first."


def _fingerprint_json() -> str:
    from newsroom_agents.fingerprint import build_fingerprint

    samples = [
        "The council met on Tuesday. It voted on the bus plan. The vote was close, but it passed."
        " So the buses run later now. Riders asked for this for years. But the money is tight.",
        "Nobody likes a cut. But this one was coming. The mayor said so in March, and again in "
        "May. So nobody should be surprised. Still, the parks crowd is angry.",
    ]
    return build_fingerprint(samples).model_dump_json()


def test_a_voice_fingerprint_is_optional_and_read_from_voice_json(pack: Path) -> None:
    """ADR 0054: a custom voice's fingerprint ships with its pack as voice.json."""
    assert load_beat(pack).voice is None
    (pack / "voice.json").write_text(_fingerprint_json())
    voice = load_beat(pack).voice
    assert voice is not None and voice.samples == 2


@pytest.mark.parametrize(
    ("content", "problem"),
    [
        (b"{not json", "voice.json: not valid JSON"),
        (b"\xff\xfe", "voice.json: not valid UTF-8"),
        (b'{"version": 1}', "voice.json: <root>: 'samples' is a required property"),
        (b"[]", "voice.json: <root>: [] is not of type 'object'"),
    ],
)
def test_a_bad_voice_file_is_a_problem(pack: Path, content: bytes, problem: str) -> None:
    (pack / "voice.json").write_bytes(content)
    assert any(p.startswith(problem) for p in _problems(pack))


def test_a_voice_file_with_nan_or_infinity_is_a_problem(pack: Path) -> None:
    good = _fingerprint_json()
    (pack / "voice.json").write_text(good.replace('"std":', '"std":NaN,"_":', 1))
    assert any("NaN is not a number JSON allows" in p for p in _problems(pack))


@pytest.mark.parametrize(
    ("lines", "problem"),
    [
        ("timezone: Mars/Olympus\n", "beat.yaml: timezone: 'Mars/Olympus' is not a time zone"),
        ("quiet_hours: {start: '07:00', end: '07:00'}\n", "beat.yaml: quiet_hours: quiet hours "
         "can't start and end at the same time"),
        ("quiet_hours: {start: '7am', end: '08:00'}\n", "beat.yaml: quiet_hours.start"),
        ("fast_lane_minutes: 10\n", "beat.yaml: fast_lane_minutes"),
    ],
)  # fmt: skip
def test_a_bad_cadence_is_a_problem(pack: Path, lines: str, problem: str) -> None:
    """ADR 0065: the time zone, quiet hours and fast-lane interval are checked with the pack."""
    beat = pack / "beat.yaml"
    beat.write_text(beat.read_text() + lines)
    assert any(p.startswith(problem) for p in _problems(pack)), _problems(pack)


def test_a_good_cadence_loads(pack: Path) -> None:
    beat = pack / "beat.yaml"
    beat.write_text(beat.read_text() + "timezone: Europe/London\nfast_lane_minutes: 5\n"
                    "quiet_hours: {start: '23:00', end: '07:00'}\n")  # fmt: skip
    loaded = load_beat(pack).beat
    assert (loaded.timezone, loaded.fast_lane_minutes) == ("Europe/London", 5)
