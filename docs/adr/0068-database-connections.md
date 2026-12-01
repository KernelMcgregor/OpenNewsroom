# 68. Database connections, read-only by contract

Date: 2026-12-01

## Status
Accepted. Step 2 of `docs/memory.md`'s build order. Built so far: the SQL checker. The read-only runners, the connection and its secrets with `newsroom connect`, the API and the Connections section on Settings come in later PRs that amend this ADR. Amends ADR 0005: connections are added to the engine and belong to the newsroom, not to a beat pack.

## Context
`docs/memory.md` (Part 3) connects the owner's own SQLite or Postgres database once for the whole newsroom, and lets agents read it with SQL to research and check claims. The owner's data must never be written to, and a model writes the queries, so "read-only" can't rest on a prompt.

## Decision: three locks, each enough on its own where it can be
1. **A read-only database user** (Postgres): the owner is asked for one, and shown the SQL to make it. This is the real boundary. `default_transaction_read_only` and `SET TRANSACTION READ ONLY` can be undone by the session itself ([Postgres docs](https://www.postgresql.org/docs/current/runtime-config-client.html#GUC-DEFAULT-TRANSACTION-READ-ONLY), [SET TRANSACTION](https://www.postgresql.org/docs/current/sql-set-transaction.html)), so they're the second lock, not the first.
2. **A read-only connection and transaction** (the runners, next PR). SQLite opens `file:…?mode=ro` with `uri=True`, the same as `SQLITE_OPEN_READONLY` ([SQLite URI parameters](https://www.sqlite.org/c3ref/open.html)), with `PRAGMA query_only`. Python's `Connection.set_authorizer` is told the table and column of every read, so a beat's allowed tables and columns can be enforced inside the engine (step 3), and `ATTACH` denied; `set_progress_handler` gives a timeout ([Python sqlite3](https://docs.python.org/3/library/sqlite3.html)). Postgres runs each query in `SET TRANSACTION READ ONLY` with `SET LOCAL statement_timeout`.
3. **The SQL checker** (`newsroom_connectors.sql.checker`, this PR): exactly one statement, a query (SELECT, a set operation, WITH … SELECT), checked on the whole parsed tree.

## The checker
- **Parsed, never pattern-matched.** [sqlglot](https://github.com/tobymao/sqlglot) (MIT, no dependencies of its own, 30.x) parses the query in the connection's dialect. The new runtime dependency is in `newsroom-connectors` only.
- **Every node is walked.** A write can hide inside a SELECT: sqlglot parses `WITH gone AS (DELETE … RETURNING *) SELECT …`, `SELECT … INTO new_table` and `SELECT … FOR UPDATE` all as a `Select`. So INSERT, UPDATE, DELETE, MERGE, DDL, SELECT INTO, locking clauses, SET, PRAGMA, ATTACH and DETACH, COPY, transactions, GRANT and `nextval` are refused wherever they appear.
- **Functions are allowed only by name.** sqlglot knows hundreds of functions from every dialect, including some that read files (`READ_CSV`, `READ_PARQUET`, which a Postgres extension such as pg_duckdb provides) and others with side effects, and a new release can learn more, so "sqlglot knows it" proves nothing. A function sqlglot knows runs only if its sqlglot type is on `SAFE_FUNCTIONS` (aggregates, windows, strings, numbers, dates, casts, and the operators sqlglot types as functions: AND, OR, regex matches, JSON reads); one it doesn't know, only if its plain name is one of the target database's built-ins (`BUILTINS`, below). Anything else is refused: `pg_sleep`, `pg_read_file`, `lo_export`, `dblink`, `set_config`, `pg_advisory_lock`, SQLite's `load_extension`, `readfile`, `writefile`, table functions such as `generate_series`. A function named with a schema (`evil.strftime()`, `pg_catalog.age()`) is refused whatever its name, since an owner's database can define its own. A test fails if a listed name isn't a sqlglot type.
- **And as each database names it.** Every function call, written out for the target database, must name one of that database's own built-ins (`BUILTINS`, per dialect). A name that isn't one can only reach a function the owner's database defines: `typeof()` is fine in SQLite and refused in Postgres, which has none. A quoted function name is refused, since it's matched exactly and could be anyone's. Casts to types the database defines (`CAST(x AS evil.kind)`, `x::my_enum`) and `OPERATOR(schema.op)` are refused for the same reason: they can run the database's own code.
- **A backslash in a Postgres string is refused.** A server running with `standard_conforming_strings = off` reads `'a\''; DELETE …'` as two statements where sqlglot sees one string. The runner also sets `standard_conforming_strings = on` and sends one statement through the extended protocol, which refuses more than one; this makes the checker safe on any server regardless.
- **What runs reads back as itself.** The written-out query is parsed again and must be the one same query, or it's refused.
- **sqlglot is pinned below its next major version** (`>=30.36,<31`): the checker's safety rests on how sqlglot types what it parses, so a new major version is an upgrade to review, with these tests, never a silent one.
- **A row limit, always.** At most 200 rows (`MAX_ROWS`); the checker asks for one more, so a runner can tell a full answer from a cut one. A smaller LIMIT, with its OFFSET, is kept; anything else (a larger number, `LIMIT ALL`, an expression or subquery, `FETCH FIRST`) is replaced by the cap; a set operation is wrapped so its own ORDER BY and LIMIT keep their meaning inside the cap. Until the runners land (next PR), nothing runs the checked SQL, so the three locks are live only from then.
- **What runs is what was checked.** The SQL is written out from the checked tree, in the dialect, without comments, never passed through as given.
- **It names every table a query reads, never fewer**, for the beat's allow-list in step 3: what sqlglot's scope analysis resolves, plus any table reference that isn't one of the query's own WITH names, so a WITH in one part of a query can't hide a real table of the same name read in another. Names are `catalog.schema.table` as written; unquoted names fold to lower case, as both databases fold them, and a quoted Postgres name keeps its case (`"Fighters"` isn't `fighters` there).
- **It can't be argued out of its limits.** The row cap asked for must be 1 to 200; a query nested past what the parser can walk is refused, not a crash.
- **Every problem at once**, in plain words, so the SQL writer's one retry (Part 4) has all of them.

## Left to the next steps
- The runners (next PR): Postgres sessions set `standard_conforming_strings = on`, `statement_timeout` and a read-only transaction, and send one statement on the extended protocol.
- The beat's allow-list (step 3) must refuse system catalogs (`sqlite_master`, `pg_catalog`, `information_schema`), which the checker lets through as reads, and resolve a bare table name to its schema rather than trust the session's `search_path`.

## Consequences
- The checker refuses some harmless SQL (an unknown but pure function). The list grows only with a test that the function only computes.
- The checker alone is never trusted: a query that passes it still runs on a read-only connection, in a read-only transaction, as a read-only user where the database has users.
- CSV fact sources stay as they are (ADR 0005); folding them into connections is issue #117.
