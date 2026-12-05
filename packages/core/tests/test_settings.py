"""Settings saved in the home folder (ADR 0037): a private settings.env the desk's Settings page
and `newsroom settings` write, read into the environment by open_home. Tmp homes only."""

import os
import stat
import sys
from pathlib import Path

import pytest

from newsroom_core import settings
from newsroom_core.home import open_home
from newsroom_core.settings import (
    GROUPS,
    KNOWN,
    SETTINGS_FILE,
    SettingsError,
    apply_settings,
    current,
    hint,
    read_settings,
    save_settings,
)


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """No known setting in the environment, and no memory of an earlier test's file."""
    for key in KNOWN:
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(settings, "_from_file", {})


def test_the_groups_are_model_sources_publishing_memory_in_order() -> None:
    assert [g.id for g in GROUPS] == ["model", "sources", "publishing", "memory"]
    assert [f.key for f in GROUPS[0].fields] == [
        "NEWSROOM_MODEL_BACKEND",
        "NEWSROOM_SMALL_MODEL",
        "NEWSROOM_STRONG_MODEL",
        "ANTHROPIC_API_KEY",
        "OPENAI_API_KEY",
    ]
    assert [f.key for f in GROUPS[1].fields] == ["X_BEARER_TOKEN", "TAVILY_API_KEY"]
    assert [f.key for f in GROUPS[3].fields] == ["NEWSROOM_EMBEDDING_MODEL",
                                                 "NEWSROOM_UNCITED_X_MONTHS"]  # fmt: skip
    assert KNOWN["WEBHOOK_SECRET"].secret and not KNOWN["NEWSROOM_SITE_URL"].secret
    assert KNOWN["WEBHOOK_URL"].secret  # webhook URLs often carry a token
    assert KNOWN["NEWSROOM_MODEL_BACKEND"].kind == "choice"
    assert [o.value for o in KNOWN["NEWSROOM_MODEL_BACKEND"].options] == ["claude_code", "litellm"]
    assert all(f.label and f.help for f in KNOWN.values())


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX file modes")
def test_a_save_writes_a_private_file(tmp_path: Path) -> None:
    save_settings(tmp_path, {"TAVILY_API_KEY": "tvly-abcdefgh1234"})
    path = tmp_path / SETTINGS_FILE
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert "TAVILY_API_KEY=tvly-abcdefgh1234\n" in path.read_text()
    assert read_settings(tmp_path) == {"TAVILY_API_KEY": "tvly-abcdefgh1234"}


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX file modes")
def test_a_save_over_a_world_readable_file_makes_it_private(tmp_path: Path) -> None:
    path = tmp_path / SETTINGS_FILE
    path.write_text("TAVILY_API_KEY=old-key-0000\n")
    path.chmod(0o644)
    save_settings(tmp_path, {"X_BEARER_TOKEN": "bearer-12345678"})
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert read_settings(tmp_path) == {
        "TAVILY_API_KEY": "old-key-0000",
        "X_BEARER_TOKEN": "bearer-12345678",
    }


def test_a_save_is_atomic_a_failed_write_leaves_the_old_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    save_settings(tmp_path, {"TAVILY_API_KEY": "first-key-1111"})

    def broken(src: str, dst: str) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", broken)
    with pytest.raises(OSError):
        save_settings(tmp_path, {"TAVILY_API_KEY": "second-key-2222"})
    assert read_settings(tmp_path) == {"TAVILY_API_KEY": "first-key-1111"}
    assert [p.name for p in tmp_path.iterdir()] == [SETTINGS_FILE]  # no temp file left behind


def test_values_are_trimmed_and_an_empty_value_clears(tmp_path: Path) -> None:
    save_settings(tmp_path, {"TAVILY_API_KEY": "  tvly-key-5678 \n", "X_BEARER_TOKEN": "b" * 20})
    assert read_settings(tmp_path)["TAVILY_API_KEY"] == "tvly-key-5678"
    save_settings(tmp_path, {"TAVILY_API_KEY": "  "})
    assert read_settings(tmp_path) == {"X_BEARER_TOKEN": "b" * 20}


def test_quotes_pasted_around_a_value_are_dropped() -> None:
    assert settings.check("TAVILY_API_KEY", '"tvly-key-5678"') == "tvly-key-5678"
    assert settings.check("TAVILY_API_KEY", "'tvly-key-5678'") == "tvly-key-5678"
    assert settings.check("TAVILY_API_KEY", 'tvly"key') == 'tvly"key'  # only a wrapping pair


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"DATABASE_URL": "sqlite://"}, "not a setting"),
        ({"PATH": "/tmp"}, "not a setting"),
        ({"TAVILY_API_KEY": "two\nlines"}, "one line"),
        ({"TAVILY_API_KEY": "nul\x00"}, "one line"),
        ({"TAVILY_API_KEY": "x" * 5000}, "too long"),
        ({"NEWSROOM_MODEL_BACKEND": "openai"}, "claude_code or litellm"),
        ({"WEBHOOK_URL": "http://hooks.example.com/x"}, "https"),
        ({"WEBHOOK_URL": "ftp://hooks.example.com/x"}, "https"),
        ({"WEBHOOK_URL": "https://"}, "https"),
        ({"WEBHOOK_SECRET": "short"}, "16"),
        ({"NEWSROOM_SITE_URL": "news.example.com"}, "http"),
        ({"NEWSROOM_SITE_URL": "javascript:alert(1)"}, "http"),
        ({"NEWSROOM_SMALL_MODEL": "--dangerously-skip-permissions"}, "model name"),
        ({"NEWSROOM_STRONG_MODEL": "sonnet; rm -rf /"}, "model name"),
        ({"NEWSROOM_EMBEDDING_MODEL": "ollama/x $(id)"}, "model name"),
        ({"NEWSROOM_UNCITED_X_MONTHS": "six"}, "whole number of months"),
        ({"NEWSROOM_UNCITED_X_MONTHS": "0"}, "whole number of months"),
        ({"NEWSROOM_UNCITED_X_MONTHS": "121"}, "whole number of months"),
        ({"NEWSROOM_UNCITED_X_MONTHS": "2.5"}, "whole number of months"),
    ],
)
def test_unknown_keys_and_bad_values_are_refused(
    tmp_path: Path, changes: dict[str, str], reason: str
) -> None:
    save_settings(tmp_path, {"TAVILY_API_KEY": "kept-key-0000"})
    with pytest.raises(SettingsError, match=reason):
        save_settings(tmp_path, {"X_BEARER_TOKEN": "fine-token-123", **changes})
    # Nothing in a refused save is written, not even its good values.
    assert read_settings(tmp_path) == {"TAVILY_API_KEY": "kept-key-0000"}


def test_good_urls_and_choices_are_taken(tmp_path: Path) -> None:
    save_settings(
        tmp_path,
        {
            "WEBHOOK_URL": "https://hooks.example.com/in?token=1",
            "NEWSROOM_SITE_URL": "http://localhost:4000",
            "NEWSROOM_MODEL_BACKEND": "litellm",
        },
    )
    assert read_settings(tmp_path)["NEWSROOM_MODEL_BACKEND"] == "litellm"
    save_settings(tmp_path, {"WEBHOOK_URL": "http://127.0.0.1:9000/hook"})  # local http is fine


def test_the_environment_wins_over_the_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / SETTINGS_FILE).write_text("TAVILY_API_KEY=from-file-1111\nX_BEARER_TOKEN=b-file\n")
    monkeypatch.setenv("TAVILY_API_KEY", "from-env-2222")
    apply_settings(tmp_path)
    assert os.environ["TAVILY_API_KEY"] == "from-env-2222"
    assert os.environ["X_BEARER_TOKEN"] == "b-file"
    rows = {r.key: r for r in current(tmp_path)}
    assert (rows["TAVILY_API_KEY"].value, rows["TAVILY_API_KEY"].source) == (
        "from-env-2222",
        "environment",
    )
    assert rows["X_BEARER_TOKEN"].source == "saved"
    assert rows["OPENAI_API_KEY"].source is None and rows["OPENAI_API_KEY"].value is None


def test_a_save_updates_the_environment_only_for_keys_the_file_owns(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TAVILY_API_KEY", "from-env-2222")
    apply_settings(tmp_path)
    save_settings(tmp_path, {"TAVILY_API_KEY": "saved-3333", "X_BEARER_TOKEN": "saved-bearer"})
    assert os.environ["TAVILY_API_KEY"] == "from-env-2222"  # still the environment's
    assert os.environ["X_BEARER_TOKEN"] == "saved-bearer"
    assert read_settings(tmp_path)["TAVILY_API_KEY"] == "saved-3333"  # saved for later anyway
    save_settings(tmp_path, {"X_BEARER_TOKEN": ""})
    assert "X_BEARER_TOKEN" not in os.environ  # cleared from this process too
    assert os.environ["TAVILY_API_KEY"] == "from-env-2222"


def test_an_empty_environment_variable_counts_as_unset(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / SETTINGS_FILE).write_text("TAVILY_API_KEY=from-file-1111\n")
    monkeypatch.setenv("TAVILY_API_KEY", "")  # e.g. a copied .env.example's blank line
    apply_settings(tmp_path)
    assert os.environ["TAVILY_API_KEY"] == "from-file-1111"


def test_another_homes_settings_replace_the_first_homes(tmp_path: Path) -> None:
    first, second = tmp_path / "a", tmp_path / "b"
    first.mkdir()
    second.mkdir()
    save_settings(first, {"TAVILY_API_KEY": "first-home-key"})
    apply_settings(first)
    assert os.environ["TAVILY_API_KEY"] == "first-home-key"
    apply_settings(second)
    assert "TAVILY_API_KEY" not in os.environ


def test_the_file_ignores_comments_blank_lines_and_unknown_keys(tmp_path: Path) -> None:
    (tmp_path / SETTINGS_FILE).write_text(
        "# a note\n\nPATH=/evil\nTAVILY_API_KEY = spaced-key-99 \nnot a line\n"
    )
    assert read_settings(tmp_path) == {"TAVILY_API_KEY": "spaced-key-99"}
    apply_settings(tmp_path)
    assert os.environ["PATH"] != "/evil"


def test_open_home_applies_the_homes_settings(tmp_path: Path) -> None:
    root = tmp_path / "home"
    root.mkdir()
    save_settings(root, {"X_BEARER_TOKEN": "home-bearer-1"})
    home = open_home(root)
    try:
        assert os.environ["X_BEARER_TOKEN"] == "home-bearer-1"
    finally:
        home.engine.dispose()


def test_redact_hides_secrets_in_use_but_not_plain_settings(tmp_path: Path) -> None:
    save_settings(
        tmp_path, {"OPENAI_API_KEY": "sk-proj-abcdef9999", "NEWSROOM_SMALL_MODEL": "haiku"}
    )
    assert settings.redact("key sk-proj-abcdef9999 for haiku") == "key •••• 9999 for haiku"


def test_secret_hints_show_only_the_last_four() -> None:
    assert hint("tvly-abcdefgh1234") == "•••• 1234"
    assert hint("1234567") is None  # too short to show any of it
    assert hint("12345678") == "•••• 5678"
    assert hint("https://hooks.slack.com/services/T0/B0/xyzSECRET", "WEBHOOK_URL") == (
        "https://hooks.slack.com/…"
    )


def test_model_names_take_provider_paths() -> None:
    for name in ("haiku", "claude-sonnet-5", "anthropic/claude-haiku-4-5", "bedrock/a.b:1@x"):
        assert settings.check("NEWSROOM_SMALL_MODEL", name) == name


def test_a_database_secret_is_kept_beside_the_settings_and_never_in_the_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ADR 0068: a connection's password or URL lives in settings.env, kept by every other
    save, but never put in os.environ, where a model's subprocess could see it."""
    from newsroom_core.settings import database_secret, save_database_secrets

    monkeypatch.delenv("NEWSROOM_DB_MMA_PASSWORD", raising=False)
    save_database_secrets(tmp_path, "mma", {"password": "hunter2-long"})
    save_settings(tmp_path, {"TAVILY_API_KEY": "tvly-some-key-1234"})  # another save
    assert database_secret(tmp_path, "mma", "password") == "hunter2-long"
    assert read_settings(tmp_path)["NEWSROOM_DB_MMA_PASSWORD"] == "hunter2-long"
    apply_settings(tmp_path)
    assert "NEWSROOM_DB_MMA_PASSWORD" not in os.environ
    assert "NEWSROOM_DB_MMA_PASSWORD" not in [row.key for row in current(tmp_path)]
    save_database_secrets(tmp_path, "mma", {"password": ""})  # cleared
    assert database_secret(tmp_path, "mma", "password") is None


def test_a_database_secret_set_in_the_environment_wins(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from newsroom_core.settings import database_secret, save_database_secrets

    save_database_secrets(tmp_path, "mma", {"url": "postgresql://saved"})
    monkeypatch.setenv("NEWSROOM_DB_MMA_URL", "postgresql://from-environment")
    assert database_secret(tmp_path, "mma", "url") == "postgresql://from-environment"


def test_a_database_secret_is_redacted_from_error_text(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from newsroom_core.settings import redact_database, save_database_secrets

    monkeypatch.delenv("NEWSROOM_DB_MMA_PASSWORD", raising=False)
    save_database_secrets(tmp_path, "mma", {"password": "correct-horse"})
    assert "correct-horse" not in redact_database(tmp_path, "auth failed for correct-horse")
    monkeypatch.setenv("NEWSROOM_DB_UFC_URL", "postgresql://from-env-secret")
    assert "from-env-secret" not in redact_database(tmp_path, "bad postgresql://from-env-secret")
    save_database_secrets(tmp_path, "pg", {"url": "postgresql://reader:p%40ss-word@db/x"})
    said = redact_database(tmp_path, "auth failed: p%40ss-word, that is p@ss-word")
    assert "p%40ss-word" not in said and "p@ss-word" not in said


@pytest.mark.parametrize("name", ["", "MMA", "mma-db", "9lives", "a" * 41])
def test_a_database_secret_needs_a_plain_connection_name(tmp_path: Path, name: str) -> None:
    from newsroom_core.settings import save_database_secrets

    with pytest.raises(SettingsError):
        save_database_secrets(tmp_path, name, {"password": "x"})


def test_a_database_secret_is_never_a_setting_anyone_else_can_save(tmp_path: Path) -> None:
    """Only `newsroom connect` changes one, after its own checks: never the Settings page or
    `newsroom settings set`, which could point the agents at another server."""
    for key in ("NEWSROOM_DB_MMA_URL", "NEWSROOM_DB_MMA_PASSWORD"):
        with pytest.raises(SettingsError, match="not a setting"):
            save_settings(tmp_path, {key: "postgresql://elsewhere.example/db"})
    assert read_settings(tmp_path) == {}


def test_a_password_the_file_would_change_is_refused_not_altered(tmp_path: Path) -> None:
    from newsroom_core.settings import save_database_secrets

    with pytest.raises(SettingsError, match="space"):
        save_database_secrets(tmp_path, "mma", {"password": " pa ss "})
