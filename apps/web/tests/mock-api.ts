import type { Page, Route } from "@playwright/test";
import type { StorySummary } from "../src/lib/api-types";
import {
  APPROVED,
  BEATS,
  BLOCKED,
  CLEAN,
  DETAILS,
  NOW,
  PUBLISHED,
  READY,
  STALE_WAITING,
  WAITING,
  YOURS,
} from "./fixtures/queue";

export const API = "http://127.0.0.1:8210/api";

export const ALL = [CLEAN, READY, BLOCKED, APPROVED, PUBLISHED];
/** The desk with stories waiting to be written too (auto-write off, ADR 0045). */
export const WITH_WAITING = [...ALL, WAITING, STALE_WAITING];
/** With a person's own story queued too (ADR 0046). */
export const WITH_YOURS = [...WITH_WAITING, YOURS];

/** The desk API, answered from fixtures with the clock on the fixtures' day; records the
 * actions the page sends. */
export async function mockApi(
  page: Page,
  stories: StorySummary[] = ALL,
  options: { refuseFirstApprove?: boolean; slowActions?: boolean } = {},
) {
  await page.clock.setFixedTime(NOW);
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
      const retract = url.pathname.match(/\/claims\/(\d+)\/retract$/);
      if (retract) {
        const position = Number(retract[1]);
        const id = url.pathname.split("/")[3] ?? "";
        const known = DETAILS[id]?.facts?.find((f) => f.position === position);
        const { reason } = request.postDataJSON() as { reason: string };
        return route.fulfill({
          json: {
            position,
            kind: "fact",
            entity: null,
            attribute: null,
            value: null,
            valid_at: "2026-11-24T14:00:00Z",
            superseded_by: null,
            history: [],
            ...known,
            state: "retracted",
            retracted: { at: NOW.toISOString(), by: "editor (web)", reason },
          },
        });
      }
      if (url.pathname.endsWith("/write")) {
        return route.fulfill({ status: 202, json: { status: "writing" } });
      }
      if (url.pathname.endsWith("/human-draft/check")) {
        posted.pop(); // checks run as the person types: only saves are actions
        const { body } = request.postDataJSON() as { body: string };
        const quotes = [...body.matchAll(/"([^"]{8,})"/g)].map((m) => m[1] ?? "");
        const known = (DETAILS[CLEAN.id]?.sources ?? []).map((s) => s.text ?? "").join(" ");
        const warnings = quotes
          .filter((q) => !known.includes(q))
          .map((q) => `quote "${q}" is not in the cited evidence`);
        return route.fulfill({ json: { warnings } });
      }
      if (url.pathname.endsWith("/human-draft")) {
        const id = url.pathname.split("/").at(-2) ?? "";
        const summary = DETAILS[id]?.summary;
        return route.fulfill({
          json: {
            summary: { ...summary, status: "queued", author: "human" },
            warnings: [],
            claims: 2,
            claims_listed: true,
          },
        });
      }
      return route.fulfill({
        json: approve
          ? { published: ["site_markdown"], failed: [], skipped: [], errors: {} }
          : { status: "rejected" },
      });
    }
    if (url.pathname === "/api/beats") return route.fulfill({ json: BEATS });
    // Needs you beyond stories (ADR 0072): nothing unless a test says otherwise.
    if (url.pathname === "/api/desk/needs") return route.fulfill({ json: [] });
    // The newsroom's databases (ADR 0068): none unless a test says otherwise.
    if (url.pathname === "/api/connections") return route.fulfill({ json: [] });
    // A beat's Data section (ADR 0069): no connection unless a test says otherwise.
    if (/^\/api\/beats\/[^/]+\/connections$/.test(url.pathname)) {
      return route.fulfill({ json: [] });
    }
    if (url.pathname === "/api/stories") {
      const status = url.searchParams.get("status");
      const beat = url.searchParams.get("beat");
      return route.fulfill({
        json: stories.filter(
          (s) => (status === "all" || s.status === status) && (!beat || s.beat === beat),
        ),
      });
    }
    const id = url.pathname.split("/").pop() ?? "";
    // A listed story without its own fixture reads as the clean story's body under its summary.
    const listed = stories.find((s) => s.id === id);
    const base = DETAILS[CLEAN.id];
    const detail = DETAILS[id] ?? (listed && base ? { ...base, summary: listed } : undefined);
    return detail
      ? route.fulfill({ json: detail })
      : route.fulfill({ status: 404, json: { detail: "no story" } });
  });
  return posted;
}

export async function shoot(page: Page, name: string) {
  await page.waitForTimeout(400); // glass settles after first paint
  await page.screenshot({ path: `screenshots/${name}.png`, fullPage: true });
}
