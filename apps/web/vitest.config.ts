import { defineConfig } from "vitest/config";

// Unit tests only; the Playwright screenshots in tests/ run with `pnpm screenshots`.
export default defineConfig({ test: { include: ["src/**/*.test.ts"] } });
