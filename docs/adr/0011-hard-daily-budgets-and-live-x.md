# 11. Hard daily budgets, and the live X client

Date: 2026-11-26

## Status
Accepted

## Context
X's API is pay-per-use (about $0.005 per post read) and model calls cost money or plan usage. The spec requires daily read budgets per beat, enforced before every X call, and a model budget (`beat.yaml` `budget`).

## Decision
- Metered spend is recorded in a `usage` table per beat, kind (`x_reads`, `llm_usd`) and UTC day (migration 0004, `newsroom_memory.usage.UsageLedger`).
- **X** (`newsroom_agents.x_api.XApiSource`): recent search over the watchlist (`(from:a OR from:b) -is:retweet`, split under X's 512-character query limit, since clamped to the 7 days recent search covers). Before every page it reads today's total and asks for at most what's left (X's page is 10 to 100 posts); below 10 left it makes no call. Reads are recorded per page as everything X returned, posts and author records alike: X may bill both, so the count errs high. Only posts from the requested handles are kept. Long posts are read whole (`note_tweet`) and X's HTML escaping is undone, so quotes match what the person wrote. The token goes in an unredirected header, so it is never forwarded to a redirect's host. When a watchlist needs several queries, the one searched first rotates by UTC day, so a budget that runs out part-way doesn't always leave out the same handles. A failed page (including a 429) raises only if nothing was read yet; after that, what was paid for is kept and the problem is reported with the sweep. There's no retry or backoff yet. Handles are validated before they go into a query, and the token never appears in an error. `newsroom run` uses it when `X_BEARER_TOKEN` is set and the run isn't `--offline`; otherwise the pack's recorded posts.
- **Models** (`newsroom_agents.budget.BudgetedModel`): every call checks today's spend against `llm_usd_per_day` first and records the call's cost after, including failed calls that cost money. A call whose cost the backend doesn't report is recorded as an estimate ($0.05), never as free. The limit stops at the first call past it: a call in flight can't be cut off, so a day can overshoot by one call. With the Claude Code backend the cost is its API-equivalent figure, which still bounds a beat's share of the plan.

## Consequences
- A runaway sweep stops within one call of the beat's daily limit. A spent model budget ends the sweep with one reason and the count of candidates not processed; a spent X budget is reported with the sweep.
- The check-then-record pattern assumes one process per beat at a time. The scheduler runs sweeps one after another in a single process; two `newsroom run` commands started at once could each pass the check.
- Each sweep re-reads X from its `since` time. Reading only what's new (since the last successful sweep, or X's `since_id`) comes with the scheduler.
- The live X path is tested against a fake API; its first real use needs a token and should be watched.
