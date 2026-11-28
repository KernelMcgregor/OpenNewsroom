# 32. One command opens the desk

Date: 2026-11-28

## Status
Accepted

## Context
The owner wants the newsroom to be used from its web UI, not the terminal: one command that starts everything and opens the browser. Until now the desk needed two terminals (`uv run newsroom serve` and `pnpm --filter @newsroom/web dev`). Self-hosted tools whose users aren't all developers (Jupyter, Open WebUI, Label Studio, Langflow) start the same way: one command starts a local server and opens the browser, and a command line stays alongside for scripts.

## Decision
- **`uv run newsroom desk`** is the front door. It:
  - refuses to start if port 3210 or 8210 is already taken, so a different program on those ports is never opened or trusted (ADR 0031: any page on 3210 may approve). A program that takes a port between that check and our own start is still caught: the browser opens only if our web app is the one still running, and uvicorn exits if 8210 is gone;
  - runs `pnpm install --frozen-lockfile` on the first run and whenever `pnpm-lock.yaml` is newer than the install;
  - runs `next build` when there's no build or anything it's built from is newer (src, public, the config files, `.env*`, the lockfile), so a `git pull` is picked up;
  - starts the web app (`next start`) in its own process group, waits until it answers, opens `http://localhost:3210` and runs the desk API (ADR 0031) in the foreground;
  - stops both on Ctrl-C, SIGTERM or SIGHUP (on Windows it ends the web app's whole process tree).
- **`--dev`** runs the web app's dev server instead, without building (also `pnpm dev` at the root), and **`--no-open`** skips the browser.
- **The web app listens on 127.0.0.1 only**, like the API (`next dev|start --hostname 127.0.0.1`). It used to listen on every interface.
- **Node 22+ and pnpm are prerequisites for the desk.** Without them the command says so; `uv run newsroom serve` still runs the API alone. Docker is still never required (ADR 0002).
- **It runs from a clone of the repo**, where it finds `apps/web`. Outside one it says so and stops.
- No new dependencies: the launcher uses the standard library.

## Consequences
- A new user runs `uv sync` and `uv run newsroom desk` and works in the browser. The CLI stays for scripts, cron and power users; it's the same engine.
- The first run installs and builds (about a minute); later runs start in seconds.
- Later, the web app could be exported as static files and served by the API process itself, so the desk would need no Node at all (Jupyter and Open WebUI ship this way). The web app's query-string routes keep that open. That would be its own ADR.
