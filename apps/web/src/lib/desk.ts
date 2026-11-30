/**
 * The desk's rules for showing stories (style guide §10), kept out of the components so they
 * are tested on their own. Everything here reads what the desk API served; nothing invents a
 * number or a reason.
 */
import type { Beat, StorySummary } from "@/lib/api-types";

/** "city-hall" → "City Hall": a beat's slug as a name, until beats carry their own. */
export function beatName(slug: string): string {
  return slug
    .split(/[-_\s]+/)
    .filter(Boolean)
    .map((word) => word.charAt(0).toUpperCase() + word.slice(1))
    .join(" ");
}

/** Beat identity dots (§10), by the beat's position in the beats list, wrapping after five. */
const BEAT_DOTS = ["bg-beat-1", "bg-beat-2", "bg-beat-3", "bg-beat-4", "bg-beat-5"] as const;

export function beatDot(beats: string[], slug: string): string {
  const at = Math.max(0, beats.indexOf(slug));
  return BEAT_DOTS[at % BEAT_DOTS.length] ?? BEAT_DOTS[0];
}

/** The verifier blocked it, or a claim failed. */
export function isBlocked(story: StorySummary): boolean {
  return story.outcome === "block" || story.claims.fail > 0;
}

/** Approving from a list needs a queued story with no failing or doubtful check (§10); anything
 * else is approved from the story page, where the override confirmation lives. */
export function canApproveHere(story: StorySummary): boolean {
  return (
    story.status === "queued" &&
    story.outcome === "pass" &&
    story.claims.fail === 0 &&
    story.claims.needs_review === 0 &&
    story.problems.length === 0 &&
    story.needs_human.length === 0
  );
}

/** Why a story waits for a person, in the verifier's own words. */
export function reasonOf(story: StorySummary): string | null {
  return story.problems[0] ?? story.needs_human[0] ?? null;
}

/** Breaking news waiting to be written comes first (ADR 0045), then stories a person can act
 * on, then blocked ones; newest first within each. */
export function needsYouOrder(stories: StorySummary[]): StorySummary[] {
  const newest = (a: StorySummary, b: StorySummary) => b.created.localeCompare(a.created);
  const breakingWaits = (s: StorySummary) => isWaiting(s) && s.type === "breaking";
  return [
    ...stories.filter(breakingWaits).sort(newest),
    ...stories.filter((s) => !breakingWaits(s) && !isBlocked(s)).sort(newest),
    ...stories.filter(isBlocked).sort(newest),
  ];
}

/** Researched and outlined, waiting for Write article: a beat with auto-write off (ADR 0044). */
export function isWaiting(story: StorySummary): boolean {
  return story.status === "ready_to_write";
}

/** Research over a day old (ADR 0044): facts about the present may have moved since. */
export function isStale(story: StorySummary, now: Date): boolean {
  return isWaiting(story) && now.getTime() - new Date(story.created).getTime() > 86_400_000;
}

/** "2026-11-27": the UTC day a stamp falls on. */
export function utcDay(moment: Date | string): string {
  return (typeof moment === "string" ? new Date(moment) : moment).toISOString().slice(0, 10);
}

export interface DailyCount {
  published: number;
  approved: number;
  waiting: number;
  blocked: number;
  cap: number;
}

/** Today's (UTC) stories against max_stories_per_day: the engine's own count, summed across
 * beats unless one is chosen. Rejected stories don't count. */
export function dailyCount(
  stories: StorySummary[],
  beats: Beat[],
  now: Date,
  beat?: string,
): DailyCount {
  const today = utcDay(now);
  const count: DailyCount = { published: 0, approved: 0, waiting: 0, blocked: 0, cap: 0 };
  for (const b of beats) if (!beat || b.beat === beat) count.cap += b.max_stories_per_day;
  for (const s of stories) {
    if ((beat && s.beat !== beat) || utcDay(s.created) !== today) continue;
    if (s.status === "published") count.published += 1;
    else if (s.status === "approved") count.approved += 1;
    else if (s.status === "queued") count[isBlocked(s) ? "blocked" : "waiting"] += 1;
    else if (s.status === "ready_to_write") count.waiting += 1; // counts toward the cap too
  }
  return count;
}

/** "Nov 27, 06:05 PM" in the reader's own time zone. */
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

/** "Breaking", "Stat feature": a story type as a word. */
export function typeName(type: string): string {
  const words = type.replaceAll("_", " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

export type Tone = "verified" | "review" | "blocked" | "active";

/** A story's state as one short word and the status colour of its dot (§10: no badges). */
export function statusOf(story: StorySummary): { word: string; tone: Tone | null } {
  switch (story.status) {
    case "published":
      return { word: "Published", tone: "verified" };
    case "approved":
      return { word: "Approved · not yet published", tone: "active" };
    case "rejected":
      return { word: "Rejected", tone: null };
    case "draft":
      return { word: "Draft", tone: null };
    case "ready_to_write":
      return story.writing
        ? { word: "Writing", tone: "active" }
        : { word: "Ready to write", tone: "review" };
    default:
      // A person's own story (ADR 0046): nothing checked it, so it says so.
      if (story.author === "human") return { word: "Yours · not fact-checked", tone: "review" };
      if (isBlocked(story)) return { word: "Blocked", tone: "blocked" };
      if (canApproveHere(story)) return { word: "Checks passed", tone: "verified" };
      return { word: "Needs review", tone: "review" };
  }
}
