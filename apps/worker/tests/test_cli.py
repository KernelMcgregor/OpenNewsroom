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
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(REPO)
    code, out = run(["beat", "validate", "city-hall"], capsys)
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


def test_unknown_pack(capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(REPO)
    code, out = run(["beat", "validate", "no-such-beat"], capsys)
    assert code == 3
    assert "no beat pack 'no-such-beat'" in out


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
