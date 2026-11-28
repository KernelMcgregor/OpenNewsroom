"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import { DeskShell } from "@/components/desk-shell";
import { ActionBar } from "@/components/queue/action-bar";
import { StoryList, StoryListSkeleton } from "@/components/queue/story-list";
import { StoryReader, StoryReaderSkeleton } from "@/components/queue/story-reader";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Toaster } from "@/components/ui/sonner";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import {
  ApiError,
  approveStory,
  getStory,
  type Listing,
  listStories,
  rejectStory,
} from "@/lib/api";
import type { StoryDetail, StorySummary } from "@/lib/api-types";

type Load<T> =
  | { state: "loading" }
  | { state: "error"; error: ApiError }
  | { state: "ready"; value: T };

const EMPTY: Record<Listing, string> = {
  queued: "Nothing is waiting for you. New stories land here after each sweep.",
  approved: "Nothing approved and waiting to publish.",
  published: "Nothing published yet.",
  rejected: "Nothing rejected.",
  all: "No stories yet. Run a sweep: uv run newsroom run <beat> --once",
};

function asApiError(error: unknown): ApiError {
  return error instanceof ApiError ? error : new ApiError(String(error), 0);
}

function Problem({ error, retry }: { error: ApiError; retry: () => void }) {
  return (
    <Alert className="desk-solid rounded-panel">
      <AlertTitle>
        {error.unreachable ? "Can't reach the desk API" : "Something went wrong"}
      </AlertTitle>
      <AlertDescription className="flex flex-col gap-2">
        {error.unreachable ? (
          <span>
            {error.message} Start it in a terminal with{" "}
            <code className="rounded bg-muted px-1">uv run newsroom serve</code>, then try again. If
            it says the port is in use, another program has it.
          </span>
        ) : (
          <span>{error.message}</span>
        )}
        <button
          type="button"
          onClick={retry}
          className="w-fit text-pane-accent-text underline-offset-4 hover:underline"
        >
          Try again
        </button>
      </AlertDescription>
    </Alert>
  );
}

export default function QueuePage() {
  const [listing, setListing] = useState<Listing>("queued");
  const [list, setList] = useState<Load<StorySummary[]>>({ state: "loading" });
  const [selected, setSelected] = useState<string | null>(null);
  const [detail, setDetail] = useState<Load<StoryDetail> | null>(null);
  const [waiting, setWaiting] = useState<number | undefined>(undefined);
  const [busy, setBusy] = useState(false);
  const [reload, setReload] = useState(0); // bumping it fetches the selected story again
  const [refused, setRefused] = useState<string | null>(null);
  const latest = useRef(0); // only the newest list request may land

  const loadList = useCallback(async (which: Listing, keep: string | null) => {
    const request = ++latest.current;
    setList({ state: "loading" });
    try {
      const stories = await listStories(which);
      if (request !== latest.current) return; // a newer listing was asked for meanwhile
      setList({ state: "ready", value: stories });
      if (which === "queued") setWaiting(stories.length);
      const next = stories.find((s) => s.id === keep)?.id ?? stories[0]?.id ?? null;
      setSelected(next);
    } catch (error) {
      if (request !== latest.current) return;
      setList({ state: "error", error: asApiError(error) });
      setSelected(null);
    }
  }, []);

  useEffect(() => {
    void loadList(listing, null);
  }, [listing, loadList]);

  // biome-ignore lint/correctness/useExhaustiveDependencies: `reload` is the retry trigger
  useEffect(() => {
    if (selected === null) {
      setDetail(null);
      return;
    }
    let live = true;
    setDetail({ state: "loading" });
    getStory(selected).then(
      (value) => live && setDetail({ state: "ready", value }),
      (error) => live && setDetail({ state: "error", error: asApiError(error) }),
    );
    return () => {
      live = false;
    };
  }, [selected, reload]);

  async function act(run: () => Promise<void>) {
    setBusy(true);
    try {
      await run();
      await loadList(listing, null);
    } catch (error) {
      const failure = asApiError(error);
      // A plain approval the re-check now fails: offer the same confirmed override.
      if (failure.status === 409 && failure.message.includes("despite-problems")) {
        setRefused(failure.message);
      } else {
        toast.error(failure.message);
      }
    } finally {
      setBusy(false);
    }
  }

  const story = detail?.state === "ready" ? detail.value.summary : null;

  return (
    <DeskShell
      title="Queue"
      waiting={waiting}
      toolbar={
        <ToggleGroup
          value={listing}
          onValueChange={(v) => setListing(v as Listing)}
          aria-label="Show"
        >
          <ToggleGroupItem value="queued">Waiting</ToggleGroupItem>
          <ToggleGroupItem value="approved">Approved</ToggleGroupItem>
          <ToggleGroupItem value="published">Published</ToggleGroupItem>
          <ToggleGroupItem value="rejected">Rejected</ToggleGroupItem>
          <ToggleGroupItem value="all">All</ToggleGroupItem>
        </ToggleGroup>
      }
    >
      <main className="grid grid-cols-1 gap-6 px-6 py-6 lg:grid-cols-[minmax(280px,360px)_1fr]">
        <div className="lg:sticky lg:top-20 lg:max-h-[calc(100svh-6rem)] lg:overflow-y-auto">
          {list.state === "loading" ? <StoryListSkeleton /> : null}
          {list.state === "error" ? (
            <Problem error={list.error} retry={() => void loadList(listing, selected)} />
          ) : null}
          {list.state === "ready" && list.value.length === 0 ? (
            <p className="desk-solid rounded-panel p-6 text-body text-muted-foreground">
              {EMPTY[listing]}
            </p>
          ) : null}
          {list.state === "ready" && list.value.length > 0 ? (
            <StoryList stories={list.value} selected={selected} onSelect={setSelected} />
          ) : null}
        </div>
        <div className="flex min-w-0 flex-col gap-6 pb-28">
          {detail?.state === "loading" ? <StoryReaderSkeleton /> : null}
          {detail?.state === "error" ? (
            <Problem error={detail.error} retry={() => setReload((n) => n + 1)} />
          ) : null}
          {detail?.state === "ready" ? <StoryReader detail={detail.value} /> : null}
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
        </div>
      </main>
      <Toaster />
    </DeskShell>
  );
}
