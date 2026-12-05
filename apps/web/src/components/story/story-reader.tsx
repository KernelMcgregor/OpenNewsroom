"use client";

import { ChevronDown, ExternalLink } from "lucide-react";
import { type ReactNode, useState } from "react";
import ReactMarkdown from "react-markdown";
import { useBeatName } from "@/components/beat-names";
import { classes, Kicker, SectionHead } from "@/components/editorial";
import { Skeleton } from "@/components/ui/skeleton";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import type { Source, StoryDetail } from "@/lib/api-types";
import { annotate, type Claim, claimsOf } from "@/lib/claims";
import { stepsForClaim } from "@/lib/data-steps";
import { isWaiting, statusOf, typeName, when } from "@/lib/desk";
import { safeHref } from "@/lib/links";
import { cn } from "@/lib/utils";
import { DataBox } from "./claim-box";
import { ClaimFacts } from "./claim-facts";
import { DataWork } from "./data-work";
import { asked, type OutlineEdit, ResearchPanel } from "./research-panel";
import { Suggested } from "./suggestions";
import { VERDICT_STYLE, VerdictDot } from "./verdict";

function outletOf(source: Source | undefined, id: string): string {
  // A q_ id is a database answer (ADR 0071): named, never shown as a bare hash
  if (!source && id.startsWith("q_")) return "database answer";
  return source?.outlet ?? source?.title ?? id;
}

/** A paragraph's sentences, each underlined in its claims' worst verdict, with the verdict and
 * sources on hover. Text only: what the model wrote is never rendered as HTML. */
function Annotated({
  text,
  claims,
  sources,
}: {
  text: string;
  claims: Claim[];
  sources: Map<string, Source>;
}) {
  return (
    <>
      {annotate(text, claims).map((part, n) => {
        // A sentence can repeat within a paragraph; its position is its identity.
        const key = `${n}:${part.text}`;
        if (part.verdict === null) return <span key={key}>{part.text}</span>;
        const style = VERDICT_STYLE[part.verdict];
        const via = [...new Set(part.claims.flatMap((c) => c.via))];
        return (
          <Tooltip key={key}>
            <TooltipTrigger asChild>
              <span
                // biome-ignore lint/a11y/noNoninteractiveTabindex: a sentence you can focus to read its check
                tabIndex={0}
                className={cn(
                  "cursor-help rounded-sm underline decoration-2 underline-offset-4 outline-none focus-visible:ring-2 focus-visible:ring-ring",
                  style.underline,
                )}
              >
                {part.text}
                <span className="sr-only"> ({style.label.toLowerCase()})</span>
              </span>
            </TooltipTrigger>
            <TooltipContent className="max-w-xs">
              <span className="flex items-center gap-1.5 font-medium">
                <VerdictDot verdict={part.verdict} /> {style.label}
              </span>
              {part.claims.map((claim) => (
                <span key={claim.text} className="mt-1 block text-caption">
                  “{claim.text}”
                </span>
              ))}
              <span className="mt-1 block text-caption">
                {via.length
                  ? `From ${via.map((id) => outletOf(sources.get(id), id)).join(", ")}`
                  : "Not checked against any source"}
              </span>
            </TooltipContent>
          </Tooltip>
        );
      })}
    </>
  );
}

/** Markdown children: strings get sentence marks, anything else passes through. A sentence with
 * bold text or a link inside is matched piece by piece, so it may go unmarked. */
function marked(children: ReactNode, claims: Claim[], sources: Map<string, Source>): ReactNode {
  if (typeof children === "string")
    return <Annotated text={children} claims={claims} sources={sources} />;
  if (Array.isArray(children)) {
    return children.map((child, n) =>
      typeof child === "string" ? (
        // biome-ignore lint/suspicious/noArrayIndexKey: markdown children have no ids
        <Annotated key={n} text={child} claims={claims} sources={sources} />
      ) : (
        child
      ),
    );
  }
  return children;
}

/** A source as a ruled row that opens to its stored text. Plain, not a card: it's content. */
function SourceRow({ source }: { source: Source }) {
  const [open, setOpen] = useState(false);
  const panel = `source-${source.id}`;
  return (
    <div className="hairline py-3">
      <button
        type="button"
        aria-expanded={open}
        aria-controls={panel}
        onClick={() => setOpen((o) => !o)}
        className="flex w-full items-start justify-between gap-3 rounded-sm text-left outline-none focus-visible:ring-2 focus-visible:ring-ring"
      >
        <span className="flex min-w-0 flex-col">
          <span className="font-serif text-rail-title">{source.outlet ?? source.id}</span>
          <span className="text-caption font-normal text-muted-foreground">
            {source.trust} trust · {source.kind.replace("_", " ")}
            {source.published_at ? ` · ${when(source.published_at)}` : ""}
          </span>
        </span>
        <ChevronDown
          aria-hidden
          className={classes(
            "mt-1 size-4 shrink-0 text-muted-foreground transition-transform",
            open && "rotate-180",
          )}
        />
      </button>
      {open ? (
        <div id={panel} className="mt-3 flex flex-col gap-3">
          {source.title ? <p className="text-footnote font-semibold">{source.title}</p> : null}
          {safeHref(source.url) ? (
            <a
              href={safeHref(source.url)}
              target="_blank"
              rel="noopener noreferrer nofollow"
              className="inline-flex w-fit items-center gap-1 break-all text-footnote text-pane-accent-text underline-offset-4 hover:underline"
            >
              {source.url} <ExternalLink className="size-3 shrink-0" />
            </a>
          ) : (
            <span className="break-all text-footnote text-muted-foreground">{source.url}</span>
          )}
          {/* Scraped text: plain text only, never HTML. */}
          <p className="whitespace-pre-wrap text-footnote text-muted-foreground">
            {source.text ?? "Not stored."}
          </p>
        </div>
      ) : null}
    </div>
  );
}

/** The story as a newspaper page (§10 scope): serif headline, dek and body in the article
 * column, its checks and sources in a ruled rail beside it (below it on narrow screens). */
export function StoryReader({
  detail,
  outlineEdit,
  onChanged,
}: {
  detail: StoryDetail;
  /** Read the story again: a retraction can change other claims' history too. */
  onChanged?: () => void;
  /** For a story waiting to be written: its outline, editable before Write article. */
  outlineEdit?: OutlineEdit;
}) {
  const { summary } = detail;
  const claims = claimsOf(detail.story);
  const sources = new Map(detail.sources.map((s) => [s.id, s]));
  const body = (children: ReactNode) => marked(children, claims, sources);
  const status = statusOf(summary);
  const beatName = useBeatName();
  const waiting = isWaiting(summary);
  const retractable = summary.author !== "human" && wentOut(summary.status, detail.story);
  return (
    <div className="grid grid-cols-1 gap-x-10 lg:grid-cols-12">
      <article className="lg:col-span-8">
        <header className="masthead-rule pb-6">
          <Kicker
            tone={status.tone}
            parts={[beatName(summary.beat), typeName(summary.type), status.word]}
          />
          <h1 className="mt-3 text-balance font-serif text-lead">{summary.headline}</h1>
          {summary.dek ? (
            <p className="mt-3 font-serif text-dek text-muted-foreground">{summary.dek}</p>
          ) : null}
          <p className="mt-4 text-footnote text-muted-foreground">
            {summary.sources} {summary.sources === 1 ? "source" : "sources"} · filed{" "}
            {when(summary.created)}
          </p>
        </header>
        {detail.suggestions?.length ? <Suggested suggestions={detail.suggestions} /> : null}
        {/* A story waiting to be written has no copy yet: its research is the page. */}
        {waiting ? null : (
          <div className="mt-6 flex max-w-article flex-col gap-5 font-serif text-article">
            <ReactMarkdown
              skipHtml
              components={{
                p: ({ children }) => <p>{body(children)}</p>,
                li: ({ children }) => <li className="ml-6 list-disc">{body(children)}</li>,
                // The page has its own h1: the body's headings sit below it.
                h1: ({ children }) => <h2 className="mt-2 text-package-title">{children}</h2>,
                h2: ({ children }) => <h2 className="mt-2 text-package-title">{children}</h2>,
                h3: ({ children }) => <h3 className="mt-2 text-row-title">{children}</h3>,
                h4: ({ children }) => <h3 className="mt-2 text-row-title">{children}</h3>,
                h5: ({ children }) => <h3 className="mt-2 text-row-title">{children}</h3>,
                h6: ({ children }) => <h3 className="mt-2 text-row-title">{children}</h3>,
                a: ({ children, href }) => (
                  <a
                    href={safeHref(href)}
                    target="_blank"
                    rel="noopener noreferrer nofollow"
                    className="text-pane-accent-text underline"
                  >
                    {children}
                  </a>
                ),
                img: () => null,
              }}
            >
              {detail.body}
            </ReactMarkdown>
          </div>
        )}
        {/* Hidden, not empty, for a story written before research was kept (§10: data first). */}
        {waiting ? <LastTry detail={detail} /> : null}
        {detail.research ? (
          <ResearchPanel
            research={detail.research}
            edit={outlineEdit}
            asked={asked(detail.data)}
            data={detail.data}
          />
        ) : null}
        {/* Hidden, not empty, for a story that asked no database (§10: data first). */}
        {detail.data.length > 0 ? <DataWork steps={detail.data} /> : null}
      </article>

      <aside className="mt-10 flex flex-col gap-10 lg:col-span-4 lg:mt-0">
        {/* Nothing is written yet, so nothing is checked: the checks come with the copy. */}
        <section aria-labelledby="checks" className={classes("scroll-mt-8", waiting && "hidden")}>
          <SectionHead
            id="checks"
            label="Checks"
            tone={status.tone === "blocked" ? "blocked" : undefined}
            count={`${claims.length} ${claims.length === 1 ? "claim" : "claims"}`}
          />
          {summary.author === "human" ? (
            // A person's own story (ADR 0046): nothing here was checked, and it says so.
            <div className="hairline flex flex-col gap-1 py-4">
              <p className="text-footnote font-semibold text-status-review-text">
                Written by a person · not fact-checked
              </p>
              <p className="text-footnote text-muted-foreground">
                Its quotes, titles and numbers publish as written. Its claims are kept as needs
                review, so the newsroom never treats them as checked.
              </p>
            </div>
          ) : null}
          {summary.problems.length > 0 ? (
            <div className="hairline flex flex-col gap-2 py-4">
              <p className="text-footnote font-semibold text-status-blocked-text">
                Problems the verifier found
              </p>
              <ul className="flex flex-col gap-2 text-footnote">
                {summary.problems.map((problem) => (
                  <li key={problem} className="flex gap-2">
                    <VerdictDot verdict="fail" className="mt-1.5" /> {problem}
                  </li>
                ))}
              </ul>
            </div>
          ) : null}
          {summary.needs_human.length > 0 ? (
            <div className="hairline flex flex-col gap-2 py-4">
              <p className="text-footnote font-semibold">Why it needs you</p>
              <ul className="flex flex-col gap-1 text-footnote text-muted-foreground">
                {summary.needs_human.map((reason) => (
                  <li key={reason}>{reason}</li>
                ))}
              </ul>
            </div>
          ) : null}
          <ul aria-label="Claims" className="flex flex-col">
            {claims.map((claim) => (
              <li
                key={`${claim.text}-${claim.via.join()}`}
                className="hairline flex flex-col gap-1 py-3"
              >
                <span className="flex items-start gap-2 text-footnote">
                  <VerdictDot verdict={claim.verdict} className="mt-1.5" />
                  {claim.text}
                </span>
                <span className={classes("pl-4 text-caption", VERDICT_STYLE[claim.verdict].text)}>
                  {VERDICT_STYLE[claim.verdict].label} ·{" "}
                  <span className="font-normal text-muted-foreground">
                    {claim.via.length
                      ? claim.via.map((id) => outletOf(sources.get(id), id)).join(", ")
                      : "not checked"}
                  </span>
                </span>
                <div className="pl-4">
                  <DataBox
                    steps={stepsForClaim(detail.data, claim.text)}
                    label="How the database checked it"
                  />
                </div>
                {claim.position === undefined ? null : (
                  <ClaimFacts
                    storyId={summary.id}
                    position={claim.position}
                    fact={detail.facts?.find((f) => f.position === claim.position)}
                    unrecorded={detail.unrecorded?.find((u) => u.position === claim.position)}
                    canRetract={retractable}
                    onChanged={onChanged}
                  />
                )}
              </li>
            ))}
          </ul>
        </section>

        <section aria-labelledby="sources">
          <SectionHead id="sources" label="Sources" count={detail.sources.length} />
          {detail.sources.map((source) => (
            <SourceRow key={source.id} source={source} />
          ))}
        </section>
      </aside>
    </div>
  );
}

/** Published, or approved with a channel that went out: its claims are on the record. */
function wentOut(status: string, story: Record<string, unknown>): boolean {
  if (status === "published") return true;
  const channels = (story.channels ?? {}) as Record<string, { status?: string }>;
  return status === "approved" && Object.values(channels).some((c) => c?.status === "published");
}

export function StoryReaderSkeleton() {
  return (
    <div role="status" aria-busy="true" aria-label="Loading story" className="flex flex-col gap-4">
      <Skeleton className="h-3 w-48" />
      <Skeleton className="h-10 w-full max-w-article" />
      <Skeleton className="h-6 w-3/4 max-w-article" />
      {[0, 1, 2].map((n) => (
        <Skeleton key={n} className="h-24 w-full max-w-article" />
      ))}
    </div>
  );
}

/** Why the last Write article didn't finish (ADR 0045), from the story's own record, so a
 * person can fix the outline or try again. Nothing while it's writing or before any try. */
function LastTry({ detail }: { detail: StoryDetail }) {
  const last = detail.events.at(-1);
  if (detail.summary.writing || last?.status !== "write_failed") return null;
  const note = (last.note ?? {}) as Record<string, unknown>;
  const reason = typeof note.reason === "string" ? note.reason : null;
  return (
    <div role="alert" className="hairline mt-6 flex max-w-article flex-col gap-1 py-4">
      <p className="text-footnote font-semibold text-status-blocked-text">
        The last try to write it didn't finish
      </p>
      {reason ? <p className="text-footnote text-muted-foreground">{reason}</p> : null}
      <p className="text-footnote text-muted-foreground">It's still waiting: try again.</p>
    </div>
  );
}
