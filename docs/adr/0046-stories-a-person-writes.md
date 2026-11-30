# 46. Stories a person writes

Date: 2026-11-30

## Status
Accepted (owner's decision, 2026-11-30). Step 5 of `docs/beat-settings.md`. Amends the trust rules in `CLAUDE.md` and the spec's Verification section, which until now applied to every story: the verifier and the exact-quote block now apply to machine-written copy. Builds on ADRs 0044 and 0045 (auto-write).

## Context
With auto-write off, a story waits after its research and outline (ADR 0044). `docs/beat-settings.md` gives the owner a second way on from there: "I'll write it". A story a person writes is their work. Running it through the verifier would make the newsroom's agents judge, block or rewrite a person's copy, which is not what the owner asked for. But the newsroom's own memory must never mistake it for checked.

## Decision
- **The rules, amended.** "Nothing publishes without passing the verifier, or an explicit human approval" already allows this: a person's story publishes only when a person approves it, never through the publish gate. "Quotes must match stored evidence exactly" is enforced by blocking for machine-written copy only. In a person's story, a quote that doesn't match is shown to them as a warning and they decide. Agents never write or edit a person's story.
- **`author`** joins the story file (`agent` or `human`, default `agent`), and `schema_version` becomes 3. `upgrade_story` reads versions 1 and 2 as version 3, written by agents. `ready_to_write` (ADR 0044) is part of version 3 too.
- **Writing one** (`Pipeline.write_by_hand`; `newsroom queue draft`) takes a waiting story's headline, dek and body from a person. The story is saved as `queued`, `author: human`, with the waiting story's sources and no review. In the event log it is `drafted_by_hand`, with who wrote it and the quote warnings.
  - **Quote warnings:** the verifier's quote matcher (`quotes.quote_problems`) runs against the story's stored evidence.
  - **Claims:** the claim extractor runs on the copy, with no judge, and every claim is stored as `needs_review` with no sources. If the extractor fails, the story is saved with no claims and that's logged; since ADR 0047, an outage doesn't stop the save either.
- **A claim with no sources** is allowed only in a person's story. The story schema says so with an `if`/`then` (an agent's claims need at least one source), which the story file check runs. The generated Pydantic model can't express it, so the schema check is the one that holds.
- **Facts about the present** in a person's story are the person's, as they wrote them. The rule that such facts come from fact sources at publish time, not model memory, is about what agents write; nothing re-reads a person's titles or numbers against the data, and the desk and CLI say so when it's saved.
- **Two writers can't both win.** Saving a person's copy, and saving a Write article for the same waiting story, each succeed only if the story is still `ready_to_write`, checked and changed in one transaction (`StoryLedger.save(expect_status=...)`). The ledger also refuses an agent's claim with no sources, whatever path the story came by.
- **Approving one** re-checks nothing. The person's approval is the check: no re-verification, no `despite_problems`. The publish gate never publishes one on its own, and the queue refuses the gate's approver for a person's story, so this doesn't rest on wiring alone.
- **Consistency:** a later story is compared only with what agents wrote and checked. A person's published claims are never treated as checked facts (ADR 0018).

## Consequences
- Readers can't tell a person's story from a checked one (ADR 0038). That is the owner's choice, and the internal record keeps the difference.
- The quote rule now has two enforcement levels. Anything that changes the verifier or the quote matcher must keep `author: human` stories out of blocking. Any agent step that touches copy, such as humanize (step 6), must skip `author: human` stories.
- The owner approved this change to the trust rules on 2026-11-30, when asked directly before any of it was built.
