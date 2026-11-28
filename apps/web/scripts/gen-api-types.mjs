// Generates src/lib/api-types.ts from packages/schema's desk_api.schema.json (ADR 0031): the
// web app's types come from the same contract as the API's Pydantic models.
// Run: pnpm --filter @newsroom/web gen:api. A test fails if the committed file drifts.
import { readFileSync, writeFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { compile } from "json-schema-to-typescript";

const here = dirname(fileURLToPath(import.meta.url));
export const SCHEMA = resolve(
  here,
  "../../../packages/schema/src/newsroom_schema/schemas/desk_api.schema.json",
);
export const OUTPUT = resolve(here, "../src/lib/api-types.ts");

export async function generate() {
  const schema = JSON.parse(readFileSync(SCHEMA, "utf8"));
  // Every $def becomes an exported type; the root is only a container for them.
  const root = {
    ...schema,
    type: "object",
    properties: Object.fromEntries(
      Object.keys(schema.$defs).map((k) => [k, { $ref: `#/$defs/${k}` }]),
    ),
    additionalProperties: false,
  };
  const ts = await compile(root, "DeskApi", {
    bannerComment:
      "/* Generated from packages/schema desk_api.schema.json by scripts/gen-api-types.mjs. Do not edit. */",
    additionalProperties: false,
    declareExternallyReferenced: true,
    format: false,
  });
  return ts;
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  writeFileSync(OUTPUT, await generate());
  console.log(`wrote ${OUTPUT}`);
}
