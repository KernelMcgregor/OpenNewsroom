# 31. The desk API, local only

Date: 2026-11-28

## Status
Accepted

## Context
The owner wants to read and judge stories in a browser while the beat runs, instead of in the CLI. The spec's approval UI was "FastAPI + simple HTMX page". Since then the owner set the UI's look with `docs/ui-style-guide.md` (Pane, on React 19, Tailwind v4 and shadcn), and `CLAUDE.md` puts the web app in Next.js. Either way, the web app needs an API over the engine. The CLI already has everything the API needs, and that logic must live in one place.

## Decision
- **`apps/api` is a FastAPI app** (`newsroom_api.app.create_app(home, beats_dirs)`), served by `uv run newsroom serve [--port 8210] [--home] [--beats-dir]`. It's a thin layer over `packages/*`:
  - `GET /api/stories?status=queued|approved|published|rejected|all&beat=&limit=`: summaries, newest first, with the review outcome, claim verdict counts, source count, problems and reasons for a person.
  - `GET /api/stories/{id}`: the summary plus the frontmatter, body, each source with its stored evidence text, and the story's event trace.
  - `POST /api/stories/{id}/approve` `{despite_problems}` and `POST /api/stories/{id}/reject` `{reason}`. These go through the same `Queue` as the CLI, with the same rules: approval re-verifies against today's data, and a failing story needs the override. The approver is the machine's user, marked "(web)".
  - `GET /api/beats` and `GET /api/health`. OpenAPI docs at `/api/docs` are off unless asked for (`create_app(docs=True)`): the docs page loads scripts from a CDN into the API's own origin.
  - **The answers follow `desk_api.schema.json`** in `packages/schema`, generated into Pydantic models the API returns. TypeScript types are generated from the same file when `apps/web` is set up, so the web app can't drift from the API.
- **One place for shared setup.** The queue's channel setup (`open_queue`) and pack lookup (`find_pack`) move from the CLI into `newsroom_core`, so the CLI and the API share them. `StoryLedger.recent()` lists stories newest first.
- **Local only, for one person:**
  - it's served on 127.0.0.1 only;
  - it answers only requests whose Host is localhost or 127.0.0.1, so a web page can't reach it by pointing its own domain at 127.0.0.1 (DNS rebinding);
  - CORS lets only the local web app read its answers. The app has its own port, 3210 (`localhost` or `127.0.0.1`), not the common 3000, where other dev servers run. Any page served on 3210 is trusted to approve;
  - an action must be JSON (415 otherwise), and is refused if the browser says it comes from any other origin (403). A cross-site form, or a fetch that skips the CORS preflight, can't approve or reject anything.
- **Approvals and rejections run one at a time** within `newsroom serve` (a lock), so a double click or a retried request can't publish a story twice. A CLI approval at the same moment as a web one is still unguarded; a lock shared across processes is a follow-up. The queue had no guard against this ("the API and worker will need that"). Errors the CLI reports, such as a queue rule, a missing pack, a fact-source failure or a story-file error, come back as 409 with the reason, never 500.
- **The API's default port is 8210.** The owner's machine already had another server on 8000.
- **The web app runs on port 3210** (`pnpm --filter @newsroom/web dev`; since ADR 0032, `uv run newsroom desk` starts it with the API). The owner's machine already had another app on 3000, which the first version of this API would have trusted to approve.
- **The web app must treat what it's sent as untrusted.**
  - Every source's `text` is scraped content: show it as plain text only.
  - The story body is model-written markdown: render it with raw HTML off.
  - The web app can approve and publish, so script injection there would be a path to publishing.

  There are no accounts. Anything hosted needs authentication first, and that will be its own ADR.
- **The worker now depends on `newsroom-api`** for `newsroom serve`. FastAPI and Uvicorn install with the CLI, but they're imported only when serving.
- **New dependencies:**
  - `fastapi` (the spec's choice for the approval UI's server) and `uvicorn` (its server);
  - `httpx`, dev only, for FastAPI's test client.

## Consequences
- The web app can list, read and decide on stories with the engine's own checks. Nothing about approving changes.
- Evidence text is returned in full (up to an article's 20,000 characters), which is fine on one machine and needs paging before anything is hosted.
- Editing a story from the web isn't here yet. The story file stays the source of truth, and an edit endpoint needs its own design (re-verification, the file and the ledger together).
