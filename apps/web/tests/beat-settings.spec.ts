import { expect, type Page, test } from "@playwright/test";
import type { BeatSettingsPage, Voice } from "../src/lib/api-types";
import { API, mockApi, shoot } from "./mock-api";

/** A beat's settings page (ADR 0067): the step-1 form on a beat that exists, saved whole. */

const VOICES: Voice[] = [
  {
    slug: "wire",
    name: "Wire",
    summary: "Plain, fast, third person.",
    example: "The council voted 7-2 to delay the transit budget, the clerk said.",
    point_of_view: "third",
    opinion: "none",
    version: "aaaaaaaaaaaa",
  },
  {
    slug: "columnist",
    name: "Columnist",
    summary: "First person, with a view.",
    example: "I sat through four hours of the budget hearing so you didn't have to.",
    point_of_view: "first",
    opinion: "opinion",
    version: "bbbbbbbbbbbb",
  },
];

const PAGE: BeatSettingsPage = {
  beat: "city-hall",
  name: "City Hall",
  settings: {
    audience: "Residents who follow the council",
    editorial_line: "",
    single_source_briefs: false,
    auto_write: true,
    humanize: true,
    research_depth: "standard",
    schedule: "0 */3 * * *",
    max_stories_per_day: 6,
    fast_lane: true,
    fast_lane_minutes: 15,
    timezone: "UTC",
    approval: "queue",
    breaking_approval: "queue",
    publish: ["site_markdown", "x_thread"],
  },
  voice: { kind: "own", preset: null },
  kept: [],
  updated: "2026-12-01T12:00:00.123456+00:00",
};

async function mockBeatSettings(
  page: Page,
  options: { start?: BeatSettingsPage; stale?: boolean; refuse?: string; fail?: boolean } = {},
) {
  await mockApi(page, []);
  await page.route(`${API}/voices`, (route) => route.fulfill({ json: VOICES }));
  const sent: unknown[] = [];
  let current = options.start ?? PAGE;
  await page.route(`${API}/beats/*/settings`, async (route) => {
    const request = route.request();
    if (options.fail) return route.fulfill({ status: 500, json: { detail: "boom" } });
    if (request.method() !== "POST") return route.fulfill({ json: current });
    const body = request.postDataJSON() as { settings: BeatSettingsPage["settings"] };
    sent.push(body);
    if (options.stale) {
      return route.fulfill({
        status: 409,
        json: { detail: "city-hall: changed since it was read" },
      });
    }
    if (options.refuse) return route.fulfill({ status: 422, json: { detail: options.refuse } });
    const voice = body.settings.voice
      ? { kind: "preset" as const, preset: body.settings.voice }
      : current.voice;
    current = {
      ...current,
      settings: body.settings,
      voice,
      updated: "2026-12-01T13:00:00+00:00",
    };
    return route.fulfill({ json: current });
  });
  return sent;
}

test("beat settings: opened from the beat's row, every setting as the beat has it", async ({
  page,
}) => {
  await mockBeatSettings(page);
  await page.goto("/");
  await page.getByRole("link", { name: "City Hall settings" }).click();
  await expect(page).toHaveURL(/\/beats\/settings\?beat=city-hall$/);
  await expect(page.getByRole("heading", { level: 1, name: "City Hall" })).toBeVisible();
  for (const label of ["Voice", "Angle", "Writing", "Research", "Cadence", "Publishing"]) {
    await expect(page.getByRole("heading", { level: 2, name: label })).toBeVisible();
  }
  // The voice it has, kept unless a preset is chosen; no samples on this page.
  await expect(page.getByLabel("Keep the beat's own voice")).toBeChecked();
  await expect(page.getByLabel("Your own writing")).toHaveCount(0);
  await expect(page.getByLabel("Who it's for")).toHaveValue("Residents who follow the council");
  await expect(page.getByLabel("Every 3 hours")).toBeChecked();
  await expect(page.getByLabel("An X thread")).toBeChecked();
  await expect(page.getByRole("button", { name: "Save" })).toBeDisabled();
  await shoot(page, "beat-settings");
});

test("beat settings: Save sends the whole set, with what a change leaves meaningless dropped", async ({
  page,
}) => {
  const sent = await mockBeatSettings(page);
  await page.goto("/beats/settings?beat=city-hall");
  await page.getByLabel("Deep: look from several sides first").check();
  await page.getByLabel("The sides our line cares about first").check();
  await page.getByLabel("Fast lane for breaking news").uncheck();
  await page.getByLabel("Wire", { exact: true }).check();
  await page.getByRole("button", { name: "Save" }).click();
  await expect(
    page.getByText("Saved. A running sweep uses them from its next start."),
  ).toBeVisible();
  expect(sent).toHaveLength(1);
  const body = sent[0] as { settings: Record<string, unknown>; updated: string };
  expect(body.updated).toBe(PAGE.updated); // the version it was made on
  expect(body.settings).toMatchObject({
    voice: "wire",
    research_depth: "deep",
    research_perspectives: "lean_to_line",
    fast_lane: false,
    audience: "Residents who follow the council",
  });
  expect(body.settings).not.toHaveProperty("fast_lane_minutes");
  // Saved: nothing left to save, and the preset now reads as chosen.
  await expect(page.getByRole("button", { name: "Save" })).toBeDisabled();
  await expect(page.getByLabel("Wire", { exact: true })).toBeChecked();
});

test("beat settings: someone else's save since is said plainly, with a reload", async ({
  page,
}) => {
  await mockBeatSettings(page, { stale: true });
  await page.goto("/beats/settings?beat=city-hall");
  await page.getByLabel("Write stories on their own").uncheck();
  await page.getByRole("button", { name: "Save" }).click();
  await expect(page.getByText("Someone saved this beat since you opened it.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Reload" })).toBeVisible();
  await shoot(page, "beat-settings-stale");
  // A reload that fails says so, with a retry, rather than leave the page as it was.
  await page.route(`${API}/beats/*/settings`, (route) =>
    route.fulfill({ status: 500, json: { detail: "the desk API fell over" } }),
  );
  await page.getByRole("button", { name: "Reload" }).click();
  await expect(page.getByText("the desk API fell over")).toBeVisible();
  await expect(page.getByRole("button", { name: "Try again" })).toBeVisible();
});

test("beat settings: a refused change shows the problem and Undo puts the beat back", async ({
  page,
}) => {
  await mockBeatSettings(page, { refuse: "timezone: no time zone 'Mars/Olympus'" });
  await page.goto("/beats/settings?beat=city-hall");
  await page.getByLabel("Time zone").fill("Mars/Olympus");
  await page.getByRole("button", { name: "Save" }).click();
  await expect(page.getByText("timezone: no time zone 'Mars/Olympus'")).toBeVisible();
  await page.getByRole("button", { name: "Undo changes" }).click();
  await expect(page.getByLabel("Time zone")).toHaveValue("UTC");
  await expect(page.getByRole("button", { name: "Save" })).toBeDisabled();
});

test("beat settings: what the beat holds by hand is kept, never shown as a default", async ({
  page,
}) => {
  const start: BeatSettingsPage = {
    ...PAGE,
    settings: { ...PAGE.settings, editorial_line: undefined, schedule: "15 6 * * 1-5" },
    voice: { kind: "edited", preset: "columnist" },
    kept: ["editorial_line"],
  };
  await mockBeatSettings(page, { start });
  await page.goto("/beats/settings?beat=city-hall");
  await expect(page.getByLabel("Keep Columnist, as edited")).toBeChecked();
  await expect(page.getByText("Kept as written")).toBeVisible();
  await expect(page.getByLabel("Editorial line")).toHaveCount(0);
  const own = page.getByLabel("As set: 15 6 * * 1-5"); // a cron of its own
  await expect(own).toBeChecked();
  await page.getByLabel("Every hour").check();
  await own.check(); // still offered after picking another
  await expect(own).toBeChecked();
  await shoot(page, "beat-settings-kept");
});

test("beat settings: channels the page doesn't offer are kept, never shown as the site", async ({
  page,
}) => {
  const start: BeatSettingsPage = {
    ...PAGE,
    settings: { ...PAGE.settings, publish: undefined },
    kept: ["publish"],
  };
  await mockBeatSettings(page, { start });
  await page.goto("/beats/settings?beat=city-hall");
  await expect(page.getByLabel("The site")).toHaveCount(0);
  await expect(page.getByText("Kept as written")).toBeVisible();
});

test("beat settings: an audience the beat had can be changed, not emptied", async ({ page }) => {
  await mockBeatSettings(page);
  await page.goto("/beats/settings?beat=city-hall");
  await page.getByLabel("Who it's for").fill("");
  await expect(page.getByText("a beat's audience can be changed, not removed")).toBeVisible();
  await expect(page.getByRole("button", { name: "Save" })).toBeDisabled();
});

test("beat settings: loading, then an error with a retry", async ({ page }) => {
  await mockBeatSettings(page, { fail: true });
  await page.goto("/beats/settings?beat=city-hall");
  await expect(page.getByText("Something went wrong")).toBeVisible();
  await expect(page.getByRole("button", { name: "Try again" })).toBeVisible();
  await shoot(page, "beat-settings-error");
});
