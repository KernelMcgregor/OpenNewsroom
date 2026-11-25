# 7. Model access: Claude Code by default, LiteLLM for API keys

Date: 2026-11-25

## Status
Accepted

## Context
The spec requires provider-agnostic model access, a small model for triage and a strong one for writing and verifying, and a verifier that never sees the writer's reasoning. Many people who'd run this already pay for Claude Code and have no API key. Scraped text reaches every model call, so a model must never be able to act on it.

## Decision
- Every call is a `ModelTask`: trusted instructions (system and request, from `prompts/`), untrusted text as separate `Untrusted` items, and a JSON Schema the answer must match. Untrusted text is rendered only inside `<untrusted_data>` blocks; an occurrence of the tag inside the text is neutralised, and nothing else is changed (quotes must survive character for character). Every answer is validated against the schema.
- Three backends behind one `Model` interface:
  - `claude_code` (default): `claude -p` on the user's own Claude Code login. Locked down: `--tools ""`, `--strict-mcp-config`, `--setting-sources ""`, `--disable-slash-commands`, `--no-session-persistence`, a fresh empty working folder, the prompt on stdin, `--json-schema` for typed output, and no `ANTHROPIC_*` or `CLAUDE_CODE_USE_*` variables in its environment, so it always runs on the user's login and never switches to API billing or another provider.
  - `litellm`: any provider LiteLLM supports, with API keys. An optional extra (`newsroom-agents[litellm]`), so a plain install stays light.
  - `scripted`: canned answers for tests. CI never calls a real model; tests that do are marked `live` and deselected by default.
- Model choice is user configuration, not beat-pack configuration: `NEWSROOM_MODEL_BACKEND`, `NEWSROOM_SMALL_MODEL`, `NEWSROOM_STRONG_MODEL`. Shared packs never decide which account pays.
- Calls are stateless, so no call sees another's reasoning.

## Consequences
- Anyone with Claude Code can run the newsroom without an API key; runs count against their plan's usage limits.
- Unattended hosted deployments should use the `litellm` backend with an API key.
- Every agent is testable offline with scripted answers.
