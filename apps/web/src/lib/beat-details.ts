/** The rest of a beat on its settings page (ADR 0067): name, description, news.md, sources,
 * entities and budgets, as the desk API serves them (desk_api.schema.json). */
import type { BeatBudget, BeatDetailsPage, BeatEntity, BeatSources } from "@/lib/api-types";

export type Trust = "high" | "medium" | "low";

export interface Details {
  name: string;
  description: string;
  news: string;
  sources: BeatSources;
  entities: BeatEntity[];
  budget: BeatBudget;
}

export const TRUSTS: { value: Trust; label: string }[] = [
  { value: "high", label: "High" },
  { value: "medium", label: "Medium" },
  { value: "low", label: "Low" },
];

// The pack schemas' own patterns (sources.schema.json, entities.schema.json).
const HANDLE = /^@[A-Za-z0-9_]{1,15}$/;
const URL = /^https?:\/\/\S+$/;
const ID = /^[a-z]+\/[a-z0-9][a-z0-9-]*$/;

export function detailsOf(page: BeatDetailsPage): Details {
  const { name, description, news, sources, entities, budget } = page;
  return { name, description, news, sources, entities, budget };
}

/** What to send: blank rows left out and text trimmed, so an empty "add" row never fails. */
export function toSendDetails(details: Details): Details {
  const watch = (details.sources.x_watchlist ?? [])
    .map((w) => ({ ...w, handle: w.handle.trim() }))
    .filter((w) => w.handle !== "");
  const rss = (details.sources.rss ?? [])
    .map((r) => ({ ...r, url: r.url.trim() }))
    .filter((r) => r.url !== "");
  const seeds = (details.sources.search_seeds ?? []).map((s) => s.trim()).filter(Boolean);
  const sources: BeatSources = {};
  if (watch.length) sources.x_watchlist = watch;
  if (rss.length) sources.rss = rss;
  if (seeds.length) sources.search_seeds = seeds;
  const entities = details.entities
    .map((e) => ({ ...e, id: e.id.trim(), name: e.name.trim() }))
    .filter((e) => e.id !== "" || e.name !== "")
    .map(({ aliases, x_handles, ...e }) => ({
      ...e,
      ...(aliases?.length ? { aliases } : {}),
      ...(x_handles?.length ? { x_handles } : {}),
    }));
  return {
    name: details.name.trim(),
    description: details.description.trim(),
    news: details.news,
    sources,
    entities,
    budget: details.budget,
  };
}

/** Why the details can't be saved yet, or null. The API checks everything again; this only
 * says, before a round trip, what the pack's own patterns refuse. */
export function detailsProblem(details: Details): string | null {
  const sent = toSendDetails(details);
  if (!sent.name) return "Give the beat a name.";
  const badHandle = [
    ...(sent.sources.x_watchlist ?? []).map((w) => w.handle),
    ...sent.entities.flatMap((e) => e.x_handles ?? []),
  ].find((h) => !HANDLE.test(h));
  if (badHandle !== undefined) return `${badHandle} isn't an X handle: @ and up to 15 letters.`;
  const badUrl = (sent.sources.rss ?? []).find((r) => !URL.test(r.url));
  if (badUrl) return `${badUrl.url} isn't a feed address: start it with https://.`;
  const ids = sent.entities.map((e) => e.id);
  const badId = sent.entities.find((e) => !ID.test(e.id));
  if (badId) return `${badId.id || badId.name}: an id is kind/name, like person/maria-alvarez.`;
  const unnamed = sent.entities.find((e) => !e.name);
  if (unnamed) return `${unnamed.id}: give it a name.`;
  const twice = ids.find((id, i) => ids.indexOf(id) !== i);
  if (twice) return `${twice} is listed twice.`;
  const { x_reads_per_day, llm_usd_per_day, searches_per_day } = sent.budget;
  const counts = [x_reads_per_day, searches_per_day ?? 0];
  if (counts.some((n) => !Number.isInteger(n) || n < 0) || !(llm_usd_per_day >= 0))
    // NaN, from a box left empty or holding a bad amount, fails here too.
    return "Budgets are whole numbers of reads and searches, and dollars, none below zero.";
  return null;
}

/** Whether saving would change anything. */
export function detailsChanged(read: Details, now: Details): boolean {
  return canonical(toSendDetails(read)) !== canonical(toSendDetails(now));
}

/** An id for a new entity from its kind and name: "person", "Pat Newclerk" → person/pat-newclerk. */
export function entityId(kind: string, name: string): string {
  const slug = name
    .normalize("NFKD")
    .replace(/[̀-ͯ]/g, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "");
  const k = kind.toLowerCase().replace(/[^a-z]/g, "") || "person";
  return slug ? `${k}/${slug}` : "";
}

/** A comma-separated list as typed, read as its items: trimmed, blanks and repeats dropped. */
export function items(text: string): string[] {
  return [
    ...new Set(
      text
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean),
    ),
  ];
}

function canonical(value: unknown): string {
  return JSON.stringify(value, (_key, v) =>
    v && typeof v === "object" && !Array.isArray(v)
      ? Object.fromEntries(Object.entries(v).sort(([a], [b]) => a.localeCompare(b)))
      : v,
  );
}
