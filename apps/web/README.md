# apps/web

Next.js editor desk: Today (morning story list), approval queue, story editor, assignments, packages, sections and settings. Follows `docs/design.md`. Not started (post-MVP, roadmap v0.2).

For now this is an empty TypeScript package with a smoke test, so the pnpm + Turborepo workspace and CI have something to run. Next.js, Tailwind and shadcn/ui arrive when the UI work starts (roadmap v0.2).

Must not: contain business logic or define its own contracts; types come from `packages/schema`.
