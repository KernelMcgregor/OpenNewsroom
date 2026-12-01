/** Database connections on the Settings page (ADR 0068), as the desk API serves them. */
import type { DatabaseConnectionAdd, DatabaseConnectionSettings } from "@/lib/api-types";

export interface ConnectionDraft {
  name: string;
  kind: "sqlite" | "postgres";
  path: string;
  byUrl: boolean;
  host: string;
  port: string;
  database: string;
  user: string;
  /** kept as saved (set with `newsroom connect --sslmode`), never dropped by a change */
  sslmode?: DatabaseConnectionSettings["sslmode"];
  /** a password or URL as typed; blank keeps a saved one when saving again */
  secret: string;
}

export const EMPTY_DRAFT: ConnectionDraft = {
  name: "",
  kind: "sqlite",
  path: "",
  byUrl: false,
  host: "",
  port: "",
  database: "",
  user: "",
  secret: "",
};

const NAME = /^[a-z][a-z0-9_]{0,39}$/;

/** Why the draft can't be saved yet, or null. The API checks everything again. `taken`: the
 * names a new connection can't have, since saving one would replace that connection. */
export function draftProblem(
  draft: ConnectionDraft,
  taken: string[] = [],
  saved = false,
): string | null {
  if (!NAME.test(draft.name.trim()))
    return "Name it with a-z, 0-9 and _, starting with a letter, like mma.";
  if (taken.includes(draft.name.trim()))
    return `There's already a connection named ${draft.name.trim()}: change that one instead.`;
  if (draft.kind === "sqlite") return draft.path.trim() ? null : "Give the database file's path.";
  if (draft.byUrl) {
    const url = draft.secret.trim();
    if (!url && !saved) return "Give the connection URL.";
    if (url && !/^postgres(ql)?:\/\//.test(url)) return "The URL starts postgresql://.";
    return null;
  }
  const missing = (["host", "database", "user"] as const).filter((k) => !draft[k].trim());
  if (missing.length) return `Give the database's ${missing.join(", ")}.`;
  const port = draft.port.trim();
  if (port && !(/^\d+$/.test(port) && Number(port) >= 1 && Number(port) <= 65535))
    return "The port is a number from 1 to 65535.";
  return null;
}

/** What to send: the settings for its kind only, and the secret, or null to keep a saved one. */
export function toAdd(draft: ConnectionDraft): DatabaseConnectionAdd {
  const name = draft.name.trim();
  if (draft.kind === "sqlite")
    return { settings: { name, kind: "sqlite", path: draft.path.trim() } };
  const secret = draft.secret === "" ? null : draft.secret;
  if (draft.byUrl) {
    // A pasted URL loses stray spaces; a password never does (it may have them on purpose).
    const url = draft.secret.trim();
    return { settings: { name, kind: "postgres", secret: "url" }, secret: url || null };
  }
  const settings: DatabaseConnectionSettings = {
    name,
    kind: "postgres",
    host: draft.host.trim(),
    database: draft.database.trim(),
    user: draft.user.trim(),
    secret: "password",
  };
  if (draft.port.trim()) settings.port = Number(draft.port.trim());
  if (draft.sslmode) settings.sslmode = draft.sslmode;
  return { settings, secret };
}

/** A saved connection's settings, ready to change and save again (never its secret). */
export function draftOf(settings: DatabaseConnectionSettings): ConnectionDraft {
  return {
    ...EMPTY_DRAFT,
    name: settings.name,
    kind: settings.kind,
    path: settings.path ?? "",
    byUrl: settings.secret === "url",
    host: settings.host ?? "",
    port: settings.port ? String(settings.port) : "",
    database: settings.database ?? "",
    user: settings.user ?? "",
    sslmode: settings.sslmode,
  };
}
