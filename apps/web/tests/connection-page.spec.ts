import { expect, type Page, test } from "@playwright/test";
import type {
  BeatConnectionAccess,
  ConnectionColumn,
  ConnectionDetail,
  ConnectionTable,
  DictionaryPage,
} from "../src/lib/api-types";
import { API, mockApi, shoot } from "./mock-api";

/** A connection's page (ADR 0069): its diagram, the owner's choices over it, its samples and the
 * beats that use it. Fictional city-hall data. */

function column(name: string, extra: Partial<ConnectionColumn> = {}): ConnectionColumn {
  return {
    name,
    type: "TEXT",
    nullable: true,
    primary_key: false,
    generated: false,
    state: "usable",
    ...extra,
  };
}

const ID = column("id", { type: "INTEGER", nullable: false, primary_key: true });

function start(): ConnectionDetail {
  const tables: ConnectionTable[] = [
    {
      name: "members",
      kind: "table",
      rows: 3,
      state: "usable",
      columns: [
        ID,
        column("name"),
        column("ward", { type: "INTEGER" }),
        column("email", { state: "off" }),
        column("phone", { state: "pending" }),
      ],
      foreign_keys: [],
    },
    {
      name: "votes",
      kind: "table",
      state: "usable",
      columns: [ID, column("title"), column("held_on", { type: "DATE" })],
      foreign_keys: [],
    },
    {
      name: "member_votes",
      kind: "table",
      state: "excluded",
      columns: [
        column("member_id", { type: "INTEGER", state: "hidden" }),
        column("vote_id", { type: "INTEGER", state: "hidden" }),
        column("choice", { state: "off" }),
      ],
      foreign_keys: [
        { columns: ["member_id"], table: "members", references: ["id"] },
        { columns: ["vote_id"], table: "votes", references: ["id"] },
      ],
    },
    {
      name: "vote_tallies",
      kind: "view",
      state: "hidden",
      reads: ["member_votes"],
      columns: [column("vote_id", { state: "hidden" }), column("n", { state: "hidden" })],
      foreign_keys: [],
    },
    {
      name: "wards",
      kind: "table",
      state: "pending",
      columns: [column("id", { state: "hidden" }), column("name", { state: "hidden" })],
      foreign_keys: [],
    },
  ];
  return {
    connection: {
      settings: { name: "hall", kind: "sqlite", path: "/data/city-hall.db" },
      where: "/data/city-hall.db",
      secret_saved: false,
      beats: ["city-hall"],
    },
    read: "2026-12-02T09:30:00+00:00",
    sampling: true,
    tables,
    broken_joins: ["members and votes can no longer be joined through member_votes"],
    notes: ["1 new name waits for review before it is used"],
    samples: {
      taken: "2026-12-02T09:35:00+00:00",
      columns: [
        {
          table: "members",
          column: "id",
          values: ["1", "2", "3"],
          more: false,
          min: "1",
          max: "3",
        },
        {
          table: "members",
          column: "name",
          values: ["Maria Alvarez", "Dev Okafor", "Lena Brooks"],
          more: false,
        },
        {
          table: "members",
          column: "ward",
          values: ["3", "5", "1"],
          more: false,
          min: "1",
          max: "5",
        },
        {
          table: "votes",
          column: "title",
          values: [],
          more: false,
          failed: "the query took longer than 10s",
        },
        {
          table: "votes",
          column: "held_on",
          values: ["2026-11-18", "2026-11-04"],
          more: false,
          min: "2026-11-04",
          max: "2026-11-18",
        },
      ],
    },
    beats: [{ beat: "city-hall", connection: "hall", usable: ["members", "votes"] }],
  };
}

function meanings(): DictionaryPage {
  return {
    dictionary: {
      connection: "hall",
      version: 4,
      tables: [
        {
          name: "members",
          description: "One row per council member",
          kind: "records",
          state: "confirmed",
          columns: [
            { name: "name", meaning: "the member's full name", state: "inferred" },
            {
              name: "ward",
              meaning: "a number",
              state: "inferred",
              flag: "two number columns; not sure which is the ward",
            },
            {
              name: "id",
              meaning: "member id",
              state: "confirmed",
              suggested: {
                meaning: "the member's id in the council's records",
                unit: "council id",
              },
            },
          ],
        },
      ],
    },
    review: ["members.ward", "members.id", "members.name"],
  };
}

/** The desk API for one connection, answering each change as the engine would, roughly. */
async function mockConnection(
  page: Page,
  options: {
    missing?: boolean;
    stale?: boolean;
    failDraft?: boolean;
    staleDraft?: boolean;
    failMeanings?: number;
    changes?: boolean;
  } = {},
) {
  let failMeanings = options.failMeanings ?? 0;
  await mockApi(page, []);
  let detail = start();
  if (options.changes) {
    detail = {
      ...detail,
      connection: { ...detail.connection, to_review: 3 },
      history: [
        {
          id: 3,
          found: "2026-11-27T10:00:00Z",
          changes: ["retyped column members.ward", "added column members.phone"],
        },
        { id: 2, found: "2026-11-26T10:00:00Z", changes: ["removed column votes.result"] },
        {
          id: 1,
          found: "2026-11-20T10:00:00Z",
          changes: ["added table wards"],
          reviewed: "2026-11-21T10:00:00Z",
        },
      ],
    };
  }
  let dictionary = meanings();
  let stale = options.stale ?? false;
  const sent: { action: string; body: Record<string, unknown> }[] = [];
  await page.route(`${API}/connections/**`, async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (options.missing)
      return route.fulfill({ status: 404, json: { detail: "no connection hall" } });
    if (request.method() === "GET") {
      if (path.endsWith("/dictionary") && failMeanings > 0) {
        failMeanings--;
        return route.fulfill({ status: 500, json: { detail: "boom" } });
      }
      return route.fulfill({ json: path.endsWith("/dictionary") ? dictionary : detail });
    }
    const action = path.split("/").pop() ?? "";
    const body = request.postDataJSON() as Record<string, unknown>;
    sent.push({ action, body });
    if (action === "meaning") {
      if (stale) {
        stale = false;
        dictionary = { ...dictionary, dictionary: { ...dictionary.dictionary, version: 5 } };
        return route.fulfill({
          status: 409,
          json: { detail: "hall: its dictionary changed since it was read: read it again" },
        });
      }
      const [table, column] = String(body.target).split(".");
      const tables = dictionary.dictionary.tables.map((t) =>
        t.name !== table
          ? t
          : {
              ...t,
              columns: t.columns.map((c) =>
                c.name !== column
                  ? c
                  : body.action === "accept"
                    ? { name: c.name, ...c.suggested, state: "confirmed" as const }
                    : body.action === "dismiss"
                      ? { ...c, suggested: undefined }
                      : {
                          name: c.name,
                          meaning: (body.meaning as string | undefined) ?? c.meaning,
                          state: "confirmed" as const,
                        },
              ),
            },
      );
      dictionary = {
        dictionary: {
          ...dictionary.dictionary,
          version: dictionary.dictionary.version + 1,
          tables,
        },
        review: dictionary.review.filter((r) => r !== body.target),
      };
      return route.fulfill({ json: dictionary });
    }
    if (action === "examples") {
      if (stale) {
        stale = false;
        dictionary = { ...dictionary, dictionary: { ...dictionary.dictionary, version: 7 } };
        return route.fulfill({
          status: 409,
          json: { detail: "hall: its dictionary changed since it was read: read it again" },
        });
      }
      if (String(body.sql ?? "").startsWith("DELETE")) {
        return route.fulfill({
          status: 422,
          json: { detail: "only a single SELECT can run: this is a DELETE" },
        });
      }
      const kept = dictionary.dictionary.examples ?? [];
      const examples =
        body.action === "add"
          ? [
              ...kept,
              {
                claim: body.claim as string,
                sql: body.sql as string,
                tables: ["votes"],
                reads: ["votes.title"],
              },
            ]
          : kept.filter((_, n) => n + 1 !== body.number);
      dictionary = {
        ...dictionary,
        dictionary: {
          ...dictionary.dictionary,
          version: dictionary.dictionary.version + 1,
          examples,
        },
      };
      return route.fulfill({ json: dictionary });
    }
    if (action === "reviewed") {
      const through = body.through as number;
      detail = {
        ...detail,
        connection: { ...detail.connection, to_review: 0 },
        history: (detail.history ?? []).map((c) =>
          c.id <= through && !c.reviewed ? { ...c, reviewed: "2026-11-28T09:00:00Z" } : c,
        ),
      };
      return route.fulfill({ json: detail });
    }
    if (action === "recheck") {
      detail = {
        ...detail,
        connection: {
          ...detail.connection,
          settings: { ...detail.connection.settings, recheck: body.on as boolean },
        },
      };
      return route.fulfill({ json: detail });
    }
    if (action === "reinterpret") {
      dictionary = { ...dictionary, notes: ["Left out by the model: votes"] };
      return route.fulfill({ json: dictionary });
    }
    if (action === "describe" && options.staleDraft) {
      dictionary = { ...dictionary, dictionary: { ...dictionary.dictionary, version: 9 } };
      return route.fulfill({
        status: 409,
        json: { detail: "hall: its dictionary changed since it was read: read it again" },
      });
    }
    if (action === "describe" && options.failDraft) {
      return route.fulfill({
        status: 502,
        json: { detail: "The model couldn't answer, so nothing changed; try again." },
      });
    }
    if (action === "describe") {
      dictionary = { ...dictionary, notes: ["Left out by the model: votes"] };
      return route.fulfill({ json: dictionary });
    }
    if (action === "sampling") detail = { ...detail, sampling: body.on as boolean };
    if (action === "table") {
      detail = {
        ...detail,
        tables: detail.tables.map((t) =>
          t.name === body.table ? { ...t, state: body.included ? "usable" : "excluded" } : t,
        ),
      };
    }
    if (action === "attach") {
      const access: BeatConnectionAccess = {
        beat: body.beat as string,
        connection: "hall",
        tables: (body.tables as string[] | undefined) ?? null,
        usable: (body.tables as string[] | undefined) ?? ["members", "votes"],
      };
      detail = { ...detail, beats: [...detail.beats, access] };
    }
    if (action === "check") detail = { ...detail, changes: [] };
    if (action === "detach") {
      detail = { ...detail, beats: detail.beats.filter((b) => b.beat !== body.beat) };
    }
    if (action === "include-all") {
      detail = {
        ...detail,
        tables: detail.tables.map((t) => ({
          ...t,
          state: "usable",
          columns: t.columns.map((c) => ({ ...c, state: "usable" })),
        })),
      };
    }
    return route.fulfill({ json: detail });
  });
  return sent;
}

test("connection page: its diagram, the owner's choices and the samples", async ({ page }) => {
  await mockConnection(page);
  await page.goto("/settings/connection?name=hall");
  await expect(page.getByRole("heading", { level: 1, name: "hall" })).toBeVisible();
  await expect(page.getByText("Reads /data/city-hall.db, read-only")).toBeVisible();
  await expect(page.getByRole("figure", { name: /Diagram of 5 tables/ })).toBeVisible();
  await expect(
    page.getByText("Members and votes can no longer be joined through member_votes."),
  ).toBeVisible();
  await expect(page.getByText("Excluded: never sampled or queried")).toBeVisible();
  await expect(page.getByText("Not usable: it reads something excluded or off")).toBeVisible();
  // Choosing a table in the diagram opens its switches and samples
  await page.locator(".react-flow__node").filter({ hasText: "members" }).first().click();
  await expect(page.getByText("Maria Alvarez, Dev Okafor, Lena Brooks")).toBeVisible();
  await expect(page.getByText("Off: never sampled or queried")).toBeVisible();
  await expect(page.getByRole("checkbox", { name: "Sample members.email" })).not.toBeChecked();
  await shoot(page, "connection-page");
});

test("connection page: the owner's choices are sent as made", async ({ page }) => {
  const sent = await mockConnection(page);
  await page.goto("/settings/connection?name=hall");
  await page.getByRole("button", { name: /^members Usable/ }).click();
  await page.getByRole("checkbox", { name: "Sample members.email" }).click();
  await expect
    .poll(() => sent.at(-1))
    .toEqual({
      action: "column",
      body: { column: "members.email", on: true },
    });
  await page.getByRole("checkbox", { name: "Include member_votes" }).click();
  await expect
    .poll(() => sent.at(-1))
    .toEqual({
      action: "table",
      body: { table: "member_votes", included: true },
    });
  // A new table is reviewed, not switched
  await page.getByRole("button", { name: "Include", exact: true }).click();
  await expect
    .poll(() => sent.at(-1))
    .toEqual({
      action: "table",
      body: { table: "wards", included: true },
    });
  await page.getByRole("checkbox", { name: "Sample this connection" }).click();
  await expect.poll(() => sent.at(-1)).toEqual({ action: "sampling", body: { on: false } });
  await expect(page.getByRole("button", { name: "Take samples" })).toBeDisabled();
  await page.getByRole("button", { name: "Check structure" }).click();
  await expect(page.getByText("No changes since the last check.")).toBeVisible();
});

test("connection page: a beat is let in to only some tables", async ({ page }) => {
  const sent = await mockConnection(page);
  await page.goto("/settings/connection?name=hall");
  await expect(page.getByText("Everything usable on it · reads members, votes")).toBeVisible();
  await page.getByRole("combobox", { name: "Let a beat use it" }).click();
  await page.getByRole("option", { name: "Transit" }).click();
  await page.getByRole("radio", { name: "Only some tables" }).click();
  await expect(page.getByRole("button", { name: "Attach" })).toBeDisabled();
  await page
    .getByRole("form", { name: "Attach a beat" })
    .getByRole("checkbox", { name: "votes" })
    .click();
  await page.getByRole("button", { name: "Attach" }).click();
  await expect
    .poll(() => sent.at(-1))
    .toEqual({
      action: "attach",
      body: { beat: "transit", tables: ["votes"] },
    });
  await expect(page.getByText("Chose votes · reads votes")).toBeVisible();
  await shoot(page, "connection-page-beats");
});

test("connection page: none chosen, and one that isn't there", async ({ page }) => {
  await mockConnection(page, { missing: true });
  await page.goto("/settings/connection");
  await expect(page.getByText("No connection chosen.")).toBeVisible();
  await page.goto("/settings/connection?name=hall");
  await expect(page.getByText("no connection hall")).toBeVisible();
});

test("connection page: a new column is reviewed, and a failed sample says why", async ({
  page,
}) => {
  const sent = await mockConnection(page);
  await page.goto("/settings/connection?name=hall");
  await page.getByRole("button", { name: /^members Usable/ }).click();
  await page.getByRole("button", { name: "Keep it off" }).click();
  await expect
    .poll(() => sent.at(-1))
    .toEqual({
      action: "column",
      body: { column: "members.phone", on: false },
    });
  await page.getByRole("button", { name: "Use it" }).click();
  await expect
    .poll(() => sent.at(-1))
    .toEqual({
      action: "column",
      body: { column: "members.phone", on: true },
    });
  await page.getByRole("button", { name: /^votes/ }).click();
  await expect(page.getByText("Couldn't be sampled: the query took longer than 10s")).toBeVisible();
  await page.getByRole("button", { name: "Take samples" }).click();
  await expect.poll(() => sent.at(-1)).toEqual({ action: "sample", body: {} });
});

test("connection page: turning everything back on and detaching ask first", async ({ page }) => {
  const sent = await mockConnection(page);
  await page.goto("/settings/connection?name=hall");
  await page.getByRole("button", { name: "Turn everything back on" }).click();
  // email and member_votes.choice, the excluded bridge, and the two waiting names
  const confirm = page.getByRole("button", {
    name: "Turn 2 columns and 1 table and 2 new names back on",
  });
  await expect(confirm).toBeVisible();
  await page.getByRole("button", { name: "Keep my choices" }).click();
  expect(sent).toEqual([]);
  await page.getByRole("button", { name: "Turn everything back on" }).click();
  await confirm.click();
  await expect.poll(() => sent.at(-1)).toEqual({ action: "include-all", body: {} });
  await expect(page.getByText("Excluded: never sampled or queried")).toHaveCount(0);

  await page.getByRole("button", { name: "Stop City Hall using it" }).click();
  await page.getByRole("button", { name: "Keep it" }).click();
  expect(sent.at(-1)?.action).toBe("include-all");
  await page.getByRole("button", { name: "Stop City Hall using it" }).click();
  await page.getByRole("button", { name: "Detach City Hall?" }).click();
  await expect.poll(() => sent.at(-1)).toEqual({ action: "detach", body: { beat: "city-hall" } });
  await expect(page.getByText("No beat uses it yet.")).toBeVisible();
});

test("connection page: meanings, drafted and confirmed, flagged first", async ({ page }) => {
  const sent = await mockConnection(page);
  await page.goto("/settings/connection?name=hall");
  const section = page.getByRole("region", { name: /Meanings/ });
  await expect(section.getByText("3 to review")).toBeVisible();
  await expect(section.getByRole("button", { name: "members.ward" })).toBeVisible();
  await section.getByRole("button", { name: "members.ward" }).click();
  await expect(page.getByText("? two number columns; not sure which is the ward")).toBeVisible();
  await expect(page.getByText("a number (drafted, not yet confirmed)")).toBeAttached();
  await shoot(page, "connection-page-meanings");

  // Edit: every field is sent, from the version read
  await page.getByRole("button", { name: "Edit what members.ward means" }).click();
  await page.getByRole("textbox", { name: "Meaning" }).fill("council ward the member represents");
  await page.getByRole("button", { name: "Save as mine" }).click();
  await expect
    .poll(() => sent.at(-1))
    .toEqual({
      action: "meaning",
      body: {
        target: "members.ward",
        version: 4,
        action: "edit",
        meaning: "council ward the member represents",
        unit: null,
        null_means: null,
      },
    });
  await page.getByRole("button", { name: "Confirm what members.name means" }).click();
  await expect
    .poll(() => sent.at(-1)?.body)
    .toEqual({ target: "members.name", version: 5, action: "confirm" });
  await expect(
    page.getByText("Suggested: the member's id in the council's records; unit: council id"),
  ).toBeVisible(); // everything Accept would confirm
  await page.getByRole("button", { name: "Accept" }).click();
  await expect
    .poll(() => sent.at(-1)?.body)
    .toEqual({ target: "members.id", version: 6, action: "accept" });
  await expect(page.getByText("the member's id in the council's records")).toBeVisible();

  await section.getByRole("button", { name: "Draft meanings" }).click();
  await expect.poll(() => sent.at(-1)?.action).toBe("describe");
  await expect(section.getByText("Left out by the model: votes.")).toBeVisible();
});

test("connection page: a meaning changed since it was read is said, never overwritten", async ({
  page,
}) => {
  const sent = await mockConnection(page, { stale: true });
  await page.goto("/settings/connection?name=hall");
  await page
    .getByRole("region", { name: /Meanings/ })
    .getByRole("button", { name: "members.ward" })
    .click();
  await page.getByRole("button", { name: "Edit what members.ward means" }).click();
  await page.getByRole("textbox", { name: "Meaning" }).fill("council ward");
  await page.getByRole("button", { name: "Save as mine" }).click();
  await expect(page.getByText(/changed the meanings since you opened them/)).toBeVisible();
  // The form closed with the read again: nothing typed goes over the newer save unseen
  await expect(page.getByRole("textbox", { name: "Meaning" })).toHaveCount(0);
  await page.getByRole("button", { name: "Confirm what members.name means" }).click();
  await expect.poll(() => sent.at(-1)?.body).toMatchObject({ version: 5, action: "confirm" });
});

test("connection page: a table's meaning, keeping mine, and what fails", async ({ page }) => {
  const sent = await mockConnection(page, { failDraft: true, failMeanings: 1 });
  await page.goto("/settings/connection?name=hall");
  const section = page.getByRole("region", { name: /Meanings/ });
  await expect(section.getByText("The meanings couldn't be read")).toBeVisible();
  await section.getByRole("button", { name: "Try again" }).click();
  await expect(section.getByText("3 to review")).toBeVisible();
  await section.getByRole("button", { name: "Draft meanings" }).click();
  await expect(page.getByText("The model couldn't answer, so nothing changed")).toBeVisible();

  await section.getByRole("button", { name: "members.ward" }).click();
  await page.getByRole("button", { name: "Keep mine" }).click();
  await expect
    .poll(() => sent.at(-1)?.body)
    .toEqual({ target: "members.id", version: 4, action: "dismiss" });
  await page.getByRole("button", { name: "Edit what members holds" }).click();
  await page.getByLabel("What one row is").fill("One row per sitting council member");
  await page.getByRole("combobox", { name: "Kind" }).click();
  await page.getByRole("option", { name: "Changing state: true as of now" }).click();
  await page.getByRole("button", { name: "Save as mine" }).click();
  await expect
    .poll(() => sent.at(-1)?.body)
    .toEqual({
      target: "members",
      version: 5,
      action: "edit",
      description: "One row per sitting council member",
      kind: "state",
    });
});

test("connection page: a draft that met a newer save reads the meanings again", async ({
  page,
}) => {
  const sent = await mockConnection(page, { staleDraft: true });
  await page.goto("/settings/connection?name=hall");
  const section = page.getByRole("region", { name: /Meanings/ });
  await section.getByRole("button", { name: "Draft meanings" }).click();
  await expect(page.getByText(/changed since it was read/)).toBeVisible();
  await section.getByRole("button", { name: "members.ward" }).click();
  await page.getByRole("button", { name: "Confirm what members.name means" }).click();
  await expect.poll(() => sent.at(-1)?.body).toMatchObject({ version: 9, action: "confirm" });
});

test("connection page: example claims are added, refused with why, and removed", async ({
  page,
}) => {
  const sent = await mockConnection(page);
  await page.goto("/settings/connection?name=hall");
  const section = page.getByRole("region", { name: /Example claims/ });
  await expect(section.getByText("No examples yet.")).toBeVisible();
  const add = section.getByRole("button", { name: "Add example" });
  await expect(add).toBeDisabled(); // a claim and its query, both
  await section.getByRole("textbox", { name: "Claim" }).fill("The parks vote passed.");
  await section
    .getByRole("textbox", { name: "The query that checks it" })
    .fill("SELECT v.title, v.result FROM votes v WHERE v.title = 'Parks'");
  await add.click();
  await expect
    .poll(() => sent.at(-1))
    .toEqual({
      action: "examples",
      body: {
        action: "add",
        version: 4,
        claim: "The parks vote passed.",
        sql: "SELECT v.title, v.result FROM votes v WHERE v.title = 'Parks'",
      },
    });
  await expect(section.getByText("The parks vote passed.")).toBeVisible();
  await expect(section.getByRole("textbox", { name: "Claim" })).toHaveValue("");
  // One the checker refuses says why, and keeps what was typed
  await section.getByRole("textbox", { name: "Claim" }).fill("Wipe the votes");
  await section
    .getByRole("textbox", { name: "The query that checks it" })
    .fill("DELETE FROM votes");
  await add.click();
  await expect(page.getByText("only a single SELECT can run")).toBeVisible();
  await expect(section.getByRole("textbox", { name: "Claim" })).toHaveValue("Wipe the votes");
  await section.scrollIntoViewIfNeeded();
  await shoot(page, "connection-page-examples");
  await section
    .getByRole("button", { name: 'Remove the example "The parks vote passed."' })
    .click();
  await expect.poll(() => sent.at(-1)?.body).toEqual({ action: "remove", version: 5, number: 1 });
  await expect(section.getByText("No examples yet.")).toBeVisible();
});

test("connection page: an example saved over a newer save is said and read again", async ({
  page,
}) => {
  await mockConnection(page, { stale: true });
  await page.goto("/settings/connection?name=hall");
  const section = page.getByRole("region", { name: /Example claims/ });
  await section.getByRole("textbox", { name: "Claim" }).fill("The parks vote passed.");
  await section
    .getByRole("textbox", { name: "The query that checks it" })
    .fill("SELECT v.title FROM votes v");
  await section.getByRole("button", { name: "Add example" }).click();
  await expect(page.getByText(/changed this connection's dictionary/)).toBeVisible();
});

test("connection page: schema changes are listed, reinterpreted and marked reviewed", async ({
  page,
}) => {
  const sent = await mockConnection(page, { changes: true });
  await page.goto("/settings/connection?name=hall");
  const section = page.getByRole("region", { name: /Schema changes/ });
  await expect(section.getByText("3 to review")).toBeVisible();
  await expect(section.getByText("retyped column members.ward")).toBeVisible();
  await expect(section.getByText("removed column votes.result")).toBeVisible();
  await expect(section.getByText("added table wards")).toBeHidden(); // reviewed: folded away
  await section.scrollIntoViewIfNeeded();
  await shoot(page, "connection-page-changes");
  await section.getByRole("button", { name: "Reinterpret" }).click();
  await expect.poll(() => sent.at(-1)?.action).toBe("reinterpret");
  await expect(page.getByText("Left out by the model: votes").first()).toBeVisible();
  await section.getByRole("button", { name: "Mark reviewed" }).click();
  // Only what was shown: the newest change on screen
  await expect.poll(() => sent.at(-1)).toEqual({ action: "reviewed", body: { through: 3 } });
  await expect(section.getByRole("button", { name: "Mark reviewed" })).toHaveCount(0);
  await section.getByText("Reviewed (3)").click();
  await expect(section.getByText("added table wards")).toBeVisible();
});

test("connection page: a connection with no changes says so", async ({ page }) => {
  await mockConnection(page);
  await page.goto("/settings/connection?name=hall");
  await expect(
    page
      .getByRole("region", { name: /Schema changes/ })
      .getByText("No changes since its structure was first read."),
  ).toBeVisible();
});

test("connection page: the nightly re-check is off until switched on", async ({ page }) => {
  const sent = await mockConnection(page);
  await page.goto("/settings/connection?name=hall");
  const nightly = page.getByRole("checkbox", { name: "Re-check nightly" });
  await expect(nightly).not.toBeChecked();
  await nightly.click();
  await expect.poll(() => sent.at(-1)).toEqual({ action: "recheck", body: { on: true } });
  await expect(nightly).toBeChecked();
});
