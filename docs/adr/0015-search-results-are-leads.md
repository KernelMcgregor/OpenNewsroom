# 15. Web search results are leads, never sources

Date: 2026-11-27

## Status
Amended by ADR 0073: a stored item's trust is each beat's own, not fixed per URL; its url and kind still never change.

Accepted. Amends ADR 0014 and the verifier's rules in ADR 0008.

## Context
ADR 0014 first stored a search hit's page as evidence. The provider's snippet might be its own extract, and the page was meant to be what the publisher wrote. A post-merge security review of the page fetcher found that fetching arbitrary URLs from search results opens problems that are hard to close fully:
- proxy environment variables were followed;
- DNS could rebind between the address check and the connection;
- a slow response could stall the sweep;
- after a redirect, the text was still credited to the original host;
- page chrome and comments became quotable;
- whole pages bloated prompts.

Even the page's own text isn't the clean record a quote needs. The spec already treats posts as leads, not facts.

## Decision
- **New evidence kind `search_result`** (evidence store and story schema). A search hit's title and snippet are stored as plain text under it, with `low` trust. Pages are never fetched. `newsroom_agents.pages` is removed.
- **No quote can come from a search result.** The verifier checks quotes only against other evidence, so a quote found only in a snippet fails.
- **Search results never count toward the sourcing rule,** whatever trust they carry.
  - A claim citing only search results is `needs_review`: a person must confirm it.
  - One citing a search result beside a real source or a data row is judged on those.
  - A date or figure that only a search result gives is also `needs_review`: the snippet's figures are leads, never support.
- **The pipeline never lists a search result as where a quote came from.**
- **A search result never fills a placeholder.** A placeholder is the empty row a story file creates for a source before anything is fetched. Its kind and trust come from the file, and a snippet must not borrow them. Stored kind and trust never change, because the ledger checks them against every story that cites the row.
- **A URL first stored as a search result stays a lead**, even if a feed later serves the same URL. This fails safe: the URL can't be quoted and can't count as a source.
- **Search results can still raise a candidate,** and the desk and writer see them as material. The story they lead to must stand on posts, articles or the beat's data.

## Consequences
- Web search finds stories, and the newsroom's own sources have to confirm them. When nothing else confirms a lead, the story waits for a person with the reason stated.
- Pages fetched by the page fetcher while ADR 0014's first version was on `main` (a few hours, and only with a `TAVILY_API_KEY` set) stay stored as low-trust `article` evidence with the host as their source. No migration rewrites them. A home that ran live web search in that window should reject any story whose quote comes from such a page.
- Fetching a search hit's page (with the protections above) can come back later as its own decision, if it's ever needed.
