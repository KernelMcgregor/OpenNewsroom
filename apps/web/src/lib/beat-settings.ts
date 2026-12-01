/**
 * The step-1 settings of Add a beat (docs/beat-settings.md; ADR 0052): what each one is and
 * its default. Only the settings the owner changes are sent: anything left at its default is
 * worked out from the description, or keeps its safe default (approval, channels, auto-write
 * and humanize are never inferred).
 */

export type Channel = "site_markdown" | "x_thread" | "webhook";

export interface StepSettings {
  /** A preset's slug, or CUSTOM while the owner pastes samples of their own (ADR 0057). */
  voice?: string;
  voice_samples?: string[];
  audience?: string;
  editorial_line?: string;
  single_source_briefs?: boolean;
  auto_write?: boolean;
  humanize?: boolean;
  research_depth?: "quick" | "standard" | "deep";
  research_perspectives?: "full_picture" | "lean_to_line" | "mostly_our_side";
  schedule?: string;
  max_stories_per_day?: number;
  fast_lane?: boolean;
  fast_lane_minutes?: 5 | 15 | 30;
  timezone?: string;
  quiet_hours?: { start: string; end: string };
  approval?: "queue" | "auto_after_checks";
  breaking_approval?: "queue" | "follow_beat";
  publish?: Channel[];
}

/** The voice choice that means "my own writing": never sent; the samples are (ADR 0057). */
export const CUSTOM = "@custom"; // never a preset's slug, which can't start with "@"
export const MIN_SAMPLES = 2;
export const MAX_SAMPLES = 5;
const MAX_SAMPLE_WORDS = 800;
const MAX_SAMPLE_CHARACTERS = 8000; // the schema's limit
const MIN_WORDS = 60; // what a voice needs to be measured (ADR 0054); the API checks exactly

const words = (text: string) => text.split(/\s+/).filter(Boolean).length;

/** Why the pasted samples can't start a beat yet, or null. The desk API has the last word. */
export function samplesProblem(settings: StepSettings): string | null {
  if (settings.voice !== CUSTOM) return null;
  const samples = (settings.voice_samples ?? []).map((s) => s.trim()).filter(Boolean);
  if (samples.length < MIN_SAMPLES) return `Paste at least ${MIN_SAMPLES} samples of writing.`;
  if (samples.length > MAX_SAMPLES) return `Use at most ${MAX_SAMPLES} samples.`;
  if (samples.some((s) => words(s) > MAX_SAMPLE_WORDS || s.length > MAX_SAMPLE_CHARACTERS))
    return `Keep each sample to at most ${MAX_SAMPLE_WORDS} words (${MAX_SAMPLE_CHARACTERS} characters).`;
  if (samples.reduce((n, s) => n + words(s), 0) < MIN_WORDS)
    return `The samples need about ${MIN_WORDS} words between them to show a voice.`;
  return null;
}

/** Why the quiet hours can't start a beat yet, or null: both times, and not the same. */
export function quietProblem(settings: StepSettings): string | null {
  const quiet = settings.quiet_hours;
  if (!quiet) return null;
  if (!quiet.start || !quiet.end) return "Give quiet hours a start and an end time.";
  if (quiet.start === quiet.end) return "Quiet hours can't start and end at the same time.";
  return null;
}

/** What each setting is until the owner changes it. */
export const DEFAULTS = {
  voice: "",
  voice_samples: [] as string[],
  audience: "",
  editorial_line: "",
  single_source_briefs: false,
  auto_write: true,
  humanize: true,
  research_depth: "standard",
  research_perspectives: "full_picture",
  schedule: "0 */3 * * *",
  max_stories_per_day: 6,
  fast_lane: false,
  fast_lane_minutes: 15,
  timezone: "",
  quiet_hours: { start: "23:00", end: "07:00" },
  approval: "queue",
  breaking_approval: "queue",
  publish: ["site_markdown"] as Channel[],
} as const;

export const EVERY: { value: string; label: string }[] = [
  { value: "0 * * * *", label: "Every hour" },
  { value: "0 */3 * * *", label: "Every 3 hours" },
  { value: "0 */6 * * *", label: "Every 6 hours" },
  { value: "0 */12 * * *", label: "Every 12 hours" },
];

export const DEPTHS: { value: NonNullable<StepSettings["research_depth"]>; label: string }[] = [
  { value: "quick", label: "Quick: what the newsroom already has" },
  { value: "standard", label: "Standard: a search for a second outlet when needed" },
  { value: "deep", label: "Deep: look from several sides first" },
];

export const SIDES: { value: NonNullable<StepSettings["research_perspectives"]>; label: string }[] =
  [
    { value: "full_picture", label: "Every side with a stake" },
    { value: "lean_to_line", label: "The sides our line cares about first" },
    { value: "mostly_our_side", label: "Mostly the sides our line cares about" },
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
  if (out.voice === CUSTOM) {
    // The owner's own writing: the samples go, never the marker (ADR 0057).
    out.voice_samples = (out.voice_samples ?? []).map((s) => s.trim()).filter(Boolean);
    delete out.voice;
  } else {
    delete out.voice_samples; // pasted, then a preset chosen after all
  }
  if (out.voice === "") delete out.voice;
  // The sides matter only at Deep: chosen, then the depth changed, they aren't sent.
  if (out.research_depth !== "deep") delete out.research_perspectives;
  // The fast lane's interval matters only with the fast lane on (ADR 0066).
  if (out.fast_lane !== true) delete out.fast_lane_minutes;
  if (out.timezone !== undefined) {
    const zone = out.timezone.trim();
    if (zone) out.timezone = zone;
    else delete out.timezone;
  }
  // Breaking stories' own wait matters only when clean stories publish alone (ADR 0064).
  if (out.approval !== "auto_after_checks") delete out.breaking_approval;
  return Object.keys(out).length > 0 ? out : null;
}

/** A setting the beat holds in a form the page can't show (ADR 0067), in the page's words. */
export const KEPT = {
  audience: "Who it's for",
  editorial_line: "Editorial line",
  schedule: "Look for news",
  max_stories_per_day: "Stories a day",
  publish: "Where approved stories go",
} as const;

/** Why a beat's edited settings can't be saved yet, or null: the quiet hours, and an audience
 * the beat had, emptied (a beat's audience can be rewritten, not removed). */
export function editProblem(read: StepSettings, now: StepSettings): string | null {
  if (read.audience && !now.audience?.trim())
    return "Say who the stories are for: a beat's audience can be changed, not removed.";
  return quietProblem(now);
}

/** The settings as the edit page holds them: the beat's, with an empty voice meaning "keep the
 * voice it has" when that voice isn't a preset as it is. */
export function editable(settings: StepSettings): StepSettings {
  return { ...settings, voice: settings.voice ?? "" };
}

/** Whether what's on the page would save something different from what was read. */
export function changed(read: StepSettings, now: StepSettings): boolean {
  return canonical(toSend(read)) !== canonical(toSend(now));
}

/** JSON with the keys in one order, so the same settings always read the same. */
function canonical(settings: StepSettings | null): string {
  const entries = Object.entries(settings ?? {}).filter(([, v]) => v !== undefined);
  return JSON.stringify(entries.sort(([a], [b]) => a.localeCompare(b)));
}
