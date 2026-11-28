"use client";

import { useState } from "react";
import { classes, Kicker, SectionHead } from "@/components/editorial";
import { Button } from "@/components/ui/button";
import { when } from "@/lib/desk";
import { safeHref } from "@/lib/links";
import type { Probe, ProbeExample, Reaction } from "@/lib/probe-types";

/** The reactions and their reason chips (docs/beat-probe.md, Example stories to react to). */
const REACTIONS: { value: Reaction; label: string; reasons: string[] }[] = [
  { value: "cover", label: "Cover it", reasons: ["Big news", "Right people", "Good source"] },
  {
    value: "maybe",
    label: "Maybe",
    reasons: ["Needs a second source", "Too early", "Better as a brief"],
  },
  { value: "skip", label: "Skip", reasons: ["Off topic", "Not news", "Bad source", "Too minor"] },
];

const SAID: Record<Reaction, string> = { cover: "Cover it", maybe: "Maybe", skip: "Skip" };

/** One story as an editorial row: what it is, where it's from, and three buttons. Its text is
 * scraped: shown as plain text, never as HTML. */
function ExampleRow({
  example,
  busy,
  onReact,
}: {
  example: ProbeExample;
  busy: boolean;
  onReact: (reaction: Reaction, reasons: string[]) => void;
}) {
  const [chosen, setChosen] = useState<Reaction | null>(null);
  const [reasons, setReasons] = useState<string[]>([]);
  const kind = example.kind === "hypothetical" ? "Hypothetical, not news" : "Real";
  const href = safeHref(example.url ?? undefined);
  const options = REACTIONS.find((r) => r.value === chosen);
  return (
    <article className="hairline flex flex-col gap-3 py-5">
      <Kicker
        tone={example.kind === "hypothetical" ? "review" : null}
        parts={[kind, example.source, example.published_at ? when(example.published_at) : null]}
      />
      <h3 className="text-pretty font-serif text-row-title">
        {href ? (
          <a
            href={href}
            target="_blank"
            rel="noopener noreferrer nofollow"
            className="hover:underline"
          >
            {example.headline}
          </a>
        ) : (
          example.headline
        )}
      </h3>
      {example.excerpt ? (
        <p className="line-clamp-3 whitespace-pre-line text-footnote text-muted-foreground">
          {example.excerpt}
        </p>
      ) : null}
      {example.reaction ? (
        <p className="text-footnote">
          <span className="font-semibold">{SAID[example.reaction]}</span>
          {example.reasons.length ? ` · ${example.reasons.join(", ")}` : ""}
        </p>
      ) : (
        <div className="flex flex-col gap-3">
          <fieldset className="flex flex-wrap gap-2" aria-label={`React to ${example.headline}`}>
            {REACTIONS.map((r) => (
              <Button
                key={r.value}
                size="sm"
                variant={r.value === "skip" ? "default" : "prominent"}
                tinted={chosen !== r.value}
                aria-pressed={chosen === r.value}
                disabled={busy}
                onClick={() => {
                  setChosen(r.value);
                  setReasons([]);
                }}
              >
                {r.label}
              </Button>
            ))}
          </fieldset>
          {options ? (
            <div className="flex flex-col gap-2">
              <fieldset className="flex flex-wrap gap-2" aria-label="Why (optional)">
                {options.reasons.map((reason) => {
                  const on = reasons.includes(reason);
                  return (
                    <button
                      key={reason}
                      type="button"
                      aria-pressed={on}
                      disabled={busy}
                      onClick={() =>
                        setReasons(on ? reasons.filter((r) => r !== reason) : [...reasons, reason])
                      }
                      className={classes(
                        "rounded-full px-3 py-1 text-caption outline-none focus-visible:ring-2 focus-visible:ring-ring",
                        on ? "bg-foreground text-background" : "hairline text-muted-foreground",
                      )}
                    >
                      {reason}
                    </button>
                  );
                })}
              </fieldset>
              <div className="flex">
                <Button size="sm" disabled={busy} onClick={() => onReact(options.value, reasons)}>
                  Done
                </Button>
              </div>
            </div>
          ) : null}
        </div>
      )}
    </article>
  );
}

/** Step 3: about ten stories to react to. People judge examples better than they write rules. */
export function React({
  probe,
  busy,
  onReact,
  onEnough,
}: {
  probe: Probe;
  busy: boolean;
  onReact: (exampleId: string, reaction: Reaction, reasons: string[]) => void;
  onEnough: () => void;
}) {
  const done = probe.examples.filter((e) => e.reaction !== null).length;
  return (
    <section aria-labelledby="react" className="max-w-article">
      <SectionHead
        id="react"
        label="React to stories"
        count={`${done} of ${probe.examples.length}`}
      />
      <p className="mt-3 text-footnote text-muted-foreground">
        Would this beat cover it? Quick reactions teach it what you want.
      </p>
      {probe.examples.length === 0 ? (
        <p className="hairline py-4 text-footnote text-muted-foreground">No stories to show yet.</p>
      ) : null}
      {probe.examples.map((example) => (
        <ExampleRow
          key={example.id}
          example={example}
          busy={busy}
          onReact={(reaction, reasons) => onReact(example.id, reaction, reasons)}
        />
      ))}
      <div className="section-rule mt-8 flex flex-wrap items-center gap-4 pt-6">
        <Button variant="prominent" disabled={busy} onClick={onEnough}>
          {done === probe.examples.length ? "Show me what you understood" : "That's enough"}
        </Button>
        {busy ? (
          <span role="status" className="text-footnote text-muted-foreground">
            Thinking…
          </span>
        ) : null}
      </div>
    </section>
  );
}
