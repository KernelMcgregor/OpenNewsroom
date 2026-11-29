"use client";

import { useState } from "react";
import { SectionHead } from "@/components/editorial";
import { FieldTextarea } from "@/components/field";
import { Button } from "@/components/ui/button";
import type { Probe } from "@/lib/probe-types";

/** Step 2: one question at a time, in serif, with quick-reply chips and room to type. */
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
  const [text, setText] = useState("");
  const question = probe.question;
  if (!question) return null;
  const send = (answer: string) => {
    if (!busy && answer.trim()) {
      onAnswer(answer.trim());
      setText("");
    }
  };
  return (
    <section aria-labelledby="question" className="flex flex-col">
      <SectionHead
        id="question"
        label="Question"
        count={`${probe.asked + 1} of about ${probe.max_questions}`}
      />
      <div
        role="progressbar"
        aria-label="Questions asked"
        aria-valuemin={0}
        aria-valuemax={probe.max_questions}
        aria-valuenow={probe.asked}
        className="mt-2 h-0.5 bg-rule-hairline"
      >
        <div
          className="h-full bg-rule-strong"
          style={{ width: `${(100 * probe.asked) / Math.max(1, probe.max_questions)}%` }}
        />
      </div>
      <p className="mt-6 text-balance font-serif text-lead">{question.text}</p>
      {question.chips.length > 0 ? (
        <fieldset className="mt-6 flex flex-wrap gap-2" aria-label="Quick replies">
          {question.chips.map((chip) => (
            <Button
              key={chip}
              tinted
              variant="prominent"
              disabled={busy}
              onClick={() => send(chip)}
            >
              {chip}
            </Button>
          ))}
        </fieldset>
      ) : null}
      <form
        className="mt-6 flex flex-col gap-3"
        onSubmit={(event) => {
          event.preventDefault();
          send(text);
        }}
      >
        <FieldTextarea
          aria-label="Your answer"
          placeholder="Or say it in your own words"
          value={text}
          rows={2}
          maxLength={1000}
          disabled={busy}
          onChange={(event) => setText(event.target.value)}
        />
        <div className="flex flex-wrap items-center gap-3">
          <Button type="submit" disabled={busy || !text.trim()}>
            Answer
          </Button>
          <Button type="button" variant="ghost" disabled={busy} onClick={onEnough}>
            That's enough, show me what you understood
          </Button>
          {busy ? (
            <span role="status" className="text-footnote text-muted-foreground">
              Thinking…
            </span>
          ) : null}
        </div>
      </form>
    </section>
  );
}
