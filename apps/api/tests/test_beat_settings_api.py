"""A beat's settings in the desk API (ADR 0067): read with their defaults, saved whole after
every check, refused with the problems (422) or when someone saved since they were read (409)."""

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from newsroom_api.app import LOCAL_HOSTS, WEB_ORIGINS, create_app
from newsroom_core.beats import BeatLibrary
from newsroom_core.home import Home, open_home

REPO = Path(__file__).parents[3]
BEATS = (REPO / "beats" / "examples",)
CITY_HALL = BEATS[0] / "city-hall"
NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
TEST_HOSTS = (*LOCAL_HOSTS, "testserver")
FROM_THE_WEB_APP = {"Origin": WEB_ORIGINS[0]}


@pytest.fixture
def home(tmp_path: Path) -> Home:
    home = open_home(tmp_path / "home")
    BeatLibrary(home).import_folder(CITY_HALL, NOW)
    return home


@pytest.fixture
def client(home: Home) -> TestClient:
    return TestClient(create_app(home, BEATS, hosts=TEST_HOSTS))


def save(
    client: TestClient, settings: dict[str, Any], updated: str, beat: str = "city-hall"
) -> Any:
    return client.post(f"/api/beats/{beat}/settings", headers=FROM_THE_WEB_APP,
                       json={"settings": settings, "updated": updated})  # fmt: skip


def test_a_beats_settings_are_read_with_their_defaults(client: TestClient) -> None:
    page = client.get("/api/beats/city-hall/settings")
    assert page.status_code == 200
    body = page.json()
    assert (body["beat"], body["name"]) == ("city-hall", "City Hall")
    assert body["settings"]["approval"] == "queue"
    assert (
        body["settings"]["timezone"] == "UTC" and body["settings"]["research_depth"] == "standard"
    )
    assert body["voice"] == {"kind": "own", "preset": None}
    assert body["kept"] == [] and body["updated"]


def test_an_unknown_beat_is_404(client: TestClient) -> None:
    assert client.get("/api/beats/nope/settings").status_code == 404
    assert save(client, {}, NOW.isoformat(), beat="nope").status_code == 404


def test_a_change_is_saved_and_answered_with_the_new_settings(client: TestClient) -> None:
    page = client.get("/api/beats/city-hall/settings").json()
    chosen = {**page["settings"], "voice": "wire", "research_depth": "deep",
              "research_perspectives": "lean_to_line", "quiet_hours": {"start": "23:00",
              "end": "07:00"}}  # fmt: skip
    saved = save(client, chosen, page["updated"])
    assert saved.status_code == 200, saved.text
    body = saved.json()
    assert body["settings"]["research_perspectives"] == "lean_to_line"
    assert body["voice"] == {"kind": "preset", "preset": "wire"}
    assert body["updated"] != page["updated"]
    assert client.get("/api/beats/city-hall/settings").json() == body


def test_a_change_that_fails_a_check_is_422_and_stores_nothing(client: TestClient) -> None:
    page = client.get("/api/beats/city-hall/settings").json()
    refused = save(client, {**page["settings"], "research_perspectives": "lean_to_line"},
                   page["updated"])  # fmt: skip
    assert refused.status_code == 422
    assert "only with research depth deep" in refused.json()["detail"]
    assert client.get("/api/beats/city-hall/settings").json() == page


def test_a_change_on_an_old_read_is_409(client: TestClient) -> None:
    page = client.get("/api/beats/city-hall/settings").json()
    assert (
        save(client, {**page["settings"], "max_stories_per_day": 3}, page["updated"]).status_code
        == 200
    )
    stale = save(client, {**page["settings"], "max_stories_per_day": 9}, page["updated"])
    assert stale.status_code == 409 and "read it again" in stale.json()["detail"]
    assert (
        client.get("/api/beats/city-hall/settings").json()["settings"]["max_stories_per_day"] == 3
    )


def test_a_save_needs_the_version_it_was_made_on(client: TestClient) -> None:
    page = client.get("/api/beats/city-hall/settings").json()
    no_version = client.post("/api/beats/city-hall/settings", headers=FROM_THE_WEB_APP,
                             json={"settings": page["settings"]})  # fmt: skip
    assert no_version.status_code == 422
    assert save(client, page["settings"], "yesterday").status_code == 422
    assert save(client, page["settings"], "2026-12-01T12:00:00").status_code == 422  # no zone


def test_a_custom_voice_from_samples_is_422(client: TestClient) -> None:
    page = client.get("/api/beats/city-hall/settings").json()
    samples = {**page["settings"], "voice_samples": ["One sample.", "Another sample."]}
    refused = save(client, samples, page["updated"])
    assert refused.status_code == 422 and "voice_samples" in refused.json()["detail"]


def test_a_save_from_another_site_is_refused(client: TestClient) -> None:
    page = client.get("/api/beats/city-hall/settings").json()
    body = {"settings": page["settings"], "updated": page["updated"]}
    other = client.post(
        "/api/beats/city-hall/settings", headers={"Origin": "https://evil.test"}, json=body
    )
    assert other.status_code == 403


def test_a_beat_that_no_longer_checks_out_says_why(home: Home, client: TestClient) -> None:
    from dataclasses import replace

    from newsroom_memory.beats import BeatRecords

    records = BeatRecords(home.engine)
    row = records.get("city-hall")
    assert row is not None
    records.save(replace(row, beat={**row.beat, "schedule": "whenever"}), NOW)
    broken = client.get("/api/beats/city-hall/settings")
    assert broken.status_code == 422 and "schedule" in broken.json()["detail"]
