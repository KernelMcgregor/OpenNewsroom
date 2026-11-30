"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { DeskShell } from "@/components/desk-shell";
import type { OrbState } from "@/components/orb/orb";
import { NameIt } from "@/components/probe/name-it";
import { Created, Playback } from "@/components/probe/playback";
import { Question } from "@/components/probe/question";
import { React as ReactToStories } from "@/components/probe/react";
import { Answered, Understanding } from "@/components/probe/understanding";
import { Problem } from "@/components/problem";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { Working } from "@/components/working";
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
import { toSend } from "@/lib/beat-settings";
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
  // What's being done right now, shown under the title while it runs; null when idle.
  const [working, setWorking] = useState<{ label: string; state: OrbState } | null>(null);
  const busy = working !== null;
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
  async function act(
    label: string,
    run: () => Promise<Probe>,
    state: OrbState = "reasoning",
  ): Promise<boolean> {
    setWorking({ label, state });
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
      setWorking(null);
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
        {working ? (
          <div className="mt-6">
            <Working label={working.label} state={working.state} />
          </div>
        ) : null}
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
          <NameIt
            busy={busy}
            onStart={(name, text, settings) =>
              act("Reading your description and drafting the beat", () =>
                startProbe(name, text, toSend(settings)),
              )
            }
          />
        ) : null}
        {probe?.status === "asking" && probe.question ? (
          <div className="mt-6 grid grid-cols-1 gap-x-10 gap-y-8 lg:grid-cols-12">
            <div className="lg:col-span-7">
              <Question
                probe={probe}
                busy={busy}
                onAnswer={(answer) =>
                  act("Reading your answer and writing the next question", () =>
                    answerProbe(probe.id, probe.question?.id ?? "", answer),
                  )
                }
                onEnough={() =>
                  act(
                    "Finding stories for you to react to",
                    () => enoughProbe(probe.id),
                    "searching",
                  )
                }
              />
            </div>
            {/* The rail never makes the row taller than the question: it scrolls inside. */}
            <aside className="relative lg:col-span-5">
              <div className="flex flex-col gap-8 lg:absolute lg:inset-0 lg:overflow-y-auto lg:pr-2">
                <Answered answered={probe.answered} />
                <Understanding slots={probe.slots} settings={probe.settings} />
              </div>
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
                onClick={() => act("Writing the first question", () => nextProbe(probe.id))}
              >
                Ask again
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
                  act("Learning from your reaction", () =>
                    reactProbe(probe.id, example, reaction, reasons),
                  )
                }
                onEnough={() =>
                  act("Putting together what I understood", () => enoughProbe(probe.id))
                }
              />
            </div>
            <aside className="lg:col-span-5">
              <Understanding slots={probe.slots} settings={probe.settings} />
            </aside>
          </div>
        ) : null}
        {probe?.status === "playback" ? (
          <Playback
            probe={probe}
            busy={busy}
            onEdit={(slot, text) =>
              act("Rewriting that line from your words", () => editProbe(probe.id, slot, text))
            }
            onConfirm={() => act("Creating the beat", () => confirmProbe(probe.id), "working")}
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
