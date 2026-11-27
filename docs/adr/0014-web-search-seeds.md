# 14. Web search on full sweeps, from the pack's seeds

Date: 2026-11-26

## Status
Accepted

## Context
Slice 5 calls for web search. The spec's layer 2 (agentic expansion) detects a spike, has a planner write a reporter's questions, turns them into X and web queries, and scores sources. The planner is a new prompt, and prompts change only with an eval. Sources already carry `search_seeds`, and the fast lane (ADR 0012) has, until now, run the same sweep as the full one.

## Decision
- `newsroom_agents.web_search` defines a pluggable `WebSearch` (`search(query, days)`), with Tavily as the built-in provider (`TAVILY_API_KEY`). It uses only the standard library: no new dependency.
- Full sweeps, never the fast lane, run each of the pack's `search_seeds` once, for news since the sweep's feed window. That gives the two lanes different jobs.
- A hard daily budget, `beat.yaml` `budget.searches_per_day`, is checked before every call. Each call is counted before it's made, since a failed call can still be billed. Unset or 0 means no web search. A spent budget is reported, and the remaining seeds are skipped.
- The key is trimmed (a CRLF `.env` leaves a stray `\r`) and refused if it still holds control characters. It goes only in an Authorization header that isn't forwarded on redirects. Transport errors are reported by kind only, never by message, because a message can echo the request headers. The same now applies to `X_BEARER_TOKEN`.
- Results are stored as `article` evidence with `low` trust, with the site's host name (without `www.`) as the source. Replies are capped at 10 results of 8,000 characters each, and the text is reduced to plain text like a feed's. Hits on x.com, twitter.com or a configured feed's own site are dropped: those URLs come from their own sources, and the evidence store keeps the first version of a URL forever. They are untrusted data like everything else and go through the inbox, the desk and the verifier's sourcing rule. One low-trust result alone never satisfies the sourcing rule.
- A failing search is reported with the sweep and never affects the X cursor.

## Consequences
- The planner step (questions to targeted queries), X searches built from aliases, and spike detection are still to come. They need a prompt and an eval.
- The verifier's sourcing rule (ADR 0008) counts any two sources from different owners as independent, so two low-trust sites together pass it. Owners are compared by name, so a feed article (owned by the feed's title) and a search hit from the same outlet (owned by its host) also count as two, and so do copies of one wire story on several sites. While every story waits for a person (verifier v1), that person sees the sources. Whether low-trust sources should count toward independence is for verifier v2.
- Seeds are fixed strings, so their results repeat. The inbox keeps repeats from becoming second candidates.
