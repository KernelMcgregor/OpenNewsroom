"""The newsroom's database connections (docs/memory.md Part 3, ADR 0068): made once for the whole
newsroom, then attached to beats (step 3). Each one's settings are a row in the newsroom's
database (connection.schema.json); its password or connection URL is a secret in the home's
private settings.env, never in the row and never in os.environ.

Read-only by contract, three ways: the owner is asked for a read-only user (and shown the SQL to
make one), every query runs on a read-only connection or transaction, and the SQL checker lets
through only one SELECT. Test says what a connection can see, and why it could write if it could.
"""

import logging
import os
import tempfile
import threading
from collections.abc import Callable
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import ValidationError

from newsroom_agents.describe import Described, SchemaDescriber
from newsroom_agents.models import Model
from newsroom_agents.prompts import load_prompt
from newsroom_connectors.dictionary import (
    DictionaryError,
    accept,
    after_change,
    confirm,
    dismiss,
    edit,
    empty,
    flag_examples,
    merge_draft,
    said,
)
from newsroom_connectors.sql.checker import Key, UnsafeQuery, check_query, made_up
from newsroom_connectors.sql.introspect import (
    SchemaChanges,
    fingerprint,
    schema_changes,
    table_name,
)
from newsroom_connectors.sql.policy import UsagePolicy, broken_joins, usable
from newsroom_connectors.sql.runners import (
    DEFAULT_TIMEOUT,
    PostgresRunner,
    QueryFailed,
    SqliteRunner,
    postgres_conninfo,
)
from newsroom_connectors.sql.sample import take_samples
from newsroom_core.home import Home
from newsroom_core.settings import (
    CONNECTION_NAME,
    SecretKind,
    SettingsError,
    database_secret,
    database_secret_from_environment,
    redact_database,
    save_database_secrets,
    saved_database_secret,
)
from newsroom_memory.beats import BeatRecords
from newsroom_memory.connections import (
    AccessRow,
    BeatConnections,
    ConnectionDictionaries,
    ConnectionPolicies,
    ConnectionRecords,
    ConnectionRow,
    ConnectionSamples,
    PolicyRow,
    SampleRow,
    SchemaRead,
    SchemaReads,
    StructureChange,
    StructureChanges,
)
from newsroom_memory.suggestions import Suggestions
from newsroom_schema.connection import Connection
from newsroom_schema.database_samples import DatabaseSamples
from newsroom_schema.database_schema import DatabaseSchema, Table
from newsroom_schema.dictionary import Dictionary, Example

Runner = SqliteRunner | PostgresRunner
_log = logging.getLogger(__name__)
_POSTGRES_FIELDS = ("host", "port", "database", "user", "sslmode")


class StaleDictionary(Exception):
    """The dictionary was saved since it was read: read it again, then change it."""

    def __init__(self, name: str) -> None:
        super().__init__(f"{name}: its dictionary changed since it was read: read it again")


class ConnectionProblem(ValueError):
    """A connection that can't be kept or used, and why, in plain words."""

    def __init__(self, problems: list[str]) -> None:
        self.problems = problems
        super().__init__("; ".join(problems))


@dataclass(frozen=True)
class DatabaseCheck:
    """What Test found: whether the connection is safe to use, why not if not, and what tables
    and views it can see."""

    ok: bool
    problems: list[str] = field(default_factory=list)  # why it isn't safe to use yet
    tables: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)  # worth knowing, never a reason to refuse


@dataclass(frozen=True)
class Usage:
    """What a connection may be read for, under the owner's policy (ADR 0069): the policy, what
    it leaves usable (by table, with its columns), the joins it breaks, and notes."""

    policy: UsagePolicy
    usable: dict[str, list[str]]
    broken_joins: list[str]
    notes: list[str]


@dataclass(frozen=True)
class BeatAccess:
    """A beat's access to a connection (ADR 0069): the tables it chose (None: all the owner's
    policy leaves usable), and what it can read now, which is never more than the policy."""

    beat: str
    connection: str
    tables: tuple[str, ...] | None
    usable: dict[str, list[str]]
    schemas: tuple[str, ...] | None = None  # Postgres: every table in these, now and later
    notes: tuple[str, ...] = ()  # what the choice leaves out, and why


@dataclass(frozen=True)
class SchemaReport:
    """A fresh read of a connection's structure (ADR 0069): what it holds, never a value; its
    fingerprint; and what changed since the read before, None for the first."""

    schema: DatabaseSchema
    fingerprint: str
    changes: SchemaChanges | None


class Connections:
    def __init__(self, home: Home) -> None:
        self._home = home
        self._records = ConnectionRecords(home.engine)
        self._reads = SchemaReads(home.engine)
        self._changes = StructureChanges(home.engine)
        self._policies = ConnectionPolicies(home.engine)
        self._samples = ConnectionSamples(home.engine)
        self._access = BeatConnections(home.engine)
        self._dictionaries = ConnectionDictionaries(home.engine)
        # The owner's changes, structure reads kept, removal and saving samples, one at a time
        # in this process: what's hidden is never stored (ADR 0069).
        self._guard = threading.RLock()

    def names(self) -> list[str]:
        return self._records.names()

    def get(self, name: str) -> Connection:
        row = self._records.get(name)
        if row is None:
            raise ConnectionProblem([f"no connection {name!r}"])
        return Connection.model_validate({"name": row.name, "kind": row.kind, **row.settings})

    def add(self, settings: Connection, secret: str | None, now: datetime) -> Connection:
        """Check a connection, then keep it: its settings as a row, its secret (a Postgres
        password or connection URL) in settings.env. Adding a name again replaces it; with no
        secret given (None), the one saved for it stays, so a form left blank never erases a
        working password ("" clears it). Nothing is kept if a check fails."""
        kind = _secret_kind(settings)
        if secret is None and kind is not None and CONNECTION_NAME.match(settings.name):
            saved = self._records.get(settings.name)
            if saved is not None and _same_server(saved, settings):
                # What the file holds, never the environment's: that wins without being saved.
                secret = saved_database_secret(self._home.root, settings.name, kind)
            elif kind == "password" and saved is not None:
                # A saved password goes only where it went before: kept for a changed host, it
                # would be sent there by the test that follows (a server can ask for it).
                raise ConnectionProblem(["give the password again: where it connects changed"])
        settings = check_connection(settings, secret)
        # One write: the secret its kind uses, the other cleared (a URL replacing a password).
        secrets: dict[SecretKind, str] = {"password": "", "url": ""}
        if kind is not None:
            secrets[kind] = secret or ""
        try:
            save_database_secrets(self._home.root, settings.name, secrets)
        except SettingsError as exc:
            raise ConnectionProblem([str(exc)]) from exc
        kept = settings.model_dump(mode="json", exclude_none=True, exclude={"name", "kind"})
        before = self._records.get(settings.name)
        if settings.recheck is None and before is not None and "recheck" in before.settings:
            kept["recheck"] = before.settings["recheck"]  # an edit never turns it off unasked
        try:
            self._records.save(ConnectionRow(settings.name, settings.kind, kept), now)
        except Exception:  # no secret left behind without its connection
            if self._records.get(settings.name) is None:
                save_database_secrets(self._home.root, settings.name, {"password": "", "url": ""})
            raise
        return settings

    def secret_saved(self, name: str) -> bool:
        """Whether a Postgres connection's password or URL is saved (never what it is)."""
        kind = _secret_kind(self.get(name))
        return bool(kind and database_secret(self._home.root, name, kind))

    def remove(self, name: str) -> bool:
        """Forget a connection and its secret. Beats that used it lose it (step 3)."""
        with self._guard:  # never half removed under a sample being saved
            if not CONNECTION_NAME.match(name) or not self._records.remove(name):
                return False
            self._reads.forget(name)  # a name added again is a new database, with no history
            self._changes.forget(name)
            Suggestions(self._home.engine).forget_connection(name)  # and its re-checks
            self._policies.forget(name)
            self._samples.forget(name)
            self._access.forget_connection(name)  # a name added again is used by no beat
            self._dictionaries.forget(name)
            # Its file is set aside, not left as the next connection of that name's: kept to
            # read, imported only if asked.
            exported = self.dictionary_file(name)
            try:  # best-effort, like the export: never a half-removed connection
                if exported.exists():
                    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
                    exported.rename(exported.with_name(f"dictionary.removed-{stamp}.yaml"))
            except OSError as exc:
                _log.warning("%s: removed, but %s couldn't be set aside: %s", name, exported, exc)
            save_database_secrets(self._home.root, name, {"password": "", "url": ""})
        return True

    def runner(self, name: str, timeout_seconds: float = DEFAULT_TIMEOUT) -> Runner:
        """The read-only runner for a connection, with its secret."""
        return self._runner(self.get(name), timeout_seconds)

    def beat_runner(self, beat: str, name: str, timeout_seconds: float = DEFAULT_TIMEOUT) -> Runner:
        """The runner a beat's agents use: only for a connection attached to a beat in this
        newsroom, and only what it chose of what the owner's policy leaves usable. It holds that
        as of now: get a new one for each piece of work, so a later change of the owner's
        applies."""
        found = next((a for a in self._access.of_beat(beat) if a.connection == name), None)
        if found is None or beat not in self._beats():
            raise ConnectionProblem([f"{name} isn't attached to {beat} (newsroom connect attach "
                                     f"{name} {beat})"])  # fmt: skip
        return self._runner(self.get(name), timeout_seconds, access=found)

    def attach(
        self,
        name: str,
        beat: str,
        now: datetime,
        tables: list[str] | None = None,
        schemas: list[str] | None = None,
    ) -> BeatAccess:
        """Let a beat use a connection: all it leaves usable, or only `tables` and the tables of
        `schemas` (Postgres; a table added to one later follows it). Refused while nothing on
        it is usable: a beat could do nothing with it."""
        settings = self.get(name)
        if beat not in self._beats():
            raise ConnectionProblem([f"no beat {beat!r} in this newsroom"])
        schema = self.schema(name)
        can = self.usage(name).usable
        if schema is None or not any(can.values()):
            raise ConnectionProblem([f"{name}: turn on sampling for at least one table to use "
                                     "this connection"])  # fmt: skip
        fold = settings.kind == "sqlite"
        chosen = None if tables is None else tuple(sorted({t.lower() if fold else t
                                                           for t in tables}))  # fmt: skip
        spaces = None if schemas is None else tuple(sorted(set(schemas)))
        problems = []
        if spaces is not None and fold:
            problems.append("a SQLite database has no schemas: choose tables")
        if (chosen, spaces) != (None, None) and not (chosen or spaces):
            problems.append("choose at least one table")
        for t in chosen or ():
            if t not in can:
                hint = (
                    (" (name its schema, e.g. myschema." + t + ")")
                    if not fold and "." not in t
                    else ""
                )
                problems.append(f"{t} isn't usable on {name}: excluded, off, waiting for review, "
                                f"or not there{hint}")  # fmt: skip
        known = {t.schema_ for t in schema.tables}
        if not fold:
            problems += [f"no schema {s} on {name}" for s in spaces or () if s not in known]
        if problems:
            raise ConnectionProblem(problems)
        row = AccessRow(beat, name, chosen, spaces)
        narrowed = self._narrowed(row)
        # A chosen view over a table not chosen would show that table: it's left out, and said.
        lost = [t for t in chosen or () if t not in narrowed.usable]
        if lost:
            raise ConnectionProblem([f"{t} reads tables not chosen for {beat}: choose them too"
                                     for t in lost])  # fmt: skip
        if not any(narrowed.usable.values()):
            raise ConnectionProblem([f"nothing {beat} chose is usable on {name}"])
        # In a chosen schema but reading outside the choice: left out, and said, never silently.
        dropped = sorted(
            table_name(t) for t in schema.tables
            if t.schema_ in set(spaces or ()) and table_name(t) in can
            and table_name(t) not in narrowed.usable
        )  # fmt: skip
        notes = tuple(f"{t} is left out: it reads tables not chosen for {beat}" for t in dropped)
        narrowed = replace(narrowed, notes=notes)
        self._access.save(row, now)
        return narrowed

    def detach(self, name: str, beat: str) -> bool:
        return self._access.remove(beat, name)

    def beats(self, name: str) -> list[BeatAccess]:
        """The beats in this newsroom that use a connection, with what each can read now. A
        removed beat keeps its rows, to have them back if it comes back, but uses nothing."""
        here = self._beats()
        return [self._narrowed(r) for r in self._access.of_connection(name) if r.beat in here]

    def access(self, beat: str) -> list[BeatAccess]:
        """The connections a beat may use, with what it can read on each now."""
        if beat not in self._beats():
            return []
        return [self._narrowed(row) for row in self._access.of_beat(beat)]

    def _beats(self) -> set[str]:
        return set(BeatRecords(self._home.engine).slugs())

    def _narrowed(self, row: AccessRow) -> BeatAccess:
        settings, schema = self.get(row.connection), self.schema(row.connection)
        if schema is None:
            return BeatAccess(row.beat, row.connection, row.tables, {}, row.schemas)
        can = usable(schema, self.policy(row.connection), settings.kind, _only(row, schema))
        return BeatAccess(row.beat, row.connection, row.tables, can, row.schemas)

    def _runner(
        self,
        settings: Connection,
        timeout_seconds: float,
        policy: bool = True,
        access: AccessRow | None = None,
    ) -> Runner:
        name = settings.name
        # What the owner's policy leaves readable: nothing until sampling is on, nothing until
        # the structure has been read (ADR 0069). Without `policy`, for reading the catalog only.
        can: dict[str, list[str]] | None = None
        structure = None  # the read `can` comes from: Postgres runs only while it's current
        if policy:
            schema = self.schema(name)
            if schema is not None:
                # A beat's choice narrows the policy, never widens it, before the view rule
                # runs: a chosen view over a table not chosen goes too.
                only = _only(access, schema) if access is not None else None
                can = usable(schema, self.policy(name), settings.kind, only)
            else:
                can = {}
            structure = fingerprint(schema) if schema is not None else None
        if settings.kind == "sqlite":
            return SqliteRunner(Path(settings.path or ""), timeout_seconds=timeout_seconds,
                                usable=can)  # fmt: skip
        kind = _secret_kind(settings)
        secret = database_secret(self._home.root, name, kind) if kind else None
        if settings.secret == "url":
            if not secret:
                raise ConnectionProblem([f"{name}: its connection URL isn't saved"])
            return PostgresRunner(secret, timeout_seconds=timeout_seconds, usable=can,
                                  structure=structure)  # fmt: skip
        url = postgres_conninfo(
            settings.host or "", settings.database or "", settings.user or "", password=secret,
            port=settings.port, sslmode=settings.sslmode,
        )  # fmt: skip
        return PostgresRunner(url, timeout_seconds=timeout_seconds, usable=can,
                              structure=structure)  # fmt: skip

    def read_schema(
        self,
        name: str,
        now: datetime,
        timeout_seconds: float = DEFAULT_TIMEOUT,
        keep: bool = True,
    ) -> SchemaReport:
        """Read the connection's structure now and say what changed since the last kept read;
        keep it as the new baseline unless `keep` is False (looking isn't checking: only a
        check moves the baseline, and the first read always becomes it). ConnectionProblem,
        keeping nothing, if it can't be read."""
        try:
            # Structure only: the catalog, never the policy's tables, so no policy is needed.
            schema = self._runner(self.get(name), timeout_seconds, policy=False).read_schema()
        except QueryFailed as exc:
            raise ConnectionProblem([redact_database(self._home.root, str(exc))]) from exc
        with self._guard:  # a read kept, and its samples pruned, as one change
            before = self._reads.latest(name)
            printed = fingerprint(schema)
            changes = (
                None
                if before is None
                else schema_changes(DatabaseSchema.model_validate(before.snapshot), schema)
            )
            if changes and keep:
                self._hold_new_names(name, changes, now)
            # The baseline moves only when the structure did: a daily check doesn't grow history.
            if before is None or (keep and before.fingerprint != printed):
                if changes and self._dictionaries.get(name) is not None:
                    # Changed meanings back to inferred before the read is kept: if this fails,
                    # the read isn't kept either, and the next check finds the change again.
                    # Never a confirmed meaning left on a column that changed under it.
                    fold = self.get(name).kind == "sqlite"
                    self.change_dictionary(
                        name,
                        lambda d: flag_examples(after_change(d, changes, fold), changes, fold),
                        now,
                        retry=True,
                    )
                if changes and before is not None:
                    # Kept until the owner reviews it (ADR 0072), before the read moves the
                    # baseline: if this fails, the next check finds the change again; if the
                    # read fails after it, it's kept twice, never lost. Two processes checking
                    # at once may each keep it; reviewing clears both.
                    self._changes.add(name, now, before.fingerprint, printed, asdict(changes))
                snapshot = schema.model_dump(mode="json", by_alias=True)
                self._reads.add(SchemaRead(name, now, printed, snapshot))
                if changes:
                    self._drop_changed_samples(name, changes)
                self._prune_samples(name)  # a column gone, or waiting for review, has none
        return SchemaReport(schema, printed, changes)

    # Schema drift (ADR 0072): each change found, open until the owner reviews it.

    @staticmethod
    def described(change: StructureChange) -> list[str]:
        """A kept change in plain words: "retyped column members.ward"."""
        return SchemaChanges(**{k: list(v) for k, v in change.changes.items()}).described()

    def changes(self, name: str, open_only: bool = False) -> list[StructureChange]:
        """The changes found in the connection's structure, newest first."""
        self.get(name)
        return self._changes.history(name, open_only)

    def review_changes(self, name: str, now: datetime, through: int) -> list[StructureChange]:
        """The owner has looked at the open changes up to `through` (the newest id they were
        shown): those, now reviewed. One found since stays open."""
        self.get(name)
        seen = [c for c in self._changes.history(name, open_only=True) if c.id <= through]
        self._changes.review(name, now, through)
        return seen

    def touched(self, name: str) -> frozenset[str]:
        """What open changes touched, as the catalog names it (lower case on SQLite): every
        removed or changed table, and every removed, retyped or changed column. An added
        table or column touches nothing already asked: it waits for review before it's used
        (ADR 0069)."""
        fold = self.get(name).kind == "sqlite"
        found: set[str] = set()
        for change in self._changes.history(name, open_only=True):
            for kind in ("removed_tables", "changed_tables", "removed_columns",
                         "retyped_columns", "changed_columns"):  # fmt: skip
                found |= {n.lower() if fold else n for n in change.changes.get(kind, [])}
        return frozenset(found)

    def keys(self, name: str) -> list[Key]:
        """The connection's declared foreign keys, the only joins an answer may make."""
        schema = self.schema(name)
        if schema is None:
            return []
        fold = self.get(name).kind == "sqlite"

        def named(text: str) -> str:
            return text.lower() if fold else text

        return [(named(table_name(t)), tuple(fk.columns),
                 named(f"{fk.schema_}.{fk.table}" if fk.schema_ else fk.table),
                 tuple(fk.references))
                for t in schema.tables for fk in t.foreign_keys]  # fmt: skip

    # The owner's example claims with their SQL (ADR 0071): kept with the dictionary.

    def add_example(
        self, name: str, claim: str, sql: str, now: datetime, version: int | None = None
    ) -> Dictionary:
        """An example claim and the SQL that checks it, kept once the checker passes it as a
        plain answer over what the connection leaves usable: never one that writes, reads a
        hidden table or column, or could make up a value."""
        example = self._checked_example(name, claim, sql)

        def add(dictionary: Dictionary) -> Dictionary:
            kept = list(dictionary.examples or [])
            if any(e.claim.casefold() == example.claim.casefold() for e in kept):
                raise DictionaryError([f'"{example.claim[:80]}" is an example already'])
            return dictionary.model_copy(update={"examples": [*kept, example]})

        return self.change_dictionary(name, add, now, version)

    def remove_example(
        self, name: str, number: int, now: datetime, version: int | None = None
    ) -> Dictionary:
        """Forget the example at `number` (counted from 1, as listed)."""

        def remove(dictionary: Dictionary) -> Dictionary:
            kept = list(dictionary.examples or [])
            if not 1 <= number <= len(kept):
                raise DictionaryError([f"no example {number}: there are {len(kept)}"])
            del kept[number - 1]
            return dictionary.model_copy(update={"examples": kept})

        return self.change_dictionary(name, remove, now, version)

    def _checked_example(
        self, name: str, claim: str, sql: str, everything: bool = False
    ) -> Example:
        """Held to the checker over what the owner's policy leaves usable; with `everything`,
        over the whole structure (an example kept before a column was switched off)."""
        settings, schema = self.get(name), self.schema(name)
        if schema is None:
            raise ConnectionProblem(["its structure hasn't been read yet: newsroom connect check"])
        if not claim.strip() or not sql.strip():
            raise ConnectionProblem(["an example needs both a claim and its SQL"])
        policy = UsagePolicy(sampling=True) if everything else self.policy(name)
        can = usable(schema, policy, settings.kind)
        try:
            checked = check_query(sql, settings.kind, readable=can)
        except UnsafeQuery as exc:
            raise ConnectionProblem(list(exc.problems)) from exc
        if problems := made_up(checked.sql, settings.kind, self.keys(name)):
            raise ConnectionProblem(problems)
        return Example(claim=" ".join(claim.split()), sql=sql.strip(),
                       tables=sorted(checked.tables), reads=list(checked.reads))  # fmt: skip

    def policy(self, name: str) -> UsagePolicy:
        row = self._policies.get(name)
        return UsagePolicy(row.sampling, frozenset(row.excluded_tables),
                           frozenset(row.off_columns), frozenset(row.pending))  # fmt: skip

    def usage(self, name: str) -> Usage:
        """What the owner's policy leaves usable on this connection, and what it breaks."""
        settings, policy = self.get(name), self.policy(name)
        schema = self.schema(name)
        notes = []
        if schema is None:
            notes.append("its structure hasn't been read yet: newsroom connect check")
            return Usage(policy, {}, [], notes)
        can = usable(schema, policy, settings.kind)
        if not policy.sampling:
            notes.append("turn on sampling to use this connection: until then nothing is read")
        elif not any(can.values()):
            notes.append("nothing is usable: include a table, or switch a column on")
        if policy.pending:
            notes.append(_waiting(len(policy.pending)))
        return Usage(policy, can, broken_joins(schema, policy), notes)

    def set_recheck(self, name: str, on: bool, now: datetime) -> Connection:
        """Turn the nightly re-check of published stories' answers on or off (ADR 0072). Off
        unless the owner turns it on."""
        row = self._records.get(name)
        if row is None:
            raise ConnectionProblem([f"no connection {name!r}"])
        self._records.save(ConnectionRow(row.name, row.kind, {**row.settings, "recheck": on}),
                           now)  # fmt: skip
        return self.get(name)

    def set_sampling(self, name: str, on: bool, now: datetime) -> UsagePolicy:
        """Turn sampling on or off for the whole connection. Off, nothing is read. On only once
        its structure has been read: the owner sees every name before any is used."""
        self.get(name)
        if on and self.schema(name) is None:
            raise ConnectionProblem([f"{name}: read its structure first (newsroom connect check)"])
        row = self._policies.get(name)
        self._save_policy(replace(row, sampling=on, ever_sampled=row.ever_sampled or on), now)
        return self.policy(name)

    def exclude_table(self, name: str, table: str, now: datetime) -> UsagePolicy:
        """Exclude a table: never sampled, never queried, as if it didn't exist."""
        return self._choose(name, table, now, exclude=True)

    def include_table(self, name: str, table: str, now: datetime) -> UsagePolicy:
        return self._choose(name, table, now, exclude=False)

    def include_everything(self, name: str, now: datetime) -> UsagePolicy:
        """Every table included and every column switched back on, names waiting for review
        too: the owner's choice for the whole connection. Sampling itself stays as it is."""
        row = self._policies.get(name)
        self._save_policy(replace(row, excluded_tables=(), off_columns=(), pending=()), now)
        return self.policy(name)

    def switch_column(self, name: str, column: str, on: bool, now: datetime) -> UsagePolicy:
        """Switch a column's sampling on or off: off, it's never sampled and never queried."""
        row = self._policies.get(name)
        fold = self.get(name).kind == "sqlite"
        if not _among(column, (*row.off_columns, *row.pending), fold):  # kept: always clearable
            table, _, field_name = column.rpartition(".")
            found = self._table(name, table)
            named = next((c.name for c in found.columns
                          if (c.name.lower() == field_name.lower() if fold
                              else c.name == field_name)), None)  # fmt: skip
            if named is None:
                raise ConnectionProblem([f"no column {column} in its structure"])
            column = f"{table_name(found)}.{named}"  # as the catalog names it
        off = _without(row.off_columns, column, fold)
        if not on:
            off.add(column)
        pending = _without(row.pending, column, fold)  # a choice is a review
        self._save_policy(replace(row, off_columns=tuple(off), pending=tuple(pending)), now)
        return self.policy(name)

    def _choose(self, name: str, table: str, now: datetime, exclude: bool) -> UsagePolicy:
        row = self._policies.get(name)
        fold = self.get(name).kind == "sqlite"
        if not _among(table, (*row.excluded_tables, *row.pending), fold):  # kept: clearable
            table = table_name(self._table(name, table))  # as the catalog names it
        excluded = _without(row.excluded_tables, table, fold)
        if exclude:
            excluded.add(table)
        pending = _without(row.pending, table, fold)
        self._save_policy(replace(row, excluded_tables=tuple(excluded), pending=tuple(pending)),
                          now)  # fmt: skip
        return self.policy(name)

    def _table(self, name: str, table: str) -> Table:
        schema = self.schema(name)
        if schema is None:
            raise ConnectionProblem([f"{name}: read its structure first (newsroom connect check)"])
        fold = self.get(name).kind == "sqlite"  # SQLite ignores case in names

        def same(t: Table) -> bool:
            return table_name(t).lower() == table.lower() if fold else table_name(t) == table

        found = next((t for t in schema.tables if same(t)), None)
        if found is None:
            raise ConnectionProblem([f"no table {table} in its structure"])
        return found

    def _hold_new_names(self, name: str, changes: SchemaChanges, now: datetime) -> None:
        """Names found since sampling was turned on wait for the owner's review, unused: a
        renamed column is one of them, so no choice carries over to it unasked."""
        row = self._policies.get(name)
        if not row.ever_sampled:
            return  # nothing has been read yet: the owner looks at everything when turning it on
        new = set(changes.added_tables) | set(changes.added_columns)
        if new:
            self._save_policy(replace(row, pending=tuple(set(row.pending) | new)), now)

    # The data dictionary (ADR 0070): what each table and column means, inferred or confirmed.

    def dictionary(self, name: str) -> Dictionary:
        """The connection's dictionary as kept, or an empty one (version 0)."""
        self.get(name)
        kept = self._dictionaries.get(name)
        return empty(name) if kept is None else Dictionary.model_validate(kept[1])

    def change_dictionary(
        self,
        name: str,
        change: Callable[[Dictionary], Dictionary],
        now: datetime,
        version: int | None = None,
        retry: bool = False,
    ) -> Dictionary:
        """Make one change to the dictionary and keep it as the next version, exported to
        connections/<name>/dictionary.yaml. `version` is the one the change was made from: a
        save since is refused (StaleDictionary), never overwritten. With `retry`, a save made
        since by another process is read and the change made again on it (for a change that
        doesn't depend on what the owner saw: a schema change's)."""
        for _ in range(3 if retry else 1):
            with self._guard:
                current = self.dictionary(name)
                if version is not None and version != current.version:
                    raise StaleDictionary(name)
                try:
                    changed = change(current)
                    # Every limit the contract sets, checked before anything is kept
                    checked = Dictionary.model_validate(changed.model_dump(mode="json"))
                except DictionaryError as exc:
                    raise ConnectionProblem(list(exc.args[0])) from exc
                except ValidationError as exc:
                    raise ConnectionProblem([_said(exc)]) from exc
                saved = checked.model_dump(mode="json", exclude_none=True)
                if self._dictionaries.save(name, saved, current.version, now):
                    kept = self.dictionary(name)
                    self._export(kept)
                    return kept
        raise StaleDictionary(name)

    def _export(self, dictionary: Dictionary) -> None:
        """The file follows the row, which stays the truth: a file of a newer version is left
        alone (another process wrote it), and a file that can't be written is said, never a
        reason the save didn't happen."""
        path = self.dictionary_file(dictionary.connection)
        try:
            on_disk = yaml.safe_load(path.read_text()) if path.exists() else None
            if isinstance(on_disk, dict) and int(on_disk.get("version", 0)) > dictionary.version:
                return
        except (OSError, yaml.YAMLError, ValueError, TypeError):
            pass  # unreadable: written over
        try:
            _write_yaml(path, dictionary.model_dump(mode="json", exclude_none=True))
        except OSError as exc:
            _log.warning("%s: the dictionary was kept, but %s couldn't be written: %s",
                         dictionary.connection, path, exc)  # fmt: skip

    def dictionary_file(self, name: str) -> Path:
        return self._home.root / "connections" / name / "dictionary.yaml"

    def reinterpret_scope(self, name: str) -> dict[str, list[str]]:
        """What a reinterpretation run redrafts (ADR 0072): every table an open change touched
        (changed, or with a column added, removed, retyped or changed), and the tables a
        foreign key joins to one, both ways; of those, only what the owner's policy leaves
        usable now. A new table or column waits for review (ADR 0069), so it isn't here."""
        settings, schema = self.get(name), self.schema(name)
        if schema is None:
            return {}
        fold = settings.kind == "sqlite"

        def key(text: str) -> str:
            return text.lower() if fold else text

        touched: set[str] = set()
        gone: set[str] = set()  # a removed table isn't redrafted, but what joined it is
        for change in self._changes.history(name, open_only=True):
            touched |= {key(t) for t in change.changes.get("changed_tables", [])}
            gone |= {key(t) for t in change.changes.get("removed_tables", [])}
            for kind in ("added_columns", "removed_columns", "retyped_columns",
                         "changed_columns"):  # fmt: skip
                touched |= {key(c.rpartition(".")[0]) for c in change.changes.get(kind, [])}
        scope = set(touched)
        for table in schema.tables:
            here = key(table_name(table))
            for fk in table.foreign_keys:
                there = key(f"{fk.schema_}.{fk.table}" if fk.schema_ else fk.table)
                if here in touched:
                    scope.add(there)
                if there in touched or there in gone:
                    scope.add(here)
        can = usable(schema, self.policy(name), settings.kind)
        return {t: list(cols) for t, cols in can.items() if key(t) in scope and cols}

    def reinterpret(
        self, name: str, model: Model, now: datetime
    ) -> tuple[Dictionary, Described] | None:
        """Redraft the meanings an open change may have made wrong, and their neighbours'
        (ADR 0072): `draft_meanings` over `reinterpret_scope` only. A confirmed meaning is
        never overwritten, only given a suggestion beside it. None when nothing usable is in
        scope (nothing to redraft)."""
        if not self.policy(name).sampling:
            raise ConnectionProblem([f"{name}: turn on sampling first: meanings are drafted "
                                     "from what it holds"])  # fmt: skip
        scope = self.reinterpret_scope(name)
        if not scope:
            return None
        return self.draft_meanings(name, model, now, only=scope)

    def draft_meanings(
        self,
        name: str,
        model: Model,
        now: datetime,
        only: dict[str, list[str]] | None = None,
    ) -> tuple[Dictionary, Described]:
        """Have the model draft what each usable table and column means (`newsroom connect
        describe`), from the structure and the samples, sampling first if it has none. Only what
        the owner's policy leaves usable is shown to it; its draft is merged as inferred, and a
        confirmed meaning is never overwritten, only suggested beside (ADR 0070). With `only`,
        just those tables and columns (a reinterpretation run, ADR 0072)."""
        settings = self.get(name)
        schema = self.schema(name)
        policy = self.policy(name)
        if schema is None:
            raise ConnectionProblem([f"{name}: read its structure first (newsroom connect check)"])
        if not policy.sampling:
            raise ConnectionProblem([f"{name}: turn on sampling first: meanings are drafted "
                                     "from what it holds"])  # fmt: skip
        can = _narrowed(usable(schema, policy, settings.kind), only)
        if not any(can.values()):
            raise ConnectionProblem([f"{name}: nothing is usable: include a table, or switch a "
                                     "column on"])  # fmt: skip
        kept = self.samples(name)
        fold = settings.kind == "sqlite"
        have = {(c.table, c.column) for c in kept[1].columns} if kept else set()
        unsampled = any((t, c) not in have for t, cs in can.items() for c in cs)
        # A usable column with no sample yet (new, or switched back on): sample again first
        taken = kept[1] if kept else None
        if unsampled:
            try:
                taken = self.take_samples(name, now)
            except ConnectionProblem:
                if taken is None:
                    raise
                _log.warning("%s: couldn't sample again; drafting from the last samples", name)
        drafter = SchemaDescriber(model, load_prompt("describe-schema"))
        described = drafter.describe(name, settings.kind, schema, can, taken,
                                     self.dictionary(name))  # fmt: skip

        def merge(d: Dictionary) -> Dictionary:
            # The model's call can take minutes: what it drafted is held to the structure and
            # the policy as they are now, under the lock, so nothing removed or hidden since
            # gets a meaning.
            now_schema, now_policy = self.schema(name), self.policy(name)
            now_can = usable(now_schema, now_policy, settings.kind) if now_schema else {}
            return merge_draft(d, _within(described.draft, _narrowed(now_can, only), fold), fold)

        merged = self.change_dictionary(name, merge, now, retry=True)
        return merged, described

    def describe(
        self,
        name: str,
        target: str,
        now: datetime,
        version: int | None = None,
        **values: Any,
    ) -> Dictionary:
        """The owner's own meaning for `table` or `table.column`: confirmed."""

        def change(d: Dictionary) -> Dictionary:
            table, column, fold = self._target(name, target)  # under the lock: as it is now
            return edit(d, table, column, fold, **values)

        return self.change_dictionary(name, change, now, version)

    def confirm_meaning(
        self, name: str, target: str, now: datetime, version: int | None = None
    ) -> Dictionary:
        def change(d: Dictionary) -> Dictionary:
            table, column, fold = self._target(name, target)
            return confirm(d, table, column, fold)

        return self.change_dictionary(name, change, now, version)

    def settle_suggestion(
        self, name: str, target: str, take: bool, now: datetime, version: int | None = None
    ) -> Dictionary:
        """Accept a suggested redraft of a confirmed meaning, or keep the meaning as it is."""
        settle = accept if take else dismiss

        def change(d: Dictionary) -> Dictionary:
            table, column, fold = self._target(name, target)
            return settle(d, table, column, fold)

        return self.change_dictionary(name, change, now, version)

    def import_dictionary(self, name: str, path: Path, now: datetime) -> Dictionary:
        """Read a dictionary file back (one reviewed in git, say), states as it says. Every
        name in it must be in the connection's structure, once; it's kept by the catalog's
        names; and nothing confirmed may say nothing."""
        try:
            loaded = Dictionary.model_validate(yaml.safe_load(path.read_text()))
        except ValidationError as exc:
            raise ConnectionProblem([f"{path}: {_said(exc)}"]) from exc
        except (OSError, yaml.YAMLError) as exc:
            raise ConnectionProblem([f"{path}: {str(exc).splitlines()[0]}"]) from exc
        if loaded.connection != name:
            raise ConnectionProblem([f"{path} is the dictionary of {loaded.connection}, "
                                     f"not {name}"])  # fmt: skip
        fold = self.get(name).kind == "sqlite"

        def key(text: str) -> str:
            return text.lower() if fold else text

        problems: list[str] = []
        seen_tables: set[str] = set()
        for table in loaded.tables:
            try:
                found = self._table(name, table.name)
            except ConnectionProblem as exc:
                problems += exc.problems
                continue
            table.name = table_name(found)  # as the catalog names it
            if key(table.name) in seen_tables:
                problems.append(f"{table.name} is in it twice")
            seen_tables.add(key(table.name))
            if table.state == "confirmed" and not said(table):
                problems.append(f"{table.name} is confirmed but says nothing")
            have = {key(c.name): c.name for c in found.columns}
            seen_columns: set[str] = set()
            for column in table.columns:
                where = f"{table.name}.{column.name}"
                if key(column.name) not in have:
                    problems.append(f"no column {where} in its structure")
                    continue
                column.name = have[key(column.name)]
                if key(column.name) in seen_columns:
                    problems.append(f"{where} is in it twice")
                seen_columns.add(key(column.name))
                if column.state == "confirmed" and not said(column):
                    problems.append(f"{where} is confirmed but says nothing")
        examples: list[Example] = []
        for n, example in enumerate(loaded.examples or [], 1):
            try:  # each held to the checker again: a file can say anything
                checked = self._checked_example(name, example.claim, example.sql)
            except ConnectionProblem:
                try:  # safe over the structure, but reads what the owner switched off since
                    checked = self._checked_example(name, example.claim, example.sql, True)
                except ConnectionProblem as exc:
                    problems += [f"example {n}: {p}" for p in exc.problems]
                    continue
                checked.flag = "it reads what this connection doesn't leave usable now"
            if any(e.claim.casefold() == checked.claim.casefold() for e in examples):
                problems.append(f'example {n}: "{checked.claim[:80]}" is in it twice')
            examples.append(checked)
        if problems:
            raise ConnectionProblem(problems)
        # A file that says nothing of examples (meanings only, or written before them) keeps
        # the ones saved: only a file that lists examples replaces them
        return self.change_dictionary(
            name,
            lambda d: loaded.model_copy(update={
                "version": d.version,
                "examples": d.examples if loaded.examples is None else examples,
            }),
            now,
        )  # fmt: skip

    def _target(self, name: str, target: str) -> tuple[str, str | None, bool]:
        """`table` or `table.column` (`schema.table.column` on Postgres), as the catalog names
        them; a whole table name wins over a table and a column."""
        fold = self.get(name).kind == "sqlite"
        try:
            return table_name(self._table(name, target)), None, fold
        except ConnectionProblem:
            pass
        table, _, column = target.rpartition(".")
        if not table:
            raise ConnectionProblem([f"no table {target} in its structure"])
        found = self._table(name, table)
        named = next((c.name for c in found.columns
                      if (c.name.lower() == column.lower() if fold else c.name == column)),
                     None)  # fmt: skip
        if named is None:
            raise ConnectionProblem([f"no column {target} in its structure"])
        return table_name(found), named, fold

    def _save_policy(self, row: PolicyRow, now: datetime) -> None:
        with self._guard:
            self._policies.save(row, now)
            self._prune_samples(name=row.connection)

    def take_samples(
        self, name: str, now: datetime, timeout_seconds: float = DEFAULT_TIMEOUT
    ) -> DatabaseSamples:
        """Sample every usable column (ADR 0069): a few distinct values, and min and max for
        numbers and dates, through the checker and the runner with the owner's policy. Kept as
        the connection's samples, replacing the last. ConnectionProblem while there's nothing
        to sample: no structure read, sampling off, or nothing usable."""
        settings = self.get(name)
        schema = self.schema(name)
        if schema is None:
            raise ConnectionProblem([f"{name}: read its structure first (newsroom connect check)"])
        policy = self.policy(name)
        if not policy.sampling:
            raise ConnectionProblem([f"{name}: sampling is off (newsroom connect sampling "
                                     f"{name} on)"])  # fmt: skip
        can = usable(schema, policy, settings.kind)
        if not any(can.values()):
            raise ConnectionProblem([f"{name}: nothing is usable: include a table, or switch a "
                                     "column on"])  # fmt: skip
        try:
            taken = take_samples(
                self._runner(settings, timeout_seconds), schema, can, settings.kind
            )
        except QueryFailed as exc:  # unreachable, or changed: the last samples stay as they were
            raise ConnectionProblem([redact_database(self._home.root, str(exc))]) from exc
        for column in taken.columns:  # what a database says can hold its password or URL
            if column.failed:
                column.failed = redact_database(self._home.root, column.failed)
        if taken.columns and all(c.failed for c in taken.columns):
            raise ConnectionProblem([f"{name}: no column could be sampled: "
                                     f"{taken.columns[0].failed}"])  # fmt: skip
        # The last check and the save under the lock every change of the owner's takes: a
        # change lands before the filter, which sees it, or after the save, whose prune drops
        # what it hid. Never stored, not even briefly; never for a connection since removed.
        with self._guard:
            if name not in self.names():
                raise ConnectionProblem([f"{name} was removed while it was sampled"])
            latest = self._reads.latest(name)
            if latest is None or latest.fingerprint != taken.fingerprint:
                raise ConnectionProblem([f"{name}: its structure changed while it was sampled: "
                                         "sample it again"])  # fmt: skip
            # The owner may have hidden something while it ran: never stored, not even briefly.
            taken = self._usable_only(name, taken)
            self._samples.save(SampleRow(name, now, taken.model_dump(mode="json")))
            self._prune_samples(name)
        kept = self.samples(name)
        return kept[1] if kept else taken.model_copy(update={"columns": []})

    def samples(self, name: str) -> tuple[datetime, DatabaseSamples] | None:
        """When the connection was last sampled, and its samples of what's usable now."""
        kept = self._samples.get(name)
        if kept is None:
            return None
        taken = DatabaseSamples.model_validate(kept.samples)
        return kept.taken, self._usable_only(name, taken)

    def _usable_only(self, name: str, taken: DatabaseSamples) -> DatabaseSamples:
        schema = self.schema(name)
        can = usable(schema, self.policy(name), self.get(name).kind) if schema else {}
        kept = [c for c in taken.columns if c.column in can.get(c.table, ())]
        return taken.model_copy(update={"columns": kept})

    def _drop_changed_samples(self, name: str, changes: SchemaChanges) -> None:
        """A column retyped or changed, or a table whose kind, keys or reads changed, keeps its
        name but not its meaning: its samples are of what it was, so they go."""
        kept = self._samples.get(name)
        if kept is None:
            return
        fold = self.get(name).kind == "sqlite"

        def key(text: str) -> str:
            return text.lower() if fold else text

        columns = {key(c) for c in (*changes.retyped_columns, *changes.changed_columns)}
        tables = {key(t) for t in changes.changed_tables}
        taken = DatabaseSamples.model_validate(kept.samples)
        left = [
            c
            for c in taken.columns
            if c.table not in tables and f"{c.table}.{key(c.column)}" not in columns
        ]
        if len(left) < len(taken.columns):
            update = taken.model_copy(update={"columns": left})
            self._samples.save(replace(kept, samples=update.model_dump(mode="json")))

    def _prune_samples(self, name: str) -> None:
        """Drop the samples of whatever the policy no longer leaves usable: a column switched
        off, a table excluded, sampling turned off. They're the owner's values, not kept
        past their use."""
        kept = self._samples.get(name)
        if kept is None:
            return
        taken = DatabaseSamples.model_validate(kept.samples)
        left = self._usable_only(name, taken)
        if not left.columns:
            self._samples.forget(name)
        elif len(left.columns) < len(taken.columns):
            self._samples.save(replace(kept, samples=left.model_dump(mode="json")))

    def read_at(self, name: str) -> datetime | None:
        """When the connection's structure was last kept, or None if it never was."""
        read = self._reads.latest(name)
        return None if read is None else read.taken

    def schema(self, name: str) -> DatabaseSchema | None:
        """The connection's structure as last read, or None if it never was."""
        read = self._reads.latest(name)
        return None if read is None else DatabaseSchema.model_validate(read.snapshot)

    def test(self, name: str, timeout_seconds: float = DEFAULT_TIMEOUT) -> DatabaseCheck:
        """Open the connection, list what it holds (its structure, never a value), and say why
        it could write if it could (Postgres can tell; a SQLite file is opened read-only
        whatever its permissions)."""
        notes = []
        try:
            settings = self.get(name)
            kind = _secret_kind(settings)
            if kind and database_secret_from_environment(name, kind):
                notes.append(
                    f"its {kind} comes from the environment, which wins over the saved one"
                )
            runner = self._runner(settings, timeout_seconds, policy=False)
            seen = runner.read_schema()
            problems = runner.write_access() if isinstance(runner, PostgresRunner) else []
        except (QueryFailed, ConnectionProblem) as exc:
            reason = redact_database(self._home.root, str(exc))
            return DatabaseCheck(ok=False, problems=[reason], notes=notes)
        tables = sorted(table_name(t) for t in seen.tables)
        return DatabaseCheck(ok=not problems, problems=problems, tables=tables, notes=notes)


def _said(exc: ValidationError) -> str:
    """A validation error in plain words: where, and what's wrong."""
    first = exc.errors()[0]
    where = ".".join(str(part) for part in first.get("loc", ()))
    return f"{where}: {first.get('msg', 'not valid')}" if where else str(first.get("msg"))


def _write_yaml(path: Path, data: dict[str, Any]) -> None:
    """Atomically: a temp file beside it, then renamed over it, so a reader never sees half."""
    path.parent.mkdir(parents=True, exist_ok=True)
    text = yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=1_000_000)
    fd, temp = tempfile.mkstemp(dir=path.parent, prefix=".dictionary.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as out:
            out.write(text)
            out.flush()
            os.fsync(out.fileno())
        os.replace(temp, path)
    except BaseException:
        Path(temp).unlink(missing_ok=True)
        raise


def _waiting(n: int) -> str:
    if n == 1:
        return "1 new name waits for review before it is used"
    return f"{n} new names wait for review before they are used"


def _narrowed(can: dict[str, list[str]], only: dict[str, list[str]] | None) -> dict[str, list[str]]:
    """What's usable, kept to `only` when given (both keyed as the checker reads them)."""
    if only is None:
        return can
    kept = {t: set(cols) for t, cols in only.items()}
    return {t: [c for c in cols if c in kept[t]] for t, cols in can.items() if kept.get(t)}


def _within(draft: Dictionary, can: dict[str, list[str]], fold: bool) -> Dictionary:
    """The draft's tables and columns that are usable now (keys as the checker reads them)."""

    def key(text: str) -> str:
        return text.lower() if fold else text

    tables = []
    for table in draft.tables:
        columns = {key(c) for c in can.get(key(table.name), ())}
        if not columns:
            continue
        kept = [c for c in table.columns if key(c.name) in columns]
        tables.append(table.model_copy(update={"columns": kept}))
    return draft.model_copy(update={"tables": tables})


def _among(name: str, names: tuple[str, ...], fold: bool) -> bool:
    """Whether a name is among kept ones: in any case on SQLite, which ignores case."""
    return name.lower() in {n.lower() for n in names} if fold else name in names


def _without(names: tuple[str, ...], name: str, fold: bool) -> set[str]:
    """The kept names but this one, in any case on SQLite."""
    return {n for n in names if (n.lower() != name.lower() if fold else n != name)}


def _only(row: AccessRow, schema: DatabaseSchema) -> frozenset[str] | None:
    """The tables a beat chose, now: its tables, and every table now in its schemas."""
    if row.tables is None and row.schemas is None:
        return None
    spaces = set(row.schemas or ())
    return frozenset(row.tables or ()) | {table_name(t) for t in schema.tables
                                          if t.schema_ in spaces}  # fmt: skip


def needs_read_only_user(settings: Connection) -> bool:
    """A Postgres login the owner names, for which the SQL that makes a read-only user helps."""
    return settings.kind == "postgres" and settings.secret != "url"


def where(settings: Connection) -> str:
    """Where a connection reads from, in plain words, without its secret."""
    if settings.kind == "sqlite":
        return settings.path or ""
    if settings.secret == "url":
        return "a connection URL"
    return f"{settings.user}@{settings.host}:{settings.port or 5432}/{settings.database}"


def read_only_role_sql(settings: Connection, schemas: tuple[str, ...] = ("public",)) -> str:
    """The SQL an owner can run, as an admin, to make the read-only user this connection asks
    for: it can connect and read, and nothing else. Names are quoted as identifiers; the two
    steps that depend on the owner's own setup are written out as comments to fill in."""
    user = _identifier(settings.user or "newsroom_reader")
    database = _identifier(settings.database or "your_database")
    lines = [
        f"CREATE ROLE {user} LOGIN;",
        "-- Then set its password at psql's prompt, kept out of logs and history:",
        f"-- \\password {user}",
        f"GRANT CONNECT ON DATABASE {database} TO {user};",
    ]
    for schema in map(_identifier, schemas):
        lines += [
            f"GRANT USAGE ON SCHEMA {schema} TO {user};",
            f"GRANT SELECT ON ALL TABLES IN SCHEMA {schema} TO {user};",
            "-- Tables made later: run as (or FOR ROLE) the role that creates them:",
            f"-- ALTER DEFAULT PRIVILEGES FOR ROLE your_app_role IN SCHEMA {schema} "
            f"GRANT SELECT ON TABLES TO {user};",
        ]
    lines += [
        f"ALTER ROLE {user} SET default_transaction_read_only = on;",
        "-- On Postgres 14 and older every role can create in public, and Test will say so.",
        "-- If nothing else relies on that: REVOKE CREATE ON SCHEMA public FROM PUBLIC;",
    ]
    return "\n".join(lines)


def _same_server(saved: ConnectionRow, settings: Connection) -> bool:
    """The same kind, secret and server as the saved connection: the database on it may differ."""
    keys = ("secret", "host", "port", "user", "sslmode")
    before = {k: saved.settings.get(k) for k in keys}
    after = {k: getattr(settings, k) for k in keys}
    return saved.kind == settings.kind and before == after


def _identifier(name: str) -> str:
    """A name as SQL reads it, always quoted: a reserved word (user, order) is a name too, and
    a quote in it can't add SQL."""
    return '"' + name.replace('"', '""') + '"'


def check_connection(settings: Connection, secret: str | None, asking: bool = False) -> Connection:
    """The connection with a SQLite path made whole, or ConnectionProblem with every reason.
    With `asking`, the secret is still to be asked for: everything else is checked first."""
    problems = []
    given = settings.model_dump(exclude_none=True)
    if settings.kind == "sqlite":
        extra = sorted(k for k in (*_POSTGRES_FIELDS, "secret") if k in given)
        if extra:
            problems.append(f"a SQLite connection takes only a path, not {', '.join(extra)}")
        if not settings.path:
            problems.append("path: give the SQLite database file")
        else:
            path = Path(settings.path).expanduser().resolve()
            if not path.is_file():
                problems.append(f"path: no database file at {path}")
            settings = settings.model_copy(update={"path": str(path)})
    elif settings.secret == "url":
        extra = sorted(k for k in (*_POSTGRES_FIELDS, "path") if k in given)
        if extra:
            problems.append(f"the URL holds where to connect: leave out {', '.join(extra)}")
        if not secret and not asking:
            problems.append("give the connection URL (postgresql://user:password@host/db)")
        elif secret and not secret.startswith(("postgresql://", "postgres://")):
            problems.append("the connection URL must start postgresql:// or postgres://")
    else:
        if settings.path:
            problems.append("a Postgres connection takes no path")
        problems += [f"{key}: give the database's {key}" for key in ("host", "database", "user")
                     if not getattr(settings, key)]  # fmt: skip
    if problems:
        raise ConnectionProblem(problems)
    return settings


def _secret_kind(settings: Connection) -> SecretKind | None:
    if settings.kind == "sqlite":
        return None
    kind: Literal["password", "url"] = "url" if settings.secret == "url" else "password"
    return kind
