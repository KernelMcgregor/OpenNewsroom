# apps/web

The editor desk: read, check and approve the newsroom's stories in a browser. Next.js (App Router), React 19, Tailwind CSS v4, shadcn and [Pane](https://pane.theui.company) (liquid glass). Binding visual rules: `docs/ui-style-guide.md`; design brief: `docs/design.md`.

```bash
uv run newsroom serve                     # the desk API on 127.0.0.1:8000 (ADR 0031)
pnpm --filter @newsroom/web dev           # the web app on http://localhost:3210
pnpm --filter @newsroom/web screenshots   # /styleguide in light, dark and reduced-transparency modes
pnpm --filter @newsroom/web gen:api       # regenerate src/lib/api-types.ts after a desk_api schema change
```

The app runs on port 3210, the one origin the desk API trusts. Port 3000 is left to other dev servers.

So far: `/styleguide`, a kitchen-sink page with every Pane component, the glass weights, the tokens, the type scale and a solid article panel. Screens come only after the owner approves it (style guide §8).

Layout:

- `src/components/ui`, `src/lib/glass`, `src/hooks`: installed from the Pane registry with `npx shadcn@latest add @pane/<name>`. Kept as installed, and excluded from Biome so registry updates stay clean diffs.
- `src/app/globals.css`: Pane's variables, then our tokens (accent, status colours, type scale, radii, backdrop) after them.
- `src/lib/api-types.ts`: generated from `packages/schema`'s `desk_api.schema.json`. A test fails if it drifts.

Must not:

- contain business logic or define its own contracts; types come from `packages/schema`;
- hard-code colours, radius or blur;
- put glass behind body text;
- render scraped source text as anything but plain text, or story markdown with raw HTML on.
