import type { ReactNode } from "react";
import type { Tone } from "@/lib/desk";
import { cn } from "@/lib/utils";

/** Joins classes without tailwind-merge: it reads our type tokens (text-kicker, text-section-label)
 * as colours and drops them next to a text colour. */
export function classes(...names: (string | false | null | undefined)[]): string {
  return names.filter(Boolean).join(" ");
}

/** The dot that carries a status (§10): fill colours, meaning only. */
export const TONE_DOT: Record<Tone, string> = {
  verified: "bg-status-verified",
  review: "bg-status-review",
  blocked: "bg-status-blocked",
  active: "bg-status-active",
};

/** Status as text, at AA contrast on white. */
export const TONE_TEXT: Record<Tone, string> = {
  verified: "text-status-verified-text",
  review: "text-status-review-text",
  blocked: "text-status-blocked-text",
  active: "text-pane-accent-text",
};

export function Dot({ tone, className }: { tone: Tone | null; className?: string }) {
  if (tone === null) return null;
  return (
    <span
      aria-hidden
      className={cn("inline-block size-2 shrink-0 rounded-full", TONE_DOT[tone], className)}
    />
  );
}

/** "● CITY HALL · BREAKING · NEEDS REVIEW": small sans capitals over a headline. */
export function Kicker({
  tone = null,
  parts,
  className,
}: {
  tone?: Tone | null;
  parts: (string | null | undefined)[];
  className?: string;
}) {
  return (
    <p
      className={classes(
        "flex items-center gap-2 text-kicker uppercase text-muted-foreground",
        className,
      )}
    >
      <Dot tone={tone} />
      <span>{parts.filter(Boolean).join(" · ")}</span>
    </p>
  );
}

/** A section's opening rule, its label and a quiet count (§10). */
export function SectionHead({
  id,
  label,
  count,
  tone,
  className,
}: {
  id: string;
  label: string;
  count?: ReactNode;
  tone?: Tone;
  className?: string;
}) {
  return (
    <h2
      id={id}
      className={classes(
        "section-rule flex items-baseline gap-2 pt-3 text-section-label uppercase",
        tone ? TONE_TEXT[tone] : null,
        className,
      )}
    >
      {label}
      {count !== undefined ? (
        <span className="font-medium normal-case tracking-normal text-muted-foreground">
          {count}
        </span>
      ) : null}
    </h2>
  );
}

/** One quiet line for an empty section: it says so, it doesn't disappear. */
export function Quiet({ children }: { children: ReactNode }) {
  return <p className="hairline py-4 text-footnote text-muted-foreground">{children}</p>;
}
