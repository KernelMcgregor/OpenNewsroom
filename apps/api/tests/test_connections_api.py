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
                       "where": whole, "secret_saved": False, "beats": [],
                       "to_review": 0}]  # fmt: skip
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


@pytest.fixture
def hall(client: TestClient, home: Home, tmp_path: Path) -> str:
    """The city-hall fixture, connected and read, sampling still off; and a beat to attach."""
    from datetime import UTC, datetime

    from newsroom_memory.beats import BeatRecords, BeatRow

    path = tmp_path / "hall.db"
    with sqlite3.connect(path) as db:
        db.executescript((REPO / "beats/examples/city-hall/data/city-hall.sql").read_text())
    post(client, "/api/connections", {"settings": {"name": "hall", "kind": "sqlite",
                                                   "path": str(path)}})  # fmt: skip
    BeatRecords(home.engine).save(BeatRow("city-hall", {}, {}, [], ""), datetime.now(UTC))
    assert post(client, "/api/connections/hall/check", {}).status_code == 200
    return str(path)


def test_a_connections_page_shows_its_structure_and_the_owners_choices(
    client: TestClient, hall: str
) -> None:
    page = client.get("/api/connections/hall/detail").json()
    assert page["sampling"] is False and page["read"] and "samples" not in page
    tables = {t["name"]: t for t in page["tables"]}
    assert set(tables) == {"members", "votes", "member_votes", "vote_tallies"}
    assert tables["member_votes"]["foreign_keys"][0]["table"] in ("members", "votes")
    assert tables["vote_tallies"]["reads"] == ["member_votes"]
    assert all(t["state"] == "hidden" for t in page["tables"])  # nothing read until it's on
    assert any("turn on sampling" in n for n in page["notes"])

    page = post(client, "/api/connections/hall/sampling", {"on": True}).json()
    assert all(t["state"] == "usable" for t in page["tables"])
    page = post(client, "/api/connections/hall/column", {"column": "members.email",
                                                          "on": False}).json()  # fmt: skip
    members = next(t for t in page["tables"] if t["name"] == "members")
    assert {c["name"]: c["state"] for c in members["columns"]}["email"] == "off"
    page = post(client, "/api/connections/hall/table", {"table": "member_votes",
                                                         "included": False}).json()  # fmt: skip
    states = {t["name"]: t["state"] for t in page["tables"]}
    assert states["member_votes"] == "excluded" and states["vote_tallies"] == "hidden"
    assert page["broken_joins"] == ["members and votes can no longer be joined through "
                                    "member_votes"]  # fmt: skip
    page = post(client, "/api/connections/hall/sample", {}).json()
    sampled = {(c["table"], c["column"]) for c in page["samples"]["columns"]}
    assert ("members", "name") in sampled and ("members", "email") not in sampled
    page = post(client, "/api/connections/hall/include-all", {}).json()
    assert all(t["state"] == "usable" for t in page["tables"])


def test_a_beat_is_attached_from_the_connections_page(client: TestClient, hall: str) -> None:
    refused = post(client, "/api/connections/hall/attach", {"beat": "city-hall"})
    assert refused.status_code == 422 and "turn on sampling" in refused.json()["detail"]
    post(client, "/api/connections/hall/sampling", {"on": True})
    page = post(client, "/api/connections/hall/attach", {"beat": "city-hall",
                                                          "tables": ["votes"]}).json()  # fmt: skip
    assert page["beats"] == [{"beat": "city-hall", "connection": "hall", "tables": ["votes"],
                              "usable": ["votes"]}]  # fmt: skip
    listed = client.get("/api/beats/city-hall/connections").json()
    assert listed == page["beats"]
    assert client.get("/api/beats/nope/connections").status_code == 404
    page = post(client, "/api/connections/hall/detach", {"beat": "city-hall"}).json()
    assert page["beats"] == []
    assert post(client, "/api/connections/hall/detach", {"beat": "city-hall"}).status_code == 404


def test_the_connections_page_refuses_what_isnt_there(client: TestClient, hall: str) -> None:
    assert client.get("/api/connections/nope/detail").status_code == 404
    assert post(client, "/api/connections/nope/sampling", {"on": True}).status_code == 404
    bad = post(client, "/api/connections/hall/table", {"table": "nope", "included": False})
    assert bad.status_code == 422 and "no table nope" in bad.json()["detail"]
    off = post(client, "/api/connections/hall/sample", {})
    assert off.status_code == 422 and "sampling is off" in off.json()["detail"]


def test_a_check_says_what_changed(client: TestClient, hall: str) -> None:
    with sqlite3.connect(hall) as db:
        db.execute("ALTER TABLE members ADD COLUMN phone TEXT")
    page = post(client, "/api/connections/hall/check", {}).json()
    assert page["changes"] == ["added column members.phone"]
    assert post(client, "/api/connections/hall/check", {}).json()["changes"] == []


def test_each_state_is_said_as_the_owner_would_read_it(client: TestClient, hall: str) -> None:
    post(client, "/api/connections/hall/sampling", {"on": True})
    post(client, "/api/connections/hall/column", {"column": "member_votes.choice", "on": False})
    post(client, "/api/connections/hall/table", {"table": "member_votes", "included": False})
    with sqlite3.connect(hall) as db:
        db.execute("ALTER TABLE members ADD COLUMN phone TEXT")
        db.execute('CREATE TABLE "Wards" (id INTEGER PRIMARY KEY, "Name" TEXT)')
    page = post(client, "/api/connections/hall/check", {}).json()
    tables = {t["name"]: t for t in page["tables"]}

    def column(table: str, name: str) -> str:
        found: str = next(c["state"] for c in tables[table]["columns"] if c["name"] == name)
        return found

    assert column("member_votes", "choice") == "off"  # off, even in an excluded table
    assert column("member_votes", "vote_id") == "hidden"
    assert column("members", "phone") == "pending" and tables["members"]["state"] == "usable"
    assert tables["Wards"]["state"] == "pending" and column("Wards", "Name") == "hidden"
    # Reviewed: the table keeps the case the owner gave it, in a beat's access too
    page = post(client, "/api/connections/hall/table", {"table": "Wards", "included": True}).json()
    assert {t["name"]: t["state"] for t in page["tables"]}["Wards"] == "usable"
    page = post(client, "/api/connections/hall/attach", {"beat": "city-hall",
                                                          "tables": ["Wards"]}).json()  # fmt: skip
    assert page["beats"][0]["tables"] == ["Wards"] and page["beats"][0]["usable"] == ["Wards"]


def test_a_choice_in_another_case_still_shows_as_made(client: TestClient, hall: str) -> None:
    with sqlite3.connect(hall) as db:
        db.execute('CREATE TABLE "Wards" (id INTEGER PRIMARY KEY, "Name" TEXT)')
    post(client, "/api/connections/hall/check", {})
    post(client, "/api/connections/hall/sampling", {"on": True})
    page = post(client, "/api/connections/hall/column", {"column": "WARDS.name", "on": False})
    wards = next(t for t in page.json()["tables"] if t["name"] == "Wards")
    assert {c["name"]: c["state"] for c in wards["columns"]}["Name"] == "off"
    page = post(client, "/api/connections/hall/table", {"table": "wards", "included": False})
    assert {t["name"]: t["state"] for t in page.json()["tables"]}["Wards"] == "excluded"
    post(client, "/api/connections/hall/table", {"table": "WARDS", "included": True})
    post(client, "/api/connections/hall/column", {"column": "wards.NAME", "on": True})
    post(client, "/api/connections/hall/attach", {"beat": "city-hall", "tables": ["wards"]})
    listed = client.get("/api/beats/city-hall/connections").json()
    assert listed[0]["tables"] == ["Wards"] and listed[0]["usable"] == ["Wards"]


def test_meanings_are_read_changed_from_their_version_and_drafted(home: Home, hall: str) -> None:
    from typing import Any

    from newsroom_agents.models import Models, ModelTask, ScriptedModel

    def reply(task: ModelTask) -> dict[str, Any]:
        return {"tables": [{"name": "members", "description": "council members",
                            "kind": "records", "flag": None, "columns": [
            {"name": "ward", "meaning": "council ward", "unit": None, "null_means": None,
             "flag": "two numbers; not sure"}]}]}  # fmt: skip

    scripted = ScriptedModel({"connect.describe": reply})
    client = TestClient(create_app(home, BEATS, hosts=TEST_HOSTS,
                                   models=Models(small=scripted, strong=scripted)))  # fmt: skip
    page = client.get("/api/connections/hall/dictionary").json()
    assert page == {"dictionary": {"connection": "hall", "version": 0, "tables": []}, "review": []}
    off = post(client, "/api/connections/hall/describe", {})
    assert off.status_code == 422 and "turn on sampling first" in off.json()["detail"]
    post(client, "/api/connections/hall/sampling", {"on": True})
    page = post(client, "/api/connections/hall/describe", {}).json()
    assert page["review"][0] == "members.ward"  # flagged first
    assert any("Left out by the model" in n for n in page["notes"])
    version = page["dictionary"]["version"]
    edit = {"target": "members.ward", "version": version, "action": "edit",
            "meaning": "the ward the member represents"}  # fmt: skip
    page = post(client, "/api/connections/hall/meaning", edit).json()
    ward = page["dictionary"]["tables"][0]["columns"][0]
    assert ward["state"] == "confirmed" and "flag" not in ward
    stale = post(client, "/api/connections/hall/meaning", edit)  # from the version before
    assert stale.status_code == 409 and "read it again" in stale.json()["detail"]
    empty = {"target": "members.title", "version": version + 1, "action": "confirm"}
    refused = post(client, "/api/connections/hall/meaning", empty)
    assert refused.status_code == 422 and "no meaning yet" in refused.json()["detail"]
    assert client.get("/api/connections/nope/dictionary").status_code == 404


def test_a_meanings_every_change_and_a_failed_draft(home: Home, hall: str) -> None:
    from typing import Any

    from newsroom_agents.models import ModelError, Models, ModelTask, ScriptedModel

    def broken(task: ModelTask) -> dict[str, Any]:
        raise ModelError("sk-ant-secret-key leaked; output: Maria Alvarez")

    failing = ScriptedModel({"connect.describe": broken})
    client = TestClient(create_app(home, BEATS, hosts=TEST_HOSTS,
                                   models=Models(small=failing, strong=failing)))  # fmt: skip
    post(client, "/api/connections/hall/sampling", {"on": True})
    failed = post(client, "/api/connections/hall/describe", {})
    assert failed.status_code == 502 and "nothing changed" in failed.json()["detail"]
    assert "Maria" not in failed.text and "sk-ant" not in failed.text
    assert client.get("/api/connections/hall/dictionary").json()["dictionary"]["version"] == 0

    table = {"target": "members", "version": 0, "action": "edit", "kind": "records",
             "description": "council members"}  # fmt: skip
    page = post(client, "/api/connections/hall/meaning", table).json()
    assert page["dictionary"]["tables"][0]["kind"] == "records"
    nothing = post(client, "/api/connections/hall/meaning",
                   {"target": "members", "version": 1, "action": "accept"})  # fmt: skip
    assert nothing.status_code == 422 and "no suggested change" in nothing.json()["detail"]


def test_an_action_that_takes_no_words_refuses_them(client: TestClient, hall: str) -> None:
    sent = {"target": "members", "version": 0, "action": "confirm", "meaning": "x"}
    refused = post(client, "/api/connections/hall/meaning", sent)
    assert refused.status_code == 422 and "takes no words" in refused.json()["detail"]


def test_example_claims_are_added_and_removed_from_their_version(
    client: TestClient, hall: str
) -> None:
    """The owner's example claims with their SQL (ADR 0071), each checked before it's kept."""
    post(client, "/api/connections/hall/sampling", {"on": True})
    version = client.get("/api/connections/hall/dictionary").json()["dictionary"]["version"]
    add = {"action": "add", "version": version, "claim": "The parks vote passed",
           "sql": "SELECT v.title, v.result FROM votes v"}  # fmt: skip
    page = post(client, "/api/connections/hall/examples", add).json()
    [example] = page["dictionary"]["examples"]
    assert example["claim"] == "The parks vote passed" and example["tables"] == ["votes"]
    stale = post(client, "/api/connections/hall/examples", add)
    assert stale.status_code == 409
    writes = {**add, "version": version + 1, "claim": "Wipe it", "sql": "DELETE FROM votes"}
    assert post(client, "/api/connections/hall/examples", writes).status_code == 422
    half = {"action": "add", "version": version + 1, "claim": "No SQL"}
    assert post(client, "/api/connections/hall/examples", half).status_code == 422
    gone = {"action": "remove", "version": version + 1, "number": 1}
    assert post(client, "/api/connections/hall/examples", gone).json()["dictionary"][
        "examples"] == []  # fmt: skip


def test_a_structure_change_is_listed_counted_and_marked_reviewed(
    client: TestClient, hall: str, tmp_path: Path
) -> None:
    """Schema drift (ADR 0072) in the desk API."""
    import sqlite3

    post(client, "/api/connections/hall/check", {})
    with sqlite3.connect(tmp_path / "hall.db") as db:
        db.execute("ALTER TABLE votes DROP COLUMN result")
    page = post(client, "/api/connections/hall/check", {}).json()
    assert page["changes"] == ["removed column votes.result"]
    [change] = page["history"]
    assert change["changes"] == ["removed column votes.result"] and change.get("reviewed") is None
    assert page["connection"]["to_review"] == 1
    listed = client.get("/api/connections").json()
    assert next(c for c in listed if c["settings"]["name"] == "hall")["to_review"] == 1
    page = post(client, "/api/connections/hall/reviewed", {"through": change["id"]}).json()
    assert page["connection"]["to_review"] == 0 and page["history"][0]["reviewed"]
    assert post(client, "/api/connections/hall/reviewed", {}).status_code == 422
    assert post(client, "/api/connections/nope/reviewed", {"through": 1}).status_code == 404


def test_reinterpret_redrafts_what_a_change_touched_or_says_there_is_nothing(
    home: Home, hall: str
) -> None:
    """The Reinterpret button's route (ADR 0072)."""
    from typing import Any

    from newsroom_agents.models import Models, ModelTask, ScriptedModel

    def reply(task: ModelTask) -> dict[str, Any]:
        return {"tables": [{"name": "votes", "description": "council votes", "kind": "records",
                            "flag": None, "columns": [
            {"name": "title", "meaning": "what was voted on", "unit": None, "null_means": None,
             "flag": None}]}]}  # fmt: skip

    scripted = ScriptedModel({"connect.describe": reply})
    client = TestClient(create_app(home, BEATS, hosts=TEST_HOSTS,
                                   models=Models(small=scripted, strong=scripted)))  # fmt: skip
    post(client, "/api/connections/hall/sampling", {"on": True})
    page = post(client, "/api/connections/hall/reinterpret", {}).json()
    assert page["notes"][0].startswith("Nothing usable to redraft") and not scripted.tasks
    with sqlite3.connect(hall) as db:
        db.execute("ALTER TABLE votes DROP COLUMN result")
    post(client, "/api/connections/hall/check", {})
    page = post(client, "/api/connections/hall/reinterpret", {}).json()
    votes = next(t for t in page["dictionary"]["tables"] if t["name"] == "votes")
    assert votes["columns"][0]["meaning"] == "what was voted on"
    assert post(client, "/api/connections/nope/reinterpret", {}).status_code == 404


def test_needs_you_lists_a_changed_connection_until_reviewed(
    client: TestClient, hall: str, tmp_path: Path
) -> None:
    """GET /api/desk/needs (ADR 0072)."""
    import sqlite3

    assert client.get("/api/desk/needs").json() == []
    with sqlite3.connect(tmp_path / "hall.db") as db:
        db.execute("ALTER TABLE votes DROP COLUMN result")
    page = post(client, "/api/connections/hall/check", {}).json()
    [need] = client.get("/api/desk/needs").json()
    assert need["title"] == "Schema changed: hall" and need["detail"] == "Review 1 change"
    assert need["href"] == "/settings/connection?name=hall" and need["kind"] == "schema_changed"
    assert client.get("/api/desk/needs", params={"beat": "city-hall"}).json() == []  # not attached
    post(client, "/api/connections/hall/reviewed", {"through": page["history"][0]["id"]})
    assert client.get("/api/desk/needs").json() == []


def test_a_suggestion_shows_on_its_story_and_is_settled_and_the_recheck_switches(
    client: TestClient, home: Home, hall: str
) -> None:
    """The nightly re-check in the desk (ADR 0072)."""
    from datetime import UTC, datetime

    from newsroom_core.storyfile import load_story
    from newsroom_memory.ledger import StoryLedger
    from newsroom_memory.suggestions import Suggestions

    example = load_story(REPO / "packages/schema/examples/transit-budget-vote-delayed.md")
    front = example.frontmatter.model_copy(update={"beat": "city-hall", "status": "published"})
    StoryLedger(home.engine).save(front, example.body)
    Suggestions(home.engine).add(front.id, "follow_up", "hall", "q_0123456789abcdef", "h2",
                                 datetime.now(UTC), "members changed")  # fmt: skip
    [shown] = client.get(f"/api/stories/{front.id}").json()["suggestions"]
    assert (shown["kind"], shown["detail"]) == ("follow_up", "members changed")
    [need] = client.get("/api/desk/needs").json()
    assert need["kind"] == "suggestion" and need["suggestion"] == shown["id"]
    assert post(client, f"/api/suggestions/{shown['id']}/settle", {"how": "done"}).json() == {
        "settled": True}  # fmt: skip
    assert (
        post(client, f"/api/suggestions/{shown['id']}/settle", {"how": "done"}).status_code == 404
    )
    assert client.get(f"/api/stories/{front.id}").json()["suggestions"] == []
    page = post(client, "/api/connections/hall/recheck", {"on": True}).json()
    assert page["connection"]["settings"]["recheck"] is True
    page = post(client, "/api/connections/hall/recheck", {"on": False}).json()
    assert page["connection"]["settings"]["recheck"] is False
