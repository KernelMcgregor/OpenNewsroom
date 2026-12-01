"use client";

import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { toast } from "sonner";
import { DeskShell } from "@/components/desk-shell";
import { BeatSettingsForm } from "@/components/probe/beat-settings-form";
import { Problem } from "@/components/problem";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { getBeatSettings, listVoices, saveBeatSettings } from "@/lib/api";
import type { BeatSettingsPage, Voice } from "@/lib/api-types";
import { changed, editable, editProblem, type StepSettings, toSend } from "@/lib/beat-settings";
import { asApiError, useLoad } from "@/lib/load";

function Loading() {
  return (
    <div role="status" aria-busy="true" aria-label="Loading" className="mt-7 flex flex-col gap-10">
      {[0, 1, 2].map((n) => (
        <div key={n} className="flex flex-col gap-4">
          <div className="section-rule pt-3">
            <Skeleton className="h-3 w-20" />
          </div>
          {[0, 1].map((row) => (
            <div key={row} className="hairline grid gap-3 pb-4 md:grid-cols-2 md:gap-10">
              <div className="flex flex-col gap-2">
                <Skeleton className="h-4 w-32" />
                <Skeleton className="h-3 w-64 max-w-full" />
              </div>
              <Skeleton className="h-10 w-full" />
            </div>
          ))}
        </div>
      ))}
    </div>
  );
}

/**
 * A beat's settings (ADR 0067; docs/memory.md, Settings pages): everything chosen in Add a beat,
 * changed later. The same form as step 1, on the white page. The whole set saves at once, after
 * the same checks the probe makes; a save made on settings someone else has since changed is
 * refused, never merged.
 */
function BeatSettings() {
  const slug = useSearchParams().get("beat") ?? "";
  const [reload, setReload] = useState(0);
  // No beat chosen: nothing to fetch, and the page says so.
  const loaded = useLoad(
    () => (slug ? getBeatSettings(slug) : new Promise<never>(() => {})),
    [slug, reload],
  );
  const [held, setPage] = useState<BeatSettingsPage | null>(null);
  // Only this beat's: after moving to another beat, the last one's form never shows or saves.
  const page = held?.beat === slug ? held : null;
  const [settings, setSettings] = useState<StepSettings>({});
  const [voices, setVoices] = useState<Voice[]>([]);
  const [saving, setSaving] = useState(false);
  const [refusal, setRefusal] = useState<{ message: string; stale: boolean } | null>(null);

  useEffect(() => {
    listVoices().then(setVoices, () => setVoices([])); // without them, only the voice it has
  }, []);
  useEffect(() => {
    if (loaded.state !== "ready") return;
    setPage(loaded.value);
    setSettings(editable(loaded.value.settings));
    setRefusal(null);
  }, [loaded]);

  const read = page ? editable(page.settings) : null;
  const dirty = read !== null && changed(read, settings);
  const problem = read ? editProblem(read, settings) : null;

  async function save() {
    if (!page || !dirty || problem) return;
    setSaving(true);
    setRefusal(null);
    try {
      const saved = await saveBeatSettings(slug, toSend(settings) ?? {}, page.updated);
      setPage(saved);
      setSettings(editable(saved.settings));
      toast("Saved. A running sweep uses them from its next start.");
    } catch (failure) {
      const error = asApiError(failure);
      if (error.unreachable) toast.error(error.message);
      else setRefusal({ message: error.message, stale: error.status === 409 });
    } finally {
      setSaving(false);
    }
  }

  return (
    <DeskShell>
      <main className="mx-auto w-full max-w-front-page px-4 pt-8 pb-36 sm:px-10 sm:pt-10">
        <header className="masthead-rule pb-4">
          <p className="text-kicker uppercase text-muted-foreground">Beat settings</p>
          {page || loaded.state !== "loading" || !slug ? (
            <h1 className="mt-2 font-serif text-lead sm:text-masthead">
              {page?.name ?? (slug || "Beat settings")}
            </h1>
          ) : (
            <Skeleton className="mt-3 h-12 w-64" />
          )}
          <p className="mt-3 max-w-article text-footnote text-muted-foreground">
            Everything chosen when the beat was added. A running sweep uses changes from its next
            start.
          </p>
        </header>
        <div className="max-w-article">
          {!slug ? (
            <p className="mt-8 text-body text-muted-foreground">
              No beat chosen. Open a beat's settings from the gear on its row in the sidebar.
            </p>
          ) : null}
          {slug && page === null && loaded.state === "loading" ? <Loading /> : null}
          {slug && page === null && loaded.state === "error" ? (
            <div className="mt-8">
              <Problem error={loaded.error} retry={() => setReload((n) => n + 1)} />
            </div>
          ) : null}
          {page ? (
            <form
              className="mt-8 flex flex-col gap-8"
              onSubmit={(event) => {
                event.preventDefault();
                void save();
              }}
            >
              <BeatSettingsForm
                settings={settings}
                voices={voices}
                disabled={saving}
                onChange={setSettings}
                edit={{ voice: page.voice, kept: page.kept, schedule: page.settings.schedule }}
              />
              <div className="flex flex-col gap-3">
                <div className="flex items-center gap-3">
                  <Button
                    type="submit"
                    variant="prominent"
                    disabled={!dirty || saving || problem !== null}
                  >
                    {saving ? "Saving…" : "Save"}
                  </Button>
                  <Button
                    type="button"
                    variant="ghost"
                    disabled={!dirty || saving}
                    onClick={() => {
                      if (read) setSettings(read);
                      setRefusal(null);
                    }}
                  >
                    Undo changes
                  </Button>
                </div>
                <div role="status" className="text-footnote">
                  {problem ? <p className="text-muted-foreground">{problem}</p> : null}
                  {refusal ? (
                    <p className="text-status-blocked-text">
                      {refusal.stale
                        ? "Someone saved this beat since you opened it. Reload to see their changes, then make yours again."
                        : refusal.message}{" "}
                      {refusal.stale ? (
                        <button
                          type="button"
                          onClick={() => setReload((n) => n + 1)}
                          className="text-pane-accent-text underline-offset-4 hover:underline"
                        >
                          Reload
                        </button>
                      ) : null}
                    </p>
                  ) : null}
                </div>
              </div>
            </form>
          ) : null}
        </div>
      </main>
    </DeskShell>
  );
}

export default function Page() {
  return (
    <Suspense>
      <BeatSettings />
    </Suspense>
  );
}
