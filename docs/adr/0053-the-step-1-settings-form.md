# 53. The step-1 settings form

Date: 2026-11-30

## Status
Accepted. Step 8 of `docs/beat-settings.md`, second half: the web form on step 1 of Add a beat, after the engine, API and CLI (ADR 0052). Narrows ADR 0052's note on editing the settings no slot holds.

## Context
ADR 0052 lets `POST /api/probes` take the owner's settings and says them back in the playback. The desk had no way to choose them.

## Decision
- **Step 1 shows every setting at its default,** in five groups as the Settings page lays them out (a label and one line of help, then the control): Voice (Let the probe decide, or a preset from `GET /api/voices`, with its example paragraph), Angle (audience, editorial line), Writing (auto-write, humanize, single-source briefs), Cadence (sweep schedule, stories per day, fast lane) and Publishing (approval, channels). A form on the white page uses plain checkboxes, not the glass switch.
- **Only what the owner changes is sent.** Anything left alone is inferred from the description, or keeps its safe default, exactly as before. Text is trimmed; an empty audience is left to the probe; an emptied editorial line is the owner choosing neutral. At least one channel stays ticked.
- **Without the presets** (the voices call fails), step 1 still works: the voice is left to the probe.
- **The rail and the playback say the settings,** one sentence each, with "(default)" after the ones the owner didn't choose.
- **The playback's footer and the last step follow the approval choice.** The probe gains `publishes_alone` (true only for `auto_after_checks`), so the desk never parses a sentence to know it. With it, they say clean stories publish on their own and the rest wait; otherwise, as before, every story waits.
- **Changing a setting after Start** means starting again. The playback says so. Editing them in the playback needs an API to change a probe's settings; it waits, with the editorial line's confirm question (ADR 0052).

## Consequences
- The publish gate is unchanged: `auto_after_checks` still publishes only stories that pass the verifier (`_may_publish_alone`), and it is never chosen for the owner.
- Step 1 is longer. Everything on it is optional, and the Start button stays where it was relative to the form's end.
