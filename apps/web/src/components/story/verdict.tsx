import type { Verdict } from "@/lib/claims";
import { cn } from "@/lib/utils";

/** The status token for each verdict (style guide §3): meaning only, never decoration. */
export const VERDICT_STYLE: Record<
  Verdict,
  { label: string; dot: string; text: string; underline: string }
> = {
  pass: {
    label: "Verified",
    dot: "bg-status-verified",
    text: "text-status-verified-text",
    underline: "decoration-status-verified",
  },
  needs_review: {
    label: "Needs review",
    dot: "bg-status-review",
    text: "text-status-review-text",
    underline: "decoration-status-review",
  },
  fail: {
    label: "Failed",
    dot: "bg-status-blocked",
    text: "text-status-blocked-text",
    underline: "decoration-status-blocked",
  },
};

export function VerdictDot({ verdict, className }: { verdict: Verdict; className?: string }) {
  return (
    <span
      aria-hidden
      className={cn(
        "inline-block size-2 shrink-0 rounded-full",
        VERDICT_STYLE[verdict].dot,
        className,
      )}
    />
  );
}

/** "3 verified · 1 needs review · 1 failed", in words, with each verdict's dot. */
export function VerdictCounts({
  counts,
}: {
  counts: { pass: number; needs_review: number; fail: number };
}) {
  const shown = (["fail", "needs_review", "pass"] as const).filter((v) => counts[v] > 0);
  if (shown.length === 0)
    return <span className="text-footnote text-muted-foreground">No claims</span>;
  return (
    <span className="flex flex-wrap items-center gap-x-3 gap-y-1 text-footnote">
      {shown.map((v) => (
        <span key={v} className="flex items-center gap-1.5">
          <VerdictDot verdict={v} />
          {counts[v]} {VERDICT_STYLE[v].label.toLowerCase()}
        </span>
      ))}
    </span>
  );
}
