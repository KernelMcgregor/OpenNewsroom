# Generated from schemas/ by scripts/generate.py. Do not edit.
# ruff: noqa

from __future__ import annotations

from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field


class Column(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    name: Annotated[str, Field(min_length=1)]
    type: str
    """
    As the database names it, e.g. INTEGER, text, timestamp with time zone
    """
    nullable: bool
    primary_key: bool
    generated: bool | None = False
    """
    Computed from other columns of its row (a generated column), so it can show them (ADR 0069)
    """
    comment: str | None = None


class ForeignKey(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    columns: Annotated[list[str], Field(min_length=1)]
    schema_: Annotated[str | None, Field(alias="schema")] = None
    table: str
    references: list[str]


class Table(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    schema_: Annotated[str | None, Field(alias="schema")] = None
    """
    Postgres: its schema; SQLite: none
    """
    name: Annotated[str, Field(min_length=1)]
    kind: Literal["table", "view"]
    rows: Annotated[int | None, Field(ge=0)] = None
    """
    How many rows; an estimate on Postgres; null if unknown
    """
    comment: str | None = None
    """
    The database's own comment on it, if any
    """
    reads: list[str] | None = None
    """
    A view: the tables it reads (schema.table where it has one), so excluding a table also hides the views over it; ["?"] if they can't be known; a Postgres table others inherit from: those tables, whose rows it reads too (ADR 0069). Null otherwise
    """
    columns: list[Column]
    foreign_keys: list[ForeignKey]


class DatabaseSchema(BaseModel):
    """
    What a database connection holds, read from its own catalog (docs/memory.md Part 3, ADR 0069): structure only, never a value. Row counts are counts, not data.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    tables: list[Table]
