"use client";

import Link from "next/link";
import { useState } from "react";
import { toast } from "sonner";
import { Kicker } from "@/components/editorial";
import { Button } from "@/components/ui/button";
import { settleLead } from "@/lib/api";
import type { Need } from "@/lib/api-types";
import { beatName, when } from "@/lib/desk";
import { asApiError } from "@/lib/load";

const KIND: Record<Need["kind"], string> = {
  schema_changed: "Database",
  suggestion: "Published story",
  lead: "Lead",
};

const LEAD: Record<"change" | "answer", string> = {
  change: "Changed",
  answer: "Answered",
};

/** Something in Needs you that isn't a story (ADRs 0072, 0079): what it is, and where it's
 * settled. Status by the kicker's dot, as a story's (§10). A lead also says what changed or what
 * answered our question, and is used (Done) or dismissed here; dismissing an answer reopens the
 * question. Its text is our copy or scraped text: plain text. */
export function NeedRow({ need, onSettled }: { need: Need; onSettled?: () => void }) {
  const [busy, setBusy] = useState(false);

  async function settle(how: "done" | "dismissed") {
    if (need.lead == null) return;
    setBusy(true);
    try {
      await settleLead(need.lead, how);
      toast(how === "done" ? "Marked done." : "Dismissed.");
      onSettled?.();
    } catch (failure) {
      toast.error(asApiError(failure).message);
    } finally {
      setBusy(false);
    }
  }

  const kicker = need.lead_kind ? LEAD[need.lead_kind] : KIND[need.kind];
  const parts = [need.beat ? beatName(need.beat) : null, kicker, `since ${when(need.at)}`];
  return (
    <div className="hairline grid grid-cols-1 items-center gap-4 py-4 sm:grid-cols-[minmax(0,1fr)_auto]">
      <div className="min-w-0">
        <Kicker tone="review" parts={parts.filter((p): p is string => Boolean(p))} />
        <p className="mt-1 text-pretty font-serif text-row-title">
          {need.href ? (
            <Link href={need.href} className="hover:underline">
              {need.title}
            </Link>
          ) : (
            need.title
          )}
        </p>
        <p className="mt-1 text-footnote text-muted-foreground">{need.detail}</p>
      </div>
      <div className="flex flex-wrap gap-2">
        {need.href ? (
          <Button asChild variant="prominent" tinted size="sm">
            <Link href={need.href}>Review</Link>
          </Button>
        ) : null}
        {need.lead != null ? (
          <>
            <Button size="sm" variant="ghost" disabled={busy} onClick={() => settle("done")}>
              Done
            </Button>
            <Button size="sm" variant="ghost" disabled={busy} onClick={() => settle("dismissed")}>
              Dismiss
            </Button>
          </>
        ) : null}
      </div>
    </div>
  );
}
