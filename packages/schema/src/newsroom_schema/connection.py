# Generated from schemas/ by scripts/generate.py. Do not edit.
# ruff: noqa

from __future__ import annotations

from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field


class Connection(BaseModel):
    """
    A database connection, made once for the whole newsroom and attached to beats (docs/memory.md Part 3, ADR 0068). Read-only by contract. Its password or connection URL is a secret, kept in the home's settings.env, never here.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    name: Annotated[str, Field(pattern="^[a-z][a-z0-9_]{0,39}$")]
    """
    How the newsroom names it: a-z, 0-9 and _, starting with a letter.
    """
    kind: Literal["sqlite", "postgres"]
    path: Annotated[str | None, Field(min_length=1)] = None
    """
    sqlite: the database file, an absolute path. Opened read-only; never created.
    """
    host: Annotated[str | None, Field(min_length=1)] = None
    """
    postgres
    """
    port: Annotated[int | None, Field(ge=1, le=65535)] = None
    """
    postgres; 5432 if unset
    """
    database: Annotated[str | None, Field(min_length=1)] = None
    """
    postgres
    """
    user: Annotated[str | None, Field(min_length=1)] = None
    """
    postgres: a read-only user, asked for and checked (Test)
    """
    sslmode: Literal["disable", "allow", "prefer", "require", "verify-ca", "verify-full"] | None = (
        None
    )
    """
    postgres: libpq's sslmode; prefer if unset
    """
    secret: Literal["password", "url"] | None = None
    """
    postgres: what settings.env holds for it: a password beside these fields, or the whole connection URL instead of them.
    """
    recheck: bool | None = None
    """
    Each night, re-run the database answers recent published stories rest on, and suggest a correction or follow-up for a person where one changed (ADR 0072). Off unless set (owner's decision, 2026-12-03).
    """
