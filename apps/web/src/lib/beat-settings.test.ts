import { describe, expect, it } from "vitest";
import {
  CUSTOM,
  changed,
  editable,
  editProblem,
  KEPT,
  quietProblem,
  type StepSettings,
  samplesProblem,
  shown,
  toSend,
} from "./beat-settings";

describe("step-1 settings (ADR 0052)", () => {
  it("shows the default until the owner changes it", () => {
    expect(shown({}, "auto_write")).toBe(true);
    expect(shown({ auto_write: false }, "auto_write")).toBe(false);
    expect(shown({}, "publish")).toEqual(["site_markdown"]);
  });

  it("sends only what the owner set", () => {
    expect(toSend({})).toBeNull();
    expect(toSend({ audience: "  ", voice: "" })).toBeNull(); // nothing really chosen
    expect(toSend({ audience: " New fans ", auto_write: false })).toEqual({
      audience: "New fans",
      auto_write: false,
    });
  });

  it("sends neutral when the owner clears the line", () => {
    expect(toSend({ editorial_line: "   " })).toEqual({ editorial_line: "" });
  });

  it("sends a custom voice's samples, never the marker, and drops samples left behind", () => {
    const pasted = { voice: CUSTOM, voice_samples: [" One. ", "", "Two."] };
    expect(toSend(pasted)).toEqual({ voice_samples: ["One.", "Two."] });
    expect(toSend({ voice: "wire", voice_samples: ["One.", "Two."] })).toEqual({ voice: "wire" });
  });

  it("says why pasted samples can't start a beat yet", () => {
    const long = "word ".repeat(40);
    expect(samplesProblem({ voice: "wire" })).toBeNull();
    expect(samplesProblem({ voice: CUSTOM, voice_samples: [long, " "] })).toMatch(/at least 2/);
    expect(samplesProblem({ voice: CUSTOM, voice_samples: ["Short.", "Tiny."] })).toMatch(/60/);
    expect(samplesProblem({ voice: CUSTOM, voice_samples: [long, "word ".repeat(900)] })).toMatch(
      /800/,
    );
    expect(samplesProblem({ voice: CUSTOM, voice_samples: [long, long] })).toBeNull();
  });

  it("sends the research sides only at Deep (ADR 0063)", () => {
    expect(toSend({ research_depth: "deep", research_perspectives: "lean_to_line" })).toEqual({
      research_depth: "deep",
      research_perspectives: "lean_to_line",
    });
    expect(toSend({ research_depth: "quick", research_perspectives: "lean_to_line" })).toEqual({
      research_depth: "quick",
    });
  });

  it("sends breaking stories' approval only when clean stories publish alone (ADR 0064)", () => {
    expect(toSend({ approval: "auto_after_checks", breaking_approval: "follow_beat" })).toEqual({
      approval: "auto_after_checks",
      breaking_approval: "follow_beat",
    });
    expect(toSend({ approval: "queue", breaking_approval: "follow_beat" })).toEqual({
      approval: "queue",
    });
  });

  it("sends the cadence the owner set, the interval only with the fast lane (ADR 0066)", () => {
    expect(
      toSend({
        fast_lane: true,
        fast_lane_minutes: 5,
        timezone: " Europe/London ",
        quiet_hours: { start: "23:00", end: "07:00" },
      }),
    ).toEqual({
      fast_lane: true,
      fast_lane_minutes: 5,
      timezone: "Europe/London",
      quiet_hours: { start: "23:00", end: "07:00" },
    });
    expect(toSend({ fast_lane_minutes: 5, timezone: "  " })).toBeNull();
  });

  it("says why quiet hours can't start a beat yet", () => {
    expect(quietProblem({})).toBeNull();
    expect(quietProblem({ quiet_hours: { start: "23:00", end: "" } })).toMatch(/start and an end/);
    expect(quietProblem({ quiet_hours: { start: "07:00", end: "07:00" } })).toMatch(/same time/);
    expect(quietProblem({ quiet_hours: { start: "23:00", end: "07:00" } })).toBeNull();
  });
});

describe("editing a beat's settings (ADR 0067)", () => {
  const read: StepSettings = {
    voice: "wire",
    audience: "Residents",
    editorial_line: "",
    auto_write: true,
    research_depth: "deep",
    research_perspectives: "lean_to_line",
    fast_lane: true,
    fast_lane_minutes: 15,
    approval: "auto_after_checks",
    breaking_approval: "follow_beat",
    publish: ["site_markdown"],
  };

  it("sees no change in the settings as read, whatever order they come back in", () => {
    const reordered = Object.fromEntries(Object.entries(read).reverse()) as StepSettings;
    expect(changed(read, reordered)).toBe(false);
    expect(changed(read, { ...read, auto_write: false })).toBe(true);
  });

  it("sends what a change leaves meaningless as unset, so its default comes back", () => {
    const sent = toSend({
      ...read,
      research_depth: "standard",
      fast_lane: false,
      approval: "queue",
    });
    expect(sent?.research_perspectives).toBeUndefined();
    expect(sent?.fast_lane_minutes).toBeUndefined();
    expect(sent?.breaking_approval).toBeUndefined();
  });

  it("keeps the beat's own voice when no preset is chosen", () => {
    const own = editable({ ...read, voice: undefined });
    expect(own.voice).toBe("");
    expect(toSend(own)?.voice).toBeUndefined(); // unset: the voice it has stays
  });

  it("refuses to empty an audience the beat had, rather than silently keep it", () => {
    expect(editProblem(read, { ...read, audience: "  " })).toMatch(/can be changed, not removed/);
    expect(editProblem({ ...read, audience: undefined }, { ...read, audience: "" })).toBeNull();
    expect(editProblem(read, { ...read, quiet_hours: { start: "07:00", end: "07:00" } })).toMatch(
      /same time/,
    );
  });

  it("names the settings kept as written in the page's words", () => {
    expect(KEPT.max_stories_per_day).toBe("Stories a day");
  });
});
