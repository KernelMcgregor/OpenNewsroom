"use client";

import { useId, useState } from "react";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { type ApiError, importCoverage } from "@/lib/api";
import type { CoverageImported } from "@/lib/api-types";
import { asApiError } from "@/lib/load";

/** Past coverage into a beat's memory (ADR 0078): a feed URL or a folder, then Import; then
 * how many stories came in and what was skipped, or why it failed, the source kept to fix.
 * Add a beat's step and the Settings page share it. */
export function CoverageForm({ beat }: { beat: string }) {
  const id = useId();
  const [source, setSource] = useState("");
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState<ApiError | null>(null);
  const [done, setDone] = useState<CoverageImported | null>(null);
  return (
    <>
      <form
        aria-label="Import past coverage"
        className="mt-4 flex flex-col gap-2 sm:flex-row sm:items-end"
        onSubmit={async (event) => {
          event.preventDefault();
          if (!source.trim()) return;
          setBusy(true);
          setFailed(null);
          setDone(null);
          try {
            setDone(await importCoverage(beat, source.trim()));
          } catch (error) {
            setFailed(asApiError(error));
          } finally {
            setBusy(false);
          }
        }}
      >
        <div className="flex min-w-0 flex-1 flex-col gap-1 text-footnote">
          <label htmlFor={`${id}-source`} className="font-medium">
            Feed URL or folder
          </label>
          <Input
            id={`${id}-source`}
            value={source}
            onChange={(event) => setSource(event.target.value)}
            placeholder="https://example.com/feed.xml or ~/archive"
            autoComplete="off"
          />
        </div>
        <Button type="submit" disabled={busy || !source.trim()}>
          {busy ? "Importing…" : "Import"}
        </Button>
      </form>
      {done ? (
        <div className="hairline mt-4 flex flex-col gap-1 py-3" role="status">
          <p className="text-body font-medium">
            Imported {done.imported} {done.imported === 1 ? "story" : "stories"}
          </p>
          {done.problems.map((problem) => (
            <p key={problem} className="text-footnote text-muted-foreground">
              {problem}
            </p>
          ))}
        </div>
      ) : null}
      {failed ? (
        <div className="mt-4">
          <Alert variant="destructive" className="rounded-group">
            <AlertTitle>Couldn't import it</AlertTitle>
            <AlertDescription>{failed.message}</AlertDescription>
          </Alert>
        </div>
      ) : null}
    </>
  );
}
