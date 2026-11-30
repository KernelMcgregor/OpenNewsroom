"use client";

import Link from "next/link";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Pane } from "@/components/ui/pane";
import { Textarea } from "@/components/ui/textarea";
import type { StorySummary } from "@/lib/api-types";
import { isBlocked } from "@/lib/desk";

/**
 * The approval bar (style guide §7): thick glass, floating over the page. Approve is the
 * prominent action; a story the verifier blocked asks first, listing its problems, because
 * approving it puts your name on an override. Rejecting asks why: the reason goes on the record.
 */
export function ActionBar({
  story,
  busy,
  refused,
  onApprove,
  onReject,
  onDismissRefusal,
  write,
}: {
  story: StorySummary;
  busy: boolean;
  /** Why the server just refused a plain approval: today's re-check failed (ADR 0031). */
  refused: string | null;
  onApprove: (despiteProblems: boolean) => void;
  onReject: (reason: string) => void;
  onDismissRefusal: () => void;
  /** A story waiting to be written (ADR 0045): Write article instead of Approve. */
  write?: { writing: boolean; edited: boolean; onWrite: () => void; yourselfHref: string };
}) {
  const [asked, setAsked] = useState(false);
  const confirming = asked || refused !== null;
  const setConfirming = (open: boolean) => {
    setAsked(open);
    if (!open) onDismissRefusal();
  };
  const [rejecting, setRejecting] = useState(false);
  const [reason, setReason] = useState("");
  const blocked = isBlocked(story);

  return (
    <>
      <div className="pointer-events-none sticky bottom-6 z-10 flex justify-center">
        <Pane
          variant="thick"
          radius={24}
          className="pointer-events-auto flex items-center gap-3 px-3 py-2.5"
        >
          <span role="status" className="px-2 text-footnote text-muted-foreground">
            {write
              ? write.writing
                ? "Writing and checking…"
                : write.edited
                  ? "Ready to write · outline edited"
                  : "Ready to write"
              : story.author === "human"
                ? "Yours · not fact-checked"
                : blocked
                  ? "Blocked by the verifier"
                  : "Waiting for you"}
          </span>
          <Button
            variant="destructive"
            tinted
            disabled={busy || write?.writing}
            onClick={() => {
              setReason("");
              setRejecting(true);
            }}
          >
            Reject
          </Button>
          {write && !write.writing && !busy ? (
            // I'll write it (ADR 0046): the person writes it on its own page.
            <Button asChild>
              <Link href={write.yourselfHref}>I'll write it</Link>
            </Button>
          ) : null}
          {write ? (
            <Button variant="prominent" disabled={busy || write.writing} onClick={write.onWrite}>
              Write article
            </Button>
          ) : (
            <Button
              variant="prominent"
              disabled={busy}
              onClick={() => (blocked ? setConfirming(true) : onApprove(false))}
            >
              {blocked ? "Approve anyway…" : "Approve"}
            </Button>
          )}
        </Pane>
      </div>

      <Dialog open={confirming} onOpenChange={setConfirming}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Approve despite problems?</DialogTitle>
            <DialogDescription>
              {refused
                ? "Checked again against today's data, this story fails. Approving it publishes it anyway, with your name on the override."
                : "The verifier blocked this story. Approving it publishes it anyway, with your name on the override."}
            </DialogDescription>
          </DialogHeader>
          <ul className="flex max-h-48 flex-col gap-1.5 overflow-y-auto text-footnote">
            {refused ? (
              <li>· {refused}</li>
            ) : (
              story.problems.map((problem) => <li key={problem}>· {problem}</li>)
            )}
          </ul>
          <DialogFooter>
            <Button onClick={() => setConfirming(false)}>Cancel</Button>
            <Button
              variant="destructive"
              disabled={busy}
              onClick={() => {
                setConfirming(false);
                onApprove(true);
              }}
            >
              Approve anyway
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <Dialog open={rejecting} onOpenChange={setRejecting}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Reject this story?</DialogTitle>
            <DialogDescription>
              Say why: it goes on the story's record, and frees its sources for later stories.
            </DialogDescription>
          </DialogHeader>
          <Textarea
            aria-label="Why reject it"
            placeholder="Not news on this beat, wrong angle, a source I don't trust…"
            value={reason}
            maxLength={500}
            onChange={(event) => setReason(event.target.value)}
          />
          <DialogFooter>
            <Button onClick={() => setRejecting(false)}>Cancel</Button>
            <Button
              variant="destructive"
              disabled={busy || reason.trim() === ""}
              onClick={() => {
                setRejecting(false);
                onReject(reason.trim());
              }}
            >
              Reject
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}
