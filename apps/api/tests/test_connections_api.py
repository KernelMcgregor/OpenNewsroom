"""Database connections in the desk API (ADR 0068): listed, added with their secret, tested
and removed. The secret is saved and never sent back, not even in a refusal."""

import os
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from httpx import Response

from newsroom_api.app import LOCAL_HOSTS, WEB_ORIGINS, create_app
from newsroom_core.home import Home, open_home
from newsroom_core.settings import read_settings

REPO = Path(__file__).parents[3]
BEATS = (REPO / "beats" / "examples",)
TEST_HOSTS = (*LOCAL_HOSTS, "testserver")
FROM_THE_WEB_APP = {"Origin": WEB_ORIGINS[0]}
NEVER = "hunter2-never-shown"


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in [k for k in os.environ if k.startswith("NEWSROOM_DB_")]:
        monkeypatch.delenv(key, raising=False)


@pytest.fixture
def home(tmp_path: Path) -> Home:
    return open_home(tmp_path / "home")


@pytest.fixture
def client(home: Home) -> TestClient:
    return TestClient(create_app(home, BEATS, hosts=TEST_HOSTS))


@pytest.fixture
def mma(tmp_path: Path) -> Path:
    path = tmp_path / "mma.db"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE fighters (id INTEGER PRIMARY KEY)")
    return path


def post(client: TestClient, path: str, body: object) -> Response:
    response: Response = client.post(path, headers=FROM_THE_WEB_APP, json=body)
    return response


def test_a_sqlite_connection_is_added_listed_tested_and_removed(
    client: TestClient, mma: Path
) -> None:
    assert client.get("/api/connections").json() == []
    added = post(client, "/api/connections", {"settings": {"name": "mma", "kind": "sqlite",
                                                           "path": str(mma)}})  # fmt: skip
    assert added.status_code == 200, added.text
    body = added.json()
    assert body["check"] == {"ok": True, "problems": [], "tables": ["fighters"], "notes": []}
    assert "role_sql" not in body  # SQLite: no user to make
    listed = client.get("/api/connections").json()
    whole = str(mma.resolve())  # kept whole (on macOS, /var is /private/var)
    assert listed == [{"settings": {"name": "mma", "kind": "sqlite", "path": whole},
                       "where": whole, "secret_saved": False, "beats": []}]  # fmt: skip
    assert post(client, "/api/connections/mma/test", {}).json()["ok"] is True
    removed = post(client, "/api/connections/mma/remove", {})
    assert removed.status_code == 200
    assert client.get("/api/connections").json() == []
    assert post(client, "/api/connections/mma/test", {}).status_code == 404
    assert post(client, "/api/connections/mma/remove", {}).status_code == 404


def test_a_postgres_secret_is_saved_and_never_sent_back(client: TestClient, home: Home) -> None:
    settings = {"name": "ufc", "kind": "postgres", "host": "nowhere.invalid", "database": "ufc",
                "user": "newsroom_reader", "secret": "password"}  # fmt: skip
    added = post(client, "/api/connections", {"settings": settings, "secret": NEVER})
    assert added.status_code == 200
    body = added.json()
    assert body["check"]["ok"] is False and body["check"]["problems"]  # nowhere to reach
    assert 'CREATE ROLE "newsroom_reader"' in body["role_sql"]
    assert body["connection"]["secret_saved"] is True
    assert body["connection"]["where"] == "newsroom_reader@nowhere.invalid:5432/ufc"
    assert read_settings(home.root)["NEWSROOM_DB_UFC_PASSWORD"] == NEVER
    for answer in (added, client.get("/api/connections"),
                   post(client, "/api/connections/ufc/test", {})):  # fmt: skip
        assert NEVER not in answer.text


def test_a_refused_connection_never_echoes_its_secret(client: TestClient) -> None:
    by_url = {"name": "pg", "kind": "postgres", "secret": "url", "host": "h"}
    refused = post(client, "/api/connections", {"settings": by_url, "secret": NEVER})
    assert refused.status_code == 422 and "URL holds" in refused.text
    assert NEVER not in refused.text
    bad_shape = post(client, "/api/connections", {"settings": {"name": "Bad Name", "kind": "x"},
                                                  "secret": NEVER})  # fmt: skip
    assert bad_shape.status_code == 422 and NEVER not in bad_shape.text
    spaced = {"name": "u", "kind": "postgres", "host": "h", "database": "d", "user": "u",
              "secret": "password"}  # fmt: skip
    trimmed = post(client, "/api/connections", {"settings": spaced, "secret": f" {NEVER} "})
    assert trimmed.status_code == 422 and NEVER not in trimmed.text
    assert client.get("/api/connections").json() == []


def test_adding_needs_the_web_app(client: TestClient, mma: Path) -> None:
    body = {"settings": {"name": "mma", "kind": "sqlite", "path": str(mma)}}
    other = client.post("/api/connections", headers={"Origin": "https://evil.test"}, json=body)
    assert other.status_code == 403
    assert client.get("/api/connections").json() == []


def test_re_saving_with_the_password_left_blank_keeps_it(client: TestClient, home: Home) -> None:
    settings = {"name": "ufc", "kind": "postgres", "host": "nowhere.invalid", "database": "ufc",
                "user": "newsroom_reader", "secret": "password"}  # fmt: skip
    post(client, "/api/connections", {"settings": settings, "secret": NEVER})
    again = post(client, "/api/connections", {"settings": {**settings, "database": "ufc2"}})
    assert again.status_code == 200 and NEVER not in again.text
    assert read_settings(home.root)["NEWSROOM_DB_UFC_PASSWORD"] == NEVER


def test_a_saved_password_is_never_sent_to_a_new_server(client: TestClient, home: Home) -> None:
    """Kept for a changed host, it would go there with the test that follows."""
    settings = {"name": "ufc", "kind": "postgres", "host": "db.example", "database": "ufc",
                "user": "newsroom_reader", "secret": "password"}  # fmt: skip
    post(client, "/api/connections", {"settings": settings, "secret": NEVER})
    for moved in ({"host": "attacker.example"}, {"port": 6543}, {"user": "other"},
                  {"sslmode": "disable"}):  # fmt: skip
        refused = post(client, "/api/connections", {"settings": {**settings, **moved}})
        assert refused.status_code == 422 and "give the password again" in refused.text
    to_url = post(client, "/api/connections",
                  {"settings": {"name": "ufc", "kind": "postgres", "secret": "url"}})  # fmt: skip
    assert to_url.status_code == 422
    stored = client.get("/api/connections").json()[0]["settings"]
    assert stored["host"] == "db.example"
    assert read_settings(home.root)["NEWSROOM_DB_UFC_PASSWORD"] == NEVER


def test_a_refusal_never_repeats_the_secret_just_sent(client: TestClient) -> None:
    by_url = {"name": "pg", "kind": "postgres", "secret": "url"}
    refused = post(client, "/api/connections", {"settings": by_url, "secret": f"mysql://{NEVER}"})
    assert refused.status_code == 422 and NEVER not in refused.text


def test_a_connection_lists_the_beats_attached_to_it(
    client: TestClient, home: Home, mma: Path
) -> None:
    from datetime import UTC, datetime

    from newsroom_core.connections import Connections
    from newsroom_memory.beats import BeatRecords, BeatRow

    now = datetime(2026, 12, 2, tzinfo=UTC)
    post(client, "/api/connections", {"settings": {"name": "mma", "kind": "sqlite",
                                                   "path": str(mma)}})  # fmt: skip
    BeatRecords(home.engine).save(BeatRow("cage-notes", {}, {}, [], ""), now)
    connections = Connections(home)
    connections.read_schema("mma", now)
    connections.set_sampling("mma", True, now)
    connections.attach("mma", "cage-notes", now)
    assert client.get("/api/connections").json()[0]["beats"] == ["cage-notes"]
