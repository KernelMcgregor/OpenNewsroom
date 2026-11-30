# 59. The custom voice on the desk

Date: 2026-11-30

## Status
Accepted. Step 9 of `docs/beat-settings.md`, last part: the web desk's side of the custom voice (ADR 0057). With it, step 9 is done.

## Context
The probe can build a beat's voice from the owner's samples and asks what they leave open as `choice` questions (ADR 0057), but the desk had no way to paste samples, and showed a `choice` question as tick-any-that-apply chips with a free-text box, which the API then refused unless one choice was named.

## Decision
- **Step 1.** The voice choice gains "Your own writing". Choosing it opens two paste boxes, one per sample, with "Add another sample" up to five and Remove above two. A line says what samples are for: they show the voice, they're never a source, and no six words in a row from them reach a story (ADR 0055).
- **Checked before Start.** Start stays off, with the reason beside it, until there are 2 to 5 samples, none over 800 words, and about 60 words between them; the desk API checks exactly and its refusal is shown as any other.
- **Sent as samples.** "Your own writing" is never sent; `voice_samples` is, trimmed, empties dropped. Samples pasted and then abandoned for a preset aren't sent.
- **A choice is one choice.** A question in `choice` mode is answered with radios, one of its choices exactly as written, with no own-words box: "Choose one."

## Consequences
- A custom voice can now be made from the desk as well as the CLI (`--sample`).
- The playback still says the voice, never edits it: changing it means starting again (ADR 0053).
