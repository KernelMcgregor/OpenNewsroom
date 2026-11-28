import { readFileSync } from "node:fs";
import { expect, test } from "vitest";
// @ts-expect-error: a plain .mjs build script, without type declarations
import { generate, OUTPUT } from "../../scripts/gen-api-types.mjs";

test("the API types match the desk API schema (run `pnpm gen:api` after a schema change)", async () => {
  expect(readFileSync(OUTPUT, "utf8")).toBe(await generate());
});
