"""Read-only runners (docs/memory.md, Part 3; ADR 0068): where a checked query meets the owner's
database.

Every query is checked again here (`check_query`), whatever the caller says it is: a read-only
transaction doesn't stop everything (Postgres allows `COPY … TO PROGRAM` in one), so the checker
is never optional. Under it, each database refuses to write on its own:

- SQLite opens the file `mode=ro` (it's never created), sets `PRAGMA query_only`, and installs an
  authorizer that allows only reads, never ATTACH, PRAGMA or a write, and that can enforce which
  tables and columns may be read. A progress handler stops a query past its time.
- Postgres runs each query in its own `READ ONLY` transaction with a `statement_timeout`,
  `standard_conforming_strings = on` and pg_catalog first on the search path, as one prepared
  statement, which Postgres runs alone and refuses more. The owner is asked for a read-only
  user too; `write_access` says when the login could write.

Rows come back capped at MAX_ROWS, with whether the answer was cut and a hash of what was read,
so a later re-run (the publish gate, step 5) can tell the data changed.
"""

import hashlib
import json
import re
import sqlite3
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

import sqlglot
from sqlglot import exp

from newsroom_connectors.sql.checker import MAX_ROWS, CheckedQuery, check_query, first_line
from newsroom_connectors.sql.introspect import fingerprint, read_postgres, read_sqlite
from newsroom_schema.database_schema import DatabaseSchema

Params = Sequence[Any] | Mapping[str, Any]
# What may be read under the owner's usage policy (ADR 0069): each table by name (schema.table on
# Postgres), with its columns. None reads anything (no policy: tests and catalog reads only).
Usable = Mapping[str, Sequence[str]]

DEFAULT_TIMEOUT = 10.0  # seconds
# The most one value may be (SQLite refuses to build a bigger one), and the most an answer may
# hold in all: an answer goes to a model, and this machine's memory is the owner's.
MAX_VALUE_BYTES = 1_000_000
MAX_ANSWER_BYTES = 5_000_000
MAX_TIMEOUT = 600.0


class QueryFailed(Exception):
    """The query didn't run, or was stopped. The message is plain words for the agent's one
    retry, never the connection's address or password."""


@dataclass(frozen=True)
class QueryResult:
    columns: tuple[str, ...]
    rows: tuple[tuple[Any, ...], ...]  # at most MAX_ROWS
    truncated: bool  # more rows matched than came back
    # sha256 of the columns and rows as read, in a fixed order (a query without ORDER BY may
    # return the same rows in another order). A cut answer's rows can differ between runs.
    rows_hash: str


class SqliteRunner:
    def __init__(
        self,
        path: Path,
        timeout_seconds: float = DEFAULT_TIMEOUT,
        usable: Usable | None = None,
    ) -> None:
        self._path = path
        self._timeout = _seconds(timeout_seconds)
        self._usable = usable

    def run(self, query: CheckedQuery, params: Params = ()) -> QueryResult:
        if query.dialect != "sqlite":
            raise QueryFailed(f"a {query.dialect} query can't run on a SQLite database")
        return self._execute(check_query(query.sql, "sqlite", readable=self._usable).sql, params)

    def _execute(self, sql: str, params: Params = ()) -> QueryResult:
        """Run SQL on the read-only connection, checked or not: the engine's own locks alone."""
        if not self._path.is_file():  # mode=ro never creates one; say so plainly
            raise QueryFailed(f"no database file at {self._path}")
        try:
            # The busy wait is the query's time limit too, not SQLite's default five seconds.
            db = sqlite3.connect(
                f"{self._path.resolve().as_uri()}?mode=ro", uri=True, timeout=self._timeout
            )
        except sqlite3.Error as exc:
            raise QueryFailed(f"can't open the database: {first_line(exc)}") from exc
        try:
            db.execute("PRAGMA query_only = ON")
            # No one value bigger than this, however it's built (printf can make 300 MB in a
            # second, before the time limit is next checked).
            db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, MAX_VALUE_BYTES)
            refused: list[str] = []
            db.set_authorizer(self._authorizer(refused))
            deadline = time.monotonic() + self._timeout
            stopped: list[bool] = []

            def past_time() -> int:  # stopped only by this, never misreported as a timeout
                if time.monotonic() > deadline:
                    stopped.append(True)
                    return 1
                return 0

            db.set_progress_handler(past_time, 1000)
            try:
                cursor = db.execute(sql, params)
                rows = _fetch(iter(cursor.fetchone, None))
            except sqlite3.Error as exc:
                if stopped:
                    raise QueryFailed(f"the query took longer than {self._timeout:g}s") from exc
                raise QueryFailed("; ".join(dict.fromkeys(refused)) or first_line(exc)) from exc
            columns = tuple(d[0] for d in cursor.description or ())
            return _result(columns, rows)
        finally:
            db.close()

    def read_schema(self) -> DatabaseSchema:
        """The file's structure, never a value (ADR 0069): our own catalog queries (PRAGMAs,
        which the checker refuses), on a read-only connection. The time limit covers waiting
        on a lock (the busy timeout) and SQL steps; a PRAGMA does no steps to interrupt, but
        reads only the schema, never a table's rows."""
        if not self._path.is_file():
            raise QueryFailed(f"no database file at {self._path}")
        try:
            db = sqlite3.connect(
                f"{self._path.resolve().as_uri()}?mode=ro", uri=True, timeout=self._timeout
            )
        except sqlite3.Error as exc:
            raise QueryFailed(f"can't open the database: {first_line(exc)}") from exc
        try:
            db.execute("PRAGMA query_only = ON")
            deadline = time.monotonic() + self._timeout
            db.set_progress_handler(lambda: 1 if time.monotonic() > deadline else 0, 1000)
            return read_sqlite(db)
        except sqlite3.Error as exc:
            raise QueryFailed(f"can't read its structure: {first_line(exc)}") from exc
        finally:
            db.close()

    def _authorizer(self, refused: list[str]) -> Callable[..., int]:
        allowed = (
            None
            if self._usable is None
            else {t.lower(): {c.lower() for c in cs} for t, cs in self._usable.items()}
        )

        def readable(table: str, column: str) -> bool:
            """The table may be read, and the column if one is named ("" when a query touches
            a table without reading a column, as `SELECT count(*)` does)."""
            if allowed is None:
                return True
            columns = allowed.get(table.lower())
            return columns is not None and (not column or column.lower() in columns)

        def authorize(action: int, arg1: str | None, arg2: str | None, *_: object) -> int:
            if action == sqlite3.SQLITE_READ:
                table, column = arg1 or "", arg2 or ""
                if not readable(table, column):
                    what = f"{table}.{column}" if column else table
                    refused.append(f"{what} can't be read under the connection's usage policy")
                    return sqlite3.SQLITE_DENY
                return sqlite3.SQLITE_OK
            if action in (sqlite3.SQLITE_SELECT, sqlite3.SQLITE_FUNCTION, sqlite3.SQLITE_RECURSIVE):
                return sqlite3.SQLITE_OK
            refused.append("only reads can run")  # a write, ATTACH, PRAGMA, a schema change
            return sqlite3.SQLITE_DENY

        return authorize


class PostgresRunner:
    def __init__(
        self,
        url: str,
        timeout_seconds: float = DEFAULT_TIMEOUT,
        usable: Usable | None = None,
        structure: str | None = None,
    ) -> None:
        """`usable` comes from a read of the structure whose fingerprint is `structure`: a query
        runs only while the structure is still that one."""
        self._url = url
        self._timeout = _seconds(timeout_seconds)
        self._usable = usable
        self._structure = structure

    def run(self, query: CheckedQuery, params: Params = ()) -> QueryResult:
        if query.dialect != "postgres":
            raise QueryFailed(f"a {query.dialect} query can't run on a Postgres database")
        sql = check_query(query.sql, "postgres", readable=self._usable).sql
        return self._execute(_for_psycopg(sql) if params else sql, params, self._structure)

    def _execute(self, sql: str, params: Params = (), structure: str | None = None) -> QueryResult:
        """Run SQL in a read-only transaction, checked or not: the database's own locks alone."""
        psycopg = _psycopg()
        try:
            with self._connect(psycopg) as db, db.transaction(), db.cursor() as cursor:
                # The transaction's own settings, set before the query and gone after it.
                cursor.execute("SET TRANSACTION READ ONLY")
                cursor.execute(
                    f"SET LOCAL statement_timeout = {max(1, round(self._timeout * 1000))}"
                )
                cursor.execute("SET LOCAL standard_conforming_strings = on")
                # Built-in functions first, whatever the role's search path puts ahead of them;
                # temporary objects last, never first.
                cursor.execute("SELECT set_config('search_path', "
                               "'pg_catalog, ' || current_setting('search_path') || ', pg_temp', "
                               "true)")  # fmt: skip
                # Postgres has no authorizer: a view redefined since the structure was read
                # could read what the policy hides, so the structure must still be that one.
                if structure is not None and fingerprint(read_postgres(cursor)) != structure:
                    raise QueryFailed(
                        "its structure changed since it was last read: run "
                        "`newsroom connect check` and review what changed"
                    )
                # One statement on the extended protocol, which Postgres runs alone and refuses a
                # second; streamed a row at a time, so a big answer is never held whole.
                rows = _fetch(cursor.stream(sql, params or None))
                columns = tuple(c.name for c in cursor.description or ())
        except psycopg.errors.QueryCanceled as exc:
            raise QueryFailed(f"the query took longer than {self._timeout:g}s") from exc
        except psycopg.Error as exc:
            raise QueryFailed(self._plain(exc)) from exc
        return _result(columns, rows)

    def read_schema(self) -> DatabaseSchema:
        """What this login can see, never a value (ADR 0069), in a read-only transaction."""
        psycopg = _psycopg()
        try:
            with self._connect(psycopg) as db, db.transaction(), db.cursor() as cursor:
                cursor.execute("SET TRANSACTION READ ONLY")
                cursor.execute(
                    f"SET LOCAL statement_timeout = {max(1, round(self._timeout * 1000))}"
                )
                return read_postgres(cursor)
        except psycopg.errors.QueryCanceled as exc:
            raise QueryFailed(f"reading its structure took longer than {self._timeout:g}s") from exc
        except psycopg.Error as exc:
            raise QueryFailed(self._plain(exc)) from exc

    def write_access(self) -> list[str]:
        """Why this login could write, if it could: for Test connection to tell the owner.
        [] when it can only read. Counts what the login gets through its roles and PUBLIC too,
        not only its own grants. A read-only user is the real boundary (ADR 0068)."""
        psycopg = _psycopg()
        try:
            with self._connect(psycopg) as db:
                row = db.execute(_WRITE_ACCESS).fetchone()
        except psycopg.Error as exc:
            raise QueryFailed(self._plain(exc)) from exc
        superuser, creates, writable, sequences, schemas, server = (
            row if row else (False, False, 0, 0, 0, 0)
        )
        problems = []
        if superuser:
            problems.append("the user is a superuser")
        elif creates:
            problems.append("the user can create roles or databases")
        if writable:
            problems.append(f"the user can change {_count(writable, 'table')} (owns them, or "
                            "may insert, update, delete, truncate or add triggers)")  # fmt: skip
        if sequences:
            problems.append(f"the user can move {_count(sequences, 'sequence')}")
        if schemas:
            problems.append("the user can create tables or schemas (on Postgres 14 and older, "
                            "every user can create in public unless that's revoked)")  # fmt: skip
        if server:
            problems.append("the user may write files or run programs on the server")
        return problems

    def _connect(self, psycopg: Any) -> Any:
        try:
            # A dropped network can't hang a query past its time: keepalives notice it.
            return psycopg.connect(self._url, connect_timeout=max(2, min(10, round(self._timeout))),
                                   keepalives=1, keepalives_idle=10, keepalives_interval=5,
                                   keepalives_count=2)  # fmt: skip
        except psycopg.Error as exc:
            raise QueryFailed(self._plain(exc)) from exc

    def _plain(self, exc: Exception) -> str:
        """The database's own message, first line only, with the address and any password
        taken out: a mistyped address comes back in libpq's errors whole."""
        text = first_line(exc)
        secrets = [self._url]
        try:
            if password := urlsplit(self._url).password:
                secrets += [password, unquote(password)]  # as written, and as libpq reads it
        except ValueError:
            pass
        for secret in sorted(filter(None, secrets), key=len, reverse=True):
            text = text.replace(secret, "••••")
        return re.sub(r"(password\s*=\s*)('(?:[^'\\]|\\.)*'|\S+)", r"\1••••", text,
                      flags=re.IGNORECASE)  # fmt: skip


# Any write a login could make, through its roles and PUBLIC, not only grants in its own name.
_WRITE_ACCESS = """
SELECT r.rolsuper,
       r.rolcreaterole OR r.rolcreatedb,
       (SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE c.relkind IN ('r', 'p', 'v', 'm', 'f')
          AND n.nspname NOT IN ('pg_catalog', 'information_schema')
          AND n.nspname NOT LIKE 'pg\\_toast%'
          AND (pg_has_role(c.relowner, 'USAGE')
               OR has_table_privilege(c.oid, 'INSERT, UPDATE, DELETE, TRUNCATE, TRIGGER')
               OR has_any_column_privilege(c.oid, 'INSERT, UPDATE'))),
       (SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE c.relkind = 'S' AND n.nspname NOT IN ('pg_catalog', 'information_schema')
          AND (pg_has_role(c.relowner, 'USAGE') OR has_sequence_privilege(c.oid, 'UPDATE'))),
       (SELECT count(*) FROM pg_namespace n
        WHERE n.nspname NOT IN ('pg_catalog', 'information_schema')
          AND n.nspname NOT LIKE 'pg\\_toast%' AND n.nspname NOT LIKE 'pg\\_temp%'
          AND has_schema_privilege(n.oid, 'CREATE'))
       + CASE WHEN has_database_privilege(current_database(), 'CREATE') THEN 1 ELSE 0 END,
       (SELECT count(*) FROM pg_roles g
        WHERE g.rolname IN ('pg_write_all_data', 'pg_write_server_files',
                            'pg_execute_server_program')
          AND pg_has_role(current_user, g.oid, 'MEMBER'))
FROM pg_roles r WHERE r.rolname = current_user
"""


def postgres_conninfo(
    host: str,
    database: str,
    user: str,
    password: str | None = None,
    port: int | None = None,
    sslmode: str | None = None,
) -> str:
    """A libpq connection string from a connection's fields, each value quoted, so a password
    with spaces or quotes can't add settings of its own."""
    fields = {"host": host, "port": port, "dbname": database, "user": user,
              "password": password, "sslmode": sslmode}  # fmt: skip
    return " ".join(f"{k}={_quoted(v)}" for k, v in fields.items() if v not in (None, ""))


def _quoted(value: object) -> str:
    text = str(value).replace("\\", "\\\\").replace("'", "\\'")
    return f"'{text}'"


def _for_psycopg(sql: str) -> str:
    """With parameters bound, psycopg reads every % as a placeholder's start: every other one
    (a modulo, a LIKE pattern) is doubled so it stays itself. The placeholders are set aside
    first, as markers no query contains, and put back after."""
    tree = sqlglot.parse_one(sql, read="postgres")
    marker = "newsroom_placeholder_"
    while marker in sql:
        marker += "_"
    kept = []
    for n, node in enumerate(list(tree.find_all(exp.Placeholder))):
        kept.append(node.sql(dialect="postgres"))
        node.replace(exp.var(f"{marker}{n}"))
    text = tree.sql(dialect="postgres", comments=False).replace("%", "%%")
    for n, placeholder in reversed(list(enumerate(kept))):  # 10 before 1
        text = text.replace(f"{marker}{n}", placeholder)
    return text


def _count(n: int, noun: str) -> str:
    return f"1 {noun}" if n == 1 else f"{n} {noun}s"


def _psycopg() -> Any:
    try:
        import psycopg
    except ImportError as exc:
        raise QueryFailed("Postgres needs psycopg: install newsroom-connectors[postgres]") from exc
    return psycopg


def _seconds(timeout: float) -> float:
    if not 0 < timeout <= MAX_TIMEOUT:
        raise ValueError(f"timeout_seconds: more than 0 and at most {MAX_TIMEOUT:g}, not {timeout}")
    return timeout


def _fetch(rows: Iterator[Sequence[Any]]) -> list[tuple[Any, ...]]:
    """Up to MAX_ROWS + 1 rows, counted as they come: an answer past MAX_ANSWER_BYTES is
    refused before the rest is kept. The rest of a stream is read through and dropped, so the
    connection ends clean."""
    kept: list[tuple[Any, ...]] = []
    size = 0
    for row in rows:
        size += sum(len(repr(v)) for v in row)
        if size <= MAX_ANSWER_BYTES and len(kept) <= MAX_ROWS:
            kept.append(tuple(row))
    if size > MAX_ANSWER_BYTES:
        raise QueryFailed(f"the answer is bigger than {MAX_ANSWER_BYTES // 1_000_000} MB: "
                          "ask for fewer rows or smaller values")  # fmt: skip
    return kept


def _result(columns: tuple[str, ...], fetched: Sequence[Sequence[Any]]) -> QueryResult:
    rows = tuple(tuple(r) for r in fetched[:MAX_ROWS])
    # Each value with its type, so the number 1 and the text "1" never hash the same.
    ordered = sorted(json.dumps([[type(v).__name__, repr(v)] for v in r]) for r in rows)
    text = json.dumps([list(columns), ordered])
    return QueryResult(
        columns=columns,
        rows=rows,
        truncated=len(fetched) > MAX_ROWS,
        rows_hash=hashlib.sha256(text.encode()).hexdigest(),
    )
