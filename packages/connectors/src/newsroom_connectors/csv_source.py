"""Built-in fact source over a folder of CSV files (ADR 0005). Each <table>.csv is a table
with an id column. Data is loaded once into read-only mappings; nothing writes back."""

import csv
import io
import re
from collections.abc import Iterable, Mapping
from datetime import date
from pathlib import Path
from types import MappingProxyType

from newsroom_connectors.facts import Fact, FactSourceError, Record
from newsroom_schema.beat import DataConnector
from newsroom_schema.entities import Entity

_TABLE_NAME = re.compile(r"^[a-z0-9_]+$")
_ID = re.compile(r"^\S+$")  # so data:<table>/<id> matches the story schema's via pattern
MAX_TABLE_BYTES = 50 * 1024 * 1024


class CsvFactSource:
    def __init__(self, folder: Path, config: DataConnector, entities: Iterable[Entity]) -> None:
        if not folder.is_dir():
            raise FactSourceError([f"{folder}: is not a folder"])
        self._config = config
        self._entities = {e.id: e for e in entities}
        problems: list[str] = []
        self._tables: dict[str, dict[str, Mapping[str, str]]] = {}
        for path in sorted(folder.glob("*.csv")):
            if path.is_symlink():  # could point anywhere on disk
                problems.append(f"{path.name}: symlinks are not allowed in a data folder")
                continue
            if not _TABLE_NAME.match(path.stem):
                problems.append(f"{path.name}: table names must match [a-z0-9_]+ (e.g. votes.csv)")
                continue
            rows = _read_table(path, problems)
            if rows is not None:
                self._tables[path.stem] = rows
        if config.events:
            events = self._tables.get(config.events)
            if events is None:
                problems.append(f"{config.events}.csv: events table not found")
            else:
                _check_dates(config.events, events, problems)
        if problems:
            raise FactSourceError(problems)

    def get_entity(self, entity_id: str) -> Record | None:
        entity = self._entities.get(entity_id)
        if entity is None or entity.data_key is None:
            return None
        table = self._table_for(entity)
        row = self._tables.get(table, {}).get(str(entity.data_key))
        return None if row is None else Record(table, str(entity.data_key), row)

    def get_fact(self, entity_id: str, field: str) -> Fact | None:
        record = self.get_entity(entity_id)
        if record is None:
            return None
        if field not in record.fields:
            columns = ", ".join(record.fields)
            raise FactSourceError([f"no column {field!r} in {record.table}: {columns}"])
        value = record.fields[field]
        # A blank cell is no value, never something to cite ("0 votes", "no result").
        return Fact(entity_id, field, value, record.via) if value else None

    def get_record(self, table: str, key: str) -> Record | None:
        row = self._tables.get(table, {}).get(key)
        return None if row is None else Record(table, key, row)

    def tables(self) -> list[str]:
        return sorted(self._tables)

    def records(self, table: str) -> list[Record]:
        return [Record(table, key, row) for key, row in self._tables.get(table, {}).items()]

    def search(self, query: str, limit: int = 20) -> list[Record]:
        needle = query.strip().casefold()
        if not needle:
            return []
        hits: list[Record] = []
        for table, rows in sorted(self._tables.items()):
            for key, row in rows.items():
                if any(needle in value.casefold() for value in row.values()):
                    hits.append(Record(table, key, row))
                    if len(hits) >= limit:
                        return hits
        return hits

    def recent_events(self, since: date) -> list[Record]:
        if not self._config.events:
            return []
        table = self._config.events
        rows = self._tables[table]
        recent = [
            Record(table, key, row)
            for key, row in rows.items()
            if date.fromisoformat(row["date"]) >= since
        ]
        return sorted(recent, key=lambda r: (r.fields["date"], r.key))

    def check(self) -> list[str]:
        """Entities whose data_key has no row: what `newsroom beat validate` reports."""
        problems = []
        for entity in self._entities.values():
            if entity.data_key is None:
                continue
            table = self._table_for(entity)
            kind = entity.id.split("/", 1)[0]
            if table not in self._tables:
                problems.append(f"{entity.id}: no table {table}.csv for kind '{kind}'")
            elif str(entity.data_key) not in self._tables[table]:
                problems.append(f"{entity.id}: data_key {entity.data_key} is not in {table}.csv")
        return problems

    def _table_for(self, entity: Entity) -> str:
        kind = entity.id.split("/", 1)[0]
        return (self._config.tables or {}).get(kind, kind)


def _read_table(path: Path, problems: list[str]) -> dict[str, Mapping[str, str]] | None:
    """Read one table. Packs may come from anyone, so malformed data is reported, not trusted."""
    size = path.stat().st_size
    if size > MAX_TABLE_BYTES:
        problems.append(f"{path.name}: {size} bytes is larger than {MAX_TABLE_BYTES}")
        return None
    try:
        text = path.read_bytes().decode("utf-8-sig")  # -sig: Excel writes a byte-order mark
    except UnicodeDecodeError:
        problems.append(f"{path.name}: not valid UTF-8")
        return None
    reader = csv.DictReader(io.StringIO(text, newline=""))
    header = reader.fieldnames or []
    if "id" not in header:
        problems.append(f"{path.name}: no id column")
        return None
    duplicates = sorted({c for c in header if header.count(c) > 1})
    if duplicates:
        problems.extend(f"{path.name}: duplicate column {c!r}" for c in duplicates)
        return None
    rows: dict[str, Mapping[str, str]] = {}
    try:
        for row in reader:
            where = f"{path.name}: line {reader.line_num}"
            if None in row:
                problems.append(f"{where}: more fields than the header")
            elif None in row.values():
                problems.append(f"{where}: fewer fields than the header")
            elif not _ID.match(row["id"]):
                problems.append(f"{where}: id {row['id']!r} must be non-empty with no spaces")
            elif row["id"] in rows:
                problems.append(
                    f"{path.name}: duplicate id {row['id']!r} on line {reader.line_num}"
                )
            else:
                rows[row["id"]] = MappingProxyType(dict(row))
    except csv.Error as exc:
        problems.append(f"{path.name}: {exc} (after line {reader.line_num})")
        return None
    return rows


def _check_dates(table: str, rows: Mapping[str, Mapping[str, str]], problems: list[str]) -> None:
    for key, row in rows.items():
        value = row.get("date", "")
        try:
            date.fromisoformat(value)
        except ValueError:
            problems.append(f"{table}.csv: id {key!r}: date {value!r} is not YYYY-MM-DD")
