import { expect, type Page, type Route, test } from "@playwright/test";
import { BLOCKED, CLEAN, DETAILS } from "./fixtures/queue";

const API = "http://127.0.0.1:8210/api";

/** The desk API, answered from fixtures; records the actions the page sends. */
async function mockApi(
  page: Page,
  stories = [CLEAN, BLOCKED],
  options: { refuseFirstApprove?: boolean; slowActions?: boolean } = {},
) {
  const posted: { url: string; body: unknown }[] = [];
  let refusals = options.refuseFirstApprove ? 1 : 0;
  await page.route(`${API}/**`, async (route: Route) => {
    const request = route.request();
    const url = new URL(request.url());
    if (request.method() === "POST") {
      posted.push({ url: url.pathname, body: request.postDataJSON() });
      const approve = url.pathname.endsWith("/approve");
      if (approve && refusals > 0) {
        refusals--;
        return route.fulfill({
          status: 409,
          json: {
            detail:
              "the verifier still fails this story against today's data: a title changed (approve with --despite-problems to override)",
          },
        });
      }
      if (options.slowActions) await new Promise((done) => setTimeout(done, 1500));
      return route.fulfill({
        json: approve
          ? { published: ["site_markdown"], failed: [], skipped: [], errors: {} }
          : { status: "rejected" },
      });
    }
    if (url.pathname === "/api/stories")
      return route.fulfill({ json: url.searchParams.get("status") === "queued" ? stories : [] });
    const id = url.pathname.split("/").pop() ?? "";
    const detail = DETAILS[id];
    return detail
      ? route.fulfill({ json: detail })
      : route.fulfill({ status: 404, json: { detail: "no story" } });
  });
  return posted;
}

async function shoot(page: Page, name: string) {
  await page.waitForTimeout(400); // glass settles after first paint
  await page.screenshot({ path: `screenshots/queue-${name}.png`, fullPage: true });
}

test("the queue lists drafts and reads the first, with claims marked by verdict", async ({
  page,
}) => {
  await mockApi(page);
  await page.goto("/queue");
  await expect(page.getByRole("heading", { name: CLEAN.headline, level: 2 })).toBeVisible();
  await expect(page.getByRole("button", { name: /Mayor calls the delay/ })).toContainText(
    "Blocked",
  );
  // Sentences that state a checked claim are underlined; the rest are plain.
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
  await shoot(page, "populated");
});

test("sources show their stored text as plain text", async ({ page }) => {
  await mockApi(page);
  await page.goto("/queue");
  await page.getByRole("button", { name: /City Ledger/ }).click();
  await expect(
    page.getByText("Riders' groups had asked for the delay.", { exact: false }).last(),
  ).toBeVisible();
});

test("approving a blocked story asks first, then sends the override", async ({ page }) => {
  const posted = await mockApi(page);
  await page.goto("/queue");
  await page.getByRole("button", { name: /Mayor calls the delay/ }).click();
  await expect(page.getByText("Problems the verifier found")).toBeVisible();
  await page.getByRole("button", { name: "Approve anyway…" }).click();
  await expect(page.getByRole("dialog")).toContainText("nothing it cites supports it");
  await shoot(page, "approve-blocked");
  await page.getByRole("dialog").getByRole("button", { name: "Approve anyway" }).click();
  await expect(page.getByText(/Approved\. Published to site_markdown/)).toBeVisible();
  expect(posted).toEqual([
    { url: `/api/stories/${BLOCKED.id}/approve`, body: { despite_problems: true } },
  ]);
});

test("a clean story approves in one click; rejecting needs a reason", async ({ page }) => {
  const posted = await mockApi(page);
  await page.goto("/queue");
  await page.getByRole("button", { name: "Reject" }).click();
  const confirm = page.getByRole("dialog").getByRole("button", { name: "Reject" });
  await expect(confirm).toBeDisabled();
  await page.getByLabel("Why reject it").fill("Not news on this beat");
  await confirm.click();
  await page.getByRole("button", { name: "Approve", exact: true }).click();
  await expect.poll(() => posted.length).toBe(2);
  expect(posted).toEqual([
    { url: `/api/stories/${CLEAN.id}/reject`, body: { reason: "Not news on this beat" } },
    { url: `/api/stories/${CLEAN.id}/approve`, body: { despite_problems: false } },
  ]);
});

test("nothing waiting says so", async ({ page }) => {
  await mockApi(page, []);
  await page.goto("/queue");
  await expect(page.getByText("Nothing is waiting for you.")).toBeVisible();
  await shoot(page, "empty");
});

test("when the API isn't running, the page says how to start it", async ({ page }) => {
  await page.route(`${API}/**`, (route) => route.abort("connectionrefused"));
  await page.goto("/queue");
  await expect(page.getByText("Can't reach the desk API", { exact: true })).toBeVisible();
  await expect(page.getByText("http://127.0.0.1:8210", { exact: false })).toBeVisible();
  await expect(page.getByText("uv run newsroom serve")).toBeVisible();
  await shoot(page, "api-down");
});

test("a story that newly fails today's re-check offers the same confirmed override", async ({
  page,
}) => {
  const posted = await mockApi(page, [CLEAN, BLOCKED], { refuseFirstApprove: true });
  await page.goto("/queue");
  await page.getByRole("button", { name: "Approve", exact: true }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toContainText("Checked again against today's data");
  await expect(dialog).toContainText("a title changed");
  await dialog.getByRole("button", { name: "Approve anyway" }).click();
  await expect.poll(() => posted.length).toBe(2);
  expect(posted.map((p) => p.body)).toEqual([
    { despite_problems: false },
    { despite_problems: true },
  ]);
});

test("while an action is in flight, nothing can be pressed twice", async ({ page }) => {
  await mockApi(page, [CLEAN, BLOCKED], { slowActions: true });
  await page.goto("/queue");
  await page.getByRole("button", { name: "Approve", exact: true }).click();
  await expect(page.getByRole("button", { name: "Approve", exact: true })).toBeDisabled();
  await expect(page.getByRole("button", { name: "Reject" })).toBeDisabled();
});
