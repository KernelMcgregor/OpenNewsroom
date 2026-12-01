import { describe, expect, it } from "vitest";
import {
  type Details,
  detailsChanged,
  detailsProblem,
  entityId,
  items,
  toSendDetails,
} from "./beat-details";

const read: Details = {
  name: "City Hall",
  description: "The council and the mayor.",
  news: "## Scope\n- The council\n",
  sources: {
    x_watchlist: [{ handle: "@cityclerk", trust: "high" }],
    rss: [{ url: "https://news.example.com/feed", trust: "medium", full_text: true }],
    search_seeds: ["city council vote"],
  },
  entities: [
    { id: "person/maria-alvarez", name: "Maria Alvarez", aliases: ["Alvarez"], data_key: 3 },
  ],
  budget: { x_reads_per_day: 1500, llm_usd_per_day: 5, searches_per_day: 20 },
};

describe("the rest of a beat (ADR 0067)", () => {
  it("leaves out blank rows, so an empty added row never fails a save", () => {
    const sent = toSendDetails({
      ...read,
      sources: {
        ...read.sources,
        x_watchlist: [...(read.sources.x_watchlist ?? []), { handle: "  ", trust: "medium" }],
        search_seeds: ["city council vote", " "],
      },
      entities: [...read.entities, { id: "", name: "" }],
    });
    expect(sent.sources.x_watchlist).toHaveLength(1);
    expect(sent.sources.search_seeds).toEqual(["city council vote"]);
    expect(sent.entities).toHaveLength(1);
  });

  it("keeps an entity's link to its fact row as it travels", () => {
    const renamed = { ...read, entities: [{ ...read.entities[0], id: "person/maria-alvarez-2" }] };
    expect(toSendDetails(renamed as Details).entities[0]?.data_key).toBe(3);
  });

  it("says what the pack's patterns refuse before a round trip", () => {
    expect(detailsProblem(read)).toBeNull();
    expect(detailsProblem({ ...read, name: " " })).toMatch(/name/);
    const handle = {
      ...read.sources,
      x_watchlist: [{ handle: "cityclerk", trust: "high" as const }],
    };
    expect(detailsProblem({ ...read, sources: handle })).toMatch(/isn't an X handle/);
    const feed = { ...read.sources, rss: [{ url: "news.example.com", trust: "low" as const }] };
    expect(detailsProblem({ ...read, sources: feed })).toMatch(/feed address/);
    const twice = [...read.entities, { id: "person/maria-alvarez", name: "Other" }];
    expect(detailsProblem({ ...read, entities: twice })).toMatch(/listed twice/);
    expect(detailsProblem({ ...read, entities: [{ id: "Maria", name: "Maria" }] })).toMatch(
      /kind\/name/,
    );
    expect(detailsProblem({ ...read, budget: { ...read.budget, x_reads_per_day: -1 } })).toMatch(
      /Budgets/,
    );
  });

  it("sees no change in the details as read, whatever order the keys come in", () => {
    const reordered: Details = {
      ...read,
      budget: { llm_usd_per_day: 5, x_reads_per_day: 1500, searches_per_day: 20 },
    };
    expect(detailsChanged(read, reordered)).toBe(false);
    expect(detailsChanged(read, { ...read, news: `${read.news}- More\n` })).toBe(true);
  });

  it("makes an id from a kind and a name", () => {
    expect(entityId("person", "Pat Newclerk")).toBe("person/pat-newclerk");
    expect(entityId("Org", "Café Société")).toBe("org/cafe-societe");
    expect(entityId("person", "  ")).toBe("");
  });

  it("reads a comma-separated list as its items", () => {
    expect(items(" Alvarez, Councilmember Alvarez,, Alvarez ")).toEqual([
      "Alvarez",
      "Councilmember Alvarez",
    ]);
  });
});
