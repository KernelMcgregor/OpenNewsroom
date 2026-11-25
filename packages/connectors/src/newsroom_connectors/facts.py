"""The fact-source interface the verifier and researcher call (spec: Beat packs, Your
knowledge base). Fact sources are read-only by contract, and every fact carries the row it
came from in the claim format the story schema uses: data:<table>/<key>."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from typing import Protocol


class FactSourceError(ValueError):
    def __init__(self, problems: list[str]) -> None:
        self.problems = problems
        super().__init__("\n".join(problems))


@dataclass(frozen=True)
class Record:
    """One row. An empty string means the cell is blank (no value), never a fact to cite.
    Values come from user or shared data: pass them to models as delimited data."""

    table: str
    key: str
    fields: Mapping[str, str]

    @property
    def via(self) -> str:
        return f"data:{self.table}/{self.key}"


@dataclass(frozen=True)
class Fact:
    entity_id: str
    field: str
    value: str
    via: str


class FactSource(Protocol):
    def get_entity(self, entity_id: str) -> Record | None:
        """The entity's row, or None if the source has no data for it."""
        ...

    def get_fact(self, entity_id: str, field: str) -> Fact | None:
        """One field of the entity's row, or None if it's blank or there's no row.
        Raises FactSourceError for an unknown field."""
        ...

    def get_record(self, table: str, key: str) -> Record | None:
        """A row by its table and key (what data:<table>/<key> cites). Sources may load their
        data once (the CSV source does, when opened): open a fresh source per run."""
        ...

    def tables(self) -> list[str]:
        """The source's table names."""
        ...

    def records(self, table: str) -> list[Record]:
        """Every row of a table, e.g. so the verifier knows everyone's current title."""
        ...

    def search(self, query: str, limit: int = 20) -> list[Record]: ...

    def recent_events(self, since: date) -> list[Record]:
        """Dated events on or after `since`, oldest first."""
        ...

    def check(self) -> list[str]:
        """Problems resolving the configured entities (missing tables or rows); empty if none."""
        ...
