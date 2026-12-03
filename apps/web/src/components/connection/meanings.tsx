"use client";

import { useId, useState } from "react";
import { classes, Dot, Quiet, SectionHead } from "@/components/editorial";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import type {
  ColumnMeaning,
  Dictionary,
  DictionaryPage,
  MeaningChange,
  TableKind,
  TableMeaning,
} from "@/lib/api-types";

/**
 * Column meanings on a connection's page (docs/memory.md Part 3; ADR 0070): what each table and
 * column means, drafted by the model (dotted, inferred) or the owner's (confirmed). Only
 * confirmed meanings back a published check, so what waits for review comes first, flagged
 * first. A confirmed meaning is never overwritten by a draft: a different draft waits beside
 * it to accept or dismiss.
 */

export const KINDS: Record<TableKind, string> = {
  records: "Records: facts",
  log: "Log: facts as of each row's date",
  state: "Changing state: true as of now",
  model_output: "Model output: never a fact",
};

export type Change = (change: Omit<MeaningChange, "version">) => Promise<boolean>;

export function tableOf(dictionary: Dictionary | null, name: string): TableMeaning | undefined {
  return dictionary?.tables.find((t) => t.name === name);
}

export function columnOf(
  dictionary: Dictionary | null,
  table: string,
  column: string,
): ColumnMeaning | undefined {
  return tableOf(dictionary, table)?.columns.find((c) => c.name === column);
}

/** The section: drafting, and what waits for review. */
export function MeaningsSection({
  page,
  load,
  busy,
  canDraft,
  onDraft,
  onOpen,
  onRetry,
}: {
  page: DictionaryPage | null;
  load: "loading" | "ready" | "failed";
  busy: string | null;
  canDraft: boolean;
  onDraft: () => void;
  onOpen: (table: string) => void;
  onRetry: () => void;
}) {
  const id = useId();
  const review = page?.review ?? [];
  return (
    <section aria-labelledby={id} className="mt-10 max-w-article">
      <SectionHead
        id={id}
        label="Meanings"
        count={review.length ? `${review.length} to review` : undefined}
        tone={review.length ? "review" : undefined}
      />
      <p className="mt-2 text-footnote text-muted-foreground">
        What each table and column means, so facts are checked against the right column. Dotted:
        drafted, not yet yours. Only meanings you confirm back a published check.
      </p>
      <div className="hairline mt-3 flex flex-wrap items-center gap-3 py-4">
        <Button
          variant="default"
          disabled={busy !== null || !canDraft || page === null}
          onClick={onDraft}
        >
          {busy === "describe" ? "Drafting meanings…" : "Draft meanings"}
        </Button>
        <p className="text-footnote text-muted-foreground">
          {canDraft
            ? "Your own model reads the usable tables and their samples and drafts each meaning. Yours are never overwritten. It can take a minute or two."
            : "Turn sampling on, with something usable, to draft meanings."}
        </p>
      </div>
      {page === null && load === "loading" ? (
        <div role="status" aria-busy="true" aria-label="Loading the meanings" className="py-3">
          <Skeleton className="h-4 w-72" />
        </div>
      ) : null}
      {page === null && load === "failed" ? (
        <p className="py-3 text-footnote text-status-blocked-text">
          The meanings couldn't be read, so none can be changed right now.{" "}
          <button
            type="button"
            onClick={onRetry}
            className="text-pane-accent-text underline-offset-4 hover:underline"
          >
            Try again
          </button>
        </p>
      ) : null}
      {(page?.notes ?? []).map((note) => (
        <p key={note} className="text-footnote text-status-review-text">
          {note.endsWith(".") ? note : `${note}.`}
        </p>
      ))}
      {page && review.length === 0 ? (
        <Quiet>
          {page.dictionary.tables.length ? "Nothing waits for review." : "No meanings yet."}
        </Quiet>
      ) : null}
      {review.length > 0 ? (
        <ul className="flex flex-wrap gap-x-4 gap-y-1 py-3 text-footnote">
          {review.slice(0, 12).map((name) => {
            const table = page?.dictionary.tables.find(
              (t) => name === t.name || name.startsWith(`${t.name}.`),
            );
            return (
              <li key={name}>
                <button
                  type="button"
                  onClick={() => table && onOpen(table.name)}
                  className="text-pane-accent-text hover:underline"
                >
                  {name}
                </button>
              </li>
            );
          })}
          {review.length > 12 ? (
            <li className="text-muted-foreground">and {review.length - 12} more</li>
          ) : null}
        </ul>
      ) : null}
    </section>
  );
}

/** A meaning as text: dotted while drafted, marked when confirmed. */
export function Said({ text, inferred }: { text: string; inferred: boolean }) {
  return (
    <span
      className={classes(inferred && "underline decoration-dotted underline-offset-4")}
      title={inferred ? "Drafted: not yet confirmed" : "Confirmed"}
    >
      {text}
      {inferred ? (
        <span className="sr-only"> (drafted, not yet confirmed)</span>
      ) : (
        <>
          <span aria-hidden className="ml-1 text-status-verified-text">
            ✓
          </span>
          <span className="sr-only"> (confirmed)</span>
        </>
      )}
    </span>
  );
}

function Suggestion({
  text,
  busy,
  onTake,
}: {
  text: string;
  busy: boolean;
  onTake: (take: boolean) => void;
}) {
  return (
    <div className="mt-1 flex flex-wrap items-center gap-2 text-footnote">
      <span className="text-status-review-text">Suggested: {text}</span>
      <Button size="xs" disabled={busy} onClick={() => onTake(true)}>
        Accept
      </Button>
      <Button size="xs" variant="ghost" disabled={busy} onClick={() => onTake(false)}>
        Keep mine
      </Button>
    </div>
  );
}

/** Everything accepting a suggestion would confirm: its meaning, and any unit or "when empty"
 * it changes or clears. Nothing is confirmed unread. */
export function suggested(meaning: ColumnMeaning): string {
  const next = meaning.suggested ?? {};
  const parts = [next.meaning ?? "(no meaning)"];
  for (const [field, label] of [
    ["unit", "unit"],
    ["null_means", "when empty"],
  ] as const) {
    const now = meaning[field] ?? null;
    const then = next[field] ?? null;
    if (then !== now) parts.push(then ? `${label}: ${then}` : `${label} cleared`);
  }
  return parts.join("; ");
}

/** A table's own meaning: what one row is, and its kind. */
export function TableMeaningEditor({
  table,
  meaning,
  busy,
  onChange,
}: {
  table: string;
  meaning: TableMeaning | undefined;
  busy: boolean;
  onChange: Change;
}) {
  const id = useId();
  const [editing, setEditing] = useState(false);
  const [description, setDescription] = useState("");
  const [kind, setKind] = useState<TableKind | "">("");
  const said = meaning?.description || meaning?.kind;
  const inferred = meaning?.state !== "confirmed";
  function open() {
    setDescription(meaning?.description ?? "");
    setKind(meaning?.kind ?? "");
    setEditing(true);
  }
  return (
    <div className="hairline py-3 pl-2">
      {editing ? (
        <form
          aria-label={`What ${table} holds`}
          className="flex flex-col gap-3"
          onSubmit={async (event) => {
            event.preventDefault();
            const done = await onChange({
              target: table,
              action: "edit",
              description: description || null,
              kind: kind || null,
            });
            if (done) setEditing(false);
          }}
        >
          <label htmlFor={`${id}-d`} className="text-footnote font-medium">
            What one row is
          </label>
          <Input
            id={`${id}-d`}
            value={description}
            maxLength={500}
            onChange={(event) => setDescription(event.target.value)}
            placeholder="One row per fighter"
          />
          <span id={`${id}-k`} className="text-footnote font-medium">
            Kind
          </span>
          <Select
            value={kind || "none"}
            onValueChange={(value) => setKind(value === "none" ? "" : (value as TableKind))}
          >
            <SelectTrigger aria-labelledby={`${id}-k`} className="w-80">
              <SelectValue placeholder="Choose its kind" />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="none">Not set</SelectItem>
              {(Object.keys(KINDS) as TableKind[]).map((k) => (
                <SelectItem key={k} value={k}>
                  {KINDS[k]}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          <div className="flex gap-2">
            <Button type="submit" variant="prominent" disabled={busy}>
              Save as mine
            </Button>
            <Button type="button" variant="ghost" onClick={() => setEditing(false)}>
              Cancel
            </Button>
          </div>
        </form>
      ) : (
        <div className="flex items-start gap-3">
          <div className="min-w-0 flex-1 text-footnote">
            {meaning?.flag ? (
              <p className="flex items-baseline gap-2 text-status-review-text">
                <Dot tone="review" />? {meaning.flag}
              </p>
            ) : null}
            {said ? (
              <Said
                inferred={inferred}
                text={[meaning?.kind ? KINDS[meaning.kind] : null, meaning?.description]
                  .filter(Boolean)
                  .join(" · ")}
              />
            ) : (
              <span className="text-muted-foreground">No meaning yet.</span>
            )}
            {meaning?.suggested ? (
              <Suggestion
                busy={busy}
                text={[
                  meaning.suggested.kind ? KINDS[meaning.suggested.kind] : null,
                  meaning.suggested.description,
                ]
                  .filter(Boolean)
                  .join(" · ")}
                onTake={(take) =>
                  void onChange({ target: table, action: take ? "accept" : "dismiss" })
                }
              />
            ) : null}
          </div>
          {said && inferred ? (
            <Button
              size="xs"
              disabled={busy}
              aria-label={`Confirm what ${table} holds`}
              onClick={() => void onChange({ target: table, action: "confirm" })}
            >
              Confirm
            </Button>
          ) : null}
          <Button
            size="xs"
            variant="ghost"
            disabled={busy}
            aria-label={`Edit what ${table} holds`}
            onClick={open}
          >
            Edit
          </Button>
        </div>
      )}
    </div>
  );
}

/** A column's meaning under its name: said, flagged, suggested, edited or confirmed. */
export function ColumnMeaningLine({
  target,
  meaning,
  busy,
  onChange,
}: {
  target: string;
  meaning: ColumnMeaning | undefined;
  busy: boolean;
  onChange: Change;
}) {
  const id = useId();
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState({ meaning: "", unit: "", null_means: "" });
  const inferred = meaning?.state !== "confirmed";
  if (editing) {
    return (
      <form
        aria-label={`What ${target} means`}
        className="mt-2 flex flex-col gap-2"
        onSubmit={async (event) => {
          event.preventDefault();
          // Every field is sent: a drafted one is restated or cleared, never confirmed unread
          const done = await onChange({
            target,
            action: "edit",
            meaning: draft.meaning || null,
            unit: draft.unit || null,
            null_means: draft.null_means || null,
          });
          if (done) setEditing(false);
        }}
      >
        <label htmlFor={`${id}-m`} className="text-caption font-medium">
          Meaning
        </label>
        <Input
          id={`${id}-m`}
          value={draft.meaning}
          maxLength={500}
          onChange={(event) => setDraft({ ...draft, meaning: event.target.value })}
          placeholder="date of the fighter's most recent bout"
        />
        <div className="flex gap-3">
          <div className="flex flex-1 flex-col gap-1">
            <label htmlFor={`${id}-u`} className="text-caption font-medium">
              Unit
            </label>
            <Input
              id={`${id}-u`}
              value={draft.unit}
              maxLength={80}
              onChange={(event) => setDraft({ ...draft, unit: event.target.value })}
              placeholder="kg, USD, minutes"
            />
          </div>
          <div className="flex flex-1 flex-col gap-1">
            <label htmlFor={`${id}-n`} className="text-caption font-medium">
              When empty
            </label>
            <Input
              id={`${id}-n`}
              value={draft.null_means}
              maxLength={200}
              onChange={(event) => setDraft({ ...draft, null_means: event.target.value })}
              placeholder="still active"
            />
          </div>
        </div>
        <div className="flex gap-2">
          <Button type="submit" variant="prominent" size="sm" disabled={busy}>
            Save as mine
          </Button>
          <Button type="button" variant="ghost" size="sm" onClick={() => setEditing(false)}>
            Cancel
          </Button>
        </div>
      </form>
    );
  }
  const extra = [
    meaning?.unit ? `unit ${meaning.unit}` : null,
    meaning?.null_means ? `empty: ${meaning.null_means}` : null,
  ]
    .filter(Boolean)
    .join("; ");
  return (
    <div className="mt-0.5 text-caption">
      {meaning?.flag ? (
        <p className="flex items-baseline gap-2 text-status-review-text">
          <Dot tone="review" />? {meaning.flag}
        </p>
      ) : null}
      <div className="flex flex-wrap items-baseline gap-2">
        {meaning?.meaning ? (
          <Said inferred={inferred} text={`${meaning.meaning}${extra ? ` (${extra})` : ""}`} />
        ) : (
          <span className="text-muted-foreground">No meaning yet.</span>
        )}
        {meaning?.meaning && inferred ? (
          <Button
            size="xs"
            disabled={busy}
            aria-label={`Confirm what ${target} means`}
            onClick={() => void onChange({ target, action: "confirm" })}
          >
            Confirm
          </Button>
        ) : null}
        <Button
          size="xs"
          variant="ghost"
          disabled={busy}
          aria-label={`Edit what ${target} means`}
          onClick={() => {
            setDraft({
              meaning: meaning?.meaning ?? "",
              unit: meaning?.unit ?? "",
              null_means: meaning?.null_means ?? "",
            });
            setEditing(true);
          }}
        >
          Edit
        </Button>
      </div>
      {meaning?.suggested ? (
        <Suggestion
          busy={busy}
          text={suggested(meaning)}
          onTake={(take) => void onChange({ target, action: take ? "accept" : "dismiss" })}
        />
      ) : null}
    </div>
  );
}
