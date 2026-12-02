# Generated from schemas/ by scripts/generate.py. Do not edit.
# ruff: noqa

from __future__ import annotations

from typing import Annotated
from pydantic import BaseModel, ConfigDict, Field


class ColumnSample(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    table: Annotated[str, Field(min_length=1)]
    """
    As the checker reads it: schema.table on Postgres
    """
    column: Annotated[str, Field(min_length=1)]
    values: list[str]
    """
    A few distinct values that aren't null, as text, each cut to a short length
    """
    more: bool | None = False
    """
    It has more distinct values than these: false tells a short list of codes from free text
    """
    min: str | None = None
    """
    Numbers and dates only
    """
    max: str | None = None
    failed: str | None = None
    """
    Why it couldn't be sampled, if it couldn't
    """


class DatabaseSamples(BaseModel):
    """
    Samples of a connection's usable columns (docs/memory.md Part 3, ADR 0069): a few distinct values, and min and max for numbers and dates, so the meaning of a column can be told. Taken only once the owner turns sampling on, and only from columns the usage policy leaves usable.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    fingerprint: str
    """
    The structure they were taken from
    """
    columns: list[ColumnSample]
