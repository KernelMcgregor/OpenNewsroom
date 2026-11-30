/**
 * The step-1 settings of Add a beat (docs/beat-settings.md; ADR 0052): what each one is and
 * its default. Only the settings the owner changes are sent: anything left at its default is
 * worked out from the description, or keeps its safe default (approval, channels, auto-write
 * and humanize are never inferred).
 */

export type Channel = "site_markdown" | "x_thread" | "webhook";

export interface StepSettings {
  voice?: string;
  audience?: string;
  editorial_line?: string;
  single_source_briefs?: boolean;
  auto_write?: boolean;
  humanize?: boolean;
  schedule?: string;
  max_stories_per_day?: number;
  fast_lane?: boolean;
  approval?: "queue" | "auto_after_checks";
  publish?: Channel[];
}

/** What each setting is until the owner changes it. */
export const DEFAULTS = {
  voice: "",
  audience: "",
  editorial_line: "",
  single_source_briefs: false,
  auto_write: true,
  humanize: true,
  schedule: "0 */3 * * *",
  max_stories_per_day: 6,
  fast_lane: false,
  approval: "queue",
  publish: ["site_markdown"] as Channel[],
} as const;

export const EVERY: { value: string; label: string }[] = [
  { value: "0 * * * *", label: "Every hour" },
  { value: "0 */3 * * *", label: "Every 3 hours" },
  { value: "0 */6 * * *", label: "Every 6 hours" },
  { value: "0 */12 * * *", label: "Every 12 hours" },
];

export const CHANNELS: { value: Channel; label: string }[] = [
  { value: "site_markdown", label: "The site" },
  { value: "x_thread", label: "An X thread" },
  { value: "webhook", label: "The webhook" },
];

/** A setting's value as shown: the owner's, or its default. */
export function shown<K extends keyof StepSettings>(
  settings: StepSettings,
  key: K,
): NonNullable<StepSettings[K]> {
  return (settings[key] ?? DEFAULTS[key]) as NonNullable<StepSettings[K]>;
}

/** What to send: only the settings the owner set, with text trimmed and an empty audience left
 * to the probe. An empty editorial line is the owner choosing neutral, so it's sent. */
export function toSend(settings: StepSettings): StepSettings | null {
  const out: StepSettings = { ...settings };
  if (out.audience !== undefined) {
    const audience = out.audience.trim();
    if (audience) out.audience = audience;
    else delete out.audience;
  }
  if (out.editorial_line !== undefined) out.editorial_line = out.editorial_line.trim();
  if (out.voice === "") delete out.voice;
  return Object.keys(out).length > 0 ? out : null;
}
