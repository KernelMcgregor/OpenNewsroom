# 11. Hard daily budgets, and the live X client

Date: 2026-11-26

## Status
Accepted

## Context
X's API is pay-per-use (about $0.005 per post read) and model calls cost money or plan usage. The spec requires daily read budgets per beat, enforced before every X call, and a model budget (`beat.yaml` `budget`).

## Decision
- Metered spend is recorded in a `usage` table per beat, kind (`x_reads`, `llm_usd`) and UTC day (migration 0004, `newsroom_memory.usage.UsageLedger`).
- **X** (`newsroom_agents.x_api.XApiSource`): recent search over the watchlist (`(from:a OR from:b) -is:retweet`, split under X's 512-character query limit, since clamped to the 7 days recent search covers). Before every page it reads today's total and asks for at most what's left (X's page is 10 to 100 posts); below 10 left it makes no call. Reads are recorded as posts are returned. Handles are validated before they go into a query, and the token never appears in an error. `newsroom run` uses it when `X_BEARER_TOKEN` is set and the run isn't `--offline`; otherwise the pack's recorded posts.
- **Models** (`newsroom_agents.budget.BudgetedModel`): every call checks today's spend against `llm_usd_per_day` first and records the call's cost after. With the Claude Code backend the cost is its API-equivalent figure, which still bounds a beat's share of the plan.

## Consequences
- A runaway sweep can't spend more than the beat allows in a day; the run reports the budget as the reason it stopped.
- The live X path is tested against a fake API; its first real use needs a token and should be watched.
