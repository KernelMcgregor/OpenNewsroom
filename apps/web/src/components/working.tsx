"use client";

import { useEffect, useState } from "react";
import { Orb, type OrbState } from "@/components/orb/orb";

/**
 * Something is happening: a thinking orb (Thinking Orbs, MIT, src/components/orb), what's being
 * done, and how long it's taken. A model call can take a while; the owner should always see that
 * it's working. The later lines say only what's true at any length of wait: nothing claims
 * progress the desk can't measure. With reduced motion the orb holds still.
 */
export function Working({
  label,
  state = "reasoning",
}: {
  label: string;
  /** what the orb shows: reasoning (the model writing), searching, working */
  state?: OrbState;
}) {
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
        : null;
  return (
    <div role="status" aria-live="polite" className="flex items-start gap-3">
      <Orb state={state} size={28} className="mt-0.5 shrink-0 text-primary" />
      <div className="flex min-w-0 flex-col gap-1">
        <p className="text-body">
          {label}
          <span className="ml-2 tabular-nums text-muted-foreground" aria-hidden>
            {seconds}s
          </span>
        </p>
        {patience ? <p className="text-footnote text-muted-foreground">{patience}</p> : null}
      </div>
    </div>
  );
}
