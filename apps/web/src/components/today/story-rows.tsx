"use client";

import Link from "next/link";
import type { ReactNode } from "react";
import { useBeatName } from "@/components/beat-names";
import { classes, Kicker } from "@/components/editorial";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import type { StorySummary } from "@/lib/api-types";
import {
  canApproveHere,
  isBlocked,
  isStale,
  isWaiting,
  reasonOf,
  statusOf,
  typeName,
} from "@/lib/desk";

/** Why a story waits, in one quiet line: the verifier's words, or, for one waiting to be
 * written, that its research is over a day old (ADR 0044). */
function waitNote(story: StorySummary): string | null {
  if (isWaiting(story)) {
    if (story.writing) return null;
    // `created` is when its research was saved, until it's written.
    return isStale(story, new Date()) ? "Research over a day old: facts may have moved." : null;
  }
  return reasonOf(story);
}

export function storyHref(story: StorySummary, at?: "checks" | "research"): string {
  return `/story?id=${encodeURIComponent(story.id)}${at ? `#${at}` : ""}`;
}

function Kicked({
  story,
  extra,
  rail = false,
}: {
  story: StorySummary;
  extra?: string;
  rail?: boolean;
}) {
  const status = statusOf(story);
  const beatName = useBeatName();
  return (
    <Kicker
      tone={status.tone}
      parts={[beatName(story.beat), rail ? null : typeName(story.type), extra ?? status.word]}
    />
  );
}

/** A queued story's actions (§10): Review always; Approve only with nothing failing or doubtful;
 * a blocked story opens on its failed check. Nothing here edits the story. */
function Actions({
  story,
  busy,
  onApprove,
  lead = false,
}: {
  story: StorySummary;
  busy: boolean;
  onApprove: (story: StorySummary) => void;
  lead?: boolean;
}) {
  if (isWaiting(story)) {
    // Written from its own page, where its research and outline are (ADR 0045).
    return (
      <div className="flex">
        <Button asChild variant="prominent" tinted={!lead} size="sm">
          <Link href={storyHref(story, "research")}>
            {story.writing ? "Open" : "Write article"}
          </Link>
        </Button>
      </div>
    );
  }
  if (isBlocked(story)) {
    return (
      <div className="flex">
        <Button asChild variant="destructive" tinted size="sm">
          <Link href={storyHref(story, "checks")}>Open check</Link>
        </Button>
      </div>
    );
  }
  return (
    <div className="flex flex-wrap gap-2">
      <Button asChild variant="prominent" tinted={!lead} size="sm">
        <Link href={storyHref(story)}>Review</Link>
      </Button>
      {canApproveHere(story) ? (
        <Button size="sm" disabled={busy} onClick={() => onApprove(story)}>
          Approve
        </Button>
      ) : null}
    </div>
  );
}

/** The first story in Needs you: kicker, serif headline, dek and the reason it waits. */
export function LeadStory({
  story,
  busy,
  onApprove,
}: {
  story: StorySummary;
  busy: boolean;
  onApprove: (story: StorySummary) => void;
}) {
  const reason = waitNote(story);
  return (
    <article className="hairline pt-4 pb-6">
      <Kicked story={story} />
      <h3 className="mt-2 text-balance font-serif text-lead">
        <Link href={storyHref(story)} className="hover:underline">
          {story.headline}
        </Link>
      </h3>
      {story.dek ? (
        <p className="mt-3 font-serif text-dek text-muted-foreground">{story.dek}</p>
      ) : null}
      {reason ? <p className="mt-2 text-footnote text-muted-foreground">{reason}</p> : null}
      <div className="mt-4">
        <Actions story={story} busy={busy} onApprove={onApprove} lead />
      </div>
    </article>
  );
}

/** A story as one ruled row: kicker, serif title, a line of reason, and its actions. */
export function StoryRow({
  story,
  aside,
  extra,
  rail = false,
}: {
  story: StorySummary;
  aside?: ReactNode;
  extra?: string;
  /** in the right rail: the smaller serif title */
  rail?: boolean;
}) {
  const reason =
    story.status === "queued" || story.status === "ready_to_write" ? waitNote(story) : null;
  return (
    <div className="hairline grid grid-cols-1 items-center gap-4 py-4 sm:grid-cols-[minmax(0,1fr)_auto]">
      <div className="min-w-0">
        <Kicked story={story} extra={extra} rail={rail} />
        <p
          className={classes(
            "mt-1 text-pretty font-serif",
            rail ? "text-rail-title" : "text-row-title",
          )}
        >
          <Link href={storyHref(story)} className="hover:underline">
            {story.headline}
          </Link>
        </p>
        {reason ? <p className="mt-1 text-footnote text-muted-foreground">{reason}</p> : null}
      </div>
      {aside}
    </div>
  );
}

export function QueuedRow({
  story,
  busy,
  onApprove,
}: {
  story: StorySummary;
  busy: boolean;
  onApprove: (story: StorySummary) => void;
}) {
  return (
    <StoryRow story={story} aside={<Actions story={story} busy={busy} onApprove={onApprove} />} />
  );
}

export function RowsSkeleton({ rows = 3, lead = false }: { rows?: number; lead?: boolean }) {
  return (
    <div role="status" aria-busy="true" aria-label="Loading stories" className="flex flex-col">
      {lead ? (
        <div className="hairline flex flex-col gap-3 pt-4 pb-6">
          <Skeleton className="h-3 w-56" />
          <Skeleton className="h-10 w-full" />
          <Skeleton className="h-6 w-3/4" />
        </div>
      ) : null}
      {Array.from({ length: rows }, (_, n) => (
        // biome-ignore lint/suspicious/noArrayIndexKey: placeholders have no ids
        <div key={n} className="hairline flex flex-col gap-2 py-4">
          <Skeleton className="h-3 w-40" />
          <Skeleton className="h-5 w-2/3" />
        </div>
      ))}
    </div>
  );
}
