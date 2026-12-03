import type { DataStep } from "./api-types";

/** A claim's database work (ADR 0071): its check and the verifier's reading of the same
 * claim, in the order they happened. Matched by its words, as the pipeline asks the database
 * once per claim text: two claims with the same words are the same claim. */
export function stepsForClaim(steps: DataStep[], claim: string): DataStep[] {
  return steps.filter((s) => s.kind !== "researched" && s.text === claim);
}

/** What an outline need was asked of the beat's databases. */
export function stepsForNeed(steps: DataStep[], need: string): DataStep[] {
  return steps.filter((s) => s.kind === "researched" && s.text === need);
}

/** The shown rows (by index) a verdict rests on: only when they're the rows it read. */
export function marksOf(step: DataStep, shown: number): Set<number> {
  if (!step.read_rows) return new Set();
  return new Set(step.rests_on.filter((n) => n >= 1 && n <= shown).map((n) => n - 1));
}
