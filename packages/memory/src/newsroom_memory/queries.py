"""The log of database query runs (ADR 0071): every run of a query a story may cite, with the
rows it got. A story keeps only an answer's id, SQL and hash; the rows, the owner's data, are
kept here, never in a story file or anything published."""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Engine, select

from newsroom_memory.tables import query_runs


@dataclass(frozen=True)
class QueryRun:
    query: str  # q_<16 hex>
    beat: str
    connection: str
    sql: str
    params: tuple[Any, ...]
    ran: datetime
    rows_hash: str
    structure: str
    columns: tuple[str, ...]
    rows: tuple[tuple[Any, ...], ...]
    truncated: bool
    reads: tuple[str, ...]


class QueryLog:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def add(self, run: QueryRun) -> None:
        with self._engine.begin() as conn:
            conn.execute(
                query_runs.insert().values(
                    query=run.query,
                    beat=run.beat,
                    connection=run.connection,
                    sql=run.sql,
                    params=list(run.params),
                    ran=run.ran.astimezone(UTC),
                    rows_hash=run.rows_hash,
                    structure=run.structure,
                    columns=list(run.columns),
                    rows=[list(r) for r in run.rows],
                    truncated=run.truncated,
                    reads=list(run.reads),
                )
            )

    def last_hash(self, query: str) -> str | None:
        """The rows hash of a query's newest logged run, if it has one."""
        q = (select(query_runs.c.rows_hash).where(query_runs.c.query == query)
             .order_by(query_runs.c.ran.desc(), query_runs.c.id.desc()).limit(1))  # fmt: skip
        with self._engine.connect() as conn:
            return conn.execute(q).scalar()

    def runs(self, query: str) -> list[QueryRun]:
        """Every run of a query, oldest first."""
        q = (select(query_runs).where(query_runs.c.query == query)
             .order_by(query_runs.c.ran, query_runs.c.id))  # fmt: skip
        with self._engine.connect() as conn:
            rows = conn.execute(q).all()
        return [
            QueryRun(
                r.query,
                r.beat,
                r.connection,
                r.sql,
                tuple(r.params),
                r.ran if r.ran.tzinfo else r.ran.replace(tzinfo=UTC),
                r.rows_hash,
                r.structure,
                tuple(r.columns),
                tuple(tuple(x) for x in r.rows),
                bool(r.truncated),
                tuple(r.reads),
            )
            for r in rows
        ]
