"use client";

import { useState } from "react";
import { toast } from "sonner";
import { Dot } from "@/components/editorial";
import { Button } from "@/components/ui/button";
import { settleSuggestion } from "@/lib/api";
import type { Suggestion } from "@/lib/api-types";
import { when } from "@/lib/desk";
import { asApiError } from "@/lib/load";

/** What the nightly re-check suggests for this published story (ADR 0072): an answer it rests
 * on changed since. The person writes the correction or follow-up; this only says so, and
 * lets them mark it done or dismiss it. Nothing here changes the story. */
export function Suggested({ suggestions }: { suggestions: Suggestion[] }) {
  const [waiting, setWaiting] = useState(suggestions);
  const [busy, setBusy] = useState<number | null>(null);
  if (waiting.length === 0) return null;
  async function settle(id: number, how: "done" | "dismissed") {
    setBusy(id);
    try {
      await settleSuggestion(id, how);
      setWaiting((all) => all.filter((s) => s.id !== id));
      toast(how === "done" ? "Marked done." : "Dismissed.");
    } catch (failure) {
      toast.error(asApiError(failure).message);
    } finally {
      setBusy(null);
    }
  }
  return (
    <section
      id="suggested"
      aria-label="Suggested by the nightly re-check"
      className="mt-6 max-w-article scroll-mt-8"
    >
      {waiting.map((s) => (
        <div key={s.id} className="hairline flex flex-col gap-2 py-4">
          <p className="flex items-center gap-2 text-caption uppercase tracking-wide text-status-review-text">
            <Dot tone="review" />
            {s.kind === "correction" ? "Correction suggested" : "Follow-up suggested"} ·{" "}
            {when(s.found)}
          </p>
          <p className="text-footnote">{s.detail}</p>
          <div className="flex flex-wrap gap-2">
            <Button
              size="sm"
              variant="prominent"
              disabled={busy !== null}
              onClick={() => void settle(s.id, "done")}
            >
              Mark done
            </Button>
            <Button
              size="sm"
              variant="ghost"
              disabled={busy !== null}
              onClick={() => void settle(s.id, "dismissed")}
            >
              Dismiss
            </Button>
          </div>
        </div>
      ))}
    </section>
  );
}
