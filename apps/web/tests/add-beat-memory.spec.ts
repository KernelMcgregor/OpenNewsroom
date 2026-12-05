import { expect, type Page, test } from "@playwright/test";
import type {
  ConnectionDetail,
  CoverageImported,
  DatabaseConnection,
  DictionaryPage,
} from "../src/lib/api-types";
import type { Probe } from "../src/lib/probe-types";
import { API, mockApi, shoot } from "./mock-api";

/** Add a beat, once it exists (docs/memory.md Part 5; ADRs 0069, 0078): connect its data and
 * load its past coverage, both optional. */

const READY: Probe = {
  id: "pr_1",
  name: "Hill Club Racing",
  description: "Our cycling club's racing.",
  status: "confirmed",
  asked: 2,
  max_questions: 8,
  answered: [],
  question: null,
  slots: [],
  settings: [],
  publishes_alone: false,
  examples: [],
  beat: "hill-club-racing",
  problems: [],
};

const RESULTS: DatabaseConnection = {
  settings: { name: "results", kind: "sqlite", path: "/data/results.db" },
  where: "/data/results.db",
  secret_saved: false,
  beats: [],
};

function detail(beats: ConnectionDetail["beats"] = []): ConnectionDetail {
  const table = (name: string, state: "usable" | "pending") => ({
    name,
    kind: "table" as const,
    state,
    columns: [],
    foreign_keys: [],
  });
  return {
    connection: { ...RESULTS, beats: beats.map((b) => b.beat) },
    sampling: true,
    tables: [table("races", "usable"), table("riders", "usable"), table("payments", "pending")],
    broken_joins: [],
    notes: [],
    beats,
  };
}

const REVIEW: DictionaryPage = {
  dictionary: { connection: "results", version: 3, tables: [] },
  review: ["races.course", "riders.cat", "races"],
};

async function mockReady(
  page: Page,
  opts: { connections?: DatabaseConnection[]; importFails?: boolean } = {},
) {
  await mockApi(page, []);
  const sent: { path: string; body: unknown }[] = [];
  await page.route(`${API}/probes/**`, (route) => route.fulfill({ json: READY }));
  await page.route(`${API}/connections**`, async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (request.method() === "POST") sent.push({ path, body: request.postDataJSON() });
    if (path === "/api/connections") return route.fulfill({ json: opts.connections ?? [RESULTS] });
    if (path.endsWith("/detail")) return route.fulfill({ json: detail() });
    if (path.endsWith("/dictionary")) return route.fulfill({ json: REVIEW });
    if (path.endsWith("/attach")) {
      const body = request.postDataJSON() as { beat: string; tables?: string[] };
      return route.fulfill({
        json: detail([
          {
            beat: body.beat,
            connection: "results",
            tables: body.tables ?? null,
            usable: body.tables ?? ["races", "riders"],
            notes: body.tables ? [] : ["payments waits for review before it is used"],
          },
        ]),
      });
    }
    return route.fulfill({ status: 404, json: { detail: "no route" } });
  });
  await page.route(`${API}/beats/*/memory/import`, async (route) => {
    const request = route.request();
    sent.push({ path: new URL(request.url()).pathname, body: request.postDataJSON() });
    if (opts.importFails) {
      return route.fulfill({
        status: 400,
        json: { detail: "can't import ~/nope: no feed or folder at ~/nope" },
      });
    }
    const done: CoverageImported = {
      imported: 42,
      problems: ["skipped an item without a web link: 'javascript:void(0)'"],
    };
    return route.fulfill({ json: done });
  });
  return sent;
}

test("a new beat connects its data and loads its past coverage", async ({ page }) => {
  const sent = await mockReady(page);
  await page.goto("/beats/new?probe=pr_1");
  await expect(page.getByRole("heading", { name: "Ready" })).toBeVisible();
  await expect(page.getByRole("heading", { name: /Connect your data/ })).toBeVisible();
  await expect(page.getByRole("heading", { name: /Load past coverage/ })).toBeVisible();
  await shoot(page, "add-beat-after");
  // Connect: pick the database, then only some of its usable tables
  await page.getByRole("radio", { name: /results/ }).click();
  await page.getByRole("radio", { name: "Only some tables" }).click();
  await expect(page.getByRole("checkbox", { name: "payments" })).toHaveCount(0); // not usable
  const attach = page.getByRole("button", { name: "Attach results" });
  await expect(attach).toBeDisabled(); // nothing chosen yet
  await page.getByRole("checkbox", { name: "races" }).click();
  await shoot(page, "add-beat-connect");
  await attach.click();
  await expect(page.getByText("Attached results")).toBeVisible();
  await expect(page.getByText("Reads races")).toBeVisible();
  // Only what this beat reads waits for its review: races and races.course, never riders.cat
  const review = page.getByRole("link", { name: "Review 2 meanings" });
  await expect(review).toHaveAttribute("href", "/settings/connection?name=results");
  // Past coverage from a feed
  await page.getByLabel("Feed URL or folder").fill("https://hillclub.example/feed.xml");
  await page.getByRole("button", { name: "Import" }).click();
  await expect(page.getByText("Imported 42 stories")).toBeVisible();
  await expect(page.getByText(/skipped an item without a web link/)).toBeVisible();
  await shoot(page, "add-beat-done");
  expect(sent).toEqual([
    {
      path: "/api/connections/results/attach",
      body: { beat: "hill-club-racing", tables: ["races"] },
    },
    {
      path: "/api/beats/hill-club-racing/memory/import",
      body: { source: "https://hillclub.example/feed.xml" },
    },
  ]);
  // Both are optional: the beat opens either way
  await expect(page.getByRole("link", { name: "Open Hill Club Racing" })).toHaveAttribute(
    "href",
    "/?beat=hill-club-racing",
  );
});

test("everything usable is attached with a note on what waits", async ({ page }) => {
  const sent = await mockReady(page);
  await page.goto("/beats/new?probe=pr_1");
  await page.getByRole("radio", { name: /results/ }).click();
  await page.getByRole("button", { name: "Attach results" }).click();
  await expect(page.getByText("Reads races, riders")).toBeVisible();
  await expect(page.getByText("Payments waits for review before it is used.")).toBeVisible();
  await expect(page.getByRole("link", { name: "Review 3 meanings" })).toBeVisible();
  expect(sent[0]?.body).toEqual({ beat: "hill-club-racing" });
});

test("with no databases, connecting points to Settings", async ({ page }) => {
  await mockReady(page, { connections: [] });
  await page.goto("/beats/new?probe=pr_1");
  await expect(page.getByText("No databases connected yet.")).toBeVisible();
  await expect(
    page.getByRole("main").getByRole("link", { name: "Settings", exact: true }),
  ).toHaveAttribute("href", "/settings");
  await shoot(page, "add-beat-no-data");
});

test("an import that fails says why and keeps the step", async ({ page }) => {
  await mockReady(page, { importFails: true });
  await page.goto("/beats/new?probe=pr_1");
  const importButton = page.getByRole("button", { name: "Import" });
  await expect(importButton).toBeDisabled(); // nothing to import yet
  await page.getByLabel("Feed URL or folder").fill("~/nope");
  await importButton.click();
  await expect(page.getByText("Couldn't import it")).toBeVisible();
  await expect(page.getByText(/no feed or folder at ~\/nope/)).toBeVisible();
  await expect(page.getByLabel("Feed URL or folder")).toHaveValue("~/nope");
  await shoot(page, "add-beat-import-failed");
});

test("connections that can't be read say so with a retry", async ({ page }) => {
  await mockReady(page);
  await page.route(`${API}/connections`, (route) =>
    route.fulfill({ status: 500, json: { detail: "the home database is locked" } }),
  );
  await page.goto("/beats/new?probe=pr_1");
  await expect(page.getByText("the home database is locked")).toBeVisible();
  await expect(page.getByRole("button", { name: /try again/i })).toBeVisible();
});

test("the after-steps fit a phone", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await mockReady(page);
  await page.goto("/beats/new?probe=pr_1");
  await expect(page.getByRole("heading", { name: /Load past coverage/ })).toBeVisible();
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth > document.documentElement.clientWidth,
  );
  expect(overflow).toBe(false);
  await shoot(page, "add-beat-phone");
});

test("picking a database by keyboard keeps focus while it loads", async ({ page }) => {
  await mockReady(page);
  await page.goto("/beats/new?probe=pr_1");
  const results = page.getByRole("radio", { name: /results/ });
  await results.focus();
  await page.keyboard.press("Space");
  await expect(page.getByRole("radio", { name: "Only some tables" })).toBeVisible();
  await expect(results).toBeFocused();
});

test("a database whose detail can't be read can be picked again", async ({ page }) => {
  await mockReady(page);
  let reads = 0;
  await page.route(`${API}/connections/results/detail`, (route) => {
    reads += 1;
    return reads === 1
      ? route.fulfill({ status: 500, json: { detail: "the file is locked" } })
      : route.fallback();
  });
  await page.goto("/beats/new?probe=pr_1");
  await page.getByRole("radio", { name: /results/ }).click();
  await expect(page.getByText("the file is locked")).toBeVisible();
  await page.getByRole("radio", { name: /results/ }).click();
  await expect(page.getByRole("button", { name: "Attach results" })).toBeVisible();
  expect(reads).toBe(2);
});

test("an attach whose access can't be read points to the connection's page", async ({ page }) => {
  await mockReady(page);
  await page.route(`${API}/connections/results/attach`, (route) =>
    route.fulfill({ json: detail() }),
  );
  await page.goto("/beats/new?probe=pr_1");
  await page.getByRole("radio", { name: /results/ }).click();
  await page.getByRole("button", { name: "Attach results" }).click();
  await expect(page.getByText("Attached results")).toBeVisible();
  await expect(page.getByRole("link", { name: "its page" })).toHaveAttribute(
    "href",
    "/settings/connection?name=results",
  );
  await expect(page.getByText(/Error:/)).toHaveCount(0);
});

test("a review count that can't be read still links to the meanings", async ({ page }) => {
  await mockReady(page);
  await page.route(`${API}/connections/results/dictionary`, (route) =>
    route.fulfill({ status: 500, json: { detail: "locked" } }),
  );
  await page.goto("/beats/new?probe=pr_1");
  await page.getByRole("radio", { name: /results/ }).click();
  await page.getByRole("button", { name: "Attach results" }).click();
  await expect(page.getByRole("link", { name: "Review its meanings" })).toBeVisible();
});

test("a failed import never leaves an earlier result showing", async ({ page }) => {
  await mockReady(page);
  let calls = 0;
  await page.route(`${API}/beats/*/memory/import`, (route) => {
    calls += 1;
    return calls === 1
      ? route.fulfill({ json: { imported: 3, problems: [] } })
      : route.fulfill({ status: 400, json: { detail: "no feed or folder at ~/nope" } });
  });
  await page.goto("/beats/new?probe=pr_1");
  await page.getByLabel("Feed URL or folder").fill("~/archive");
  await page.getByRole("button", { name: "Import" }).click();
  await expect(page.getByText("Imported 3 stories")).toBeVisible();
  await page.getByLabel("Feed URL or folder").fill("~/nope");
  await page.getByRole("button", { name: "Import" }).click();
  await expect(page.getByText("Couldn't import it")).toBeVisible();
  await expect(page.getByText("Imported 3 stories")).toHaveCount(0);
});
