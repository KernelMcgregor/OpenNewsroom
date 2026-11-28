import { expect, test } from "vitest";
import { safeHref } from "./links";

test("only http(s) URLs become links", () => {
  expect(safeHref("https://ledger.example/a")).toBe("https://ledger.example/a");
  expect(safeHref("HTTP://ledger.example/a")).toBe("HTTP://ledger.example/a");
  expect(safeHref("javascript:alert(1)")).toBeUndefined();
  expect(safeHref(" data:text/html,x")).toBeUndefined();
  expect(safeHref(undefined)).toBeUndefined();
});
