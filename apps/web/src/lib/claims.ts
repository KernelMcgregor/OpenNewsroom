/**
 * Which of a story's checked claims each sentence of its body states, so the reader can mark
 * sentences by verdict. The story file keeps each claim's text, not the sentence it came from,
 * so this matches by shared words: a sentence carries a claim when it holds most of the claim's
 * content words, and every number and quoted phrase the claim has, exactly. It only decides
 * what to underline; the verdicts are the verifier's.
 */

export type Verdict = "pass" | "needs_review" | "fail";

export interface Claim {
  text: string;
  verdict: Verdict;
  via: string[];
  /** Its place in the story's claims, from 0, malformed ones counted: what the API calls it. */
  position?: number;
}

export interface Part {
  /** the sentence exactly as written, with the space after it */
  text: string;
  claims: Claim[];
  verdict: Verdict | null;
}

const RANK: Record<Verdict, number> = { pass: 0, needs_review: 1, fail: 2 };
const VERDICTS = new Set<string>(Object.keys(RANK));
const STOP = new Set(
  "the and for that with from this was were has have had his her its their they them said says will would about into over than then also but not are been who what when where which".split(
    " ",
  ),
);
/** Share of a claim's content words a sentence must hold to state it. */
const MATCH = 0.6;

export function worst(verdicts: Verdict[]): Verdict | null {
  return verdicts.reduce<Verdict | null>(
    (acc, v) => (acc === null || RANK[v] > RANK[acc] ? v : acc),
    null,
  );
}

export function claimsOf(story: Record<string, unknown>): Claim[] {
  const raw: unknown[] = Array.isArray(story.claims) ? story.claims : [];
  return raw.flatMap((c, position) =>
    typeof c === "object" &&
    c !== null &&
    typeof (c as Claim).text === "string" &&
    VERDICTS.has((c as Claim).verdict) &&
    Array.isArray((c as Claim).via)
      ? [{ ...(c as Claim), position }]
      : [],
  );
}

function words(text: string): Set<string> {
  const found = text.toLowerCase().match(/\d[\d.,-]*\d|\d|[a-zÀ-ɏ']{3,}/g) ?? [];
  return new Set(found.map((w) => w.replace(/'s$/, "")).filter((w) => !STOP.has(w)));
}

/** Numbers and quoted words in a text: what must match exactly, not just mostly. */
function exact(text: string): { numbers: string[]; quotes: string[] } {
  const numbers = text.match(/\d[\d.,:-]*\d|\d/g) ?? [];
  const quotes = [...text.matchAll(/["“]([^"”]{3,})["”]/g)].map((m) => m[1] ?? "");
  return { numbers, quotes };
}

function flat(text: string): string {
  return text.toLowerCase().replace(/[’‘]/g, "'").replace(/\s+/g, " ");
}

function states(sentence: Set<string>, raw: string, claim: Claim): boolean {
  // A wrong number or an altered quote must never borrow a claim's verdict.
  const { numbers, quotes } = exact(claim.text);
  const own = new Set(exact(raw).numbers);
  if (!numbers.every((n) => own.has(n))) return false;
  if (!quotes.every((q) => flat(raw).includes(flat(q)))) return false;
  const wanted = words(claim.text);
  if (wanted.size === 0) return false;
  let held = 0;
  for (const w of wanted) if (sentence.has(w)) held++;
  return held / wanted.size >= MATCH;
}

/** A paragraph cut into sentences, each with the claims it states and their worst verdict. */
export function annotate(paragraph: string, claims: Claim[]): Part[] {
  const sentences = paragraph.match(/[^.!?]+(?:[.!?]+["”’)]*)?\s*/g) ?? [paragraph];
  return sentences.map((text) => {
    const held = words(text);
    const stated = claims.filter((claim) => states(held, text, claim));
    return { text, claims: stated, verdict: worst(stated.map((c) => c.verdict)) };
  });
}
