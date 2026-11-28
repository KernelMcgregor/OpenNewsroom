import { expect, test } from "@playwright/test";
import { BLOCKED, CLEAN, DETAILS } from "./fixtures/queue";
import { API, mockApi, shoot } from "./mock-api";

test("a story reads as a page, with claims marked by verdict", async ({ page }) => {
  await mockApi(page);
  await page.goto(`/story?id=${CLEAN.id}`);
  await expect(page.getByRole("heading", { name: CLEAN.headline, level: 1 })).toBeVisible();
  const verified = page.locator("span.decoration-status-verified", {
    hasText: "moves to March 12",
  });
  await expect(verified).toBeVisible();
  await expect(
    page.locator("span.decoration-status-review", { hasText: "Riders' groups" }),
  ).toBeVisible();
  await expect(
    page.locator("span[class*='decoration-status']", { hasText: "Residents packed" }),
  ).toHaveCount(0);
  await verified.hover();
  await expect(page.getByRole("tooltip")).toContainText("@CityCouncil");
  await shoot(page, "story-populated");
});

test("sources show their stored text as plain text", async ({ page }) => {
  await mockApi(page);
  await page.goto(`/story?id=${CLEAN.id}`);
  await page.getByRole("button", { name: /City Ledger/ }).click();
  await expect(
    page.getByText("Riders' groups had asked for the delay.", { exact: false }).last(),
  ).toBeVisible();
});

test("Open check lands on the checks, even on a phone", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await mockApi(page);
  await page.goto(`/story?id=${BLOCKED.id}#checks`);
  await expect(page.locator("#checks")).toBeInViewport();
});

test("a failed claim alone still asks before approving", async ({ page }) => {
  await mockApi(page);
  const detail = DETAILS[CLEAN.id];
  const failing = { ...CLEAN, outcome: null, claims: { pass: 1, needs_review: 0, fail: 1 } };
  // Routes added later answer first.
  await page.route(`${API}/stories/${CLEAN.id}`, (route) =>
    route.fulfill({ json: { ...detail, summary: failing } }),
  );
  await page.goto(`/story?id=${CLEAN.id}`);
  await expect(page.getByRole("button", { name: "Approve anyway…" })).toBeVisible();
});

test("approving a blocked story asks first, then sends the override", async ({ page }) => {
  const posted = await mockApi(page);
  await page.goto(`/story?id=${BLOCKED.id}#checks`);
  await expect(page.getByText("Problems the verifier found")).toBeVisible();
  await page.getByRole("button", { name: "Approve anyway…" }).click();
  await expect(page.getByRole("dialog")).toContainText("nothing it cites supports it");
  await shoot(page, "story-approve-blocked");
  await page.getByRole("dialog").getByRole("button", { name: "Approve anyway" }).click();
  await expect(page.getByText(/Approved\. Published to site_markdown/)).toBeVisible();
  await expect(page).toHaveURL(/\/$/);
  expect(posted).toEqual([
    { url: `/api/stories/${BLOCKED.id}/approve`, body: { despite_problems: true } },
  ]);
});

test("rejecting needs a reason, then goes back to Today", async ({ page }) => {
  const posted = await mockApi(page);
  await page.goto(`/story?id=${CLEAN.id}`);
  await page.getByRole("button", { name: "Reject" }).click();
  const confirm = page.getByRole("dialog").getByRole("button", { name: "Reject" });
  await expect(confirm).toBeDisabled();
  await page.getByLabel("Why reject it").fill("Not news on this beat");
  await confirm.click();
  await expect(page).toHaveURL(/\/$/);
  expect(posted).toEqual([
    { url: `/api/stories/${CLEAN.id}/reject`, body: { reason: "Not news on this beat" } },
  ]);
});

test("a story that newly fails today's re-check offers the same confirmed override", async ({
  page,
}) => {
  const posted = await mockApi(page, undefined, { refuseFirstApprove: true });
  await page.goto(`/story?id=${CLEAN.id}`);
  await page.getByRole("button", { name: "Approve", exact: true }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toContainText("Checked again against today's data");
  await dialog.getByRole("button", { name: "Approve anyway" }).click();
  await expect.poll(() => posted.length).toBe(2);
  expect(posted.map((p) => p.body)).toEqual([
    { despite_problems: false },
    { despite_problems: true },
  ]);
});

test("while an action is in flight, nothing can be pressed twice", async ({ page }) => {
  await mockApi(page, undefined, { slowActions: true });
  await page.goto(`/story?id=${CLEAN.id}`);
  await page.getByRole("button", { name: "Approve", exact: true }).click();
  await expect(page.getByRole("button", { name: "Approve", exact: true })).toBeDisabled();
  await expect(page.getByRole("button", { name: "Reject" })).toBeDisabled();
});

test("a missing story says so", async ({ page }) => {
  await mockApi(page);
  await page.goto("/story?id=st_nope");
  await expect(page.getByText("no story", { exact: true })).toBeVisible();
});

test("when the API isn't running, the story page says how to start it", async ({ page }) => {
  await page.route(`${API}/**`, (route) => route.abort("connectionrefused"));
  await page.goto(`/story?id=${CLEAN.id}`);
  await expect(page.getByText("Can't reach the desk API", { exact: true })).toBeVisible();
});
