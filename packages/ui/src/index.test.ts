import { expect, test } from "vitest";
import { packageName } from "./index";

test("package loads", () => {
  expect(packageName).toMatch(/^@newsroom\//);
});
