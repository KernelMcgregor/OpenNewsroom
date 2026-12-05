import { expect, test } from "@playwright/test";
import { BLOCKED, CLEAN, READY } from "./fixtures/queue";
import { API, mockApi, shoot } from "./mock-api";

test("Today is a front page: what needs you, what's done, and the day's count", async ({
  page,
}) => {
  await mockApi(page);
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Today's lineup", level: 1 })).toBeVisible();
  // The lead is the newest story a person can act on; the blocked one comes last.
  const needs = page.getByRole("region", { name: /Needs you/ });
  await expect(needs.getByRole("heading", { level: 3 })).toHaveText(CLEAN.headline);
  await expect(needs).toContainText("City Hall · Breaking · Needs review");
  await expect(needs.getByRole("link", { name: "Open check" })).toHaveAttribute(
    "href",
    `/story?id=${BLOCKED.id}#checks`,
  );
  // 1 published + 1 approved + 2 waiting + 1 blocked of 6 + 4.
  await expect(page.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "5");
  await expect(page.getByText("of 10 today")).toBeVisible();
  const done = page.getByRole("complementary", { name: /Done today/ });
  await expect(done).toContainText("Snow routes announced for the season");
  await expect(done).toContainText("Approved · not yet published");
  // The sidebar lists the beats with what waits on each.
  const nav = page.getByRole("navigation").or(page.locator("[data-slot=sidebar]")).first();
  await expect(nav).toContainText("City Hall");
  await expect(nav).toContainText("Transit");
  await shoot(page, "today-populated");
});

test("Approve shows only on a story with nothing failing or doubtful", async ({ page }) => {
  const posted = await mockApi(page);
  await page.goto("/");
  const needs = page.getByRole("region", { name: /Needs you/ });
  await expect(needs.getByRole("button", { name: "Approve" })).toHaveCount(1);
  const ready = needs.locator("div.hairline", { hasText: READY.headline });
  await ready.getByRole("button", { name: "Approve" }).click();
  await expect(page.getByText(/Approved\. Published to site_markdown/)).toBeVisible();
  expect(posted).toEqual([
    { url: `/api/stories/${READY.id}/approve`, body: { despite_problems: false } },
  ]);
});

test("an inline approval the re-check now fails goes to the story, not an override", async ({
  page,
}) => {
  const posted = await mockApi(page, undefined, { refuseFirstApprove: true });
  await page.goto("/");
  await page.getByRole("button", { name: "Approve" }).click();
  await expect(page.getByText(/now fails: .*a title changed/)).toBeVisible();
  await expect(page).toHaveURL(new RegExp(`/story\\?id=${READY.id}#checks`));
  await expect(page.locator("#checks")).toBeInViewport();
  expect(posted).toHaveLength(1);
});

test("a beat narrows the page to its own stories and cap", async ({ page }) => {
  await mockApi(page);
  await page.goto("/?beat=transit");
  await expect(page.locator("header.masthead-rule")).toContainText("· Transit");
  await expect(page.getByText("of 4 today")).toBeVisible();
  const needs = page.getByRole("region", { name: /Needs you/ });
  await expect(needs.getByRole("heading", { level: 3 })).toHaveText(READY.headline);
  await expect(needs).not.toContainText(CLEAN.headline);
});

test("nothing waiting says so", async ({ page }) => {
  await mockApi(page, []);
  await page.goto("/");
  await expect(page.getByText("Nothing needs you right now.")).toBeVisible();
  await expect(page.getByText("Nothing approved or published yet today.")).toBeVisible();
  await shoot(page, "today-empty");
});

test("when the API isn't running, the page says how to start it", async ({ page }) => {
  await page.route(`${API}/**`, (route) => route.abort("connectionrefused"));
  await page.goto("/");
  await expect(page.getByText("Can't reach the desk API", { exact: true })).toBeVisible();
  await expect(page.getByText("uv run newsroom serve")).toBeVisible();
  await shoot(page, "today-api-down");
});

test("the old queue address lands on Today", async ({ page }) => {
  await mockApi(page);
  await page.goto("/queue");
  await expect(page).toHaveURL(/\/$/);
});

test("Today works at phone width", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await mockApi(page);
  await page.goto("/");
  await expect(page.getByRole("heading", { name: CLEAN.headline })).toBeVisible();
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth > window.innerWidth,
  );
  expect(overflow).toBe(false);
  await shoot(page, "today-phone");
});

test("Needs you shows a changed database after the stories, and opens its page", async ({
  page,
}) => {
  await mockApi(page);
  await page.route(`${API}/desk/needs**`, (route) =>
    route.fulfill({
      json: [
        {
          kind: "schema_changed",
          title: "Schema changed: hall",
          detail: "Review 2 changes",
          href: "/settings/connection?name=hall",
          at: "2026-11-27T09:00:00Z",
          connection: "hall",
        },
      ],
    }),
  );
  await page.goto("/");
  const needs = page.getByRole("region", { name: /Needs you/ });
  const row = needs.getByText("Schema changed: hall");
  await expect(row).toBeVisible();
  await expect(needs.getByText("Review 2 changes")).toBeVisible();
  await expect(needs.getByRole("link", { name: "Review" }).last()).toHaveAttribute(
    "href",
    "/settings/connection?name=hall",
  );
  // After every story: the last link in the section is the need's
  const links = needs.getByRole("link");
  await expect(links.nth((await links.count()) - 2)).toHaveText("Schema changed: hall");
  await row.scrollIntoViewIfNeeded();
  await shoot(page, "today-needs-database");
});

test("a failure listing other needs never hides the stories", async ({ page }) => {
  await mockApi(page);
  await page.route(`${API}/desk/needs**`, (route) =>
    route.fulfill({ status: 500, json: { detail: "boom" } }),
  );
  await page.goto("/");
  const needs = page.getByRole("region", { name: /Needs you/ });
  await expect(needs.getByRole("link").first()).toBeVisible();
  await expect(needs.getByText("Schema changed")).toHaveCount(0);
});

test("Needs you shows what the nightly re-check suggests for a published story", async ({
  page,
}) => {
  await mockApi(page);
  await page.route(`${API}/desk/needs**`, (route) =>
    route.fulfill({
      json: [
        {
          kind: "suggestion",
          title: `Correction suggested: ${CLEAN.headline}`,
          detail: "q_7a1c0e3b9d2f4e62 reads votes: its rows changed since the story was published",
          href: `/story?id=${CLEAN.id}#suggested`,
          at: "2026-11-28T02:00:00Z",
          connection: "hall",
          suggestion: 7,
        },
      ],
    }),
  );
  await page.goto("/");
  const needs = page.getByRole("region", { name: /Needs you/ });
  await expect(needs).toContainText("Published story");
  await expect(
    needs.getByRole("link", { name: `Correction suggested: ${CLEAN.headline}` }),
  ).toHaveAttribute("href", `/story?id=${CLEAN.id}#suggested`);
});

test("Needs you shows the leads memory found, to use or dismiss", async ({ page }) => {
  // ADR 0079 (#311): a change (what we said, what it says now) and an answered question
  // (the question beside the span that answers it); Dismiss sends it and reloads the list
  await mockApi(page);
  let leads = [
    {
      kind: "lead",
      title: "The full council vote on the transit budget moves to March 12",
      detail: "Now: The full council vote on the transit budget moves to March 19.",
      href: `/story?id=${CLEAN.id}`,
      at: "2026-11-28T09:00:00Z",
      lead: 4,
      lead_kind: "change",
      evidence: "ev_0123456789abcdef",
      beat: "city-hall",
    },
    {
      kind: "lead",
      title: "Why was the full council vote moved?",
      detail: "Answered: because two members were out of town",
      href: `/story?id=${CLEAN.id}`,
      at: "2026-11-28T10:00:00Z",
      lead: 5,
      lead_kind: "answer",
      evidence: "ev_fedcba9876543210",
      beat: "city-hall",
    },
  ];
  await page.route(`${API}/desk/needs**`, (route) => route.fulfill({ json: leads }));
  const settled: { url: string; body: unknown }[] = [];
  await page.route(`${API}/leads/**`, (route) => {
    const request = route.request();
    settled.push({ url: new URL(request.url()).pathname, body: request.postDataJSON() });
    leads = leads.filter((l) => !request.url().includes(`/leads/${l.lead}/`));
    return route.fulfill({ json: { settled: true } });
  });
  await page.goto("/");
  const needs = page.getByRole("region", { name: /Needs you/ });
  await expect(needs).toContainText("City Hall · Changed");
  await expect(needs).toContainText(
    "Now: The full council vote on the transit budget moves to March 19.",
  );
  await expect(needs).toContainText("City Hall · Answered");
  await expect(needs).toContainText("Answered: because two members were out of town");
  await shoot(page, "today-needs-leads");
  const answered = needs.locator(".hairline", { hasText: "Why was the full council vote moved?" });
  await answered.getByRole("button", { name: "Dismiss" }).click();
  await expect(page.getByText("Dismissed.")).toBeVisible();
  await expect(needs).not.toContainText("Why was the full council vote moved?");
  expect(settled).toEqual([{ url: "/api/leads/5/settle", body: { how: "dismissed" } }]);
});

test("a lead that can't be settled says why and stays", async ({ page }) => {
  await mockApi(page);
  await page.route(`${API}/desk/needs**`, (route) =>
    route.fulfill({
      json: [
        {
          kind: "lead",
          title: "The vote is set for March 12",
          detail: "Now: The vote moves to March 19.",
          href: `/story?id=${CLEAN.id}`,
          at: "2026-11-28T09:00:00Z",
          lead: 4,
          lead_kind: "change",
          evidence: "ev_0123456789abcdef",
        },
      ],
    }),
  );
  await page.route(`${API}/leads/**`, (route) =>
    route.fulfill({ status: 404, json: { detail: "no lead 4 waits" } }),
  );
  await page.goto("/");
  const needs = page.getByRole("region", { name: /Needs you/ });
  await needs.getByRole("button", { name: "Done" }).click();
  await expect(page.getByText("no lead 4 waits")).toBeVisible();
  await expect(needs).toContainText("The vote is set for March 12");
});

test("a lead with no story to open offers no Review", async ({ page }) => {
  await mockApi(page);
  await page.route(`${API}/desk/needs**`, (route) =>
    route.fulfill({
      json: [
        {
          kind: "lead",
          title: "We said March 5",
          detail: "Now: It moves to March 9.",
          href: "",
          at: "2026-11-28T09:00:00Z",
          lead: 9,
          lead_kind: "change",
          evidence: "ev_0123456789abcdef",
          beat: "city-hall",
        },
      ],
    }),
  );
  await page.goto("/");
  const row = page.getByRole("region", { name: /Needs you/ }).locator(".hairline", {
    hasText: "We said March 5",
  });
  await expect(row.getByRole("link")).toHaveCount(0);
  await expect(row.getByRole("button", { name: "Dismiss" })).toBeVisible();
});
