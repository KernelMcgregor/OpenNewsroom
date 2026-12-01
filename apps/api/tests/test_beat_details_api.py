"""The rest of a beat in the desk API (ADR 0067): read as its files hold it, saved whole after
every check (422 with the problems), refused when someone saved since (409)."""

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
NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
TEST_HOSTS = (*LOCAL_HOSTS, "testserver")
FROM_THE_WEB_APP = {"Origin": WEB_ORIGINS[0]}


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    home: Home = open_home(tmp_path / "home")
    BeatLibrary(home).import_folder(BEATS[0] / "city-hall", NOW)
    return TestClient(create_app(home, BEATS, hosts=TEST_HOSTS))


def save(client: TestClient, page: dict[str, Any], beat: str = "city-hall", **change: Any) -> Any:
    keys = ("name", "description", "news", "sources", "entities", "budget", "updated")
    body = {k: page[k] for k in keys} | change
    return client.post(f"/api/beats/{beat}/details", headers=FROM_THE_WEB_APP, json=body)


def test_the_rest_of_a_beat_is_read(client: TestClient) -> None:
    page = client.get("/api/beats/city-hall/details")
    assert page.status_code == 200
    body = page.json()
    assert body["name"] == "City Hall" and body["news_changed"] is False
    assert body["sources"]["x_watchlist"] and "x_fixture" not in body["sources"]
    assert body["budget"]["x_reads_per_day"] == 1500
    assert any("data_key" in e for e in body["entities"])  # travels with the entity
    assert client.get("/api/beats/nope/details").status_code == 404


def test_a_change_is_saved_and_says_whether_news_changed(client: TestClient) -> None:
    page = client.get("/api/beats/city-hall/details").json()
    renamed = save(client, page, name="City Hall Desk")
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["name"] == "City Hall Desk" and renamed.json()["news_changed"] is False
    news = save(client, renamed.json(), news=page["news"] + "\n- A resignation is news.\n")
    assert news.status_code == 200 and news.json()["news_changed"] is True


def test_a_change_that_fails_a_check_is_422(client: TestClient) -> None:
    page = client.get("/api/beats/city-hall/details").json()
    first = page["entities"][0]
    clash = [*page["entities"], {"id": "person/other", "name": "Other", "aliases": [first["name"]]}]
    refused = save(client, page, entities=clash)
    assert refused.status_code == 422 and refused.json()["detail"]
    assert client.get("/api/beats/city-hall/details").json() == page


def test_a_change_on_an_old_read_is_409(client: TestClient) -> None:
    page = client.get("/api/beats/city-hall/details").json()
    assert save(client, page, name="First").status_code == 200
    stale = save(client, page, name="Second")
    assert stale.status_code == 409
    assert save(client, page, updated="2026-12-01T12:00:00").status_code == 422  # no zone


def test_a_bad_shape_is_refused_before_the_engine(client: TestClient) -> None:
    page = client.get("/api/beats/city-hall/details").json()
    bad = save(client, page, sources={"x_watchlist": [{"handle": "nope", "trust": "high"}]})
    assert bad.status_code == 422
    assert save(client, page, beat="nope").status_code == 404


def test_a_long_news_md_the_pack_allows_can_be_saved(client: TestClient) -> None:
    page = client.get("/api/beats/city-hall/details").json()
    long = page["news"] + "\n" + "- Another rule about what counts as news.\n" * 800
    saved = save(client, page, news=long)
    assert saved.status_code == 200, saved.text
    budget_only = save(client, saved.json(), budget={**page["budget"], "searches_per_day": 3})
    assert budget_only.status_code == 200


def test_a_page_saved_unchanged_leaves_the_beat_as_it_was(tmp_path: Path) -> None:
    """Defaults the API fills in (a feed's full_text) and 5 read back as 5.0 change nothing."""
    from newsroom_memory.beats import BeatRecords

    home = open_home(tmp_path / "home")
    BeatLibrary(home).import_folder(BEATS[0] / "city-hall", NOW)
    client = TestClient(create_app(home, BEATS, hosts=TEST_HOSTS))
    before = BeatRecords(home.engine).get("city-hall")
    page = client.get("/api/beats/city-hall/details").json()
    assert save(client, page).status_code == 200
    after = BeatRecords(home.engine).get("city-hall")
    assert after is not None and before is not None
    assert (after.beat, after.sources, after.entities, after.news) == (
        before.beat,
        before.sources,
        before.entities,
        before.news,
    )
