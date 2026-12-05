import { expect, type Page, test } from "@playwright/test";
import type { ConnectionCheck, SettingField, Settings } from "../src/lib/api-types";
import { API, mockApi, shoot } from "./mock-api";

/** Never in any answer: the page must never be able to show it. */
const NEVER = "sk-ant-api03-NEVERSHOWN";

function field(over: Partial<SettingField> & { key: string; label: string }): SettingField {
  return {
    help: "One line on what it's for.",
    secret: false,
    kind: "text",
    options: null,
    value: null,
    hint: null,
    source: null,
    ...over,
  };
}

function settings(backend: "claude_code" | "litellm" = "claude_code"): Settings {
  return {
    groups: [
      {
        id: "model",
        label: "Model",
        fields: [
          field({
            key: "NEWSROOM_MODEL_BACKEND",
            label: "Model access",
            help: "Claude Code runs on your own login, no key needed; an API key bills your provider account.",
            kind: "choice",
            options: [
              { value: "claude_code", label: "Claude Code (your login)" },
              { value: "litellm", label: "An API key" },
            ],
            value: backend,
            source: "saved",
          }),
          field({
            key: "NEWSROOM_SMALL_MODEL",
            label: "Small model",
            help: "Scout and desk editor. With Claude Code: haiku unless you name another.",
          }),
          field({
            key: "NEWSROOM_STRONG_MODEL",
            label: "Strong model",
            help: "Writer and verifier. With Claude Code: sonnet unless you name another.",
            value: "opus",
            source: "environment",
          }),
          field({
            key: "ANTHROPIC_API_KEY",
            label: "Anthropic API key",
            help: "Only with an API key. Any one provider is enough.",
            secret: true,
            kind: "secret",
            hint: "•••• 9876",
            source: "saved",
          }),
          field({
            key: "OPENAI_API_KEY",
            label: "OpenAI API key",
            help: "Only with an API key. Any one provider is enough.",
            secret: true,
            kind: "secret",
          }),
        ],
      },
      {
        id: "sources",
        label: "Sources",
        fields: [
          field({
            key: "X_BEARER_TOKEN",
            label: "X bearer token",
            help: "Reads the beat's watchlist on X. Pay per use, inside each beat's daily budget.",
            secret: true,
            kind: "secret",
            hint: "•••• 4321",
            source: "environment",
          }),
          field({
            key: "TAVILY_API_KEY",
            label: "Tavily API key",
            help: "Web search on full sweeps, inside each beat's daily search budget.",
            secret: true,
            kind: "secret",
            hint: "•••• 1234",
            source: "saved",
          }),
        ],
      },
      {
        id: "publishing",
        label: "Publishing",
        fields: [
          field({
            key: "NEWSROOM_SITE_URL",
            label: "Site address",
            help: "The published site's base URL, so links to stories are absolute.",
            kind: "url",
            value: "https://news.example.com",
            source: "saved",
          }),
          field({
            key: "WEBHOOK_URL",
            label: "Webhook address",
            help: "Approved stories are POSTed here as signed JSON. https only.",
            secret: true,
            kind: "secret",
          }),
          field({
            key: "WEBHOOK_SECRET",
            label: "Webhook secret",
            help: "Signs each delivery. At least 16 characters.",
            secret: true,
            kind: "secret",
          }),
        ],
      },
      {
        id: "memory",
        label: "Memory",
        fields: [
          field({
            key: "NEWSROOM_EMBEDDING_MODEL",
            label: "Embedding model",
            help: "Optional: meaning search in memory, through LiteLLM, e.g. ollama/nomic-embed-text (local) or openai/text-embedding-3-small (needs its key in the environment). Empty: off, and keyword search works as ever.",
          }),
          field({
            key: "NEWSROOM_UNCITED_X_MONTHS",
            label: "Trim uncited X posts after",
            help: "Optional, in months (1 to 120): an X post nothing used loses its text after this long, keeping its link and date. Empty: everything is kept.",
          }),
        ],
      },
    ],
    claude_code: { installed: true, path: "/usr/local/bin/claude" },
  };
}

async function mockSettings(
  page: Page,
  options: {
    start?: Settings;
    check?: ConnectionCheck;
    refuse?: string;
  } = {},
) {
  await mockApi(page, []);
  const sent: { path: string; body: unknown }[] = [];
  let current = options.start ?? settings();
  await page.route(`${API}/settings**`, async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (request.method() !== "POST") return route.fulfill({ json: current });
    const body = request.postDataJSON() as { values?: Record<string, string> };
    sent.push({ path, body });
    if (path.endsWith("/test-model")) {
      return route.fulfill({
        json: options.check ?? { ok: true, message: "Claude Code answered on your login (haiku)." },
      });
    }
    if (options.refuse) {
      return route.fulfill({ status: 422, json: { detail: options.refuse } });
    }
    // Saved: plain values show, a typed secret comes back as its hint, "" clears.
    const values = body.values ?? {};
    current = {
      ...current,
      groups: current.groups.map((group) => ({
        ...group,
        fields: group.fields.map((f) => {
          if (!(f.key in values)) return f;
          const value = values[f.key] ?? "";
          if (value === "") return { ...f, value: null, hint: null, source: null };
          if (f.secret) return { ...f, hint: `•••• ${value.slice(-4)}`, source: "saved" as const };
          return {
            ...f,
            value,
            source: f.source === "environment" ? f.source : ("saved" as const),
          };
        }),
      })),
    };
    return route.fulfill({ json: current });
  });
  return sent;
}

test("settings: three sections, secrets only as hints, environment notes", async ({ page }) => {
  await mockSettings(page);
  await page.goto("/");
  await page.getByRole("link", { name: "Settings", exact: true }).click();
  await expect(page).toHaveURL(/\/settings$/);
  await expect(page.getByRole("heading", { level: 1, name: "Settings" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Settings", exact: true })).toHaveAttribute(
    "data-active",
    "true",
  );
  for (const label of ["Model", "Sources", "Publishing"]) {
    await expect(page.getByRole("heading", { level: 2, name: label })).toBeVisible();
  }
  // Claude Code: API keys are hidden, model names are optional overrides.
  await expect(page.getByLabel("Anthropic API key", { exact: true })).toHaveCount(0);
  await expect(page.getByLabel("Small model", { exact: true })).toHaveAttribute(
    "placeholder",
    "haiku (default)",
  );
  await expect(page.getByText("Claude Code is installed")).toBeVisible();
  // Secrets: empty password inputs whose placeholder is the hint.
  const tavily = page.getByLabel("Tavily API key", { exact: true });
  await expect(tavily).toHaveAttribute("type", "password");
  await expect(tavily).toHaveValue("");
  await expect(tavily).toHaveAttribute("placeholder", "•••• 1234 saved");
  await expect(page.getByLabel("Webhook secret", { exact: true })).toHaveAttribute(
    "placeholder",
    "Not set",
  );
  // Set by the environment: said so, and no Clear for it.
  await expect(page.getByText("Set by your environment", { exact: false })).toHaveCount(2);
  await expect(page.getByRole("button", { name: "Clear X bearer token" })).toHaveCount(0);
  await expect(page.getByLabel("Site address", { exact: true })).toHaveValue(
    "https://news.example.com",
  );
  expect(await page.content()).not.toContain(NEVER);
  await shoot(page, "settings");
});

test("settings: Save sends only what changed, for its own section", async ({ page }) => {
  const sent = await mockSettings(page);
  await page.goto("/settings");
  const saveSources = page.getByRole("button", { name: "Save sources" });
  await expect(saveSources).toBeDisabled();
  await page.getByLabel("Tavily API key", { exact: true }).fill("tvly-new-key-5555");
  await page.getByLabel("Site address", { exact: true }).fill("https://news.example.com"); // unchanged
  await saveSources.click();
  await expect(page.getByText("Sources saved.")).toBeVisible();
  expect(sent).toEqual([
    { path: "/api/settings", body: { values: { TAVILY_API_KEY: "tvly-new-key-5555" } } },
  ]);
  // The field is empty again, its placeholder the new hint.
  await expect(page.getByLabel("Tavily API key", { exact: true })).toHaveValue("");
  await expect(page.getByLabel("Tavily API key", { exact: true })).toHaveAttribute(
    "placeholder",
    "•••• 5555 saved",
  );
  await expect(page.getByRole("button", { name: "Save publishing" })).toBeDisabled();
});

test("settings: switching to an API key shows the key fields and saves the choice", async ({
  page,
}) => {
  const sent = await mockSettings(page);
  await page.goto("/settings");
  await page.getByLabel("An API key", { exact: true }).check();
  await expect(page.getByLabel("Anthropic API key", { exact: true })).toBeVisible();
  await expect(page.getByLabel("Small model", { exact: true })).toHaveAttribute(
    "placeholder",
    "Required",
  );
  await expect(page.getByText("An API key also needs: Small model.")).toBeVisible();
  await expect(page.getByText("Claude Code is installed")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Test connection" })).toBeDisabled();
  await page.getByLabel("Small model", { exact: true }).fill("anthropic/claude-haiku-4-5");
  await page.getByRole("button", { name: "Save model" }).click();
  await expect(page.getByText("Model saved.")).toBeVisible();
  expect(sent[0]?.body).toEqual({
    values: {
      NEWSROOM_MODEL_BACKEND: "litellm",
      NEWSROOM_SMALL_MODEL: "anthropic/claude-haiku-4-5",
    },
  });
});

test("settings: Clear removes a saved secret", async ({ page }) => {
  const sent = await mockSettings(page);
  await page.goto("/settings");
  await page.getByRole("button", { name: "Clear Tavily API key" }).click();
  await expect(page.getByText("Tavily API key cleared.")).toBeVisible();
  expect(sent).toEqual([{ path: "/api/settings", body: { values: { TAVILY_API_KEY: "" } } }]);
  await expect(page.getByLabel("Tavily API key", { exact: true })).toHaveAttribute(
    "placeholder",
    "Not set",
  );
  await expect(page.getByRole("button", { name: "Clear Tavily API key" })).toHaveCount(0);
});

test("settings: a refused value shows its reason and keeps what was typed", async ({ page }) => {
  await mockSettings(page, {
    refuse: "Webhook address must be an https:// URL (http only for localhost)",
  });
  await page.goto("/settings");
  await page.getByLabel("Webhook address", { exact: true }).fill("http://hooks.example.com/in");
  await page.getByRole("button", { name: "Save publishing" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "Webhook address" })).toContainText(
    "must be an https:// URL",
  );
  await expect(page.getByLabel("Webhook address", { exact: true })).toHaveValue(
    "http://hooks.example.com/in",
  );
});

test("settings: Test connection shows the answer, good or bad", async ({ page }) => {
  const sent = await mockSettings(page);
  await page.goto("/settings");
  await page.getByRole("button", { name: "Test connection" }).click();
  await expect(page.getByText("Claude Code answered on your login (haiku).")).toBeVisible();
  expect(sent).toEqual([{ path: "/api/settings/test-model", body: {} }]);

  const failing = await page.context().newPage();
  await mockSettings(failing, {
    start: { ...settings(), claude_code: { installed: false, path: null } },
    check: {
      ok: false,
      message: "Claude Code isn't installed on this machine (no `claude` on the PATH).",
    },
  });
  await failing.goto("/settings");
  await expect(failing.getByText("Claude Code isn't installed. Get it from")).toBeVisible();
  await failing.getByRole("button", { name: "Test connection" }).click();
  await expect(failing.getByText("no `claude` on the PATH")).toBeVisible();
  await shoot(failing, "settings-claude-missing");
});

test("settings: loading and API-unreachable states", async ({ page }) => {
  await mockApi(page, []);
  let release: () => void = () => {};
  const held = new Promise<void>((done) => {
    release = done;
  });
  await page.route(`${API}/settings`, async (route) => {
    await held;
    await route.abort("connectionrefused");
  });
  await page.goto("/settings");
  await expect(page.getByRole("status", { name: "Loading" })).toBeVisible();
  release();
  await expect(page.getByText("Can't reach the desk API", { exact: true })).toBeVisible();
});

test("settings: phone width", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await mockSettings(page);
  await page.goto("/settings");
  await expect(page.getByRole("heading", { level: 2, name: "Publishing" })).toBeVisible();
  const width = await page.evaluate(() => document.documentElement.scrollWidth);
  expect(width).toBeLessThanOrEqual(390);
  await shoot(page, "settings-phone");
});

test("settings: Memory, and past coverage into a chosen beat", async ({ page }) => {
  // docs/memory.md Part 5 (#298): the embedding model and retention in their own section, and
  // a beat's past coverage imported from Settings at any time (ADR 0078)
  const sent = await mockSettings(page);
  const imported: { path: string; body: unknown }[] = [];
  await page.route(`${API}/beats/*/memory/import`, (route) => {
    const request = route.request();
    imported.push({ path: new URL(request.url()).pathname, body: request.postDataJSON() });
    return route.fulfill({ json: { imported: 12, problems: [] } });
  });
  await page.goto("/settings");
  const memory = page.getByRole("region", { name: "Memory" });
  await expect(memory.getByLabel("Embedding model")).toBeVisible();
  await memory.getByLabel("Trim uncited X posts after").fill("6");
  await memory.getByRole("button", { name: "Save" }).click();
  await expect.poll(() => sent.length).toBe(1);
  expect(sent[0]?.body).toEqual({ values: { NEWSROOM_UNCITED_X_MONTHS: "6" } });
  const past = page.getByRole("region", { name: "Past coverage" });
  await expect(past.getByLabel("Feed URL or folder")).toHaveCount(0); // a beat first
  await past.getByRole("combobox").click();
  await page.getByRole("option", { name: "City Hall" }).click();
  await past.getByLabel("Feed URL or folder").fill("https://cityhall.example/feed.xml");
  await past.getByRole("button", { name: "Import" }).click();
  await expect(past.getByText("Imported 12 stories")).toBeVisible();
  expect(imported).toEqual([
    {
      path: "/api/beats/city-hall/memory/import",
      body: { source: "https://cityhall.example/feed.xml" },
    },
  ]);
  await shoot(page, "settings-memory");
});

test("settings: past coverage with no beats, and when beats can't load", async ({ page }) => {
  // #318: the empty and error states of the Past coverage section (ADR 0078)
  await mockSettings(page);
  let failing = false;
  await page.route(`${API}/beats`, (route) =>
    failing
      ? route.fulfill({ status: 500, json: { detail: "the database is locked" } })
      : route.fulfill({ json: [] }),
  );
  await page.goto("/settings");
  const past = page.getByRole("region", { name: "Past coverage" });
  await expect(past.getByText("No beats yet.")).toBeVisible();
  await expect(past.getByRole("link", { name: "Add a beat" })).toHaveAttribute(
    "href",
    "/beats/new",
  );
  await expect(past.getByLabel("Feed URL or folder")).toHaveCount(0);
  await shoot(page, "settings-past-coverage-empty");
  failing = true;
  await page.reload();
  await expect(past.getByText("the database is locked")).toBeVisible();
  await expect(past.getByLabel("Feed URL or folder")).toHaveCount(0);
  await shoot(page, "settings-past-coverage-error");
  failing = false;
  await past.getByRole("button", { name: /try again/i }).click();
  await expect(past.getByText("No beats yet.")).toBeVisible();
});
