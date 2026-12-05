"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { toast } from "sonner";
import { DeskShell } from "@/components/desk-shell";
import { Quiet, SectionHead } from "@/components/editorial";
import { Problem } from "@/components/problem";
import { Masthead } from "@/components/today/masthead";
import { NeedRow } from "@/components/today/need-row";
import {
  LeadStory,
  QueuedRow,
  RowsSkeleton,
  StoryRow,
  storyHref,
} from "@/components/today/story-rows";
import { approveStory, listBeats, listNeeds, listStories } from "@/lib/api";
import type { StorySummary } from "@/lib/api-types";
import { beatName, dailyCount, needsYouOrder, utcDay } from "@/lib/desk";
import { asApiError, useLoad } from "@/lib/load";

/**
 * Today (style guide §10): the desk's front page. What needs a person, then what's done today,
 * under a masthead with the day's count against the cap. Sections the desk API can't fill yet
 * (Writing now, Up next, Developing) stay hidden rather than showing invented numbers.
 */
function Today() {
  const router = useRouter();
  const beat = useSearchParams().get("beat") ?? undefined;
  const [refresh, setRefresh] = useState(0);
  const [busy, setBusy] = useState(false);
  const beats = useLoad(listBeats, []);
  // Needs you: the queue, and stories waiting to be written (auto-write off, ADR 0045).
  const queued = useLoad(
    async () =>
      (
        await Promise.all([
          listStories("ready_to_write", { beat, limit: 500 }),
          listStories("queued", { beat, limit: 500 }),
        ])
      ).flat(),
    [beat, refresh],
  );
  // Needs you beyond stories (ADR 0072): a changed database, say. A failure to list them hides
  // them, never the stories.
  const needsOwner = useLoad(() => listNeeds(beat), [beat, refresh]);
  const others = needsOwner.state === "ready" ? needsOwner.value : [];
  // Counted and "nothing needs you" said only once these are in too (a failure hides them)
  const settled = needsOwner.state !== "loading";
  // Newest first, so today's stories are all in the first 500 unless a day makes more.
  const recent = useLoad(() => listStories("all", { beat, limit: 500 }), [beat, refresh]);

  const now = new Date();
  const count =
    beats.state === "ready" && recent.state === "ready"
      ? dailyCount(recent.value, beats.value, now, beat)
      : null;
  // By the day it was filed (the engine's own count does the same): the summary carries no
  // approval or publish time yet.
  const done =
    recent.state === "ready"
      ? recent.value.filter(
          (s) =>
            (s.status === "approved" || s.status === "published") &&
            utcDay(s.created) === utcDay(now),
        )
      : [];

  async function approve(story: StorySummary) {
    setBusy(true);
    try {
      const result = await approveStory(story.id, false);
      const published = `Approved. Published to ${result.published.join(", ") || "nothing yet"}.`;
      if (result.failed.length) {
        const why = result.failed.map((c) => `${c}: ${result.errors[c] ?? "failed"}`);
        toast.warning(`${published} Not published to ${why.join("; ")}.`);
      } else {
        toast(published);
      }
    } catch (error) {
      const failure = asApiError(error);
      if (failure.status === 409 && failure.message.includes("despite-problems")) {
        // Today's re-check fails it: the override is decided on the story page, not here.
        toast.warning(`Checked again, this story now fails: ${failure.message}`);
        router.push(storyHref(story, "checks"));
      } else {
        toast.error(failure.message);
      }
    } finally {
      setBusy(false);
      setRefresh((n) => n + 1);
    }
  }

  const retry = () => setRefresh((n) => n + 1);
  const failed = [beats, queued, recent].find((l) => l.state === "error");

  return (
    <DeskShell refresh={refresh}>
      <main className="mx-auto w-full max-w-front-page px-4 pt-8 pb-36 sm:px-10 sm:pt-10">
        <Masthead
          title="Today's lineup"
          scope={
            beat
              ? (beats.state === "ready" && beats.value.find((b) => b.beat === beat)?.name) ||
                beatName(beat)
              : "All beats"
          }
          count={failed ? undefined : count}
        />
        {failed?.state === "error" ? (
          <div className="mt-8">
            <Problem error={failed.error} retry={retry} />
          </div>
        ) : (
          <div className="grid grid-cols-1 gap-x-10 lg:grid-cols-12">
            <section aria-labelledby="needs-you" className="mt-7 lg:col-span-8">
              <SectionHead
                id="needs-you"
                label="Needs you"
                tone="review"
                count={
                  queued.state === "ready" && settled
                    ? queued.value.length + others.length
                    : undefined
                }
              />
              {queued.state === "loading" ? <RowsSkeleton lead rows={2} /> : null}
              {queued.state === "ready" &&
              settled &&
              queued.value.length === 0 &&
              others.length === 0 ? (
                <Quiet>Nothing needs you right now.</Quiet>
              ) : null}
              {queued.state === "ready"
                ? needsYouOrder(queued.value).map((story, n) =>
                    n === 0 ? (
                      <LeadStory key={story.id} story={story} busy={busy} onApprove={approve} />
                    ) : (
                      <QueuedRow key={story.id} story={story} busy={busy} onApprove={approve} />
                    ),
                  )
                : null}
              {/* After the stories, once they're in: a queue that fails to load says so above */}
              {queued.state === "ready"
                ? others.map((need) => (
                    <NeedRow
                      key={`${need.kind}:${need.lead ?? need.suggestion ?? need.href}`}
                      need={need}
                      onSettled={() => setRefresh((n) => n + 1)}
                    />
                  ))
                : null}
            </section>
            <aside aria-labelledby="done-today" className="mt-7 lg:col-span-4">
              <SectionHead
                id="done-today"
                label="Done today"
                tone="verified"
                count={recent.state === "ready" ? done.length : undefined}
              />
              {recent.state === "loading" ? <RowsSkeleton rows={2} /> : null}
              {recent.state === "ready" && done.length === 0 ? (
                <Quiet>Nothing approved or published yet today.</Quiet>
              ) : null}
              {done.map((story) => (
                <StoryRow key={story.id} story={story} rail />
              ))}
            </aside>
          </div>
        )}
      </main>
    </DeskShell>
  );
}

export default function TodayPage() {
  return (
    <Suspense>
      <Today />
    </Suspense>
  );
}
