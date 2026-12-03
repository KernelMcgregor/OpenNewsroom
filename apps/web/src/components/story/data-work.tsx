import { classes, Dot, SectionHead, TONE_TEXT } from "@/components/editorial";
import type { DataAnswer, DataStep } from "@/lib/api-types";
import { type Tone, when } from "@/lib/desk";

/** How each step came out, in plain words, and the status it carries (only a verdict does). */
const OUTCOME: Record<DataStep["label"], { word: string; tone: Tone | null }> = {
  supported: { word: "Supported", tone: "verified" },
  contradicted: { word: "Contradicted", tone: "blocked" },
  not_enough_info: { word: "Not enough info", tone: null },
  not_checked: { word: "Not checked", tone: null },
  found: { word: "Found", tone: null },
  open: { word: "Open · nothing answered it", tone: null },
  unasked: { word: "Not asked · over the cap", tone: null },
};

/** Showing the work (ADR 0071): each claim checked against the beat's databases and each
 * outline need asked of them, with the SQL that ran, every failed try, and the newest rows
 * logged for its answer. The claims and needs are model output and the rows the owner's own
 * data: all plain text. Read from what was kept; the page never queries a database. */
export function DataWork({ steps }: { steps: DataStep[] }) {
  return (
    <section aria-labelledby="database" className="mt-12 max-w-article scroll-mt-8">
      <SectionHead
        id="database"
        label="Database"
        count={`${steps.length} ${steps.length === 1 ? "step" : "steps"}`}
      />
      <ol className="flex flex-col">
        {steps.map((step, n) => (
          // biome-ignore lint/suspicious/noArrayIndexKey: the story's own record, in order
          <li key={`${n}:${step.text}`} className="hairline flex flex-col gap-2 py-4">
            <Step step={step} />
          </li>
        ))}
      </ol>
    </section>
  );
}

const KIND: Record<DataStep["kind"], string> = {
  checked: "Claim checked",
  researched: "Outline asked",
  verified: "Verifier read",
};

function Step({ step }: { step: DataStep }) {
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
      <p className="text-body">{step.text}</p>
      {step.why ? <p className="text-footnote text-muted-foreground">{step.why}</p> : null}
      {step.tries.length > 0 ? (
        <ul className="flex flex-col gap-1 text-footnote text-muted-foreground">
          {step.tries.map((error, n) => (
            // biome-ignore lint/suspicious/noArrayIndexKey: errors can repeat; a static list
            <li key={`${n}:${error}`}>Failed try: {error}</li>
          ))}
        </ul>
      ) : null}
      {step.answer ? (
        <Answer answer={step.answer} read={step.read_rows} />
      ) : step.sql ? (
        <Sql text={step.sql} />
      ) : null}
    </>
  );
}

function Sql({ text }: { text: string }) {
  return (
    <pre className="overflow-x-auto whitespace-pre-wrap rounded-md bg-muted px-3 py-2 font-mono text-caption font-normal">
      {text}
    </pre>
  );
}

function Answer({ answer, read }: { answer: DataAnswer; read: boolean }) {
  const runs = `${answer.runs} ${answer.runs === 1 ? "run" : "runs"} logged`;
  return (
    <div className="flex flex-col gap-2">
      <Sql text={answer.sql} />
      <p className="text-footnote text-muted-foreground">
        {answer.connection} · {runs} ·{" "}
        {read
          ? "rows it read"
          : answer.as_checked
            ? "rows the story was checked against"
            : "newest rows logged"}
        , {when(answer.last_ran)}
        {answer.changed_since ? " · changed since" : ""}
        {answer.scope ? ` · covers ${answer.scope}` : ""}
      </p>
      {answer.rows.length > 0 ? (
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-left text-footnote">
            <thead>
              <tr className="hairline">
                {answer.columns.map((column, n) => (
                  // biome-ignore lint/suspicious/noArrayIndexKey: columns can repeat a name
                  <th key={`${n}:${column}`} className="py-1 pr-4 font-semibold">
                    {column}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {answer.rows.map((row, r) => (
                // biome-ignore lint/suspicious/noArrayIndexKey: rows as logged, in order
                <tr key={r} className="hairline last:border-b-0">
                  {row.map((value, c) => (
                    // biome-ignore lint/suspicious/noArrayIndexKey: cells in column order
                    <td key={c} className="py-1 pr-4 align-top">
                      {value === "" ? <span className="text-muted-foreground">empty</span> : value}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <p className="text-footnote text-muted-foreground">No rows.</p>
      )}
      {answer.more > 0 || answer.truncated ? (
        <p className="text-caption text-muted-foreground">
          {answer.more > 0 ? `${answer.more} more rows` : ""}
          {answer.more > 0 && answer.truncated ? " · " : ""}
          {answer.truncated ? "cut at the row limit" : ""}
        </p>
      ) : null}
    </div>
  );
}
