"use client";

import { Suspense, useState } from "react";
import { toast } from "sonner";
import { DeskShell } from "@/components/desk-shell";
import { Problem } from "@/components/problem";
import { ConnectionsSection } from "@/components/settings/connections";
import { PastCoverageSection } from "@/components/settings/past-coverage";
import { SettingsSection } from "@/components/settings/section";
import { Skeleton } from "@/components/ui/skeleton";
import { getSettings, saveSettings, testModel } from "@/lib/api";
import type { Settings } from "@/lib/api-types";
import { asApiError, useLoad } from "@/lib/load";

function Loading() {
  return (
    <div role="status" aria-busy="true" aria-label="Loading" className="mt-7 flex flex-col gap-10">
      {[0, 1, 2].map((n) => (
        <div key={n} className="flex flex-col gap-4">
          <div className="section-rule pt-3">
            <Skeleton className="h-3 w-20" />
          </div>
          {[0, 1, 2].map((row) => (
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
 * Settings (ADR 0037): the API keys and model access the engine uses, saved in the home's
 * private settings.env. Secrets are never sent back to the page, only their last four
 * characters; a variable set in the environment wins over what's saved here.
 */
function SettingsPage() {
  const [reload, setReload] = useState(0);
  const loaded = useLoad(getSettings, [reload]);
  const [saved, setSaved] = useState<Settings | null>(null);
  const settings = saved ?? (loaded.state === "ready" ? loaded.value : null);

  /** Save, then show the answer; a refusal comes back as its reason for the section. */
  async function save(values: Record<string, string>, done: string): Promise<string | null> {
    try {
      setSaved(await saveSettings(values));
      toast(done);
      return null;
    } catch (failure) {
      const error = asApiError(failure);
      if (error.unreachable) toast.error(error.message);
      return error.message;
    }
  }

  return (
    <DeskShell>
      <main className="mx-auto w-full max-w-front-page px-4 pt-8 pb-36 sm:px-10 sm:pt-10">
        <header className="masthead-rule pb-4">
          <p className="text-kicker uppercase text-muted-foreground">Settings</p>
          <h1 className="mt-2 font-serif text-lead sm:text-masthead">Settings</h1>
          <p className="mt-3 max-w-article text-footnote text-muted-foreground">
            Saved privately in your newsroom's folder. Keys are never shown again, only their last
            four characters.
          </p>
        </header>
        <div className="max-w-article lg:max-w-none">
          {settings === null && loaded.state === "loading" ? <Loading /> : null}
          {settings === null && loaded.state === "error" ? (
            <div className="mt-8">
              <Problem error={loaded.error} retry={() => setReload((n) => n + 1)} />
            </div>
          ) : null}
          {settings
            ? settings.groups.map((group) => (
                <SettingsSection
                  key={group.id}
                  group={group}
                  claudeCode={settings.claude_code}
                  onSave={save}
                  onTest={group.id === "model" ? testModel : undefined}
                />
              ))
            : null}
          {settings ? <PastCoverageSection /> : null}
          {settings ? <ConnectionsSection /> : null}
        </div>
      </main>
    </DeskShell>
  );
}

export default function Page() {
  return (
    <Suspense>
      <SettingsPage />
    </Suspense>
  );
}
