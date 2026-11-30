import { describe, expect, it } from "vitest";
import type { Beat, StorySummary } from "./api-types";
import {
  beatDot,
  beatName,
  canApproveHere,
  dailyCount,
  isBlocked,
  isStale,
  needsYouOrder,
  reasonOf,
  statusOf,
} from "./desk";

function story(over: Partial<StorySummary>): StorySummary {
  return {
    id: "st_1",
    beat: "city-hall",
    type: "brief",
    status: "queued",
    headline: "A headline",
    dek: null,
    created: "2026-11-27T12:00:00Z",
    outcome: "pass",
    claims: { pass: 1, needs_review: 0, fail: 0 },
    sources: 2,
    problems: [],
    needs_human: [],
    writing: false,
    author: "agent",
    ...over,
  };
}

function beat(name: string, cap: number): Beat {
  return {
    beat: name,
    name,
    description: "",
    approval: "queue",
    max_stories_per_day: cap,
    single_source_briefs: false,
  };
}

const NOW = new Date("2026-11-27T20:00:00Z");

describe("beatName", () => {
  it("title-cases the slug", () => {
    expect(beatName("city-hall")).toBe("City Hall");
    expect(beatName("city-and-county")).toBe("City And County");
    expect(beatName("mma_news")).toBe("Mma News");
  });
});

describe("beatDot", () => {
  it("colours beats by position and wraps after five", () => {
    const beats = ["a", "b", "c", "d", "e", "f"];
    expect(beatDot(beats, "a")).toBe("bg-beat-1");
    expect(beatDot(beats, "e")).toBe("bg-beat-5");
    expect(beatDot(beats, "f")).toBe("bg-beat-1");
  });
});

describe("isBlocked and canApproveHere", () => {
  it("a block outcome or a failed claim is blocked", () => {
    expect(isBlocked(story({ outcome: "block" }))).toBe(true);
    expect(isBlocked(story({ claims: { pass: 0, needs_review: 0, fail: 1 } }))).toBe(true);
    expect(isBlocked(story({}))).toBe(false);
  });

  it("approves from Today only with no failing or doubtful check", () => {
    expect(canApproveHere(story({}))).toBe(true);
    expect(canApproveHere(story({ claims: { pass: 1, needs_review: 1, fail: 0 } }))).toBe(false);
    expect(canApproveHere(story({ outcome: "block" }))).toBe(false);
    expect(canApproveHere(story({ outcome: null }))).toBe(false);
    expect(canApproveHere(story({ problems: ["x"] }))).toBe(false);
    expect(canApproveHere(story({ needs_human: ["one source"] }))).toBe(false);
    expect(canApproveHere(story({ status: "approved" }))).toBe(false);
  });
});

describe("reasonOf", () => {
  it("is the verifier's own words: a problem first, then why it needs a person", () => {
    expect(reasonOf(story({ problems: ["p"], needs_human: ["n"] }))).toBe("p");
    expect(reasonOf(story({ needs_human: ["n"] }))).toBe("n");
    expect(reasonOf(story({}))).toBeNull();
  });
});

describe("needsYouOrder", () => {
  it("puts stories a person can act on before blocked ones, newest first in each", () => {
    const old = story({ id: "old", created: "2026-11-27T08:00:00Z" });
    const fresh = story({ id: "fresh", created: "2026-11-27T10:00:00Z" });
    const blocked = story({ id: "blocked", outcome: "block", created: "2026-11-27T11:00:00Z" });
    expect(needsYouOrder([old, blocked, fresh]).map((s) => s.id)).toEqual([
      "fresh",
      "old",
      "blocked",
    ]);
  });
});

describe("dailyCount", () => {
  const stories = [
    story({ id: "a", status: "published" }),
    story({ id: "b", status: "approved" }),
    story({ id: "c", status: "queued" }),
    story({ id: "d", status: "queued", outcome: "block" }),
    story({ id: "e", status: "rejected" }),
    story({ id: "f", status: "published", created: "2026-11-26T23:00:00Z" }),
    story({ id: "g", status: "queued", beat: "transit" }),
  ];

  it("counts today's (UTC) stories by state against every beat's cap", () => {
    expect(dailyCount(stories, [beat("city-hall", 4), beat("transit", 6)], NOW)).toEqual({
      published: 1,
      approved: 1,
      waiting: 2,
      blocked: 1,
      cap: 10,
    });
  });

  it("narrows to one beat and its own cap", () => {
    expect(dailyCount(stories, [beat("city-hall", 4), beat("transit", 6)], NOW, "transit")).toEqual(
      { published: 0, approved: 0, waiting: 1, blocked: 0, cap: 6 },
    );
  });
});

describe("statusOf", () => {
  it("names each state in a word, with the status tone for its dot", () => {
    expect(statusOf(story({ outcome: "block" }))).toEqual({ word: "Blocked", tone: "blocked" });
    expect(statusOf(story({}))).toEqual({ word: "Checks passed", tone: "verified" });
    expect(statusOf(story({ needs_human: ["n"] }))).toEqual({
      word: "Needs review",
      tone: "review",
    });
    expect(statusOf(story({ status: "approved" }))).toEqual({
      word: "Approved · not yet published",
      tone: "active",
    });
    expect(statusOf(story({ status: "published" }))).toEqual({
      word: "Published",
      tone: "verified",
    });
    expect(statusOf(story({ status: "rejected" }))).toEqual({ word: "Rejected", tone: null });
  });
});

describe("stories waiting to be written (ADR 0044, 0045)", () => {
  const waiting = story({
    status: "ready_to_write",
    outcome: null,
    claims: { pass: 0, needs_review: 0, fail: 0 },
  });

  it("say so, and say when they're being written", () => {
    expect(statusOf(waiting)).toEqual({ word: "Ready to write", tone: "review" });
    expect(statusOf({ ...waiting, writing: true })).toEqual({ word: "Writing", tone: "active" });
    expect(canApproveHere(waiting)).toBe(false);
  });

  it("are stale after a day", () => {
    expect(isStale({ ...waiting, created: "2026-11-27T12:00:00Z" }, NOW)).toBe(false);
    expect(isStale({ ...waiting, created: "2026-11-26T12:00:00Z" }, NOW)).toBe(true);
    expect(isStale(story({ created: "2026-11-20T12:00:00Z" }), NOW)).toBe(false);
  });

  it("put breaking news first in Needs you", () => {
    const queued = story({ id: "q", created: "2026-11-27T19:00:00Z" });
    const breaking = { ...waiting, id: "b", type: "breaking", created: "2026-11-27T10:00:00Z" };
    const other = { ...waiting, id: "o", type: "preview", created: "2026-11-27T11:00:00Z" };
    expect(needsYouOrder([other, queued, breaking]).map((s) => s.id)).toEqual(["b", "q", "o"]);
  });

  it("count toward the day's cap", () => {
    expect(dailyCount([waiting], [beat("city-hall", 6)], NOW).waiting).toBe(1);
  });
});

describe("a person's own story (ADR 0046)", () => {
  it("says it's theirs and not fact-checked, and is approved from its page", () => {
    const yours = story({
      author: "human",
      outcome: null,
      claims: { pass: 0, needs_review: 2, fail: 0 },
    });
    expect(statusOf(yours)).toEqual({ word: "Yours · not fact-checked", tone: "review" });
    expect(canApproveHere(yours)).toBe(false);
  });
});
