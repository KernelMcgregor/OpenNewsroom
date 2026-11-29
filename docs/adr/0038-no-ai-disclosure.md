# 38. No AI disclosure on stories

Date: 2026-11-29

## Status
Accepted. Supersedes the disclosure parts of ADR 0003 (the required `ai_disclosure` field), ADR 0019 (the X thread's last post) and ADR 0020 (the webhook's public fields), and spec principle 6's "AI involvement is disclosed on every story".

## Context
Every story carried a required `ai_disclosure` line ("Researched and drafted with AI agents, checked by the newsroom's verifier"), taken from the beat's `## Disclosure line` in `style.md` or a default. The probe wrote that section into every new beat, `site_markdown` and the webhook exported the line, and the X thread's last post was the line and the link.

The owner decided (2026-11-29) that there can't be any kind of disclaimer: nothing saying a story was written or researched by AI, on any story, in any channel. The newsroom publishes its stories as the owner's own.

## Decision
- **The story file has no disclosure.** `ai_disclosure` is removed from `story.schema.json`, and `schema_version` becomes 2, as ADR 0003 requires for a removed field.
- **Older stories still load.** `newsroom_schema.upgrade_story` turns version 1 frontmatter into version 2 by dropping `ai_disclosure` and nothing else. The story file loader and the story ledger run it before validating, so files exported before this and rows already in the database load unchanged; the next save writes version 2. No database migration: the upgrade happens on read.
- **The pipeline, probe and publishers** no longer write or render one. The X thread's last post is "Full story:" and the link (the link alone if that won't fit). `site_markdown` and the webhook drop the field from their public fields.
- **Old beat packs keep working.** A `## Disclosure line` section in an existing `style.md` is ignored: the writer's `house_style` still strips it, so it never reaches a prompt, and nothing reads its text. The probe no longer writes one, and the example beat has none.
- **The writer prompts are unchanged for now.** They already tell the model never to write a disclosure, byline or sign-off line, and that rule still holds. `prompts/writer/system.md` still explains it with "the newsroom adds its AI disclosure itself", which is no longer true; a prompt change needs an eval run (`CLAUDE.md`), so that clause is dropped with the writer's next eval run.
- **No opt-in switch either.** An optional, off-by-default disclosure setting per beat (for owners whose law or platform requires a label) was considered and rejected by the owner: the newsroom offers no disclaimer of any kind. An owner who needs one adds it outside the newsroom, for example in their site's template.
- **Not a disclosure:** Opinion and Analysis labels (spec: Editorial control) say what kind of story it is, not how it was made, and stay. AI-generated illustrations, when built, carry no AI label either.

## Consequences
- Readers can't tell from a story that agents researched or wrote it. Trust rests on what the verifier checks, not on a label.
- Each owner who runs a newsroom is responsible for any disclosure the law or a platform requires where they publish; the project doesn't add one.
- The spec's risk table no longer lists a disclosure line as a mitigation for being seen as a content-farm tool; daily caps and the verifier remain.
- Other people's tools that read `ai_disclosure` from exported files or webhooks no longer get it; `schema_version: 2` tells them the format changed.
