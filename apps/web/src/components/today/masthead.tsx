import { Dot } from "@/components/editorial";
import { Skeleton } from "@/components/ui/skeleton";
import type { DailyCount, Tone } from "@/lib/desk";
import { cn } from "@/lib/utils";

const SEGMENTS: { key: keyof Omit<DailyCount, "cap">; label: string; tone: Tone }[] = [
  { key: "published", label: "Published", tone: "verified" },
  { key: "approved", label: "Approved", tone: "active" },
  { key: "waiting", label: "Waiting", tone: "review" },
  { key: "blocked", label: "Blocked", tone: "blocked" },
];

const FILL: Record<Tone, string> = {
  verified: "bg-status-verified",
  active: "bg-status-active",
  review: "bg-status-review",
  blocked: "bg-status-blocked",
};

/** Today's stories against the daily cap (§10): one segment per story, in its state's colour,
 * then what's left of the cap in grey. It counts stories, not writing progress. */
function CountBar({ count }: { count: DailyCount }) {
  const made = count.published + count.approved + count.waiting + count.blocked;
  const left = Math.max(0, count.cap - made);
  const segments = SEGMENTS.flatMap(({ key, tone }) =>
    Array.from({ length: count[key] }, (_, n) => ({ id: `${key}-${n}`, tone })),
  );
  return (
    <div className="w-full sm:w-72">
      <p className="mb-2 flex justify-between text-caption font-normal text-muted-foreground">
        <span>Today&apos;s stories</span>
        <span>
          <strong className="font-semibold text-foreground">{made}</strong> of {count.cap} today
        </span>
      </p>
      <div
        role="progressbar"
        aria-label="Today's stories against the daily cap"
        aria-valuemin={0}
        aria-valuemax={Math.max(count.cap, made)}
        aria-valuenow={made}
        className="flex h-1.5 gap-1"
      >
        {segments.map((s) => (
          <span key={s.id} className={cn("flex-1 rounded-full", FILL[s.tone])} />
        ))}
        {left > 0 ? (
          <span className="rounded-full bg-rule-hairline" style={{ flexGrow: left }} />
        ) : null}
      </div>
      <ul className="mt-2 flex flex-wrap gap-3 text-caption font-normal text-muted-foreground">
        {SEGMENTS.map(({ key, label, tone }) => (
          <li key={key} className="flex items-center gap-1">
            <Dot tone={tone} /> {label}
          </li>
        ))}
      </ul>
    </div>
  );
}

/** The front page's head: date and beat, the serif title, the daily count, a double rule. */
export function Masthead({
  title,
  scope,
  count,
}: {
  title: string;
  scope: string;
  /** null while loading; undefined when it can't be had */
  count?: DailyCount | null;
}) {
  // The UTC day, the one the count is kept by.
  const date = new Date().toLocaleDateString(undefined, {
    weekday: "long",
    month: "long",
    day: "numeric",
    timeZone: "UTC",
  });
  return (
    <header className="masthead-rule flex flex-wrap items-end gap-4 pb-4">
      <div className="min-w-0">
        <p className="text-kicker uppercase text-muted-foreground" suppressHydrationWarning>
          {date} · {scope}
        </p>
        <h1 className="mt-2 font-serif text-lead sm:text-masthead">{title}</h1>
      </div>
      <div className="ml-auto w-full sm:w-auto">
        {count ? <CountBar count={count} /> : null}
        {count === null ? (
          <Skeleton className="h-12 w-full sm:w-72" aria-label="Loading today's count" />
        ) : null}
      </div>
    </header>
  );
}
