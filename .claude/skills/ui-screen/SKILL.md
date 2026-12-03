---
name: ui-screen
description: Use when building or changing any screen or component in apps/web or packages/ui.
---

# Build a UI screen

Track the work on its GitHub issue with the `work-an-issue` skill: label it when you start, comment your plan and your report, and file an issue for anything you find outside the task.

1. Read `docs/ui-style-guide.md` in full (it wins over `docs/design.md`), then the §7 recipe for this screen. For Today and the story reader, §10 (editorial theme) and `docs/design-refs/` too.
2. Pane is the one component system (`apps/web/src/components/ui`, installed via the shadcn registry). Plain shadcn only for what Pane lacks (Table, Calendar, Skeleton, Breadcrumb, Resizable). Never edit the installed Pane files or `lib/glass/config.ts`.
3. Glass is for chrome, solid is for content. Serif (`font-serif`) for headlines, titles and article text only; controls, labels and kickers stay sans.
4. Use design tokens for every colour, radius, rule, type size and spacing value. No hard-coded or arbitrary values.
5. Build only from data the desk API serves. Hide a section the API can't fill; never show invented numbers.
6. Build all states: empty, loading (skeletons), error (API unreachable), populated. Light theme only.
7. Keyboard navigation and visible focus everywhere; WCAG AA contrast; respect reduced motion and reduced transparency.
8. Open the screen with Playwright, screenshot each state (light, and reduced transparency where glass shows), and compare against the style guide and any design reference before calling it done.

Checklist:
- [ ] Screenshots attached to the PR.
- [ ] No hard-coded colours or sizes.
- [ ] Data comes from the types generated from `packages/schema` (`src/lib/api-types.ts`).
