import { SectionHead } from "@/components/editorial";
import type { DataStep } from "@/lib/api-types";
import { StepWork } from "./claim-box";

/** Showing the work (ADR 0071): each claim checked against the beat's databases, each outline
 * need asked of them and the verifier's reading of each answer a claim cites, in order, with
 * the SQL that ran, every failed try, the rows logged for its answer, the span each verdict
 * rests on and the meanings of the columns it read. The claims and needs are model output and
 * the rows the owner's own data: all plain text. Read from what was kept; the page never
 * queries a database. */
export function DataWork({ steps }: { steps: DataStep[] }) {
  return (
    <section aria-labelledby="database" className="mt-12 max-w-article scroll-mt-8">
      <SectionHead
        id="database"
        label="Database"
        count={`${steps.length} ${steps.length === 1 ? "step" : "steps"}`}
      />
      <ol className="flex flex-col">
        {steps.map((step, n) => (
          // biome-ignore lint/suspicious/noArrayIndexKey: the story's own record, in order
          <li key={`${n}:${step.text}`} className="hairline flex flex-col gap-2 py-4">
            <StepWork step={step} title={step.text} />
          </li>
        ))}
      </ol>
    </section>
  );
}
