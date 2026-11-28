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

export interface Probe {
  id: string;
  name: string;
  description: string;
  status: "asking" | "playback" | "confirmed";
  asked: number;
  max_questions: number;
  question: ProbeQuestion | null;
  slots: ProbeSlot[];
  beat: string | null;
  problems: string[];
}
