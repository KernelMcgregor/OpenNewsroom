"use client";

import { ChevronDown } from "lucide-react";
import { useId, useState } from "react";
import { toast } from "sonner";
import { Said } from "@/components/connection/meanings";
import { classes, Dot, TONE_TEXT } from "@/components/editorial";
import { Button } from "@/components/ui/button";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { saveExample } from "@/lib/api";
import type { DataAnswer, DataMeaning, DataStep } from "@/lib/api-types";
import { marksOf } from "@/lib/data-steps";
import { type Tone, when } from "@/lib/desk";
import { asApiError } from "@/lib/load";

/** How each step came out, in plain words, and the status it carries (only a verdict does). */
export const OUTCOME: Record<DataStep["label"], { word: string; tone: Tone | null }> = {
  supported: { word: "Supported", tone: "verified" },
  contradicted: { word: "Contradicted", tone: "blocked" },
  not_enough_info: { word: "Not enough info", tone: null },
  not_checked: { word: "Not checked", tone: null },
  found: { word: "Found", tone: null },
  open: { word: "Open · nothing answered it", tone: null },
  unasked: { word: "Not asked · over the cap", tone: null },
};

export const KIND: Record<DataStep["kind"], string> = {
  checked: "Database check",
  researched: "Outline asked",
  verified: "Verifier read",
};

/** A claim's or an outline need's database work, in a box that opens (docs/memory.md,
 * Showing the work): each step's outcome, the span its verdict quotes, the rows it rests on
 * marked, and the meanings of the columns it read. The owner's data and model output: plain
 * text only. Nothing when the database had no part in it. */
export function DataBox({ steps, label }: { steps: DataStep[]; label: string }) {
  const [open, setOpen] = useState(false);
  const panel = useId();
  if (steps.length === 0) return null;
  return (
    <div className="flex flex-col">
      <button
        type="button"
        aria-expanded={open}
        aria-controls={panel}
        onClick={() => setOpen((o) => !o)}
        className="flex w-fit items-center gap-1 rounded-sm text-caption font-normal text-pane-accent-text outline-none focus-visible:ring-2 focus-visible:ring-ring"
      >
        {label}
        <ChevronDown
          aria-hidden
          className={classes(
            "size-3 transition-transform motion-reduce:transition-none",
            open && "rotate-180",
          )}
        />
      </button>
      {open ? (
        <ol id={panel} className="mt-2 flex flex-col gap-4 pl-3">
          {steps.map((step, n) => (
            // biome-ignore lint/suspicious/noArrayIndexKey: the story's own record, in order
            <li key={n} className="flex flex-col gap-2">
              <StepWork step={step} />
            </li>
          ))}
        </ol>
      ) : null}
    </div>
  );
}

/** One step: its outcome, and, given a `title`, what it was (the claim or the need). */
export function StepWork({ step, title }: { step: DataStep; title?: string }) {
  const outcome = OUTCOME[step.label] ?? { word: step.label, tone: null };
  return (
    <>
      <p className="flex items-center gap-2 text-caption uppercase tracking-wide text-muted-foreground">
        <Dot tone={outcome.tone} />
        <span>{KIND[step.kind]}</span>
        <span aria-hidden>·</span>
        <span className={classes(outcome.tone ? TONE_TEXT[outcome.tone] : null)}>
          {outcome.word}
        </span>
      </p>
      {title ? <p className="text-body">{title}</p> : null}
      {step.why ? <p className="text-footnote text-muted-foreground">{step.why}</p> : null}
      {step.tries.length > 0 ? (
        <ul className="flex flex-col gap-1 text-footnote text-muted-foreground">
          {step.tries.map((error, n) => (
            // biome-ignore lint/suspicious/noArrayIndexKey: errors can repeat; a static list
            <li key={`${n}:${error}`}>Failed try: {error}</li>
          ))}
        </ul>
      ) : null}
      {step.span ? (
        <p className="text-footnote">
          <span className="text-muted-foreground">Rests on: </span>
          {step.span}
        </p>
      ) : null}
      {step.answer ? (
        <>
          <AnswerHead answer={step.answer} read={step.read_rows} />
          <AnswerRows answer={step.answer} step={step} />
          <Meanings meanings={step.answer.meanings} />
          {step.kind !== "researched" && step.label === "supported" ? (
            <SaveExample
              connection={step.answer.connection}
              claim={step.text}
              sql={step.answer.sql}
            />
          ) : null}
        </>
      ) : step.sql ? (
        <Sql text={step.sql} />
      ) : null}
    </>
  );
}

/** Keep this claim and the query that settled it as an example on its connection (ADR 0071),
 * for the model to follow on claims like it: only a supported one, so a false claim is never
 * kept as an example. The checker holds it to the same rules first. */
function SaveExample({
  connection,
  claim,
  sql,
}: {
  connection: string;
  claim: string;
  sql: string;
}) {
  const [state, setState] = useState<"idle" | "saving" | "saved">("idle");
  if (state === "saved")
    return (
      <p role="status" className="text-caption text-muted-foreground">
        Saved as an example on {connection}
      </p>
    );
  return (
    <Button
      size="xs"
      variant="ghost"
      className="w-fit"
      disabled={state === "saving"}
      onClick={async () => {
        if (claim.length > 500) {
          toast.error("This claim is too long to keep as an example (500 characters at most).");
          return;
        }
        setState("saving");
        try {
          await saveExample(connection, claim, sql);
          setState("saved");
        } catch (failure) {
          toast.error(asApiError(failure).message);
          setState("idle");
        }
      }}
    >
      Save as an example
    </Button>
  );
}

/** The answer's query, where it ran and which rows these are. */
function AnswerHead({ answer, read }: { answer: DataAnswer; read: boolean }) {
  const runs = `${answer.runs} ${answer.runs === 1 ? "run" : "runs"} logged`;
  const which = read
    ? "rows it read"
    : answer.as_checked
      ? "rows the story was checked against"
      : "newest rows logged";
  return (
    <>
      <Sql text={answer.sql} />
      <p className="text-footnote text-muted-foreground">
        {answer.connection} · {runs} · {which}, {when(answer.last_ran)}
        {answer.changed_since ? " · changed since" : ""}
        {answer.scope ? ` · covers ${answer.scope}` : ""}
      </p>
    </>
  );
}

export function Sql({ text }: { text: string }) {
  return (
    <pre className="overflow-x-auto whitespace-pre-wrap rounded-md bg-muted px-3 py-2 font-mono text-caption font-normal">
      {text}
    </pre>
  );
}

/** An answer's rows as logged, each value under the column it comes from; the rows its
 * verdict rests on are marked, in the verdict's colour, only when they're the rows it read. */
export function AnswerRows({ answer, step }: { answer: DataAnswer; step: DataStep }) {
  const marks = marksOf(step, answer.rows.length);
  // Columns can repeat a name: each keyed by its place
  const heads = answer.columns.map((column, at) => ({ column, key: `${at}:${column}` }));
  const tone = OUTCOME[step.label]?.tone ?? null;
  if (answer.rows.length === 0)
    return <p className="text-footnote text-muted-foreground">No rows.</p>;
  return (
    <>
      <Table className="text-footnote">
        <TableHeader>
          <TableRow>
            {marks.size > 0 ? (
              <TableHead className="w-4 px-0">
                <span className="sr-only">Rests on</span>
              </TableHead>
            ) : null}
            {heads.map(({ column, key }) => (
              <TableHead key={key} className="h-auto py-1 pl-0 pr-4 font-semibold text-foreground">
                {column}
              </TableHead>
            ))}
          </TableRow>
        </TableHeader>
        <TableBody>
          {answer.rows.map((row, r) => (
            // biome-ignore lint/suspicious/noArrayIndexKey: rows as logged, in order
            <TableRow key={r} className={classes(marks.has(r) && "font-semibold")}>
              {marks.size > 0 ? (
                <TableCell className="w-4 px-0 py-1 align-top">
                  {marks.has(r) ? (
                    <>
                      <Dot tone={tone} className="mt-1" />
                      <span className="sr-only">The verdict rests on this row</span>
                    </>
                  ) : null}
                </TableCell>
              ) : null}
              {row.map((value, c) => (
                // biome-ignore lint/suspicious/noArrayIndexKey: cells in column order
                <TableCell key={c} className="whitespace-normal py-1 pl-0 pr-4 align-top">
                  {value === "" ? <span className="text-muted-foreground">empty</span> : value}
                </TableCell>
              ))}
            </TableRow>
          ))}
        </TableBody>
      </Table>
      {answer.more > 0 || answer.truncated ? (
        <p className="text-caption text-muted-foreground">
          {answer.more > 0 ? `${answer.more} more rows` : ""}
          {answer.more > 0 && answer.truncated ? " · " : ""}
          {answer.truncated ? "cut at the row limit" : ""}
        </p>
      ) : null}
    </>
  );
}

/** What each column the answer read means, as the dictionary holds it now, marked as on the
 * connection's page (ADR 0070): dotted while drafted, a check once confirmed. */
function Meanings({ meanings }: { meanings: DataMeaning[] }) {
  if (meanings.length === 0) return null;
  return (
    <div className="flex flex-col gap-1">
      <p className="text-caption text-muted-foreground">Column meanings, as they stand now</p>
      <ul className="flex flex-col gap-1 text-footnote">
        {meanings.map((m) => (
          <li key={m.column} className="flex flex-wrap gap-x-2">
            <span className="font-mono text-caption">{m.column}</span>
            {m.meaning ? (
              <Said text={m.meaning} inferred={m.state !== "confirmed"} />
            ) : (
              <span className="text-muted-foreground">No meaning yet</span>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}
