"""The beat probe on the desk API (ADR 0035, ADR 0036): a probe is a session resource the web UI
drives, question by question, through example stories, to the playback and a confirmed beat.
Scripted models and a scripted sweep only: nothing here reaches the network."""

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from newsroom_agents.models import Models, ModelTask, ScriptedModel
from newsroom_api import app as api
from newsroom_api.app import LOCAL_HOSTS, WEB_ORIGINS, create_app
from newsroom_core.beats import BeatLibrary
from newsroom_core.home import Home, open_home
from newsroom_core.probe.examples import Found, Sighting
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


def _no_stories(profile: Any, now: Any) -> Found:
    return Found([])


def _client(
    home: Home, answers: dict[str, Any], sweep: Any = _no_stories
) -> tuple[TestClient, ScriptedModel]:
    model = ScriptedModel(answers)
    app = create_app(home, (), hosts=TEST_HOSTS, models=Models(model, model), sweep=sweep)
    return TestClient(app), model


def _imagine(task: ModelTask) -> dict[str, Any]:
    count = int(task.request.split("Write ")[1].split(" ")[0])
    return {
        "examples": [
            {
                "headline": f"Imagined {i}",
                "excerpt": "A scenario.",
                "label": "unsure",
                "slot": "news_judgment",
            }
            for i in range(count)
        ]
    }


def _post(client: TestClient, path: str, body: dict[str, Any]) -> Any:
    return client.post(path, json=body, headers={"Origin": WEB_ORIGINS[0]})


def test_a_probe_asks_takes_answers_and_confirms_a_beat(home: Home) -> None:
    answers = {
        "probe.draft": [_guesses(NO_SCOPE_OUT)],
        "probe.ask": _question,
        "probe.update": [_guesses({"scope_out": ["Boxing", "Betting"]})],
        "probe.hypothetical": _imagine,
        "probe.react": [{"changes": {}, "contradicts": None, "follow_up": None}],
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
    # The questions are done: example stories to react to (hypothetical: the sweep found none).
    assert (after.status, after.asked, after.question) == ("reacting", 1, None)
    assert len(after.examples) == 10 and {e.kind for e in after.examples} == {"hypothetical"}
    first = after.examples[0]
    assert (first.id, first.source, first.url, first.reaction) == ("e1", None, None, None)
    scope_out = next(s for s in after.slots if s.name == "scope_out")
    assert scope_out.sentences == ["It leaves out Boxing and Betting."]
    assert scope_out.state == "asked"

    reaction = {"example_id": "e1", "reaction": "skip", "reasons": ["Not news"]}
    reacted = Probe.model_validate(_post(client, f"/api/probes/{probe.id}/reactions",
                                         reaction).json())  # fmt: skip
    assert (reacted.examples[0].reaction, reacted.examples[0].reasons) == ("skip", ["Not news"])
    played = Probe.model_validate(_post(client, f"/api/probes/{probe.id}/enough", {}).json())
    assert (played.status, played.examples) == ("playback", [])

    confirmed = Probe.model_validate(_post(client, f"/api/probes/{probe.id}/confirm", {}).json())
    assert (confirmed.status, confirmed.beat, confirmed.problems) == ("confirmed", "cage-notes", [])
    assert BeatLibrary(home).slugs() == ["cage-notes"]
    assert client.get("/api/beats").json()[0]["beat"] == "cage-notes"
    tasks = ["probe.draft", "probe.ask", "probe.update", "probe.hypothetical", "probe.react"]
    assert [t.name for t in model.tasks] == tasks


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
    # No examples at all (the model wrote none): on to the playback, with a note.
    assert (played["status"], played["question"], played["asked"]) == ("playback", None, 0)
    assert any("No example stories" in p for p in played["problems"])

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
    client = TestClient(create_app(home, (), hosts=TEST_HOSTS, sweep=_no_stories))
    assert client.get("/api/beats").status_code == 200 and opened == []
    started = _post(client, "/api/probes", {"name": "Cage Notes", "description": "x"})
    assert started.status_code == 200 and opened == [1]


def test_reactions_take_the_fixed_reason_chips_only(home: Home) -> None:
    story = Sighting("UFC 310 is set", "@ufc", "https://x.com/ufc/status/1", None,
                     "The main event is official.", "@ufc")  # fmt: skip
    answers = {
        "probe.draft": [
            _guesses(FULL | {"sources": {"x_watchlist": [{"handle": "@ufc", "trust": "medium"}]}})
        ],
        "probe.classify": lambda task: {
            "labels": [{"id": "c1", "label": "want", "slot": "scope_in"}]
        },
        "probe.hypothetical": _imagine,
        "probe.react": lambda task: {"changes": {}, "contradicts": None, "follow_up": None},
    }
    client, _ = _client(home, answers, sweep=lambda profile, now: Found([story]))
    probe = _post(client, "/api/probes", {"name": "Cage Notes", "description": "x"}).json()
    assert probe["status"] == "reacting" and probe["question"] is None
    real = probe["examples"][0]
    assert real == {"id": "e1", "kind": "real", "headline": "UFC 310 is set", "source": "@ufc",
                    "url": "https://x.com/ufc/status/1", "published_at": None,
                    "excerpt": "The main event is official.", "reaction": None,
                    "reasons": []}  # fmt: skip
    path = f"/api/probes/{probe['id']}/reactions"
    for wrong in (
        {"example_id": "e1", "reaction": "cover", "reasons": ["Off topic"]},
        {"example_id": "e1", "reaction": "love", "reasons": []},
        {"example_id": "e1", "reaction": "skip", "reasons": ["Boring"]},
    ):
        assert _post(client, path, wrong).status_code == 422, wrong
    assert _post(client, path, {"example_id": "e99", "reaction": "cover"}).status_code == 409
    bad = _post(client, path, {"example_id": "e1", "reaction": "skip", "reasons": ["Bad source"]})
    assert bad.status_code == 200
    # "Bad source" lowered the example's source in the draft.
    sources = next(s for s in bad.json()["slots"] if s["name"] == "sources")
    assert sources["state"] == "inferred"
    assert any(line.startswith("On X, low trust: @ufc") for line in sources["sentences"])
    played = _post(client, f"/api/probes/{probe['id']}/enough", {}).json()
    assert played["status"] == "playback"
    late = _post(client, path, {"example_id": "e1", "reaction": "cover", "reasons": []})
    assert late.status_code == 409


def test_an_example_link_reaches_the_page_only_as_a_web_link() -> None:
    from newsroom_api.app import _web_link

    assert _web_link("https://mma.example.com/a/1") == "https://mma.example.com/a/1"
    assert _web_link(" HTTP://x.com/ufc/status/1 ") == "HTTP://x.com/ufc/status/1"
    for hostile in ("javascript:alert(1)", "data:text/html,x", "//evil.example", "ftp://x"):
        assert _web_link(hostile) is None
    assert _web_link(None) is None


def test_the_next_question_is_written_while_the_owner_answers(home: Home) -> None:
    two_open = {k: v for k, v in FULL.items() if k not in ("scope_out", "audience_voice")}

    def ask(task: ModelTask) -> dict[str, Any]:
        slot = task.request.split("Slot to ask about: ")[1].split(" ")[0]
        return {"text": f"About {slot}?", "chips": ["Yes", "No"]}

    answers = {
        "probe.draft": [_guesses(two_open)],
        "probe.ask": ask,
        "probe.update": [_guesses({"scope_out": ["Boxing"]})],
    }
    client, model = _client(home, answers)
    probe = _post(client, "/api/probes", {"name": "Cage Notes", "description": "UFC"}).json()
    assert probe["question"]["text"] == "About scope_out?"
    answer = {"question_id": probe["question"]["id"], "answer": "Boxing"}
    after = _post(client, f"/api/probes/{probe['id']}/answers", answer).json()
    assert after["question"]["text"] == "About audience_voice?"
    # Two questions, two asks: the second was written ahead, not after the answer.
    asked = [t.request.split("Slot to ask about: ")[1].split(" ")[0]
             for t in model.tasks if t.name == "probe.ask"]  # fmt: skip
    assert asked == ["scope_out", "audience_voice"]


def test_the_probe_shows_the_answers_given_so_far(home: Home) -> None:
    answers = {
        "probe.draft": [_guesses(NO_SCOPE_OUT)],
        "probe.ask": _question,
        "probe.update": [_guesses({"scope_out": ["Boxing"]})],
    }
    client, _ = _client(home, answers)
    probe = _post(client, "/api/probes", {"name": "Cage Notes", "description": "UFC"}).json()
    assert probe["answered"] == []
    answer = {"question_id": probe["question"]["id"], "answer": "Boxing"}
    after = _post(client, f"/api/probes/{probe['id']}/answers", answer).json()
    assert after["answered"] == [{"question": "What's out of scope?", "answer": "Boxing"}]


def test_a_probe_starts_with_the_owners_settings(home: Home) -> None:
    """ADR 0052: what the owner chose on step 1 is theirs, said in the playback, and a setting
    that doesn't exist is refused before any model call."""
    drafted = [_guesses(NO_SCOPE_OUT), _guesses(NO_SCOPE_OUT)]
    client, model = _client(home, {"probe.draft": drafted, "probe.ask": _question})
    settings = {"voice": "columnist", "editorial_line": "Fighter-first", "auto_write": False}
    probe = _post(client, "/api/probes", {"name": "Cage Notes", "description": "UFC news",
                                          "settings": settings}).json()  # fmt: skip
    lines = {s["name"]: s for s in probe["settings"]}
    assert lines["voice"]["chosen"] and "Columnist" in lines["voice"]["sentence"]
    assert lines["auto_write"]["chosen"] and not lines["approval"]["chosen"]
    assert probe["publishes_alone"] is False  # ADR 0053: every story waits, by default
    line = next(s for s in probe["slots"] if s["name"] == "editorial_line")
    assert line["state"] == "confirmed"
    drafts = sum(t.name == "probe.draft" for t in model.tasks)
    bad = _post(client, "/api/probes", {"name": "X", "settings": {"voice": "pirate"}})
    assert bad.status_code == 422 and "pirate" in bad.json()["detail"]
    assert sum(t.name == "probe.draft" for t in model.tasks) == drafts  # refused before a call
    gate = {"approval": "auto_after_checks"}
    gated = _post(client, "/api/probes", {"name": "Cage Notes", "description": "UFC news",
                                          "settings": gate}).json()  # fmt: skip
    assert gated["publishes_alone"] is True


def test_a_probe_with_a_custom_voice_asks_its_choices_first(home: Home) -> None:
    """ADR 0057: samples on step 1 are drafted into a voice; what they leave open is asked
    first, as a choice, and a choice that names none is refused with what to choose."""
    samples = [
        "I went to the hearing expecting a fight, and I got one. The council spent two hours on "
        "a bike lane that costs less than the coffee budget. That tells you about priorities.",
        "The library board will meet on Tuesday to vote on a new branch schedule, according to "
        "its agenda. The change would cut Sunday hours at two branches, the board said.",
    ]
    voice = {"point_of_view": "mixed", "formality": "plain", "opinion": "none",
             "voice": ["Short sentences.", "Plain words."],
             "rules": ["Attribute every fact.", "One idea per sentence."],
             "questions": []}  # fmt: skip
    client, _ = _client(home, {"probe.draft": [_guesses(NO_SCOPE_OUT)], "voice.draft": [voice],
                               "probe.ask": _question})  # fmt: skip
    start = {"name": "Branch Lines", "description": "Libraries",
             "settings": {"voice_samples": samples}}  # fmt: skip
    probe = _post(client, "/api/probes", start).json()
    question = probe["question"]
    assert (question["mode"], question["chips"]) == ("choice", ["First person", "Third person"])
    voice_line = next(s for s in probe["settings"] if s["name"] == "voice")
    assert "your own voice" in voice_line["sentence"] and "still open" in voice_line["sentence"]
    path = f"/api/probes/{probe['id']}/answers"
    bad = _post(client, path, {"question_id": question["id"], "answer": "both"})
    assert bad.status_code in (409, 422) and "choose one" in bad.json()["detail"]
    after = _post(client, path, {"question_id": question["id"], "answer": "Third person"}).json()
    assert after["question"]["mode"] != "choice"
    one = _post(client, "/api/probes", {"name": "X", "settings": {"voice_samples": samples[:1]}})
    assert one.status_code == 422
