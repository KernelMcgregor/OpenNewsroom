# Build plan

Build in thin, working slices. Each slice ends with something you can run, a green test suite and a commit. Don't start a slice until the previous one meets its "done when".

The MVP gate (from the spec's roadmap) is: **one beat runs end to end from the CLI, unattended, for two weeks, with zero fabricated quotes.** The UI comes after that.

## Slice 1: Scaffold the monorepo

- uv workspace (`pyproject.toml`) and pnpm + Turborepo workspace (`package.json`, `turbo.json`).
- Empty packages from `docs/monorepo.md`, each with a `README.md` and a passing smoke test.
- Local storage is SQLite + sqlite-vec with zero setup (no Docker, no database server). `.env.example` filled in.
- Optional `docker-compose.yml` with Postgres + pgvector for anyone who wants the hosted backend locally. Never required to run or test.
- CI on GitHub Actions: lint, types, tests against SQLite, plus the same tests against Postgres + pgvector via a GitHub Actions service container (see ADR 0002).
- Fill in the "Commands" section of `CLAUDE.md`.

**Done when:** `uv run pytest` and `pnpm test` pass locally and in CI, and no features exist yet.

## Slice 2: Story schema and ledger

- JSON Schema for the story file (frontmatter fields from the spec) in `packages/schema`, with generated Pydantic models.
- Read and write story markdown files, with round-trip tests.
- Database tables: stories, threads, entities, evidence, claims. Migrations included.

**Done when:** a hand-written story file validates, saves to the ledger and reloads identically.

## Slice 3: One beat pack and a fact source

- Beat pack loader and validator for `beats/examples/city-hall/`.
- Fact-source connector interface (`get_entity`, `get_fact`, `search`, `recent_events`) and one implementation backed by a local CSV or SQLite file of fictional data.
- Entity resolution from `entities.yaml` aliases.

**Done when:** `newsroom beat validate city-hall` passes, and a test resolves "the mayor" to the right entity and reads a fact for it.

## Slice 4: The core loop from the CLI

- Scout (RSS + a fixture of X posts first; the real X API later), desk editor, writer and verifier, as a state machine per story.
- Verifier v1: data claims against the fact source, and exact-match quote checks against the evidence store.
- `site_markdown` publisher writes approved stories to an output folder.
- CLI approval queue: list, show, approve, reject.

**Done when:** `newsroom run city-hall --once` produces at least one verified story file, and a test proves a story with a fabricated quote is blocked (the verifier sends it back as fixable; still failing after two revisions, it blocks).

## Slice 5: Make it real

- Live X watchlist with a hard daily budget, and web search.
- Scheduler (cron sweeps + fast lane), daily story target.
- Evals for writing quality in `evals/`, run live on prompt changes with the results attached to the PR; CI tests the eval harness with scripted answers and never calls a real model (ADR 0007).
- Run it on a real beat for two weeks. Log every error found.
- Threads: assign one when a story is pitched, and make a candidate on an existing thread a follow-up deterministically (spec: Dedupe rule).
- Verifier v2 (ADR 0008): claim extraction from the copy, the LLM judge that sees only a claim and its retrieved passages, consistency with the claim ledger, and quote attribution.
- Writing-quality steps the slice 4 writer skips, from the spec's Writing quality section: the outline step, the separate editor pass (review, never rewrite), story-type templates in the beat pack, and target length and audience in the brief.

**Done when:** the MVP gate above is met.

**Status (2026-11-27):** everything above is built except the two-week run on a real beat, which needs a real beat pack and its credentials:
- the live X watchlist and daily budgets (ADR 0011);
- web search, with results as leads (ADRs 0014, 0015);
- the scheduler (ADR 0012);
- threads (ADR 0013);
- writing-quality evals and the editor pass, target length, briefs for thin material, templates and the outline (ADRs 0021, 0024);
- verifier v2: the claim judge, claim extraction and attribution, and consistency (ADRs 0016 to 0018);
- the `x_thread` and `webhook` publishers (ADRs 0019, 0020);
- the publish gate, off by default (ADR 0022);
- "research this topic" assignments from the CLI (ADR 0023).

To start the run, make a real beat ("Add a beat" in the desk once the probe ships; until then copy `beats/examples/city-hall/` with the `add-beat-pack` skill, and import it with `newsroom beat import`, ADR 0034), set `X_BEARER_TOKEN` and the channels' keys, keep `approval: queue` at first, and run `uv run newsroom run <beat>`. Log every error found.

## The web UI, started early

At the owner's request (2026-11-28), the web UI starts alongside the two-week run, so stories can be read and judged in a browser rather than the CLI. Order:
1. The desk API: `newsroom serve`, local only (ADR 0031).
2. `apps/web`: Next.js, React 19, Tailwind v4, shadcn and Pane, per `docs/ui-style-guide.md`. First the `/styleguide` page, with screenshots in light and reduced-transparency modes (light only), and **stop for the owner's approval** (approved 2026-11-28).
3. One command for the desk: `uv run newsroom desk` installs, builds and starts the web app with the API and opens the browser (ADR 0032).
4. Screens, approval queue first: a draft list, a reader with claims marked by verdict and their sources, and approve or reject (done). Then Today in the editorial theme (style guide §10), which takes over the queue as its Needs you section, with the story as its own page (done). Then the agent activity trace.
5. The database is the source of truth (owner's decision, 2026-11-28): stories (ADR 0033), then beats (ADR 0034).
6. The beat probe (`docs/beat-probe.md`): "Add a beat" turns a name and a description into a beat through a few questions, example stories to react to and a playback the owner confirms. Profile schema and pack generation first, then the question loop, then example reactions, then the web flow.
7. Settings (owner's decision, 2026-11-28; ADR 0037): a Settings page, linked at the bottom of the sidebar, for API keys and the Claude Code connection, saved in the home's private `settings.env` (the environment wins), with a model connection test and `newsroom settings` on the command line.

## After the MVP

Follow the roadmap phases in `docs/spec.md`: v0.2 (memory recall, packages, sections, web UI, more publishers), then v1.0 (live stories, corrections, auto-linking, MCP server, second example beat).
