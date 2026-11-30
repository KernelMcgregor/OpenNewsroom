# 57. A custom voice in the probe

Date: 2026-11-30

## Status
Accepted. Step 9 of `docs/beat-settings.md`, fourth part: the probe uses `voice-draft` (ADR 0056). Humanize anchored to the fingerprint and the paste field on step 1 follow in their own changes. Narrows one point of ADR 0056 (who writes a voice question's words).

## Context
`voice-draft` turns two to five samples into a voice's sections, a fingerprint, and the fields the samples leave open. The probe has to take the samples on step 1, ask about what's open, and make the beat with the voice and its fingerprint.

## Decision
- **The setting.** `settings.voice_samples` in the beat profile: 2 to 5 samples, never with a preset `voice`. `check_settings` holds them to what `voice-draft` would refuse (count, length, enough words to measure), before any model call.
- **Drafted first.** `ProbeSession.start` drafts the voice (`Prober.draft_voice`, the strong model, `voice-draft`'s own prompt, not one of the probe's) before the profile, so a failed call spends nothing else. The profile keeps it as `custom_voice`: the drafted style sections, the fingerprint, and the fields still open.
- **A whole voice.** Like a preset, a custom voice replaces the model's guessed voice lines in the audience-and-voice slot; with an audience setting too, the slot is confirmed.
- **Asked first, answered in code.** Each open field (point of view, whether stories argue) is the first question asked, in a new mode, `choice`: code's own words and fixed choices (`voice_draft.CHOICES`), not the model's. ADR 0056 kept the model's question when it wrote one; the probe doesn't, because an answer has to settle a value, and the model's choices can't be mapped to one reliably; the probe uses `VoiceDraft.open`, and `VoiceDraft.questions` is left to the evals. A free-text answer with a negation outside the choices' own words ("no opinion", "not first person") is refused too, never read as what it names. The answer is read in code (`choice_for`): the one choice it names, else the one value its words point to ("just report"); naming none or more than one is refused with what to choose, and the CLI asks again. It writes the field's line into the voice (`settle`); no model call. These questions count toward the probe's question limit, but not toward the audience-and-voice slot's own, so the audience can still be asked about.
- **The beat.** `generate.py` treats a custom voice as it does a preset: its Voice, Rules and Example articles go into `style.md`, the beat's audience and editorial line beside them, and its fingerprint onto the beat's row (`voice.json` on export, ADR 0054). The copy guard (ADR 0055) reads its examples like any other.
- **Kept from the other model calls.** The probe's other tasks (ask, update, edit, classify, react, hypothetical) see the profile without `custom_voice`, as they see it without `settings`: code applies it, and it holds the owner's samples. A voice answer isn't among the answers a reaction is checked against, so no follow-up can contradict it into a question whose answer the voice would ignore.
- **Said back.** The playback's voice sentence names the custom voice, its point of view and label, and anything still open.
- **Interfaces.** `POST /api/probes` takes `settings.voice_samples`; a probe question's mode can be `choice`. `newsroom beat probe --sample FILE` (2 to 5 times) reads each file as a sample.

## Consequences
- One more model call when a beat starts from samples.
- A field left open (the owner said "enough" first) stays out of the voice: the writer gets no point-of-view or opinion line, and the beat carries no label, until the owner sets one in `style.md`.
- The web desk shows a `choice` question like any other until the paste field's change gives it single-choice controls.
