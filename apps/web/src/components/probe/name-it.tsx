"use client";

import { useEffect, useState } from "react";
import { FieldTextarea } from "@/components/field";
import { BeatSettingsForm } from "@/components/probe/beat-settings-form";
import { Button } from "@/components/ui/button";
import { listVoices } from "@/lib/api";
import type { Voice } from "@/lib/api-types";
import { quietProblem, type StepSettings, samplesProblem } from "@/lib/beat-settings";

/**
 * Step 1: the beat's name in large serif, the owner's description in their own words, and the
 * beat's settings with their defaults (ADR 0053).
 */
export function NameIt({
  busy,
  onStart,
}: {
  busy: boolean;
  onStart: (name: string, description: string, settings: StepSettings) => void;
}) {
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [settings, setSettings] = useState<StepSettings>({});
  const [voices, setVoices] = useState<Voice[]>([]);
  useEffect(() => {
    // Without the presets the probe still decides the voice, so a failed fetch only hides them.
    listVoices().then(setVoices, () => setVoices([]));
  }, []);
  const problem = samplesProblem(settings) ?? quietProblem(settings);
  const ready = name.trim() !== "" && description.trim() !== "" && problem === null;
  return (
    <form
      className="mt-8 flex max-w-article flex-col gap-8"
      onSubmit={(event) => {
        event.preventDefault();
        if (ready && !busy) onStart(name.trim(), description.trim(), settings);
      }}
    >
      <label className="flex flex-col gap-2">
        <span className="text-kicker uppercase text-muted-foreground">Name it</span>
        <input
          value={name}
          onChange={(event) => setName(event.target.value)}
          maxLength={80}
          placeholder="Name your beat"
          disabled={busy}
          className="hairline bg-transparent pb-2 font-serif text-lead outline-none placeholder:text-muted-foreground/60 focus-visible:border-b-rule-strong"
        />
      </label>
      <div className="flex flex-col gap-2">
        <label htmlFor="beat-description" className="text-kicker uppercase text-muted-foreground">
          Describe your beat in your own words
        </label>
        <FieldTextarea
          id="beat-description"
          value={description}
          onChange={(event) => setDescription(event.target.value)}
          maxLength={2000}
          rows={5}
          disabled={busy}
          placeholder="What's in, what's out, and whose word you trust. The more you say, the fewer questions."
        />
      </div>
      <div className="flex flex-col gap-2">
        <h2 className="text-kicker uppercase text-muted-foreground">How the beat works</h2>
        <p className="text-footnote text-muted-foreground">
          Every setting starts at its default. You can leave them all and change them later.
        </p>
        <BeatSettingsForm
          settings={settings}
          voices={voices}
          disabled={busy}
          onChange={setSettings}
        />
      </div>
      <div className="flex items-center gap-4">
        <Button
          type="submit"
          variant="prominent"
          disabled={!ready || busy}
          aria-describedby={problem ? "start-problem" : undefined}
        >
          {busy ? "Reading it…" : "Start"}
        </Button>
        <p id="start-problem" role="status" className="text-footnote text-muted-foreground">
          {problem}
        </p>
      </div>
    </form>
  );
}
