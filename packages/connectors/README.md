# packages/connectors

Read-only adapters to the user's data. Fact sources (`get_entity`, `get_fact`, `search`, `recent_events`) and document sources (`list_changed`, `fetch`), plus the document ingestion pipeline (parse, chunk, tag, index).

Must not: write to the user's data. Connectors are read-only by contract.

So far: the `FactSource` interface (`newsroom_connectors.facts`) and the built-in CSV fact source (`newsroom_connectors.csv_source.CsvFactSource`, ADR 0005). Facts carry their row as `data:<table>/<key>`, the format story claims cite. Document sources and ingestion come later.

`open_fact_source(root, beat, entities)` opens whichever built-in source a pack's `data_connector` names; `check()` lists entities it can't resolve, which `newsroom beat validate` reports.

`newsroom_connectors.sql` is read-only SQL over the owner's own databases (`docs/memory.md` Part 3, ADR 0068). So far its checker: `check_query(sql, dialect)` accepts one read-only SELECT, checked on the whole parsed tree with sqlglot, and returns it with a row limit and the tables it reads; anything else is `UnsafeQuery` with every reason. Then the runners: `SqliteRunner` (read-only file, `query_only`, an authorizer that allows only reads and can enforce readable columns, a timeout) and `PostgresRunner` (a read-only transaction, statement timeout, standard strings, one prepared statement; `write_access()` for Test connection; needs the `postgres` extra). Each returns at most 200 rows with whether it was cut and a hash of what was read. `read_schema()` on either runner reads the structure only, never a value (`newsroom_connectors.sql.introspect`, ADR 0069), and `fingerprint` and `schema_changes` say whether and how it changed. `newsroom_connectors.sql.policy` turns the owner's usage policy (sampling, excluded tables, switched-off columns, names waiting for review) into what's usable; the checker (`readable=`) and the runners (`usable=`) enforce it, SQLite's authorizer too, and `PostgresRunner(structure=)` runs only while the structure is the one the policy came from. `newsroom_connectors.sql.sample.take_samples` reads a few values, and min and max, of usable columns only, each through the checker and the policy-bound runner.

A beat without a `data_connector` gets `EmptyFactSource`: it knows nothing, so stories rest on their sources alone.

For checking claims (ADR 0071): `newsroom_connectors.sql.context.schema_context` picks the few usable tables a claim's words match and writes them out, columns, meanings, samples and declared joins between usable tables only; plain code, no model. And the checker's rules for a database answer, whose values must come straight from the tables: `made_up` (only stored columns or COUNT, SUM, AVG, MIN or MAX of one; one plain SELECT; joins only along declared keys; each line one row's facts), `answer_labels` (each value named by its source column) and `answer_scope` (which rows it covers, for the judge).

`newsroom_connectors.dictionary` holds the data dictionary's rules (ADR 0070): the owner's meanings are confirmed and never overwritten by a draft, which only suggests; a schema change drops changed meanings back to inferred. Pure functions; storage and the exported `dictionary.yaml` are core's.
