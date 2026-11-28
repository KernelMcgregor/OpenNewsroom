# 30. Corroboration: look for a second outlet before writing a one-outlet story

Date: 2026-11-27

## Status
Accepted

## Context
On the first live sports run, almost every story rested on one medium-trust outlet. So nearly every claim was `needs_review`, and stories without the beat's opt-in were skipped as leads (ADRs 0021, 0026).

Other outlets often report the same news within hours. The spec's layer 2 calls for targeted searches after a story is planned. Its first, cheapest job is to find that second outlet.

We considered three ways to do it:
- **Importing GPT Researcher:** about 120 dependencies, its own model layer with API keys, and no claim checking.
- **Importing STORM (`knowledge-storm`):** a pinned old DSPy, `sentence-transformers` with PyTorch, and Qdrant.
- **A small step of our own.** It needs no dependencies. It runs on the beat's own outlets, budgets and evidence store, and leaves the checking to the verifier.

The third wins for this job. STORM's perspective-guided question planning stays the plan for assignments' research.

## Decision
- **One outlet is one source.**
  - An article (or document, or video) belongs to its URL's site (ADR 0025's `site()`). An X post belongs to its account.
  - Two pieces of evidence share an owner when they share a site, or the name a feed gives its outlet (`verifier.count_owners`). So "The Herald" and "herald.example" are one owner, as are the outlet's hosts (www, news, ...), and so are one feed's items on two domains (bbc.co.uk and bbc.com). This is never less strict than either rule alone, and it closes the gap ADR 0027 left open.
  - The sourcing rule, the verifier's per-claim rule, `backed` and the publish gate all count owners this way.
- **When it runs.** A story is corroborated before the sourcing rule when its decided evidence spans fewer than two independent outlets and none is high trust. Low-trust posts and web search results don't count as outlets.
  1. **Stored articles first.** The step looks at articles from the beat's other outlets: RSS feeds in `sources.yaml` with medium or high trust and `full_text` not off, that the story doesn't already have.
     - An article qualifies if it was published (or, undated, first read) in the last 3 days, isn't already cited by one of our stories, and its opening (headline and lede, 300 characters, ADR 0028) names who the story is about: two of the candidate's subjects, or its one.
     - This step is free and runs offline too.
  2. **Then web search.** It runs only if step 1 finds nothing and the beat has web search. It's one search for the story's angle, limited to the **hosts** those outlets publish on: the feed's own host, and the site behind a `feeds.`/`feed.`/`rss.` host.
     - Hosts are never learned from stored pages: on shared hosting, another feed's pages, with another trust, live on sibling hosts.
     - A hit on any other host is never fetched, including another tenant of a shared host such as substack.
     - A hit is read with the article reader (ADR 0025), checked against the outlet's own feed address, so its port and redirect rules apply.
     - It's kept only if its opening names the story's subjects.
     - It's stored as an article with that feed's trust, under the page's own words, never the search provider's title.
     - A URL already stored as an outlet's article is reused, and a URL stored as a search lead stays a lead (ADR 0015).
     - The search counts in the daily search budget, on any lane.
  3. **Limits.** At most 2 outlets are added per story. Failures, a spent budget and unreadable pages are logged as notes, and the story goes on.
- **What corroboration adds never makes a story better sourced by itself.**
  - The added articles join the evidence. They're material for the writer, and sources the verifier may find state its claims (ADR 0027).
  - The sourcing rule, which is code only and needs no model, ignores them. So a story that had one outlet stays thin: short, and never published without a person (ADR 0022).
  - A lead that finds another outlet reporting it becomes such a short story instead of being skipped. A person checks it.
- **Logging.** Each attempt is logged as a `corroborated` event under the candidate's key, with the evidence added and the notes. The key is computed before corroboration, so all of a candidate's events share it.
- **`WebSearch.search` takes optional `domains`.**

## Consequences
- **Claims both outlets state can pass without a person:** the verifier counts the second outlet where the judge finds it states the claim. A one-outlet story still waits for a person, and its length stays a brief's. Letting a verified second outlet lift that is a follow-up that needs its own decision.
- **Live result.** On the live run's single-outlet stories, the stored-article step found no second outlet. One sweep's 24 stored articles held none. The step pays off as days of feeds accumulate. Web search (`TAVILY_API_KEY`) is what finds most second outlets.
- **An outlet whose articles live on a host other than its feed's (and not behind a `feeds.` host) gets no search hits.** Its articles the feeds brought in still corroborate.
- **A page that opens with a byline or dateline and names its subjects later is missed.** This only ever misses a match; it never adds one.
- **Matching is by the beat's entities in an article's opening, not by meaning.** A related article about the same people can still be added. It backs nothing the judge doesn't find it states, but the writer sees it.
- **Search budget.** Fast-lane sweeps can now spend search budget on corroboration before a full sweep's search seeds run.
- **Shared store.** The evidence store is shared by a home's beats, and a stored article keeps the trust of the beat that stored it first. If two beats rate one outlet differently, the first rating stands for both.
- **Same organisation, two owners.** An outlet's X account and its website are two owners (an account and a site), as before.
- **Assignments don't corroborate yet.** They already search the topic (ADR 0023).
