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

/** Runs `fetch` whenever `deps` (plain values) change; only the newest answer lands. */
export function useLoad<T>(fetch: () => Promise<T>, deps: unknown[]): Load<T> {
  const [load, setLoad] = useState<Load<T>>({ state: "loading" });
  const key = JSON.stringify(deps);
  // biome-ignore lint/correctness/useExhaustiveDependencies: `key` is what the caller says refetches
  useEffect(() => {
    let live = true;
    setLoad({ state: "loading" });
    fetch().then(
      (value) => live && setLoad({ state: "ready", value }),
      (error) => live && setLoad({ state: "error", error: asApiError(error) }),
    );
    return () => {
      live = false;
    };
  }, [key]);
  return load;
}
