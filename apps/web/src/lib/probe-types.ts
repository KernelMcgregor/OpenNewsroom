/** The beat probe's desk API types (docs/beat-probe.md), as generated from desk_api.schema.json. */
import type { ProbeExample } from "@/lib/api-types";

export type { Probe, ProbeExample, ProbeQuestion, ProbeSlot } from "@/lib/api-types";

export type Reaction = NonNullable<ProbeExample["reaction"]>;
