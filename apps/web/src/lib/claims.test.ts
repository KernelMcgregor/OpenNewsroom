import { describe, expect, test } from "vitest";
import { annotate, type Claim, claimsOf, worst } from "./claims";

const claims: Claim[] = [
  {
    text: "The full council vote on the transit budget moves to March 12",
    verdict: "pass",
    via: ["ev_a"],
  },
  { text: "The plan cleared committee 7-2", verdict: "needs_review", via: ["ev_b"] },
  { text: "Alvarez called the delay a victory", verdict: "fail", via: ["ev_c"] },
];

describe("annotate", () => {
  test("each sentence carries the claims it states, by shared words", () => {
    const parts = annotate(
      "The full council vote on the transit budget moves to March 12, the council said. The plan cleared committee 7-2 last week.",
      claims,
    );
    expect(parts.map((p) => [p.text.trim().slice(0, 20), p.verdict])).toEqual([
      ["The full council vot", "pass"],
      ["The plan cleared com", "needs_review"],
    ]);
    expect(parts[0]?.claims.map((c) => c.via)).toEqual([["ev_a"]]);
  });

  test("a sentence nothing claims is left plain", () => {
    const [part] = annotate("Residents packed the hall on a rainy night.", claims);
    expect(part?.verdict).toBeNull();
    expect(part?.claims).toEqual([]);
  });

  test("the text is kept exactly, so nothing is rewritten on screen", () => {
    const paragraph =
      '"We\'re not done yet," Mayor Alvarez wrote.  Alvarez called the delay a victory!';
    expect(
      annotate(paragraph, claims)
        .map((p) => p.text)
        .join(""),
    ).toBe(paragraph);
  });

  test("a wrong number never borrows a claim's verdict", () => {
    const [part] = annotate("The plan cleared the committee 6-3 last week.", claims);
    expect(part?.verdict).toBeNull();
  });

  test("an altered quote never borrows a claim's verdict", () => {
    const quoted: Claim[] = [
      { text: 'Alvarez wrote "we are not done yet"', verdict: "pass", via: ["ev_m"] },
    ];
    expect(annotate('Alvarez wrote "we are done" on Monday.', quoted)[0]?.verdict).toBeNull();
    expect(annotate('Alvarez wrote "We are not done yet" on Monday.', quoted)[0]?.verdict).toBe(
      "pass",
    );
  });

  test("a sentence two claims share shows the worst verdict", () => {
    const [part] = annotate(
      "The plan cleared committee 7-2, and Alvarez called the delay a victory.",
      claims,
    );
    expect(part?.verdict).toBe("fail");
  });
});

test("worst ranks fail over needs_review over pass", () => {
  expect(worst(["pass", "needs_review"])).toBe("needs_review");
  expect(worst(["pass", "fail", "needs_review"])).toBe("fail");
  expect(worst([])).toBeNull();
});

test("claimsOf reads the story frontmatter's claims, skipping anything malformed", () => {
  const story = { claims: [{ text: 3 }, claims[0], { text: "x", verdict: "maybe", via: [] }] };
  // Each keeps its place in the story, the malformed ones counted: what the API calls it
  expect(claimsOf(story)).toEqual([{ ...claims[0], position: 1 }]);
  expect(claimsOf({})).toEqual([]);
});
