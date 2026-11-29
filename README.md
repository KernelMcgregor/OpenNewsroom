# Newsroom (working name)

**A newsroom that remembers and fact-checks itself.**

An open-source, self-hosted AI newsroom. Pick a beat, and on a schedule its agents watch X, news and the web, check what they find against your own data, write stories with memory of what you've already covered, and save them as markdown you can publish to your site, X or anywhere else.

> Status: pre-alpha. One beat runs end to end from the CLI: the scout finds leads, the desk picks, the writer drafts, a deterministic verifier checks every quote and number, and a person approves before anything publishes. The build order is in `docs/build-plan.md`.

## Why another AI news tool?

Building a researcher + writer agent takes an afternoon. What doesn't exist is a pipeline you can trust to publish unattended. This project focuses on that:

- **Verification before publishing.** Every claim is checked against your data or stored evidence, and every quote must match its source word for word.
- **Newsroom memory.** It knows what it has published, writes follow-ups instead of duplicates, and links back to earlier coverage.
- **Your data as ground truth.** Structured data (databases, APIs) and unstructured data (past articles, documents) both ground the reporting.
- **Any topic.** A beat pack (a folder of config) adapts it to a sports league, a city council, an industry or anything else.
- **Publish anywhere.** Every story is kept in the newsroom's database and exported as markdown with frontmatter. Publisher plug-ins handle static sites, webhooks, X, Ghost and WordPress.

## Quick start

You need [uv](https://docs.astral.sh/uv/), Node 22+ and [pnpm](https://pnpm.io/installation). No Docker or database server is required (see ADR 0002).

```bash
git clone https://github.com/KernelMcgregor/OpenNewsroom.git
cd OpenNewsroom
uv sync
uv run newsroom desk
```

`newsroom desk` installs and builds the web app the first time, starts it with the desk API, and opens the desk in your browser. Ctrl-C stops it. From there you work in the browser. The desk starts empty: stories arrive after a sweep (below).

Set up model access and your API keys under **Settings** (bottom of the sidebar). By default the newsroom runs on your own Claude Code login, no key needed; Test connection checks it. Keys you save there go in a private file in the newsroom's folder (`newsroom-data/settings.env`, readable only by you) and are never shown again, only their last four characters. A variable set in your environment wins over the saved file (ADR 0037). From the terminal: `uv run newsroom settings list` / `set` / `unset`.

The command line is still there for scripts and power users:

```bash
uv run newsroom beat import beats/examples/city-hall        # add the example beat (a newsroom starts with none)
uv run newsroom run city-hall --once --offline --hours 72   # one sweep; needs Claude Code logged in (ADR 0007)
uv run newsroom queue list
uv run pytest && pnpm install && pnpm test                   # the test suites
```

Full command list: the Commands section of [CLAUDE.md](CLAUDE.md).

## Docs

| Doc | What's in it |
| --- | --- |
| [Spec](docs/spec.md) | Product overview, architecture, memory, verification, publishing, roadmap |
| [Build plan](docs/build-plan.md) | The order to build it in, slice by slice |
| [Design direction](docs/design.md) | UI look and feel, key screens, editor and component choices |
| [Monorepo and build skills](docs/monorepo.md) | Repo layout, tooling, rules and skills for AI coding agents |

## Repo layout

```
apps/        web (editor desk UI), api (FastAPI), worker (scheduler + agent runs)
packages/    core, agents, memory, connectors, publishers, media, schema, ui
beats/       beat packs; examples/ holds topic examples
prompts/     versioned writing and agent prompts
evals/       golden stories, claim tests, style checks
docs/        spec, design brief, build plan, ADRs
.claude/     project skills and sub-agents for AI coding agents
```

## Licence

MIT. See [LICENSE](LICENSE).
