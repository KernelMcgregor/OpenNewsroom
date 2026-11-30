# 52. Settings on step 1 of Add a beat

Date: 2026-11-30

## Status
Accepted. Step 8 of `docs/beat-settings.md`, first half: the engine, the API and the CLI. The web form follows in its own change. Updates `docs/beat-probe.md` (the never-inferred settings, the interfaces), as `docs/beat-settings.md` said step 8 would.

## Context
`docs/beat-settings.md` moves a beat's settings onto the first step of Add a beat, each with a safe default, so the owner can set how the beat sounds, writes and publishes up front. The probe then asks only about what they left open.

## Decision
- **What can be set now:** a voice preset (Wire or Columnist, ADR 0051), the audience, the editorial line (or neutral), single-source briefs, auto-write, humanize, the sweep schedule, stories per day, the fast lane, approval (`queue` or `auto_after_checks`) and the publishing channels. The rest of `docs/beat-settings.md`'s list waits for the features behind it: research depth and perspectives (step 10), the time zone, quiet hours, fast-lane interval and breaking approval (step 11), and updating the original story (v1.0).
- **The profile keeps them** in a new optional `settings` object (`newsroom_core.probe.settings`), so existing profiles stay valid:
  - **A whole slot:** a setting that covers one (the editorial line; single-source briefs; all three volume and cadence fields; the audience with a preset voice) confirms it at confidence 1 with new `setting` evidence. It's never asked about.
  - **Part of a slot:** a setting that covers only part keeps the owner's fields and leaves the rest to the probe. `apply_settings` runs again after every model update (an answer, a reaction), so the owner's fields always win.
  - **A neutral line** is stored as the neutral sentence, so it's a confirmed value and isn't asked about again.
  - **A playback edit** to a slot is the owner's newer word: it drops the settings that slot holds.
- **Never inferred:** approval, publishing, auto-write and humanize belong to no slot. Only a setting changes them from their safe defaults (`queue`, the site, on, on).
- **The beat is made from them:**
  - `beat.yaml` takes `approval`, `publish` and `writing` (auto-write, humanize) from the settings.
  - A preset voice supplies its Voice, Rules, Banned phrasings and Example articles sections to `style.md`, beside the beat's own Audience and Editorial line.
- **The playback** says each setting no slot holds in a plain sentence, and whether the owner chose it or it's the safe default (`setting_lines`; the API's `Probe.settings`).
- **Checked before any model call:** the preset must exist and the schedule must parse. A bad setting is refused (422 on the API) without spending a call.
- **API and CLI:** `POST /api/probes` takes `settings`. `newsroom beat probe` has one flag per setting, and `--every 3` means every three hours.

## Differences from docs/beat-settings.md
- **State stays per slot, not per field** (that doc's "state and confidence move to the field"). A partly set slot keeps the owner's fields and stays open. A preset voice alone leaves the audience-and-voice slot open, so the probe may still ask about it, but the voice is the preset's whatever the answer says. With a preset chosen, the model's guessed voice lines are dropped, and the playback says "Voice: the <name> preset." A playback edit to the audience keeps the preset.
- **The one confirm question for an ambiguous editorial line** is deferred to the web form's follow-up.
- **Editing the settings that belong to no slot** happens on the web form (step 8, second half). The playback only says them.
- **The settings aren't sent to the model** with the profile. Code applies them, never the model.

## Consequences
- An owner can set a beat up fully on step 1, and the probe asks only about its subject.
- The web form (step 8, second half) sends only the settings the owner changed, so everything left at its default is inferred or keeps its safe default as before.
