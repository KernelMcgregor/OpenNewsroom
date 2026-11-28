"use client";

import { Badge } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/skeleton";
import type { StorySummary } from "@/lib/api-types";
import { cn } from "@/lib/utils";
import { VerdictCounts, VerdictDot } from "./verdict";

export function when(stamp: string): string {
  const date = new Date(stamp);
  return Number.isNaN(date.getTime())
    ? stamp
    : date.toLocaleString(undefined, {
        month: "short",
        day: "numeric",
        hour: "2-digit",
        minute: "2-digit",
      });
}

/** The drafts, newest first: a solid list (it's read, not chrome). */
export function StoryList({
  stories,
  selected,
  onSelect,
}: {
  stories: StorySummary[];
  selected: string | null;
  onSelect: (id: string) => void;
}) {
  return (
    <ul aria-label="Stories" className="desk-solid flex flex-col overflow-hidden rounded-panel">
      {stories.map((story) => {
        const blocked = story.outcome === "block";
        const active = story.id === selected;
        return (
          <li key={story.id} className="border-b border-border last:border-b-0">
            <button
              type="button"
              onClick={() => onSelect(story.id)}
              aria-current={active ? "true" : undefined}
              className={cn(
                "flex w-full flex-col gap-1.5 px-4 py-3 text-left outline-none transition-colors focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring",
                active ? "bg-muted" : "hover:bg-muted/60",
              )}
            >
              <span className="flex items-center gap-2 text-caption text-muted-foreground">
                {blocked ? <VerdictDot verdict="fail" /> : null}
                <span className="uppercase tracking-wide">{story.type.replace("_", " ")}</span>
                <span>·</span>
                <span>{story.beat}</span>
                <span>·</span>
                <span>{when(story.created)}</span>
              </span>
              <span className="text-headline">{story.headline}</span>
              <span className="flex flex-wrap items-center gap-2">
                <VerdictCounts counts={story.claims} />
                {blocked ? <Badge variant="destructive">Blocked</Badge> : null}
                {story.status !== "queued" ? <Badge>{story.status}</Badge> : null}
              </span>
            </button>
          </li>
        );
      })}
    </ul>
  );
}

export function StoryListSkeleton() {
  return (
    <div
      className="desk-solid flex flex-col gap-4 rounded-panel p-4"
      role="status"
      aria-busy="true"
      aria-label="Loading stories"
    >
      {[0, 1, 2, 3].map((n) => (
        <div key={n} className="flex flex-col gap-2">
          <Skeleton className="h-3 w-40" />
          <Skeleton className="h-5 w-full" />
          <Skeleton className="h-3 w-28" />
        </div>
      ))}
    </div>
  );
}
