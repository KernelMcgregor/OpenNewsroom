"use client";

import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";

/** Step 1: the beat's name in large serif, and the owner's description in their own words. */
export function NameIt({
  busy,
  onStart,
}: {
  busy: boolean;
  onStart: (name: string, description: string) => void;
}) {
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const ready = name.trim() !== "" && description.trim() !== "";
  return (
    <form
      className="mt-8 flex max-w-article flex-col gap-8"
      onSubmit={(event) => {
        event.preventDefault();
        if (ready && !busy) onStart(name.trim(), description.trim());
      }}
    >
      <label className="flex flex-col gap-2">
        <span className="text-kicker uppercase text-muted-foreground">Name it</span>
        <input
          value={name}
          onChange={(event) => setName(event.target.value)}
          maxLength={80}
          placeholder="Cage Notes"
          disabled={busy}
          className="hairline bg-transparent pb-2 font-serif text-lead outline-none placeholder:text-muted-foreground/60 focus-visible:border-b-rule-strong"
        />
      </label>
      <div className="flex flex-col gap-2">
        <label htmlFor="beat-description" className="text-kicker uppercase text-muted-foreground">
          Describe your beat in your own words
        </label>
        <Textarea
          id="beat-description"
          value={description}
          onChange={(event) => setDescription(event.target.value)}
          maxLength={2000}
          rows={5}
          disabled={busy}
          placeholder="UFC and top-tier MMA news for hardcore fans. Results fast, no boxing. I trust Ariel Helwani and the official UFC account."
        />
        <span className="text-footnote text-muted-foreground">
          What's in, what's out, whose word you trust. The more you say, the fewer questions.
        </span>
      </div>
      <div className="flex items-center gap-4">
        <Button type="submit" variant="prominent" disabled={!ready || busy}>
          {busy ? "Reading it…" : "Start"}
        </Button>
        {busy ? (
          <span role="status" className="text-footnote text-muted-foreground">
            Drafting the beat from your description.
          </span>
        ) : null}
      </div>
    </form>
  );
}
