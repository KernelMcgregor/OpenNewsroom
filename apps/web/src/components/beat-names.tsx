"use client";

import { createContext, useContext } from "react";
import { beatName } from "@/lib/desk";

/** Each beat's display name by slug, from the beats the shell loaded (ADR 0034). */
export const BeatNames = createContext<Record<string, string>>({});

/** A beat's name: its own, or its slug in title case until the beats have loaded. */
export function useBeatName(): (slug: string) => string {
  const names = useContext(BeatNames);
  return (slug) => names[slug] ?? beatName(slug);
}
