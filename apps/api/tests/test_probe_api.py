"""The beat probe on the desk API (ADR 0035): a probe is a session resource the web UI drives,
question by question, to the playback and a confirmed beat. Scripted models only."""

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from newsroom_agents.models import Models, ModelTask, ScriptedModel
from newsroom_api import app as api
from newsroom_api.app import LOCAL_HOSTS, WEB_ORIGINS, create_app
from newsroom_core.beats import BeatLibrary
from newsroom_core.home import Home, open_home
from newsroom_schema.desk_api import Probe

TEST_HOSTS = (*LOCAL_HOSTS, "testserver")

FULL: dict[str, Any] = {
    "name_pitch": {"pitch": "UFC news for hardcore fans"},
    "scope_in": ["UFC", "PFL"],
    "scope_out": ["Boxing"],
    "entities": [{"id": "org/ufc", "kind": "org", "name": "UFC"}],
    "news_judgment": {"rules": ["Results and signings are news"]},
    "story_types": [{"type": "breaking", "weight": 1}],
    "sources": {"search_seeds": ["UFC results"]},
    "audience_voice": {"audience": "Hardcore fans", "voice": ["Direct"]},
    "volume_cadence": {"max_stories_per_day": 6, "schedule": "0 */3 * * *", "fast_lane": True},
}
NO_SCOPE_OUT = {k: v for k, v in FULL.items() if k != "scope_out"}


def _guesses(values: dict[str, Any], confidence: float = 0.9) -> dict[str, Any]:
    return {k: {"value": v, "confidence": confidence} for k, v in values.items()}


def _question(task: ModelTask) -> dict[str, Any]:
    return {"text": "What's out of scope?", "chips": ["Boxing", "Nothing"]}


@pytest.fixture
def home(tmp_path: Path) -> Home:
    return open_home(tmp_path / "home")


def _client(home: Home, answers: dict[str, Any]) -> tuple[TestClient, ScriptedModel]:
    model = ScriptedModel(answers)
    app = create_app(home, (), hosts=TEST_HOSTS, models=Models(model, model))
    return TestClient(app), model


def _post(client: TestClient, path: str, body: dict[str, Any]) -> Any:
    return client.post(path, json=body, headers={"Origin": WEB_ORIGINS[0]})


def test_a_probe_asks_takes_answers_and_confirms_a_beat(home: Home) -> None:
    answers = {
        "probe.draft": [_guesses(NO_SCOPE_OUT)],
        "probe.ask": _question,
        "probe.update": [_guesses({"scope_out": ["Boxing", "Betting"]})],
    }
    client, model = _client(home, answers)
    started = _post(client, "/api/probes", {"name": "Cage Notes", "description": "UFC news"})
    assert started.status_code == 200, started.text
    probe = Probe.model_validate(started.json())
    assert (probe.status, probe.asked, probe.max_questions) == ("asking", 0, 8)
    assert probe.question is not None and probe.question.slot == "scope_out"
    assert probe.question.chips == ["Boxing", "Nothing"]
    assert [s.name for s in probe.slots][:3] == ["name_pitch", "scope_in", "scope_out"]
    assert client.get(f"/api/probes/{probe.id}").json() == started.json()

    answered = _post(
        client,
        f"/api/probes/{probe.id}/answers",
        {"question_id": probe.question.id, "answer": "Boxing and betting"},
    )
    after = Probe.model_validate(answered.json())
    assert (after.status, after.asked, after.question) == ("playback", 1, None)
    scope_out = next(s for s in after.slots if s.name == "scope_out")
    assert scope_out.sentences == ["It leaves out Boxing and Betting."]
    assert scope_out.state == "asked"

    confirmed = Probe.model_validate(_post(client, f"/api/probes/{probe.id}/confirm", {}).json())
    assert (confirmed.status, confirmed.beat, confirmed.problems) == ("confirmed", "cage-notes", [])
    assert BeatLibrary(home).slugs() == ["cage-notes"]
    assert client.get("/api/beats").json()[0]["beat"] == "cage-notes"
    assert [t.name for t in model.tasks] == ["probe.draft", "probe.ask", "probe.update"]


def test_enough_then_edit_then_problems_on_confirm(home: Home) -> None:
    thin = {k: v for k, v in FULL.items() if k != "audience_voice"}
    answers = {
        "probe.draft": [_guesses(thin, 0.5)],
        "probe.ask": _question,
        "probe.update": [_guesses({"scope_out": ["Boxing", "Kickboxing"]})],
    }
    client, _ = _client(home, answers)
    probe = _post(client, "/api/probes", {"name": "Cage Notes", "description": ""}).json()
    assert probe["question"] is not None
    played = _post(client, f"/api/probes/{probe['id']}/enough", {}).json()
    assert (played["status"], played["question"], played["asked"]) == ("playback", None, 0)

    edited = _post(
        client,
        f"/api/probes/{probe['id']}/edits",
        {"slot": "scope_out", "text": "No boxing, no kickboxing"},
    ).json()
    line = next(s for s in edited["slots"] if s["name"] == "scope_out")
    assert (line["state"], line["sentences"]) == (
        "confirmed",
        ["It leaves out Boxing and Kickboxing."],
    )

    refused = _post(client, f"/api/probes/{probe['id']}/confirm", {}).json()
    assert refused["status"] == "playback" and refused["beat"] is None
    assert refused["problems"] == ["audience_voice: required slot is empty"]
    assert BeatLibrary(home).slugs() == []


def test_errors_are_plain(home: Home) -> None:
    client, _ = _client(home, {"probe.draft": [_guesses(NO_SCOPE_OUT)], "probe.ask": []})
    assert client.get("/api/probes/pr_nope").status_code == 404
    assert _post(client, "/api/probes/pr_nope/enough", {}).status_code == 404
    assert _post(client, "/api/probes", {"name": "", "description": "x"}).status_code == 422
    no_draft, _ = _client(home, {"probe.draft": []})
    failed = _post(no_draft, "/api/probes", {"name": "Cage Notes", "description": "UFC"})
    assert failed.status_code == 502 and "model" in failed.json()["detail"]


def test_a_failed_first_question_keeps_the_draft_and_can_be_asked_again(home: Home) -> None:
    client, model = _client(home, {"probe.draft": [_guesses(NO_SCOPE_OUT)], "probe.ask": []})
    probe = _post(client, "/api/probes", {"name": "Cage Notes", "description": "UFC"}).json()
    assert probe["question"] is None and probe["status"] == "asking"
    assert any("first question" in p for p in probe["problems"])
    model.answers["probe.ask"] = [{"text": "What's out?", "chips": ["Boxing", "Betting"]}]
    again = _post(client, f"/api/probes/{probe['id']}/next", {}).json()
    assert again["question"]["text"] == "What's out?" and again["problems"] == []


def test_the_same_answer_again_retries_a_failed_next_question(home: Home) -> None:
    unsure = {k: v for k, v in NO_SCOPE_OUT.items() if k != "scope_in"}
    answers = {
        "probe.draft": [_guesses(unsure)],
        "probe.ask": [{"text": "Out?", "chips": ["a", "b"]}],  # then nothing: the next one fails
        "probe.update": [_guesses({"scope_out": ["Boxing"]})],
    }
    client, _ = _client(home, answers)
    probe = _post(client, "/api/probes", {"name": "Cage Notes", "description": "x"}).json()
    answer = {"question_id": probe["question"]["id"], "answer": "Boxing"}
    failed = _post(client, f"/api/probes/{probe['id']}/answers", answer)
    assert failed.status_code == 502 and "model" in failed.json()["detail"]
    # Reading the probe never changes it: the answer is kept, no question is asked.
    read = client.get(f"/api/probes/{probe['id']}").json()
    assert (read["asked"], read["question"], read["status"]) == (1, None, "asking")
    assert client.get(f"/api/probes/{probe['id']}").json() == read
    # The model answers again: the same answer isn't applied twice, and the next question comes.
    client, model = _client(home, {"probe.ask": [{"text": "In?", "chips": ["a", "b"]}]})
    retried = _post(client, f"/api/probes/{probe['id']}/answers", answer).json()
    assert retried["question"]["text"] == "In?" and retried["asked"] == 1
    assert [t.name for t in model.tasks] == ["probe.ask"]


def test_wrong_steps_are_conflicts(home: Home) -> None:
    answers = {"probe.draft": [_guesses(FULL)], "probe.ask": _question}
    client, _ = _client(home, answers)
    probe = _post(client, "/api/probes", {"name": "Cage Notes", "description": "x"}).json()
    assert probe["status"] == "playback"  # nothing left to ask
    late = _post(client, f"/api/probes/{probe['id']}/answers", {"question_id": "q1", "answer": "x"})
    assert late.status_code == 409
    bad_slot = _post(client, f"/api/probes/{probe['id']}/edits", {"slot": "nope", "text": "x"})
    assert bad_slot.status_code == 409


def test_probe_actions_are_json_from_the_web_app_only(home: Home) -> None:
    client, _ = _client(home, {})
    form = client.post("/api/probes", data={"name": "x"})
    assert form.status_code == 415
    foreign = client.post(
        "/api/probes",
        json={"name": "x", "description": ""},
        headers={"Origin": "https://evil.example"},
    )
    assert foreign.status_code == 403


def test_models_open_only_when_a_probe_needs_them(
    home: Home, monkeypatch: pytest.MonkeyPatch
) -> None:
    opened: list[int] = []

    def fake_open() -> Models:
        opened.append(1)
        model = ScriptedModel({"probe.draft": [_guesses(FULL)]})
        return Models(model, model)

    monkeypatch.setattr(api, "open_models", fake_open)
    client = TestClient(create_app(home, (), hosts=TEST_HOSTS))
    assert client.get("/api/beats").status_code == 200 and opened == []
    started = _post(client, "/api/probes", {"name": "Cage Notes", "description": "x"})
    assert started.status_code == 200 and opened == [1]
