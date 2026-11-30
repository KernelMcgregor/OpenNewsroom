/** The beat probe's desk API types (docs/beat-probe.md), as generated from desk_api.schema.json
 * into api-types.ts (`pnpm --filter @newsroom/web gen:api`); `Reaction` derives from them, so a
 * schema change flows through here on its own. */
import type { ProbeExample } from "@/lib/api-types";

export type { Probe, ProbeExample, ProbeQuestion, ProbeSetting, ProbeSlot } from "@/lib/api-types";

export type Reaction = NonNullable<ProbeExample["reaction"]>;
