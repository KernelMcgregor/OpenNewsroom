# 55. The copy guard

Date: 2026-11-30

## Status
Accepted. Step 9 of `docs/beat-settings.md`, second part: the six-word copy guard, in the verifier. Adds check 7 to the spec's Verification section.

## Context
A voice's example articles teach the writer how a beat sounds. For a preset they're made-up paragraphs; for a custom voice they're the owner's pasted samples, which may be someone else's writing. The writer reads `style.md` as instructions, so nothing in the prompt can promise that the examples' words stay out of a story. The spec asks for a guard, adapted from ADR 0036's (which keeps example stories' words out of a beat's profile): no run of six words from a sample reaches a story.

## Decision
- **`newsroom_agents.copying.copied(copy, examples, evidence)`** returns each stretch of the copy built from runs of six words in the examples. It works on decoded text (entities, look-alike marks), casefolded, with punctuation and markup ignored, so a disguised copy is still a copy: capitals, hyphens, an entity for a space, a line break, curly or straight apostrophes, zero-width marks and soft hyphens inside a word, full-width letters (NFKC), and quote marks at a word's ends all read as the plain word. Overlapping runs are reported as one stretch, as it reads in the copy.
- **Evidence excuses a run.** A run that the story's *cited* evidence also has is the source's words, and the story may report them. Only evidence a claim cites counts: material the writer was given but didn't cite (an injected low-trust post repeating an example, say) excuses nothing.
- **In the verifier, for every voice.** `Verifier(..., examples=...)` takes the beat's `## Example articles`; the pipeline passes them. The copy and claims are checked. A hit is a fixable problem that names the words ("the copy repeats "…" from the voice's example articles: say it in the story's own words"), so it goes back to the writer in the revise loop; one that survives the revisions blocks the story, like any fixable problem. It applies to presets and custom voices alike, and to a beat's own hand-written examples.
- **Not at approval.** The re-check at approval (`Queue._reverify`) re-reads present-day facts; the guard ran when the story was written, and a person approving a blocked story has seen why it was blocked.
- **Stories a person writes** skip the verifier (ADR 0046), so the guard doesn't read them: the samples are the owner's own configuration.
- **The voices eval** also fails a draft that copies its preset's examples.

## Consequences
- Checked against every stored eval draft: none of 78 voice-preset drafts or 134 writer drafts would have been flagged, so on today's prompts the guard costs nothing and catches what it should when a model does copy.
- Six words is ADR 0036's threshold. Common six-word phrases can trip it if an example happens to use one; the fix is a revision in the writer's own words, never a publish.
