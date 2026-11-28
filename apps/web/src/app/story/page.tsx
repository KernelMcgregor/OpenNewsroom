"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { toast } from "sonner";
import { DeskShell } from "@/components/desk-shell";
import { Quiet } from "@/components/editorial";
import { Problem } from "@/components/problem";
import { ActionBar } from "@/components/story/action-bar";
import { StoryReader, StoryReaderSkeleton } from "@/components/story/story-reader";
import { approveStory, getStory, rejectStory } from "@/lib/api";
import { asApiError, useLoad } from "@/lib/load";

/**
 * One story, read as a newspaper page with every claim inspectable. A queued story carries the
 * approval bar (the screen's one thick surface); approving or rejecting goes back to Today.
 */
function Story() {
  const router = useRouter();
  const id = useSearchParams().get("id");
  const [reload, setReload] = useState(0);
  const [busy, setBusy] = useState(false);
  const [refused, setRefused] = useState<string | null>(null);
  const detail = useLoad(() => (id ? getStory(id) : Promise.resolve(null)), [id, reload]);

  async function act(run: () => Promise<void>) {
    setBusy(true);
    try {
      await run();
      router.push("/"); // busy stays on: the page is going away
    } catch (error) {
      setBusy(false);
      const failure = asApiError(error);
      // A plain approval the re-check now fails: offer the same confirmed override.
      if (failure.status === 409 && failure.message.includes("despite-problems")) {
        setRefused(failure.message);
      } else {
        toast.error(failure.message);
      }
    }
  }

  const story = detail.state === "ready" ? (detail.value?.summary ?? null) : null;

  // "Open check" links to #checks, which exists only once the story has loaded.
  useEffect(() => {
    if (story === null) return;
    const target = window.location.hash.slice(1);
    if (target) document.getElementById(target)?.scrollIntoView();
  }, [story]);

  return (
    <DeskShell>
      <main className="mx-auto w-full max-w-front-page px-4 pt-8 pb-36 sm:px-10 sm:pt-10">
        {detail.state === "loading" ? <StoryReaderSkeleton /> : null}
        {detail.state === "error" ? (
          <Problem error={detail.error} retry={() => setReload((n) => n + 1)} />
        ) : null}
        {detail.state === "ready" && detail.value === null ? (
          <Quiet>No story chosen. Pick one from Today.</Quiet>
        ) : null}
        {detail.state === "ready" && detail.value ? <StoryReader detail={detail.value} /> : null}
        {story && story.status === "queued" ? (
          <ActionBar
            story={story}
            busy={busy}
            refused={refused}
            onDismissRefusal={() => setRefused(null)}
            onApprove={(despite) =>
              act(async () => {
                setRefused(null);
                const done = await approveStory(story.id, despite);
                const published = `Approved. Published to ${done.published.join(", ") || "nothing yet"}.`;
                if (done.failed.length) {
                  const why = done.failed.map((c) => `${c}: ${done.errors[c] ?? "failed"}`);
                  toast.warning(`${published} Not published to ${why.join("; ")}.`);
                } else {
                  toast(published);
                }
              })
            }
            onReject={(reason) =>
              act(async () => {
                await rejectStory(story.id, reason);
                toast("Rejected.");
              })
            }
          />
        ) : null}
      </main>
    </DeskShell>
  );
}

export default function StoryPage() {
  return (
    <Suspense>
      <Story />
    </Suspense>
  );
}
