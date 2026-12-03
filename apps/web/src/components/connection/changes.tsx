"use client";

import { useId } from "react";
import { Dot, Quiet, SectionHead } from "@/components/editorial";
import { Button } from "@/components/ui/button";
import type { ConnectionDetail } from "@/lib/api-types";
import { when } from "@/lib/desk";

/**
 * A connection's schema changes (ADR 0072): each change found in its structure, open until the
 * owner reviews it. Until then a claim reading what it touched goes to a person. Reinterpret
 * redrafts the meanings the changes touched (the owner's words are kept, the redraft beside
 * them); Mark reviewed closes only the changes shown here.
 */
export function ChangesSection({
  detail,
  busy,
  onReview,
  onReinterpret,
}: {
  detail: ConnectionDetail;
  busy: string | null;
  onReview: (through: number) => void;
  onReinterpret: () => void;
}) {
  const id = useId();
  const history = detail.history ?? [];
  const open = history.filter((c) => !c.reviewed);
  const reviewed = history.filter((c) => c.reviewed);
  const items = open.reduce((n, c) => n + c.changes.length, 0);
  return (
    <section aria-labelledby={id} className="mt-10 max-w-article">
      <SectionHead
        id={id}
        label="Schema changes"
        tone={open.length ? "review" : undefined}
        count={open.length ? `${items} to review` : undefined}
      />
      {history.length === 0 ? <Quiet>No changes since its structure was first read.</Quiet> : null}
      {open.length > 0 ? (
        <>
          <p className="hairline py-4 text-footnote text-muted-foreground">
            Until you mark these reviewed, a claim that reads what they touched goes to a person.
            Reinterpret redrafts the meanings they touched; your own words stay, with the redraft
            beside them to accept.
          </p>
          <ol className="flex flex-col">
            {open.map((change) => (
              <li key={change.id} className="hairline flex flex-col gap-1 py-4">
                <p className="flex items-center gap-2 text-caption uppercase tracking-wide text-status-review-text">
                  <Dot tone="review" />
                  Found {when(change.found)}
                </p>
                <ul className="flex flex-col gap-0.5 text-footnote">
                  {change.changes.map((line) => (
                    <li key={line}>{line}</li>
                  ))}
                </ul>
              </li>
            ))}
          </ol>
          <div className="flex flex-wrap gap-2 py-4">
            <Button
              variant="prominent"
              disabled={busy !== null}
              onClick={() => onReview(Math.max(...open.map((c) => c.id)))}
            >
              {busy === "reviewed" ? "Marking…" : "Mark reviewed"}
            </Button>
            <Button variant="ghost" disabled={busy !== null} onClick={onReinterpret}>
              {busy === "reinterpret" ? "Reinterpreting…" : "Reinterpret"}
            </Button>
          </div>
        </>
      ) : null}
      {reviewed.length > 0 ? (
        <details className="hairline py-4">
          <summary className="cursor-pointer rounded-sm text-footnote font-medium outline-none focus-visible:ring-2 focus-visible:ring-ring">
            Reviewed ({reviewed.length})
          </summary>
          <ol className="mt-2 flex flex-col gap-3">
            {reviewed.map((change) => (
              <li key={change.id} className="flex flex-col gap-0.5 text-footnote">
                <span className="text-caption text-muted-foreground">
                  Found {when(change.found)} · reviewed {when(change.reviewed ?? change.found)}
                </span>
                {change.changes.map((line) => (
                  <span key={line}>{line}</span>
                ))}
              </li>
            ))}
          </ol>
        </details>
      ) : null}
    </section>
  );
}
