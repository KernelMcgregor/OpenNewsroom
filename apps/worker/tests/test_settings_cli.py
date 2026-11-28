"""`newsroom settings` (ADR 0037): list (secrets masked), set and unset. Tmp homes only."""

import getpass
import os
import stat
import sys
from pathlib import Path

import pytest

from newsroom_core import settings
from newsroom_core.settings import KNOWN, SETTINGS_FILE, read_settings
from newsroom_worker.cli import main


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in KNOWN:
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(settings, "_from_file", {})


def run(args: list[str], capsys: pytest.CaptureFixture[str]) -> tuple[int, str]:
    code = main(args)
    out = capsys.readouterr()
    return code, out.out + out.err


def test_set_then_list_masks_secrets(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    home = str(tmp_path / "home")
    code, out = run(
        ["settings", "set", "TAVILY_API_KEY", "tvly-Zq9hidden-4321", "--home", home], capsys
    )
    assert code == 0, out
    assert "TAVILY_API_KEY saved" in out and "Zq9hidden" not in out
    code, out = run(["settings", "set", "NEWSROOM_SMALL_MODEL", "haiku", "--home", home], capsys)
    assert code == 0
    code, out = run(["settings", "list", "--home", home], capsys)
    assert code == 0
    assert "Zq9hidden" not in out
    assert "•••• 4321" in out
    assert "haiku" in out
    assert "OPENAI_API_KEY" in out and "not set" in out
    assert "Sources" in out and "Publishing" in out
    assert not (tmp_path / "home" / "newsroom.db").exists()  # settings need no database
    if sys.platform != "win32":
        mode = (tmp_path / "home" / SETTINGS_FILE).stat().st_mode
        assert stat.S_IMODE(mode) == 0o600


def test_unset_clears(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    home = tmp_path / "home"
    run(["settings", "set", "X_BEARER_TOKEN", "bearer-12345678", "--home", str(home)], capsys)
    code, out = run(["settings", "unset", "X_BEARER_TOKEN", "--home", str(home)], capsys)
    assert code == 0 and "X_BEARER_TOKEN cleared" in out
    assert read_settings(home) == {}


def test_bad_key_or_value_is_refused_without_echoing_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    home = str(tmp_path / "home")
    code, out = run(["settings", "set", "DATABASE_URL", "sqlite://", "--home", home], capsys)
    assert code == 2 and "not a setting" in out
    code, out = run(["settings", "set", "WEBHOOK_SECRET", "Zq9hiddenshort", "--home", home], capsys)
    assert code == 2 and "16" in out and "Zq9hiddenshort" not in out


def test_set_without_a_value_asks_for_it_hidden(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """So a key never lands in the shell's history."""
    monkeypatch.setattr(getpass, "getpass", lambda prompt: "typed-key-98765")
    home = tmp_path / "home"
    code, _ = run(["settings", "set", "OPENAI_API_KEY", "--home", str(home)], capsys)
    assert code == 0
    assert read_settings(home) == {"OPENAI_API_KEY": "typed-key-98765"}


def test_list_says_when_the_environment_wins(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TAVILY_API_KEY", "env-Zq9hidden-0000")
    home = str(tmp_path / "home")
    code, out = run(
        ["settings", "set", "TAVILY_API_KEY", "file-Zq9hidden-1111", "--home", home], capsys
    )
    assert code == 0
    assert "environment" in out  # saved, but the environment's value is the one in use
    code, out = run(["settings", "list", "--home", home], capsys)
    assert "•••• 0000" in out and "from the environment" in out
    assert "Zq9hidden" not in out
    assert os.environ["TAVILY_API_KEY"] == "env-Zq9hidden-0000"
