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
- Results are stored as `article` evidence with `low` trust, with the site's host name (without `www.`) as the source. Replies are capped at 10 results of 8,000 characters each.
- **The snippet is never evidence.** A provider's `content` may be its own extract or summary, and quotes are checked against evidence. The snippet only decides whether a hit names the beat's entities. For those hits, the page itself is fetched, and its plain text (title, then page) is stored: what the publisher wrote. If the page can't be fetched, only the title is stored.
- **Pages are fetched with `newsroom_agents.pages.PublicPageFetcher`.** Their URLs come from search results, so they are untrusted. Only http(s) URLs on hosts that resolve to public addresses are fetched, and every redirect is checked again. Pages are capped at 2 MB and must be text. DNS rebinding between the check and the connection is not covered.
- **Dropped hits:**
  - undated hits, since there's no telling whether they're news;
  - hits on x.com and twitter.com;
  - hits on a configured feed's site, its parent domain, or their subdomains. Those URLs come from their own sources, and the evidence store keeps the first version of a URL forever.
- A malformed key is reported, and the sweep carries on without search. They are untrusted data like everything else and go through the inbox, the desk and the verifier's sourcing rule. One low-trust result alone never satisfies the sourcing rule.
- A failing search is reported with the sweep and never affects the X cursor.

## Consequences
- The planner step (questions to targeted queries), X searches built from aliases, and spike detection are still to come. They need a prompt and an eval.
- The verifier's sourcing rule (ADR 0008) counts any two sources from different owners as independent, so two low-trust sites together pass it. Owners are compared by name, so a feed article (owned by the feed's title) and a search hit from the same outlet (owned by its host) also count as two, and so do copies of one wire story on several sites. While every story waits for a person (verifier v1), that person sees the sources. Whether low-trust sources should count toward independence is for verifier v2.
- The budget is spent seed by seed, sweep by sweep: with 2 seeds and 8 full sweeps a day, 16 searches. A budget below seeds × sweeps runs out partway through the day, and later sweeps get no search.
- Seeds are fixed strings, so their results repeat. The inbox keeps repeats from becoming second candidates.
