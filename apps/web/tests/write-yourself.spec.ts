import { expect, test } from "@playwright/test";
import { CLEAN, WAITING, YOURS } from "./fixtures/queue";
import { mockApi, shoot, WITH_YOURS } from "./mock-api";

// I'll write it (ADR 0046): a person writes a waiting story themselves; nothing fact-checks it.

test("a waiting story offers I'll write it", async ({ page }) => {
  await mockApi(page, WITH_YOURS);
  await page.goto(`/story?id=${WAITING.id}`);
  await page.getByRole("link", { name: "I'll write it" }).click();
  await expect(page).toHaveURL(new RegExp(`/write\\?id=${WAITING.id}`));
  await expect(page.getByRole("textbox", { name: "Headline" })).toBeVisible();
});

test("the editor checks quotes as you write, and saves exactly what you wrote", async ({
  page,
}) => {
  const posted = await mockApi(page, WITH_YOURS);
  await page.goto(`/write?id=${WAITING.id}`);
  await expect(page.getByText("Quotes you can use")).toBeVisible();
  await expect(page.getByRole("button", { name: "Save for approval" })).toBeDisabled();
  await page.getByRole("textbox", { name: "Headline" }).fill("Transit vote moves to March 12");
  const body =
    'The full council vote moves to March 12, the council said: "The full council vote on the transit budget moves to March 12."\n\n"Riders won this round," a rider said.';
  await page.getByRole("textbox", { name: "Story" }).fill(body);
  const quotes = page.getByRole("region", { name: /Quotes/ }).first();
  await expect(quotes).toContainText("Riders won this round");
  await expect(quotes).toContainText("1 to look at");
  await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight)); // the bar sits clear
  await shoot(page, "write-yourself");
  await page.getByRole("button", { name: "Save for approval" }).click();
  await expect(page).toHaveURL(new RegExp(`/story\\?id=${WAITING.id}`));
  expect(posted).toEqual([
    {
      url: `/api/stories/${WAITING.id}/human-draft`,
      body: { headline: "Transit vote moves to March 12", dek: null, body },
    },
  ]);
});

test("your own story says it isn't fact-checked", async ({ page }) => {
  await mockApi(page, WITH_YOURS);
  await page.goto(`/story?id=${YOURS.id}`);
  await expect(page.getByText("Written by a person · not fact-checked")).toBeVisible();
  await expect(page.getByText("Yours · not fact-checked").first()).toBeVisible();
  await expect(page.getByRole("button", { name: "Approve", exact: true })).toBeEnabled();
  await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight));
  await shoot(page, "story-yours");
});

test("the editor only writes a story that's waiting", async ({ page }) => {
  await mockApi(page, WITH_YOURS);
  await page.goto(`/write?id=${CLEAN.id}`);
  await expect(page.getByText("isn't waiting to be written any more")).toBeVisible();
});

test("a draft survives a reload until it's saved", async ({ page }) => {
  await mockApi(page, WITH_YOURS);
  await page.goto(`/write?id=${WAITING.id}`);
  await page.getByRole("textbox", { name: "Headline" }).fill("Kept headline");
  await page.getByRole("textbox", { name: "Story" }).fill("Kept body.");
  await page.waitForTimeout(200);
  page.on("dialog", (dialog) => dialog.accept()); // the leave-page question
  await page.reload();
  await expect(page.getByRole("textbox", { name: "Headline" })).toHaveValue("Kept headline");
  await expect(page.getByRole("textbox", { name: "Story" })).toHaveValue("Kept body.");
});
