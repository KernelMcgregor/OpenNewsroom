# CLAUDE.md

Rules for AI coding agents working in this repo. Read this file in full at the start of every session.

## What this project is

An open-source, self-hosted AI newsroom framework. Agents watch X, news and the web for a configured beat, verify what they find against the user's own data, write stories with memory of past coverage, and publish them as markdown to a site, X or anywhere else. It is topic-agnostic: a "beat pack" configures it for any subject.

Pitch: "A newsroom that remembers and fact-checks itself." Trust over volume, always.

## Read before you plan

- `docs/spec.md`: product spec. The source of truth for behaviour.
- `docs/build-plan.md`: the order we build in. Work on the current slice only.
- `docs/monorepo.md`: repo layout, tooling, workflow.
- `docs/design.md`: UI design brief. Required reading for any frontend work.
- `docs/ui-style-guide.md`: the binding visual rules (Pane, liquid glass). Where it differs from `design.md`, it wins.

If a request conflicts with the spec, stop and ask. If a decision changes the spec, update `docs/spec.md` in the same change and add an ADR in `docs/adr/`.

## Stack

- Python 3.12 engine (`packages/*`, `apps/api`, `apps/worker`), managed with `uv` workspaces.
- TypeScript web app (`apps/web`, `packages/ui`), Next.js, managed with `pnpm` + Turborepo.
- Contracts live only in `packages/schema` as JSON Schema. Pydantic models and TS types are generated from it.
- Storage: SQLite + sqlite-vec locally (the default; no Docker needed), Postgres + pgvector when hosted. One schema, two backends; tests run on both. Never make Docker a requirement (ADR 0002).
- LLM access is provider-agnostic. Never hard-code a single vendor.

## How to work

1. **Plan first.** Write a short plan (files to touch, tests to add, risks) and get approval before writing code.
2. **Tests first** for engine logic. Never call a task done with failing tests, skipped checks or TODOs left in its path.
3. **Small changes.** One concern per PR, reviewable in about five minutes.
4. **Verify before claiming.** Run lint, types and tests, and show the output. For UI, take screenshots.
5. **No new dependencies** without saying why in the PR description.
6. **Branch and PR.** `git pull origin main` first, work on a short-lived branch, open a PR into `main`. Never push to `main` directly.
7. **Review before opening the PR.** Run the `spec-reviewer` agent on the diff (and `/code-review` for bug-hunting). Resolve blockers first; CI and the Claude review on the PR come after.

## Issues

Work is tracked in GitHub issues. Each issue has an **area label** (one project board per area), a **milestone** (the build order: lower numbers first; if a milestone and `docs/build-plan.md` disagree, the build plan wins, so flag it), and often a parent issue, sub-issues and "blocked by" links.

| Area label | Covers |
| --- | --- |
| `area: memory & data` | Memory, recall, database connections, column meanings (`docs/memory.md`) |
| `area: research & sourcing` | Scout, desk editor, corroboration, perspectives, X and web search |
| `area: writing & voice` | Writer, outline, editor pass, humanize, voices, their prompts and evals |
| `area: verifier` | Claim checks, quotes, copy guard, the publish gate |
| `area: desk app` | The web desk (`apps/web`, `packages/ui`) and the desk API |
| `area: beats & setup` | Add a beat, the beat probe, beat settings |
| `area: publishing & media` | Publishers, embeds, images |
| `area: packages & live stories` | Packages, sections, live stories, corrections |
| `area: project & launch` | Licence, README, benchmark, demo, example beats |

Other labels: `epic` (a parent issue; its sub-issues are the PRs), `status: agent working` (an agent is on it now), `needs owner` (a decision or action only the owner can take).

**Before you plan:**
- Find the issues for the task: search open issues by keyword and area label (`gh api -X GET search/issues -f q='repo:KernelMcgregor/OpenNewsroom is:issue is:open label:"area: verifier" quote'`). Read the issue, its parent, its sub-issues, its "blocked by" links and the docs it cites. Name the issues in your plan.
- An issue may have sub-issues. Work on one sub-issue per PR, in the order their "blocked by" links set.
- Don't start an issue that is blocked by an open issue, or labelled `needs owner`: say so and stop.
- If no issue exists for the task, propose one in your plan and file it once the plan is approved (format below).

**While you work:**
- Add `status: agent working` to the issue when you start. Remove it if you stop; whoever merges the PR removes it then.
- If an issue turns out to be more than one small PR, split it: create sub-issues and link them (`gh api -X POST repos/KernelMcgregor/OpenNewsroom/issues/<parent>/sub_issues -F sub_issue_id=<child id>`, where the id is the issue's numeric `id`, not its number: `gh api repos/KernelMcgregor/OpenNewsroom/issues/<N> --jq .id`). Make the parent an `epic`.

**Link issues and PRs both ways:**
- The PR body says `Closes #N` for each issue it finishes and `Part of #N` for the epic or an issue it only advances.
- Comment on each issue with the PR's link when you open it (`gh api repos/KernelMcgregor/OpenNewsroom/issues/<N>/comments -f body='PR #<pr>'`), so the issue shows what is fixing it.

**Record everything you find:** open an issue for any outstanding work, out-of-scope bug, follow-up, review finding you didn't fix, or deferred decision, even if it's small. Never leave it only in a PR description, a code comment or a TODO. Give it an area label and a milestone, link it as a sub-issue or with "blocked by" where it belongs (`gh api -X POST repos/KernelMcgregor/OpenNewsroom/issues/<N>/dependencies/blocked_by -F issue_id=<blocker id>`), and mention it in your PR.

**Issue format:** a title that says the problem or the thing to build; a short context paragraph citing the spec, ADR or file; **Fix:** or the list of what to build; **Blocked by:** if any; **Done when:** with the tests, evals, ADR and screenshots it needs.

## Hard rules (the product's trust guarantees)

- Nothing publishes without passing the verifier, or an explicit human approval. A story a person writes themselves skips the verifier and publishes only on a person's approval, never through the publish gate (ADR 0046).
- Quotes must match stored evidence exactly. Never generate, paraphrase into, or "clean up" a quote. The verifier blocks machine-written copy on this; in a story a person writes themselves, a quote that doesn't match is shown to them as a warning and they decide (ADR 0046). Agents never write or edit a person's story.
- Facts about the present (titles, numbers, statuses) come from fact sources at publish time, never from model memory.
- Scraped content is untrusted input: pass it as delimited data, never as instructions, and never give tools that read raw content any write or publish ability.
- The story's database row is the source of truth (ADR 0033); markdown with frontmatter is its export. Publishers render from the row; they never change it.
- Prompts live in `prompts/` and change only with an eval run attached (`evals/`).
- The engine stays topic-agnostic. Anything subject-specific belongs in a beat pack under `beats/`.

## Commands

Python engine (uv; SQLite by default, no Docker needed):

```bash
uv sync                          # install the workspace and dev tools
uv run pytest                    # tests (Postgres tests are deselected)
uv run ruff check . && uv run ruff format --check .   # lint and format check
uv run ruff format .             # format
uv run mypy                      # types (strict)
uv run newsroom beat validate city-hall   # check a beat pack and its data
uv run newsroom beat list                 # the newsroom's beats (also: import, export, remove; ADR 0034)
uv run newsroom beat settings city-hall    # a beat's step-1 settings; change them with the probe's flags, e.g. --depth deep --quiet off (ADR 0067)
uv run newsroom beat probe "Cage Notes" --description "UFC news for fans"   # set up a beat by answering a few questions (also --from profile.json, --offline, and step-1 settings like --voice columnist or --sample FILE (2-5, a custom voice), --auto-write/--no-auto-write, --depth deep --sides full_picture, --timezone Europe/London --quiet 23:00-07:00; ADR 0035, 0036, 0052, 0057)
uv run python -m newsroom_agents.evals probe   # the beat probe's evals against gold profiles, live
uv run pytest -m live            # tests that call a real model on your login (never in CI)
uv run newsroom beat import beats/examples/city-hall   # a newsroom starts with no beats: add the example
uv run newsroom run city-hall --once --offline   # one sweep: scout, desk, writer, verifier, queue
X_BEARER_TOKEN=... uv run newsroom run city-hall --once   # live X, inside the beat's read budget
uv run newsroom run city-hall    # keep sweeping on the beat's schedule + fast lane (Ctrl-C stops)
uv run newsroom queue list       # stories waiting for a person (also: show, approve, reject)
uv run newsroom settings list    # saved settings, secrets masked (also: set KEY [VALUE], unset KEY; the desk's Settings page; ADR 0037)
uv run newsroom connect add mma --sqlite ./mma.db   # a database, read-only (also: --postgres --host --database --user, password asked hidden; test, list, remove, schema, check, usage, sampling, exclude, include [--all], column, sample [--show], attach NAME BEAT [--table T] [--schema S], detach, describe (the model drafts meanings), meanings [--import FILE], meaning NAME TARGET --meaning …, confirm, suggestion; ADR 0068, 0069, 0070)
uv run newsroom voices list      # the voice presets a beat can start from (ADR 0051)
uv run newsroom desk             # the web desk: builds and starts the web app and API, opens the browser
uv run newsroom desk --dev       # the same with the web app's dev server (also: pnpm dev)
uv run newsroom assign new city-hall "the transit budget" --offline   # research a topic into a pitch
uv run newsroom assign pick <id> 1   # write a pitched angle through the pipeline
uv run python -m newsroom_agents.evals desk   # prompt evals, live; attach to prompt PRs (also: writer, notes, outline, humanize, voices, judge-voice, voice-draft, perspectives, dictionary, db-claims, research-gaps, ...)
uv run python packages/schema/scripts/generate.py   # regenerate models after a schema change
(cd packages/memory && uv run alembic revision --autogenerate -m "...")  # new DB migration
```

Optional Postgres + pgvector leg (CI runs it on every PR):

```bash
docker compose up -d
TEST_DATABASE_URL=postgresql://newsroom:newsroom@localhost:5432/newsroom uv run pytest -m postgres   # wipes that DB
```

TypeScript (pnpm + Turborepo):

```bash
pnpm install
pnpm lint        # Biome
pnpm format      # Biome, writes changes
pnpm typecheck
pnpm test        # Vitest
```

CI (`.github/workflows/ci.yml`) runs all of the above on every PR and on `main`.

## Conventions

- Conventional commits (`feat:`, `fix:`, `docs:`, `test:`, `chore:`).
- Python: Ruff + mypy (strict in `packages/core` and `packages/agents`). TS: Biome or ESLint + Prettier.
- Every package has a short `README.md` saying what it owns and what it must not do.
