"""The desk API (ADR 0031): stories and their evidence, and the queue's actions, for the web UI
on this machine only."""

import importlib.util
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from newsroom_agents.models import Models, ScriptedModel
from newsroom_api.app import LOCAL_HOSTS, create_app
from newsroom_core.beatpack import load_beat
from newsroom_core.beats import BeatLibrary
from newsroom_core.home import Home, open_home
from newsroom_core.run import run_once
from newsroom_memory.events import EventLog

REPO = Path(__file__).parents[3]
BEATS = (REPO / "beats" / "examples",)  # the shipped examples only, never local beats
NOW = datetime(2026, 11, 24, 18, 0, tzinfo=UTC)
TEST_HOSTS = (*LOCAL_HOSTS, "testserver")  # the test client's own host name


def _pipeline_cases() -> Any:
    path = REPO / "packages" / "core" / "tests" / "test_pipeline.py"
    spec = importlib.util.spec_from_file_location("pipeline_cases_api", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


C = _pipeline_cases()


def _home(tmp_path: Path, answers: dict[str, Any]) -> Home:
    home = open_home(tmp_path / "home")
    BeatLibrary(home).import_folder(BEATS[0] / "city-hall", NOW)  # beats are added, never found
    model = ScriptedModel(answers)
    run_once(load_beat(BEATS[0] / "city-hall"), home, Models(model, model), NOW, offline=True)
    return home


@pytest.fixture
def home(tmp_path: Path) -> Home:
    """A home with one queued, verified city-hall story."""
    return _home(tmp_path, {"desk.decide": [C.PITCH], "writer.write": [C.STORY]})


@pytest.fixture
def client(home: Home) -> TestClient:
    return TestClient(create_app(home, BEATS, hosts=TEST_HOSTS))


def _only(client: TestClient) -> dict[str, Any]:
    [story] = client.get("/api/stories").json()
    return dict(story)


def test_the_queue_lists_stories_with_their_verdicts(client: TestClient) -> None:
    story = _only(client)
    assert story["status"] == "queued" and story["beat"] == "city-hall"
    assert story["outcome"] == "pass" and story["claims"]["fail"] == 0
    assert set(story["claims"]) == {"pass", "needs_review", "fail"}
    assert story["sources"] == 2
    assert client.get("/api/stories", params={"status": "published"}).json() == []
    assert len(client.get("/api/stories", params={"status": "all"}).json()) == 1


def test_a_story_comes_with_its_body_claims_sources_and_trace(client: TestClient) -> None:
    detail = client.get(f"/api/stories/{_only(client)['id']}").json()
    assert detail["summary"]["id"] and detail["body"].strip() and detail["story"]["claims"]
    source = detail["sources"][0]
    assert source["text"] and source["kind"] in ("x_post", "article")
    assert [e["status"] for e in detail["events"]][-1] == "queued"
    assert client.get("/api/stories/st_nope").status_code == 404
    assert detail["research"] is None  # no notes or outline kept for this one


def test_a_story_comes_with_its_research_and_a_name_for_every_source(tmp_path: Path) -> None:
    """The Research panel's data (ADRs 0041, 0042): notes, outline, and labels for each id,
    including a record and evidence the story itself doesn't cite."""
    answers = {"desk.decide": [C.PITCH], "writer.write": [C.STORY], "research.notes": [C.NOTES],
               "outline": [C.OUTLINE]}  # fmt: skip
    client = TestClient(create_app(_home(tmp_path, answers), BEATS, hosts=TEST_HOSTS))
    research = client.get(f"/api/stories/{_only(client)['id']}").json()["research"]
    notes, outline, labels = research["notes"], research["outline"], research["labels"]
    assert notes["summary"] == C.NOTES["summary"]
    assert notes["dropped_quotes"] == ["We will win."]
    assert notes["corroborated"] == [] and notes["corroboration_tried"] is False
    assert outline["lede"] == C.OUTLINE["lede"]
    assert labels[C.COUNCIL] == "@CityCouncil" and labels["data:votes/5521"] == "votes 5521"


def test_a_story_shows_its_database_work(client: TestClient, home: Home) -> None:
    """Showing the work (ADR 0071): each check and need, what ran, and the rows logged."""
    from datetime import UTC, datetime

    from newsroom_memory.events import EventLog
    from newsroom_memory.queries import QueryLog, QueryRun

    story_id, at = _only(client)["id"], datetime(2026, 12, 3, tzinfo=UTC)
    ref = "q_5e1a0c3b9d2f4e61"
    QueryLog(home.engine).add(QueryRun(ref, "city-hall", "gone", "SELECT v.title FROM votes v",
                                       (), at, "h", "f", ("title",), (("Transit budget",),),
                                       False, ("votes.title",)))  # fmt: skip
    events = EventLog(home.engine)
    events.record(story_id, "research_gaps", at, asked=["Which votes?"],
                  found=[{"need": "Which votes?", "answer": ref, "sql": "SELECT v.title FROM "
                          "votes v", "tries": ["no such table: vote"]}], open=[])  # fmt: skip
    events.record(story_id, "checked_against_data", at, claim="It passed",
                  label="not_enough_info", sql=None, tries=[], answer=None)  # fmt: skip
    events.record(story_id, "judged_against_data", at, claims=[
        {"claim": "Transit budget passed", "answer": ref, "label": "supports",
         "span": "title: Transit budget", "rests_on": [1], "rows_hash": "h"}])  # fmt: skip
    data = client.get(f"/api/stories/{story_id}").json()["data"]
    assert [(d["kind"], d["label"]) for d in data] == [("researched", "found"),
                                                       ("checked", "not_enough_info"),
                                                       ("verified", "supported")]  # fmt: skip
    # What the verdict rests on: the judge's span, and the row it covers
    assert (data[2]["span"], data[2]["rests_on"]) == ("title: Transit budget", [1])
    assert (data[1]["span"], data[1]["rests_on"]) == ("", [])
    found = data[0]
    assert found["tries"] == ["no such table: vote"]
    # A connection removed since: its rows still show, under the names they ran with
    assert found["answer"]["rows"] == [["Transit budget"]] and found["answer"]["columns"] == [
        "title"
    ]
    assert data[1]["answer"] is None
    # A connection removed since: what it read has no meaning to show
    assert found["answer"]["meanings"] == []


def test_database_steps_it_cant_read_never_cost_the_story_page(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("a SQL it can't label")

    monkeypatch.setattr("newsroom_api.app.data_work", broken)
    shown = client.get(f"/api/stories/{_only(client)['id']}")
    assert shown.status_code == 200 and shown.json()["data"] == []


def test_approve_and_reject_go_through_the_queue(client: TestClient) -> None:
    story_id = _only(client)["id"]
    done = client.post(f"/api/stories/{story_id}/approve", json={})
    assert done.status_code == 200 and done.json()["published"] == ["site_markdown"]
    again = client.post(f"/api/stories/{story_id}/approve", json={})
    assert again.status_code == 409  # not queued any more: the queue's own rule
    assert client.post(f"/api/stories/{story_id}/reject", json={"reason": "x"}).status_code == 409
    assert client.post(f"/api/stories/{story_id}/reject", json={"reason": ""}).status_code == 422


def test_a_rejection_is_recorded_with_who_and_why(client: TestClient) -> None:
    story_id = _only(client)["id"]
    assert client.post(f"/api/stories/{story_id}/reject", json={"reason": "not news"}).is_success
    events = client.get(f"/api/stories/{story_id}").json()["events"]
    assert events[-1]["status"] == "rejected"
    assert events[-1]["note"] == {"by": "editor (web)", "reason": "not news"}


def test_a_failing_story_needs_the_override_and_the_override_is_recorded(tmp_path: Path) -> None:
    home = _home(tmp_path, {"desk.decide": [C.PITCH], "writer.write": [C.FABRICATED],
                            "writer.revise": [C.FABRICATED, C.FABRICATED]})  # fmt: skip
    client = TestClient(create_app(home, BEATS, hosts=TEST_HOSTS))
    story = _only(client)
    assert story["outcome"] == "block"
    refused = client.post(f"/api/stories/{story['id']}/approve", json={})
    assert refused.status_code == 409 and "despite" in refused.json()["detail"]
    done = client.post(f"/api/stories/{story['id']}/approve", json={"despite_problems": True})
    assert done.status_code == 200
    approved = next(e for e in EventLog(home.engine).history(story["id"])
                    if e.status == "approved")  # fmt: skip
    assert approved.note["despite_problems"] is True and approved.note["by"] == "editor (web)"


def test_two_approvals_at_once_publish_only_once(client: TestClient, home: Home) -> None:
    """A double click: two requests, one story, one publish."""
    story_id = _only(client)["id"]
    codes: list[int] = []

    def go() -> None:
        codes.append(client.post(f"/api/stories/{story_id}/approve", json={}).status_code)

    threads = [threading.Thread(target=go) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(codes) == [200, 409]
    published = [e for e in EventLog(home.engine).history(story_id) if e.status == "published"]
    assert len(published) == 1


def test_a_story_whose_beat_is_gone_cant_be_approved(home: Home, tmp_path: Path) -> None:
    from newsroom_core.beats import BeatLibrary

    client = TestClient(create_app(home, BEATS, hosts=TEST_HOSTS))
    assert BeatLibrary(home).remove("city-hall")  # imported when the desk opened, then removed
    refused = client.post(f"/api/stories/{_only(client)['id']}/approve", json={})
    assert refused.status_code == 409 and "no beat 'city-hall'" in refused.json()["detail"]


@pytest.mark.parametrize("headers", [
    {"Content-Type": "text/plain"},  # a form or a no-preflight fetch
    {},
])  # fmt: skip
def test_an_action_must_be_json(client: TestClient, headers: dict[str, str]) -> None:
    story_id = _only(client)["id"]
    refused = client.post(f"/api/stories/{story_id}/approve", content=b"{}", headers=headers)
    assert refused.status_code == 415
    assert _only(client)["status"] == "queued"


def test_an_action_from_another_site_is_refused(client: TestClient) -> None:
    story_id = _only(client)["id"]
    refused = client.post(f"/api/stories/{story_id}/approve", json={},
                          headers={"Origin": "https://evil.example"})  # fmt: skip
    assert refused.status_code == 403 and _only(client)["status"] == "queued"
    ok = client.post(f"/api/stories/{story_id}/approve", json={},
                     headers={"Origin": "http://localhost:3210"})  # fmt: skip
    assert ok.status_code == 200


def test_beats_on_this_machine_are_listed(client: TestClient) -> None:
    beats = {b["beat"]: b for b in client.get("/api/beats").json()}
    assert beats["city-hall"]["approval"] == "queue"
    assert beats["city-hall"]["name"] == "City Hall"  # no name in its beat.yaml: the slug


def test_only_requests_addressed_to_this_machine_are_answered(home: Home) -> None:
    """A page that points its own domain at 127.0.0.1 (DNS rebinding) still sends its domain
    as the Host: refused. So is the test client's own name, outside tests."""
    for base in ("http://evil.example", "http://testserver"):
        client = TestClient(create_app(home, BEATS), base_url=base)
        assert client.get("/api/stories").status_code == 400
    local = TestClient(create_app(home, BEATS), base_url="http://127.0.0.1:8000")
    assert local.get("/api/health").status_code == 200


def test_another_local_app_on_a_common_port_is_not_the_web_app(client: TestClient) -> None:
    """Port 3000 is where most dev servers run; the desk's web app has its own."""
    story_id = _only(client)["id"]
    refused = client.post(f"/api/stories/{story_id}/approve", json={},
                          headers={"Origin": "http://localhost:3000"})  # fmt: skip
    assert refused.status_code == 403


def test_only_the_local_web_app_may_read_answers(client: TestClient) -> None:
    ok = client.get("/api/health", headers={"Origin": "http://localhost:3210"})
    assert ok.headers.get("access-control-allow-origin") == "http://localhost:3210"
    other = client.get("/api/health", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in other.headers


def test_the_docs_page_is_off_unless_asked_for(home: Home) -> None:
    assert TestClient(create_app(home, BEATS, hosts=TEST_HOSTS)).get("/api/docs").status_code == 404
    on = TestClient(create_app(home, BEATS, hosts=TEST_HOSTS, docs=True))
    assert on.get("/api/docs").status_code == 200


def test_answers_match_the_schema(client: TestClient) -> None:
    from jsonschema import Draft202012Validator

    from newsroom_schema import load_schema

    schema = load_schema("desk_api")
    detail = client.get(f"/api/stories/{_only(client)['id']}").json()
    for name, value in [("StorySummary", _only(client)), ("StoryDetail", detail)]:
        sub = {"$ref": f"#/$defs/{name}", "$defs": schema["$defs"]}
        assert not list(Draft202012Validator(sub).iter_errors(value)), name


def test_notes_kept_before_corroboration_was_recorded_still_load(home: Home) -> None:
    from newsroom_memory.research import ResearchStore

    client = TestClient(create_app(home, BEATS, hosts=TEST_HOSTS))
    story_id = _only(client)["id"]
    old = {"sources": [{"id": "data:votes/5521", "takeaways": [{"fact": "7-2.", "quotes": []}]}],
           "summary": "Moved.", "dropped_quotes": []}  # fmt: skip
    ResearchStore(home.engine).save(story_id, NOW, notes=old)
    notes = client.get(f"/api/stories/{story_id}").json()["research"]["notes"]
    assert notes["corroboration_tried"] is None and notes["corroborated"] == []


def test_an_odd_research_row_never_costs_the_story_page(home: Home) -> None:
    from newsroom_memory.research import ResearchStore

    client = TestClient(create_app(home, BEATS, hosts=TEST_HOSTS))
    story_id = _only(client)["id"]
    odd = {"sources": [], "summary": "Moved.", "something_new": 1}
    ResearchStore(home.engine).save(story_id, NOW, notes=odd)
    response = client.get(f"/api/stories/{story_id}")
    assert (
        response.status_code == 200 and response.json()["research"]["notes"]["summary"] == "Moved."
    )


def test_a_malformed_research_row_is_left_out_not_a_500(home: Home) -> None:
    from newsroom_memory.research import ResearchStore

    client = TestClient(create_app(home, BEATS, hosts=TEST_HOSTS))
    story_id = _only(client)["id"]
    bad = {"sources": [{"takeaways": []}], "summary": "x"}  # a source with no id
    ResearchStore(home.engine).save(story_id, NOW, notes=bad, outline={"points": [{"text": "x"}]})
    response = client.get(f"/api/stories/{story_id}")
    assert response.status_code == 200 and response.json()["research"] is None


def _waiting_home(tmp_path: Path) -> tuple[Home, str]:
    """A home with one city-hall story waiting as ready_to_write (auto-write off)."""
    from dataclasses import replace

    from newsroom_agents.scout import FixtureXSource, Scout
    from newsroom_core.pipeline import Pipeline
    from newsroom_memory.evidence import EvidenceStore
    from newsroom_schema.beat import Writing

    home = open_home(tmp_path / "home")
    BeatLibrary(home).import_folder(BEATS[0] / "city-hall", NOW)
    base = load_beat(BEATS[0] / "city-hall")
    pack = replace(base, beat=base.beat.model_copy(update={"writing": Writing(auto_write=False)}))
    assert pack.sources.x_fixture
    x = FixtureXSource(pack.root / pack.sources.x_fixture)
    hall = EvidenceStore(home.engine, beat="city-hall")
    [candidate] = (Scout(pack.sources, pack.index, hall, x=x)
                   .sweep(datetime(2026, 11, 24, tzinfo=UTC), NOW).candidates)  # fmt: skip
    model = ScriptedModel({"desk.decide": [C.PITCH], "research.notes": [C.NOTES],
                           "outline": [C.OUTLINE]})  # fmt: skip
    result = Pipeline.open(pack, home.engine, model, model, notes=model,
                           outline=model).process(candidate, NOW)  # fmt: skip
    assert result.story_id
    return home, result.story_id


def test_a_story_waiting_to_be_written_is_listed_and_read(tmp_path: Path) -> None:
    home, story_id = _waiting_home(tmp_path)
    client = TestClient(create_app(home, BEATS, hosts=TEST_HOSTS))
    detail = client.get(f"/api/stories/{story_id}").json()
    assert detail["summary"]["status"] == "ready_to_write" and not detail["summary"]["writing"]
    assert detail["research"]["outline"]["lede"] == C.OUTLINE["lede"]
    [listed] = client.get("/api/stories", params={"status": "ready_to_write"}).json()
    assert listed["id"] == story_id
    assert client.get("/api/stories").json() == []  # the default listing is the queue


def _write_client(home: Home, answers: dict[str, Any]) -> TestClient:
    model = ScriptedModel(answers)
    return TestClient(create_app(home, BEATS, hosts=TEST_HOSTS, models=Models(model, model)))


def _wait(client: TestClient, story_id: str) -> None:
    job = client.app.state.writes.get(story_id)  # type: ignore[attr-defined]
    if job is not None:  # gone once it's done and a read has noticed
        job.result(timeout=30)


def test_write_article_writes_in_the_background_then_queues(tmp_path: Path) -> None:
    home, story_id = _waiting_home(tmp_path)
    client = _write_client(home, {"writer.write": [C.STORY]})
    started = client.post(f"/api/stories/{story_id}/write", json={})
    assert started.status_code == 202 and started.json() == {"status": "writing"}
    _wait(client, story_id)
    summary = client.get(f"/api/stories/{story_id}").json()["summary"]
    assert summary["status"] == "queued" and not summary["writing"]
    assert summary["headline"] == C.STORY["headline"]
    again = client.post(f"/api/stories/{story_id}/write", json={})
    assert again.status_code == 409 and "not ready to write" in again.json()["detail"]
    assert client.post("/api/stories/st_nope/write", json={}).status_code == 404


def test_write_article_takes_an_edited_outline_and_refuses_a_malformed_one(
    tmp_path: Path,
) -> None:
    home, story_id = _waiting_home(tmp_path)
    client = _write_client(home, {"writer.write": [C.STORY]})
    malformed = {"outline": {"lede": "x", "points": []}}
    bad = client.post(f"/api/stories/{story_id}/write", json=malformed)
    assert bad.status_code == 422
    edited = {"lede": "Moved to March 12.", "points": [{"text": "Date.", "via": [C.COUNCIL]}]}
    assert client.post(f"/api/stories/{story_id}/write", json={"outline": edited}).is_success
    _wait(client, story_id)
    events = [e["status"] for e in client.get(f"/api/stories/{story_id}").json()["events"]]
    assert "write_requested" in events and events[-1] == "queued"


def test_a_failed_write_is_on_the_record_and_the_story_keeps_waiting(tmp_path: Path) -> None:
    home, story_id = _waiting_home(tmp_path)
    client = _write_client(home, {"writer.write": []})  # no answer: the model fails
    assert client.post(f"/api/stories/{story_id}/write", json={}).is_success
    _wait(client, story_id)
    detail = client.get(f"/api/stories/{story_id}").json()
    assert detail["summary"]["status"] == "ready_to_write"
    assert detail["events"][-1]["status"] == "write_failed"
    # A check that fails before writing starts is on the record too.
    stray = {"lede": "x", "points": [{"text": "y", "via": ["ev_nowhere"]}]}
    assert client.post(f"/api/stories/{story_id}/write", json={"outline": stray}).is_success
    _wait(client, story_id)
    last = client.get(f"/api/stories/{story_id}").json()["events"][-1]
    assert last["status"] == "write_failed" and "ev_nowhere" in last["note"]["reason"]


def test_a_story_being_written_cant_be_approved_or_rejected(tmp_path: Path) -> None:
    home, story_id = _waiting_home(tmp_path)
    release = threading.Event()

    def slow(task: Any) -> dict[str, Any]:
        release.wait(timeout=30)
        return dict(C.STORY)

    client = _write_client(home, {"writer.write": slow})
    assert client.post(f"/api/stories/{story_id}/write", json={}).is_success
    summary = client.get(f"/api/stories/{story_id}").json()["summary"]
    assert summary["writing"] and summary["status"] == "ready_to_write"
    rejected = client.post(f"/api/stories/{story_id}/reject", json={"reason": "no"})
    assert rejected.status_code == 409 and "being written" in rejected.json()["detail"]
    assert client.post(f"/api/stories/{story_id}/approve", json={}).status_code == 409
    assert client.post(f"/api/stories/{story_id}/write", json={}).status_code == 409
    release.set()
    _wait(client, story_id)
    assert client.get(f"/api/stories/{story_id}").json()["summary"]["status"] == "queued"


def test_an_edited_outline_with_a_bent_quote_is_refused_on_the_record(tmp_path: Path) -> None:
    home, story_id = _waiting_home(tmp_path)
    client = _write_client(home, {"writer.write": [C.STORY]})
    bent = {"lede": '"We will win this vote," the mayor said.',
            "points": [{"text": "Her post.", "via": [C.MAYOR]}]}  # fmt: skip
    assert client.post(f"/api/stories/{story_id}/write", json={"outline": bent}).is_success
    _wait(client, story_id)
    detail = client.get(f"/api/stories/{story_id}").json()
    assert detail["summary"]["status"] == "ready_to_write"
    last = detail["events"][-1]
    assert last["status"] == "write_failed" and "quote not in its sources" in last["note"]["reason"]


# --- I'll write it (ADR 0046) ---

HAND = {
    "headline": "Transit vote moves to March 12",
    "dek": None,
    "body": '"We\'re not done yet," the mayor wrote. "We will win this," she added.',
}


def test_your_quotes_are_checked_as_you_write(tmp_path: Path) -> None:
    home, story_id = _waiting_home(tmp_path)
    client = TestClient(create_app(home, BEATS, hosts=TEST_HOSTS))
    warnings = client.post(f"/api/stories/{story_id}/human-draft/check", json=HAND).json()
    assert any("We will win this" in w for w in warnings["warnings"])
    assert not any("not done yet" in w for w in warnings["warnings"])
    assert client.get(f"/api/stories/{story_id}").json()["summary"]["status"] == "ready_to_write"
    assert client.post("/api/stories/st_nope/human-draft/check", json=HAND).status_code == 404


def test_your_story_is_saved_as_written_and_approved_by_you(tmp_path: Path) -> None:
    home, story_id = _waiting_home(tmp_path)
    client = _write_client(home, {"extract.claims": [C.LISTED]})
    saved = client.post(f"/api/stories/{story_id}/human-draft", json=HAND)
    assert saved.is_success, saved.text
    done = saved.json()
    assert done["summary"]["author"] == "human" and done["summary"]["status"] == "queued"
    assert done["claims_listed"] and done["warnings"]
    detail = client.get(f"/api/stories/{story_id}").json()
    assert detail["body"].strip() == HAND["body"]  # exactly as written
    again = client.post(f"/api/stories/{story_id}/human-draft", json=HAND)
    assert again.status_code == 409 and "not ready to write" in again.json()["detail"]
    approved = client.post(f"/api/stories/{story_id}/approve", json={})
    assert approved.is_success and approved.json()["published"]


def test_an_agents_story_says_so(client: TestClient) -> None:
    assert _only(client)["author"] == "agent"


def test_the_voice_presets_are_listed(client: TestClient) -> None:
    voices = client.get("/api/voices").json()
    assert [v["slug"] for v in voices] == ["wire", "columnist"]
    columnist = next(v for v in voices if v["slug"] == "columnist")
    assert columnist["point_of_view"] == "first" and columnist["opinion"] == "opinion"
    assert columnist["example"] and len(columnist["version"]) == 12


def test_the_research_carries_the_perspective_questions(tmp_path: Path) -> None:
    """ADRs 0060, 0061: the questions a Deep story was researched with, and whether its
    sources answer each; notes kept before them read as none."""
    from newsroom_memory.research import ResearchStore

    answers = {"desk.decide": [C.PITCH], "writer.write": [C.STORY], "research.notes": [C.NOTES],
               "outline": [C.OUTLINE]}  # fmt: skip
    home = _home(tmp_path, answers)
    client = TestClient(create_app(home, BEATS, hosts=TEST_HOSTS))
    story_id = _only(client)["id"]
    assert client.get(f"/api/stories/{story_id}").json()["research"]["notes"]["questions"] == []
    store = ResearchStore(home.engine)
    kept = store.get(story_id)
    assert kept is not None and kept.notes is not None
    asked = [{"question": "When is the vote?", "answered": True},
             {"question": "Why was it moved?", "answered": False}]  # fmt: skip
    store.save(story_id, NOW, notes={**kept.notes, "questions": asked}, outline=kept.outline)
    notes = client.get(f"/api/stories/{story_id}").json()["research"]["notes"]
    assert notes["questions"] == asked


def test_an_odd_stored_question_is_left_out_not_the_panel(tmp_path: Path) -> None:
    from newsroom_memory.research import ResearchStore

    answers = {"desk.decide": [C.PITCH], "writer.write": [C.STORY], "research.notes": [C.NOTES],
               "outline": [C.OUTLINE]}  # fmt: skip
    home = _home(tmp_path, answers)
    client = TestClient(create_app(home, BEATS, hosts=TEST_HOSTS))
    story_id = _only(client)["id"]
    store = ResearchStore(home.engine)
    kept = store.get(story_id)
    assert kept is not None and kept.notes is not None
    odd = [{"question": "When is the vote?", "answered": True}, "not a question",
           {"question": "Why?"}, {"question": 7, "answered": False}]  # fmt: skip
    store.save(story_id, NOW, notes={**kept.notes, "questions": odd}, outline=kept.outline)
    research = client.get(f"/api/stories/{story_id}").json()["research"]
    assert research is not None and research["outline"] is not None
    assert research["notes"]["questions"] == [{"question": "When is the vote?", "answered": True}]


def test_a_claim_that_went_out_can_be_retracted_and_shows_as_history(client: TestClient) -> None:
    """ADR 0074: POST .../claims/{position}/retract, and each claim's state on the story."""
    story_id = _only(client)["id"]
    retract = f"/api/stories/{story_id}/claims/1/retract"
    assert client.post(retract, json={"reason": "wrong"}).status_code == 409  # queued
    assert client.get(f"/api/stories/{story_id}").json()["facts"] == []
    assert client.post(f"/api/stories/{story_id}/approve", json={}).is_success
    facts = client.get(f"/api/stories/{story_id}").json()["facts"]
    assert [f["state"] for f in facts] == ["current"] * 3
    assert client.post(retract, json={"reason": ""}).status_code == 422
    done = client.post(retract, json={"reason": "miscounted"})
    assert done.status_code == 200 and done.json()["state"] == "retracted"
    assert done.json()["retracted"]["by"] == "editor (web)"
    detail = client.get(f"/api/stories/{story_id}").json()
    assert [f["state"] for f in detail["facts"]] == ["current", "retracted", "current"]
    assert detail["facts"][1]["retracted"]["reason"] == "miscounted"
    assert detail["events"][-1]["status"] == "claim_retracted"
    assert client.post(retract, json={"reason": "again"}).status_code == 409
    bad = f"/api/stories/{story_id}/claims/9/retract"
    assert client.post(bad, json={"reason": "x"}).status_code == 409
    negative = f"/api/stories/{story_id}/claims/-1/retract"
    assert client.post(negative, json={"reason": "x"}).status_code == 422
    assert client.post("/api/stories/st_nope/claims/0/retract",
                       json={"reason": "x"}).status_code == 404  # fmt: skip


def test_a_claim_that_failed_to_record_shows_and_is_recorded_again(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#263: the story lists a claim the ledger couldn't keep; POST .../facts/record keeps it."""
    from newsroom_memory.claims import FactLedger

    story_id = _only(client)["id"]
    record = f"/api/stories/{story_id}/facts/record"
    assert client.post(record, json={}).status_code == 409  # queued: nothing to record yet
    real = FactLedger.record

    def second_fails(self: Any, fact: Any, now: Any) -> Any:
        if fact.position == 1:
            raise RuntimeError("database went away")
        return real(self, fact, now)

    monkeypatch.setattr(FactLedger, "record", second_fails)
    assert client.post(f"/api/stories/{story_id}/approve", json={}).is_success
    detail = client.get(f"/api/stories/{story_id}").json()
    [missing] = detail["unrecorded"]
    assert missing["position"] == 1 and missing["error"] == "RuntimeError"
    assert [f["position"] for f in detail["facts"]] == [0, 2]
    monkeypatch.setattr(FactLedger, "record", real)
    done = client.post(record, json={})
    assert done.status_code == 200 and done.json() == {"unrecorded": []}
    detail = client.get(f"/api/stories/{story_id}").json()
    assert detail["unrecorded"] == [] and len(detail["facts"]) == 3
    assert client.post("/api/stories/st_nope/facts/record", json={}).status_code == 404


def test_a_claim_that_cant_be_recorded_to_retract_is_a_409(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review: recording a pre-ledger claim first can be refused (recorded already, differently):
    a 409 with why, never a 500."""
    from newsroom_core.queue import Queue
    from newsroom_memory.claims import FactLedger

    story_id = _only(client)["id"]
    monkeypatch.setattr(Queue, "_remember", lambda *a, **k: None)  # went out before the ledger
    assert client.post(f"/api/stories/{story_id}/approve", json={}).is_success

    def refused(*args: Any, **kwargs: Any) -> Any:
        raise ValueError("claim 0 is recorded already, differently")

    monkeypatch.setattr(FactLedger, "record", refused)
    done = client.post(f"/api/stories/{story_id}/claims/0/retract", json={"reason": "x"})
    assert done.status_code == 409 and "recorded already" in done.json()["detail"]


def test_leads_are_needs_and_are_settled(client: TestClient, home: Home) -> None:
    """ADR 0079 (#311): GET /api/desk/needs serves open leads; POST /api/leads/{id}/settle."""
    from newsroom_memory.leads import Leads

    Leads(home.engine).keep("city-hall", "change", "event/transit-budget-vote", "fact:1",
                            "The vote is set for March 12", "ev_new",
                            "The vote moves to March 19.", datetime.now(UTC),
                            story_id="st_1")  # fmt: skip
    [lead] = [n for n in client.get("/api/desk/needs").json() if n["kind"] == "lead"]
    assert lead["lead_kind"] == "change" and lead["detail"] == "Now: The vote moves to March 19."
    assert lead["href"] == "/story?id=st_1" and lead["evidence"] == "ev_new"
    settle = f"/api/leads/{lead['lead']}/settle"
    assert client.post(settle, json={"how": "maybe"}).status_code == 422
    assert client.post(settle, json={"how": "dismissed"}).json() == {"settled": True}
    assert client.post(settle, json={"how": "done"}).status_code == 404
    assert not [n for n in client.get("/api/desk/needs").json() if n["kind"] == "lead"]


def test_memory_search_returns_passages_with_their_labels(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """GET /api/memory/search (ADR 0075)."""
    monkeypatch.delenv("NEWSROOM_EMBEDDING_MODEL", raising=False)  # never a real model here
    story_id = _only(client)["id"]
    found = client.get("/api/memory/search", params={"q": "transit budget", "beat": "city-hall"})
    assert found.status_code == 200
    passages = found.json()
    story = next(p for p in passages if p["ref"] == story_id)
    assert story["kind"] == "story" and story["beat"] == "city-hall"
    assert not story["informs_only"] and "keyword" in story["found_by"]
    named = client.get("/api/memory/search", params={"q": "the mayor", "beat": "city-hall"})
    assert any("person/maria-alvarez" in p["entities"] for p in named.json())
    anyone = client.get("/api/memory/search", params={"q": "transit budget"}).json()
    assert anyone and all(p["informs_only"] for p in anyone)
    alvarez = {"q": "", "beat": "city-hall", "entity": "person/maria-alvarez"}
    entity = client.get("/api/memory/search", params=alvarez)
    assert entity.status_code == 200 and entity.json()
    assert client.get("/api/memory/search", params={"q": "x", "beat": "nope"}).status_code == 404
    assert client.get("/api/memory/search", params={"q": "x", "limit": 500}).status_code == 422
    assert client.get("/api/memory/search", params={"q": ""}).json() == []  # nothing asked
    assert client.get("/api/memory/search", params={"q": "x" * 501}).status_code == 422


def test_memory_import_brings_past_coverage_in(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """POST /api/beats/{beat}/memory/import (ADR 0078)."""
    monkeypatch.delenv("NEWSROOM_EMBEDDING_MODEL", raising=False)
    folder = tmp_path / "archive"
    folder.mkdir()
    (folder / "vote.txt").write_text("The transit budget vote\n\nThe council voted 5-4.", "utf-8")
    done = client.post("/api/beats/city-hall/memory/import", json={"source": str(folder)})
    assert done.status_code == 200 and done.json() == {"imported": 1, "problems": []}
    found = client.get("/api/memory/search", params={"q": "transit budget vote",
                                                     "beat": "city-hall"}).json()  # fmt: skip
    imported = next(p for p in found if p["kind"] == "imported")
    assert imported["informs_only"] and imported["source"] == "archive"
    missing = client.post("/api/beats/city-hall/memory/import",
                          json={"source": str(tmp_path / "nope")})  # fmt: skip
    assert missing.status_code == 400 and "no feed or folder" in missing.json()["detail"]
    assert client.post("/api/beats/nope/memory/import",
                       json={"source": str(folder)}).status_code == 404  # fmt: skip
    assert client.post("/api/beats/city-hall/memory/import",
                       json={"source": ""}).status_code == 422  # fmt: skip


def test_only_the_desk_on_this_machine_can_import(
    client: TestClient, home: Home, tmp_path: Path
) -> None:
    """Review (#239): an import reads a local path or fetches a URL the person names, the same
    trust as connecting a SQLite file (ADR 0078). Only the desk's own web app on this machine
    can ask: never another site in the browser, never a no-preflight form, never a page that
    points its own domain at this machine (DNS rebinding)."""
    folder = tmp_path / "archive"
    folder.mkdir()
    (folder / "a.txt").write_text("A story\n\nText.", "utf-8")
    url, body = "/api/beats/city-hall/memory/import", {"source": str(folder)}
    assert client.post(url, json=body,
                       headers={"Origin": "https://evil.example"}).status_code == 403  # fmt: skip
    assert client.post(url, content=f'{{"source": "{folder}"}}',
                       headers={"content-type": "text/plain"}).status_code == 415  # fmt: skip
    rebound = TestClient(create_app(home, BEATS), base_url="http://evil.example")
    assert rebound.post(url, json=body).status_code == 400
    found = client.get("/api/memory/search", params={"q": "story", "beat": "city-hall"}).json()
    assert not any(p["kind"] == "imported" for p in found)  # none of them got in


def test_memory_search_adds_meaning_with_an_embedding_model(
    client: TestClient, home: Home, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ADR 0076: with a model set, meaning joins; when it fails, a header says so."""
    from newsroom_agents.embeddings import FakeEmbedder
    from newsroom_core.embedding import embed_due

    monkeypatch.setenv("NEWSROOM_EMBEDDING_MODEL", "fake/16")
    embed_due(home, FakeEmbedder(16), NOW)
    near = C.STORY["body"]  # the story's own words: as near in meaning as it gets
    found = client.get("/api/memory/search", params={"q": near, "beat": "city-hall"})
    assert found.status_code == 200 and "X-Recall-Note" not in found.headers
    assert any("meaning" in p["found_by"] for p in found.json())
    monkeypatch.setenv("NEWSROOM_EMBEDDING_MODEL", "broken/model")  # LiteLLM can't reach it
    left_out = client.get("/api/memory/search", params={"q": "transit budget"})
    assert left_out.status_code == 200 and left_out.json()  # keyword search stands
    assert "meaning search left out" in left_out.headers["X-Recall-Note"]
