# apps/web

The editor desk: read, check and approve the newsroom's stories in a browser. Next.js (App Router), React 19, Tailwind CSS v4, shadcn and [Pane](https://pane.theui.company) (liquid glass). Binding visual rules: `docs/ui-style-guide.md`; design brief: `docs/design.md`.

```bash
uv run newsroom serve                     # the desk API on 127.0.0.1:8210 (ADR 0031)
pnpm --filter @newsroom/web dev           # the web app on http://localhost:3210
pnpm --filter @newsroom/web screenshots   # every screen's states, against a mocked desk API
pnpm --filter @newsroom/web gen:api       # regenerate src/lib/api-types.ts after a desk_api schema change
```

The app runs on port 3210, the one origin the desk API trusts. Port 3000 is left to other dev servers.

Screens:

The desk is a newspaper front page on Apple-style glass (style guide §10): serif headlines and ruled sections on a white page, glass only for the sidebar and floating controls.

- `/` (Today), and `/?beat=<slug>` for one beat:
  - The masthead, with today's stories (UTC) against the beats' `max_stories_per_day`.
  - **Needs you**: queued stories, the newest one a person can act on as the lead and blocked ones last. Review opens a story. Approve appears only on a story with no failing or doubtful check; a blocked story offers "Open check".
  - **Done today**: today's approved and published stories.
  - Writing now, Up next and Developing stay hidden until the desk API serves their data (§10).
- `/story?id=<id>`, one story as a page:
  - The article in serif, each sentence underlined in the worst verdict of the claims it states. This is matched by words, because the story file doesn't keep which sentence a claim came from. Hover or focus a sentence for its verdict and sources.
  - Beside it: Checks (the verifier's problems, why it needs you, every claim) and Sources (each source's stored text, as plain text).
  - A thick-glass bar with Approve and Reject. A blocked story asks you to confirm the override; a rejection needs a reason. Either goes back to Today.
- `/published`: what's been published, newest first. `/queue` redirects to `/`.
- `/settings` (the gear at the bottom of the sidebar, ADR 0037): Model, Sources and Publishing, one row per setting and one Save per section that sends only what changed. Secrets are password fields that start empty, with "•••• 1234 saved" as placeholder: the API never sends a key back. Clear removes a saved key; a setting your environment sets says so (the environment wins). API-key fields show only when the model runs on an API key; Model shows whether Claude Code is installed and a Test connection button. No test for X or Tavily: each call costs money. Connections (ADR 0068): every database connection with where it reads from and, once tested, whether it's safe to use; add or change one (the password is a field that starts empty and is never shown; blank keeps the saved one), test it, remove it; a Postgres login gets the read-only user's SQL to copy.
- `/beats/settings?beat=<slug>` (the gear on a beat's row in the sidebar, ADR 0067): the beat itself (name, description, what counts as news, sources with trust, entities, budgets), then everything chosen in Add a beat, in the same form; each part saved whole with its own Save, sharing the beat's one version. The voice the beat has is kept unless a preset is chosen; a setting written by hand in a form the page can't show reads "Kept as written", never a default. A save made after someone else's is refused with a Reload, never merged. A running sweep uses changes from its next start.
- Every screen has loading, empty and API-unreachable states.

Layout:

- `src/components/ui`, `src/lib/glass`, `src/hooks`: installed from the Pane registry with `npx shadcn@latest add @pane/<name>`. Kept as installed, and excluded from Biome so registry updates stay clean diffs.
- `src/app/globals.css`: Pane's variables, then our tokens (accent, status colours, type scale, radii, backdrop) after them.
- `src/lib/api-types.ts`: generated from `packages/schema`'s `desk_api.schema.json`. A test fails if it drifts.

Must not:

- contain business logic or define its own contracts; types come from `packages/schema`;
- hard-code colours, radius or blur;
- put glass behind body text;
- render scraped source text as anything but plain text, or story markdown with raw HTML on.
