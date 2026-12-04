# Open Newsroom: Monorepo and Build Skills

One monorepo holds the Python agent engine and the TypeScript web app, with shared contracts between them. AI coding agents work inside it under written rules and proven skills, so the code stays reviewed, tested and consistent instead of vibe-coded.

## Repository layout

```
newsroom/
├── apps/
│   ├── web/                 # Next.js editor desk (UI)
│   ├── api/                 # FastAPI server the UI talks to
│   └── worker/              # scheduler + agent runs (cron sweeps)
├── packages/
│   ├── core/                # Python: pipeline, story state machine
│   ├── agents/              # scout, desk, researcher, writer, verifier
│   ├── memory/              # ledger, entity index, hybrid retrieval
│   ├── connectors/          # fact + document source adapters
│   ├── publishers/          # site, webhook, x_thread, ghost, wordpress
│   ├── media/               # image sourcing, vision check, oEmbed
│   ├── schema/              # story file + API contracts (JSON Schema)
│   └── ui/                  # TS: shared React components + design tokens
├── beats/
│   └── examples/            # example beat packs, any topic
├── prompts/                 # versioned writing and agent prompts
├── evals/                   # golden stories, claim tests, style checks
├── docs/                    # spec, design brief, ADRs, contributing
├── .claude/
│   ├── skills/              # project-specific skills
│   └── agents/              # sub-agent definitions
├── CLAUDE.md / AGENTS.md    # rules for AI coding agents
├── docker-compose.yml       # optional: Postgres + pgvector
├── pyproject.toml           # uv workspace root
├── package.json             # pnpm workspace root
└── turbo.json
```

## Tooling

| Concern | Choice | Why |
| --- | --- | --- |
| Python workspace | uv workspaces | Fast, one lockfile, each package installable on its own |
| JS workspace | pnpm + Turborepo | Cached builds and task graph across apps |
| Contracts | JSON Schema in `packages/schema`, generating Pydantic models and TypeScript types | The UI and engine can't drift apart |
| Lint and format | Ruff + mypy (Python), Biome or ESLint + Prettier (TS) | Fast and strict |
| Tests | pytest, Vitest, Playwright for UI flows | Unit, integration, end to end |
| CI | GitHub Actions running lint, types, tests and code-only evals: on `main`, and on a PR each job its changes can affect (`ci.yml`'s `changes` job) | Nothing merges red |
| Releases | Changesets + conventional commits | Clean changelogs for an open-source audience |
| Local run | `uv sync`, then the `newsroom` CLI on SQLite + sqlite-vec; `docker compose up` for Postgres + pgvector is optional | No Docker or database server needed to contribute |

## Rules for AI coding agents

Put these in `CLAUDE.md` (or `AGENTS.md` for other tools) at the root, with short per-package files where rules differ.

- Read `docs/spec.md` and the package README before changing a package.
- Plan first: write a short plan, get it approved, then implement.
- Tests first for engine logic; never mark a task done with failing tests or skipped checks.
- Change contracts only in `packages/schema`, then regenerate types.
- No new dependencies without saying why in the PR.
- Prompts live in `prompts/` and change only with an eval run attached.
- UI work follows the design brief and is checked with screenshots.
- Small PRs, one concern each, with a summary a human can review in five minutes.

## Skills to install (all free)

| Skill or plugin | Source | What it gives you |
| --- | --- | --- |
| Superpowers | `obra/superpowers` | Brainstorming, writing and executing plans, test-driven development, systematic debugging, verification before completion, code review, parallel sub-agents, git worktrees |
| Frontend Design | Anthropic's official skills | Distinctive, non-generic UI output |
| Skill Creator | Anthropic's official skills | Writing our own project skills properly |
| Turborepo | Vercel's official skill | Monorepo config, caching and CI |
| Claude-Code-Frontend-Design-Toolkit | `wilwaldon` on GitHub | Curated skills, MCP servers and CLAUDE.md tricks for better UI |
| shadcn MCP server | shadcn | Agents install real components instead of inventing them |
| Playwright MCP | Microsoft | Agents open the app, click through and screenshot their own UI work |

Audit any community skill before installing: read its files, and avoid ones that run scripts you don't understand.

**What's wired into the repo.** Cloning gives every contributor the same setup:

- `.claude/settings.json` enables these plugins from the official `claude-plugins-official` marketplace: `superpowers`, `frontend-design`, `skill-creator`, `playwright` (the Playwright MCP), `pyright-lsp` and `typescript-lsp`. Claude Code prompts to install them on first run.
- `.claude/skills/turborepo/` is Vercel's official skill, copied from `vercel/turborepo/skills/turborepo`. It points agents to the docs bundled in `node_modules/turbo`.
- `.mcp.json` registers the shadcn MCP server (`npx shadcn@latest mcp`). Approve it on first run.
- The LSP plugins need `pyright` and `typescript-language-server` on your PATH (`npm i -g pyright typescript typescript-language-server`).
- Claude-Code-Frontend-Design-Toolkit is a reading list, not an installable package. Use it as a reference.

## Project skills to write

Small skills in `.claude/skills/` that teach agents this codebase:

- **add-publisher:** steps and checklist for a new publisher plug-in.
- **add-beat-pack:** how to scaffold and validate a beat pack.
- **edit-prompt:** change a prompt, run the evals, attach results.
- **ui-screen:** build a screen to the design brief, with states and screenshots.
- **verifier-change:** extra care and tests for anything touching verification.

## Workflow

1. Brainstorm and write a plan (Superpowers) for each feature.
2. Pick up the issue (`status: agent working`) and implement in a git worktree with tests first.
3. Run lint, types, tests and evals locally.
4. Open a small PR; a review sub-agent checks it against the spec, then you review. The PR says `Closes #N` for its issue, so the project board moves it (see "Issues and the project board" in `CLAUDE.md`).
5. Merge only with green CI.

## Sources

- [Superpowers and other developer skills](https://skiln.co/blog/best-claude-skills-developers-2026)
- [Claude-Code-Frontend-Design-Toolkit](https://github.com/wilwaldon/Claude-Code-Frontend-Design-Toolkit)
- [Turborepo skill (secondsky/claude-skills)](https://github.com/secondsky/claude-skills)
