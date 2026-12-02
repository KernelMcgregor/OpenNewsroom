"use client";

import Link from "next/link";
import { useId, useState } from "react";
import { Quiet, SectionHead } from "@/components/editorial";
import { Problem } from "@/components/problem";
import { Skeleton } from "@/components/ui/skeleton";
import { beatConnections } from "@/lib/api";
import { useLoad } from "@/lib/load";

/**
 * Data in a beat's settings (docs/memory.md Part 5; ADR 0069): the connections this beat may
 * use and what it can read on each now. What a connection lets any beat read is the owner's
 * choice on the connection's own page, so this links there rather than editing it here.
 */
export function DataSection({ slug }: { slug: string }) {
  const id = useId();
  const [reload, setReload] = useState(0);
  const loaded = useLoad(() => beatConnections(slug), [slug, reload]);
  return (
    <section aria-labelledby={id} className="mt-12">
      <SectionHead id={id} label="Data" />
      <p className="mt-2 text-footnote text-muted-foreground">
        The databases this beat checks facts against and researches in, read-only. What each lets
        any beat read is set on its page in Settings.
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
          No connections. Open one in{" "}
          <Link href="/settings" className="text-pane-accent-text hover:underline">
            Settings
          </Link>{" "}
          and let this beat use it.
        </Quiet>
      ) : null}
      {loaded.state === "ready"
        ? loaded.value.map((access) => {
            const picked = [
              ...(access.schemas ?? []).map((s) => `every table in ${s}`),
              ...(access.tables ?? []),
            ];
            return (
              <div key={access.connection} className="hairline flex flex-col gap-1 py-4">
                <Link
                  href={`/settings/connection?name=${encodeURIComponent(access.connection)}`}
                  className="text-body font-medium text-pane-accent-text hover:underline"
                >
                  {access.connection}
                </Link>
                <p className="text-footnote text-muted-foreground">
                  {picked.length ? `Chose ${picked.join(", ")}` : "Everything usable on it"} · reads{" "}
                  {access.usable.length ? access.usable.join(", ") : "nothing now"}
                </p>
              </div>
            );
          })
        : null}
    </section>
  );
}
