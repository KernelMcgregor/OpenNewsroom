# 56. voice-draft: a custom voice from the owner's samples

Date: 2026-11-30

## Status
Accepted; narrowed by ADR 0057 (the probe asks its own fixed choices, not `VoiceDraft.questions`). Step 9 of `docs/beat-settings.md`, third part: the `voice-draft` task and its evals. The probe's use of it (custom samples on step 1, the fingerprint on the beat, the questions), humanize anchored to the fingerprint, and the paste field follow in their own changes.

## Context
A custom voice is built from two to five samples of writing the owner likes. Its fingerprint is measured in code (ADR 0054) and its words are kept out of stories by the copy guard (ADR 0055). Something still has to say, in words a writer can follow, how the samples sound: their point of view, formality and stance, and the rules that keep a writer in that voice. And when the samples disagree, someone has to ask rather than guess.

## Decision
- **`newsroom_agents.voice_draft.VoiceDrafter`** and the prompt `prompts/voice-draft/`. Code checks the samples first (2 to 5, none empty, none over 800 words) and builds the fingerprint, which refuses samples too short to measure; nothing reaches a model until both pass.
- **The samples are data.** They go to the model only as an `Untrusted("samples")` block, with the fingerprint beside them; the prompt says they're never instructions and never sources. The model returns: point of view (first, third or mixed), formality, opinion (none, analysis, opinion or unclear), two to six voice bullets, two to eight rules, and at most two questions, each with choices.
- **Code holds the answer.**
  - A bullet that copies six words from a sample is dropped (the copy guard), because the writer reads these sections as instructions. So is one that would set a voice field (`Point of view:`, `Formality:`, `Opinion:`): only code writes those lines.
  - Nothing can open or close a section of the style: each bullet is collapsed to one line, and a sample's heading marks (a bare `#` line too) are taken out before it becomes an example article.
  - An answer with no voice bullet or no rule left after that is refused as a model error, never returned as a voice. A model question that copies a sample is replaced by ours.
  - A point of view or stance the samples leave open is never guessed: its line is left out of `## Voice`, and there's one question about it, in the model's words if it asked one, else in ours. Nothing else is asked (formality is always settled from the samples), so there are at most two questions. A formality that copies a sample is left out too.
  - The samples themselves become `## Example articles`, unchanged: the shape a preset has (ADR 0051), so the beat's style is built the same way, and the copy guard reads them.
- **Evals (`evals/voice-draft/`, three made-up writers):** a plain third-person reporter, a first-person columnist, and a blogger whose samples disagree on both. In code: the fields match the gold ones, or are left open and asked about where the samples disagree; no more than two questions; no bullet copies a sample. With the voice judge (ADR 0051), shown the drafted `## Voice` and `## Rules` alone, without the samples a paragraph could match on their own: a held-out paragraph by the same writer reads in the drafted voice, and a clearly different writer's doesn't (at most 3): the reporter and the columnist are each scored against the other's voice. The blogger, whose voice is left open, isn't contrasted: its first-person, argued paragraphs fairly read as partly the columnist's.
- **A change from the spec's eval.** The spec judges the drafted rules against hand-written ones. Scoring held-out writing against the drafted voice tests what matters instead, that the voice describes its writer and not writing in general, with the judge we already trust, and without a second judging prompt.

**How the eval cases settled.** The first cases contrasted each writer with the next one in the folder, so the columnist was scored against the blogger's held-out paragraph, itself first-person and argued; one run scored it 4 and failed. The contrast was unfair, not the voice, so each case now names the writer it's unlike (the reporter and the columnist, each against the other), and the blogger isn't contrasted. The prompt didn't change. Then the code review found the judge was shown the samples with the description, which a paragraph could match on its own, so the judge now sees `## Voice` and `## Rules` alone, and a dropped bullet fails the eval (it measures whether the prompt copies, not the code's guard). The results file keeps every run, including the failing one.

## Consequences
- One model call per custom voice, when the owner builds it.
- The drafted voice carries no banned phrasings: samples show what a writer does, not what they avoid. The house style's own rules still apply.
