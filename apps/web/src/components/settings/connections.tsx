"use client";

import Link from "next/link";
import { useId, useState } from "react";
import { toast } from "sonner";
import { Dot, SectionHead } from "@/components/editorial";
import { Problem } from "@/components/problem";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group";
import { Skeleton } from "@/components/ui/skeleton";
import { addConnection, listConnections, removeConnection, testConnection } from "@/lib/api";
import type { DatabaseCheck, DatabaseConnection } from "@/lib/api-types";
import { type ConnectionDraft, draftOf, draftProblem, EMPTY_DRAFT, toAdd } from "@/lib/connections";
import { asApiError, useLoad } from "@/lib/load";

/**
 * Connections on Settings (docs/memory.md Part 5; ADR 0068): the databases the newsroom reads,
 * read-only. Each row says where it reads from and, once tested, whether it's safe to use. A
 * password or URL is typed once and never shown again, not even in part.
 */
export function ConnectionsSection() {
  const [reload, setReload] = useState(0);
  // A reload keeps the list on screen, so a form being typed in never closes under it.
  const loaded = useLoad(listConnections, [], reload);
  const [checks, setChecks] = useState<Record<string, DatabaseCheck>>({});
  const [editing, setEditing] = useState<{
    draft: ConnectionDraft;
    saved: boolean;
    secretSaved: boolean;
    key: number;
  } | null>(null);
  const open = (draft: ConnectionDraft, saved: boolean, secretSaved = false) => {
    setRoleSql(null);
    // a fresh form each time
    setEditing((was) => ({ draft, saved, secretSaved, key: (was?.key ?? 0) + 1 }));
  };
  const [roleSql, setRoleSql] = useState<string | null>(null);
  const id = useId();

  return (
    <section aria-labelledby={id} className="mt-10">
      <SectionHead id={id} label="Connections" />
      <p className="mt-2 text-footnote text-muted-foreground">
        Databases the newsroom reads to check facts and research stories. Read-only: ask for a
        read-only user, and the newsroom refuses anything but reading.
      </p>
      {loaded.state === "loading" ? (
        <div
          role="status"
          aria-busy="true"
          aria-label="Loading"
          className="mt-4 flex flex-col gap-3"
        >
          <Skeleton className="h-5 w-48" />
          <Skeleton className="h-4 w-80 max-w-full" />
        </div>
      ) : null}
      {loaded.state === "error" ? (
        <div className="mt-4">
          <Problem error={loaded.error} retry={() => setReload((n) => n + 1)} />
        </div>
      ) : null}
      {loaded.state === "ready" ? (
        <>
          {loaded.value.length === 0 && !editing ? (
            <p className="hairline py-4 text-body text-muted-foreground">No connections yet.</p>
          ) : null}
          {loaded.value.map((connection) => (
            <ConnectionRow
              key={connection.settings.name}
              connection={connection}
              check={checks[connection.settings.name]}
              onChecked={(check) =>
                setChecks((all) => ({ ...all, [connection.settings.name]: check }))
              }
              onEdit={() => open(draftOf(connection.settings), true, connection.secret_saved)}
              onRemoved={() => {
                // A form open on what was removed would bring it back without its password.
                setEditing((was) =>
                  was?.saved && was.draft.name === connection.settings.name ? null : was,
                );
                setReload((n) => n + 1);
              }}
            />
          ))}
          {editing ? (
            <ConnectionForm
              key={editing.key}
              draft={editing.draft}
              saved={editing.saved}
              secretSaved={editing.secretSaved}
              taken={editing.saved ? [] : loaded.value.map((c) => c.settings.name)}
              onCancel={() => setEditing(null)}
              onSaved={(name, check, sql) => {
                setChecks((all) => ({ ...all, [name]: check }));
                setRoleSql(sql);
                setEditing(null);
                setReload((n) => n + 1);
              }}
            />
          ) : (
            <div className="flex py-4">
              <Button type="button" variant="ghost" onClick={() => open(EMPTY_DRAFT, false)}>
                Add a connection
              </Button>
            </div>
          )}
          {roleSql ? <RoleSql sql={roleSql} /> : null}
        </>
      ) : null}
    </section>
  );
}

function ConnectionRow({
  connection,
  check,
  onChecked,
  onEdit,
  onRemoved,
}: {
  connection: DatabaseConnection;
  check: DatabaseCheck | undefined;
  onChecked: (check: DatabaseCheck) => void;
  onEdit: () => void;
  onRemoved: () => void;
}) {
  const name = connection.settings.name;
  const [busy, setBusy] = useState(false);
  const [confirming, setConfirming] = useState(false);

  async function test() {
    setBusy(true);
    try {
      onChecked(await testConnection(name));
    } catch (failure) {
      toast.error(asApiError(failure).message);
    } finally {
      setBusy(false);
    }
  }

  async function remove() {
    setBusy(true);
    try {
      await removeConnection(name);
      const what = connection.settings.kind === "postgres" ? ", with its saved password" : "";
      toast(`${name} removed${what}.`);
      onRemoved();
    } catch (failure) {
      toast.error(asApiError(failure).message);
      setBusy(false);
    }
  }

  return (
    <div className="hairline grid grid-cols-1 gap-3 py-4 md:grid-cols-[minmax(0,1fr)_auto] md:gap-10">
      <div className="flex min-w-0 flex-col gap-1">
        <p className="text-body font-medium">
          {name}{" "}
          <span className="font-normal text-muted-foreground">
            · {connection.settings.kind === "sqlite" ? "SQLite" : "Postgres"}
          </span>
        </p>
        <p className="break-all text-footnote text-muted-foreground">{connection.where}</p>
        <p className="text-footnote text-muted-foreground">
          {connection.beats.length
            ? `Used by ${connection.beats.join(", ")}`
            : "No beat uses it yet"}
        </p>
        {check ? <CheckLines check={check} /> : null}
      </div>
      <div className="flex items-start gap-2">
        <Button asChild size="sm" variant="default">
          <Link
            href={`/settings/connection?name=${encodeURIComponent(name)}`}
            aria-label={`Open ${name}: its tables, sampling and beats`}
          >
            Open
          </Link>
        </Button>
        <Button type="button" size="sm" variant="ghost" disabled={busy} onClick={test}>
          {busy && !confirming ? "Testing…" : "Test"}
        </Button>
        <Button type="button" size="sm" variant="ghost" disabled={busy} onClick={onEdit}>
          Change
        </Button>
        {confirming ? (
          <Button
            type="button"
            size="sm"
            variant="destructive"
            disabled={busy}
            onClick={remove}
            aria-label={`Remove ${name} and its saved password`}
          >
            Remove {name}?
          </Button>
        ) : null}
        {confirming ? (
          <Button
            type="button"
            size="sm"
            variant="ghost"
            disabled={busy}
            onClick={() => setConfirming(false)}
          >
            Keep it
          </Button>
        ) : (
          <Button
            type="button"
            size="sm"
            variant="ghost"
            disabled={busy}
            onClick={() => setConfirming(true)}
            aria-label={`Remove ${name}`}
          >
            Remove
          </Button>
        )}
      </div>
    </div>
  );
}

function CheckLines({ check }: { check: DatabaseCheck }) {
  const tables = check.tables.length;
  return (
    <div role="status" className="mt-1 flex flex-col gap-1 text-footnote">
      <p className="flex items-center gap-2">
        <Dot tone={check.ok ? "verified" : "blocked"} />
        {check.ok ? (
          <span>
            Connected, read-only · sees {tables} {tables === 1 ? "table" : "tables"}
          </span>
        ) : (
          <span className="text-status-blocked-text">Not safe to use yet</span>
        )}
      </p>
      {check.problems.map((problem, i) => (
        // biome-ignore lint/suspicious/noArrayIndexKey: the same words can come twice
        <p key={i} className="text-status-blocked-text">
          {problem}
        </p>
      ))}
      {check.notes.map((note, i) => (
        // biome-ignore lint/suspicious/noArrayIndexKey: the same words can come twice
        <p key={i} className="text-muted-foreground">
          {note}
        </p>
      ))}
    </div>
  );
}

function ConnectionForm({
  draft: start,
  saved,
  secretSaved,
  taken,
  onCancel,
  onSaved,
}: {
  draft: ConnectionDraft;
  saved: boolean;
  secretSaved: boolean;
  taken: string[];
  onCancel: () => void;
  onSaved: (name: string, check: DatabaseCheck, roleSql: string | null) => void;
}) {
  const [draft, setDraft] = useState(start);
  const [busy, setBusy] = useState(false);
  const [refusal, setRefusal] = useState<string | null>(null);
  const set = (patch: Partial<ConnectionDraft>) => setDraft((d) => ({ ...d, ...patch }));
  const problem = draftProblem(draft, taken, saved);
  const id = useId();

  async function save() {
    if (problem || busy) return;
    setBusy(true);
    setRefusal(null);
    try {
      const added = await addConnection(toAdd(draft));
      toast(`${added.connection.settings.name} saved.`);
      onSaved(added.connection.settings.name, added.check, added.role_sql ?? null);
    } catch (failure) {
      const error = asApiError(failure);
      if (error.unreachable) toast.error(error.message);
      else setRefusal(error.message);
    } finally {
      setBusy(false);
    }
  }

  const secretLabel = draft.byUrl ? "Connection URL" : "Password";
  return (
    <form
      aria-label={saved ? `Change ${start.name}` : "Add a connection"}
      className="hairline flex flex-col gap-4 py-4"
      onSubmit={(event) => {
        event.preventDefault();
        void save();
      }}
    >
      <Field id={`${id}-name`} label="Name" help="a-z, 0-9 and _, like mma">
        <Input
          id={`${id}-name`}
          value={draft.name}
          maxLength={40}
          autoCapitalize="off"
          spellCheck={false}
          readOnly={saved}
          onChange={(event) => set({ name: event.target.value })}
        />
      </Field>
      <RadioGroup
        aria-label="Kind of database"
        value={draft.kind}
        onValueChange={(kind) => set({ kind: kind as ConnectionDraft["kind"] })}
        className="flex flex-row gap-6"
        disabled={busy}
      >
        {(["sqlite", "postgres"] as const).map((kind) => (
          <div key={kind} className="flex items-center gap-3">
            <RadioGroupItem id={`${id}-${kind}`} value={kind} />
            <label htmlFor={`${id}-${kind}`} className="text-body">
              {kind === "sqlite" ? "A SQLite file" : "Postgres"}
            </label>
          </div>
        ))}
      </RadioGroup>
      {draft.kind === "sqlite" ? (
        <Field
          id={`${id}-path`}
          label="File"
          help="The database file on this machine. Opened read-only, never created."
        >
          <Input
            id={`${id}-path`}
            value={draft.path}
            placeholder="/data/mma.db"
            spellCheck={false}
            onChange={(event) => set({ path: event.target.value })}
            disabled={busy}
          />
        </Field>
      ) : (
        <>
          <RadioGroup
            aria-label="How to connect"
            value={draft.byUrl ? "url" : "fields"}
            onValueChange={(how) => set({ byUrl: how === "url", secret: "" })}
            className="flex flex-row gap-6"
            disabled={busy}
          >
            <div className="flex items-center gap-3">
              <RadioGroupItem id={`${id}-fields`} value="fields" />
              <label htmlFor={`${id}-fields`} className="text-body">
                Host, database and user
              </label>
            </div>
            <div className="flex items-center gap-3">
              <RadioGroupItem id={`${id}-url`} value="url" />
              <label htmlFor={`${id}-url`} className="text-body">
                A connection URL
              </label>
            </div>
          </RadioGroup>
          {draft.byUrl ? null : (
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              {(
                [
                  ["host", "Host", "db.example.com"],
                  ["port", "Port", "5432"],
                  ["database", "Database", "mma"],
                  ["user", "User", "newsroom_reader"],
                ] as const
              ).map(([key, label, placeholder]) => (
                <Field key={key} id={`${id}-${key}`} label={label}>
                  <Input
                    id={`${id}-${key}`}
                    value={draft[key]}
                    placeholder={placeholder}
                    autoCapitalize="off"
                    spellCheck={false}
                    inputMode={key === "port" ? "numeric" : undefined}
                    onChange={(event) => set({ [key]: event.target.value })}
                    disabled={busy}
                  />
                </Field>
              ))}
            </div>
          )}
          <Field
            id={`${id}-secret`}
            label={secretLabel}
            help={
              saved && secretSaved
                ? "Saved privately and never shown again. Leave it blank to keep the saved one."
                : "Saved privately in your newsroom's folder and never shown again."
            }
          >
            <Input
              id={`${id}-secret`}
              type="password"
              autoComplete="new-password"
              spellCheck={false}
              value={draft.secret}
              placeholder={draft.byUrl ? "postgresql://user:password@host/db" : ""}
              onChange={(event) => set({ secret: event.target.value })}
              disabled={busy}
            />
          </Field>
        </>
      )}
      <div className="flex items-center gap-3">
        <Button type="submit" variant="prominent" disabled={busy || problem !== null}>
          {busy ? "Saving and testing…" : "Save and test"}
        </Button>
        <Button type="button" variant="ghost" disabled={busy} onClick={onCancel}>
          Cancel
        </Button>
      </div>
      <div role="status" className="text-footnote">
        {problem && (draft.name || draft.path || draft.host) ? (
          <p className="text-muted-foreground">{problem}</p>
        ) : null}
        {refusal ? <p className="text-status-blocked-text">{refusal}</p> : null}
      </div>
    </form>
  );
}

function Field({
  id,
  label,
  help,
  children,
}: {
  id: string;
  label: string;
  help?: string;
  children: React.ReactNode;
}) {
  return (
    <div className="flex min-w-0 flex-col gap-1">
      <label htmlFor={id} className="text-body font-medium">
        {label}
      </label>
      {help ? <p className="text-footnote text-muted-foreground">{help}</p> : null}
      {children}
    </div>
  );
}

/** The SQL that makes the read-only user the connection asks for, to copy and run as an admin. */
function RoleSql({ sql }: { sql: string }) {
  return (
    <div className="hairline flex flex-col gap-2 py-4">
      <p className="text-body font-medium">Make a read-only user</p>
      <p className="text-footnote text-muted-foreground">
        Run this as an admin on the database. Test says when the user could still write.
      </p>
      <pre className="overflow-x-auto rounded-group bg-muted p-4 text-footnote">{sql}</pre>
      <div className="flex">
        <Button
          type="button"
          size="sm"
          variant="ghost"
          onClick={() =>
            navigator.clipboard.writeText(sql).then(
              () => toast("Copied."),
              () => toast.error("Couldn't copy: select the text instead."),
            )
          }
        >
          Copy
        </Button>
      </div>
    </div>
  );
}
