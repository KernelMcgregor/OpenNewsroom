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


def test_a_story_waiting_to_be_written_can_be_read(tmp_path: Path) -> None:
    """Auto-write off (ADR 0044): its detail serves the research it waits with; the queue
    list keeps to its statuses until the desk shows Ready to write (step 4b)."""
    from dataclasses import replace

    from newsroom_core.pipeline import Pipeline
    from newsroom_memory.evidence import EvidenceStore
    from newsroom_schema.beat import Writing

    home = open_home(tmp_path / "home")
    BeatLibrary(home).import_folder(BEATS[0] / "city-hall", NOW)
    base = load_beat(BEATS[0] / "city-hall")
    pack = replace(base, beat=base.beat.model_copy(update={"writing": Writing(auto_write=False)}))
    from newsroom_agents.scout import FixtureXSource, Scout

    assert pack.sources.x_fixture
    x = FixtureXSource(pack.root / pack.sources.x_fixture)
    [candidate] = (Scout(pack.sources, pack.index, EvidenceStore(home.engine), x=x)
                   .sweep(datetime(2026, 11, 24, tzinfo=UTC), NOW).candidates)  # fmt: skip
    model = ScriptedModel({"desk.decide": [C.PITCH], "research.notes": [C.NOTES],
                           "outline": [C.OUTLINE]})  # fmt: skip
    result = Pipeline.open(pack, home.engine, model, model, notes=model,
                           outline=model).process(candidate, NOW)  # fmt: skip
    client = TestClient(create_app(home, BEATS, hosts=TEST_HOSTS))
    detail = client.get(f"/api/stories/{result.story_id}").json()
    assert detail["summary"]["status"] == "ready_to_write"
    assert detail["research"]["outline"]["lede"] == C.OUTLINE["lede"]
    assert client.get("/api/stories").json() == []
