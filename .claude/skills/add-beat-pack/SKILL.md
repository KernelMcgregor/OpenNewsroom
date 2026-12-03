---
name: add-beat-pack
description: Use when creating or changing a beat pack under beats/ (a topic configuration for the newsroom).
---

# Add or change a beat pack

Track the work on its GitHub issue with the `work-an-issue` skill: label it when you start, comment your plan and your report, and file an issue for anything you find outside the task.

0. Most beats are made in the desk with "Add a beat" (the beat probe) and live in the database (ADR 0034). Write a pack folder by hand to share a beat or to ship an example; `newsroom beat export <slug> <folder>` writes one from an existing beat.
1. Copy `beats/examples/city-hall/` as the starting point. Never edit the example to fit a new topic. Set `name` (how the desk shows it) and `description` in `beat.yaml`.
2. Fill in `beat.yaml`: schedule, `max_stories_per_day`, `approval` (default `queue`), budgets, publishers, and `single_source_briefs` (default off) if one medium-trust outlet should be enough for a short story (it always waits for a person).
3. Fill in `entities.yaml`: every person, organization and event the beat covers, with aliases and X handles. Aliases drive dedupe and memory, so be thorough, but keep each one distinctive: a bare common word like "council" also matches "County Council". A leading "the" is ignored when matching.
4. Fill in `sources.yaml`: watchlist with a trust level per account, RSS, search seeds, document sources. The scout reads each new feed item's full article on the feed's own site; set `full_text: false` on a feed whose pages are paywalled or whose article links point to another domain.
5. Optionally write `news.md`: what counts as news on this beat beyond the general rules (for example, that public feuds, opinion or trash talk are news here). The desk editor follows it; run the desk evals with a case or two of your own.
6. Write `style.md` with real example articles (no disclosure line: stories carry none, ADR 0038), and a template per story type in `story_types/<type>.md` (breaking, follow_up, preview, recap, stat_feature, brief): how each is built, lede first.
7. Implement or reuse a fact-source connector. It must be read-only.
8. Run the pack validator (`newsroom beat validate <folder>`) and its tests. Show the output. Then `newsroom beat import <folder>` (with `--replace` for a beat the newsroom already has).

Checklist before finishing:
- [ ] No topic-specific logic added to `packages/`; it all lives in the pack.
- [ ] Budgets set (X reads, LLM spend).
- [ ] Approval mode is `queue` unless the user asked otherwise.
