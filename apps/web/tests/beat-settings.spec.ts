import { expect, type Page, test } from "@playwright/test";
import type { BeatDetailsPage, BeatSettingsPage, Voice } from "../src/lib/api-types";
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

const DETAILS: BeatDetailsPage = {
  beat: "city-hall",
  name: "City Hall",
  description: "The council, the mayor and the budget.",
  news: "# What counts as news on this beat\n\n## Scope\n- Council votes and the budget\n",
  sources: {
    x_watchlist: [{ handle: "@cityclerk", trust: "high" }],
    rss: [{ url: "https://news.example.com/feed", trust: "medium", full_text: true }],
    search_seeds: ["city council vote"],
  },
  entities: [
    { id: "person/maria-alvarez", name: "Maria Alvarez", aliases: ["Alvarez"], data_key: 3 },
  ],
  budget: { x_reads_per_day: 1500, llm_usd_per_day: 5, searches_per_day: 20 },
  updated: PAGE.updated,
  news_changed: false,
};

/** The beat's two parts on one row, as the API serves them: one version, which every save must
 * send back (409 otherwise) and every save moves on. */
async function mockBeatSettings(
  page: Page,
  options: { start?: BeatSettingsPage; stale?: boolean; refuse?: string; fail?: boolean } = {},
) {
  await mockApi(page, []);
  await page.route(`${API}/voices`, (route) => route.fulfill({ json: VOICES }));
  const sent: { path: string; body: Record<string, unknown> }[] = [];
  let version = (options.start ?? PAGE).updated;
  let saves = 0;
  let settings = options.start ?? PAGE;
  let details = { ...DETAILS, updated: version };
  await page.route(`${API}/beats/*/*`, async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (path.endsWith("/connections")) return route.fulfill({ json: [] }); // Data: none
    const part = path.endsWith("/details") ? "details" : "settings";
    if (options.fail) return route.fulfill({ status: 500, json: { detail: "boom" } });
    if (request.method() !== "POST") {
      return route.fulfill({
        json:
          part === "details"
            ? { ...details, updated: version, news_changed: false }
            : { ...settings, updated: version },
      });
    }
    const body = request.postDataJSON() as Record<string, unknown>;
    sent.push({ path, body });
    if (options.stale || body.updated !== version) {
      return route.fulfill({
        status: 409,
        json: { detail: "city-hall: changed since it was read" },
      });
    }
    if (options.refuse) return route.fulfill({ status: 422, json: { detail: options.refuse } });
    saves += 1;
    version = `2026-12-01T13:0${saves}:00+00:00`;
    if (part === "settings") {
      const chosen = body.settings as BeatSettingsPage["settings"];
      const voice = chosen.voice
        ? { kind: "preset" as const, preset: chosen.voice }
        : settings.voice;
      settings = { ...settings, settings: chosen, voice, updated: version };
      return route.fulfill({ json: settings });
    }
    const { updated: _sent, ...rest } = body;
    const newsChanged = rest.news !== details.news;
    details = { ...details, ...(rest as Partial<BeatDetailsPage>), updated: version };
    return route.fulfill({ json: { ...details, news_changed: newsChanged } });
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
  await expect(page.getByRole("button", { name: "Save settings" })).toBeDisabled();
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
  await page.getByRole("button", { name: "Save settings" }).click();
  await expect(
    page.getByText("Settings saved. A running sweep uses them from its next start."),
  ).toBeVisible();
  expect(sent).toHaveLength(1);
  const body = sent[0]?.body as { settings: Record<string, unknown>; updated: string };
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
  await expect(page.getByRole("button", { name: "Save settings" })).toBeDisabled();
  await expect(page.getByLabel("Wire", { exact: true })).toBeChecked();
});

test("beat settings: someone else's save since is said plainly, with a reload", async ({
  page,
}) => {
  await mockBeatSettings(page, { stale: true });
  await page.goto("/beats/settings?beat=city-hall");
  await page.getByLabel("Write stories on their own").uncheck();
  await page.getByRole("button", { name: "Save settings" }).click();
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
  await page.getByRole("button", { name: "Save settings" }).click();
  await expect(page.getByText("timezone: no time zone 'Mars/Olympus'")).toBeVisible();
  await page.getByRole("button", { name: "Undo changes to the settings" }).click();
  await expect(page.getByLabel("Time zone")).toHaveValue("UTC");
  await expect(page.getByRole("button", { name: "Save settings" })).toBeDisabled();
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
  await expect(page.getByRole("button", { name: "Save settings" })).toBeDisabled();
});

test("beat settings: loading, then an error with a retry", async ({ page }) => {
  await mockBeatSettings(page, { fail: true });
  await page.goto("/beats/settings?beat=city-hall");
  await expect(page.getByText("Something went wrong")).toBeVisible();
  await expect(page.getByRole("button", { name: "Try again" })).toBeVisible();
  await shoot(page, "beat-settings-error");
});

test("beat settings: the rest of the beat is shown and saved whole", async ({ page }) => {
  const sent = await mockBeatSettings(page);
  await page.goto("/beats/settings?beat=city-hall");
  for (const label of ["The beat", "Sources", "Who and what it covers", "Budgets"]) {
    await expect(page.getByRole("heading", { level: 2, name: label })).toBeVisible();
  }
  await expect(page.getByLabel("Beat name")).toHaveValue("City Hall");
  await expect(page.getByLabel("Account to watch")).toHaveValue("@cityclerk");
  await expect(
    page.getByRole("radiogroup", { name: "Trust in @cityclerk" }).getByLabel("High"),
  ).toBeChecked();
  const save = page.getByRole("button", { name: "Save the beat" });
  await expect(save).toBeDisabled();
  // A new account, a new person, a new rule about news.
  await page.getByRole("button", { name: "Add an account" }).click();
  await page.getByLabel("Account to watch").last().fill("@newclerk");
  await page.getByRole("button", { name: "Add one" }).click();
  await page.getByLabel("Name", { exact: true }).last().fill("Pat Newclerk");
  await expect(page.getByLabel("Id (kind/name)").last()).toHaveValue("person/pat-newclerk");
  await page.getByLabel("Also called").last().fill("Newclerk, Clerk Newclerk");
  await page.getByLabel("What counts as news").fill(`${DETAILS.news}- A resignation is news.\n`);
  await save.click();
  await expect(page.getByText("The beat saved.")).toBeVisible();
  await expect(page.getByText("What counts as news changed.")).toBeVisible();
  const body = sent[0]?.body as unknown as BeatDetailsPage;
  expect(sent[0]?.path).toBe("/api/beats/city-hall/details");
  expect(body.updated).toBe(PAGE.updated);
  expect(body.sources.x_watchlist?.at(-1)).toEqual({ handle: "@newclerk", trust: "medium" });
  expect(body.entities.at(-1)).toEqual({
    id: "person/pat-newclerk",
    name: "Pat Newclerk",
    aliases: ["Newclerk", "Clerk Newclerk"],
  });
  expect(body.entities[0]?.data_key).toBe(3); // travels with it, unseen
  await shoot(page, "beat-settings-details");
});

test("beat settings: one form's save doesn't make the other's look stale", async ({ page }) => {
  const sent = await mockBeatSettings(page);
  await page.goto("/beats/settings?beat=city-hall");
  await page.getByLabel("Write stories on their own").uncheck();
  await page.getByRole("button", { name: "Save settings" }).click();
  await expect(page.getByText("Settings saved.")).toBeVisible();
  await page.getByLabel("Description").fill("The council and the mayor.");
  await page.getByRole("button", { name: "Save the beat" }).click();
  await expect(page.getByText("The beat saved.")).toBeVisible();
  expect(sent.map((s) => s.body.updated)).toEqual([PAGE.updated, "2026-12-01T13:01:00+00:00"]);
});

test("beat settings: the details say what the pack would refuse before saving", async ({
  page,
}) => {
  await mockBeatSettings(page);
  await page.goto("/beats/settings?beat=city-hall");
  await page.getByLabel("Account to watch").fill("cityclerk");
  await expect(page.getByText("cityclerk isn't an X handle")).toBeVisible();
  await expect(page.getByRole("button", { name: "Save the beat" })).toBeDisabled();
  await page.getByRole("button", { name: "Undo changes to the beat" }).click();
  await expect(page.getByLabel("Account to watch")).toHaveValue("@cityclerk");
});

test("beat settings: renaming an entity the beat has keeps its id", async ({ page }) => {
  const sent = await mockBeatSettings(page);
  await page.goto("/beats/settings?beat=city-hall");
  const maria = page.getByRole("group", { name: "Maria Alvarez" });
  await maria.getByLabel("Name", { exact: true }).fill("Maria Alvarez-Ruiz");
  await expect(page.getByLabel("Id (kind/name)").first()).toHaveValue("person/maria-alvarez");
  await page.getByRole("button", { name: "Save the beat" }).click();
  await expect(page.getByText("The beat saved.")).toBeVisible();
  const body = sent[0]?.body as unknown as BeatDetailsPage;
  expect(body.entities[0]).toMatchObject({
    id: "person/maria-alvarez",
    name: "Maria Alvarez-Ruiz",
  });
});

test("beat settings: budgets show what's saved after Undo, and a bad amount holds Save", async ({
  page,
}) => {
  await mockBeatSettings(page);
  await page.goto("/beats/settings?beat=city-hall");
  const reads = page.getByLabel("X reads a day");
  await reads.fill("2000");
  await page.getByRole("button", { name: "Undo changes to the beat" }).click();
  await expect(reads).toHaveValue("1500");
  await reads.fill("-5");
  await expect(page.getByText("Budgets are whole numbers")).toBeVisible();
  await expect(page.getByRole("button", { name: "Save the beat" })).toBeDisabled();
  await reads.fill("1500");
  await page.getByLabel("Model dollars a day").fill("1.25"); // any amount of dollars
  await expect(page.getByRole("button", { name: "Save the beat" })).toBeEnabled();
});

test("beat settings: the Data section says what the beat reads", async ({ page }) => {
  await mockBeatSettings(page);
  await page.route(`${API}/beats/city-hall/connections`, (route) =>
    route.fulfill({
      json: [{ beat: "city-hall", connection: "hall", tables: ["votes"], usable: ["votes"] }],
    }),
  );
  await page.goto("/beats/settings?beat=city-hall");
  const data = page.getByRole("region", { name: "Data" });
  await expect(data.getByRole("link", { name: "hall" })).toHaveAttribute(
    "href",
    "/settings/connection?name=hall",
  );
  await expect(data.getByText("Chose votes · reads votes")).toBeVisible();
  await data.scrollIntoViewIfNeeded();
  await shoot(page, "beat-settings-data");
});
