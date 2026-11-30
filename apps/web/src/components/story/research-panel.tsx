import { SectionHead } from "@/components/editorial";
import type { Research } from "@/lib/api-types";

/** What a story was written from (ADRs 0041, 0042): the research summary, the outline, and
 * what each source gave it. Working notes, not the article: sans, on the page's solid surface.
 * Everything here is model output about scraped text, so it's plain text only; quotes shown
 * as quotes were checked against their source, and ones that failed are never shown as quotes. */
export function ResearchPanel({ research }: { research: Research }) {
  const { notes, outline, labels } = research;
  const name = (id: string) => labels[id] ?? id;
  const noted = notes?.sources ?? [];
  return (
    <section aria-labelledby="research" className="mt-12 max-w-article scroll-mt-8">
      <SectionHead
        id="research"
        label="Research"
        count={notes ? `${noted.length} noted` : undefined}
      />

      {notes ? (
        <div className="hairline flex flex-col gap-2 py-4">
          <p className="text-body">{notes.summary}</p>
          <Corroboration added={notes.corroborated.map(name)} tried={notes.corroboration_tried} />
        </div>
      ) : null}

      {outline ? (
        <div className="hairline py-4">
          <h3 className="text-footnote font-semibold">Outline</h3>
          <p className="mt-2 text-body">
            <span className="text-caption text-muted-foreground">Lede · </span>
            {outline.lede}
          </p>
          <ol className="mt-2 flex list-decimal flex-col gap-2 pl-6 text-body">
            {outline.points.map((point, n) => (
              // biome-ignore lint/suspicious/noArrayIndexKey: model output can repeat; a static list
              <li key={`${n}:${point.text}`}>
                {point.text}
                <span className="block text-caption font-normal text-muted-foreground">
                  {point.via.map(name).join(", ")}
                </span>
              </li>
            ))}
          </ol>
        </div>
      ) : null}

      {noted.length > 0 ? (
        <div className="hairline py-4">
          <h3 className="text-footnote font-semibold">What each source gave</h3>
          <ul className="flex flex-col">
            {noted.map((source) => (
              <li
                key={source.id}
                className="hairline flex flex-col gap-2 py-3 last:border-b-0 last:pb-0"
              >
                <span className="text-headline">{name(source.id)}</span>
                <ul className="flex flex-col gap-2 text-footnote">
                  {source.takeaways.map((takeaway, n) => (
                    // biome-ignore lint/suspicious/noArrayIndexKey: model output can repeat; a static list
                    <li key={`${n}:${takeaway.fact}`} className="flex flex-col gap-1">
                      <span>{takeaway.fact}</span>
                      {takeaway.quotes.map((quote, n) => (
                        // biome-ignore lint/suspicious/noArrayIndexKey: model output can repeat; a static list
                        <span key={`${n}:${quote}`} className="text-muted-foreground">
                          “{quote}” <span className="text-caption">· exact in this source</span>
                        </span>
                      ))}
                    </li>
                  ))}
                </ul>
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      {notes && notes.dropped_quotes.length > 0 ? (
        <div className="hairline flex flex-col gap-2 py-4">
          <h3 className="text-footnote font-semibold text-status-review-text">
            Not found in its source
          </h3>
          <p className="text-caption font-normal text-muted-foreground">
            Words the research offered as quotes that its source doesn't hold. Left out of the notes
            and the story.
          </p>
          <ul className="flex flex-col gap-1 text-footnote text-muted-foreground">
            {notes.dropped_quotes.map((text, n) => (
              // biome-ignore lint/suspicious/noArrayIndexKey: model output can repeat; a static list
              <li key={`${n}:${text}`}>{unquoted(text)}</li>
            ))}
          </ul>
        </div>
      ) : null}
    </section>
  );
}

function Corroboration({ added, tried }: { added: string[]; tried: boolean | null }) {
  if (added.length > 0) {
    return (
      <p className="text-footnote text-muted-foreground">Corroboration found {added.join(", ")}.</p>
    );
  }
  if (tried) {
    return (
      <p className="text-footnote text-muted-foreground">
        Corroboration looked for another outlet and found none.
      </p>
    );
  }
  return null;
}

/** Unchecked words, with any quote marks of their own taken off: never shown as a quote. */
function unquoted(text: string): string {
  return text.replace(/^["'“”‘’«»„]+|["'“”‘’«»„]+$/g, "");
}
