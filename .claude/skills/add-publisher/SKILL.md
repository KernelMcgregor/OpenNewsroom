---
name: add-publisher
description: Use when adding or changing a publisher plug-in in packages/publishers (site, webhook, X, Ghost, WordPress, etc.).
---

# Add or change a publisher

Track the work on its GitHub issue with the `work-an-issue` skill: label it when you start, comment your plan and your report, and file an issue for anything you find outside the task.

A publisher turns a verified story (its database row, the source of truth: ADR 0033) into one channel's format. It never edits the story.

1. Implement the interface: `render(story) -> payload` and `publish(payload) -> result`.
2. `render` must be pure and deterministic, so test it with snapshot tests from fixture stories.
3. `publish` handles auth from environment variables, retries with backoff, and returns the remote ID/URL to record in the story's `channels` frontmatter.
4. Embeds: convert standalone URLs via oEmbed, with a plain-link fallback.
5. Respect `schedule_gap` and the beat's approval mode. Never publish a story whose status isn't `approved`.
6. Add the publisher to docs (the spec's publisher table) and `.env.example`.

Checklist:
- [ ] Snapshot tests for `render`; mocked tests for `publish` (no live calls in CI).
- [ ] No secrets in code or logs.
- [ ] Failure leaves the story unpublished and logged, never half-published silently.
