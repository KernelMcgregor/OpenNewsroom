"""Read-only fact and document source adapters."""

from collections.abc import Iterable
from pathlib import Path

from newsroom_connectors.csv_source import CsvFactSource
from newsroom_connectors.facts import Fact, FactSource, FactSourceError, Record
from newsroom_schema.beat import Beat
from newsroom_schema.entities import Entity

__all__ = ["Fact", "FactSource", "FactSourceError", "Record", "open_fact_source"]


def open_fact_source(root: Path, beat: Beat, entities: Iterable[Entity]) -> FactSource:
    """The built-in fact source a beat pack configures (ADR 0005). Raises FactSourceError."""
    config = beat.data_connector
    if config is None:
        raise FactSourceError(["beat.yaml: no data_connector configured"])
    # kind is "csv" today; new built-in kinds dispatch here.
    return CsvFactSource(root / config.dir, config, entities)
