/**
 * The Settings page's rules (ADR 0037), kept out of the components so they're tested. The API
 * never sends a secret's value, so a secret's input starts empty and a change is whatever the
 * person types; clearing one is its own action.
 */
import type { SettingField } from "@/lib/api-types";

export type Backend = "claude_code" | "litellm";

export const BACKEND_KEY = "NEWSROOM_MODEL_BACKEND";
const MODEL_NAMES: Record<string, string> = {
  NEWSROOM_SMALL_MODEL: "haiku",
  NEWSROOM_STRONG_MODEL: "sonnet",
};
/** Shown only when the models run on an API key. */
const API_KEY_ONLY = new Set(["ANTHROPIC_API_KEY", "OPENAI_API_KEY"]);

/** What a person has typed or picked, by key, not yet saved. */
export type Drafts = Record<string, string>;

/** The backend as it would be saved: the person's pick, else the setting, else the default. */
export function backendOf(fields: SettingField[], drafts: Drafts): Backend {
  const picked = drafts[BACKEND_KEY] ?? fields.find((f) => f.key === BACKEND_KEY)?.value;
  return picked === "litellm" ? "litellm" : "claude_code";
}

export function isShown(field: SettingField, backend: Backend): boolean {
  return backend === "litellm" || !API_KEY_ONLY.has(field.key);
}

/** The value an input starts from: a secret's is always empty (it's never sent). */
export function startOf(field: SettingField): string {
  return field.secret ? "" : (field.value ?? "");
}

/** Only what changed among the fields shown: a typed secret, or a different plain value
 * (empty clears it). */
export function changes(fields: SettingField[], drafts: Drafts, backend: Backend): Drafts {
  const out: Drafts = {};
  for (const field of fields) {
    if (!isShown(field, backend)) continue;
    const draft = drafts[field.key];
    if (draft === undefined) continue;
    if (field.secret ? draft.trim() !== "" : draft.trim() !== startOf(field).trim()) {
      out[field.key] = draft;
    }
  }
  return out;
}

/** The input's placeholder: what's saved, shown only as its hint, or the default it falls to. */
export function placeholderOf(field: SettingField, backend: Backend): string {
  if (field.secret) {
    if (field.source === null) return "Not set";
    const shown = field.hint ?? "••••";
    return field.source === "environment" ? `${shown} set` : `${shown} saved`;
  }
  const fallback = MODEL_NAMES[field.key];
  if (fallback) return backend === "claude_code" ? `${fallback} (default)` : "Required";
  if (field.kind === "url") return "https://";
  return "";
}

/** Which of the model names still need a value before the API-key backend can run. */
export function missingModelNames(fields: SettingField[], drafts: Drafts): string[] {
  return fields
    .filter((f) => f.key in MODEL_NAMES)
    .filter((f) => (drafts[f.key] ?? f.value ?? "").trim() === "")
    .map((f) => f.label);
}
