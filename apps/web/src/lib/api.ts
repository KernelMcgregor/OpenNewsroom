/**
 * The desk API's client (ADR 0031). Every answer is typed from desk_api.schema.json; the API
 * runs on this machine (`uv run newsroom serve`), on NEXT_PUBLIC_DESK_API or 127.0.0.1:8210 (its own port: 8000 is often taken).
 */
import type { Approval, Beat, StoryDetail, StorySummary } from "@/lib/api-types";

export const API_BASE = process.env.NEXT_PUBLIC_DESK_API ?? "http://127.0.0.1:8210";

export type Listing = "queued" | "approved" | "published" | "rejected" | "all";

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

export function getStory(id: string): Promise<StoryDetail> {
  return call(`/api/stories/${encodeURIComponent(id)}`);
}

export function approveStory(id: string, despiteProblems: boolean): Promise<Approval> {
  return call(`/api/stories/${encodeURIComponent(id)}/approve`, {
    method: "POST",
    body: JSON.stringify({ despite_problems: despiteProblems }),
  });
}

export function rejectStory(id: string, reason: string): Promise<{ status: "rejected" }> {
  return call(`/api/stories/${encodeURIComponent(id)}/reject`, {
    method: "POST",
    body: JSON.stringify({ reason }),
  });
}
