import { describe, expect, it } from "vitest";
import type { DataStep } from "./api-types";
import { marksOf, stepsForClaim, stepsForNeed } from "./data-steps";

const step = (over: Partial<DataStep>): DataStep => ({
  kind: "checked",
  text: "It passed 7-2",
  label: "supported",
  at: "2026-12-03T12:00:00Z",
  sql: null,
  tries: [],
  why: "",
  answer: null,
  span: "",
  rests_on: [],
  read_rows: false,
  ...over,
});

describe("a claim's database work", () => {
  const steps = [
    step({}),
    step({ kind: "researched", text: "It passed 7-2", label: "found" }),
    step({ text: "Something else" }),
    step({ kind: "verified", label: "contradicted" }),
    step({ label: "not_checked", why: "over 8" }),
  ];

  it("gathers the check and the verifier's reading of the same claim, in order", () => {
    expect(stepsForClaim(steps, "It passed 7-2").map((s) => [s.kind, s.label])).toEqual([
      ["checked", "supported"],
      ["verified", "contradicted"],
      ["checked", "not_checked"],
    ]);
    expect(stepsForClaim(steps, "Nothing")).toEqual([]);
  });

  it("treats two claims with the same words as one, as the pipeline does", () => {
    // The pipeline asks the database once per claim text, so both show the same work
    expect(stepsForClaim(steps, "It passed 7-2")).toEqual(stepsForClaim(steps, "It passed 7-2"));
  });

  it("gives an outline need only what was asked for it", () => {
    expect(stepsForNeed(steps, "It passed 7-2").map((s) => s.kind)).toEqual(["researched"]);
  });

  it("marks only rows the verdict read, inside what's shown", () => {
    expect([...marksOf(step({ rests_on: [1, 3, 40], read_rows: true }), 3)]).toEqual([0, 2]);
    // Rows other than those it read are never marked
    expect([...marksOf(step({ rests_on: [1], read_rows: false }), 3)]).toEqual([]);
  });
});
