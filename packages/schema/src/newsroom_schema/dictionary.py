# Generated from schemas/ by scripts/generate.py. Do not edit.
# ruff: noqa

from __future__ import annotations

from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field


class Example(BaseModel):
    """
    An example claim and the one plain SELECT that checks it, approved by the owner
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    claim: Annotated[str, Field(max_length=500, min_length=1)]
    sql: Annotated[str, Field(max_length=4000, min_length=1)]
    tables: list[str]
    """
    The tables it reads, as the checker named them: a beat is given it only when it can see all of them
    """
    reads: list[str]
    """
    Every column it reads, table.column
    """
    flag: Annotated[str | None, Field(max_length=300)] = None
    """
    Why it no longer holds (a column it reads was removed, say): a flagged example is never given to write-sql
    """


class Suggested(BaseModel):
    """
    A redraft of a confirmed meaning, kept beside it for the owner to accept or dismiss: a confirmed meaning is never overwritten
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    meaning: str | None = None
    unit: str | None = None
    null_means: str | None = None
    description: str | None = None
    kind: Literal["records", "log", "state", "model_output"] | None = None


class ColumnMeaning(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    name: Annotated[str, Field(min_length=1)]
    meaning: Annotated[str | None, Field(max_length=500)] = None
    """
    Plain words: 'date of birth', 'date of the fighter's most recent bout'
    """
    unit: Annotated[str | None, Field(max_length=80)] = None
    """
    kg, USD, minutes, or a code list's name
    """
    null_means: Annotated[str | None, Field(max_length=200)] = None
    """
    What an empty value means: 'still active', 'not recorded'
    """
    state: Literal["inferred", "confirmed"]
    """
    inferred: drafted, or dropped back after a schema change (shown dotted); confirmed: the owner's. Only confirmed meanings back a published verdict.
    """
    flag: Annotated[str | None, Field(max_length=300)] = None
    """
    Why it's ambiguous, shown first for review: 'two date columns, not sure which is which'
    """
    suggested: Suggested | None = None


class TableMeaning(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    name: Annotated[str, Field(min_length=1)]
    """
    Its full name, as the catalog gives it: schema.table on Postgres
    """
    description: Annotated[str | None, Field(max_length=500)] = None
    kind: Literal["records", "log", "state", "model_output"] | None = None
    state: Literal["inferred", "confirmed"]
    """
    The description's and kind's
    """
    flag: Annotated[str | None, Field(max_length=300)] = None
    suggested: Suggested | None = None
    columns: list[ColumnMeaning]


class Dictionary(BaseModel):
    """
    A connection's data dictionary (docs/memory.md Part 3, ADR 0070): what each table and column means, drafted by the agent as inferred and confirmed by the owner. The database row is the working copy; connections/<name>/dictionary.yaml is its export. Meanings only: never a value from the database.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    connection: Annotated[str, Field(pattern="^[a-z][a-z0-9_]{0,39}$")]
    version: Annotated[int, Field(ge=0)]
    """
    Bumped on every save; a save from an older one is refused
    """
    tables: list[TableMeaning]
    examples: Annotated[list[Example] | None, Field(max_length=200)] = None
    """
    The owner's example claims with the SQL that checks each (ADR 0071, Vanna's third kind of context): each checked by the SQL checker before it's kept, and given to write-sql for a claim that shares its words
    """
