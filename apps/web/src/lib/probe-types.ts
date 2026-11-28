/**
 * The beat probe's desk API contract (docs/beat-probe.md), until desk_api.schema.json serves it
 * and api-types.ts is generated from it: then these come from there.
 */
export interface ProbeQuestion {
  id: string;
  slot: string;
  mode: "open" | "confirm" | "edge_case";
  text: string;
  chips: string[];
}

export interface ProbeSlot {
  name: string;
  label: string;
  required: boolean;
  state: "empty" | "inferred" | "asked" | "confirmed";
  confidence: number;
  sentences: string[];
}

export type Reaction = "cover" | "maybe" | "skip";

/** A story to react to: real, from the probe's dry-run sweep, or hypothetical (always labelled,
 * never presented as news) when the sweep found too few. */
export interface ProbeExample {
  id: string;
  kind: "real" | "hypothetical";
  headline: string;
  source: string | null;
  url: string | null;
  published_at: string | null;
  excerpt: string | null;
  reaction: Reaction | null;
  reasons: string[];
}

export interface Probe {
  id: string;
  name: string;
  description: string;
  status: "asking" | "reacting" | "playback" | "confirmed";
  asked: number;
  max_questions: number;
  question: ProbeQuestion | null;
  /** While reacting: about ten stories, each with the owner's reaction once given. */
  examples: ProbeExample[];
  slots: ProbeSlot[];
  beat: string | null;
  problems: string[];
}
