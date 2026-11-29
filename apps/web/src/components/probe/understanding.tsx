import { classes, SectionHead } from "@/components/editorial";
import type { ProbeSlot } from "@/lib/probe-types";

/** A slot's sentences. What the probe inferred has a dotted underline: a guess the owner hasn't
 * confirmed (docs/beat-probe.md, Playback). */
export function SlotSentences({ slot, serif = false }: { slot: ProbeSlot; serif?: boolean }) {
  if (slot.sentences.length === 0) {
    return <p className="text-footnote text-muted-foreground">Not yet.</p>;
  }
  const guessed = slot.state === "inferred";
  return (
    <ul className="flex flex-col gap-1">
      {slot.sentences.map((sentence) => (
        <li
          key={sentence}
          className={classes(serif ? "font-serif text-dek" : "text-footnote", "text-pretty")}
        >
          <span
            className={
              guessed ? "underline decoration-dotted decoration-1 underline-offset-4" : undefined
            }
          >
            {sentence}
          </span>
          {guessed ? <span className="sr-only"> (a guess)</span> : null}
        </li>
      ))}
    </ul>
  );
}

/** The beat as understood so far, filling in live. While a question is asked it stays folded
 * under it, so the question is the thing to look at. */
export function Understanding({ slots, folded = false }: { slots: ProbeSlot[]; folded?: boolean }) {
  if (folded) {
    const filled = slots.filter((s) => s.sentences.length > 0).length;
    return (
      <details className="section-rule pt-3">
        <summary className="cursor-pointer text-section-label uppercase outline-none focus-visible:ring-2 focus-visible:ring-ring">
          What I understand so far{" "}
          <span className="font-medium normal-case tracking-normal text-muted-foreground">
            {filled} of {slots.length}
          </span>
        </summary>
        <Lines slots={slots} />
      </details>
    );
  }
  return (
    <section aria-labelledby="understood">
      <SectionHead id="understood" label="What I understand" />
      <Lines slots={slots} />
    </section>
  );
}

function Lines({ slots }: { slots: ProbeSlot[] }) {
  return (
    <>
      <dl className="flex flex-col">
        {slots.map((slot) => (
          <div key={slot.name} className="hairline flex flex-col gap-1 py-3">
            <dt className="text-kicker uppercase text-muted-foreground">{slot.label}</dt>
            <dd>
              <SlotSentences slot={slot} />
            </dd>
          </div>
        ))}
      </dl>
    </>
  );
}
