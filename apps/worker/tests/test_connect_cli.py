"""`newsroom connect` (ADR 0068): add, test, list and remove the newsroom's database
connections. A password is asked for hidden, never taken as a flag."""

import os
import sqlite3
from pathlib import Path

import pytest

from newsroom_core.settings import read_settings
from newsroom_worker.cli import main


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in [k for k in os.environ if k.startswith("NEWSROOM_DB_")]:
        monkeypatch.delenv(key, raising=False)


def run(args: list[str], capsys: pytest.CaptureFixture[str]) -> tuple[int, str]:
    code = main(args)
    out = capsys.readouterr()
    return code, out.out + out.err


def test_a_sqlite_connection_is_added_tested_listed_and_removed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    db = tmp_path / "mma.db"
    with sqlite3.connect(db) as conn:
        conn.execute("CREATE TABLE fighters (id INTEGER PRIMARY KEY)")
    home = ["--home", str(tmp_path / "home")]
    code, out = run(["connect", "add", "mma", "--sqlite", str(db), *home], capsys)
    assert code == 0 and "mma: saved" in out and "1 table" in out
    code, out = run(["connect", "list", *home], capsys)
    assert code == 0 and f"mma  sqlite  {db}" in out
    code, out = run(["connect", "test", "mma", *home], capsys)
    assert code == 0 and "read-only" in out and "fighters" in out
    code, out = run(["connect", "remove", "mma", *home], capsys)
    assert code == 0 and "removed" in out
    code, out = run(["connect", "test", "mma", *home], capsys)
    assert code == 3 and "no connection 'mma'" in out


def test_a_postgres_password_is_asked_for_hidden_and_the_role_sql_shown(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("getpass.getpass", lambda prompt: "hunter2-long")
    home = ["--home", str(tmp_path / "home")]
    code, out = run(["connect", "add", "ufc", "--postgres", "--host", "nowhere.invalid",
                     "--database", "ufc", "--user", "newsroom_reader", *home], capsys)  # fmt: skip
    assert code == 0 and "ufc: saved" in out and "not safe to use yet" in out
    assert 'CREATE ROLE "newsroom_reader"' in out and "GRANT SELECT" in out
    assert "hunter2" not in out  # never echoed
    assert read_settings(tmp_path / "home")["NEWSROOM_DB_UFC_PASSWORD"] == "hunter2-long"
    code, out = run(["connect", "test", "ufc", *home], capsys)  # nowhere to reach
    assert code == 1 and "hunter2" not in out


def test_a_connection_url_is_asked_for_hidden_too(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    url = "postgresql://r:pw@nowhere.invalid/x"
    monkeypatch.setattr("getpass.getpass", lambda prompt: url)
    home = ["--home", str(tmp_path / "home")]
    code, out = run(["connect", "add", "pg", "--postgres", "--url", *home], capsys)
    assert code == 0 and "pg: saved" in out and "pw@" not in out


def test_a_connection_its_kind_cant_use_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    home = ["--home", str(tmp_path / "home")]
    code, out = run(["connect", "add", "x", "--sqlite", str(tmp_path / "none.db"), *home], capsys)
    assert code == 1 and "no database file" in out
    code, out = run(["connect", "add", "Bad-Name", "--sqlite", "x.db", *home], capsys)
    assert code == 1 and "name" in out
    code, out = run(["connect", "list", *home], capsys)
    assert code == 0 and "no connections yet" in out


def test_what_the_flags_lack_is_said_before_the_password_is_asked(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def never(prompt: str) -> str:
        raise AssertionError("asked for a password before checking the rest")

    monkeypatch.setattr("getpass.getpass", never)
    home = ["--home", str(tmp_path / "home")]
    code, out = run(["connect", "add", "ufc", "--postgres", "--host", "h", "--database", "d",
                     *home], capsys)  # fmt: skip
    assert code == 1 and "user" in out
    code, out = run(["connect", "add", "x", "--sqlite", "f.db", "--host", "h", *home], capsys)
    assert code == 1 and "--host" in out
    code, out = run(["connect", "add", "pg", "--postgres", "--url", "--no-password", *home],
                    capsys)  # fmt: skip
    assert code == 1 and "--no-password" in out


def test_a_blank_password_keeps_the_saved_one_and_no_password_clears_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    home = ["--home", str(tmp_path / "home")]
    flags = ["--postgres", "--host", "nowhere.invalid", "--database", "ufc", "--user", "r"]
    monkeypatch.setattr("getpass.getpass", lambda prompt: "first-password")
    run(["connect", "add", "ufc", *flags, *home], capsys)
    monkeypatch.setattr("getpass.getpass", lambda prompt: "")
    run(["connect", "add", "ufc", *flags, *home], capsys)
    assert read_settings(tmp_path / "home")["NEWSROOM_DB_UFC_PASSWORD"] == "first-password"
    run(["connect", "add", "ufc", *flags, "--no-password", *home], capsys)
    assert "NEWSROOM_DB_UFC_PASSWORD" not in read_settings(tmp_path / "home")


def test_a_connections_structure_is_shown_and_checked(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """ADR 0069: `connect schema` shows what it holds, never a value; `connect check` says what
    changed since the last read."""
    sql = Path(__file__).parents[3] / "beats" / "examples" / "city-hall" / "data" / "city-hall.sql"
    db = tmp_path / "hall.db"
    with sqlite3.connect(db) as conn:
        conn.executescript(sql.read_text())
    home = ["--home", str(tmp_path / "home")]
    run(["connect", "add", "hall", "--sqlite", str(db), *home], capsys)
    code, out = run(["connect", "schema", "hall", *home], capsys)
    assert code == 0 and "members  (table)" in out  # never counted (ADR 0069)
    assert "  email  TEXT" in out and "member_votes.member_id -> members.id" in out
    assert "malvarez" not in out  # never a value
    code, out = run(["connect", "check", "hall", *home], capsys)
    assert code == 0 and "unchanged" in out
    with sqlite3.connect(db) as conn:
        conn.execute("ALTER TABLE members ADD COLUMN phone TEXT")
    code, out = run(["connect", "check", "hall", *home], capsys)
    assert code == 2 and "added column members.phone" in out


def test_the_owners_choices_are_made_and_shown_from_the_cli(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """ADR 0069: sampling off until turned on; a column off is never queried; an excluded
    table is as if it didn't exist; a broken join is said."""
    sql = Path(__file__).parents[3] / "beats" / "examples" / "city-hall" / "data" / "city-hall.sql"
    db = tmp_path / "hall.db"
    with sqlite3.connect(db) as conn:
        conn.executescript(sql.read_text())
    home = ["--home", str(tmp_path / "home")]
    run(["connect", "add", "hall", "--sqlite", str(db), *home], capsys)
    run(["connect", "check", "hall", *home], capsys)
    code, out = run(["connect", "usage", "hall", *home], capsys)
    assert code == 0 and "sampling: off" in out and "turn on sampling" in out
    assert run(["connect", "sampling", "hall", "on", *home], capsys)[0] == 0
    assert run(["connect", "column", "hall", "members.email", "off", *home], capsys)[0] == 0
    assert run(["connect", "exclude", "hall", "member_votes", *home], capsys)[0] == 0
    code, out = run(["connect", "usage", "hall", *home], capsys)
    assert "sampling: on" in out and "members: id, name, title, ward" in out
    assert "off: members.email" in out and "excluded: member_votes" in out
    assert "members and votes can no longer be joined through member_votes" in out
    code, out = run(["connect", "exclude", "hall", "nope", *home], capsys)
    assert code == 1 and "no table nope" in out
    # Everything back on for the whole connection, at once
    assert run(["connect", "include", "hall", *home], capsys)[0] == 2
    code, out = run(["connect", "include", "hall", "--all", *home], capsys)
    assert code == 0 and "off:" not in out and "excluded:" not in out
    assert "members: id, name, title, ward, email" in out


def test_samples_are_taken_and_shown_from_the_cli(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    sql = Path(__file__).parents[3] / "beats" / "examples" / "city-hall" / "data" / "city-hall.sql"
    db = tmp_path / "hall.db"
    with sqlite3.connect(db) as conn:
        conn.executescript(sql.read_text())
    home = ["--home", str(tmp_path / "home")]
    run(["connect", "add", "hall", "--sqlite", str(db), *home], capsys)
    run(["connect", "check", "hall", *home], capsys)
    code, out = run(["connect", "sample", "hall", *home], capsys)
    assert code == 1 and "sampling is off" in out
    assert "not sampled yet" in run(["connect", "sample", "hall", "--show", *home], capsys)[1]
    run(["connect", "sampling", "hall", "on", *home], capsys)
    run(["connect", "column", "hall", "members.email", "off", *home], capsys)
    code, out = run(["connect", "sample", "hall", *home], capsys)
    assert code == 0 and "members.name: " in out and "Maria Alvarez" in out
    assert "votes.held_on: " in out and "(2026-11-04 to 2026-11-18)" in out
    assert "email" not in out and "city.example" not in out
    code, out = run(["connect", "sample", "hall", "--show", *home], capsys)
    assert code == 0 and out.startswith("taken ") and "Maria Alvarez" in out


def test_a_beat_is_attached_and_detached_from_the_cli(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    sql = Path(__file__).parents[3] / "beats" / "examples" / "city-hall" / "data" / "city-hall.sql"
    db = tmp_path / "hall.db"
    with sqlite3.connect(db) as conn:
        conn.executescript(sql.read_text())
    home = ["--home", str(tmp_path / "home")]
    examples = str(Path(__file__).parents[3] / "beats" / "examples" / "city-hall")
    assert run(["beat", "import", examples, *home], capsys)[0] == 0
    run(["connect", "add", "hall", "--sqlite", str(db), *home], capsys)
    run(["connect", "check", "hall", *home], capsys)
    code, out = run(["connect", "attach", "hall", "city-hall", *home], capsys)
    assert code == 1 and "turn on sampling for at least one table" in out
    run(["connect", "sampling", "hall", "on", *home], capsys)
    code, out = run(["connect", "attach", "hall", "city-hall", "--table", "votes", *home], capsys)
    assert code == 0 and "attached to city-hall" in out and "votes: id, title" in out
    assert "members" not in out
    assert "beat city-hall: votes" in run(["connect", "usage", "hall", *home], capsys)[1]
    assert run(["connect", "detach", "hall", "city-hall", *home], capsys)[0] == 0
    assert run(["connect", "detach", "hall", "city-hall", *home], capsys)[0] == 3


def test_meanings_are_written_confirmed_and_shown_from_the_cli(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    sql = Path(__file__).parents[3] / "beats" / "examples" / "city-hall" / "data" / "city-hall.sql"
    db = tmp_path / "hall.db"
    with sqlite3.connect(db) as conn:
        conn.executescript(sql.read_text())
    home = ["--home", str(tmp_path / "home")]
    run(["connect", "add", "hall", "--sqlite", str(db), *home], capsys)
    run(["connect", "check", "hall", *home], capsys)
    assert "no meanings yet" in run(["connect", "meanings", "hall", *home], capsys)[1]
    code, out = run(["connect", "meaning", "hall", "members.ward", "--meaning",
                     "council ward number", *home], capsys)  # fmt: skip
    assert code == 0 and "✓ ward: council ward number" in out and "version 1" in out
    code, out = run(["connect", "meaning", "hall", "votes", "--kind", "records",
                     "--description", "council votes", *home], capsys)  # fmt: skip
    assert "✓ votes: records, council votes" in out
    assert run(["connect", "meaning", "hall", "votes", *home], capsys)[0] == 2
    code, out = run(["connect", "confirm", "hall", "members.email", *home], capsys)
    assert code == 1 and "no meaning yet" in out
    exported = tmp_path / "home" / "connections" / "hall" / "dictionary.yaml"
    assert "council ward number" in exported.read_text()
    code, out = run(["connect", "meanings", "hall", "--import", str(exported), *home], capsys)
    assert code == 0 and "version 3" in out


def test_meanings_are_drafted_from_the_cli(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from typing import Any

    from newsroom_agents.models import ModelError, ModelTask, ScriptedModel
    from newsroom_worker import cli

    sql = Path(__file__).parents[3] / "beats" / "examples" / "city-hall" / "data" / "city-hall.sql"
    db = tmp_path / "hall.db"
    with sqlite3.connect(db) as conn:
        conn.executescript(sql.read_text())
    home = ["--home", str(tmp_path / "home")]
    run(["connect", "add", "hall", "--sqlite", str(db), *home], capsys)
    run(["connect", "check", "hall", *home], capsys)

    def reply(task: ModelTask) -> dict[str, Any]:
        return {"tables": [
            {"name": "members", "description": "council members", "kind": "records",
             "flag": None, "columns": [
                 {"name": "name", "meaning": "full name, e.g. Maria Alvarez", "unit": None,
                  "null_means": None, "flag": None},
                 {"name": "ward", "meaning": "council ward", "unit": None, "null_means": None,
                  "flag": None}]},
            {"name": "payroll", "description": "x", "kind": None, "flag": None,
             "columns": []}]}  # fmt: skip

    class Models:
        strong = ScriptedModel({"connect.describe": reply})

    monkeypatch.setattr(cli, "open_models", lambda: Models())
    code, out = run(["connect", "describe", "hall", *home], capsys)
    assert code == 1 and "turn on sampling first" in out
    run(["connect", "sampling", "hall", "on", *home], capsys)
    code, out = run(["connect", "describe", "hall", *home], capsys)
    assert code == 0 and "· ward: council ward" in out
    assert "left out by the model: " in out and "member_votes" in out
    assert "named a value from the data" in out and "members.name" in out
    assert "wasn't shown, dropped" in out and "payroll" in out

    def broken() -> Any:
        raise ModelError("claude isn't installed")

    monkeypatch.setattr(cli, "open_models", broken)
    code, out = run(["connect", "describe", "hall", *home], capsys)
    assert code == 1 and "claude isn't installed" in out


def test_example_claims_are_added_listed_and_removed_from_the_cli(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The owner's example claims with their SQL (ADR 0071), each checked before it's kept."""
    sql = Path(__file__).parents[3] / "beats" / "examples" / "city-hall" / "data" / "city-hall.sql"
    db = tmp_path / "hall.db"
    with sqlite3.connect(db) as conn:
        conn.executescript(sql.read_text())
    home = ["--home", str(tmp_path / "home")]
    run(["connect", "add", "hall", "--sqlite", str(db), *home], capsys)
    run(["connect", "check", "hall", *home], capsys)
    # Nothing is usable until sampling is on: no example can read anything yet
    code, out = run(["connect", "examples", "hall", "--claim", "The parks vote passed", "--sql",
                     "SELECT v.title FROM votes v", *home], capsys)  # fmt: skip
    assert code == 1
    run(["connect", "sampling", "hall", "on", *home], capsys)
    assert "no examples yet" in run(["connect", "examples", "hall", *home], capsys)[1]
    code, out = run(["connect", "examples", "hall", "--claim", "The parks vote passed", "--sql",
                     "SELECT v.title, v.result FROM votes v", *home], capsys)  # fmt: skip
    assert code == 0 and "1. The parks vote passed\n   SELECT v.title, v.result FROM votes v" in out
    code, out = run(["connect", "examples", "hall", "--claim", "Wipe it", "--sql",
                     "DELETE FROM votes", *home], capsys)  # fmt: skip
    assert code == 1 and "Wipe it" not in run(["connect", "examples", "hall", *home], capsys)[1]
    assert run(["connect", "examples", "hall", "--claim", "Only a claim", *home], capsys)[0] == 2
    both = ["connect", "examples", "hall", "--remove", "1", "--claim", "x", "--sql", "y", *home]
    assert run(both, capsys)[0] == 2
    code, out = run(["connect", "examples", "hall", "--remove", "1", *home], capsys)
    assert code == 0 and "no examples yet" in out
    assert "examples:" in (tmp_path / "home/connections/hall/dictionary.yaml").read_text()


def test_a_schema_change_is_said_kept_for_review_and_marked_reviewed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Schema drift (ADR 0072) from the CLI: check one or --all, then --reviewed."""
    sql = Path(__file__).parents[3] / "beats" / "examples" / "city-hall" / "data" / "city-hall.sql"
    db = tmp_path / "hall.db"
    with sqlite3.connect(db) as conn:
        conn.executescript(sql.read_text())
    home = ["--home", str(tmp_path / "home")]
    run(["connect", "add", "hall", "--sqlite", str(db), *home], capsys)
    assert run(["connect", "check", "hall", *home], capsys)[0] == 0  # the first read
    assert run(["connect", "check", *home], capsys)[0] == 2  # one, or --all
    assert run(["connect", "check", "nope", *home], capsys)[0] == 3
    assert run(["connect", "check", "nope", "--reviewed", *home], capsys)[0] == 3
    with sqlite3.connect(db) as conn:
        conn.execute("ALTER TABLE votes DROP COLUMN result")
    code, out = run(["connect", "check", "--all", *home], capsys)
    assert code == 2 and "removed column votes.result" in out
    assert "1 change to review since" in out and "connect check hall --reviewed" in out
    assert "schema changed: 1 change to review" in run(["connect", "list", *home], capsys)[1]
    code, out = run(["connect", "check", "hall", "--reviewed", *home], capsys)
    assert code == 0 and "removed column votes.result" in out  # what it closes, said
    assert "1 change marked reviewed" in out
    assert "nothing to review" in run(["connect", "check", "hall", "--reviewed", *home],
                                      capsys)[1]  # fmt: skip
    assert "schema changed" not in run(["connect", "list", *home], capsys)[1]
    assert run(["connect", "check", "hall", *home], capsys)[0] == 0  # nothing new
    code, out = run(["connect", "describe", "hall", "--changed", *home], capsys)
    assert code == 1 and "turn on sampling first" in out
    run(["connect", "sampling", "hall", "on", *home], capsys)
    code, out = run(["connect", "describe", "hall", "--changed", *home], capsys)
    assert code == 0 and "nothing usable to redraft" in out  # every change reviewed


def test_the_nightly_recheck_is_switched_and_run_from_the_cli(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """ADR 0072: off unless turned on; run now with no switch."""
    sql = Path(__file__).parents[3] / "beats" / "examples" / "city-hall" / "data" / "city-hall.sql"
    db = tmp_path / "hall.db"
    with sqlite3.connect(db) as conn:
        conn.executescript(sql.read_text())
    home = ["--home", str(tmp_path / "home")]
    run(["connect", "add", "hall", "--sqlite", str(db), *home], capsys)
    assert "re-checked nightly" not in run(["connect", "list", *home], capsys)[1]
    code, out = run(["connect", "recheck", "hall", "--on", *home], capsys)
    assert code == 0 and "nightly re-check on" in out
    assert "re-checked nightly" in run(["connect", "list", *home], capsys)[1]
    code, out = run(["connect", "recheck", "hall", *home], capsys)
    assert code == 0 and "nothing changed under a published story" in out
    assert "nothing waits" in run(["connect", "recheck", "hall", "--list", *home], capsys)[1]
    assert run(["connect", "recheck", "hall", "--off", *home], capsys)[1].strip().endswith("off")
    assert run(["connect", "recheck", "nope", *home], capsys)[0] == 3
