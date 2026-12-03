"""A claim's schema context (ADR 0071): the few usable tables it's about, never the whole schema,
never anything the owner hid."""

import json
import sqlite3
from pathlib import Path

import pytest

from newsroom_connectors.dictionary import edit, empty
from newsroom_connectors.sql.context import schema_context
from newsroom_connectors.sql.policy import UsagePolicy, usable
from newsroom_connectors.sql.runners import SqliteRunner
from newsroom_schema.database_schema import DatabaseSchema

FIXTURE = Path(__file__).parents[3] / "beats" / "examples" / "city-hall" / "data" / "city-hall.sql"


@pytest.fixture
def schema(tmp_path: Path) -> DatabaseSchema:
    path = tmp_path / "hall.db"
    with sqlite3.connect(path) as db:
        db.executescript(FIXTURE.read_text())
    return SqliteRunner(path).read_schema()


def test_the_tables_a_claim_is_about_come_first(schema: DatabaseSchema) -> None:
    can = usable(schema, UsagePolicy(sampling=True), "sqlite")
    meant = edit(empty("hall"), "votes", "held_on", meaning="the day the council voted")
    got = schema_context("The council voted on the transit budget on November 18", schema, can,
                         "sqlite", meant)  # fmt: skip
    assert got.tables[0] == "votes" and got.score > 0
    shown = json.loads(got.text)
    held = next(c for c in shown[0]["columns"] if c["name"] == "held_on")
    assert held["meaning"] == "the day the council voted" and held["confirmed"] is True


def test_nothing_hidden_is_shown_not_even_through_a_join(schema: DatabaseSchema) -> None:
    policy = UsagePolicy(sampling=True, off_columns=frozenset({"members.email", "members.id"}))
    can = usable(schema, policy, "sqlite")
    got = schema_context("member votes yes no ward email", schema, can, "sqlite")
    assert "email" not in got.text
    bridge = next(t for t in json.loads(got.text) if t["table"] == "member_votes")
    assert all(j["to"] != "members" for j in bridge["joins"])  # members.id is off


def test_a_claim_about_nothing_there_links_no_table(schema: DatabaseSchema) -> None:
    can = usable(schema, UsagePolicy(sampling=True), "sqlite")
    got = schema_context("The quarterback threw for 300 yards", schema, can, "sqlite")
    assert got.tables == () and got.score == 0


def test_sampled_values_of_a_hidden_column_are_never_shown(schema: DatabaseSchema) -> None:
    from newsroom_schema.database_samples import DatabaseSamples

    email = {"table": "members", "column": "email", "values": ["dev@private.example"], "more": True}
    name = {"table": "members", "column": "name", "values": ["Dev Okafor"], "more": True}
    samples = DatabaseSamples.model_validate({"fingerprint": "f", "columns": [email, name]})
    policy = UsagePolicy(sampling=True, off_columns=frozenset({"members.email"}))
    got = schema_context("Dev Okafor email ward", schema, usable(schema, policy, "sqlite"),
                         "sqlite", None, samples)  # fmt: skip
    assert "Dev Okafor" in got.text and "private.example" not in got.text


def test_a_claim_gets_the_few_examples_it_shares_words_with_that_the_beat_can_see(
    schema: DatabaseSchema,
) -> None:
    """Vanna's third kind of context (ADR 0071): at most three of the owner's examples, by the
    words they share with the claim, and only those reading nothing the beat wasn't given."""
    from newsroom_connectors.sql.context import examples_for
    from newsroom_schema.dictionary import Example

    def ex(claim: str, tables: list[str], reads: list[str], flag: str | None = None) -> Example:
        return Example(claim=claim, sql=f"SELECT 1 -- {claim}", tables=tables, reads=reads,
                       flag=flag)  # fmt: skip

    votes = ["votes.title", "votes.result"]
    examples = [
        ex("The library hours vote passed", ["votes"], votes),
        ex("The parks vote passed", ["votes"], votes),
        ex("The transit vote failed", ["votes"], votes),
        ex("The budget vote passed unanimously", ["votes"], votes),
        ex(
            "Alvarez voted yes on the transit budget",
            ["members", "member_votes"],
            ["members.name", "member_votes.choice"],
        ),
        ex("Brooks voted yes on the transit budget", ["members"], ["members.email"]),
        ex("Okafor voted yes on the transit budget", ["votes"], votes, flag="a column is gone"),
    ]
    can = usable(schema, UsagePolicy(sampling=True, off_columns=frozenset({"members.email"})),
                 "sqlite")  # fmt: skip
    got = json.loads(examples_for("Patel voted yes on the transit budget", examples, can,
                                  "sqlite"))  # fmt: skip
    claims = [e["claim"] for e in got]
    assert len(claims) <= 3 and claims[0] == "Alvarez voted yes on the transit budget"
    assert "Brooks voted yes on the transit budget" not in claims  # reads a hidden column
    assert "Okafor voted yes on the transit budget" not in claims  # flagged
    assert set(got[0]) == {"claim", "sql"}
    # A beat given only votes never sees an example over members
    only_votes = {k: v for k, v in can.items() if k == "votes"}
    narrowed = json.loads(examples_for("Patel voted yes on the transit budget", examples,
                                       only_votes, "sqlite"))  # fmt: skip
    assert all("members" not in e["sql"] for e in narrowed)
    assert json.loads(examples_for("The quarterback threw", examples, can, "sqlite")) == []
