# Newsroom Memory, Knowledge Base and Data Connections: Spec

Agreed 2026-12-01. Status: milestone 1 (build steps 1 to 5) is built (CSV stays a beat-level fact source, not a connection kind: #117); milestone 2 (steps 6 to 12) is in progress (`docs/build-plan.md`, epic #178). Companion to `docs/spec.md` (Newsroom memory, Your knowledge base, Verification) and `docs/beat-settings.md`.

## Summary

Open Newsroom's pitch is "a newsroom that remembers and fact-checks itself." The fact-checking half is built. The remembering half is mostly a list of past headlines matched by entity. This spec covers four connected pieces:

1. **Research memory.** Everything the newsroom learns is kept and searchable, not just published stories: research notes, outlines, perspective questions, cited evidence and verified claims. This matters most when auto-write is off, because then research is the only thing produced.
2. **Recall.** One search service every agent uses: entity filter, keyword search and meaning search, merged without a model call, with dates and trust on every result.
3. **Database connections.** Connect a SQLite or Postgres database once for the whole newsroom, let the agent read its schema and write what each column means, let the owner correct that, and use it with read-only SQL both as a research source the story is written from and to check claims.
4. **Settings pages.** A newsroom Settings page that lists every connection, and a new per-beat settings page that holds everything chosen in Add a beat, editable later.

The running example is an MMA beat: in 2025 the researcher found a single-source post where Fighter A trash-talked Fighter B. Nothing was written. In 2027 A and B are booked to fight. Recall should surface that 2025 post, clearly labelled as one source, as of its date.

## Goals and non-goals

**Goals**

- Nothing the newsroom researched is lost, even if no story was written.
- Every remembered item carries when it was true, where it came from and how well sourced it was.
- One memory for the whole newsroom, shared by all beats, without one beat's low-trust material quietly counting as evidence in another.
- Claims about numbers, records and dates are checked against the owner's own database with read-only SQL, using column meanings the owner has confirmed.
- Schema changes and data changes are detected, never silently trusted.
- Every setting chosen when making a beat can be seen and changed later.

**Non-goals (for this spec)**

- Blob storage, data lakes, warehouses, CSV or Parquet files as fact sources. Only SQLite and Postgres for now; MySQL is a likely next step.
- A full knowledge graph (KAG, GraphRAG). Entity links and dated facts give most of the value; a graph can come later.
- Writing to the owner's database. Connections are read-only by contract.
- Fine-tuning any model.

## What exists today

As of 2026-12-01, before milestone 1. Since then, database connections, schema descriptions and the beat settings page have been built (ADRs 0067 to 0071).

- **Entity recall:** the pipeline's coverage lookup pulls our stories by entity, newest first, ten at most, with no time window yet.
- **Dedupe:** a candidate whose items are all cited by an existing story is skipped. Threads are assigned in code (ADR 0013).
- **Writer context:** only the headline and date of past stories, not what they said.
- **Consistency judge:** sees up to 40 past claims (ADR 0018).
- **Research notes, outlines and perspective questions** are stored per story (ADRs 0041, 0042, 0061), but nothing searches them later.
- **Evidence store:** every fetched page and post, once per URL, whole text up to 100k characters.
- **Fact source:** a read-only CSV connector configured in the beat pack (ADR 0005).
- **Not built (when this was written):** embeddings, keyword index, chunking, document sources, database connectors, schema descriptions, a beat settings page. Since built: the keyword index and Recall (ADR 0075), the vector store with chunking (ADR 0076), database connections and their meanings (ADRs 0068 to 0071), beat settings (ADR 0067).

## Research basis

| Work | What it is | What we take |
| --- | --- | --- |
| [RaPID](https://github.com/USTC-StarTeam/RaPID) (ACL 2025) | Long-form writing with retrieval in three stages: retrieval-backed outline, attribute-constrained search, plan-guided writing | We have the outline and the writing. We add the middle: search driven by what each outline point still needs, including our own memory. Reimplement, check the licence before reading code closely. |
| [ClaimDB](https://arxiv.org/abs/2601.14698) (ACL 2026) | A benchmark for checking claims against large databases. Agents get one tool, run SQL. Labels: entailed, contradicted, not enough info | It's a test, not a tool. Take its setup (SQL as the only way to read data, three labels, abstaining is allowed) and build our own ClaimDB-style eval on the example beat. Its finding that over half of 30 models scored under 55% with a bare SQL tool is why we add column meanings and allow "not enough info". |
| [WrenAI](https://github.com/Canner/WrenAI) | Text-to-SQL with a semantic layer: business meanings defined once, in version control | The idea of a semantic layer: our editable column meanings, kept as a file. Not a dependency (part of it is AGPL). |
| [Vanna](https://github.com/vanna-ai/vanna) | Text-to-SQL that retrieves schema snippets, docs and example question-to-SQL pairs at query time | Retrieve only the relevant tables and a few approved example queries per claim. Its known failure, writing SQL against a stale schema, is why we detect schema changes. |
| [Graphiti](https://github.com/getzep/graphiti) (Zep, Apache 2.0) | Memory where every fact has a validity window; new facts invalidate old ones without deleting them; every fact traces to its source | Valid-from and valid-until on claims in our existing claim ledger, and provenance. Not the graph database itself. |
| [Alignment bottleneck in claim decomposition](https://arxiv.org/abs/2602.10380) (IJCAI 2026) | Splitting claims helps only when each sub-claim gets its own matching evidence | Route each extracted claim to the one source type that can answer it. |
| [Uncertainty-aware fact-checking](https://arxiv.org/abs/2604.11036) | Check against local evidence first; search further only when uncertainty is high | Local first (database, memory), then wider search only when the verdict is unsure. |

## What to take, exactly (instructions for the builder)

Read this section before writing any code for this spec. For each source it says what to read, what to take, what to adapt, what to ignore, the licence, and where the result lands. If something here conflicts with your own idea of a better design, stop and raise it with the owner in the PR description; don't silently substitute. Licences were checked on 2026-12-01; re-check before copying any code.

### Ground rules

- **No new runtime dependency** on any project below. We take ideas, prompts and small code where the licence allows, into our own tested modules, the way ADR 0060 ported STORM.
- **Copied code** (MIT or Apache 2.0 only) keeps its notice in the file header and gets a line in `NOTICE`, as ADR 0048 and 0060 do.
- **Unknown or AGPL licence:** read the paper and docs only. Don't open the code while writing ours.
- **Every borrowed behaviour gets an eval case** that proves it works here, not just there.

### RaPID (the research step between outline and writing)

- **Read:** the paper ([arXiv 2503.00751](https://arxiv.org/abs/2503.00751)), sections on the three modules, especially attribute-constrained search. Read the repo's README and `example.py` flags only ([USTC-StarTeam/RaPID](https://github.com/USTC-StarTeam/RaPID)).
- **Licence:** none found in the repo as of 2026-12-01. **Do not copy or closely read its code.** Reimplement from the paper.
- **Note:** its command-line flags (`--do-research`, `--do-generate-outline`, `--do-generate-article`, `--do-polish-article`) mirror STORM's example script, so it likely builds on the STORM codebase we already ported in ADR 0060. Reuse our port's structure, not theirs.
- **Take:** (1) each outline section carries the *attributes* it needs filled (for us: entity, field, time range, kind of fact); (2) search is driven by those unfilled attributes, not by the topic as a whole; (3) the outline is revised after search, and the article is written section by section from the plan.
- **Adapt:** RaPID searches the web for a Wikipedia-style article. Our attributes are routed first to the database (SQL) and memory (recall), and only unanswered ones to web or X search (Part 2, Research from your data). One round, not iterative, to bound cost; a second round only at research depth Deep.
- **Ignore:** its outline corpus of example Wikipedia outlines (our story-type templates already do that job, ADR 0024), its topology generation step, and its polish step (our editor pass and humanize cover it).
- **Lands in:** `newsroom_agents.outline` (outline gains `needs[]` per point), a new `newsroom_agents.gaps` module that turns needs into routed queries, `prompts/outline/`, with `evals/research-gaps/`. (Milestone 1 asks the database only, and writes each need's SQL with `prompts/write-sql/` rather than a separate `research-gaps` prompt; ADR 0071.)

### Vanna (how to write SQL from a schema)

- **Read:** the docs on training data and the `VannaBase` class ([docs](https://ask.vanna.ai/docs/vanna/base/base.html)). Focus on `get_related_ddl`, `get_related_documentation`, `get_similar_question_sql` and `get_sql_prompt`.
- **Licence:** MIT. Small pieces (prompt wording, the shape of the retrieval) may be copied with notice.
- **Take:** its three kinds of context, retrieved per question rather than sending the whole schema: (1) table definitions, (2) plain-language documentation of tables and columns, (3) approved example question-to-SQL pairs. For us: (1) the introspected schema of only the tables the beat can see, (2) the confirmed column meanings from the dictionary, (3) the owner's example claims with their SQL.
- **Adapt:** Vanna retrieves by embeddings. We retrieve by entity names, column-meaning keyword search and table names first (works offline and with no embedding model), and add embeddings only when configured. Cap at the 5 most relevant tables and 3 examples per claim.
- **Ignore:** its training workflow and vector store classes, its Plotly charts, its follow-up question generation, its web UI and the 2.0 agent framework. Also its weakness: it trusts stored DDL. We always build context from the live schema snapshot and refuse when the fingerprint has changed (Part 3).
- **Lands in:** `newsroom_connectors.sql` (context builder and query runner), `prompts/write-sql/`, `evals/db-claims/`.

### WrenAI (the semantic layer: column meanings as a file)

- **Read:** the MDL concept docs ([What is MDL](https://docs.getwren.ai/oss/concepts/what_is_mdl)) and the model and relationship guides. Read docs only.
- **Licence:** mixed Apache 2.0 and AGPL 3.0. **Ideas only, no code.**
- **Take:** the shape of the semantic layer: *models* (tables, each with a description), *columns* (type, description, primary key, calculated fields), *relationships* (join paths between tables, with their meaning), kept as a versioned file the owner reviews.
- **Adapt:** our `dictionary.yaml` per connection has, per table: description, kind (records, log, changing state, model output), and per column: meaning, type, unit, null meaning, state (inferred or confirmed), plus relationships with join keys. YAML, not JSON, to match beat packs. Drafted by the agent, not written by hand.
- **Ignore:** metrics definitions, the Rust engine that compiles MDL to SQL, dashboards and charts, its 22 data source connectors.
- **Lands in:** `packages/schema` (`dictionary.schema.json`), `newsroom_connectors.dictionary`, `prompts/describe-schema/`.

### Graphiti (dated facts)

- **Read:** the bi-temporal model docs ([temporal model](https://mintlify.wiki/getzep/graphiti/concepts/temporal-model)) and `graphiti_core/utils/maintenance/edge_operations.py` around edge resolution and invalidation ([repo](https://github.com/getzep/graphiti)). Also read issues #1728 and #2012.
- **Licence:** Apache 2.0. Small pieces may be copied with notice, but expect to write ours, since we store claims in SQL, not a graph.
- **Take:** four timestamps on every fact: `valid_at` and `invalid_at` (when it was true in the world) and `created_at` and `expired_at` (when we recorded and retired it). On a contradiction, the old fact gets `invalid_at` = the new fact's `valid_at` and `expired_at` = now; nothing is deleted. A fact that arrives late (older than the current one) is stored already invalidated. Every fact keeps a link to the evidence that produced it.
- **Adapt:** Graphiti asks a model whether any edge in the graph contradicts the new one. Issue #1728 reports this searching the whole graph so unrelated facts retire each other. **Our rule is narrower and in code:** a new fact can only supersede facts with the same entity and the same attribute key (for example `bout:A-vs-B/date`), and only for claims of kind *fact*. Attributed statements and opinions never supersede anything. A model is only asked when the key matches but the values differ in a way code can't compare.
- **Ignore:** the graph database (Neo4j, FalkorDB), community detection, learned ontologies, its search API.
- **Lands in:** `newsroom_memory.tables` (claims gain the four timestamps, `attribute_key`, `kind`, `superseded_by`, `retracted`), a migration, `newsroom_memory.claims` for supersession logic, `evals/supersession/`.

### ClaimDB (how to test database checks)

- **Read:** the paper ([arXiv 2601.14698](https://arxiv.org/abs/2601.14698)): setup, labels, error analysis.
- **Licence of the dataset:** not checked. Don't vendor it; build our own cases.
- **Take:** (1) the agent reads data only by running SQL; (2) three labels, *entailed*, *contradicted*, *not enough info*, mapped to our *supported*, *contradicted*, *not enough info*; (3) score abstention separately, since models that never abstain look accurate until they're wrong.
- **Adapt:** our claims are simple lookups and small aggregates on the example beat's data, not millions of rows. Run each case twice: meanings inferred, then confirmed, to measure what the dictionary is worth.
- **Ignore:** its scale and its 30-model leaderboard.
- **Lands in:** `evals/db-claims/` with a fixture SQLite database under `beats/examples/city-hall/data/`.

### The two fact-checking papers (when to query)

- **Read:** [The Alignment Bottleneck in Decomposition-Based Claim Verification](https://arxiv.org/abs/2602.10380) and [Uncertainty-Aware Web-Conditioned Scientific Fact-Checking](https://arxiv.org/abs/2604.11036), abstract, method and results.
- **Take:** (1) splitting a story into claims only helps if each claim gets evidence aimed at it, so route every claim to one source type (Part 4 table); (2) check local sources first, and search wider only when the verdict is *not enough info* or low confidence.
- **Lands in:** the router in `newsroom_agents.verifier` and the same router reused by `newsroom_agents.gaps`.

### Read before starting, in this order

1. This spec, all of it.
2. `docs/spec.md`: Newsroom memory, Your knowledge base, Verification.
3. `docs/beat-settings.md` and `docs/beat-probe.md` (for the settings page and the inferred and confirmed pattern).
4. ADRs 0005 (fact source), 0013 (threads), 0016 to 0018 (verifier v2), 0037 (settings), 0041 and 0042 (notes and outline), 0050 (opinions), 0060 to 0062 (STORM port).
5. The sources above, in the order listed.

### Research on your own before each part

- **Connections:** how to make a Postgres connection read-only (a read-only role, `default_transaction_read_only`, `SET TRANSACTION READ ONLY`) and SQLite (`mode=ro` URI, `PRAGMA query_only`). Pick a SQL parser for the single-SELECT check (for example `sqlglot`, MIT) and confirm its licence.
- **Introspection:** Postgres `information_schema` and `pg_catalog` queries for columns, keys and comments; SQLite `PRAGMA table_info` and `foreign_key_list`.
- **Keyword search:** SQLite FTS5 and Postgres `tsvector`, and how to keep one interface over both.
- **Merging results:** reciprocal rank fusion (Cormack et al., 2009).
- **Vectors:** current sqlite-vec and pgvector releases and their Python bindings.

Write what you found into the ADR for that step, with links.

## Part 1: Research memory

### What gets kept

Keep the newsroom's own work forever. It's small text and it's the most valuable thing we have.

| Kept | Embedded | Why |
| --- | --- | --- |
| Stories with copy (all statuses except rejected ones, the discarded drafts; ADR 0075) | yes | Coverage, dedupe, follow-ups |
| Research notes, outlines, perspective questions | yes | Research memory, even with auto-write off |
| Evidence a story or note cited | yes, in chunks | The 2025 single-source post lives here |
| Verified claims, with verdict and support | keyword only | Consistency, "as we reported", change detection |
| Owner documents (later) | yes, in chunks | Knowledge base |
| Every other fetched item | text kept, not embedded | Cheap to store, searchable by keyword, embedded on demand if it's ever cited |

The rule for scale: **keep everything, embed what was used.** Text is cheap. Embeddings are the cost. An item that was fetched but never used stays findable by keyword and entity, so the 2025 "nothing burger" is never thrown away. An optional retention setting can trim raw scraped X posts that were never cited after N months, off by default.

### Every item carries a label

- **As of:** when it was said or true (event time), plus when we stored it.
- **Source and trust:** which account or outlet, and its trust level at the time.
- **Sourcing strength:** how many independent sources backed it when stored ("one source").
- **Kind:** fact, attributed statement ("A said B"), or opinion.
- **Beat of origin.**

### Dated facts, not overwritten facts (from Graphiti)

Claims in the claim ledger gain `valid_from`, `valid_until` and `superseded_by` (built as a separate facts ledger, ADR 0074: `claims` rows are rewritten each time a story is saved, so dated facts are kept apart, recorded when a story goes out). When a new verified fact replaces an old one (the fight moved from March 5 to March 12), the old claim is closed, not deleted. Recall shows the current version by default and the history on request.

Which claim is about what is a small labelling step once a story is verified (passed, or blocked, for an approval over the block): each claim's kind, the entity it's about, the attribute it states and its value in its own words, each held by code (ADR 0074).

Only **facts about the world** can be superseded. Attributed statements and opinions never invalidate each other. Two fan accounts trashing each other's fighter are two true records of what each said, stored as "this account said this, on this date." This builds on ADR 0050, which already separates opinions from facts.

### Corrections in memory from day one

A claim can be marked retracted. Retracted and superseded claims are never shown to the writer or the consistency judge as current, so a mistake we published doesn't keep spreading, and a correct new claim isn't flagged for contradicting an old error. Rejected and blocked stories are never offered as stories to follow (already true in the desk; this makes it true everywhere).

### Change detection

When new evidence names an entity, compare it with the newest verified claims on that entity. A difference (a date moved, a figure changed) is a strong follow-up lead and is shown to the desk as one.

### Open questions as leads

Perspective questions the sources didn't answer (ADR 0062), and outline needs nothing answered, are kept as open questions on the entities they concern (ADR 0079). New evidence that answers one is flagged to the desk as a follow-up lead.

## Part 2: Recall

One `Recall` service in `packages/memory`. No model call at search time.

1. **Filter** by entities (resolved through aliases) and an optional date range.
2. **Search three ways in parallel:** keyword search (SQLite FTS5 or Postgres full-text) for exact names and numbers; meaning search (sqlite-vec or pgvector) for paraphrases; entity links for "everything that mentions both A and B".
3. **Merge** with reciprocal rank fusion, then weight by recency and trust.
4. **Return** passages with their labels (as of, source, trust, sourcing strength, kind).

A reranking model can be added later if the evals show it pays off.

**Embeddings are optional.** Keyword and entity search always work, including offline and on the Claude Code backend. Meaning search turns on when an embedding model is set, through LiteLLM only (a local model goes through LiteLLM too); no model is bundled (owner's decision, 2026-12-03). Each vector records the model and size that made it, so changing models re-embeds rather than mixing.

**One memory, filtered by beat.** All beats share the archive, so a story on one beat can find research from another. Each result keeps its beat of origin and its trust level from that beat. Recall from another beat can inform research but can't count as corroboration unless the receiving beat trusts that source too.

### Who gets what

- **Desk:** past stories on the same entities, plus near neighbours from meaning search; change-detection and open-question leads. Vectors never assign threads; threads stay in code (ADR 0013).
- **Researcher (the RaPID middle step):** for each outline point, the gaps it still has become recall queries first, then wider searches only for what memory can't answer. The Volkanovsky case: "anything with both A and B" runs here.
- **Writer:** the followed story's key claims with their dates, not just its headline. A quote is never reused from our own past copy, only from the evidence it was checked against.
- **Consistency judge:** uses recall, so it sees related claims even when they name different entities, and never sees superseded or retracted ones as current.
- **Assign:** the pitch searches memory first and shows "what we already have", which counts toward sourcing strength and saves X budget (memory first is built, ADR 0023; whether it saves X reads is #290).

### Research from your data, not just checks against it

The database and memory are sources the story is written from, not only things it's checked against afterwards. The RaPID middle step runs over all of them:

1. **The outline names its needs.** Each outline point lists what it still lacks: a record, a history between two people, a past statement, a trend.
2. **Local sources first.** Each need is routed like a claim (Part 4): numbers and records to the database by SQL, past statements and coverage to recall over memory and documents. Only what they can't answer goes to web or X search.
3. **Answers become evidence.** A query result is a citable database answer, `q_<16 hex>`: a hash of the connection, the SQL as checked and its parameters, so the same question is the same id (ADR 0071). The story keeps what ran (the SQL, when, and a hash of the rows); the rows themselves are the owner's data and stay in the newsroom's query log, never in a story file. `data:<table>/<key>` keeps meaning one row of a beat's fact source; a memory passage keeps its labels (as of, source, trust, one source or several, fact or opinion). Superseded facts come back as history, never as current (Graphiti rule).
4. **The outline is revised** with what was found, and points that stay empty are dropped or marked as open questions.
5. **The writer drafts from that evidence,** citing it like any other source. A one-source memory item is written as such ("in a 2025 post, A said...").
6. **The verifier still checks everything.** Facts from the database are re-run at the gate (Part 3, When data changes under us), and memory items go through the claim judge. Research and checking use the same sources and the same saved queries, so the Showing the work box covers both.

This also feeds the desk and assign: a pitch can lead with what the data shows ("A has won 6 straight; B's last loss was to A's teammate"), not just what was posted.

## Part 3: Database connections

### Connecting

A connection is made once, for the whole newsroom, then attached to any beats. A beat can use zero, one or many connections. With several, the agent picks which database answers each claim from the column meanings; one SQL query can't join two separate databases, so it queries each one and combines the results in code, citing the rows from each.

- **Fields:** a name; the type (SQLite file or Postgres); for Postgres, host, port, database, user, password and SSL mode, or a single connection URL; for SQLite, a file path.
- **Secrets** are saved in the home's private `settings.env`, like API keys (ADR 0037), shown only as their last four characters.
- **Read-only, three ways:** we ask for a read-only database user and show the SQL to create one; every query runs in a read-only transaction; and a SQL parser rejects anything but a single SELECT. Queries also get a timeout and a row limit.
- **Test connection** checks it opens, that the user can't write (where the database can tell us), and lists what it can see.

### Getting the schema

The agent reads the schema from the database itself; the owner never types it.

- **Postgres:** `information_schema` and `pg_catalog`: schemas, tables, views, columns, types, nullability, primary and foreign keys, and any existing column comments.
- **SQLite:** `sqlite_master` and `PRAGMA table_info` and `foreign_key_list`.
- **Structure only, never a value, when connecting** (owner's decision, 2026-12-01; ADR 0069): names, types, keys and comments, and row counts only as the database's own statistics (Postgres's estimate, SQLite's `sqlite_stat1` after ANALYZE), never a `count(*)`, which reads rows.
- **Samples:** a few distinct values per column, and min and max for dates and numbers. These are what let the agent tell a date of birth from a last-fight date. Sampling is off until the owner turns it on for the connection; then every included column is sampled unless the owner switches it off, and a column with sampling off is never sampled and never queried. A table can be excluded entirely: never sampled, never queried, as if it didn't exist. These choices are kept by name and survive schema changes (ADR 0069).

### One database, several beats

The owner picks what each beat can see, at three levels:

- **Postgres schema** (`ufc`, `cfb`): the cleanest split when it exists.
- **Tables:** choose tables per beat when everything is in one schema.
- **Columns:** switch any column off for the whole connection (private or irrelevant): never sampled, never queried, by any beat. Whole tables can be excluded the same way (ADR 0069).

A beat's choice only narrows what the connection's usage policy leaves usable, never widens it: a table the owner excludes later is gone from every beat that chose it, and a chosen view over a table the beat wasn't given goes with it. A connection with nothing usable can't be attached.

The probe can suggest the split ("tables starting with `cfb_` look like college football") for the owner to confirm. A beat's queries can only touch what it was given; the SQL checker enforces the allow-list, not just the prompt.

### Column meanings (the data dictionary)

This is the semantic layer, and probably the most useful part on its own.

- From the schema and samples, the agent drafts a meaning for every table and column: "`fighters.dob`: date of birth", "`fighters.last_fight_at`: date of the fighter's most recent bout", plus units, codes and what a null means.
- Each meaning has a state like the probe's slots: **inferred** (dotted) or **confirmed** by the owner. Ambiguous ones are flagged first ("two date columns, I'm not sure which is which").
- The owner edits them on the connection's page, from newsroom Settings or from any beat that uses it.
- The owner can also add **example claims with their SQL** ("Fighter X's record" maps to a query). These are retrieved per claim, Vanna-style, and become eval cases (later, #247). Each is checked by the SQL checker before it's kept, kept with the dictionary, and given to a beat only when it reads nothing that beat wasn't given (ADR 0071).
- Stored as a versioned file per connection (`connections/<name>/dictionary.yaml`, in the home) so it can be reviewed in git, WrenAI-style, with the database as the working copy (ADR 0070). A confirmed meaning is never overwritten by a redraft: the redraft is shown beside it to accept.
- Only confirmed meanings can back a published verdict. A claim checked against an inferred column goes to a person.

### Table kinds: not all data is a fact

Each table gets a kind, inferred then confirmed:

| Kind | Example | How it's used |
| --- | --- | --- |
| Records | fighters, bouts, results | Facts. Can back claims. |
| Append-only log | event history | Facts as of each row's date. |
| Changing state | current rankings | Facts as of now; the value is stamped with when we read it. |
| Model output | predictions, odds | Never a fact. Can only back claims written as predictions ("our model gives A a 62% chance"), and only from the newest run. |

This answers the prediction case: if you re-run your model and rewrite past predictions, nothing in memory treats the old numbers as facts, because predictions were never facts.

### When data changes under us

Every database-backed claim stores the query it ran, when it ran, and a hash of the rows it read; the value it got is in the query log with every run (ADR 0071). So:

- **What we published stays honest:** the story said what the data said at that time, and memory keeps it as of that date.
- **Before publishing,** the gate re-runs the query; if the value changed since drafting, the story goes back for a revision.
- **After publishing,** an optional nightly re-check (off by default, switched on per connection; ADR 0072) re-runs recent claims' queries. A changed value on a records or changing-state table becomes a suggested correction or follow-up for a person. A changed model-output value is ignored.
- The spec's existing rule holds: current data wins over memory, and the writer says when something has changed.

### When the schema changes

- At every connect, on a schedule (daily by default) and before every sweep that will check claims, and at the gate before any answer is read again (ADR 0072), we compute a **schema fingerprint** (a hash of tables, columns, types and keys the beat can see).
- A changed fingerprint produces a diff by name: added, removed and changed tables, and added, removed, retyped and changed columns. A rename reads as one column removed and one added, on purpose: what was decided about the old name doesn't carry over to the new one unasked (ADR 0069).
- Meanings for changed columns drop back to **inferred**, and those of removed columns are forgotten (a rename is a removal and an addition); the connection shows "Schema changed: hall · Review 3 changes" in Needs you (ADR 0070, 0072).
- Until reviewed, claims touching those columns can't pass the gate on database evidence alone; they go to a person. Each change is kept, open until the owner marks it reviewed (`newsroom connect check NAME --reviewed`; ADR 0072). Removed columns used by saved example queries are flagged.
- Any change triggers a reinterpretation run automatically (the same step as \`newsroom connect describe\`, also a Reinterpret button on the connection's page; `newsroom connect describe NAME --changed`, ADR 0072). It drafts meanings for new tables and columns once the owner includes them (they wait for review first, ADR 0069), redrafts changed ones, and rechecks neighbouring meanings a change might affect (a new column can clarify an old vague one). Confirmed meanings for unchanged columns are never overwritten; any suggested change to them is shown as a before-and-after for the owner to accept.

## Part 4: Checking claims

### When to query

The verifier already extracts atomic claims. Each claim is routed to the one source type that can answer it:

| Claim type | Example | Checked against |
| --- | --- | --- |
| Number, record, ranking, date, title | "A is 26-4" | The database, by SQL |
| Quote | "'I'll finish him,' A said" | Evidence store, exact match |
| Something said or reported | "A called B a coward in 2025" | Evidence and research memory |
| History or background | "A won the title in 2023" | Database first, then memory and documents |
| Opinion | "A deserves the shot" | Not checked (ADR 0050) |

Local first: database and memory. Wider web or X search runs only when the local verdict is "not enough info" or low confidence.

### How the SQL is written

1. **Schema linking:** pick the few tables and columns relevant to the claim, using the confirmed meanings, entity names and keyword search over the dictionary. The model never sees the whole schema.
2. **Retrieve examples:** up to three approved example claims with their SQL.
3. **Write one SELECT** with the claim's entities as parameters. (Milestone 1 writes the values into the SQL instead, shown to the judge as the answer's scope; ADR 0071.)
4. **Check it in code:** parse it, enforce read-only and the beat's allow-list, add the row limit.
5. **Run it,** with a timeout. On an error, one retry with the error message.
6. **Judge:** a separate call labels the claim **supported**, **contradicted** or **not enough info**, citing the returned rows. "Not enough info" is always allowed and never reads in the story's favour.
7. **Record** the query, rows hash, value and time on the claim.

### Checking against memory and documents

The claim judge (ADR 0016) already labels passages as supporting, contradicting or silent. It gains recall as a source: passages come back with their labels, and a claim backed only by a one-source, low-trust memory item is marked as such and goes to a person. A past article is true as of its date; claims about the present prefer the database.

### Showing the work

Every place that shows a story's sources (the Research panel, the outline, the claims in the reader, `newsroom queue show`) shows how each database or memory item was used, in an expandable box per claim or outline point:

- **Database:** every query run for it, in order, including retries and one per database when several were used; each query's result rows (capped, with the row count); which rows the verdict rests on.
- **Memory and documents:** the recall search that found each passage, the passage itself with its labels (as of, source, trust, one source or several).
- **The reasoning:** the judge's short explanation of why the result supports, contradicts or doesn't settle the claim, and which column meanings it relied on, marked confirmed or inferred. The claim judge gives no free text: its reasoning is the exact span it quotes from the answer, kept with the rows that span covers (ADR 0071); the column meanings shown are the dictionary as it holds them now (ADR 0071).

The UI design comes later; this spec only requires the data be stored with the claim so any screen can show it.

## Part 5: Settings pages

### Newsroom Settings (exists; gains Connections)

- API keys and the Claude Code connection (ADR 0037).
- **Connections:** every database, with status (connected, schema changed, failing), which beats use it, Test, and a link to its page.
- **A connection's page:** credentials, schema browser, column meanings with inferred and confirmed states, table kinds, beat access (schemas, tables, hidden columns), example queries, and the schema change history.
- **Memory:** embedding model (optional, a LiteLLM provider only), retention for uncited X posts, "import past coverage". Built (ADR 0078, #298): a Memory group for the first two, and a Past coverage section that imports into a chosen beat.

### Beat settings (new page)

Everything chosen in Add a beat, editable later, from the beat's row in the sidebar:

- **The beat:** name, description, scope in and out, what counts as news, story types.
- **Sources:** watchlist with trust levels, feeds, search seeds.
- **Entities:** names, aliases, handles.
- **Writing:** voice (preset or custom samples), audience, angle and editorial line, humanize.
- **Research:** research depth, sides.
- **Cadence:** stories per day, schedule, time zone, quiet hours, fast lane.
- **Publishing:** auto-write, approval mode, publish gate, breaking approval, channels.
- **Data:** attached connections, with this beat's view of their meanings (editing here edits the shared dictionary, and the page says which other beats it affects).
- **Budgets:** X reads, model dollars, searches per day.
- **Tune this beat:** rerun the probe on the existing profile.

Every change goes through `newsroom beat validate` before saving, and changes to `news.md` offer to run desk evals.

### Add a beat (gains a step)

After the description: "Connect your data?" Pick an existing connection (adding one stays in Settings, ADR 0078), choose the tables for this beat, and review the flagged column meanings. Skippable. Also offered: "Load past coverage?" from a feed or folder, so memory isn't empty on day one.

## Interfaces

**CLI**

- `newsroom connect add | test | list | schema <name>`
- `newsroom connect describe <name>`: draft or refresh column meanings
- `newsroom connect check <name>`: schema fingerprint and diff
- `newsroom memory search "<query>" [--beat] [--entity]`
- `newsroom memory import <beat> --from <feed or folder>`
- `newsroom beat settings <slug>`: show and edit

**API** (desk API, local only): `/api/connections` with schema, dictionary, access and checks; `/api/memory/search`; `/api/beats/{slug}/settings`.

**Data:** new tables for connections, schema snapshots, dictionary entries, memory chunks and their vectors, and keyword indexes; claim ledger gains validity and query-provenance columns. Schemas in `packages/schema`, migrations in `packages/memory`.

## Evals

- **Recall (`evals/recall/`):** gold lists of what should come back for each query on the example beat, including a planted single-source item from "two years ago" that must surface when both entities are named. Measures recall@10 and MRR, compared across entity only, plus keyword, plus vectors. CI uses a fixed fake embedder.
- **Database claims (`evals/db-claims/`), ClaimDB-style:** claims about the example beat's data labelled supported, contradicted or not enough info. Measures accuracy, abstention rate and zero writes attempted. Run with no meanings versus confirmed, to show what the dictionary is worth (ADR 0071).
- **Dictionary:** a fixture database with deliberately vague columns (two unnamed dates). Measures how often the drafted meanings are right and whether the ambiguous ones are flagged.
- **Schema drift:** rename, drop and retype columns in a fixture; every change must be detected and block the gate on affected claims.
- **Supersession:** a fact replaced by a newer one is shown as history, never as current; two opposing opinions never invalidate each other.
- **Safety:** retracted claims never reach the writer; cross-beat low-trust items never count as corroboration.

## Build order (small PRs)

1. **Beat settings page,** reading and writing what exists today. Useful immediately and the home for everything below.
2. **Connections:** model, settings storage, Postgres and SQLite drivers, read-only enforcement and SQL checker, Test connection, newsroom Settings list.
3. **Schema introspection and fingerprint,** schema browser, beat access (schemas, tables, hidden columns).
4. **Column meanings:** drafting, flagged ambiguity, editing, table kinds, the dictionary file. Dictionary eval.
5. **Database in research and checking:** routing, schema linking, SQL writing, judge, the researcher's outline needs answered from the database as evidence the writer uses, query provenance on claims, gate re-check. ClaimDB-style eval. (The CSV connector stays as it is: a beat-level fact source, the lightweight option; CSVs loaded into SQLite can be connected. Decided 2026-12-04, #117.)
6. **Schema drift handling** in Needs you, and the optional nightly re-check of claims (off by default).
7. **Claim ledger validity:** valid-from and until, superseded and retracted, kinds; consistency judge respects them.
8. **Keyword index and Recall service** over stories, notes, outlines, questions and evidence (cited or not; ADR 0075), with labels and beat filtering. Recall eval. Needs evidence trust stored per beat first (#22).
9. **Optional embeddings** with sqlite-vec and pgvector.
10. **Recall into the agents:** desk, writer, consistency judge, then the researcher's outline-gap step (RaPID) querying both memory and the database (the database first, memory for what it doesn't answer; ADR 0077), then assign.
11. **Change detection and open-question leads** on the desk.
12. **Add a beat steps** for data and past coverage; memory import.

**First milestone: steps 1 to 5.** A beat settings page, one Postgres or SQLite connection with editable column meanings, and database facts used in both research and checking, shown with their queries. This is the demo (on a real MMA database) before memory recall is built.

One ADR per step, each with its `docs/spec.md` update and evals. A step ships as several small PRs that amend its ADR (owner's decision, 2026-12-01; `docs/build-plan.md`).

## Risks

| Risk | Mitigation |
| --- | --- |
| SQL agent writes or leaks data | Read-only user, read-only transaction, single-SELECT parser, allow-list, timeouts, row caps; sampling off until the owner turns it on, a switched-off column or excluded table never sampled or queried, enforced by the checker (ADR 0069) |
| Wrong column meaning gives a confident wrong verdict | Only confirmed meanings back published verdicts; ambiguous columns flagged first; "not enough info" allowed |
| Schema changes silently break queries | Fingerprint on connect, daily and before checks; affected claims go to a person until reviewed |
| Rewritten data (re-run predictions) corrupts memory | Model-output tables are never facts; claims store their query, value and time; current data wins and is stated |
| Memory spreads a past mistake | Retracted and superseded claims never shown as current |
| One beat's weak sources leak into another | Results keep beat of origin and trust; cross-beat items inform but don't corroborate |
| Storage grows fast | Embed only what was used; uncited X posts can be trimmed after N months, off by default |
| Embeddings unavailable | Keyword and entity search always work |

## Open questions

- [x] Default embedding route: optional through LiteLLM only, or bundle a small local model? Decided 2026-12-03: LiteLLM only, no bundled model and no new dependency.
- [x] Should sample values ever be sent to a hosted model, or only to the owner's chosen backend with a per-column opt-out? Decided 2026-12-01: only to the owner's own model backend, with sampling off until turned on and any column or table switched off (ADR 0069).
- [x] Nightly re-check of published claims: on by default or off? Decided 2026-12-03: off by default, switched on per connection.
- [ ] MySQL next, or wait for demand?
- [x] Where does the dictionary file live for a connection shared by beats from different packs? Decided 2026-12-02: with the connection, in the home (`<home>/connections/<name>/dictionary.yaml`), not in a beat pack: a connection belongs to the newsroom (ADR 0070).
- [ ] PDF support for documents in the first knowledge-base slice (meeting minutes) or later?

## Sources

- [RaPID: Retrieval-Augmented Long Text Generation with Writing Planning and Information Discovery (code)](https://github.com/USTC-StarTeam/RaPID); [paper, arXiv 2503.00751](https://arxiv.org/abs/2503.00751)
- [ClaimDB: A Fact Verification Benchmark over Large Structured Data, arXiv 2601.14698](https://arxiv.org/abs/2601.14698)
- [WrenAI](https://github.com/Canner/WrenAI) and [Vanna](https://github.com/vanna-ai/vanna)
- [Graphiti, temporal knowledge graphs for agents](https://github.com/getzep/graphiti)
- [The Alignment Bottleneck in Decomposition-Based Claim Verification, arXiv 2602.10380](https://arxiv.org/abs/2602.10380)
- [Uncertainty-Aware Web-Conditioned Scientific Fact-Checking, arXiv 2604.11036](https://arxiv.org/abs/2604.11036)
- OpenNewsroom repo: `docs/spec.md`, `docs/beat-settings.md`, ADRs 0005, 0013, 0016, 0018, 0037, 0041, 0042, 0050, 0061, 0062
