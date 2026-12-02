"use client";

import { useSearchParams } from "next/navigation";
import { type ReactNode, Suspense, useEffect, useState } from "react";
import { toast } from "sonner";
import { BeatDetailsForm } from "@/components/beat/beat-details-form";
import { DataSection } from "@/components/beat/data-section";
import { DeskShell } from "@/components/desk-shell";
import { BeatSettingsForm } from "@/components/probe/beat-settings-form";
import { Problem } from "@/components/problem";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import {
  ApiError,
  getBeatDetails,
  getBeatSettings,
  listVoices,
  saveBeatDetails,
  saveBeatSettings,
} from "@/lib/api";
import type { BeatDetailsPage, BeatSettingsPage, Voice } from "@/lib/api-types";
import {
  type Details,
  detailsChanged,
  detailsOf,
  detailsProblem,
  toSendDetails,
} from "@/lib/beat-details";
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

/** Both parts of a beat, read from the same save: if one changed between the two reads, read
 * again, so the page holds one version of the beat (ADR 0067). */
async function loadBeat(
  slug: string,
): Promise<{ settings: BeatSettingsPage; details: BeatDetailsPage }> {
  for (let tries = 0; tries < 3; tries++) {
    const [settings, details] = await Promise.all([getBeatSettings(slug), getBeatDetails(slug)]);
    if (settings.updated === details.updated) return { settings, details };
  }
  throw new ApiError("The beat kept changing while it loaded. Try again.", 409);
}

type Refusal = { message: string; stale: boolean };

/**
 * A beat's settings (ADR 0067; docs/memory.md, Settings pages): everything chosen in Add a beat,
 * changed later. The rest of the beat first (its name, what counts as news, sources, entities,
 * budgets), then the step-1 settings, each saved whole with its own Save, after the same checks
 * a new beat gets. Both save the beat's one row, so they share its version: a save made after
 * someone else's is refused, never merged.
 */
function BeatSettings() {
  const slug = useSearchParams().get("beat") ?? "";
  const [reload, setReload] = useState(0);
  // No beat chosen: nothing to fetch, and the page says so.
  const loaded = useLoad(
    () => (slug ? loadBeat(slug) : new Promise<never>(() => {})),
    [slug, reload],
  );
  const [held, setHeld] = useState<{
    slug: string;
    version: string;
    settings: BeatSettingsPage;
    details: BeatDetailsPage;
  } | null>(null);
  // Only this beat's: after moving to another beat, the last one's forms never show or save.
  const beat = held?.slug === slug ? held : null;
  const [settings, setSettings] = useState<StepSettings>({});
  const [details, setDetails] = useState<Details | null>(null);
  const [voices, setVoices] = useState<Voice[]>([]);
  const [saving, setSaving] = useState<"settings" | "details" | null>(null);
  const [refusal, setRefusal] = useState<{ settings?: Refusal; details?: Refusal }>({});
  const [newsChanged, setNewsChanged] = useState(false);

  useEffect(() => {
    listVoices().then(setVoices, () => setVoices([])); // without them, only the voice it has
  }, []);
  useEffect(() => {
    if (loaded.state !== "ready") return;
    const { settings: s, details: d } = loaded.value;
    setHeld({ slug: s.beat, version: s.updated, settings: s, details: d });
    setSettings(editable(s.settings));
    setDetails(detailsOf(d));
    setRefusal({});
    setNewsChanged(false);
  }, [loaded]);

  const readSettings = beat ? editable(beat.settings.settings) : null;
  const readDetails = beat ? detailsOf(beat.details) : null;
  const settingsDirty = readSettings !== null && changed(readSettings, settings);
  const detailsDirty =
    readDetails !== null && details !== null && detailsChanged(readDetails, details);
  const settingsProblem = readSettings ? editProblem(readSettings, settings) : null;
  const detailsTrouble = details ? detailsProblem(details) : null;

  async function save(part: "settings" | "details") {
    if (!beat || !details) return;
    setSaving(part);
    setRefusal((r) => ({ ...r, [part]: undefined }));
    try {
      if (part === "settings") {
        const saved = await saveBeatSettings(slug, toSend(settings) ?? {}, beat.version);
        setHeld({ ...beat, version: saved.updated, settings: saved });
        setSettings(editable(saved.settings));
        toast("Settings saved. A running sweep uses them from its next start.");
      } else {
        const saved = await saveBeatDetails(slug, toSendDetails(details), beat.version);
        setHeld({ ...beat, version: saved.updated, details: saved });
        setDetails(detailsOf(saved));
        setNewsChanged(saved.news_changed);
        toast("The beat saved. A running sweep uses it from its next start.");
      }
    } catch (failure) {
      const error = asApiError(failure);
      if (error.unreachable) toast.error(error.message);
      else
        setRefusal((r) => ({
          ...r,
          [part]: { message: error.message, stale: error.status === 409 },
        }));
    } finally {
      setSaving(null);
    }
  }

  return (
    <DeskShell>
      <main className="mx-auto w-full max-w-front-page px-4 pt-8 pb-36 sm:px-10 sm:pt-10">
        <header className="masthead-rule pb-4">
          <p className="text-kicker uppercase text-muted-foreground">Beat settings</p>
          {beat || loaded.state !== "loading" || !slug ? (
            <h1 className="mt-2 font-serif text-lead sm:text-masthead">
              {beat?.details.name ?? (slug || "Beat settings")}
            </h1>
          ) : (
            <Skeleton className="mt-3 h-12 w-64" />
          )}
          <p className="mt-3 max-w-article text-footnote text-muted-foreground">
            The whole beat: what it covers and where it looks, then how it works. A running sweep
            uses changes from its next start.
          </p>
        </header>
        <div className="max-w-article">
          {!slug ? (
            <p className="mt-8 text-body text-muted-foreground">
              No beat chosen. Open a beat's settings from the gear on its row in the sidebar.
            </p>
          ) : null}
          {slug && beat === null && loaded.state === "loading" ? <Loading /> : null}
          {slug && loaded.state === "error" ? (
            <div className="mt-8">
              <Problem error={loaded.error} retry={() => setReload((n) => n + 1)} />
            </div>
          ) : null}
          {beat && details ? (
            <>
              <form
                aria-label="The beat"
                className="mt-8 flex flex-col gap-8"
                onSubmit={(event) => {
                  event.preventDefault();
                  if (detailsDirty && !detailsTrouble) void save("details");
                }}
              >
                <BeatDetailsForm
                  details={details}
                  known={beat.details.entities.map((e) => e.id)}
                  disabled={saving !== null}
                  onChange={setDetails}
                />
                <SaveBar
                  save="Save the beat"
                  undo="Undo changes to the beat"
                  dirty={detailsDirty}
                  saving={saving === "details"}
                  busy={saving !== null}
                  problem={detailsTrouble}
                  refusal={refusal.details}
                  onUndo={() => {
                    if (readDetails) setDetails(readDetails);
                    setRefusal((r) => ({ ...r, details: undefined }));
                  }}
                  onReload={() => setReload((n) => n + 1)}
                >
                  {newsChanged ? (
                    <p className="text-muted-foreground">
                      What counts as news changed. Run the desk's evals to check it still picks the
                      right stories:{" "}
                      <code className="rounded bg-muted px-1">
                        uv run python -m newsroom_agents.evals desk
                      </code>
                    </p>
                  ) : null}
                </SaveBar>
              </form>
              <form
                aria-label="Settings"
                className="mt-12 flex flex-col gap-8"
                onSubmit={(event) => {
                  event.preventDefault();
                  if (settingsDirty && !settingsProblem) void save("settings");
                }}
              >
                <BeatSettingsForm
                  settings={settings}
                  voices={voices}
                  disabled={saving !== null}
                  onChange={setSettings}
                  edit={{
                    voice: beat.settings.voice,
                    kept: beat.settings.kept,
                    schedule: beat.settings.settings.schedule,
                  }}
                />
                <SaveBar
                  save="Save settings"
                  undo="Undo changes to the settings"
                  dirty={settingsDirty}
                  saving={saving === "settings"}
                  busy={saving !== null}
                  problem={settingsProblem}
                  refusal={refusal.settings}
                  onUndo={() => {
                    if (readSettings) setSettings(readSettings);
                    setRefusal((r) => ({ ...r, settings: undefined }));
                  }}
                  onReload={() => setReload((n) => n + 1)}
                />
              </form>
              <DataSection slug={slug} />
            </>
          ) : null}
        </div>
      </main>
    </DeskShell>
  );
}

/** A form's Save and Undo, with why it can't save yet and what a save ran into. */
function SaveBar({
  save,
  undo,
  dirty,
  saving,
  busy,
  problem,
  refusal,
  onUndo,
  onReload,
  children,
}: {
  save: string;
  undo: string;
  dirty: boolean;
  saving: boolean;
  busy: boolean;
  problem: string | null;
  refusal?: Refusal;
  onUndo: () => void;
  onReload: () => void;
  children?: ReactNode;
}) {
  return (
    <div className="flex flex-col gap-3">
      <div className="flex items-center gap-3">
        <Button type="submit" variant="prominent" disabled={!dirty || busy || problem !== null}>
          {saving ? "Saving…" : save}
        </Button>
        <Button
          type="button"
          variant="ghost"
          aria-label={undo}
          disabled={!dirty || busy}
          onClick={onUndo}
        >
          Undo changes
        </Button>
      </div>
      <div role="status" className="flex flex-col gap-2 text-footnote">
        {problem && dirty ? <p className="text-muted-foreground">{problem}</p> : null}
        {refusal ? (
          <p className="text-status-blocked-text">
            {refusal.stale
              ? "Someone saved this beat since you opened it. Reload to see their changes, then make yours again."
              : refusal.message}{" "}
            {refusal.stale ? (
              <button
                type="button"
                onClick={onReload}
                className="text-pane-accent-text underline-offset-4 hover:underline"
              >
                Reload
              </button>
            ) : null}
          </p>
        ) : null}
        {children}
      </div>
    </div>
  );
}

export default function Page() {
  return (
    <Suspense>
      <BeatSettings />
    </Suspense>
  );
}
