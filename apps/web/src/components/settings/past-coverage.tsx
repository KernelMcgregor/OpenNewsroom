"use client";

import Link from "next/link";
import { useId, useState } from "react";
import { Quiet, SectionHead } from "@/components/editorial";
import { CoverageForm } from "@/components/memory/coverage-form";
import { Problem } from "@/components/problem";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { listBeats } from "@/lib/api";
import { useLoad } from "@/lib/load";

/**
 * Past coverage on Settings (docs/memory.md Part 5, Settings gains Memory; ADR 0078): a beat's
 * earlier stories from a feed or a folder into its memory, at any time, as Add a beat offers
 * once. Kept as memory, never a source.
 */
export function PastCoverageSection() {
  const id = useId();
  const [reload, setReload] = useState(0);
  const loaded = useLoad(listBeats, [], reload);
  const [beat, setBeat] = useState("");
  return (
    <section aria-labelledby={id} className="mt-10">
      <SectionHead id={id} label="Past coverage" />
      <p className="mt-2 text-footnote text-muted-foreground">
        A beat's earlier stories, from a feed or a folder of Markdown, text or HTML. Kept as memory,
        never a source.
      </p>
      {loaded.state === "loading" ? (
        <div role="status" aria-busy="true" aria-label="Loading" className="mt-4">
          <Skeleton className="h-9 w-64" />
        </div>
      ) : null}
      {loaded.state === "error" ? (
        <div className="mt-4">
          <Problem error={loaded.error} retry={() => setReload((n) => n + 1)} />
        </div>
      ) : null}
      {loaded.state === "ready" && loaded.value.length === 0 ? (
        <Quiet>
          No beats yet.{" "}
          <Link href="/beats/new" className="text-pane-accent-text hover:underline">
            Add a beat
          </Link>{" "}
          first.
        </Quiet>
      ) : null}
      {loaded.state === "ready" && loaded.value.length > 0 ? (
        <>
          <div className="mt-4 flex flex-col gap-1 text-footnote">
            <span className="font-medium" id={`${id}-beat`}>
              Beat
            </span>
            <Select value={beat} onValueChange={setBeat}>
              <SelectTrigger aria-labelledby={`${id}-beat`} className="w-64">
                <SelectValue placeholder="Choose a beat" />
              </SelectTrigger>
              <SelectContent>
                {loaded.value.map((b) => (
                  <SelectItem key={b.beat} value={b.beat}>
                    {b.name}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          {beat ? <CoverageForm key={beat} beat={beat} /> : null}
        </>
      ) : null}
    </section>
  );
}
