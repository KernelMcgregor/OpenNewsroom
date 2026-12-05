"use client";

import Link from "next/link";
import { useState } from "react";
import { SectionHead } from "@/components/editorial";
import { FieldTextarea } from "@/components/field";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import type { Probe, ProbeSlot } from "@/lib/probe-types";
import { AfterCreated } from "./after-created";
import { SettingSentences, SlotSentences } from "./understanding";

/** One slot of the playback, editable in place: the owner's correction, in their words. */
function PlaybackSlot({
  slot,
  busy,
  onEdit,
}: {
  slot: ProbeSlot;
  busy: boolean;
  /** true once saved: the editor stays open, with the owner's text, until it is */
  onEdit: (slot: string, text: string) => Promise<boolean>;
}) {
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState("");
  return (
    <section aria-labelledby={`slot-${slot.name}`} className="mt-7">
      <SectionHead
        id={`slot-${slot.name}`}
        label={slot.label}
        count={slot.required ? undefined : "optional"}
      />
      <div className="mt-3 flex flex-col gap-3">
        {editing ? (
          <form
            className="flex flex-col gap-3"
            onSubmit={async (event) => {
              event.preventDefault();
              if (text.trim() && (await onEdit(slot.name, text.trim()))) setEditing(false);
            }}
          >
            <FieldTextarea
              aria-label={`Correct ${slot.label}`}
              value={text}
              rows={3}
              maxLength={1000}
              onChange={(event) => setText(event.target.value)}
            />
            <div className="flex gap-2">
              <Button type="submit" size="sm" variant="prominent" disabled={busy || !text.trim()}>
                Save
              </Button>
              <Button type="button" size="sm" variant="ghost" onClick={() => setEditing(false)}>
                Cancel
              </Button>
            </div>
          </form>
        ) : (
          <>
            <SlotSentences slot={slot} serif />
            <div className="flex">
              <Button
                size="sm"
                variant="ghost"
                disabled={busy}
                aria-label={`Edit ${slot.label}`}
                onClick={() => {
                  setText(slot.sentences.join(" "));
                  setEditing(true);
                }}
              >
                Edit
              </Button>
            </div>
          </>
        )}
      </div>
    </section>
  );
}

/** Step 3: "Here's what I understood", every line editable, then one confirm. */
export function Playback({
  probe,
  busy,
  onEdit,
  onConfirm,
}: {
  probe: Probe;
  busy: boolean;
  onEdit: (slot: string, text: string) => Promise<boolean>;
  onConfirm: () => void;
}) {
  return (
    <div className="max-w-article">
      <p className="mt-6 text-footnote text-muted-foreground">
        Dotted lines are guesses from your description. Edit anything that's wrong.
      </p>
      {probe.slots.map((slot) => (
        <PlaybackSlot key={slot.name} slot={slot} busy={busy} onEdit={onEdit} />
      ))}
      {probe.settings.length > 0 ? (
        <section aria-labelledby="playback-settings" className="mt-7">
          <SectionHead id="playback-settings" label="Settings" />
          <div className="mt-3 flex flex-col gap-3">
            <SettingSentences settings={probe.settings} serif />
            <p className="text-footnote text-muted-foreground">
              These come from the first step. To change one now, go back and start again.
            </p>
          </div>
        </section>
      ) : null}
      {probe.problems.length > 0 ? (
        <Alert className="mt-8 rounded-group">
          <AlertTitle>Not ready yet: fix these, then confirm again</AlertTitle>
          <AlertDescription>
            <ul className="flex flex-col gap-1">
              {probe.problems.map((problem) => (
                <li key={problem}>{problem}</li>
              ))}
            </ul>
          </AlertDescription>
        </Alert>
      ) : null}
      <div className="section-rule mt-10 flex flex-wrap items-center gap-4 pt-6">
        <Button variant="prominent" disabled={busy} onClick={onConfirm}>
          {busy ? "Saving…" : "Confirm and create the beat"}
        </Button>
        <span className="text-footnote text-muted-foreground">
          {probe.publishes_alone
            ? // The API's own sentence: it knows whether breaking stories wait (ADR 0064).
              (probe.settings.find((s) => s.name === "approval")?.sentence ??
              "Clean, well-sourced stories publish on their own; you approve the rest.")
            : "Every story still waits for you to approve it."}
        </span>
      </div>
    </div>
  );
}

/** Step 4: the beat exists. */
export function Created({ probe }: { probe: Probe }) {
  return (
    <div className="mt-8 flex max-w-article flex-col gap-4">
      <p className="font-serif text-dek">
        {probe.name} is a beat now. Its stories arrive after its first sweep,{" "}
        {probe.publishes_alone
          ? "and any that don't publish on their own wait for you in Needs you."
          : "and each one waits for you in Needs you."}
      </p>
      {probe.beat ? <AfterCreated beat={probe.beat} /> : null}
      {probe.beat ? (
        <div className="mt-6 flex">
          <Button asChild variant="prominent">
            <Link href={`/?beat=${encodeURIComponent(probe.beat)}`}>Open {probe.name}</Link>
          </Button>
        </div>
      ) : null}
    </div>
  );
}
