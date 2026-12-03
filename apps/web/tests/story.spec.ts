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

test("the Research panel shows what each source gave and the outline", async ({ page }) => {
  await mockApi(page);
  await page.goto(`/story?id=${CLEAN.id}`);
  const research = page.getByRole("region", { name: /Research/ });
  await expect(research.getByRole("heading", { name: "Outline" })).toBeVisible();
  await expect(research).toContainText("No source says why the date moved.");
  await expect(research).toContainText("Corroboration found City Ledger.");
  await expect(research).toContainText(
    "“The full council vote on the transit budget moves to March 12.”",
  );
  await expect(research).toContainText("votes 5521, @CityCouncil"); // a point's sources, named
  // The perspective step's questions (ADRs 0060, 0061), each answered or open.
  const asked = research.getByRole("listitem").filter({ hasText: "Why was the full council" });
  await expect(asked).toContainText("Open");
  const answered = research.getByRole("listitem").filter({ hasText: "How did the committee" });
  await expect(answered).toContainText("Answered by the sources");
  // A quote its source doesn't hold is listed as unchecked text, never as a quote.
  await expect(research).toContainText("Not found in its source");
  await expect(research).toContainText("Riders won this round.");
  await expect(research).not.toContainText("“Riders won this round.”");
  // The action bar is sticky: at the end of the page it sits clear of the panel.
  await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight));
  await shoot(page, "story-research");
});

test("research with no questions shows no questions section", async ({ page }) => {
  await mockApi(page);
  const detail = DETAILS[CLEAN.id];
  const research = detail?.research;
  if (!detail || !research?.notes) throw new Error("the fixture has notes");
  const plain = { ...research, notes: { ...research.notes, questions: [] } };
  await page.route(`${API}/stories/${CLEAN.id}`, (route) =>
    route.fulfill({ json: { ...detail, research: plain } }),
  );
  await page.goto(`/story?id=${CLEAN.id}`);
  await expect(page.getByRole("heading", { name: "Outline" })).toBeVisible();
  await expect(page.getByText("Questions this story should answer")).toHaveCount(0);
});

test("a story written before research was kept has no Research panel", async ({ page }) => {
  await mockApi(page);
  await page.goto(`/story?id=${BLOCKED.id}`);
  await expect(page.getByRole("heading", { name: BLOCKED.headline, level: 1 })).toBeVisible();
  await expect(page.getByRole("region", { name: /Research/ })).toHaveCount(0);
});

test("the Research panel reads on a phone", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await mockApi(page);
  await page.goto(`/story?id=${CLEAN.id}#research`);
  await expect(page.getByRole("heading", { name: "What each source gave" })).toBeVisible();
  await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight));
  await shoot(page, "story-research-phone");
});

test("the Database section shows what the story asked and the rows it got", async ({ page }) => {
  await mockApi(page);
  await page.goto(`/story?id=${CLEAN.id}#database`);
  const work = page.getByRole("region", { name: /Database/ });
  await expect(work).toContainText("4 steps");
  const found = work.getByRole("listitem").filter({ hasText: "How did each committee member" });
  await expect(found).toContainText("Outline asked");
  await expect(found).toContainText("Found");
  await expect(found).toContainText("Failed try: no such column");
  await expect(found).toContainText("covers only rows where member_votes.vote_id = 5521");
  await expect(found).toContainText("rows the story was checked against");
  await expect(found.getByRole("columnheader", { name: "members.name" })).toBeVisible();
  await expect(found.getByRole("cell", { name: "Lena Brooks" })).toBeVisible();
  const checked = work.getByRole("listitem").filter({ hasText: "Riders' groups had asked" });
  await expect(checked).toContainText("Not enough info");
  await expect(checked.getByRole("table")).toHaveCount(0);
  // The outline says what each need came to
  const research = page.getByRole("region", { name: /Research/ });
  await expect(research).toContainText(
    "Needs: How did each committee member vote on the transit budget? · Found in the database",
  );
  await expect(research).toContainText("database answer");
  await work.scrollIntoViewIfNeeded();
  await shoot(page, "story-database");
});

test("a claim's box shows what its verdict rests on, and the meanings it relied on", async ({
  page,
}) => {
  await mockApi(page);
  await page.goto(`/story?id=${CLEAN.id}#checks`);
  const checks = page.getByRole("list", { name: "Claims" });
  const claim = checks.getByRole("listitem").filter({ hasText: "Committee 7-2" });
  // Claims the database had no part in have no box
  const plain = checks.getByRole("listitem").filter({ hasText: "moves to March 12" });
  await expect(plain.getByRole("button", { name: /database/ })).toHaveCount(0);
  const open = claim.getByRole("button", { name: "How the database checked it" });
  await expect(open).toHaveAttribute("aria-expanded", "false");
  await expect(claim).toContainText("City Ledger, database answer");
  await expect(claim).not.toContainText("q_7a1c0e3b9d2f4e62");
  await open.focus();
  await page.keyboard.press("Enter");
  await expect(open).toHaveAttribute("aria-expanded", "true");
  // The check, then the verifier's own reading of the same answer, together
  await expect(claim).toContainText("Database check");
  await expect(claim).toContainText("Verifier read");
  await expect(claim.getByText("Rests on:").first()).toBeVisible();
  await expect(claim).toContainText("title: Transit budget; ayes: 7; noes: 2");
  // The row it rests on is marked, and said for a screen reader
  await expect(claim.getByText("The verdict rests on this row")).toHaveCount(2);
  const marked = claim.getByRole("row").filter({ hasText: "The verdict rests on this row" });
  await expect(marked.first()).toContainText("Transit budget");
  await expect(
    claim.getByRole("row").filter({ hasText: "Library hours" }).first(),
  ).not.toContainText("rests on");
  // The meanings, confirmed or inferred
  await expect(claim).toContainText("members voting no");
  await expect(claim.getByText("(drafted, not yet confirmed)").first()).toBeAttached();
  await expect(claim.getByText("(confirmed)").first()).toBeAttached();
  await claim.scrollIntoViewIfNeeded();
  await shoot(page, "story-claim-box");
});

test("a claim and the query that settled it can be saved as an example", async ({ page }) => {
  await mockApi(page);
  const sent: Record<string, unknown>[] = [];
  await page.route(`${API}/connections/hall/**`, async (route) => {
    if (route.request().method() === "GET")
      return route.fulfill({
        json: { dictionary: { connection: "hall", version: 3, tables: [] }, review: [] },
      });
    sent.push(route.request().postDataJSON() as Record<string, unknown>);
    return route.fulfill({
      json: { dictionary: { connection: "hall", version: 4, tables: [] }, review: [] },
    });
  });
  await page.goto(`/story?id=${CLEAN.id}#checks`);
  const claim = page
    .getByRole("list", { name: "Claims" })
    .getByRole("listitem")
    .filter({ hasText: "Committee 7-2" });
  await claim.getByRole("button", { name: "How the database checked it" }).click();
  await claim.getByRole("button", { name: "Save as an example" }).first().click();
  await expect(claim.getByText("Saved as an example on hall")).toBeVisible();
  expect(sent).toEqual([
    {
      action: "add",
      version: 3,
      claim: "The plan cleared the Budget and Finance Committee 7-2",
      sql: "SELECT v.title, v.ayes, v.noes FROM votes AS v WHERE v.committee = 'Budget and Finance' LIMIT 201",
    },
  ]);
  await expect(claim.getByRole("status")).toHaveText("Saved as an example on hall");
  // Not enough info settled nothing: there's nothing to save
  const unsettled = page
    .getByRole("region", { name: /Database/ })
    .getByRole("listitem")
    .filter({
      hasText: "Riders' groups had asked",
    });
  await expect(unsettled.getByRole("button", { name: "Save as an example" })).toHaveCount(0);
});

test("an example the server refuses says why and can be tried again", async ({ page }) => {
  await mockApi(page);
  await page.route(`${API}/connections/hall/**`, async (route) => {
    if (route.request().method() === "GET")
      return route.fulfill({
        json: { dictionary: { connection: "hall", version: 3, tables: [] }, review: [] },
      });
    return route.fulfill({
      status: 422,
      json: {
        detail: '"The plan cleared the Budget and Finance Committee 7-2" is an example already',
      },
    });
  });
  await page.goto(`/story?id=${CLEAN.id}#checks`);
  const claim = page
    .getByRole("list", { name: "Claims" })
    .getByRole("listitem")
    .filter({ hasText: "Committee 7-2" });
  await claim.getByRole("button", { name: "How the database checked it" }).click();
  const save = claim.getByRole("button", { name: "Save as an example" }).first();
  await save.click();
  await expect(page.getByText(/is an example already/)).toBeVisible();
  await expect(save).toBeEnabled();
});

test("an outline need's box shows what the database gave", async ({ page }) => {
  await mockApi(page);
  await page.goto(`/story?id=${CLEAN.id}`);
  const research = page.getByRole("region", { name: /Research/ });
  await research.getByRole("button", { name: "What the database gave" }).click();
  await expect(research).toContainText("Outline asked");
  await expect(research.getByRole("cell", { name: "Lena Brooks" })).toBeVisible();
  await expect(research).toContainText("No meaning yet");
  await research.getByRole("button", { name: "What the database gave" }).scrollIntoViewIfNeeded();
  await shoot(page, "story-need-box");
});

test("a claim's box reads on a phone", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await mockApi(page);
  await page.goto(`/story?id=${CLEAN.id}#checks`);
  const claim = page
    .getByRole("list", { name: "Claims" })
    .getByRole("listitem")
    .filter({ hasText: "Committee 7-2" });
  await claim.getByRole("button", { name: "How the database checked it" }).click();
  await expect(claim).toContainText("Verifier read");
  await claim.scrollIntoViewIfNeeded();
  await shoot(page, "story-claim-box-phone");
});

test("a story that asked no database has no Database section", async ({ page }) => {
  await mockApi(page);
  await page.goto(`/story?id=${BLOCKED.id}`);
  await expect(page.getByRole("heading", { name: BLOCKED.headline, level: 1 })).toBeVisible();
  await expect(page.getByRole("region", { name: /Database/ })).toHaveCount(0);
});

test("the Database section reads on a phone", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await mockApi(page);
  await page.goto(`/story?id=${CLEAN.id}#database`);
  await expect(page.getByRole("region", { name: /Database/ })).toBeVisible();
  await shoot(page, "story-database-phone");
});

test("a suggestion from the nightly re-check is shown, and marked done", async ({ page }) => {
  await mockApi(page);
  const detail = DETAILS[CLEAN.id];
  const settled: unknown[] = [];
  await page.route(`${API}/suggestions/**`, async (route) => {
    settled.push(route.request().postDataJSON());
    await route.fulfill({ json: { settled: true } });
  });
  await page.route(`${API}/stories/${CLEAN.id}`, (route) =>
    route.fulfill({
      json: {
        ...detail,
        suggestions: [
          {
            id: 7,
            kind: "correction",
            connection: "hall",
            query: "q_7a1c0e3b9d2f4e62",
            found: "2026-11-28T02:00:00Z",
            detail:
              "q_7a1c0e3b9d2f4e62 reads votes: its rows changed since the story was published, so a claim resting on it may no longer hold",
          },
        ],
      },
    }),
  );
  await page.goto(`/story?id=${CLEAN.id}#suggested`);
  const box = page.getByRole("region", { name: "Suggested by the nightly re-check" });
  await expect(box).toContainText("Correction suggested");
  await expect(box).toContainText("its rows changed since the story was published");
  await shoot(page, "story-suggested");
  await box.getByRole("button", { name: "Mark done" }).click();
  await expect(page.getByText("Marked done.")).toBeVisible();
  expect(settled).toEqual([{ how: "done" }]);
  await expect(box).toHaveCount(0);
});
