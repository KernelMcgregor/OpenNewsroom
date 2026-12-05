"use client";

import Link from "next/link";
import { useId, useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Textarea } from "@/components/ui/textarea";
import { recordFacts, retractClaim } from "@/lib/api";
import type { ClaimFactState, FactRef, UnrecordedClaim } from "@/lib/api-types";
import { when } from "@/lib/desk";
import { asApiError } from "@/lib/load";

const STATE_WORD: Record<FactRef["state"], string> = {
  current: "Current",
  superseded: "Superseded",
  retracted: "Retracted",
};

function storyHref(id: string): string {
  return `/story?id=${encodeURIComponent(id)}`;
}

/** What one fact says: its value when it has one, else its claim. Model output: plain text. */
function said(ref: FactRef): string {
  return ref.value ?? ref.text;
}

/** A claim as the facts ledger holds it once its story went out (ADR 0074): superseded by a
 * newer report, or retracted (by whom, why), with the other facts on its key; and Retract, for
 * a claim that's wrong. Retracting tells memory the claim is wrong: never current again, never
 * offered to the consistency judge or the writer. It doesn't change the story's copy. */
export function ClaimFacts({
  storyId,
  position,
  fact,
  unrecorded,
  canRetract,
  onChanged,
}: {
  storyId: string;
  position: number;
  fact: ClaimFactState | undefined;
  /** The ledger couldn't keep it when the story went out (#263): said, with Record again. */
  unrecorded?: UnrecordedClaim;
  /** An agent's story that went out: its claims can be retracted, recorded or not yet. */
  canRetract: boolean;
  /** Read the story again: a retraction can change other claims' history too. */
  onChanged?: () => void;
}) {
  // What the retract answered, shown until the story's own read catches up
  const [answered, setAnswered] = useState<ClaimFactState | null>(null);
  const shown = fact?.state === "retracted" ? fact : (answered ?? fact);
  const historyId = useId();
  const [asking, setAsking] = useState(false);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState(false);

  async function retract() {
    setBusy(true);
    try {
      setAnswered(await retractClaim(storyId, position, reason.trim()));
      setAsking(false);
      setReason("");
      toast("Retracted. It's history now, never current.");
      onChanged?.();
    } catch (failure) {
      toast.error(asApiError(failure).message);
      // Retracted elsewhere meanwhile, or retracted but not read back: show what's stored
      setAsking(false);
      setReason("");
      onChanged?.();
    } finally {
      setBusy(false);
    }
  }

  async function record() {
    setBusy(true);
    try {
      const left = await recordFacts(storyId);
      if (left.unrecorded.some((u) => u.position === position)) {
        toast.error("Still couldn't record it. Try again later.");
      } else {
        toast("Recorded in the facts ledger.");
      }
    } catch (failure) {
      toast.error(asApiError(failure).message);
    } finally {
      setBusy(false);
      onChanged?.();
    }
  }

  const history = shown?.history ?? [];
  const retractable = canRetract && shown?.state !== "retracted";
  const missing = shown || !canRetract ? undefined : unrecorded; // only a live agent story
  if (!shown && !retractable && !missing) return null;
  return (
    <div className="flex flex-col gap-1 pl-4">
      {missing ? (
        <p className="text-caption text-status-review-text">
          Not in the facts ledger
          <span className="font-normal text-muted-foreground">
            {" "}
            · {when(missing.at)} · {missing.error}
          </span>{" "}
          <button
            type="button"
            onClick={record}
            disabled={busy}
            className="rounded-sm text-caption font-normal text-pane-accent-text underline-offset-2 outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring"
          >
            Record again
          </button>
        </p>
      ) : null}
      {shown?.state === "retracted" ? (
        <p className="text-caption text-status-blocked-text">
          Retracted
          {shown.retracted ? (
            <span className="font-normal text-muted-foreground">
              {" "}
              · {when(shown.retracted.at)} · {shown.retracted.by}: {shown.retracted.reason}
            </span>
          ) : (
            <span className="font-normal text-muted-foreground">
              {" "}
              · who and why weren't recorded
            </span>
          )}
        </p>
      ) : null}
      {shown?.state === "superseded" && shown.superseded_by ? (
        <p className="text-caption text-muted-foreground">
          <span className="font-semibold text-foreground">Superseded</span> · now{" "}
          <Link
            href={storyHref(shown.superseded_by.story_id)}
            className="text-pane-accent-text underline"
          >
            {said(shown.superseded_by)}
          </Link>{" "}
          · {when(shown.superseded_by.valid_at)}
        </p>
      ) : null}
      {history.length > 0 || retractable ? (
        <div className="flex flex-wrap items-center gap-x-3">
          {history.length > 0 ? (
            <button
              type="button"
              aria-expanded={open}
              aria-controls={historyId}
              onClick={() => setOpen(!open)}
              className="rounded-sm text-caption underline-offset-2 outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring text-pane-accent-text"
            >
              {open ? "Hide history" : `History (${history.length})`}
            </button>
          ) : null}
          {retractable ? (
            <button
              type="button"
              onClick={() => setAsking(true)}
              disabled={busy}
              className="rounded-sm text-caption underline-offset-2 outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring text-muted-foreground"
            >
              Retract
            </button>
          ) : null}
        </div>
      ) : null}
      {open ? (
        <ol id={historyId} aria-label="Other reports on this" className="flex flex-col gap-1 pt-1">
          {history.map((ref) => (
            <li
              key={`${ref.story_id}-${ref.position}`}
              className="flex flex-wrap gap-x-2 text-caption"
            >
              <span className="text-muted-foreground">{when(ref.valid_at)}</span>
              <Link href={storyHref(ref.story_id)} className="text-pane-accent-text underline">
                {said(ref)}
              </Link>
              <span
                className={
                  ref.state === "retracted"
                    ? "text-status-blocked-text"
                    : ref.state === "current"
                      ? "text-foreground"
                      : "text-muted-foreground"
                }
              >
                {STATE_WORD[ref.state]}
                {ref.kind !== "fact" ? ` · ${ref.kind}` : ""}
              </span>
            </li>
          ))}
        </ol>
      ) : null}
      <Dialog
        open={asking}
        onOpenChange={(next) => {
          if (busy) return; // never closed mid-request
          setAsking(next);
          if (!next) setReason("");
        }}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Retract this claim?</DialogTitle>
            <DialogDescription>
              It stays on record as retracted, and is never offered again as something a new story
              must agree with. The published story isn't changed: write a correction for that.
            </DialogDescription>
          </DialogHeader>
          <Textarea
            aria-label="Why retract it"
            placeholder="The date was wrong, the source corrected it…"
            value={reason}
            maxLength={500}
            onChange={(event) => setReason(event.target.value)}
          />
          <DialogFooter>
            <Button
              disabled={busy}
              onClick={() => {
                setAsking(false);
                setReason("");
              }}
            >
              Cancel
            </Button>
            <Button
              variant="destructive"
              disabled={busy || reason.trim() === ""}
              onClick={() => void retract()}
            >
              Retract
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
