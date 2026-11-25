---
name: ui-screen
description: Use when building or changing any screen or component in apps/web or packages/ui.
---

# Build a UI screen

1. Read `docs/design.md` in full, then the section for this screen.
2. Use existing components from `packages/ui` first, then shadcn/ui via its CLI. Don't add a second component system.
3. Use design tokens (CSS variables) for every colour, radius, shadow and spacing value.
4. Build all states: empty, loading (skeletons), error, populated. Light and dark themes.
5. Keyboard navigation and visible focus everywhere; WCAG AA contrast; respect reduced motion.
6. Open the screen with Playwright, take screenshots of each state in both themes, and compare against the brief before calling it done.

Checklist:
- [ ] Screenshots attached to the PR.
- [ ] No hard-coded colours or sizes.
- [ ] Data comes from typed contracts generated from `packages/schema`.
