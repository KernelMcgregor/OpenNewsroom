"use client";

import { useEffect, useState } from "react";
import { ApiError } from "@/lib/api";

/** One request's state, for a screen's loading, error and populated views. */
export type Load<T> =
  | { state: "loading" }
  | { state: "error"; error: ApiError }
  | { state: "ready"; value: T };

export function asApiError(error: unknown): ApiError {
  return error instanceof ApiError ? error : new ApiError(String(error), 0);
}

/** Runs `fetch` whenever `deps` (plain values) change; only the newest answer lands. Bumping
 * `refresh` fetches again without going back to loading: the last answer stays on screen until
 * the next one lands (for following a story while it's written, ADR 0045). */
export function useLoad<T>(fetch: () => Promise<T>, deps: unknown[], refresh = 0): Load<T> {
  const key = JSON.stringify(deps);
  const [load, setLoad] = useState<{ key: string; load: Load<T> }>({
    key,
    load: { state: "loading" },
  });
  // biome-ignore lint/correctness/useExhaustiveDependencies: `key` is what the caller says refetches
  useEffect(() => {
    let live = true;
    fetch().then(
      (value) => live && setLoad({ key, load: { state: "ready", value } }),
      (error) => live && setLoad({ key, load: { state: "error", error: asApiError(error) } }),
    );
    return () => {
      live = false;
    };
  }, [key, refresh]);
  // An answer for other inputs is stale from the first render after they change.
  return load.key === key ? load.load : { state: "loading" };
}
