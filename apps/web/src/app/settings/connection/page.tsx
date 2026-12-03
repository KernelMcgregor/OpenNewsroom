"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { type ReactNode, Suspense, useEffect, useId, useState } from "react";
import { toast } from "sonner";
import { ChangesSection } from "@/components/connection/changes";
import { Diagram } from "@/components/connection/diagram";
import { ExamplesSection } from "@/components/connection/examples";
import {
  type Change,
  ColumnMeaningLine,
  columnOf,
  MeaningsSection,
  TableMeaningEditor,
  tableOf,
} from "@/components/connection/meanings";
import { DeskShell } from "@/components/desk-shell";
import { classes, Dot, Quiet, SectionHead } from "@/components/editorial";
import { Problem } from "@/components/problem";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import {
  attachConnection,
  changeExamples,
  changeMeaning,
  checkConnection,
  chooseConnectionColumn,
  chooseConnectionTable,
  describeConnection,
  detachConnection,
  getConnectionDetail,
  getDictionary,
  includeWholeConnection,
  listBeats,
  reinterpretConnection,
  reviewChanges,
  sampleConnection,
  setConnectionSampling,
  switchRecheck,
} from "@/lib/api";
import type {
  Beat,
  ConnectionColumn,
  ConnectionDetail,
  ConnectionSample,
  ConnectionTable,
  Dictionary,
  DictionaryPage,
  ExampleChange,
} from "@/lib/api-types";
import { asApiError, useLoad } from "@/lib/load";

/**
 * A connection's page (docs/memory.md Part 3; ADR 0069): what the database holds, as structure
 * only, and the owner's choices over it. Sampling is off until the owner turns it on; a column
 * switched off is never sampled and never queried; an excluded table is as if it didn't exist.
 * The choices are the connection's, so they reach every beat that uses it.
 */

const WHEN = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" });

const TABLE_STATE: Record<ConnectionTable["state"], string> = {
  usable: "Usable",
  off: "Off",
  excluded: "Excluded: never sampled or queried",
  pending: "New: waiting for your review",
  hidden: "Not usable",
};

function hiddenWhy(table: ConnectionTable, sampling: boolean): string {
  if (!sampling) return "Not read while sampling is off";
  if (table.kind === "view") return "Not usable: it reads something excluded or off";
  return "Not usable: every column is off";
}

function ConnectionPage() {
  const name = useSearchParams().get("name") ?? "";
  const [reload, setReload] = useState(0);
  const loaded = useLoad(
    () => (name ? getConnectionDetail(name) : new Promise<never>(() => {})),
    [name, reload],
  );
  const [detail, setDetail] = useState<ConnectionDetail | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [chosen, setChosen] = useState<string | null>(null);
  const [beats, setBeats] = useState<Beat[]>([]);
  const [beatsFailed, setBeatsFailed] = useState(false);
  const [reloadMeanings, setReloadMeanings] = useState(0);
  const loadedMeanings = useLoad(
    () => (name ? getDictionary(name) : new Promise<never>(() => {})),
    [name, reloadMeanings],
  );
  const [meanings, setMeanings] = useState<DictionaryPage | null>(null);
  useEffect(() => {
    if (loadedMeanings.state === "ready") setMeanings(loadedMeanings.value);
  }, [loadedMeanings]);
  const dictionary = meanings?.dictionary.connection === name ? meanings.dictionary : null;

  /** One change to one meaning, from the version on screen: a save since is said, and the
   * meanings read again, never overwritten. */
  const changeOne: Change = async (change) => {
    if (!dictionary) return false;
    setBusy("meaning");
    try {
      setMeanings(await changeMeaning(name, { ...change, version: dictionary.version }));
      return true;
    } catch (failure) {
      const error = asApiError(failure);
      if (error.status === 409) {
        toast.error("Someone changed the meanings since you opened them. They're read again.");
        setReloadMeanings((n) => n + 1);
      } else toast.error(error.message);
      return false;
    } finally {
      setBusy(null);
    }
  };

  /** Add or remove an example, from the version on screen: a save since is said and the
   * dictionary read again; one the checker refuses says why. */
  async function changeExample(change: Omit<ExampleChange, "version">): Promise<boolean> {
    if (!dictionary) return false;
    setBusy("example");
    try {
      setMeanings(await changeExamples(name, { ...change, version: dictionary.version }));
      return true;
    } catch (failure) {
      const error = asApiError(failure);
      if (error.status === 409) {
        toast.error(
          "Someone changed this connection's dictionary since you opened it. It's read again.",
        );
        setReloadMeanings((n) => n + 1);
      } else toast.error(error.message);
      return false;
    } finally {
      setBusy(null);
    }
  }

  /** Redraft what open schema changes touched (ADR 0072): the meanings below are what the
   * API says they now are; "nothing to redraft" and the model's notes are said. */
  async function reinterpret() {
    setBusy("reinterpret");
    try {
      const page = await reinterpretConnection(name);
      setMeanings(page);
      for (const note of page.notes ?? []) toast(note);
    } catch (failure) {
      const error = asApiError(failure);
      toast.error(error.message);
      if (error.status === 409) setReloadMeanings((n) => n + 1);
    } finally {
      setBusy(null);
    }
  }

  async function draftMeanings() {
    setBusy("describe");
    try {
      setMeanings(await describeConnection(name));
    } catch (failure) {
      const error = asApiError(failure);
      toast.error(error.message);
      if (error.status === 409) setReloadMeanings((n) => n + 1); // read again, as an edit does
    } finally {
      setBusy(null);
    }
  }

  useEffect(() => {
    if (loaded.state === "ready") setDetail(loaded.value);
  }, [loaded]);
  useEffect(() => {
    listBeats().then(setBeats, () => setBeatsFailed(true));
  }, []);

  const shown = detail?.connection.settings.name === name ? detail : null;

  /** One change: the page shows what the API says it now is, or why it refused. */
  async function act(label: string, change: () => Promise<ConnectionDetail>): Promise<boolean> {
    setBusy(label);
    try {
      setDetail(await change());
      // A check or a choice can drop meanings back to inferred, or hide what they're of
      setReloadMeanings((n) => n + 1);
      return true;
    } catch (failure) {
      toast.error(asApiError(failure).message);
      return false;
    } finally {
      setBusy(null);
    }
  }

  function choose(table: string) {
    setChosen(table);
    document.getElementById(`table-${table}`)?.scrollIntoView({ behavior: "smooth" });
  }

  return (
    <DeskShell>
      <main className="mx-auto w-full max-w-front-page px-4 pt-8 pb-36 sm:px-10 sm:pt-10">
        <header className="masthead-rule pb-4">
          <p className="text-kicker uppercase text-muted-foreground">
            <Link href="/settings" className="hover:underline">
              Settings
            </Link>{" "}
            · Connection
          </p>
          <h1 className="mt-2 font-serif text-lead sm:text-masthead">{name || "Connection"}</h1>
          {shown ? (
            <p className="mt-3 text-footnote text-muted-foreground">
              Reads {shown.connection.where}, read-only ·{" "}
              {shown.read
                ? `structure read ${WHEN.format(new Date(shown.read))}`
                : "structure not read yet"}
            </p>
          ) : null}
        </header>
        {!name ? (
          <p className="mt-8 text-body text-muted-foreground">
            No connection chosen. Open one from Connections in{" "}
            <Link href="/settings" className="text-pane-accent-text hover:underline">
              Settings
            </Link>
            .
          </p>
        ) : null}
        {name && !shown && loaded.state === "loading" ? <Loading /> : null}
        {name && loaded.state === "error" ? (
          <div className="mt-8 max-w-article">
            <Problem error={loaded.error} retry={() => setReload((n) => n + 1)} />
          </div>
        ) : null}
        {shown ? (
          <>
            <Structure detail={shown} busy={busy} act={act} name={name} />
            <Sampling detail={shown} busy={busy} act={act} name={name} />
            <ChangesSection
              detail={shown}
              busy={busy}
              onReview={(through) => void act("reviewed", () => reviewChanges(name, through))}
              onReinterpret={() => void reinterpret()}
            />
            <MeaningsSection
              page={dictionary ? meanings : null}
              load={loadedMeanings.state === "error" ? "failed" : loadedMeanings.state}
              onRetry={() => setReloadMeanings((n) => n + 1)}
              busy={busy}
              canDraft={shown.sampling && shown.tables.some((t) => t.state === "usable")}
              onDraft={() => void draftMeanings()}
              onOpen={choose}
            />
            {dictionary ? (
              <ExamplesSection
                examples={dictionary.examples ?? []}
                busy={busy}
                onAdd={(claim, sql) => changeExample({ action: "add", claim, sql })}
                onRemove={(number) => changeExample({ action: "remove", number })}
              />
            ) : null}
            <DiagramSection detail={shown} chosen={chosen} onChoose={choose} />
            <Tables
              detail={shown}
              busy={busy}
              act={act}
              name={name}
              chosen={chosen}
              onChoose={setChosen}
              dictionary={dictionary}
              onMeaning={changeOne}
            />
            <Beats detail={shown} beats={beats} busy={busy} act={act} name={name} />
            {beatsFailed ? (
              <p className="mt-2 max-w-article text-footnote text-status-blocked-text">
                The beats couldn't be listed, so none can be attached right now. Reload to try
                again.
              </p>
            ) : null}
          </>
        ) : null}
      </main>
    </DeskShell>
  );
}

type Act = (label: string, change: () => Promise<ConnectionDetail>) => Promise<boolean>;
type Part = { detail: ConnectionDetail; busy: string | null; act: Act; name: string };

function Loading() {
  return (
    <div role="status" aria-busy="true" aria-label="Loading" className="mt-8 flex flex-col gap-3">
      <Skeleton className="h-5 w-48" />
      <Skeleton className="h-4 w-96 max-w-full" />
      <Skeleton className="mt-6 h-diagram w-full rounded-panel" />
    </div>
  );
}

/** Check structure, and what changed since the last check. */
function Structure({ detail, busy, act, name }: Part) {
  const [checked, setChecked] = useState(false);
  const changes = detail.changes;
  return (
    <div className="mt-6 flex flex-col gap-2">
      <div className="flex items-center gap-3">
        <Button
          variant="default"
          disabled={busy !== null}
          onClick={async () => {
            if (await act("check", () => checkConnection(name))) setChecked(true);
          }}
        >
          {busy === "check" ? "Reading its structure…" : "Check structure"}
        </Button>
        <p className="text-footnote text-muted-foreground">
          Reads names, types and keys again, never a value. New tables and columns wait for your
          review before they're used.
        </p>
      </div>
      <div role="status" className="text-footnote">
        {checked && changes && changes.length === 0 ? (
          <p className="text-muted-foreground">No changes since the last check.</p>
        ) : null}
        {checked && changes && changes.length > 0 ? (
          <ul className="flex flex-col gap-1">
            {changes.map((change) => (
              <li key={change} className="text-status-review-text">
                {change[0]?.toUpperCase()}
                {change.slice(1)}
              </li>
            ))}
          </ul>
        ) : null}
      </div>
    </div>
  );
}

/** The whole connection's sampling, its samples, and turning everything back on. */
function Sampling({ detail, busy, act, name }: Part) {
  const id = useId();
  const [confirming, setConfirming] = useState(false);
  const left = leftOut(detail);
  const usable = detail.tables.some((t) => t.state === "usable");
  const users = detail.beats.map((b) => b.beat);
  return (
    <section aria-labelledby={id} className="mt-10 max-w-article">
      <SectionHead id={id} label="Sampling" />
      <div className="hairline flex items-start justify-between gap-6 py-4">
        <div>
          <p className="text-body font-medium" id={`${id}-label`}>
            Sample this connection
          </p>
          <p className="mt-1 text-footnote text-muted-foreground">
            Off, nothing on it is read: not a sample, not a query. On, every included column is
            sampled and can be queried, unless you switch it off below. Samples go to your own model
            to tell what each column means.
          </p>
        </div>
        <Checkbox
          aria-labelledby={`${id}-label`}
          checked={detail.sampling}
          disabled={busy !== null || detail.read === undefined || detail.read === null}
          onCheckedChange={(on) =>
            void act("sampling", () => setConnectionSampling(name, on === true))
          }
          className="mt-0.5"
        />
      </div>
      <div className="hairline flex items-start justify-between gap-6 py-4">
        <div>
          <p className="text-body font-medium" id={`${id}-recheck`}>
            Re-check nightly
          </p>
          <p className="mt-1 text-footnote text-muted-foreground">
            Each night, read again the answers stories published in the last month rest on, and
            suggest a correction or follow-up in Needs you where one changed. It needs sampling on
            (with it off, nothing is read). Off unless you turn it on.
          </p>
        </div>
        <Checkbox
          aria-labelledby={`${id}-recheck`}
          checked={detail.connection.settings.recheck === true}
          disabled={busy !== null}
          onCheckedChange={(on) => void act("recheck", () => switchRecheck(name, on === true))}
          className="mt-0.5"
        />
      </div>
      <div className="hairline flex flex-wrap items-center gap-3 py-4">
        <Button
          variant="default"
          disabled={busy !== null || !detail.sampling || !usable}
          onClick={() => void act("sample", () => sampleConnection(name))}
        >
          {busy === "sample" ? "Taking samples…" : "Take samples"}
        </Button>
        <p className="text-footnote text-muted-foreground">
          {detail.samples
            ? `Last sampled ${WHEN.format(new Date(detail.samples.taken))}: a few values of each usable column, and the range of numbers and dates.`
            : "Not sampled yet: a few values of each usable column, and the range of numbers and dates."}
        </p>
      </div>
      <div className="hairline flex flex-wrap items-center gap-3 py-4">
        {confirming ? (
          <>
            <Button
              variant="prominent"
              disabled={busy !== null}
              onClick={async () => {
                await act("all", () => includeWholeConnection(name));
                setConfirming(false);
              }}
            >
              Turn {left} back on
            </Button>
            <Button variant="ghost" disabled={busy !== null} onClick={() => setConfirming(false)}>
              Keep my choices
            </Button>
          </>
        ) : (
          <Button
            variant="ghost"
            disabled={busy !== null || left === "nothing"}
            onClick={() => setConfirming(true)}
          >
            Turn everything back on
          </Button>
        )}
        <p className="text-footnote text-muted-foreground">
          {confirming
            ? "Everything you switched off or excluded becomes usable, and is read at the next samples."
            : "Includes every table and switches every column back on, new ones waiting for review too."}
        </p>
      </div>
      <div className="flex flex-col gap-1 pt-3 text-footnote">
        {detail.notes.map((note) => (
          <p key={note} className="text-muted-foreground">
            {note[0]?.toUpperCase()}
            {note.slice(1)}.
          </p>
        ))}
        {users.length > 0 ? (
          <p className="text-muted-foreground">
            Your choices here apply to every beat that uses it: {users.join(", ")}.
          </p>
        ) : null}
      </div>
    </section>
  );
}

/** What Turn everything back on would turn back on, in words: "2 columns and 1 table". */
function leftOut(detail: ConnectionDetail): string {
  const columns = detail.tables.flatMap((t) => t.columns).filter((c) => c.state === "off").length;
  const tables = detail.tables.filter((t) => t.state === "excluded").length;
  const waiting =
    detail.tables.filter((t) => t.state === "pending").length +
    detail.tables.flatMap((t) => t.columns).filter((c) => c.state === "pending").length;
  const parts = [
    columns ? `${columns} ${columns === 1 ? "column" : "columns"}` : "",
    tables ? `${tables} ${tables === 1 ? "table" : "tables"}` : "",
    waiting ? `${waiting} new ${waiting === 1 ? "name" : "names"}` : "",
  ].filter(Boolean);
  return parts.length ? parts.join(" and ") : "nothing";
}

function DiagramSection({
  detail,
  chosen,
  onChoose,
}: {
  detail: ConnectionDetail;
  chosen: string | null;
  onChoose: (table: string) => void;
}) {
  const id = useId();
  return (
    <section aria-labelledby={id} className="mt-10">
      <SectionHead
        id={id}
        label="Diagram"
        count={detail.tables.length ? `${detail.tables.length} tables and views` : undefined}
      />
      {detail.tables.length === 0 ? (
        <Quiet>
          {detail.read
            ? "It holds no tables this login can read."
            : "Its structure isn't read yet."}
        </Quiet>
      ) : (
        <div className="mt-4">
          <Diagram tables={detail.tables} chosen={chosen} onChoose={onChoose} />
          <p className="mt-2 text-footnote text-muted-foreground">
            Lines are the keys the database declares; dashed ones, what a view reads. Greyed out:
            excluded, off or not usable. Choose a table to see its switches.
          </p>
        </div>
      )}
      {detail.broken_joins.length > 0 ? (
        <ul className="mt-4 flex max-w-article flex-col gap-1 text-footnote">
          {detail.broken_joins.map((join) => (
            <li key={join} className="flex items-baseline gap-2 text-status-review-text">
              <Dot tone="review" />
              {join[0]?.toUpperCase()}
              {join.slice(1)}.
            </li>
          ))}
        </ul>
      ) : null}
    </section>
  );
}

/** Every table with its include switch; a chosen one opens its columns and their samples. */
function Tables({
  detail,
  busy,
  act,
  name,
  chosen,
  onChoose,
  dictionary,
  onMeaning,
}: Part & {
  chosen: string | null;
  onChoose: (table: string | null) => void;
  dictionary: Dictionary | null;
  onMeaning: Change;
}) {
  const id = useId();
  const samples = new Map<string, ConnectionSample>();
  for (const s of detail.samples?.columns ?? [])
    samples.set(`${s.table}.${s.column}`.toLowerCase(), s);
  return (
    <section aria-labelledby={id} className="mt-10 max-w-article">
      <SectionHead id={id} label="Tables" count={detail.tables.length || undefined} />
      {detail.tables.length === 0 ? <Quiet>No tables yet.</Quiet> : null}
      {detail.tables.map((table) => {
        const open = chosen === table.name;
        const included = table.state !== "excluded";
        return (
          <div
            key={table.name}
            id={`table-${table.name}`}
            className={classes("hairline scroll-mt-24 py-3", open && "bg-muted")}
          >
            <div className="flex items-center gap-3">
              <button
                type="button"
                aria-expanded={open}
                aria-controls={`columns-${table.name}`}
                onClick={() => onChoose(open ? null : table.name)}
                className="flex min-w-0 flex-1 flex-col items-start text-left"
              >
                <span className="flex items-center gap-2 text-body font-medium">
                  {table.state === "pending" ? <Dot tone="review" /> : null}
                  <span className="truncate">{table.name}</span>
                  {table.kind === "view" ? (
                    <span className="text-caption text-muted-foreground">view</span>
                  ) : null}
                </span>
                <span
                  className={classes(
                    "text-footnote",
                    table.state === "pending" ? "text-status-review-text" : "text-muted-foreground",
                  )}
                >
                  {table.state === "hidden"
                    ? hiddenWhy(table, detail.sampling)
                    : TABLE_STATE[table.state]}
                  {typeof table.rows === "number"
                    ? ` · about ${table.rows.toLocaleString()} rows`
                    : ""}
                </span>
              </button>
              {table.state === "pending" ? (
                <div className="flex gap-2">
                  <Button
                    size="sm"
                    disabled={busy !== null}
                    onClick={() =>
                      void act("table", () => chooseConnectionTable(name, table.name, true))
                    }
                  >
                    Include
                  </Button>
                  <Button
                    size="sm"
                    variant="ghost"
                    disabled={busy !== null}
                    onClick={() =>
                      void act("table", () => chooseConnectionTable(name, table.name, false))
                    }
                  >
                    Exclude
                  </Button>
                </div>
              ) : (
                <Checkbox
                  aria-label={`Include ${table.name}`}
                  checked={included}
                  disabled={busy !== null}
                  onCheckedChange={(on) =>
                    void act("table", () => chooseConnectionTable(name, table.name, on === true))
                  }
                />
              )}
            </div>
            {open ? (
              <ul id={`columns-${table.name}`} className="mt-3 flex flex-col">
                {dictionary ? (
                  <li>
                    <TableMeaningEditor
                      // A new version (a save, or one read again after a conflict) closes any
                      // open form: it never sends what the owner typed over a newer save
                      key={`${table.name}@${dictionary.version}`}
                      table={table.name}
                      meaning={tableOf(dictionary, table.name)}
                      busy={busy !== null}
                      onChange={onMeaning}
                    />
                  </li>
                ) : null}
                {table.columns.map((column) => (
                  <Column
                    key={column.name}
                    table={table}
                    column={column}
                    sample={samples.get(`${table.name}.${column.name}`.toLowerCase())}
                    meaning={
                      dictionary && (column.state === "usable" || column.state === "pending") ? (
                        <ColumnMeaningLine
                          key={`${table.name}.${column.name}@${dictionary.version}`}
                          target={`${table.name}.${column.name}`}
                          meaning={columnOf(dictionary, table.name, column.name)}
                          busy={busy !== null}
                          onChange={onMeaning}
                        />
                      ) : null
                    }
                    busy={busy}
                    onSwitch={(on) =>
                      void act("column", () =>
                        chooseConnectionColumn(name, `${table.name}.${column.name}`, on),
                      )
                    }
                  />
                ))}
              </ul>
            ) : null}
          </div>
        );
      })}
    </section>
  );
}

function Column({
  table,
  column,
  sample,
  meaning,
  busy,
  onSwitch,
}: {
  table: ConnectionTable;
  column: ConnectionColumn;
  sample: ConnectionSample | undefined;
  meaning: ReactNode;
  busy: string | null;
  onSwitch: (on: boolean) => void;
}) {
  const full = `${table.name}.${column.name}`;
  const labelId = useId();
  return (
    <li className="hairline flex items-start gap-3 py-2 pl-2">
      {column.state === "pending" ? (
        <div className="flex shrink-0 gap-2">
          <Button size="xs" disabled={busy !== null} onClick={() => onSwitch(true)}>
            Use it
          </Button>
          <Button
            size="xs"
            variant="ghost"
            disabled={busy !== null}
            onClick={() => onSwitch(false)}
          >
            Keep it off
          </Button>
        </div>
      ) : (
        <Checkbox
          aria-label={`Sample ${full}`}
          checked={column.state !== "off"}
          // Hidden by something else (sampling off, an excluded table): nothing to switch here
          disabled={busy !== null || column.state === "hidden"}
          onCheckedChange={(on) => onSwitch(on === true)}
          className="mt-0.5"
        />
      )}
      <div className="min-w-0 flex-1">
        <p id={labelId} className="flex items-baseline gap-2 text-footnote">
          <span
            className={classes(
              "font-medium",
              column.state === "off" && "text-muted-foreground line-through",
            )}
          >
            {column.name}
          </span>
          <span className="text-muted-foreground">
            {[column.type, column.primary_key ? "key" : "", column.generated ? "computed" : ""]
              .filter(Boolean)
              .join(" · ")}
          </span>
        </p>
        {meaning}
        <p className="text-caption text-muted-foreground">
          <SampleLine column={column} sample={sample} />
        </p>
      </div>
    </li>
  );
}

function SampleLine({
  column,
  sample,
}: {
  column: ConnectionColumn;
  sample: ConnectionSample | undefined;
}) {
  if (column.state === "off") return <>Off: never sampled or queried</>;
  if (column.state === "pending") return <>New: waiting for your review</>;
  if (column.state === "hidden") return <>Not read</>;
  if (!sample) return <>Not sampled yet</>;
  if (sample.failed) return <>Couldn't be sampled: {sample.failed}</>;
  const values = sample.values.length ? sample.values.join(", ") : "only empty values";
  const range = sample.min != null ? ` · ${sample.min} to ${sample.max}` : "";
  return (
    <>
      {values}
      {sample.more ? ", …" : ""}
      {range}
    </>
  );
}

/** The beats that use it, and attaching one. */
function Beats({ detail, beats, busy, act, name }: Part & { beats: Beat[] }) {
  const id = useId();
  const attached = new Set(detail.beats.map((b) => b.beat));
  const free = beats.filter((b) => !attached.has(b.beat));
  const usable = detail.tables.filter((t) => t.state === "usable").map((t) => t.name);
  const [beat, setBeat] = useState("");
  const [detaching, setDetaching] = useState<string | null>(null);
  const [only, setOnly] = useState<string[] | null>(null);
  const names = Object.fromEntries(beats.map((b) => [b.beat, b.name]));
  return (
    <section aria-labelledby={id} className="mt-10 max-w-article">
      <SectionHead id={id} label="Beats" count={detail.beats.length || undefined} />
      {detail.beats.length === 0 ? <Quiet>No beat uses it yet.</Quiet> : null}
      {detail.beats.map((access) => {
        const picked = [
          ...(access.schemas ?? []).map((s) => `every table in ${s}`),
          ...(access.tables ?? []),
        ];
        return (
          <div key={access.beat} className="hairline flex items-start gap-3 py-3">
            <div className="min-w-0 flex-1">
              <p className="text-body font-medium">{names[access.beat] ?? access.beat}</p>
              <p className="text-footnote text-muted-foreground">
                {picked.length ? `Chose ${picked.join(", ")}` : "Everything usable on it"} · reads{" "}
                {access.usable.length ? access.usable.join(", ") : "nothing now"}
              </p>
              {(access.notes ?? []).map((note) => (
                <p key={note} className="text-footnote text-status-review-text">
                  {note[0]?.toUpperCase()}
                  {note.slice(1)}.
                </p>
              ))}
            </div>
            {detaching === access.beat ? (
              <div className="flex gap-2">
                <Button
                  size="sm"
                  variant="destructive"
                  disabled={busy !== null}
                  onClick={async () => {
                    await act("detach", () => detachConnection(name, access.beat));
                    setDetaching(null);
                  }}
                >
                  Detach {names[access.beat] ?? access.beat}?
                </Button>
                <Button size="sm" variant="ghost" onClick={() => setDetaching(null)}>
                  Keep it
                </Button>
              </div>
            ) : (
              <Button
                size="sm"
                variant="ghost"
                disabled={busy !== null}
                aria-label={`Stop ${names[access.beat] ?? access.beat} using it`}
                onClick={() => setDetaching(access.beat)}
              >
                Detach
              </Button>
            )}
          </div>
        );
      })}
      {free.length > 0 ? (
        <form
          aria-label="Attach a beat"
          className="hairline flex flex-col gap-3 py-4"
          onSubmit={async (event) => {
            event.preventDefault();
            if (!beat) return;
            const done = await act("attach", () =>
              attachConnection(name, { beat, ...(only ? { tables: only } : {}) }),
            );
            if (done) {
              setBeat("");
              setOnly(null);
            }
          }}
        >
          <div className="flex flex-col gap-1 text-footnote">
            <span className="font-medium" id={`${id}-beat`}>
              Let a beat use it
            </span>
            <Select value={beat} onValueChange={setBeat}>
              <SelectTrigger aria-labelledby={`${id}-beat`} className="w-64">
                <SelectValue placeholder="Choose a beat" />
              </SelectTrigger>
              <SelectContent>
                {free.map((b) => (
                  <SelectItem key={b.beat} value={b.beat}>
                    {b.name}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          <RadioGroup
            aria-label="What it can read"
            value={only === null ? "all" : "some"}
            onValueChange={(what) => setOnly(what === "all" ? null : [])}
            className="flex flex-col gap-2 text-footnote"
          >
            <div className="flex items-center gap-2">
              <RadioGroupItem id={`${id}-all`} value="all" />
              <label htmlFor={`${id}-all`}>Everything usable on it, now and later</label>
            </div>
            <div className="flex items-center gap-2">
              <RadioGroupItem id={`${id}-some`} value="some" />
              <label htmlFor={`${id}-some`}>Only some tables</label>
            </div>
          </RadioGroup>
          {only !== null && usable.length === 0 ? (
            <p className="ml-8 text-footnote text-muted-foreground">
              Nothing on it is usable yet: turn sampling on, or include a table.
            </p>
          ) : null}
          {only !== null ? (
            <div className="ml-8 flex flex-wrap gap-x-5 gap-y-2 text-footnote">
              {usable.map((table) => (
                <div key={table} className="flex items-center gap-2">
                  <Checkbox
                    id={`${id}-t-${table}`}
                    checked={only.includes(table)}
                    onCheckedChange={(on) =>
                      setOnly((was) =>
                        on === true
                          ? [...(was ?? []), table]
                          : (was ?? []).filter((t) => t !== table),
                      )
                    }
                  />
                  <label htmlFor={`${id}-t-${table}`}>{table}</label>
                </div>
              ))}
            </div>
          ) : null}
          <div>
            <Button
              type="submit"
              variant="prominent"
              disabled={busy !== null || !beat || (only !== null && only.length === 0)}
            >
              {busy === "attach" ? "Attaching…" : "Attach"}
            </Button>
          </div>
        </form>
      ) : null}
    </section>
  );
}

export default function Page() {
  return (
    <Suspense>
      <ConnectionPage />
    </Suspense>
  );
}
