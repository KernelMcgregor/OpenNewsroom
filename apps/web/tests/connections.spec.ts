import { expect, type Page, test } from "@playwright/test";
import type {
  DatabaseCheck,
  DatabaseConnection,
  DatabaseConnectionAdd,
} from "../src/lib/api-types";
import { API, mockApi, shoot } from "./mock-api";

/** Connections on Settings (ADR 0068): listed, added, tested, changed and removed. */

const NEVER = "hunter2-never-shown";

async function mockConnections(page: Page, start: DatabaseConnection[] = []) {
  await mockApi(page, []);
  await page.route(`${API}/settings`, (route) =>
    route.fulfill({ json: { groups: [], claude_code: { installed: true, path: null } } }),
  );
  const sent: { path: string; body: DatabaseConnectionAdd | Record<string, never> }[] = [];
  let connections = [...start];
  const ok: DatabaseCheck = { ok: true, problems: [], tables: ["bouts", "fighters"], notes: [] };
  const unsafe: DatabaseCheck = {
    ok: false,
    problems: ["the user is a superuser"],
    tables: ["public.fighters"],
    notes: [],
  };
  await page.route(`${API}/connections**`, async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (request.method() !== "POST") return route.fulfill({ json: connections });
    const body = request.postDataJSON();
    sent.push({ path, body });
    if (path.endsWith("/test")) {
      return route.fulfill({ json: path.includes("ufc") ? unsafe : ok });
    }
    if (path.endsWith("/remove")) {
      connections = connections.filter((c) => !path.includes(`/${c.settings.name}/`));
      return route.fulfill({ json: { removed: true } });
    }
    const add = body as DatabaseConnectionAdd;
    const settings = add.settings;
    const where =
      settings.kind === "sqlite"
        ? (settings.path ?? "")
        : `${settings.user}@${settings.host}:5432/${settings.database}`;
    const connection = { settings, where, secret_saved: settings.kind === "postgres", beats: [] };
    connections = [...connections.filter((c) => c.settings.name !== settings.name), connection];
    return route.fulfill({
      json: {
        connection,
        check: settings.kind === "sqlite" ? ok : unsafe,
        ...(settings.kind === "postgres"
          ? { role_sql: `CREATE ROLE "${settings.user}" LOGIN;\nGRANT SELECT ...;` }
          : {}),
      },
    });
  });
  return sent;
}

test("connections: none yet, then a SQLite file added and tested", async ({ page }) => {
  const sent = await mockConnections(page);
  await page.goto("/settings");
  await expect(page.getByRole("heading", { level: 2, name: "Connections" })).toBeVisible();
  await expect(page.getByText("No connections yet.")).toBeVisible();
  await page.getByRole("button", { name: "Add a connection" }).click();
  await page.getByLabel("Name").fill("mma");
  await page.getByLabel("File", { exact: true }).fill("/data/mma.db");
  await page.getByRole("button", { name: "Save and test" }).click();
  await expect(page.getByText("Connected, read-only · sees 2 tables")).toBeVisible();
  expect(sent[0]?.body).toEqual({
    settings: { name: "mma", kind: "sqlite", path: "/data/mma.db" },
  });
  await shoot(page, "settings-connections");
});

test("connections: a Postgres password is sent once and never shown", async ({ page }) => {
  const sent = await mockConnections(page);
  await page.goto("/settings");
  await page.getByRole("button", { name: "Add a connection" }).click();
  await page.getByLabel("Name").fill("ufc");
  await page.getByLabel("Postgres").check();
  await page.getByLabel("Host", { exact: true }).fill("db.example");
  await page.getByLabel("Database", { exact: true }).fill("ufc");
  await page.getByLabel("User", { exact: true }).fill("newsroom_reader");
  const password = page.getByLabel("Password", { exact: true });
  await expect(password).toHaveAttribute("type", "password");
  await expect(password).toHaveAttribute("autocomplete", "new-password");
  await shoot(page, "settings-connections-form");
  await password.fill(NEVER);
  await page.getByRole("button", { name: "Save and test" }).click();
  await expect(page.getByText("Not safe to use yet")).toBeVisible();
  await expect(page.getByText("the user is a superuser")).toBeVisible();
  await expect(page.getByText('CREATE ROLE "newsroom_reader" LOGIN;')).toBeVisible();
  expect((sent[0]?.body as DatabaseConnectionAdd | undefined)?.secret).toBe(NEVER);
  expect(await page.content()).not.toContain(NEVER);
  // Changing it later: the password starts blank, and blank keeps the saved one.
  await page.getByRole("button", { name: "Change" }).click();
  await expect(page.getByLabel("Password", { exact: true })).toHaveValue("");
  await page.getByLabel("Database", { exact: true }).fill("ufc2");
  await page.getByRole("button", { name: "Save and test" }).click();
  await expect(page.getByText("ufc saved.").last()).toBeVisible();
  expect((sent.at(-1)?.body as DatabaseConnectionAdd | undefined)?.secret).toBeNull();
  await shoot(page, "settings-connections-postgres");
});

test("connections: a draft that lacks something says so before saving", async ({ page }) => {
  await mockConnections(page);
  await page.goto("/settings");
  await page.getByRole("button", { name: "Add a connection" }).click();
  await page.getByLabel("Name").fill("Bad Name");
  await expect(page.getByText("Name it with a-z")).toBeVisible();
  await expect(page.getByRole("button", { name: "Save and test" })).toBeDisabled();
});

test("connections: removing one asks first, then forgets it", async ({ page }) => {
  const start: DatabaseConnection[] = [
    {
      settings: { name: "mma", kind: "sqlite", path: "/data/mma.db" },
      where: "/data/mma.db",
      secret_saved: false,
      beats: [],
    },
  ];
  await mockConnections(page, start);
  await page.goto("/settings");
  await page.getByRole("button", { name: "Test" }).click();
  await expect(page.getByText("Connected, read-only")).toBeVisible();
  await page.getByRole("button", { name: "Remove mma", exact: true }).click();
  await page.getByRole("button", { name: "Keep it" }).click(); // backs out
  await expect(page.getByRole("button", { name: "Remove mma", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Remove mma", exact: true }).click();
  await page.getByRole("button", { name: "Remove mma and its saved password" }).click();
  await expect(page.getByText("No connections yet.")).toBeVisible();
});

test("connections: each Change opens that connection, and a new one can't take its name", async ({
  page,
}) => {
  const start: DatabaseConnection[] = [
    {
      settings: { name: "mma", kind: "sqlite", path: "/data/mma.db" },
      where: "/data/mma.db",
      secret_saved: false,
      beats: [],
    },
    {
      settings: { name: "nfl", kind: "sqlite", path: "/data/nfl.db" },
      where: "/data/nfl.db",
      secret_saved: false,
      beats: [],
    },
  ];
  await mockConnections(page, start);
  await page.goto("/settings");
  await page.getByRole("button", { name: "Change" }).first().click();
  await expect(page.getByLabel("File", { exact: true })).toHaveValue("/data/mma.db");
  await page.getByRole("button", { name: "Change" }).last().click();
  await expect(page.getByLabel("File", { exact: true })).toHaveValue("/data/nfl.db");
  await page.getByRole("button", { name: "Cancel" }).click();
  await page.getByRole("button", { name: "Add a connection" }).click();
  await page.getByLabel("Name").fill("mma");
  await expect(page.getByText("There's already a connection named mma")).toBeVisible();
  await expect(page.getByRole("button", { name: "Save and test" })).toBeDisabled();
});

test("connections: removing one keeps a form being typed in", async ({ page }) => {
  const start: DatabaseConnection[] = [
    {
      settings: { name: "mma", kind: "sqlite", path: "/data/mma.db" },
      where: "/data/mma.db",
      secret_saved: false,
      beats: [],
    },
  ];
  await mockConnections(page, start);
  await page.goto("/settings");
  await page.getByRole("button", { name: "Add a connection" }).click();
  await page.getByLabel("Name").fill("nfl");
  await page.getByRole("button", { name: "Remove mma", exact: true }).click();
  await page.getByRole("button", { name: "Remove mma and its saved password" }).click();
  await expect(page.getByRole("button", { name: "Remove mma", exact: true })).toHaveCount(0);
  await expect(page.getByLabel("Name")).toHaveValue("nfl");
});

test("connections: removing the one being changed closes its form", async ({ page }) => {
  const start: DatabaseConnection[] = [
    {
      settings: { name: "mma", kind: "sqlite", path: "/data/mma.db" },
      where: "/data/mma.db",
      secret_saved: false,
      beats: [],
    },
  ];
  await mockConnections(page, start);
  await page.goto("/settings");
  await page.getByRole("button", { name: "Change" }).click();
  await expect(page.getByRole("form", { name: "Change mma" })).toBeVisible();
  await page.getByRole("button", { name: "Remove mma", exact: true }).click();
  await page.getByRole("button", { name: "Remove mma and its saved password" }).click();
  await expect(page.getByRole("form", { name: "Change mma" })).toHaveCount(0);
});
