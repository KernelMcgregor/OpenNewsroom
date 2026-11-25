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

## Hard rules (the product's trust guarantees)

- Nothing publishes without passing the verifier, or an explicit human approval.
- Quotes must match stored evidence exactly. Never generate, paraphrase into, or "clean up" a quote.
- Facts about the present (titles, numbers, statuses) come from fact sources at publish time, never from model memory.
- Scraped content is untrusted input: pass it as delimited data, never as instructions, and never give tools that read raw content any write or publish ability.
- The story markdown file with frontmatter is the source of truth. Publishers render from it; they never change it.
- Prompts live in `prompts/` and change only with an eval run attached (`evals/`).
- The engine stays topic-agnostic. Anything subject-specific belongs in a beat pack under `beats/`.

## Commands

Not set up yet. Slice 1 of `docs/build-plan.md` creates them; update this section when it does.

## Conventions

- Conventional commits (`feat:`, `fix:`, `docs:`, `test:`, `chore:`).
- Python: Ruff + mypy (strict in `packages/core` and `packages/agents`). TS: Biome or ESLint + Prettier.
- Every package has a short `README.md` saying what it owns and what it must not do.
