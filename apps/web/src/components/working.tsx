"use client";

import { useEffect, useState } from "react";

/**
 * Something is happening: a moving band, what's being done, and how long it's taken. A model
 * call can take a while; the owner should always see that it's working (never a frozen page).
 * The later lines say only what's true at any length of wait: nothing claims progress the
 * desk can't measure.
 */
export function Working({ label, detail }: { label: string; detail?: string }) {
  const [seconds, setSeconds] = useState(0);
  useEffect(() => {
    const started = Date.now();
    const tick = setInterval(() => setSeconds(Math.floor((Date.now() - started) / 1000)), 1000);
    return () => clearInterval(tick);
  }, []);
  const patience =
    seconds >= 45
      ? "Still going. A long description, or a busy model, can take a minute or two."
      : seconds >= 12
        ? "Still working: the model is writing this. It usually takes under a minute."
        : detail;
  return (
    <div role="status" aria-live="polite" className="flex flex-col gap-2">
      <div className="desk-working-track" aria-hidden>
        <div className="desk-working-band" />
      </div>
      <p className="flex items-baseline justify-between gap-4 text-footnote">
        <span>{label}</span>
        <span className="tabular-nums text-muted-foreground" aria-hidden>
          {seconds}s
        </span>
      </p>
      {patience ? <p className="text-footnote text-muted-foreground">{patience}</p> : null}
    </div>
  );
}
