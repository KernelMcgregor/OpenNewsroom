import { classes, SectionHead } from "@/components/editorial";
import type { Probe, ProbeSetting, ProbeSlot } from "@/lib/probe-types";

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

/** The questions answered so far and what the owner said, newest first. */
export function Answered({ answered }: { answered: Probe["answered"] }) {
  if (answered.length === 0) return null;
  return (
    <section aria-labelledby="answered">
      <SectionHead id="answered" label="Your answers" count={answered.length} />
      <ol className="flex flex-col">
        {[...answered].reverse().map((item) => (
          <li
            key={`${item.question}\n${item.answer}`}
            className="hairline flex flex-col gap-1 py-3"
          >
            <span className="text-footnote text-muted-foreground">{item.question}</span>
            <span className="text-footnote">{item.answer}</span>
          </li>
        ))}
      </ol>
    </section>
  );
}

/** The settings no slot holds, one sentence each. A setting the owner didn't choose is marked as
 * the default (ADR 0053). */
export function SettingSentences({
  settings,
  serif = false,
}: {
  settings: ProbeSetting[];
  serif?: boolean;
}) {
  return (
    <ul className="flex flex-col gap-1">
      {settings.map((setting) => (
        <li
          key={setting.name}
          className={classes(serif ? "font-serif text-dek" : "text-footnote", "text-pretty")}
        >
          {setting.sentence}
          {setting.chosen ? null : (
            <span className="font-sans text-footnote text-muted-foreground"> (default)</span>
          )}
        </li>
      ))}
    </ul>
  );
}

/** The beat as understood so far, filling in live, then its settings. */
export function Understanding({
  slots,
  settings,
}: {
  slots: ProbeSlot[];
  settings: ProbeSetting[];
}) {
  return (
    <section aria-labelledby="understood">
      <SectionHead id="understood" label="What I understand" />
      <dl className="flex flex-col">
        {slots.map((slot) => (
          <div key={slot.name} className="hairline flex flex-col gap-1 py-3">
            <dt className="text-kicker uppercase text-muted-foreground">{slot.label}</dt>
            <dd>
              <SlotSentences slot={slot} />
            </dd>
          </div>
        ))}
        {settings.length > 0 ? (
          <div className="hairline flex flex-col gap-1 py-3">
            <dt className="text-kicker uppercase text-muted-foreground">Settings</dt>
            <dd>
              <SettingSentences settings={settings} />
            </dd>
          </div>
        ) : null}
      </dl>
    </section>
  );
}
