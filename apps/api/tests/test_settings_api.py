"""The Settings page's API (ADR 0037): known settings only, saved to the home's private
settings.env; a secret never comes back in any answer; the model check is one tiny task and
answers in plain words, never a 5xx. Tmp homes and scripted models only."""

import json
import os
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from newsroom_agents.models import ModelResult, Models, ModelTask, ModelUnavailable, ScriptedModel
from newsroom_api import app as api
from newsroom_api.app import LOCAL_HOSTS, WEB_ORIGINS, create_app
from newsroom_core import settings
from newsroom_core.home import Home, open_home
from newsroom_core.settings import KNOWN, SETTINGS_FILE, ClaudeCode, read_settings

TEST_HOSTS = (*LOCAL_HOSTS, "testserver")
SECRETS = {
    "ANTHROPIC_API_KEY": "sk-ant-api03-SECRETanthropic9876",
    "TAVILY_API_KEY": "tvly-SECRETtavily4321",
    "X_ACCESS_SECRET": "SECRETxaccess5555",
    "WEBHOOK_SECRET": "SECRETwebhookshared7777",
}


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in KNOWN:
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(settings, "_from_file", {})
    monkeypatch.setattr(api, "claude_code", lambda: ClaudeCode(True, "/usr/local/bin/claude"))


@pytest.fixture
def home(tmp_path: Path) -> Home:
    return open_home(tmp_path / "home")


def _client(home: Home, model: Any = None) -> TestClient:
    models = Models(model, model) if model is not None else None
    return TestClient(create_app(home, (), hosts=TEST_HOSTS, models=models))


def _post(client: TestClient, path: str, body: dict[str, Any]) -> Any:
    return client.post(path, json=body, headers={"Origin": WEB_ORIGINS[0]})


def _fields(answer: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {f["key"]: f for g in answer["groups"] for f in g["fields"]}


def _never_leaks(text: str) -> None:
    for secret in SECRETS.values():
        assert secret not in text
        assert secret[:-4] not in text  # nothing but the last four, ever


def test_settings_lists_every_known_setting_in_its_group(home: Home) -> None:
    answer = _client(home).get("/api/settings").json()
    assert [g["id"] for g in answer["groups"]] == ["model", "sources", "publishing", "memory"]
    assert [g["label"] for g in answer["groups"]] == ["Model", "Sources", "Publishing", "Memory"]
    fields = _fields(answer)
    assert list(fields) == list(KNOWN)
    backend = fields["NEWSROOM_MODEL_BACKEND"]
    assert backend["kind"] == "choice"
    assert backend["options"] == [
        {"value": "claude_code", "label": "Claude Code (your login)"},
        {"value": "litellm", "label": "An API key"},
    ]
    assert fields["TAVILY_API_KEY"] | {"help": ""} == {
        "key": "TAVILY_API_KEY", "label": "Tavily API key", "help": "", "secret": True,
        "kind": "secret", "options": None, "value": None, "hint": None, "source": None,
    }  # fmt: skip
    assert answer["claude_code"] == {"installed": True, "path": "/usr/local/bin/claude"}


def test_saving_returns_hints_never_secrets(home: Home) -> None:
    client = _client(home)
    saved = _post(client, "/api/settings", {"values": {**SECRETS, "NEWSROOM_SMALL_MODEL": "haiku"}})
    assert saved.status_code == 200, saved.text
    _never_leaks(saved.text)
    fields = _fields(saved.json())
    assert fields["TAVILY_API_KEY"]["value"] is None
    assert fields["TAVILY_API_KEY"]["hint"] == "•••• 4321"
    assert fields["TAVILY_API_KEY"]["source"] == "saved"
    assert fields["NEWSROOM_SMALL_MODEL"]["value"] == "haiku"  # not a secret: shown
    assert read_settings(home.root)["TAVILY_API_KEY"] == SECRETS["TAVILY_API_KEY"]
    assert os.environ["TAVILY_API_KEY"] == SECRETS["TAVILY_API_KEY"]  # this process uses it
    _never_leaks(client.get("/api/settings").text)


def test_a_short_secret_shows_no_characters(home: Home) -> None:
    client = _client(home)
    fields = _fields(_post(client, "/api/settings", {"values": {"X_API_KEY": "abc1234"}}).json())
    assert (fields["X_API_KEY"]["value"], fields["X_API_KEY"]["hint"]) == (None, None)
    assert fields["X_API_KEY"]["source"] == "saved"


def test_an_empty_value_clears(home: Home) -> None:
    client = _client(home)
    _post(client, "/api/settings", {"values": SECRETS})
    answer = _post(client, "/api/settings", {"values": {"TAVILY_API_KEY": ""}}).json()
    assert _fields(answer)["TAVILY_API_KEY"]["source"] is None
    assert "TAVILY_API_KEY" not in read_settings(home.root)
    assert "TAVILY_API_KEY" not in os.environ


def test_the_environment_wins_and_says_so(home: Home, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("X_BEARER_TOKEN", "SECRETfromenv0000")
    monkeypatch.setenv("NEWSROOM_STRONG_MODEL", "opus")
    client = _client(home)
    answer = _post(
        client,
        "/api/settings",
        {"values": {"X_BEARER_TOKEN": "SECRETsaved11112222", "NEWSROOM_STRONG_MODEL": "sonnet"}},
    )
    assert answer.status_code == 200
    fields = _fields(answer.json())
    assert fields["X_BEARER_TOKEN"]["source"] == "environment"
    assert fields["X_BEARER_TOKEN"]["hint"] == "•••• 0000"  # the one in use
    assert "SECRETfromenv" not in answer.text and "SECRETsaved1111" not in answer.text
    strong = fields["NEWSROOM_STRONG_MODEL"]
    assert (strong["value"], strong["source"]) == ("opus", "environment")
    assert read_settings(home.root)["X_BEARER_TOKEN"] == "SECRETsaved11112222"  # saved anyway
    assert os.environ["X_BEARER_TOKEN"] == "SECRETfromenv0000"


@pytest.mark.parametrize(
    ("values", "reason"),
    [
        ({"DATABASE_URL": "sqlite://"}, "not a setting"),
        ({"NEWSROOM_MODEL_BACKEND": "gpt"}, "claude_code or litellm"),
        ({"WEBHOOK_URL": "http://example.com/hook"}, "https"),
        ({"NEWSROOM_SITE_URL": "javascript:alert(1)"}, "http"),
        ({"TAVILY_API_KEY": "a\nb"}, "one line"),
    ],
)
def test_bad_settings_are_422_with_the_reason(
    home: Home, values: dict[str, str], reason: str
) -> None:
    answer = _post(_client(home), "/api/settings", {"values": values})
    assert answer.status_code == 422
    assert reason in answer.json()["detail"]
    assert not (home.root / SETTINGS_FILE).exists()


def test_a_refused_value_is_never_echoed(home: Home) -> None:
    answer = _post(_client(home), "/api/settings", {"values": {"TAVILY_API_KEY": "SECRET\nx" * 2}})
    assert answer.status_code == 422
    assert "SECRET" not in answer.text


def test_a_body_that_isnt_a_map_of_strings_is_refused_without_echo(home: Home) -> None:
    client = _client(home)
    secret = SECRETS["TAVILY_API_KEY"]
    for body in (
        {"values": {"TAVILY_API_KEY": [secret]}},
        {"values": secret},
        {"values": {"TAVILY_API_KEY": 5}},
        {},
    ):
        answer = _post(client, "/api/settings", body)
        assert answer.status_code == 422
        assert secret not in answer.text and "input" not in answer.json()["detail"][0]


def test_settings_actions_are_json_from_the_web_app_only(home: Home) -> None:
    client = _client(home)
    form = client.post("/api/settings", content=b"values=x", headers={
        "Content-Type": "application/x-www-form-urlencoded"})  # fmt: skip
    assert form.status_code == 415
    other = client.post("/api/settings", json={"values": {}},
                        headers={"Origin": "https://evil.example"})  # fmt: skip
    assert other.status_code == 403
    test = client.post("/api/settings/test-model", json={},
                       headers={"Origin": "https://evil.example"})  # fmt: skip
    assert test.status_code == 403


def test_test_model_runs_one_tiny_task_on_the_small_model(home: Home) -> None:
    model = ScriptedModel({"settings.check": [{"ok": True}]})
    answer = _post(_client(home, model), "/api/settings/test-model", {})
    assert answer.status_code == 200
    assert answer.json()["ok"] is True
    assert "Claude Code" in answer.json()["message"]
    assert [t.name for t in model.tasks] == ["settings.check"]


def test_test_model_failure_is_a_plain_answer(home: Home) -> None:
    class Down:
        def complete(self, task: ModelTask) -> ModelResult:
            raise ModelUnavailable("settings.check: claude exited with 1: not logged in")

    answer = _post(_client(home, Down()), "/api/settings/test-model", {})
    assert answer.status_code == 200
    assert answer.json()["ok"] is False
    assert "not logged in" in answer.json()["message"]


def test_test_model_without_claude_says_how_to_install(
    home: Home, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(api, "claude_code", lambda: ClaudeCode(False, None))
    model = ScriptedModel({})
    client = _client(home, model)
    assert client.get("/api/settings").json()["claude_code"] == {"installed": False, "path": None}
    answer = _post(client, "/api/settings/test-model", {}).json()
    assert answer["ok"] is False
    assert "install" in answer["message"].lower() and "claude" in answer["message"]
    assert model.tasks == []  # never tried


def test_test_model_with_litellm_needs_model_names(home: Home) -> None:
    client = _client(home)
    _post(client, "/api/settings", {"values": {"NEWSROOM_MODEL_BACKEND": "litellm"}})
    answer = _post(client, "/api/settings/test-model", {}).json()
    assert answer["ok"] is False
    assert "NEWSROOM_SMALL_MODEL" in answer["message"]


def test_test_model_reads_the_settings_as_saved_now(
    home: Home, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The desk API opens the configured models fresh for the check, so a save is used at once,
    and a save drops the models the probe opened, so its next step uses the new ones too."""
    opened: list[dict[str, str]] = []
    model = ScriptedModel({"settings.check": lambda task: {"ok": True}})

    def fake_open(env: Any = None) -> Models:
        opened.append({k: os.environ.get(k, "") for k in ("NEWSROOM_SMALL_MODEL",)})
        return Models(model, model)

    monkeypatch.setattr(api, "open_models", fake_open)
    client = _client(home)
    _post(client, "/api/settings", {"values": {"NEWSROOM_SMALL_MODEL": "haiku-2"}})
    assert _post(client, "/api/settings/test-model", {}).json()["ok"] is True
    assert opened == [{"NEWSROOM_SMALL_MODEL": "haiku-2"}]


def test_a_model_error_that_quotes_a_key_is_redacted(home: Home) -> None:
    _post(_client(home), "/api/settings", {"values": SECRETS})

    class Refuses:
        def complete(self, task: ModelTask) -> ModelResult:
            raise ModelUnavailable(f"bad key {SECRETS['ANTHROPIC_API_KEY']} refused")

    answer = _post(_client(home, Refuses()), "/api/settings/test-model", {})
    assert answer.json()["ok"] is False
    assert "•••• 9876" in answer.json()["message"]
    _never_leaks(answer.text)


def test_no_answer_anywhere_carries_a_secret(home: Home) -> None:
    client = _client(home, ScriptedModel({"settings.check": [{"ok": True}]}))
    answers = [_post(client, "/api/settings", {"values": SECRETS})]
    answers.append(client.get("/api/settings"))
    answers.append(_post(client, "/api/settings/test-model", {}))
    answers.append(client.get("/api/health"))
    answers.append(client.get("/api/beats"))
    answers.append(client.get("/api/stories?status=all"))
    for answer in answers:
        _never_leaks(answer.text)
        _never_leaks(json.dumps(dict(answer.headers)))
