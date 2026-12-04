# Build plan

Build in thin, working slices. Each slice ends with something you can run, a green test suite and a commit. Don't start a slice until the previous one meets its "done when".

The MVP is one beat running end to end from the CLI, with zero fabricated quotes. There is no two-week run before more is built (owner's decision, 2026-11-29; ADR 0039).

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
- Threads: assign one when a story is pitched, and make a candidate on an existing thread a follow-up deterministically (spec: Dedupe rule).
- Verifier v2 (ADR 0008): claim extraction from the copy, the LLM judge that sees only a claim and its retrieved passages, consistency with the claim ledger, and quote attribution.
- Writing-quality steps the slice 4 writer skips, from the spec's Writing quality section: the outline step, the separate editor pass (review, never rewrite), story-type templates in the beat pack, and target length and audience in the brief.

**Done when:** everything above is built (done; the two-week run was dropped, ADR 0039).

**Status (2026-11-29):** everything above is built:
- the live X watchlist and daily budgets (ADR 0011);
- web search, with results as leads (ADRs 0014, 0015);
- the scheduler (ADR 0012);
- threads (ADR 0013);
- writing-quality evals and the editor pass, target length, briefs for thin material, templates and the outline (ADRs 0021, 0024);
- verifier v2: the claim judge, claim extraction and attribution, and consistency (ADRs 0016 to 0018);
- the `x_thread` and `webhook` publishers (ADRs 0019, 0020);
- the publish gate, off by default (ADR 0022);
- "research this topic" assignments from the CLI (ADR 0023).

To run a real beat, make one ("Add a beat" in the desk, or copy `beats/examples/city-hall/` with the `add-beat-pack` skill and import it with `newsroom beat import`, ADR 0034), set `X_BEARER_TOKEN` and the channels' keys, keep `approval: queue` at first, and run `uv run newsroom run <beat>`. Log every error found.

## The web UI, started early

At the owner's request (2026-11-28), the web UI started early, so stories can be read and judged in a browser rather than the CLI. Order:
1. The desk API: `newsroom serve`, local only (ADR 0031).
2. `apps/web`: Next.js, React 19, Tailwind v4, shadcn and Pane, per `docs/ui-style-guide.md`. First the `/styleguide` page, with screenshots in light and reduced-transparency modes (light only), and **stop for the owner's approval** (approved 2026-11-28).
3. One command for the desk: `uv run newsroom desk` installs, builds and starts the web app with the API and opens the browser (ADR 0032).
4. Screens, approval queue first: a draft list, a reader with claims marked by verdict and their sources, and approve or reject (done). Then Today in the editorial theme (style guide §10), which takes over the queue as its Needs you section, with the story as its own page (done). Then the agent activity trace.
5. The database is the source of truth (owner's decision, 2026-11-28): stories (ADR 0033), then beats (ADR 0034).
6. The beat probe (`docs/beat-probe.md`): "Add a beat" turns a name and a description into a beat through a few questions, example stories to react to and a playback the owner confirms. Profile schema and pack generation first, then the question loop, then example reactions, then the web flow.
7. Settings (owner's decision, 2026-11-28; ADR 0037): a Settings page, linked at the bottom of the sidebar, for API keys and the Claude Code connection, saved in the home's private `settings.env` (the environment wins), with a model connection test and `newsroom settings` on the command line.

## Beat settings

Approved by the owner (2026-11-29) and built in `docs/beat-settings.md`'s order: the pipeline first, so each setting has something real to control by the time the step-1 form offers it. One PR per step, each with its ADR and `docs/spec.md` update, and an eval run on every prompt change.

First, because they change the pipeline every story goes through:

1. The desk reads the editorial line.
2. The outline as its own step, stored, and research notes, in their own table. Ships as two PRs: research notes (ADR 0041), then the outline.
3. The Research panel on the story page and in `queue show`.
4. Auto-write: the `ready_to_write` status, Write article, and the setting. Ships as two PRs: the engine and `newsroom queue write` (ADR 0044), then the desk (Ready to write in Needs you, Write article, editing the outline).
5. Human-written stories: I'll write it, `author: human`, the ledger verdict and the gate. The quote rule's carve-out (`CLAUDE.md`, spec, ADR) comes first; approved by the owner 2026-11-30. Ships as two PRs: the rules, the engine and `newsroom queue draft` (ADR 0046), then the desk's editor.
6. The humanize step, with the quote guard, the density pre-check and `NOTICE`. Ships as two PRs: the AI-tells detector and `NOTICE` (ADR 0048), then the humanize step (ADR 0049), which runs only on drafts the detector flags (owner's decision, 2026-11-30).

After the probe's web flow (the web UI's item 6):

7. Voice fields and presets. Ships as two PRs: opinions out of the claim extractor, the voice fields and labels (ADR 0050), then the presets with a voice judge (ADR 0051): Wire and Columnist ship; Analyst, Casual blog and Fan wait in `docs/voice-drafts/` until they meet the voice judge's target.
8. Settings on step 1 of "Add a beat". Ships as two PRs: the engine, API and CLI (ADR 0052), then the web form (ADR 0053). Left over: an API to change a probe's settings, so the playback can edit them, and the confirm question for an ambiguous editorial line.
9. Custom voice: `voice-draft` and the voice fingerprint. Ships in parts: the fingerprint in code, on the beat's row and as `voice.json` (ADR 0054); the copy guard, in the verifier (ADR 0055); `voice-draft` and its evals (ADR 0056); the probe's use of it, with its voice questions (ADR 0057); humanize anchored to the fingerprint (ADR 0058); then the paste field on step 1 (ADR 0059).
10. Research depth and the perspective step. Ships in parts: the depth setting and the perspective step, ported from STORM, with its searches (ADR 0060); then the questions into the notes and the outline (ADR 0061); then the Research panel (ADR 0062); then the settings on step 1 (ADR 0063).
11. Cadence and breaking: time zone, quiet hours, fast-lane interval, breaking approval. Ships in parts: breaking stories' approval, in the publish gate and on step 1 (ADR 0064); the cadence in the scheduler (ADR 0065); then the cadence settings on step 1 (ADR 0066).

"Update the original" waits for live stories (v1.0).

## Memory, milestone 1

Approved by the owner (2026-12-01): `docs/memory.md` build steps 1 to 5, a beat settings page, one database connection with editable column meanings, and database facts in research and checking, shown with their queries. One ADR per step (0067 to 0071); a step ships as several small PRs that amend its ADR.

1. Beat settings page. Ships in parts: the step-1 settings in the engine and `newsroom beat settings` (ADR 0067); the API; the page; the rest of the beat (sources, entities, scope, `news.md`, budgets) in the engine and API, then on the page. Done; "Tune this beat" (rerunning the probe on a beat) comes later (ADR 0067).
2. Connections (ADR 0068): the SQL checker, read-only runners, the connection and its secrets with `newsroom connect`, the API, then the Connections section on Settings. Done. The CSV fact source stays as it is (issue #117).
3. Schema and beat access (ADR 0069): structure-only introspection and the fingerprint; sampling and exclusion (sampling off until the owner turns it on; a column not sampled is never queried; excluded tables never seen; kept across schema changes); beat access; then the connection's page with an ERD. Done.
4. Column meanings (ADR 0070): the dictionary, drafting meanings for usable columns, then editing them. Done; the owner's example claims with their SQL come later (#209).
5. The database in research and checking (ADR 0071): query provenance (`q_` citations) and the gate's re-run; claims checked by SQL; the outline's needs answered from the database; showing the work. Done; the judge's reasoning per claim comes later (#207).

Milestone 1 finished on 2026-12-03 (issue #177).

## Memory, milestone 2

Approved by the owner (2026-12-03): `docs/memory.md` build steps 6 to 12 (epic #178), plus per-beat trust (#22, which the Recall service needs) and the two milestone-1 leftovers (#207, #209). The knowledge base for the owner's documents (#157) moved to milestone 5 (decided 2026-12-04: Markdown, text and HTML first; a claim resting only on an owner document goes to a person). CSV as a connection kind (#117) is not planned: the CSV fact source stays as the lightweight option. One new ADR per step from 0072, including one for per-beat trust; the leftovers amend ADRs 0070 and 0071. Each step's issue is an epic whose sub-issues are its PRs, in the order their "blocked by" links set.

Owner's decisions: embeddings come only through LiteLLM, with no bundled model and no new dependency (a local model goes through LiteLLM too). The nightly re-check of published claims is off by default, switched on per connection.

1. Milestone-1 leftovers. The claim judge's reasoning kept with each database check, then a box per claim in the desk (#207: #214, #215). The owner's example claims with their SQL as context for `write-sql`, then on the connection's page (#209: #216, #217).
2. Schema drift (#148): changes kept and checked before sweeps and daily, held at the gate until reviewed, with a code-only drift eval in CI (#218); the reinterpretation run (#219); Needs you shows connection items (#220); the nightly re-check engine (#221), then in the desk (#222).
3. Per-beat trust (#22): evidence trust is stored per beat, behind one accessor.
4. Dated claims (#149): a facts ledger with validity windows and the supersession rule in code, with a supersession eval in CI (#223); verified claims labelled with kind, entity, attribute and value in a step after the verifier, the extractor unchanged; when each was true is worked out in code from its evidence (#224, #225); facts written when a story goes out, and the consistency judge reads only current ones (#225); retract a claim and show its history (#226).
5. Keyword index and Recall (#150): labelled memory items with FTS5 and Postgres full-text (#227); the Recall service (#228); the recall eval in CI (#229); `newsroom memory search` and its API (#230).
6. Optional embeddings (#151): the embedder and vector store (#231); meaning search in Recall, compared in the recall eval (#232).
7. Recall in the agents: the desk, the writer and the consistency judge (#152: #233 to #235); the outline-gap step across memory and the database (#153); assignments search memory first (#154).
8. Leads (#155): open questions on entities and change detection (#236); leads when new evidence answers a question (#237); leads in Needs you (#238).
9. Memory in Add a beat (#156): `newsroom memory import` (#239); the Add a beat steps for data and past coverage (#240); Memory on the Settings page, with retention for uncited X posts (#241).

Done when every sub-issue is closed and the recall eval runs in CI.

## After the MVP

Follow the roadmap phases in `docs/spec.md`: v0.2 (memory recall, packages, sections, web UI, more publishers), then v1.0 (live stories, corrections, auto-linking, MCP server, second example beat).
