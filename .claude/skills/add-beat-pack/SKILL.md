---
name: add-beat-pack
description: Use when creating or changing a beat pack under beats/ (a topic configuration for the newsroom).
---

# Add or change a beat pack

1. Copy `beats/examples/city-hall/` as the starting point. Never edit the example to fit a new topic.
2. Fill in `beat.yaml`: schedule, `max_stories_per_day`, `approval` (default `queue`), budgets, publishers.
3. Fill in `entities.yaml`: every person, organization and event the beat covers, with aliases and X handles. Aliases drive dedupe and memory, so be thorough, but keep each one distinctive: a bare common word like "council" also matches "County Council". A leading "the" is ignored when matching.
4. Fill in `sources.yaml`: watchlist with a trust level per account, RSS, search seeds, document sources. The scout reads each new feed item's full article on the feed's own site; set `full_text: false` on a feed whose pages are paywalled or whose article links point to another domain.
5. Write `style.md` with real example articles and a disclosure line, and a template per story type in `story_types/<type>.md` (breaking, follow_up, preview, recap, stat_feature, brief): how each is built, lede first.
6. Implement or reuse a fact-source connector. It must be read-only.
7. Run the pack validator and its tests. Show the output.

Checklist before finishing:
- [ ] No topic-specific logic added to `packages/`; it all lives in the pack.
- [ ] Budgets set (X reads, LLM spend).
- [ ] Approval mode is `queue` unless the user asked otherwise.
