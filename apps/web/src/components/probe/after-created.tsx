"use client";

import Link from "next/link";
import { useId, useRef, useState } from "react";
import { Quiet, SectionHead } from "@/components/editorial";
import { Problem } from "@/components/problem";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group";
import { Skeleton } from "@/components/ui/skeleton";
import {
  type ApiError,
  attachConnection,
  getConnectionDetail,
  getDictionary,
  importCoverage,
  listConnections,
} from "@/lib/api";
import type { BeatConnectionAccess, ConnectionDetail, CoverageImported } from "@/lib/api-types";
import { asApiError, useLoad } from "@/lib/load";

/**
 * Add a beat, after it exists (docs/memory.md Part 5; ADRs 0069, 0078): two optional steps, so
 * the beat starts with its data and its history. Each is skippable: opening the beat skips both.
 */
export function AfterCreated({ beat }: { beat: string }) {
  return (
    <>
      <ConnectData beat={beat} />
      <PastCoverage beat={beat} />
    </>
  );
}

/** An action's failure, said where it happened. */
function Failed({ title, error }: { title: string; error: ApiError }) {
  return (
    <Alert variant="destructive" className="rounded-group">
      <AlertTitle>{title}</AlertTitle>
      <AlertDescription>{error.message}</AlertDescription>
    </Alert>
  );
}

/** Connect your data? Pick a connection, choose what this beat reads on it, then see what's
 * left for the owner: the column meanings waiting for review, on the connection's own page. */
function ConnectData({ beat }: { beat: string }) {
  const id = useId();
  const [reload, setReload] = useState(0);
  const loaded = useLoad(() => listConnections(), [reload]);
  const [name, setName] = useState("");
  const [detail, setDetail] = useState<ConnectionDetail | null>(null);
  const [only, setOnly] = useState<string[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState<ApiError | null>(null);
  const [done, setDone] = useState<{
    access: BeatConnectionAccess | null;
    review: number | null;
  } | null>(null);
  const asked = useRef(0); // the latest connection picked: an older answer is dropped

  async function choose(next: string) {
    const ticket = ++asked.current;
    setName(next);
    setDetail(null);
    setOnly(null);
    setFailed(null);
    try {
      const read = await getConnectionDetail(next);
      if (ticket === asked.current) setDetail(read);
    } catch (error) {
      if (ticket !== asked.current) return;
      setName(""); // picking it again tries again
      setFailed(asApiError(error));
    }
  }

  async function attach() {
    if (busy || !detail || (only !== null && only.length === 0)) return;
    setBusy(true);
    setFailed(null);
    try {
      const after = await attachConnection(name, { beat, ...(only ? { tables: only } : {}) });
      // Attached either way; without its access the page has what it reads
      const access = after.beats.find((b) => b.beat === beat) ?? null;
      let review: number | null = null;
      try {
        // What waits for review on the tables this beat reads: flagged first, on its page
        const reads = access?.usable ?? [];
        review = (await getDictionary(name)).review.filter((target) =>
          reads.some((table) => target === table || target.startsWith(`${table}.`)),
        ).length;
      } catch {
        review = null; // the count is a pointer, never worth failing the step over
      }
      setDone({ access, review });
    } catch (error) {
      setFailed(asApiError(error));
    } finally {
      setBusy(false);
    }
  }

  const usable = detail?.tables.filter((t) => t.state === "usable").map((t) => t.name) ?? [];
  const page = `/settings/connection?name=${encodeURIComponent(name)}`;
  return (
    <section aria-labelledby={id} className="mt-10">
      <SectionHead id={id} label="Connect your data" count="optional" />
      <p className="mt-2 text-footnote text-muted-foreground">
        Read-only, to check facts and research.
      </p>
      {loaded.state === "loading" ? (
        <div role="status" aria-busy="true" aria-label="Loading" className="mt-4">
          <Skeleton className="h-5 w-64" />
        </div>
      ) : null}
      {loaded.state === "error" ? (
        <div className="mt-4">
          <Problem error={loaded.error} retry={() => setReload((n) => n + 1)} />
        </div>
      ) : null}
      {loaded.state === "ready" && loaded.value.length === 0 ? (
        <Quiet>
          No databases connected yet. Add one in{" "}
          <Link href="/settings" className="text-pane-accent-text hover:underline">
            Settings
          </Link>
          , then attach it to this beat on its page.
        </Quiet>
      ) : null}
      {done ? (
        <div className="hairline mt-4 flex flex-col gap-1 py-3" role="status">
          <p className="text-body font-medium">Attached {name}</p>
          {done.access ? (
            <p className="text-footnote text-muted-foreground">
              Reads {done.access.usable.length ? done.access.usable.join(", ") : "nothing now"}
            </p>
          ) : (
            <p className="text-footnote text-muted-foreground">
              What it reads is on{" "}
              <Link href={page} className="text-pane-accent-text hover:underline">
                its page
              </Link>
            </p>
          )}
          {(done.access?.notes ?? []).map((note) => (
            <p key={note} className="text-footnote text-status-review-text">
              {note[0]?.toUpperCase()}
              {note.slice(1)}.
            </p>
          ))}
          {done.review !== 0 ? (
            <p className="text-footnote">
              <Link href={page} className="text-pane-accent-text hover:underline">
                {done.review === null
                  ? "Review its meanings" // couldn't count them: never shown as none
                  : `Review ${done.review} ${done.review === 1 ? "meaning" : "meanings"}`}
              </Link>
            </p>
          ) : (
            <p className="text-footnote text-muted-foreground">No meanings wait for review</p>
          )}
        </div>
      ) : null}
      {loaded.state === "ready" && loaded.value.length > 0 && !done ? (
        <form
          aria-label="Connect a database"
          className="mt-4 flex flex-col gap-3"
          onSubmit={(event) => {
            event.preventDefault();
            void attach();
          }}
        >
          <RadioGroup
            aria-label="Database"
            value={name}
            onValueChange={(next) => void choose(next)}
            className="flex flex-col gap-2 text-footnote"
          >
            {loaded.value.map((connection) => {
              const key = connection.settings.name;
              return (
                <div key={key} className="flex items-center gap-2">
                  <RadioGroupItem id={`${id}-c-${key}`} value={key} />
                  <label htmlFor={`${id}-c-${key}`}>
                    <span className="font-medium">{key}</span>{" "}
                    <span className="text-muted-foreground">· {connection.where}</span>
                  </label>
                </div>
              );
            })}
          </RadioGroup>
          {name && !detail && !failed ? (
            <div role="status" aria-busy="true" aria-label="Loading" className="ml-8">
              <Skeleton className="h-4 w-48" />
            </div>
          ) : null}
          {detail ? (
            <>
              <RadioGroup
                aria-label="What it can read"
                value={only === null ? "all" : "some"}
                onValueChange={(what) => setOnly(what === "all" ? null : [])}
                className="ml-8 flex flex-col gap-2 text-footnote"
              >
                <div className="flex items-center gap-2">
                  <RadioGroupItem id={`${id}-all`} value="all" />
                  <label htmlFor={`${id}-all`}>Everything usable on it, now and later</label>
                </div>
                <div className="flex items-center gap-2">
                  <RadioGroupItem id={`${id}-some`} value="some" />
                  <label htmlFor={`${id}-some`}>Only some tables</label>
                </div>
              </RadioGroup>
              {only !== null && usable.length === 0 ? (
                <p className="ml-16 text-footnote text-muted-foreground">
                  Nothing on it is usable yet: choose what can be read on{" "}
                  <Link href={page} className="text-pane-accent-text hover:underline">
                    its page
                  </Link>
                  .
                </p>
              ) : null}
              {only !== null ? (
                <div className="ml-16 flex flex-wrap gap-x-5 gap-y-2 text-footnote">
                  {usable.map((table) => (
                    <div key={table} className="flex items-center gap-2">
                      <Checkbox
                        id={`${id}-t-${table}`}
                        checked={only.includes(table)}
                        onCheckedChange={(on) =>
                          setOnly((was) =>
                            on === true
                              ? [...(was ?? []), table]
                              : (was ?? []).filter((t) => t !== table),
                          )
                        }
                      />
                      <label htmlFor={`${id}-t-${table}`}>{table}</label>
                    </div>
                  ))}
                </div>
              ) : null}
              <div>
                <Button type="submit" disabled={busy || (only !== null && only.length === 0)}>
                  Attach {name}
                </Button>
              </div>
            </>
          ) : null}
        </form>
      ) : null}
      {failed ? (
        <div className="mt-4">
          <Failed title="Couldn't connect it" error={failed} />
        </div>
      ) : null}
    </section>
  );
}

/** Load past coverage? A feed or a folder of the beat's earlier stories, so its memory isn't
 * empty on day one. Kept as imported: found by memory search, never checked, never a source. */
function PastCoverage({ beat }: { beat: string }) {
  const id = useId();
  return (
    <section aria-labelledby={id} className="mt-10">
      <SectionHead id={id} label="Load past coverage" count="optional" />
      <p className="mt-2 text-footnote text-muted-foreground">
        A feed, or a folder of Markdown, text or HTML. Kept as memory, never a source.
      </p>
      <CoverageForm beat={beat} />
    </section>
  );
}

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
          <Failed title="Couldn't import it" error={failed} />
        </div>
      ) : null}
    </>
  );
}
