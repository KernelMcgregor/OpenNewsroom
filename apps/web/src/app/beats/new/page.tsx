"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { DeskShell } from "@/components/desk-shell";
import { NameIt } from "@/components/probe/name-it";
import { Created, Playback } from "@/components/probe/playback";
import { Question } from "@/components/probe/question";
import { React as ReactToStories } from "@/components/probe/react";
import { Understanding } from "@/components/probe/understanding";
import { Problem } from "@/components/problem";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import {
  type ApiError,
  answerProbe,
  confirmProbe,
  editProbe,
  enoughProbe,
  getProbe,
  nextProbe,
  reactProbe,
  startProbe,
} from "@/lib/api";
import { asApiError } from "@/lib/load";
import type { Probe } from "@/lib/probe-types";

const TITLE: Record<Probe["status"], string> = {
  asking: "A few questions",
  reacting: "Would you cover these?",
  playback: "Here's what I understood",
  confirmed: "Ready",
};

/**
 * "Add a beat" (docs/beat-probe.md, Interfaces): name it and describe it, answer a few
 * questions while the beat fills in on the right, check the playback, confirm. The probe lives
 * in the desk API; the page keeps only its id in the address, so a reload picks it back up.
 */
function AddBeat() {
  const router = useRouter();
  const id = useSearchParams().get("probe");
  const [probe, setProbe] = useState<Probe | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);
  const [refresh, setRefresh] = useState(0);

  // A probe this page already holds isn't fetched again; `refresh` retries a failed fetch.
  // biome-ignore lint/correctness/useExhaustiveDependencies: `refresh` is the retry trigger
  useEffect(() => {
    if (!id) {
      setProbe(null);
      return;
    }
    if (probe?.id === id) return;
    let live = true;
    setError(null);
    getProbe(id).then(
      (found) => live && setProbe(found),
      (failure) => live && setError(asApiError(failure)),
    );
    return () => {
      live = false;
    };
  }, [id, refresh]);

  /** One step; true when it went through (an editor stays open with its text when not). */
  async function act(run: () => Promise<Probe>): Promise<boolean> {
    setBusy(true);
    setError(null);
    try {
      const next = await run();
      setProbe(next);
      if (next.id !== id) router.replace(`/beats/new?probe=${encodeURIComponent(next.id)}`);
      return true;
    } catch (failure) {
      setError(asApiError(failure));
      return false;
    } finally {
      setBusy(false);
    }
  }

  const loading = id !== null && probe === null && error === null;
  const title = probe ? TITLE[probe.status] : "Add a beat";

  return (
    <DeskShell refresh={probe?.status === "confirmed" ? 1 : 0}>
      <main className="mx-auto w-full max-w-front-page px-4 pt-8 pb-36 sm:px-10 sm:pt-10">
        <header className="masthead-rule pb-4">
          {probe ? (
            <p className="text-kicker uppercase text-muted-foreground">Add a beat · {probe.name}</p>
          ) : null}
          <h1 className="mt-2 font-serif text-lead sm:text-masthead">{title}</h1>
        </header>
        {error ? (
          <div className="mt-8">
            <Problem error={error} retry={() => setRefresh((n) => n + 1)} />
          </div>
        ) : null}
        {loading ? (
          <div
            role="status"
            aria-busy="true"
            aria-label="Loading"
            className="mt-8 flex flex-col gap-4"
          >
            <Skeleton className="h-4 w-40" />
            <Skeleton className="h-10 w-full max-w-article" />
          </div>
        ) : null}
        {id === null && probe === null ? (
          <NameIt busy={busy} onStart={(name, text) => act(() => startProbe(name, text))} />
        ) : null}
        {probe?.status === "asking" && probe.question ? (
          <div className="mt-7 grid grid-cols-1 gap-x-10 gap-y-10 lg:grid-cols-12">
            <div className="lg:col-span-7">
              <Question
                probe={probe}
                busy={busy}
                onAnswer={(answer) =>
                  act(() => answerProbe(probe.id, probe.question?.id ?? "", answer))
                }
                onEnough={() => act(() => enoughProbe(probe.id))}
              />
            </div>
            <aside className="lg:col-span-5">
              <Understanding slots={probe.slots} />
            </aside>
          </div>
        ) : null}
        {probe?.status === "asking" && !probe.question ? (
          <div className="mt-8 flex max-w-article flex-col gap-4">
            {probe.problems.map((problem) => (
              <p key={problem} className="text-footnote text-muted-foreground">
                {problem}
              </p>
            ))}
            <div className="flex">
              <Button
                variant="prominent"
                disabled={busy}
                onClick={() => act(() => nextProbe(probe.id))}
              >
                {busy ? "Thinking…" : "Ask again"}
              </Button>
            </div>
          </div>
        ) : null}
        {probe?.status === "reacting" ? (
          <div className="mt-7 grid grid-cols-1 gap-x-10 gap-y-10 lg:grid-cols-12">
            <div className="lg:col-span-7">
              <ReactToStories
                probe={probe}
                busy={busy}
                onReact={(example, reaction, reasons) =>
                  act(() => reactProbe(probe.id, example, reaction, reasons))
                }
                onEnough={() => act(() => enoughProbe(probe.id))}
              />
            </div>
            <aside className="lg:col-span-5">
              <Understanding slots={probe.slots} />
            </aside>
          </div>
        ) : null}
        {probe?.status === "playback" ? (
          <Playback
            probe={probe}
            busy={busy}
            onEdit={(slot, text) => act(() => editProbe(probe.id, slot, text))}
            onConfirm={() => act(() => confirmProbe(probe.id))}
          />
        ) : null}
        {probe?.status === "confirmed" ? <Created probe={probe} /> : null}
      </main>
    </DeskShell>
  );
}

export default function AddBeatPage() {
  return (
    <Suspense>
      <AddBeat />
    </Suspense>
  );
}
