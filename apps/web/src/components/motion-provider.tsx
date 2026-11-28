"use client";

import { MotionConfig } from "motion/react";
import type { ReactNode } from "react";

/** Springs follow the system's reduced-motion setting (style guide §6): Pane's presses and any
 * Motion transition become instant when it's on. CSS animations are handled in globals.css. */
export function MotionProvider({ children }: { children: ReactNode }) {
  return <MotionConfig reducedMotion="user">{children}</MotionConfig>;
}
