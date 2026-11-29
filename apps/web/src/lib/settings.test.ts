import { describe, expect, it } from "vitest";
import type { SettingField } from "./api-types";
import { backendOf, changes, isShown, missingModelNames, placeholderOf, startOf } from "./settings";

function field(over: Partial<SettingField>): SettingField {
  return {
    key: "NEWSROOM_SMALL_MODEL",
    label: "Small model",
    help: "",
    secret: false,
    kind: "text",
    options: null,
    value: null,
    hint: null,
    source: null,
    ...over,
  };
}

const BACKEND = field({ key: "NEWSROOM_MODEL_BACKEND", kind: "choice", value: null });
const SMALL = field({ key: "NEWSROOM_SMALL_MODEL", label: "Small model" });
const STRONG = field({ key: "NEWSROOM_STRONG_MODEL", label: "Strong model", value: "opus" });
const ANTHROPIC = field({
  key: "ANTHROPIC_API_KEY",
  secret: true,
  kind: "secret",
  hint: "•••• 1234",
  source: "saved",
});
const MODEL = [BACKEND, SMALL, STRONG, ANTHROPIC];

describe("backend", () => {
  it("is Claude Code unless litellm is saved or picked", () => {
    expect(backendOf(MODEL, {})).toBe("claude_code");
    expect(backendOf([{ ...BACKEND, value: "litellm" }], {})).toBe("litellm");
    expect(backendOf(MODEL, { NEWSROOM_MODEL_BACKEND: "litellm" })).toBe("litellm");
  });

  it("shows API keys only with the API-key backend", () => {
    expect(isShown(ANTHROPIC, "claude_code")).toBe(false);
    expect(isShown(ANTHROPIC, "litellm")).toBe(true);
    expect(isShown(SMALL, "claude_code")).toBe(true);
  });
});

describe("changes", () => {
  it("sends only typed secrets and changed plain values", () => {
    const drafts = { NEWSROOM_STRONG_MODEL: "opus", NEWSROOM_SMALL_MODEL: "haiku-2" };
    expect(changes(MODEL, drafts, "claude_code")).toEqual({ NEWSROOM_SMALL_MODEL: "haiku-2" });
    expect(changes(MODEL, { ANTHROPIC_API_KEY: "  " }, "litellm")).toEqual({});
    expect(changes(MODEL, { ANTHROPIC_API_KEY: "sk-new" }, "litellm")).toEqual({
      ANTHROPIC_API_KEY: "sk-new",
    });
  });

  it("clears a plain value emptied, and skips fields that aren't shown", () => {
    expect(changes(MODEL, { NEWSROOM_STRONG_MODEL: "" }, "claude_code")).toEqual({
      NEWSROOM_STRONG_MODEL: "",
    });
    expect(changes(MODEL, { ANTHROPIC_API_KEY: "sk-new" }, "claude_code")).toEqual({});
  });

  it("never starts a secret's input from anything", () => {
    expect(startOf(ANTHROPIC)).toBe("");
    expect(startOf(STRONG)).toBe("opus");
  });
});

describe("placeholders", () => {
  it("show a secret only as its hint", () => {
    expect(placeholderOf(ANTHROPIC, "litellm")).toBe("•••• 1234 saved");
    expect(placeholderOf({ ...ANTHROPIC, hint: null }, "litellm")).toBe("•••• saved");
    expect(placeholderOf({ ...ANTHROPIC, source: "environment" }, "litellm")).toBe("•••• 1234 set");
    expect(placeholderOf({ ...ANTHROPIC, source: null, hint: null }, "litellm")).toBe("Not set");
  });

  it("show the model defaults with Claude Code, and say they're needed with a key", () => {
    expect(placeholderOf(SMALL, "claude_code")).toBe("haiku (default)");
    expect(placeholderOf(STRONG, "claude_code")).toBe("sonnet (default)");
    expect(placeholderOf(SMALL, "litellm")).toBe("Required");
  });

  it("lists the model names an API key still needs", () => {
    expect(missingModelNames(MODEL, {})).toEqual(["Small model"]);
    expect(missingModelNames(MODEL, { NEWSROOM_SMALL_MODEL: "a/b" })).toEqual([]);
  });
});
