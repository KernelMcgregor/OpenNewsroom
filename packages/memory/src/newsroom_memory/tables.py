"""Ledger tables, one definition for SQLite and Postgres (spec: Newsroom memory).

Each story row keeps its full validated frontmatter as JSON, so it reloads exactly. The other
tables hold the same facts split out for lookup. Change a table here, then add a migration.
"""

from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    UniqueConstraint,
    text,
)

metadata = MetaData(
    naming_convention={
        "ix": "ix_%(table_name)s_%(column_0_name)s",
        "uq": "uq_%(table_name)s_%(column_0_name)s",
        "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
        "pk": "pk_%(table_name)s",
    }
)

threads = Table(
    "threads",
    metadata,
    Column("id", String, primary_key=True),
    Column("beat", String, nullable=False),
)

stories = Table(
    "stories",
    metadata,
    Column("id", String, primary_key=True),
    Column("beat", String, nullable=False, index=True),
    Column("type", String, nullable=False),
    Column("status", String, nullable=False, index=True),
    Column("headline", Text, nullable=False),
    Column("created", DateTime(timezone=True), nullable=False, index=True),
    Column("thread_id", String, ForeignKey("threads.id"), index=True),
    # Plain JSON, not JSONB: JSONB re-sorts object keys, which would reorder channels and
    # break byte-identical reloads.
    Column("frontmatter", JSON, nullable=False),
    Column("body", Text, nullable=False),
)

entities = Table(
    "entities",
    metadata,
    Column("id", String, primary_key=True),
    Column("kind", String, nullable=False),
    Column("name", Text),
)

story_entities = Table(
    "story_entities",
    metadata,
    Column("story_id", String, ForeignKey("stories.id", ondelete="CASCADE"), primary_key=True),
    Column("entity_id", String, ForeignKey("entities.id"), primary_key=True, index=True),
)

evidence = Table(
    "evidence",
    metadata,
    Column("id", String, primary_key=True),
    Column("url", Text, nullable=False),
    Column("kind", String, nullable=False),
    Column("trust", String, nullable=False),
    Column("fetched_at", DateTime(timezone=True)),
    Column("raw_text", Text),
    Column("source", Text),  # who published it: an X handle, a feed's title, a site
    Column("title", Text),
    Column("published_at", DateTime(timezone=True)),
)

# The trust each beat gives an item (issue #22, ADR 0073): two beats can rate the same handle or
# outlet differently, and a beat's newest rating (its sources.yaml now) is what it reads. The
# item's text is shared; `evidence.trust` is the first rating, for a beat that never rated it.
beat_evidence = Table(
    "beat_evidence",
    metadata,
    Column("beat", String, primary_key=True),
    Column("evidence_id", String, ForeignKey("evidence.id"), primary_key=True),
    Column("trust", String, nullable=False),
)

story_sources = Table(
    "story_sources",
    metadata,
    Column("story_id", String, ForeignKey("stories.id", ondelete="CASCADE"), primary_key=True),
    Column("evidence_id", String, ForeignKey("evidence.id"), primary_key=True, index=True),
    Column("position", Integer, nullable=False),
)

claims = Table(
    "claims",
    metadata,
    Column("story_id", String, ForeignKey("stories.id", ondelete="CASCADE"), primary_key=True),
    Column("position", Integer, primary_key=True),
    Column("text", Text, nullable=False),
    Column("verdict", String, nullable=False, index=True),
    Column("via", JSON, nullable=False),
)

# What the newsroom has said about the world (docs/memory.md Part 1, Dated facts; ADR 0074):
# each claim of a story that went out, with when it was true (valid_at, invalid_at) and when we
# recorded and retired it (created_at, expired_at). A newer fact with the same entity and
# attribute closes an older one, never deletes it; attributed statements and opinions never
# supersede anything. Kept apart from `claims`, whose rows are rewritten on every save.
facts = Table(
    "facts",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("story_id", String, nullable=False, index=True),
    Column("position", Integer, nullable=False),
    Column("beat", String, nullable=False),
    Column("text", Text, nullable=False),
    Column("kind", String, nullable=False),  # fact | attributed | opinion
    Column("entity", String, nullable=True),
    Column("attribute_key", String, nullable=True),
    Column("value", Text, nullable=True),
    Column("valid_at", DateTime(timezone=True), nullable=False),
    Column("invalid_at", DateTime(timezone=True), nullable=True),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("expired_at", DateTime(timezone=True), nullable=True),
    Column("superseded_by", Integer, nullable=True, index=True),
    Column("retracted", Boolean, nullable=False, default=False),
    Column("evidence", JSON, nullable=False),  # what it rests on: ev_, data:, q_ ids
    Index("ix_facts_entity_attribute", "entity", "attribute_key"),
    UniqueConstraint("story_id", "position", name="uq_facts_story_id_position"),  # once each
)

# What the newsroom keeps, each with its labels (docs/memory.md Part 1; ADR 0075): a story, its
# research notes, outline and questions, evidence, a dated fact. Searched by keyword through an
# index each backend keeps on its own (FTS5 on SQLite, a tsvector column on Postgres), made in
# the migration and never described here: see db.BACKEND_OWN.
memory_items = Table(
    "memory_items",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    # story | notes | outline | question | evidence | fact | imported
    Column("kind", String, nullable=False),
    Column("ref", String, nullable=False),  # the kept thing's own id
    Column("beat", String, nullable=True, index=True),  # beat of origin
    Column("title", Text, nullable=False),
    Column("text", Text, nullable=False),
    Column("as_of", DateTime(timezone=True), nullable=True, index=True),  # when said or true
    Column("stored_at", DateTime(timezone=True), nullable=False),
    Column("source", String, nullable=True),  # the account or outlet
    Column("trust", String, nullable=True),  # its beat's trust in it when kept
    Column("sourcing", Integer, nullable=True),  # independent sources behind it when kept
    Column("claim_kind", String, nullable=True),  # fact | attributed | opinion
    Column("cited", Boolean, nullable=False, default=False),  # a story or note used it
    Column("story_id", String, nullable=True, index=True),  # the story it belongs to
    UniqueConstraint("kind", "ref", name="uq_memory_items_kind_ref"),
)

memory_item_entities = Table(
    "memory_item_entities",
    metadata,
    Column("item_id", Integer, ForeignKey("memory_items.id", ondelete="CASCADE"), primary_key=True),
    Column("entity", String, primary_key=True, index=True),
)

# Vectors for what was used (ADR 0076): each chunk of an item, with the model and size that made
# it. The vector itself is each backend's own column (a float32 blob for sqlite-vec, a pgvector
# vector), made in the migration and never described here: see db.BACKEND_OWN.
memory_vectors = Table(
    "memory_vectors",
    metadata,
    Column("item_id", Integer, ForeignKey("memory_items.id", ondelete="CASCADE"), primary_key=True),
    Column("chunk", Integer, primary_key=True),
    Column("model", String, nullable=False, index=True),
    Column("dims", Integer, nullable=False),
    Column("text_hash", String, nullable=False),  # what was embedded: changed text re-embeds
    Column("embedded_at", DateTime(timezone=True), nullable=False),
)

# related_id has no foreign key: a story may point at one that isn't in this ledger.
story_related = Table(
    "story_related",
    metadata,
    Column("story_id", String, ForeignKey("stories.id", ondelete="CASCADE"), primary_key=True),
    Column("related_id", String, primary_key=True, index=True),
    Column("position", Integer, nullable=False),
)

# What a story's research found, kept with it for the desk: per-source notes (ADR 0041) and the
# outline it was written from (ADR 0042). Internal working material, never part of the story
# file, so never exported or published (ADR 0033).
story_research = Table(
    "story_research",
    metadata,
    Column("story_id", String, ForeignKey("stories.id", ondelete="CASCADE"), primary_key=True),
    # SQL NULL, not JSON null, when a story has no notes or no outline.
    Column("notes", JSON(none_as_null=True)),
    Column("outline", JSON(none_as_null=True)),
    # The desk's plan for a story that waits to be written (auto-write off, ADR 0044): what
    # Write article needs to pick it up where research stopped.
    Column("plan", JSON(none_as_null=True)),
    Column("created", DateTime(timezone=True), nullable=False),
)

# Every state change of every story, in order (spec: Architecture: "every transition is logged, so
# a run can be replayed and debugged"). The note holds the reason, or the verifier's report.
story_events = Table(
    "story_events",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("story_id", String, nullable=False, index=True),
    Column("at", DateTime(timezone=True), nullable=False),
    Column("status", String, nullable=False),
    Column("note", JSON, nullable=False),
)

# Metered spend per beat per UTC day: X post reads, model dollars (spec: Cost controls). Budgets
# are enforced before each call by reading these totals.
usage = Table(
    "usage",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("beat", String, nullable=False),
    Column("day", String, nullable=False),  # YYYY-MM-DD, UTC
    Column("kind", String, nullable=False),  # x_reads | llm_usd
    Column("amount", Float, nullable=False),
    Column("at", DateTime(timezone=True), nullable=False),
    Index("ix_usage_beat_day_kind", "beat", "day", "kind"),
)

# One row per sweep of a beat. The start of the last clean one is where the next sweep reads from,
# so the scheduler doesn't re-read (and pay for) what it has already seen.
sweeps = Table(
    "sweeps",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("beat", String, nullable=False),
    Column("lane", String, nullable=False),  # full | fast
    Column("started", DateTime(timezone=True), nullable=False),
    Column("finished", DateTime(timezone=True), nullable=False),
    Column("clean", Boolean, nullable=False),
    Column("note", JSON, nullable=False),
    Index("ix_sweeps_beat_clean_started", "beat", "clean", "started"),
)

# Each beat's inbox: evidence its scout found that the beat's desk hasn't decided on yet.
# Candidates are built from it, so a source read twice, or a sweep cut short, loses or repeats
# nothing. Per beat, because the evidence store is shared by every beat in a home.
inbox = Table(
    "inbox",
    metadata,
    Column("beat", String, primary_key=True),
    Column("evidence_id", String, ForeignKey("evidence.id"), primary_key=True),
    Column("added_at", DateTime(timezone=True), nullable=False),
    Column("considered_at", DateTime(timezone=True)),
    Column("attempts", Integer, nullable=False),
)

# "Research this topic" assignments (spec: Assignments; ADR 0023): a person's topic, the evidence
# found for it, the pitch the agents came back with, and the story written from the chosen angle.
assignments = Table(
    "assignments",
    metadata,
    Column("id", String, primary_key=True),
    Column("beat", String, nullable=False, index=True),
    Column("topic", Text, nullable=False),
    Column("created", DateTime(timezone=True), nullable=False),
    Column("status", String, nullable=False),  # pitched | written | dropped
    Column("pitch", JSON, nullable=False),
    Column("story_id", String),
)

# A beat's configuration (ADR 0034): the row is the beat; a pack folder is its export. Each
# part keeps its pack file's shape, checked against the same schemas when the beat is loaded.
beats = Table(
    "beats",
    metadata,
    Column("slug", String, primary_key=True),
    Column("beat", JSON, nullable=False),  # beat.yaml
    Column("sources", JSON, nullable=False),  # sources.yaml
    Column("entities", JSON, nullable=False),  # entities.yaml
    Column("style", Text, nullable=False),  # style.md
    Column("news", Text, nullable=False),  # news.md, "" when the beat has none
    Column("templates", JSON, nullable=False),  # story_types/<type>.md, by type
    Column("profile", JSON),  # the beat probe's confirmed profile, when a probe made it
    Column("voice", JSON),  # voice.json: a custom voice's fingerprint (ADR 0054), if it has one
    Column("imported_from", Text),  # the folder it was imported from, if any
    # Removed by a person: kept as a row so its folder isn't imported again on its own.
    Column("removed", Boolean, nullable=False, default=False),
    Column("created", DateTime(timezone=True), nullable=False),
    Column("updated", DateTime(timezone=True), nullable=False),
)

# Database connections (docs/memory.md Part 3, ADR 0068): made once for the whole newsroom, then
# attached to beats. The settings only; a password or connection URL is a secret, kept in the
# home's private settings.env, never here.
connections = Table(
    "connections",
    metadata,
    Column("name", String, primary_key=True),
    Column("kind", String, nullable=False),  # sqlite | postgres
    Column("settings", JSON, nullable=False),  # connection.schema.json, without the secret
    Column("removed", Boolean, nullable=False, default=False),
    Column("created", DateTime(timezone=True), nullable=False),
    Column("updated", DateTime(timezone=True), nullable=False),
)

# Each read of a connection's structure (ADR 0069): what it held, never a value, and its
# fingerprint, so the next read can say what changed. Kept as history; the newest is current.
connection_schemas = Table(
    "connection_schemas",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("connection", String, nullable=False, index=True),
    Column("taken", DateTime(timezone=True), nullable=False),
    Column("fingerprint", String, nullable=False),
    Column("snapshot", JSON, nullable=False),  # database_schema.schema.json
)

# Each change found in a connection's structure (ADR 0072): what changed, by name, when it was
# found, and when the owner reviewed it. Until then the connection says it changed, and a claim
# reading anything it touched goes to a person.
schema_changes = Table(
    "schema_changes",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("connection", String, nullable=False, index=True),
    Column("found", DateTime(timezone=True), nullable=False),
    Column("before", String, nullable=False),  # the fingerprints either side
    Column("after", String, nullable=False),
    Column("changes", JSON, nullable=False),  # each kind of change: a list of names
    Column("reviewed", DateTime(timezone=True), nullable=True),
)

# What the nightly re-check found (ADR 0072): a published story resting on a database answer
# whose rows changed since, suggested to a person as a correction or a follow-up. Settled when
# the person acts on it or dismisses it. Never the owner's values: the answer is named.
suggestions = Table(
    "suggestions",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("story_id", String, nullable=False, index=True),
    Column("kind", String, nullable=False),  # correction | follow_up
    Column("connection", String, nullable=False),
    Column("query", String, nullable=False),  # the q_ answer that changed
    Column("rows_hash", String, nullable=False),  # of the rows it changed to
    Column("found", DateTime(timezone=True), nullable=False),
    Column("detail", Text, nullable=False),
    Column("settled", DateTime(timezone=True), nullable=True),
    Column("how", String, nullable=True),  # done | dismissed
)

# When each connection's nightly re-check last ran (ADR 0072), so it runs once a day.
rechecks = Table(
    "rechecks",
    metadata,
    Column("connection", String, primary_key=True),
    Column("ran", DateTime(timezone=True), nullable=False),
)

# The owner's usage policy for each connection (ADR 0069): kept by name, apart from any read
# of the schema, so the choices outlive its changes.
connection_policies = Table(
    "connection_policies",
    metadata,
    Column("connection", String, primary_key=True),
    Column("sampling", Boolean, nullable=False, default=False),
    # Sampling was on at some time: names found since then wait for review, even while paused.
    Column("ever_sampled", Boolean, nullable=False, default=False),
    Column("excluded_tables", JSON, nullable=False),  # names
    Column("off_columns", JSON, nullable=False),  # "table.column"
    Column("pending", JSON, nullable=False),  # names found since sampling was on, to review
    Column("updated", DateTime(timezone=True), nullable=False),
)

# The latest samples of each connection's usable columns (ADR 0069): database_samples.schema.json.
# The newest only, never history: samples are the owner's values, so no more are kept than are
# used. A column switched off since has its samples dropped.
connection_samples = Table(
    "connection_samples",
    metadata,
    Column("connection", String, primary_key=True),
    Column("taken", DateTime(timezone=True), nullable=False),
    Column("samples", JSON, nullable=False),
)

# Which beats may use which connections (ADR 0069), and which of its tables: null for all the
# owner's usage policy leaves usable. A beat's choice only narrows the policy, never widens it.
beat_connections = Table(
    "beat_connections",
    metadata,
    Column("beat", String, primary_key=True),
    Column("connection", String, primary_key=True, index=True),
    Column("tables", JSON(none_as_null=True)),  # names, or SQL NULL for all usable ones
    Column("schemas", JSON(none_as_null=True)),  # Postgres schemas whose every table it may use
    Column("updated", DateTime(timezone=True), nullable=False),
)

# Each connection's data dictionary (ADR 0070): dictionary.schema.json, the working copy;
# connections/<name>/dictionary.yaml is its export. `version` refuses a save from an older read.
connection_dictionaries = Table(
    "connection_dictionaries",
    metadata,
    Column("connection", String, primary_key=True),
    Column("version", Integer, nullable=False),
    Column("dictionary", JSON, nullable=False),
    Column("updated", DateTime(timezone=True), nullable=False),
)

# Every run of a database query a story may cite (ADR 0071): what ran, on which connection, what
# it read and the rows it got, for showing the work and checking again. The story keeps only the
# answer's id, SQL and hash; the rows, the owner's data, stay here and are never published.
query_runs = Table(
    "query_runs",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("query", String, nullable=False, index=True),  # q_<16 hex>
    Column("beat", String, nullable=False),
    Column("connection", String, nullable=False),
    Column("sql", Text, nullable=False),
    Column("params", JSON, nullable=False),
    Column("ran", DateTime(timezone=True), nullable=False),
    Column("rows_hash", String, nullable=False),
    Column("structure", String, nullable=False),
    Column("columns", JSON, nullable=False),
    Column("rows", JSON, nullable=False),
    Column("truncated", Boolean, nullable=False),
    Column("reads", JSON, nullable=False),
)

# Beat probe sessions (docs/beat-probe.md, ADR 0035): the profile being built and the questions
# asked, until the owner confirms it and it becomes a beat.
probe_sessions = Table(
    "probe_sessions",
    metadata,
    Column("id", String, primary_key=True),
    Column("name", Text, nullable=False),
    Column("description", Text, nullable=False),
    Column("status", String, nullable=False),  # asking | reacting | playback | confirmed
    Column("profile", JSON, nullable=False),  # beat_profile.schema.json
    Column("questions", JSON, nullable=False),  # [{id, slot, mode, text, chips, answer?}]
    # The example stories shown for reactions (ADR 0036): [{id, kind, headline, ...}]
    Column("examples", JSON, nullable=False, server_default=text("'[]'")),
    Column("beat", String),  # the beat's slug, once confirmed
    Column("created", DateTime(timezone=True), nullable=False),
    Column("updated", DateTime(timezone=True), nullable=False),
)

# What a story's research left open, kept on the entities it's about (docs/memory.md Part 1,
# Open questions as leads; ADR 0079): a perspective question the sources didn't answer, or an
# outline need nothing answered. New evidence that answers one is a lead (#237). Model text,
# shown as plain text and passed to agents as data only. Once per beat, entity and question.
open_questions = Table(
    "open_questions",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("beat", String, nullable=False),
    Column("entity", String, nullable=False, index=True),
    Column("question", Text, nullable=False),
    Column("story_id", String, nullable=False),  # the story whose research asked it first
    Column("source", String, nullable=False),  # perspective | gap
    Column("asked_at", DateTime(timezone=True), nullable=False),
    Column("answered_at", DateTime(timezone=True)),
    Column("answered_by", String),  # the evidence that answered it (#237)
    UniqueConstraint("beat", "entity", "question", name="uq_open_questions_beat_entity_question"),
)

# Follow-up leads memory finds for the desk (docs/memory.md Part 1; ADR 0079): new evidence
# that differs from what we said (`change`), or that answers an open question (`answer`, #237).
# Once per kind, subject (fact:<id> or question:<id>) and evidence. What each side says is our
# copy or scraped text: shown as plain text, passed to agents as data only.
leads = Table(
    "leads",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("beat", String, nullable=False, index=True),
    Column("kind", String, nullable=False),  # change | answer
    Column("entity", String, nullable=False),
    Column("subject", String, nullable=False),  # fact:<id> | question:<id>
    Column("story_id", String),  # the story that said it, for a change
    Column("said", Text, nullable=False),  # what we said, or the open question
    Column("evidence_id", String, nullable=False),
    Column("now_says", Text, nullable=False),  # what the evidence says
    Column("found_at", DateTime(timezone=True), nullable=False),
    Column("status", String, nullable=False),  # open | dismissed | used | covered
    UniqueConstraint("kind", "subject", "evidence_id", name="uq_leads_kind_subject_evidence_id"),
)
