"use client";

import { useId, useState } from "react";
import { Dot, Quiet, SectionHead } from "@/components/editorial";
import { Sql } from "@/components/story/claim-box";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import type { ExampleClaim } from "@/lib/api-types";

/**
 * The owner's example claims on a connection's page (ADR 0071): a claim and the one SELECT
 * that checks it, given to the model that writes queries for claims like it. Each is held to
 * the SQL checker before it's kept, so one that writes or reads what's hidden is refused, with
 * why. The claim and SQL are plain text.
 */
export function ExamplesSection({
  examples,
  busy,
  onAdd,
  onRemove,
}: {
  examples: ExampleClaim[];
  busy: string | null;
  onAdd: (claim: string, sql: string) => Promise<boolean>;
  onRemove: (number: number) => Promise<boolean>;
}) {
  const id = useId();
  const [claim, setClaim] = useState("");
  const [sql, setSql] = useState("");
  const working = busy !== null; // anything else saving uses the same version
  return (
    <section aria-labelledby={`${id}-h`} className="mt-10 max-w-article">
      <SectionHead id={`${id}-h`} label="Example claims" count={examples.length} />
      {examples.length === 0 ? (
        <Quiet>
          No examples yet. A claim and the query that checks it shows the newsroom how to check
          claims like it.
        </Quiet>
      ) : (
        <ol className="flex flex-col">
          {examples.map((example, n) => (
            // The server keeps one example per claim (in any case), so a claim is its key
            <li key={example.claim} className="hairline flex items-start gap-3 py-4">
              <div className="flex min-w-0 flex-1 flex-col gap-2">
                <p className="text-body">{example.claim}</p>
                <Sql text={example.sql} />
                {example.flag ? (
                  <p className="flex items-baseline gap-2 text-footnote text-status-review-text">
                    <Dot tone="review" />
                    Not used: {example.flag}
                  </p>
                ) : null}
              </div>
              <Button
                size="xs"
                variant="ghost"
                disabled={working}
                aria-label={`Remove the example "${example.claim}"`}
                onClick={() => void onRemove(n + 1)}
              >
                Remove
              </Button>
            </li>
          ))}
        </ol>
      )}
      <form
        className="mt-4 flex flex-col gap-2"
        onSubmit={async (event) => {
          event.preventDefault();
          if (await onAdd(claim.trim(), sql.trim())) {
            setClaim("");
            setSql("");
          }
        }}
      >
        <label htmlFor={`${id}-c`} className="text-footnote font-medium">
          Claim
        </label>
        <Input
          id={`${id}-c`}
          value={claim}
          maxLength={500}
          onChange={(event) => setClaim(event.target.value)}
          placeholder="Maria Alvarez voted yes on the library hours vote."
        />
        <label htmlFor={`${id}-s`} className="text-footnote font-medium">
          The query that checks it
        </label>
        <Textarea
          id={`${id}-s`}
          value={sql}
          maxLength={4000}
          rows={3}
          className="font-mono text-caption"
          onChange={(event) => setSql(event.target.value)}
          placeholder="SELECT m.name, mv.choice FROM member_votes mv JOIN members m ON m.id = mv.member_id"
        />
        <div>
          <Button
            type="submit"
            variant="prominent"
            disabled={working || !claim.trim() || !sql.trim()}
          >
            {busy === "example" ? "Saving…" : "Add example"}
          </Button>
        </div>
      </form>
    </section>
  );
}
