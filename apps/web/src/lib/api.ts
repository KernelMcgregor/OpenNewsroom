/**
 * The desk API's client (ADR 0031). Every answer is typed from desk_api.schema.json; the API
 * runs on this machine (`uv run newsroom serve`), on NEXT_PUBLIC_DESK_API or 127.0.0.1:8210 (its own port: 8000 is often taken).
 */
import type {
  Approval,
  Beat,
  BeatConnectionAccess,
  BeatDetailsPage,
  BeatSettingsPage,
  ClaimFactState,
  ConnectionAttach,
  ConnectionCheck,
  ConnectionDetail,
  CoverageImport,
  CoverageImported,
  DatabaseCheck,
  DatabaseConnection,
  DatabaseConnectionAdd,
  DatabaseConnectionAdded,
  DictionaryPage,
  ExampleChange,
  FactsRecorded,
  HandDraft,
  HandWritten,
  LeadSettled,
  MeaningChange,
  Need,
  Outline,
  QuoteCheck,
  Settings,
  StoryDetail,
  StorySummary,
  Voice,
} from "@/lib/api-types";
import type { StepSettings } from "@/lib/beat-settings";
import type { Probe, Reaction } from "@/lib/probe-types";

export const API_BASE = process.env.NEXT_PUBLIC_DESK_API ?? "http://127.0.0.1:8210";

export type Listing = "ready_to_write" | "queued" | "approved" | "published" | "rejected" | "all";

/** A failed call: `unreachable` when the API isn't running at all. */
export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number | null,
  ) {
    super(message);
  }

  get unreachable(): boolean {
    return this.status === null;
  }
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, {
      ...init,
      headers: { "Content-Type": "application/json", ...init?.headers },
    });
  } catch {
    // Not running, or something else answers on that port and the browser refused it.
    throw new ApiError(`Can't reach the desk API at ${API_BASE}.`, null);
  }
  if (!response.ok) {
    let detail = `The desk API answered ${response.status}.`;
    try {
      const body = (await response.json()) as { detail?: unknown };
      if (typeof body.detail === "string") detail = body.detail;
    } catch {
      // not JSON: keep the status line
    }
    throw new ApiError(detail, response.status);
  }
  return (await response.json()) as T;
}

export function listBeats(): Promise<Beat[]> {
  return call("/api/beats");
}

/** Newest first. `limit` is clamped by the API to 1–500 (default 100). */
export function listStories(
  listing: Listing,
  options: { beat?: string; limit?: number } = {},
): Promise<StorySummary[]> {
  const query = new URLSearchParams({ status: listing });
  if (options.beat) query.set("beat", options.beat);
  if (options.limit) query.set("limit", String(options.limit));
  return call(`/api/stories?${query}`);
}

/** What needs the owner that isn't a story (ADR 0072), oldest first. */
export function listNeeds(beat?: string): Promise<Need[]> {
  return call(`/api/desk/needs${beat ? `?beat=${encodeURIComponent(beat)}` : ""}`);
}

/** The owner has reviewed the open changes shown, up to `through` (the newest id). */
export function reviewChanges(name: string, through: number): Promise<ConnectionDetail> {
  return call(`/api/connections/${encodeURIComponent(name)}/reviewed`, {
    method: "POST",
    body: JSON.stringify({ through }),
  });
}

/** The nightly re-check of published stories' answers, on or off (ADR 0072). */
export function switchRecheck(name: string, on: boolean): Promise<ConnectionDetail> {
  return call(`/api/connections/${encodeURIComponent(name)}/recheck`, {
    method: "POST",
    body: JSON.stringify({ on }),
  });
}

/** A person used a follow-up lead, or dismissed it; dismissing an answer reopens its question
 * (ADR 0079). */
export function settleLead(id: number, how: LeadSettled["how"]): Promise<unknown> {
  return call(`/api/leads/${id}/settle`, { method: "POST", body: JSON.stringify({ how }) });
}

/** A person acted on what the re-check suggested, or dismissed it. */
export function settleSuggestion(id: number, how: "done" | "dismissed"): Promise<unknown> {
  return call(`/api/suggestions/${id}/settle`, { method: "POST", body: JSON.stringify({ how }) });
}

/** Redraft only what open schema changes touched; it can take a minute or two. */
export function reinterpretConnection(name: string): Promise<DictionaryPage> {
  return call(`/api/connections/${encodeURIComponent(name)}/reinterpret`, {
    method: "POST",
    body: "{}",
  });
}

export function getStory(id: string): Promise<StoryDetail> {
  return call(`/api/stories/${encodeURIComponent(id)}`);
}

export function approveStory(id: string, despiteProblems: boolean): Promise<Approval> {
  return call(`/api/stories/${encodeURIComponent(id)}/approve`, {
    method: "POST",
    body: JSON.stringify({ despite_problems: despiteProblems }),
  });
}

/** Write article (ADR 0045): starts writing a ready_to_write story, with a person's edit of
 * its outline if there is one; the story page polls until it's written. */
export function writeStory(id: string, outline: Outline | null): Promise<{ status: "writing" }> {
  return call(`/api/stories/${encodeURIComponent(id)}/write`, {
    method: "POST",
    body: JSON.stringify(outline ? { outline } : {}),
  });
}

/** I'll write it (ADR 0046), while writing: quotes that don't match the stored evidence. */
export function checkHandDraft(id: string, draft: HandDraft): Promise<QuoteCheck> {
  return call(`/api/stories/${encodeURIComponent(id)}/human-draft/check`, {
    method: "POST",
    body: JSON.stringify(draft),
  });
}

/** I'll write it (ADR 0046): saves the person's own story, as written, for approval. */
export function saveHandDraft(id: string, draft: HandDraft): Promise<HandWritten> {
  return call(`/api/stories/${encodeURIComponent(id)}/human-draft`, {
    method: "POST",
    body: JSON.stringify(draft),
  });
}

/** A story's claims recorded in the facts ledger again, after one failed to record (#263). */
export function recordFacts(id: string): Promise<FactsRecorded> {
  return call(`/api/stories/${encodeURIComponent(id)}/facts/record`, {
    method: "POST",
    body: "{}",
  });
}

/** Retract a claim of a story that went out (ADR 0074): never current again, kept as history.
 * `position` counts from 0. The story's copy isn't changed. */
export function retractClaim(
  id: string,
  position: number,
  reason: string,
): Promise<ClaimFactState> {
  return call(`/api/stories/${encodeURIComponent(id)}/claims/${position}/retract`, {
    method: "POST",
    body: JSON.stringify({ reason }),
  });
}

export function rejectStory(id: string, reason: string): Promise<{ status: "rejected" }> {
  return call(`/api/stories/${encodeURIComponent(id)}/reject`, {
    method: "POST",
    body: JSON.stringify({ reason }),
  });
}

/** The beat probe ("Add a beat", docs/beat-probe.md): a session the desk API keeps. Starts one
 * with the owner's step-1 settings: only those they set (ADR 0052). */
export function startProbe(
  name: string,
  description: string,
  settings: StepSettings | null = null,
): Promise<Probe> {
  const body = settings ? { name, description, settings } : { name, description };
  return call("/api/probes", { method: "POST", body: JSON.stringify(body) });
}

/** The voice presets a beat can start from (ADR 0051). */
export function listVoices(): Promise<Voice[]> {
  return call("/api/voices");
}

export function getProbe(id: string): Promise<Probe> {
  return call(`/api/probes/${encodeURIComponent(id)}`);
}

export function answerProbe(id: string, questionId: string, answer: string): Promise<Probe> {
  return call(`/api/probes/${encodeURIComponent(id)}/answers`, {
    method: "POST",
    body: JSON.stringify({ question_id: questionId, answer }),
  });
}

/** "That's enough": stop asking and play back what the probe understood. */
export function enoughProbe(id: string): Promise<Probe> {
  return call(`/api/probes/${encodeURIComponent(id)}/enough`, { method: "POST", body: "{}" });
}

/** The owner's correction to one line of the playback, in their own words. */
export function editProbe(id: string, slot: string, text: string): Promise<Probe> {
  return call(`/api/probes/${encodeURIComponent(id)}/edits`, {
    method: "POST",
    body: JSON.stringify({ slot, text }),
  });
}

/** Ask the next question again, after asking it failed (the draft is kept). */
export function nextProbe(id: string): Promise<Probe> {
  return call(`/api/probes/${encodeURIComponent(id)}/next`, { method: "POST", body: "{}" });
}

/** The owner's reaction to an example story, with any reason chips. */
export function reactProbe(
  id: string,
  exampleId: string,
  reaction: Reaction,
  reasons: string[],
): Promise<Probe> {
  return call(`/api/probes/${encodeURIComponent(id)}/reactions`, {
    method: "POST",
    body: JSON.stringify({ example_id: exampleId, reaction, reasons }),
  });
}

/** Settings (ADR 0037): saved in the home's private settings.env. A secret never comes back,
 * only a hint of its last four characters. */
export function getSettings(): Promise<Settings> {
  return call("/api/settings");
}

/** Save only what changed; an empty string clears a setting. */
export function saveSettings(values: Record<string, string>): Promise<Settings> {
  return call("/api/settings", { method: "POST", body: JSON.stringify({ values }) });
}

/** A beat's step-1 settings, defaults filled in (ADR 0067). */
export function getBeatSettings(slug: string): Promise<BeatSettingsPage> {
  return call(`/api/beats/${encodeURIComponent(slug)}/settings`);
}

/** Save every setting at once; `updated` is the page's, as read, so a save never overwrites one
 * made since (409). */
export function saveBeatSettings(
  slug: string,
  settings: StepSettings,
  updated: string,
): Promise<BeatSettingsPage> {
  return call(`/api/beats/${encodeURIComponent(slug)}/settings`, {
    method: "POST",
    body: JSON.stringify({ settings, updated }),
  });
}

/** The rest of a beat: name, description, news.md, sources, entities, budgets (ADR 0067). */
export function getBeatDetails(slug: string): Promise<BeatDetailsPage> {
  return call(`/api/beats/${encodeURIComponent(slug)}/details`);
}

/** Save the rest of a beat whole; `updated` as read, like the settings (409 if stale). */
export function saveBeatDetails(
  slug: string,
  details: Omit<BeatDetailsPage, "beat" | "updated" | "news_changed">,
  updated: string,
): Promise<BeatDetailsPage> {
  return call(`/api/beats/${encodeURIComponent(slug)}/details`, {
    method: "POST",
    body: JSON.stringify({ ...details, updated }),
  });
}

/** The newsroom's database connections (ADR 0068): never their secrets. */
export function listConnections(): Promise<DatabaseConnection[]> {
  return call("/api/connections");
}

/** Keep a connection and test it; a null secret keeps the one saved for it. */
export function addConnection(add: DatabaseConnectionAdd): Promise<DatabaseConnectionAdded> {
  return call("/api/connections", { method: "POST", body: JSON.stringify(add) });
}

export function testConnection(name: string): Promise<DatabaseCheck> {
  return call(`/api/connections/${encodeURIComponent(name)}/test`, { method: "POST", body: "{}" });
}

export function removeConnection(name: string): Promise<{ removed: true }> {
  return call(`/api/connections/${encodeURIComponent(name)}/remove`, {
    method: "POST",
    body: "{}",
  });
}

/** A connection's page (ADR 0069): its structure as last read, the owner's usage policy over
 * it, its latest samples of what's usable, and the beats that use it. */
export function getConnectionDetail(name: string): Promise<ConnectionDetail> {
  return call(`/api/connections/${encodeURIComponent(name)}/detail`);
}

/** A change on a connection's page; every one answers with the page as it now is. */
function onConnection(name: string, action: string, body: object = {}): Promise<ConnectionDetail> {
  return call(`/api/connections/${encodeURIComponent(name)}/${action}`, {
    method: "POST",
    body: JSON.stringify(body),
  });
}

/** Read its structure again; the answer says what changed. */
export function checkConnection(name: string): Promise<ConnectionDetail> {
  return onConnection(name, "check");
}

export function setConnectionSampling(name: string, on: boolean): Promise<ConnectionDetail> {
  return onConnection(name, "sampling", { on });
}

export function chooseConnectionTable(
  name: string,
  table: string,
  included: boolean,
): Promise<ConnectionDetail> {
  return onConnection(name, "table", { table, included });
}

/** `column` is the table's full name and the column: `members.email`. */
export function chooseConnectionColumn(
  name: string,
  column: string,
  on: boolean,
): Promise<ConnectionDetail> {
  return onConnection(name, "column", { column, on });
}

/** Every table included and every column back on, names waiting for review too. */
export function includeWholeConnection(name: string): Promise<ConnectionDetail> {
  return onConnection(name, "include-all");
}

export function sampleConnection(name: string): Promise<ConnectionDetail> {
  return onConnection(name, "sample");
}

export function attachConnection(
  name: string,
  attach: ConnectionAttach,
): Promise<ConnectionDetail> {
  return onConnection(name, "attach", attach);
}

export function detachConnection(name: string, beat: string): Promise<ConnectionDetail> {
  return onConnection(name, "detach", { beat });
}

/** The connections a beat may use, and what it can read on each now. */
export function beatConnections(slug: string): Promise<BeatConnectionAccess[]> {
  return call(`/api/beats/${encodeURIComponent(slug)}/connections`);
}

/** Past coverage into a beat's memory, from a feed (URL or file) or a folder (ADR 0078). */
export function importCoverage(beat: string, source: string): Promise<CoverageImported> {
  return call(`/api/beats/${encodeURIComponent(beat)}/memory/import`, {
    method: "POST",
    body: JSON.stringify({ source } satisfies CoverageImport),
  });
}

/** What each table and column means, inferred or confirmed (ADR 0070). */
export function getDictionary(name: string): Promise<DictionaryPage> {
  return call(`/api/connections/${encodeURIComponent(name)}/dictionary`);
}

/** One change to one meaning, from the version read; a save since answers 409. */
export function changeMeaning(name: string, change: MeaningChange): Promise<DictionaryPage> {
  return call(`/api/connections/${encodeURIComponent(name)}/meaning`, {
    method: "POST",
    body: JSON.stringify(change),
  });
}

/** Add an example claim with its SQL, or remove one (ADR 0071), from the version read. */
export function changeExamples(name: string, change: ExampleChange): Promise<DictionaryPage> {
  return call(`/api/connections/${encodeURIComponent(name)}/examples`, {
    method: "POST",
    body: JSON.stringify(change),
  });
}

/** Keep a claim and the query that checked it as an example on its connection, from the
 * dictionary as it is now. Two calls: a save between them is refused (409), never written
 * over; the server also refuses a claim kept already, with why. */
export async function saveExample(
  name: string,
  claim: string,
  sql: string,
): Promise<DictionaryPage> {
  const { dictionary } = await getDictionary(name);
  return changeExamples(name, { action: "add", version: dictionary.version, claim, sql });
}

/** Have the model draft meanings for what's usable; it can take a minute or two. */
export function describeConnection(name: string): Promise<DictionaryPage> {
  return call(`/api/connections/${encodeURIComponent(name)}/describe`, {
    method: "POST",
    body: "{}",
  });
}

/** One tiny task on the configured small model, as saved. */
export function testModel(): Promise<ConnectionCheck> {
  return call("/api/settings/test-model", { method: "POST", body: "{}" });
}

export function confirmProbe(id: string): Promise<Probe> {
  return call(`/api/probes/${encodeURIComponent(id)}/confirm`, { method: "POST", body: "{}" });
}
