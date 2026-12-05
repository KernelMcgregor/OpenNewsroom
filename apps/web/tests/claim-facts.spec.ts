import { expect, test } from "@playwright/test";
import { CLEAN, DETAILS, NEWER, PUBLISHED } from "./fixtures/queue";
import { API, mockApi, shoot } from "./mock-api";

/** Dated facts in the desk (ADR 0074): a published story's claims show when one was superseded
 * or retracted, with the other reports on it, and a claim can be retracted with a reason. */

function claim(page: import("@playwright/test").Page, text: string) {
  return page.getByRole("list", { name: "Claims" }).getByRole("listitem").filter({ hasText: text });
}

test("a published story's claims show what replaced them and what was retracted", async ({
  page,
}) => {
  await mockApi(page);
  await page.goto(`/story?id=${PUBLISHED.id}#checks`);
  const date = claim(page, "moves to March 12");
  await expect(date).toContainText("Superseded");
  await expect(date.getByRole("link", { name: "March 19" })).toHaveAttribute(
    "href",
    `/story?id=${NEWER}`,
  );
  const riders = claim(page, "Riders' groups asked");
  await expect(riders).toContainText("Retracted");
  await expect(riders).toContainText("editor (web): The Ledger corrected it");
  await expect(riders.getByRole("button", { name: "Retract" })).toHaveCount(0);
  const vote = claim(page, "Budget and Finance Committee");
  await vote.getByRole("button", { name: "History (1)" }).click();
  const others = vote.getByRole("list", { name: "Other reports on this" });
  await expect(others).toContainText("8-1");
  await expect(others).toContainText("Current · attributed");
  await shoot(page, "story-facts");
});

test("retracting a claim asks why, then shows it as history", async ({ page }) => {
  const posted = await mockApi(page);
  await page.goto(`/story?id=${PUBLISHED.id}#checks`);
  const vote = claim(page, "Budget and Finance Committee");
  await vote.getByRole("button", { name: "Retract" }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toContainText("The published story isn't changed");
  const confirm = dialog.getByRole("button", { name: "Retract" });
  await expect(confirm).toBeDisabled();
  await page.getByLabel("Why retract it").fill("The committee vote was 6-3");
  await shoot(page, "story-retract-dialog");
  await confirm.click();
  await expect(vote).toContainText("Retracted");
  await expect(vote).toContainText("editor (web): The committee vote was 6-3");
  await expect(vote.getByRole("button", { name: "Retract" })).toHaveCount(0);
  expect(posted).toEqual([
    {
      url: `/api/stories/${PUBLISHED.id}/claims/1/retract`,
      body: { reason: "The committee vote was 6-3" },
    },
  ]);
});

test("a queued story's claims can't be retracted: nothing went out", async ({ page }) => {
  await mockApi(page);
  await page.goto(`/story?id=${CLEAN.id}#checks`);
  await expect(page.getByRole("list", { name: "Claims" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Retract" })).toHaveCount(0);
});

test("a claim's place in memory reads on a phone", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await mockApi(page);
  await page.goto(`/story?id=${PUBLISHED.id}#checks`);
  await expect(claim(page, "moves to March 12")).toContainText("Superseded");
  await shoot(page, "story-facts-phone");
});

test("a retraction whose who and why weren't recorded still says retracted", async ({ page }) => {
  await mockApi(page);
  const detail = DETAILS[PUBLISHED.id];
  const lost = detail?.facts?.map((f) =>
    f.position === 1 ? { ...f, state: "retracted" as const, retracted: null } : f,
  );
  await page.route(`${API}/stories/${PUBLISHED.id}`, (route) =>
    route.fulfill({ json: { ...detail, facts: lost } }),
  );
  await page.goto(`/story?id=${PUBLISHED.id}#checks`);
  const vote = claim(page, "Budget and Finance Committee");
  await expect(vote).toContainText("Retracted · who and why weren't recorded");
  await expect(vote.getByRole("button", { name: "Retract" })).toHaveCount(0);
});

test("cancelling a retraction forgets the reason", async ({ page }) => {
  const posted = await mockApi(page);
  await page.goto(`/story?id=${PUBLISHED.id}#checks`);
  const vote = claim(page, "Budget and Finance Committee");
  await vote.getByRole("button", { name: "Retract" }).click();
  await page.getByLabel("Why retract it").fill("half a thought");
  await page.getByRole("dialog").getByRole("button", { name: "Cancel" }).click();
  await vote.getByRole("button", { name: "Retract" }).click();
  await expect(page.getByLabel("Why retract it")).toHaveValue("");
  expect(posted).toEqual([]);
});

test("a retraction the server refuses says why and reads the story again", async ({ page }) => {
  await mockApi(page);
  const detail = DETAILS[PUBLISHED.id];
  let reads = 0;
  await page.route(`${API}/stories/${PUBLISHED.id}`, (route) => {
    reads++;
    return route.fulfill({ json: detail });
  });
  await page.route(`${API}/stories/${PUBLISHED.id}/claims/1/retract`, (route) =>
    route.fulfill({ status: 409, json: { detail: "claim 1 is already retracted" } }),
  );
  await page.goto(`/story?id=${PUBLISHED.id}#checks`);
  const vote = claim(page, "Budget and Finance Committee");
  await vote.getByRole("button", { name: "Retract" }).click();
  await page.getByLabel("Why retract it").fill("wrong");
  await page.getByRole("dialog").getByRole("button", { name: "Retract" }).click();
  await expect(page.getByText("claim 1 is already retracted")).toBeVisible();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect.poll(() => reads).toBeGreaterThan(1);
  await vote.getByRole("button", { name: "Retract" }).click();
  await expect(page.getByLabel("Why retract it")).toHaveValue("");
});

test("a claim the ledger couldn't keep says so, and Record again keeps it", async ({ page }) => {
  await mockApi(page);
  const detail = DETAILS[PUBLISHED.id];
  const recorded = detail?.facts ?? [];
  const missing = recorded.filter((f) => f.position !== 1); // claim 1 never got its fact
  let kept = false;
  await page.route(`${API}/stories/${PUBLISHED.id}`, (route) =>
    route.fulfill({
      json: kept
        ? detail
        : {
            ...detail,
            facts: missing,
            unrecorded: [{ position: 1, at: "2026-11-24T18:05:00Z", error: "database went away" }],
          },
    }),
  );
  const sent: string[] = [];
  await page.route(`${API}/stories/${PUBLISHED.id}/facts/record`, (route) => {
    sent.push(route.request().method());
    kept = true;
    return route.fulfill({ json: { unrecorded: [] } });
  });
  await page.goto(`/story?id=${PUBLISHED.id}#checks`);
  const vote = claim(page, "Budget and Finance Committee");
  await expect(vote).toContainText("Not in the facts ledger");
  await expect(vote).toContainText("database went away");
  await shoot(page, "story-fact-unrecorded");
  await vote.getByRole("button", { name: "Record again" }).click();
  await expect(page.getByText("Recorded in the facts ledger.")).toBeVisible();
  await expect(vote).not.toContainText("Not in the facts ledger");
  await expect(vote.getByRole("button", { name: "History (1)" })).toBeVisible();
  expect(sent).toEqual(["POST"]);
});

test("a claim that still can't be recorded says so", async ({ page }) => {
  await mockApi(page);
  const detail = DETAILS[PUBLISHED.id];
  const left = [{ position: 1, at: "2026-11-24T18:05:00Z", error: "database went away" }];
  await page.route(`${API}/stories/${PUBLISHED.id}`, (route) =>
    route.fulfill({
      json: { ...detail, facts: detail?.facts?.filter((f) => f.position !== 1), unrecorded: left },
    }),
  );
  await page.route(`${API}/stories/${PUBLISHED.id}/facts/record`, (route) =>
    route.fulfill({ json: { unrecorded: left } }),
  );
  await page.goto(`/story?id=${PUBLISHED.id}#checks`);
  const vote = claim(page, "Budget and Finance Committee");
  await vote.getByRole("button", { name: "Record again" }).click();
  await expect(page.getByText("Still couldn't record it. Try again later.")).toBeVisible();
  await expect(vote).toContainText("Not in the facts ledger");
});
