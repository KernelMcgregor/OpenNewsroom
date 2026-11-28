"use client";

import { Suspense, useState } from "react";
import { DeskShell } from "@/components/desk-shell";
import { Quiet, SectionHead } from "@/components/editorial";
import { Problem } from "@/components/problem";
import { RowsSkeleton, StoryRow } from "@/components/today/story-rows";
import { listStories } from "@/lib/api";
import { when } from "@/lib/desk";
import { useLoad } from "@/lib/load";

/** What the newsroom has published, newest first, as a ruled list. */
function Published() {
  const [reload, setReload] = useState(0);
  const stories = useLoad(() => listStories("published", { limit: 200 }), [reload]);
  return (
    <DeskShell>
      <main className="mx-auto w-full max-w-front-page px-4 pt-8 pb-36 sm:px-10 sm:pt-10">
        <header className="masthead-rule pb-4">
          <p className="text-kicker uppercase text-muted-foreground">All beats</p>
          <h1 className="mt-2 font-serif text-lead sm:text-masthead">Published</h1>
        </header>
        <section aria-labelledby="published" className="mt-7 max-w-article">
          <SectionHead
            id="published"
            label="Latest"
            count={stories.state === "ready" ? stories.value.length : undefined}
          />
          {stories.state === "loading" ? <RowsSkeleton rows={4} /> : null}
          {stories.state === "error" ? (
            <div className="mt-4">
              <Problem error={stories.error} retry={() => setReload((n) => n + 1)} />
            </div>
          ) : null}
          {stories.state === "ready" && stories.value.length === 0 ? (
            <Quiet>Nothing published yet.</Quiet>
          ) : null}
          {stories.state === "ready"
            ? stories.value.map((story) => (
                <StoryRow key={story.id} story={story} extra={`Filed ${when(story.created)}`} />
              ))
            : null}
        </section>
      </main>
    </DeskShell>
  );
}

export default function PublishedPage() {
  return (
    <Suspense>
      <Published />
    </Suspense>
  );
}
