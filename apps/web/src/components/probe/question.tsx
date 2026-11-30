"use client";

import { Check } from "lucide-react";
import { useState } from "react";
import { classes } from "@/components/editorial";
import { FieldTextarea } from "@/components/field";
import { Button } from "@/components/ui/button";
import type { Probe } from "@/lib/probe-types";

/** The answer as sent: the lines ticked, then the owner's own words. One ticked line alone is
 * sent exactly as written, so the desk knows it was a quick reply (it never vouches for a
 * source: ADR 0035). */
export function answerFrom(chips: string[], ticked: string[], ownWords: string): string {
  const parts = [...chips.filter((c) => ticked.includes(c)), ownWords.trim()].filter(Boolean);
  return parts.join("; ");
}

function Tick({ on }: { on: boolean }) {
  return (
    <span
      aria-hidden
      className={classes(
        "flex size-6 shrink-0 items-center justify-center rounded-full border",
        on ? "border-primary bg-primary text-primary-foreground" : "border-field-border",
      )}
    >
      {on ? <Check className="size-4" strokeWidth={2.5} /> : null}
    </span>
  );
}

/** Step 2: one question, the focus of the page. Tick any of the lines, or say it in your own
 * words on the last one, then Answer. */
export function Question({
  probe,
  busy,
  onAnswer,
  onEnough,
}: {
  probe: Probe;
  busy: boolean;
  onAnswer: (answer: string) => void;
  onEnough: () => void;
}) {
  const question = probe.question;
  const [ticked, setTicked] = useState<string[]>([]);
  const [ownWords, setOwnWords] = useState("");
  const [askedId, setAskedId] = useState(question?.id);
  if (question && question.id !== askedId) {
    // A new question: start with nothing ticked.
    setAskedId(question.id);
    setTicked([]);
    setOwnWords("");
  }
  if (!question) return null;
  // A custom voice's question (ADR 0057): one of its choices, as written, and nothing else.
  const choice = question.mode === "choice";
  const answer = choice ? (ticked[0] ?? "") : answerFrom(question.chips, ticked, ownWords);
  const toggle = (chip: string) =>
    setTicked(ticked.includes(chip) ? ticked.filter((c) => c !== chip) : [...ticked, chip]);
  return (
    <section aria-labelledby="question" className="flex flex-col">
      <p className="text-kicker uppercase text-muted-foreground">Question {probe.asked + 1}</p>
      <h2 id="question" className="mt-2 text-balance font-serif text-lead">
        {question.text}
      </h2>
      <p className="mt-2 text-footnote text-muted-foreground">
        {choice ? "Choose one." : "Choose all that apply."}
      </p>
      <form
        className="mt-5 flex flex-col"
        onSubmit={(event) => {
          event.preventDefault();
          if (!busy && answer) onAnswer(answer);
        }}
      >
        <fieldset className="section-rule flex flex-col" aria-label="Your answer" disabled={busy}>
          {question.chips.map((chip) => (
            <label
              key={chip}
              className="hairline flex w-full cursor-pointer items-center gap-4 py-4 has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-ring has-[:disabled]:opacity-50"
            >
              <input
                type={choice ? "radio" : "checkbox"}
                name={choice ? `choice-${question.id}` : undefined}
                className="sr-only"
                checked={ticked.includes(chip)}
                onChange={() => (choice ? setTicked([chip]) : toggle(chip))}
              />
              <Tick on={ticked.includes(chip)} />
              <span className="text-dek">{chip}</span>
            </label>
          ))}
          {choice ? null : (
            <div className="hairline flex w-full items-start gap-4 py-3">
              <span className="mt-2.5">
                <Tick on={Boolean(ownWords.trim())} />
              </span>
              <FieldTextarea
                aria-label="In your own words"
                value={ownWords}
                onChange={(event) => setOwnWords(event.target.value)}
                onKeyDown={(event) => {
                  // Enter answers; Shift-Enter starts a new line.
                  if (event.key === "Enter" && !event.shiftKey) {
                    event.preventDefault();
                    event.currentTarget.form?.requestSubmit();
                  }
                }}
                maxLength={1000}
                rows={1}
                placeholder="In your own words"
                className="min-h-11 flex-1 py-2.5"
              />
            </div>
          )}
        </fieldset>
        <div className="mt-6 flex flex-wrap items-center gap-4">
          <Button type="submit" variant="prominent" disabled={busy || !answer}>
            Answer
          </Button>
          <Button type="button" variant="ghost" disabled={busy} onClick={onEnough}>
            That's enough, show me stories
          </Button>
        </div>
      </form>
    </section>
  );
}
