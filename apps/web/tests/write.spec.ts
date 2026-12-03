import { expect, test } from "@playwright/test";
import { DETAILS, STALE_WAITING, WAITING } from "./fixtures/queue";
import { API, mockApi, shoot, WITH_WAITING } from "./mock-api";

// Auto-write off (ADR 0045): stories wait after their research until a person says Write article.

test("Needs you leads with breaking news waiting to be written", async ({ page }) => {
  await mockApi(page, WITH_WAITING);
  await page.goto("/");
  const needsYou = page.getByRole("region", { name: /Needs you/ });
  const lead = needsYou.locator("article").first();
  await expect(lead).toContainText("Ready to write");
  await expect(lead).toContainText(WAITING.headline);
  await expect(lead.getByRole("link", { name: "Write article" })).toHaveAttribute(
    "href",
    `/story?id=${WAITING.id}#research`,
  );
  const stale = needsYou.getByText(STALE_WAITING.headline).locator("xpath=ancestor::div[2]");
  await expect(stale).toContainText("Research over a day old");
  await shoot(page, "today-waiting");
});

test("a waiting story opens on its research, with Write article and no checks yet", async ({
  page,
}) => {
  await mockApi(page, WITH_WAITING);
  await page.goto(`/story?id=${WAITING.id}`);
  await expect(page.getByRole("button", { name: "Write article" })).toBeEnabled();
  await expect(page.getByRole("button", { name: /Approve/ })).toHaveCount(0);
  await expect(page.getByRole("heading", { name: /Checks/ })).toBeHidden();
  await expect(page.getByRole("region", { name: /Research/ })).toContainText("Outline");
  await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight)); // the bar sits clear
  await shoot(page, "story-ready-to-write");
});

test("the outline can be edited, and Write article sends the edit", async ({ page }) => {
  const posted = await mockApi(page, WITH_WAITING);
  await page.goto(`/story?id=${WAITING.id}`);
  await page.getByRole("button", { name: "Edit outline" }).click();
  await page.getByLabel("Lede", { exact: true }).fill("The transit budget vote moves to March 12.");
  await page.getByRole("button", { name: "Leave out point 3" }).click();
  await expect(page.getByText("Ready to write · outline edited")).toBeVisible();
  await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight));
  await shoot(page, "story-outline-editing");
  // From here the story reads as being written.
  const detail = DETAILS[WAITING.id];
  await page.route(`${API}/stories/${WAITING.id}`, (route) =>
    route.fulfill({ json: { ...detail, summary: { ...WAITING, writing: true } } }),
  );
  await page.getByRole("button", { name: "Write article" }).click();
  await expect(page.getByText("Writing and checking…")).toBeVisible();
  await expect(page.getByRole("button", { name: "Write article" })).toBeDisabled();
  const original = detail?.research?.outline;
  expect(posted).toEqual([
    {
      url: `/api/stories/${WAITING.id}/write`,
      body: {
        outline: {
          lede: "The transit budget vote moves to March 12.",
          points: original?.points.slice(0, 2),
        },
      },
    },
  ]);
  // The page shows what it's written from (the edit), and a poll never blanks it.
  const research = page.getByRole("region", { name: /Research/ });
  await expect(research).toContainText("The transit budget vote moves to March 12.");
  await expect(research).not.toContainText("Riders' groups asked for the delay, the Ledger");
  await page.waitForTimeout(3500); // one poll
  await expect(page.getByRole("status", { name: "Loading story" })).toHaveCount(0);
  await expect(page.getByText("Writing and checking…")).toBeVisible();
  await expect(page.getByText("Writing it now")).toBeHidden({ timeout: 8000 });
  await shoot(page, "story-writing");
});

test("a write that didn't finish says why, and the story still waits", async ({ page }) => {
  await mockApi(page, WITH_WAITING);
  const detail = DETAILS[WAITING.id];
  await page.route(`${API}/stories/${WAITING.id}`, (route) =>
    route.fulfill({
      json: {
        ...detail,
        events: [
          ...(detail?.events ?? []),
          {
            at: "2026-11-27T19:45:00Z",
            status: "write_failed",
            note: { reason: "outline: quote not in its sources: 'We will win'" },
          },
        ],
      },
    }),
  );
  await page.goto(`/story?id=${WAITING.id}`);
  await expect(page.getByRole("alert").filter({ hasText: "last try" })).toContainText(
    "quote not in its sources",
  );
  await expect(page.getByRole("button", { name: "Write article" })).toBeEnabled();
});

test("a waiting story's outline shows what the database gave each need", async ({ page }) => {
  await mockApi(page);
  await page.goto(`/story?id=${WAITING.id}`);
  const research = page.getByRole("region", { name: /Research/ });
  await research.getByRole("button", { name: "What the database gave" }).click();
  await expect(research.getByRole("cell", { name: "Lena Brooks" })).toBeVisible();
});
