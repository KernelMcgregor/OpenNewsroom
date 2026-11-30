"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { toast } from "sonner";
import { useBeatName } from "@/components/beat-names";
import { DeskShell } from "@/components/desk-shell";
import { Kicker, Quiet, SectionHead } from "@/components/editorial";
import { Problem } from "@/components/problem";
import { OutlineView } from "@/components/story/research-panel";
import { StoryReaderSkeleton } from "@/components/story/story-reader";
import { Button } from "@/components/ui/button";
import { Pane } from "@/components/ui/pane";
import { checkHandDraft, getStory, saveHandDraft } from "@/lib/api";
import type { StoryDetail } from "@/lib/api-types";
import { isWaiting, typeName } from "@/lib/desk";
import { asApiError, useLoad } from "@/lib/load";

/**
 * I'll write it (ADR 0046): a person writes a waiting story themselves, with its research
 * beside them. Their words are saved exactly as written, for a person to approve; nothing
 * fact-checks them, so quotes that don't match the stored evidence are shown as warnings while
 * they write. A solid page: the editor is content (style guide §1), the save bar the one
 * thick surface.
 */
function Write() {
  const router = useRouter();
  const id = useSearchParams().get("id");
  const [reload, setReload] = useState(0);
  const detail = useLoad(() => (id ? getStory(id) : Promise.resolve(null)), [id, reload]);
  const [headline, setHeadline] = useState("");
  const [dek, setDek] = useState("");
  const [body, setBody] = useState("");
  const [restored, setRestored] = useState(false);
  const key = id ? `newsroom.hand-draft.${id}` : null;

  // The draft lives in this tab until it's saved: a reload or a slip doesn't lose it. A
  // per-viewer convenience: if storage is blocked, the editor still works without it.
  useEffect(() => {
    if (!key) return;
    try {
      const kept = window.sessionStorage.getItem(key);
      if (kept) {
        const draft = JSON.parse(kept) as { headline?: string; dek?: string; body?: string };
        setHeadline(draft.headline ?? "");
        setDek(draft.dek ?? "");
        setBody(draft.body ?? "");
      }
    } catch {
      // nothing kept, or storage blocked
    }
    setRestored(true);
  }, [key]);
  useEffect(() => {
    if (!key || !restored) return;
    try {
      if (headline || dek || body) {
        window.sessionStorage.setItem(key, JSON.stringify({ headline, dek, body }));
      } else {
        window.sessionStorage.removeItem(key);
      }
    } catch {
      // storage blocked: the draft is only on screen
    }
  }, [key, restored, headline, dek, body]);
  // Closing the tab with words on the page asks first.
  const unsaved = Boolean(headline.trim() || body.trim());
  useEffect(() => {
    if (!unsaved) return;
    const ask = (event: BeforeUnloadEvent) => event.preventDefault();
    window.addEventListener("beforeunload", ask);
    return () => window.removeEventListener("beforeunload", ask);
  }, [unsaved]);
  const [warnings, setWarnings] = useState<string[]>([]);
  const [saving, setSaving] = useState(false);

  // Check the quotes as they write, a moment after they stop typing: the matcher, no model.
  useEffect(() => {
    if (!id || !body.trim()) {
      setWarnings([]);
      return;
    }
    const draft = { headline: headline || "Untitled", dek: dek || null, body };
    let live = true; // only the newest draft's answer lands
    const timer = window.setTimeout(() => {
      checkHandDraft(id, draft).then(
        (check) => live && setWarnings(check.warnings),
        () => undefined, // a check that fails just leaves the last answer; saving checks again
      );
    }, 700);
    return () => {
      live = false;
      window.clearTimeout(timer);
    };
  }, [id, headline, dek, body]);

  async function save() {
    if (!id) return;
    setSaving(true);
    try {
      const done = await saveHandDraft(id, { headline, dek: dek || null, body });
      try {
        if (key) window.sessionStorage.removeItem(key);
      } catch {
        // storage blocked: nothing was kept
      }
      const note = done.warnings.length
        ? ` ${done.warnings.length} quote ${done.warnings.length === 1 ? "warning" : "warnings"} to look at.`
        : "";
      toast(`Saved as yours, waiting for approval.${note}`);
      router.push(`/story?id=${encodeURIComponent(id)}`);
    } catch (error) {
      setSaving(false);
      toast.error(asApiError(error).message);
    }
  }

  const ready = detail.state === "ready" ? detail.value : null;
  return (
    <DeskShell>
      <main className="mx-auto w-full max-w-front-page px-4 pt-8 pb-36 sm:px-10 sm:pt-10">
        {detail.state === "loading" ? <StoryReaderSkeleton /> : null}
        {detail.state === "error" ? (
          <Problem error={detail.error} retry={() => setReload((n) => n + 1)} />
        ) : null}
        {detail.state === "ready" && ready === null ? (
          <Quiet>No story chosen. Pick one from Today.</Quiet>
        ) : null}
        {ready && !isWaiting(ready.summary) ? (
          <Quiet>
            This story isn't waiting to be written any more.{" "}
            <Link href={`/story?id=${encodeURIComponent(ready.summary.id)}`} className="underline">
              Open it
            </Link>
            .
          </Quiet>
        ) : null}
        {ready && isWaiting(ready.summary) ? (
          <Editor
            detail={ready}
            headline={headline}
            dek={dek}
            body={body}
            warnings={warnings}
            onHeadline={setHeadline}
            onDek={setDek}
            onBody={setBody}
          />
        ) : null}
        {ready && isWaiting(ready.summary) ? (
          <div className="pointer-events-none sticky bottom-6 z-10 flex justify-center">
            <Pane
              variant="thick"
              radius={24}
              className="pointer-events-auto flex items-center gap-3 px-3 py-2.5"
            >
              <span className="px-2 text-footnote text-muted-foreground">
                Not fact-checked: it publishes as you write it
              </span>
              {saving ? null : (
                <Button asChild>
                  <Link href={`/story?id=${encodeURIComponent(ready.summary.id)}`}>Cancel</Link>
                </Button>
              )}
              <Button
                variant="prominent"
                disabled={saving || !headline.trim() || !body.trim()}
                onClick={save}
              >
                {saving ? "Saving…" : "Save for approval"}
              </Button>
            </Pane>
          </div>
        ) : null}
      </main>
    </DeskShell>
  );
}

function Editor({
  detail,
  headline,
  dek,
  body,
  warnings,
  onHeadline,
  onDek,
  onBody,
}: {
  detail: StoryDetail;
  headline: string;
  dek: string;
  body: string;
  warnings: string[];
  onHeadline: (value: string) => void;
  onDek: (value: string) => void;
  onBody: (value: string) => void;
}) {
  const { summary, research } = detail;
  const beatName = useBeatName();
  const name = (sourceId: string) => research?.labels[sourceId] ?? sourceId;
  // Quotes the research checked against their sources: safe to copy word for word.
  const quotes = (research?.notes?.sources ?? []).flatMap((s) =>
    s.takeaways.flatMap((t) => t.quotes.map((quote) => ({ quote, from: name(s.id) }))),
  );
  const field =
    "w-full rounded-sm bg-transparent outline-none placeholder:text-muted-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-4 focus-visible:ring-offset-background";
  return (
    <div className="grid grid-cols-1 gap-x-10 lg:grid-cols-12">
      <article className="lg:col-span-8">
        <header className="masthead-rule pb-6">
          <Kicker
            tone="review"
            parts={[beatName(summary.beat), typeName(summary.type), "Yours to write"]}
          />
          <p className="mt-2 text-footnote text-muted-foreground">Angle: {summary.headline}</p>
          <textarea
            aria-label="Headline"
            placeholder="Headline"
            rows={2}
            maxLength={300}
            value={headline}
            onChange={(event) => onHeadline(event.target.value)}
            className={`${field} mt-3 resize-none text-balance font-serif text-lead`}
          />
          <textarea
            aria-label="Dek"
            placeholder="Dek: one line under the headline (optional)"
            rows={2}
            maxLength={500}
            value={dek}
            onChange={(event) => onDek(event.target.value)}
            className={`${field} mt-2 resize-none font-serif text-dek text-muted-foreground`}
          />
        </header>
        <textarea
          aria-label="Story"
          placeholder="Write the story. Markdown works: blank lines between paragraphs."
          value={body}
          rows={16}
          maxLength={50000}
          onChange={(event) => onBody(event.target.value)}
          className={`${field} mt-6 min-h-96 max-w-article font-serif text-article`}
        />
        <section aria-labelledby="quote-check" className="mt-8 max-w-article">
          <SectionHead
            id="quote-check"
            label="Quotes"
            tone={warnings.length ? "review" : undefined}
            count={warnings.length ? `${warnings.length} to look at` : undefined}
          />
          {warnings.length ? (
            <p className="mt-3 text-footnote text-muted-foreground">
              Not word for word in any stored source. You decide: it publishes as you write it.
            </p>
          ) : null}
          {warnings.length ? (
            <ul className="flex flex-col">
              {warnings.map((warning, n) => (
                // biome-ignore lint/suspicious/noArrayIndexKey: warnings can repeat; a static list
                <li key={`${n}:${warning}`} className="hairline py-3 text-footnote">
                  {warning}
                </li>
              ))}
            </ul>
          ) : (
            <Quiet>
              {body.trim()
                ? "Every quote matches a stored source, word for word."
                : "Quotes are checked against the stored sources as you write."}
            </Quiet>
          )}
        </section>
      </article>

      <aside className="mt-10 flex flex-col gap-10 lg:col-span-4 lg:mt-0">
        {research?.outline ? (
          <section aria-labelledby="outline">
            <SectionHead id="outline" label="Outline" />
            <div className="hairline pb-4">
              <OutlineView outline={research.outline} name={name} />
            </div>
          </section>
        ) : null}
        {quotes.length ? (
          <section aria-labelledby="quotes">
            <SectionHead id="quotes" label="Quotes you can use" count={quotes.length} />
            <ul className="flex flex-col">
              {quotes.map((q, n) => (
                // biome-ignore lint/suspicious/noArrayIndexKey: model output can repeat; a static list
                <li key={`${n}:${q.quote}`} className="hairline flex flex-col gap-1 py-3">
                  <span className="font-serif text-footnote">“{q.quote}”</span>
                  <span className="flex items-center justify-between text-caption font-normal text-muted-foreground">
                    {q.from}
                    <Button
                      size="xs"
                      variant="ghost"
                      onClick={() =>
                        navigator.clipboard?.writeText(`"${q.quote}"`).then(
                          () => toast("Copied, word for word."),
                          () => toast.error("Couldn't copy: select it instead."),
                        )
                      }
                    >
                      Copy
                    </Button>
                  </span>
                </li>
              ))}
            </ul>
          </section>
        ) : null}
        {research?.notes ? (
          <section aria-labelledby="notes">
            <SectionHead id="notes" label="Research" />
            <p className="hairline py-3 text-footnote">{research.notes.summary}</p>
            {research.notes.sources.map((s) => (
              <div key={s.id} className="hairline py-3">
                <p className="text-footnote font-semibold">{name(s.id)}</p>
                <ul className="mt-1 flex flex-col gap-1 text-footnote text-muted-foreground">
                  {s.takeaways.map((t, n) => (
                    // biome-ignore lint/suspicious/noArrayIndexKey: model output can repeat; a static list
                    <li key={`${n}:${t.fact}`}>{t.fact}</li>
                  ))}
                </ul>
              </div>
            ))}
          </section>
        ) : null}
      </aside>
    </div>
  );
}

export default function WritePage() {
  return (
    <Suspense>
      <Write />
    </Suspense>
  );
}
