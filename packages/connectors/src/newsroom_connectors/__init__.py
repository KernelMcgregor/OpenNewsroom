"""Read-only fact and document source adapters."""

from collections.abc import Iterable
from datetime import date
from pathlib import Path

from newsroom_connectors.csv_source import CsvFactSource
from newsroom_connectors.facts import Fact, FactSource, FactSourceError, Record
from newsroom_schema.beat import Beat
from newsroom_schema.entities import Entity

__all__ = ["EmptyFactSource", "Fact", "FactSource", "FactSourceError", "Record", "open_fact_source"]


def open_fact_source(root: Path, beat: Beat, entities: Iterable[Entity]) -> FactSource:
    """The built-in fact source a beat pack configures (ADR 0005). Raises FactSourceError."""
    config = beat.data_connector
    if config is None:  # a beat without verified data: claims rest on their sources alone
        return EmptyFactSource()
    # kind is "csv" today; new built-in kinds dispatch here.
    return CsvFactSource(root / config.dir, config, entities)


class EmptyFactSource:
    """The fact source of a beat with no data_connector: it knows nothing, so no claim can cite
    data, every claim must rest on its sources, and a single source makes at most a brief from
    an official account (ADR 0021)."""

    def get_entity(self, entity_id: str) -> Record | None:
        return None

    def get_fact(self, entity_id: str, field: str) -> Fact | None:
        return None

    def get_record(self, table: str, key: str) -> Record | None:
        return None

    def search(self, query: str, limit: int = 20) -> list[Record]:
        return []

    def recent_events(self, since: date) -> list[Record]:
        return []

    def tables(self) -> list[str]:
        return []

    def records(self, table: str) -> list[Record]:
        return []

    def check(self) -> list[str]:
        return []
