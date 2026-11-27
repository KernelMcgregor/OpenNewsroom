"""The built-in CSV fact source: read-only facts with data:<table>/<key> provenance."""

from datetime import date
from pathlib import Path

import pytest

from newsroom_connectors.csv_source import CsvFactSource
from newsroom_connectors.facts import Fact, FactSourceError
from newsroom_schema.beat import DataConnector
from newsroom_schema.entities import Entity

ENTITIES = [
    Entity(id="person/ana-ruiz", name="Ana Ruiz", aliases=["the director"], data_key=7),
    Entity(id="org/parks-board", name="Parks Board", data_key="pb"),
    Entity(id="event/pool-vote", name="Pool vote", data_key=42),
    Entity(id="person/no-key", name="No Key"),
]


def write(directory: Path, name: str, text: str) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / name).write_text(text, encoding="utf-8")


@pytest.fixture
def data(tmp_path: Path) -> Path:
    d = tmp_path / "data"
    write(d, "person.csv", "id,name,title\n7,Ana Ruiz,Director of Parks\n8,Bo Lee,Deputy\n")
    write(d, "org.csv", "id,name,seats\npb,Parks Board,5\n")
    write(d, "votes.csv", "id,name,yes,no,date\n42,Pool funding,4,1,2026-11-10\n")
    write(
        d,
        "events.csv",
        "id,date,entity,summary\n"
        "e2,2026-11-20,event/pool-vote,Pool vote moved to December\n"
        "e1,2026-11-10,event/pool-vote,Pool funding passed 4-1\n"
        "e0,2026-10-01,org/parks-board,Board elected a chair\n",
    )
    return d


def source(data: Path, **config: object) -> CsvFactSource:
    settings: dict[str, object] = {
        "kind": "csv",
        "dir": "data",
        "tables": {"event": "votes"},
        "events": "events",
    }
    settings.update(config)
    return CsvFactSource(data, DataConnector.model_validate(settings), ENTITIES)


def test_get_fact_cites_its_row(data: Path) -> None:
    facts = source(data)
    assert facts.get_fact("person/ana-ruiz", "title") == Fact(
        entity_id="person/ana-ruiz", field="title", value="Director of Parks", via="data:person/7"
    )
    assert facts.get_fact("event/pool-vote", "yes") == Fact(
        entity_id="event/pool-vote", field="yes", value="4", via="data:votes/42"
    )


def test_get_entity_returns_the_whole_row(data: Path) -> None:
    record = source(data).get_entity("org/parks-board")
    assert record is not None
    assert (record.table, record.key, record.via) == ("org", "pb", "data:org/pb")
    assert dict(record.fields) == {"id": "pb", "name": "Parks Board", "seats": "5"}


def test_records_are_read_only(data: Path) -> None:
    record = source(data).get_entity("org/parks-board")
    assert record is not None
    with pytest.raises(TypeError):
        record.fields["seats"] = "99"  # type: ignore[index]


def test_unknown_field_names_the_columns(data: Path) -> None:
    with pytest.raises(FactSourceError, match="no column 'salary' in person: id, name, title"):
        source(data).get_fact("person/ana-ruiz", "salary")


@pytest.mark.parametrize("entity_id", ["person/no-key", "person/nobody"])
def test_entities_without_data_have_no_facts(data: Path, entity_id: str) -> None:
    facts = source(data)
    assert facts.get_entity(entity_id) is None
    assert facts.get_fact(entity_id, "name") is None


def test_search_is_case_insensitive_across_tables(data: Path) -> None:
    # Every table, in table-name order, rows in file order; events count too.
    hits = source(data).search("PARKS")
    assert [r.via for r in hits] == ["data:events/e0", "data:org/pb", "data:person/7"]
    assert [r.via for r in source(data).search("parks", limit=1)] == ["data:events/e0"]
    assert source(data).search("   ") == []


def test_recent_events_since_a_date_oldest_first(data: Path) -> None:
    events = source(data).recent_events(date(2026, 11, 1))
    assert [(e.key, e.fields["summary"]) for e in events] == [
        ("e1", "Pool funding passed 4-1"),
        ("e2", "Pool vote moved to December"),
    ]
    assert source(data, events=None).recent_events(date(2026, 1, 1)) == []


def test_check_reports_entities_missing_from_the_data(data: Path) -> None:
    write(data, "person.csv", "id,name,title\n8,Bo Lee,Deputy\n")
    assert source(data).check() == ["person/ana-ruiz: data_key 7 is not in person.csv"]


def test_check_reports_a_missing_table(data: Path) -> None:
    (data / "org.csv").unlink()
    assert source(data).check() == ["org/parks-board: no table org.csv for kind 'org'"]


def test_excel_byte_order_mark_is_handled(data: Path) -> None:
    (data / "org.csv").write_bytes(b"\xef\xbb\xbfid,name,seats\npb,Parks Board,5\n")
    assert source(data).get_fact("org/parks-board", "seats") is not None


BAD_DATA = {
    "no id column": ("person.csv", "name,title\nAna,Director\n", "person.csv: no id column"),
    "duplicate id": ("org.csv", "id,name\npb,A\npb,B\n", "org.csv: duplicate id 'pb' on line 3"),
    "bad table name": ("Vote-List.csv", "id\n1\n", "Vote-List.csv: table names must match"),
    "bad event date": ("events.csv", "id,date\ne1,soon\n", "events.csv: id 'e1': date 'soon'"),
    "not utf-8": ("org.csv", None, "org.csv: not valid UTF-8"),
    "empty id": ("org.csv", "id,name\n,A\n", "org.csv: line 2: id '' must be non-empty"),
    "id with a space": ("org.csv", "id,name\na b,A\n", "org.csv: line 2: id 'a b' must be"),
    "duplicate column": ("org.csv", "id,v,v\n1,a,b\n", "org.csv: duplicate column 'v'"),
    "short row": ("org.csv", "id,name,seats\npb,Parks\n", "org.csv: line 2: fewer fields"),
    "huge cell": ("org.csv", "id,name\n1," + "x" * 200_000 + "\n", "org.csv: field larger"),
}


@pytest.mark.parametrize(("name", "text", "message"), BAD_DATA.values(), ids=BAD_DATA.keys())
def test_bad_data_is_reported(data: Path, name: str, text: str | None, message: str) -> None:
    if text is None:
        (data / name).write_bytes(b"\xff\xfe")
    else:
        write(data, name, text)
    with pytest.raises(FactSourceError) as exc:
        source(data)
    assert any(p.startswith(message) for p in exc.value.problems), exc.value.problems


def test_missing_folder(tmp_path: Path) -> None:
    with pytest.raises(FactSourceError, match="is not a folder"):
        source(tmp_path / "nope")


def test_oversized_table_is_refused(data: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("newsroom_connectors.csv_source.MAX_TABLE_BYTES", 10)
    with pytest.raises(FactSourceError, match="larger than"):
        source(data)


def test_blank_cell_is_no_fact(data: Path) -> None:
    write(data, "votes.csv", "id,name,yes,no,date\n42,Pool funding,,,2026-12-01\n")
    facts = source(data)
    assert facts.get_fact("event/pool-vote", "yes") is None
    assert facts.get_fact("event/pool-vote", "name") is not None


def test_symlinked_tables_are_refused(data: Path, tmp_path: Path) -> None:
    outside = tmp_path / "secret.csv"
    outside.write_text("id,token\n1,hunter2\n")
    (data / "leak.csv").symlink_to(outside)
    with pytest.raises(FactSourceError) as exc:
        source(data)
    assert exc.value.problems == ["leak.csv: symlinks are not allowed in a data folder"]


def test_get_record_by_table_and_key(data: Path) -> None:
    facts = source(data)
    record = facts.get_record("votes", "42")
    assert record is not None and record.via == "data:votes/42" and record.fields["yes"] == "4"
    assert facts.get_record("votes", "999") is None
    assert facts.get_record("nope", "42") is None


def test_tables_and_records(data: Path) -> None:
    facts = source(data)
    assert facts.tables() == ["events", "org", "person", "votes"]
    assert [r.via for r in facts.records("person")] == ["data:person/7", "data:person/8"]
    assert facts.records("nope") == []


def test_a_beat_without_data_gets_an_empty_fact_source(tmp_path: Path) -> None:
    from newsroom_connectors import open_fact_source
    from newsroom_schema.beat import Beat

    budget = {"x_reads_per_day": 0, "llm_usd_per_day": 1}
    beat = Beat.model_validate({
        "beat": "x", "schedule": "0 */3 * * *", "max_stories_per_day": 1, "approval": "queue",
        "sources": "sources.yaml", "entities": "entities.yaml", "style": "style.md",
        "budget": budget, "publish": ["site_markdown"]})  # fmt: skip
    facts = open_fact_source(tmp_path, beat, [])
    assert facts.tables() == [] and facts.get_entity("person/a") is None
    assert facts.get_record("people", "1") is None and facts.check() == []
    assert facts.search("anything") == [] and facts.records("people") == []
