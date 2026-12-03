"use client";

import { X } from "lucide-react";
import { useState } from "react";
import { SectionHead } from "@/components/editorial";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import type { DataStep, Outline, Research } from "@/lib/api-types";
import { stepsForNeed } from "@/lib/data-steps";
import { DataBox } from "./claim-box";

/** Editing the outline before Write article (ADR 0045): the person's words for the lede and
 * each point, and points left out. The sources a point rests on stay as they are. */
export interface OutlineEdit {
  outline: Outline;
  edited: boolean;
  disabled: boolean;
  onChange: (outline: Outline | null) => void;
}

/** What came of each outline need asked of the beat's databases (ADR 0071), by its words. */
export function asked(steps: DataStep[]): Record<string, string> {
  const words: Record<string, string> = {
    found: "Found in the database",
    open: "Asked · nothing answered it",
    unasked: "Not asked",
  };
  return Object.fromEntries(
    steps.filter((s) => s.kind === "researched").map((s) => [s.text, words[s.label] ?? s.label]),
  );
}

/** What a story was written from (ADRs 0041, 0042): the research summary, the outline, and
 * what each source gave it. Working notes, not the article: sans, on the page's solid surface.
 * Everything here is model output about scraped text, so it's plain text only; quotes shown
 * as quotes were checked against their source, and ones that failed are never shown as quotes. */
export function ResearchPanel({
  research,
  edit,
  asked: outcomes = {},
  data = [],
}: {
  research: Research;
  edit?: OutlineEdit;
  asked?: Record<string, string>;
  /** The story's database steps, for each need's box (ADR 0071). */
  data?: DataStep[];
}) {
  const { notes, labels } = research;
  const outline = edit?.outline ?? research.outline;
  const name = (id: string) => labels[id] ?? id;
  const noted = notes?.sources ?? [];
  return (
    <section aria-labelledby="research" className="mt-12 max-w-article scroll-mt-8">
      <SectionHead
        id="research"
        label="Research"
        count={notes ? `${noted.length} noted` : undefined}
      />

      {notes ? (
        <div className="hairline flex flex-col gap-2 py-4">
          <p className="text-body">{notes.summary}</p>
          <Corroboration added={notes.corroborated.map(name)} tried={notes.corroboration_tried} />
        </div>
      ) : null}

      {notes && notes.questions.length > 0 ? (
        <div className="hairline py-4">
          <h3 className="text-footnote font-semibold">Questions this story should answer</h3>
          <p className="mt-1 text-caption text-muted-foreground">
            Asked before the research, from the basic facts and the sides with a stake in it. An
            open question is left out of the story, never guessed at.
          </p>
          <ul className="mt-3 flex flex-col gap-2 text-footnote">
            {notes.questions.map((asked, n) => (
              // biome-ignore lint/suspicious/noArrayIndexKey: model output can repeat; a static list
              <li key={`${n}:${asked.question}`} className="flex flex-col gap-0.5">
                <span>{asked.question}</span>
                <span className="text-caption text-muted-foreground">
                  {asked.answered ? "Answered by the sources" : "Open"}
                </span>
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      {outline && edit ? (
        <OutlineEditor edit={{ ...edit, outline }} name={name} asked={outcomes} data={data} />
      ) : outline ? (
        <div className="hairline py-4">
          <h3 className="text-footnote font-semibold">Outline</h3>
          <OutlineView outline={outline} name={name} asked={outcomes} data={data} />
        </div>
      ) : null}

      {noted.length > 0 ? (
        <div className="hairline py-4">
          <h3 className="text-footnote font-semibold">What each source gave</h3>
          <ul className="flex flex-col">
            {noted.map((source) => (
              <li
                key={source.id}
                className="hairline flex flex-col gap-2 py-3 last:border-b-0 last:pb-0"
              >
                <span className="text-headline">{name(source.id)}</span>
                <ul className="flex flex-col gap-2 text-footnote">
                  {source.takeaways.map((takeaway, n) => (
                    // biome-ignore lint/suspicious/noArrayIndexKey: model output can repeat; a static list
                    <li key={`${n}:${takeaway.fact}`} className="flex flex-col gap-1">
                      <span>{takeaway.fact}</span>
                      {takeaway.quotes.map((quote, n) => (
                        // biome-ignore lint/suspicious/noArrayIndexKey: model output can repeat; a static list
                        <span key={`${n}:${quote}`} className="text-muted-foreground">
                          “{quote}” <span className="text-caption">· exact in this source</span>
                        </span>
                      ))}
                    </li>
                  ))}
                </ul>
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      {notes && notes.dropped_quotes.length > 0 ? (
        <div className="hairline flex flex-col gap-2 py-4">
          <h3 className="text-footnote font-semibold text-status-review-text">
            Not found in its source
          </h3>
          <p className="text-caption font-normal text-muted-foreground">
            Words the research offered as quotes that its source doesn't hold. Left out of the notes
            and the story.
          </p>
          <ul className="flex flex-col gap-1 text-footnote text-muted-foreground">
            {notes.dropped_quotes.map((text, n) => (
              // biome-ignore lint/suspicious/noArrayIndexKey: model output can repeat; a static list
              <li key={`${n}:${text}`}>{unquoted(text)}</li>
            ))}
          </ul>
        </div>
      ) : null}
    </section>
  );
}

function Corroboration({ added, tried }: { added: string[]; tried: boolean | null }) {
  if (added.length > 0) {
    return (
      <p className="text-footnote text-muted-foreground">Corroboration found {added.join(", ")}.</p>
    );
  }
  if (tried) {
    return (
      <p className="text-footnote text-muted-foreground">
        Corroboration looked for another outlet and found none.
      </p>
    );
  }
  return null;
}

/** Unchecked words, with any quote marks of their own taken off: never shown as a quote. */
function unquoted(text: string): string {
  return text.replace(/^["'“”‘’«»„]+|["'“”‘’«»„]+$/g, "");
}

export function OutlineView({
  outline,
  name,
  asked: outcomes = {},
  data = [],
}: {
  outline: Outline;
  name: (id: string) => string;
  asked?: Record<string, string>;
  data?: DataStep[];
}) {
  return (
    <>
      <p className="mt-2 text-body">
        <span className="text-caption text-muted-foreground">Lede · </span>
        {outline.lede}
      </p>
      <ol className="mt-2 flex list-decimal flex-col gap-2 pl-6 text-body">
        {outline.points.map((point, n) => (
          // biome-ignore lint/suspicious/noArrayIndexKey: model output can repeat; a static list
          <li key={`${n}:${point.text}`}>
            {point.text}
            <span className="block text-caption font-normal text-muted-foreground">
              {point.via.map(name).join(", ")}
            </span>
            {(point.needs ?? []).map((need) => (
              <div key={need} className="flex flex-col gap-1">
                <span className="block text-caption font-normal text-muted-foreground">
                  Needs: {need} · {outcomes[need] ?? "Not asked"}
                </span>
                <DataBox steps={stepsForNeed(data, need)} label="What the database gave" />
              </div>
            ))}
          </li>
        ))}
      </ol>
    </>
  );
}

function OutlineEditor({
  edit,
  name,
  asked: outcomes,
  data,
}: {
  edit: OutlineEdit;
  name: (id: string) => string;
  asked: Record<string, string>;
  data: DataStep[];
}) {
  const [open, setOpen] = useState(false);
  const { outline, onChange, disabled } = edit;
  const setPoint = (at: number, text: string) =>
    onChange({
      ...outline,
      points: outline.points.map((p, n) => (n === at ? { ...p, text } : p)),
    });
  return (
    <div className="hairline py-4">
      <div className="flex items-center justify-between gap-3">
        <h3 className="text-footnote font-semibold">
          Outline
          {edit.edited ? (
            <span className="ml-2 font-normal text-muted-foreground">· edited</span>
          ) : null}
        </h3>
        <div className="flex gap-2">
          {edit.edited ? (
            <Button size="xs" variant="ghost" disabled={disabled} onClick={() => onChange(null)}>
              Undo changes
            </Button>
          ) : null}
          <Button
            size="xs"
            variant="ghost"
            disabled={disabled}
            aria-expanded={open}
            onClick={() => setOpen((o) => !o)}
          >
            {open ? "Done" : "Edit outline"}
          </Button>
        </div>
      </div>
      {open && !disabled ? (
        <div className="mt-3 flex flex-col gap-3">
          <div className="flex flex-col gap-1">
            <span className="text-caption text-muted-foreground">Lede</span>
            <Textarea
              aria-label="Lede"
              value={outline.lede}
              maxLength={300}
              onChange={(event) => onChange({ ...outline, lede: event.target.value })}
            />
          </div>
          <ol className="flex flex-col gap-3">
            {outline.points.map((point, n) => (
              // biome-ignore lint/suspicious/noArrayIndexKey: points are edited in place, never reordered
              <li key={n} className="flex flex-col gap-1">
                <span className="flex items-center justify-between text-caption text-muted-foreground">
                  <span>
                    Point {n + 1} · {point.via.map(name).join(", ")}
                  </span>
                  <Button
                    size="icon-xs"
                    variant="ghost"
                    aria-label={`Leave out point ${n + 1}`}
                    disabled={outline.points.length === 1}
                    onClick={() =>
                      onChange({ ...outline, points: outline.points.filter((_, at) => at !== n) })
                    }
                  >
                    <X />
                  </Button>
                </span>
                <Textarea
                  aria-label={`Point ${n + 1}`}
                  value={point.text}
                  maxLength={300}
                  onChange={(event) => setPoint(n, event.target.value)}
                />
              </li>
            ))}
          </ol>
          <p className="text-caption font-normal text-muted-foreground">
            Each point keeps its sources. A quote must match its source word for word, or the story
            isn't written.
          </p>
        </div>
      ) : (
        <OutlineView outline={outline} name={name} asked={outcomes} data={data} />
      )}
    </div>
  );
}
