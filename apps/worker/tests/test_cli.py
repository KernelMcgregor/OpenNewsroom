"""`newsroom beat validate`: every problem with its file and field, and a clear exit code."""

import shutil
from pathlib import Path

import pytest

from newsroom_worker.cli import main

REPO = Path(__file__).parents[3]
CITY_HALL = REPO / "beats" / "examples" / "city-hall"


def run(args: list[str], capsys: pytest.CaptureFixture[str]) -> tuple[int, str]:
    code = main(args)
    out = capsys.readouterr()
    return code, out.out + out.err


def test_city_hall_is_valid_by_name(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(REPO)
    code, out = run(["beat", "validate", "city-hall", "--home", str(tmp_path / "home")], capsys)
    assert code == 0, out
    assert "city-hall: OK" in out
    assert "4 entities" in out


def test_validate_by_path(capsys: pytest.CaptureFixture[str]) -> None:
    code, _ = run(["beat", "validate", str(CITY_HALL)], capsys)
    assert code == 0


def test_problems_from_pack_and_data_are_all_listed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    pack = Path(shutil.copytree(CITY_HALL, tmp_path / "city-hall"))
    beat = pack / "beat.yaml"
    beat.write_text(beat.read_text().replace("approval: queue", "approval: yolo"))
    code, out = run(["beat", "validate", str(pack)], capsys)
    assert code == 1
    assert "beat.yaml: approval:" in out


def test_entity_missing_from_data_fails(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    pack = Path(shutil.copytree(CITY_HALL, tmp_path / "city-hall"))
    people = pack / "data" / "people.csv"
    people.write_text(people.read_text().replace("1234,", "9999,"))
    code, out = run(["beat", "validate", str(pack)], capsys)
    assert code == 1
    assert "person/maria-alvarez: data_key 1234 is not in people.csv" in out


def test_bad_data_file_fails(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    pack = Path(shutil.copytree(CITY_HALL, tmp_path / "city-hall"))
    (pack / "data" / "orgs.csv").write_text("name\nNo id column\n")
    code, out = run(["beat", "validate", str(pack)], capsys)
    assert code == 1
    assert "data/orgs.csv: no id column" in out


def test_unknown_pack(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(REPO)
    code, out = run(["beat", "validate", "no-such-beat", "--home", str(tmp_path / "home")], capsys)
    assert code == 3
    assert "no beat 'no-such-beat' in this newsroom" in out


def test_no_command_prints_help(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main([])
    assert exc.value.code == 2


def test_beats_dir_finds_packs_from_anywhere(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    code, _ = run(["beat", "validate", "--beats-dir", str(REPO / "beats"), "city-hall"], capsys)
    assert code == 0
    monkeypatch.setenv("NEWSROOM_BEATS", str(REPO / "beats"))
    code, _ = run(["beat", "validate", "city-hall"], capsys)
    assert code == 0


def test_bare_name_is_not_shadowed_by_a_local_folder(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    local = Path(shutil.copytree(CITY_HALL, tmp_path / "city-hall"))
    beat = local / "beat.yaml"
    beat.write_text(beat.read_text().replace("approval: queue", "approval: yolo"))
    monkeypatch.chdir(tmp_path)
    beats = ["--beats-dir", str(REPO / "beats")]
    assert run(["beat", "validate", *beats, "city-hall"], capsys)[0] == 0
    assert run(["beat", "validate", *beats, "./city-hall"], capsys)[0] == 1


def test_a_bad_schedule_fails(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    pack = Path(shutil.copytree(CITY_HALL, tmp_path / "city-hall"))
    beat = pack / "beat.yaml"
    beat.write_text(beat.read_text().replace('"0 */3 * * *"', '"0 */3 * * 9"'))
    code, out = run(["beat", "validate", str(pack)], capsys)
    assert code == 1
    assert "beat.yaml: schedule:" in out and "outside 0-7" in out


def test_beats_live_in_the_newsroom(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """ADR 0034: import a pack folder, list, export, remove; a beat name resolves in the home."""
    home = ["--home", str(tmp_path / "home")]
    code, out = run(["beat", "import", str(CITY_HALL), *home], capsys)
    assert code == 0 and "city-hall: imported" in out
    code, out = run(["beat", "import", str(CITY_HALL), *home], capsys)
    assert code == 1 and "already a beat" in out
    code, out = run(["beat", "list", *home, "--beats-dir", str(tmp_path / "none")], capsys)
    assert code == 0 and "city-hall  City Hall  (ok)" in out
    code, out = run(["beat", "validate", "city-hall", *home,
                     "--beats-dir", str(tmp_path / "none")], capsys)  # fmt: skip
    assert code == 0 and "[this newsroom]" in out
    code, out = run(["beat", "export", "city-hall", str(tmp_path / "out"), *home], capsys)
    assert code == 0 and (tmp_path / "out" / "city-hall" / "beat.yaml").is_file()
    code, out = run(["beat", "remove", "city-hall", *home], capsys)
    assert code == 0 and "stories, memory and data files are kept" in out  # #294
    code, out = run(["beat", "remove", "city-hall", *home], capsys)
    assert code == 3


def test_folder_beats_are_never_imported_unasked(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    beats = tmp_path / "beats"
    shutil.copytree(CITY_HALL, beats / "examples" / "city-hall")
    common = ["--home", str(tmp_path / "home"), "--beats-dir", str(beats)]
    code, out = run(["beat", "list", *common], capsys)
    assert code == 0 and "city-hall" not in out  # a newsroom starts with no beats
    code, out = run(["run", "city-hall", "--once", "--offline", *common], capsys)
    assert code == 3 and "newsroom beat import" in out and "examples/city-hall" in out


def test_a_beats_settings_are_shown_and_changed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """ADR 0067: `newsroom beat settings` shows every step-1 setting, and changes the ones
    given with the same flags as `beat probe`, checked before anything is saved."""
    home = ["--home", str(tmp_path / "home")]
    run(["beat", "import", str(CITY_HALL), *home], capsys)
    code, out = run(["beat", "settings", "city-hall", *home], capsys)
    assert code == 0, out
    assert "approval: queue" in out and "schedule: 0 */3 * * *" in out
    assert "voice: written in style.md" in out and "time zone: UTC" in out
    code, out = run(["beat", "settings", "city-hall", "--depth", "deep", "--sides",
                     "lean_to_line", "--quiet", "23:00-07:00", "--voice", "wire", *home],
                    capsys)  # fmt: skip
    assert code == 0, out
    assert "saved" in out and "research: deep, sides lean_to_line" in out
    assert "quiet hours: 23:00-07:00" in out and "voice: wire" in out
    code, out = run(["beat", "settings", "city-hall", "--depth", "quick", "--quiet", "off",
                     *home], capsys)  # fmt: skip
    assert code == 0 and "research: quick" in out and "quiet hours: none" in out
    code, out = run(["beat", "settings", "city-hall", "--sides", "full_picture", *home], capsys)
    assert code == 1 and "only with research depth deep" in out
    code, out = run(["beat", "settings", "nope", *home], capsys)
    assert code == 3 and "no beat 'nope'" in out
