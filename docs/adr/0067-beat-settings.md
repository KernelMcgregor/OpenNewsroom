# 67. Beat settings: every step-1 setting, changed later

Date: 2026-12-01

## Status
Accepted. Step 1 of `docs/memory.md`'s build order. Built so far: the engine and the CLI, the desk API, then the page. The rest of the beat (sources, entities, scope, `news.md`, budgets) come in later PRs that amend this ADR.

## Context
`docs/memory.md` (Settings pages) asks for a beat settings page holding everything chosen in Add a beat, editable later. Until now, a beat's settings could only be chosen once, on step 1 (ADR 0052 to 0066); after that, only by editing an exported `beat.yaml` and importing it again. Three things in the code made a naive edit unsafe:

- `BeatLibrary.save` writes the row whole, so an edit that passed only the configuration would wipe the beat's probe profile and where it was imported from.
- The step-1 settings are spread over `beat.yaml` (approval, cadence, writing, research, breaking) and `style.md` (voice, audience, editorial line), and the voice preset's slug isn't kept in either.
- The mapping from settings to `beat.yaml` lived inside the probe's generator.

## Decision
- **One mapping.** `newsroom_core.beat_settings.beat_with_settings` puts settings into `beat.yaml`. The probe's generator and the settings page both use it, so a setting means the same thing wherever it's set. In the probe, the settings that live in slots (schedule, stories per day, fast lane, single-source briefs) still come from their slots, which have the final word there.
- **Read back with their defaults.** `view` reads every step-1 setting from the beat's row, filling in the engine's default where `beat.yaml` leaves one out (UTC, standard depth, auto-write on, and so on). The older approval name `auto` reads as `auto_after_checks`, the same gate (ADR 0022).
- **A change is every setting.** `change` takes the whole set, as the form shows it. A setting left unset means its default: clearing quiet hours removes them, and the sides go when the depth isn't Deep. `overlay` makes a whole set from a few changes for the CLI, dropping what a change leaves meaningless (the sides below Deep, the fast-lane interval with the lane off, breaking news following an approval that holds every story).
- **Checked before anything is stored.** The probe's `check_settings`, then every pack check (`build_pack`), on the result. A failure stores nothing.
- **Only what a setting owns is touched.** In `beat.yaml`, only its keys, keeping any others in `writing`, `research` and `breaking`, and publish channels step 1 doesn't offer. In `style.md`, only the sections a setting owns (`with_style_section`): the four voice sections for a preset, `## Audience` and `## Editorial line`. A section is rewritten only when its setting changes, so saving the settings as read changes nothing but writing defaults down.
- **The voice is worked out, not stored.** A beat whose four voice sections are exactly a preset's has that preset; otherwise the row says how its voice came about: a preset edited by hand (the profile names it), a custom voice (a fingerprint on the row), or one written by hand. Nothing new is stored, and it works for imported beats, which have no profile. Choosing a preset replaces a custom voice whole: the fingerprint and the profile's `custom_voice` go. A custom voice from samples can't be made here yet: that needs `voice-draft`, a model call, and comes later.
- **The row keeps what an edit doesn't change.** `BeatLibrary.replace` keeps the profile and where the beat was imported from.
- **The profile learns only what changed.** A probe-made beat's profile records the settings changed here, not the whole set the page showed: under ADR 0052 a profile's settings are the owner's word and never asked about again, so defaults merely shown mustn't count as chosen. They go into the slots too, through the probe's own `apply_settings`, because slots have the final word when a beat is generated again; otherwise tuning the beat later would quietly undo the change.
- **No silent overwrites.** A beat row now says when it was last saved (`BeatRow.updated`). A change saves only if the row is still as last read: the check is in the `UPDATE` itself (`WHERE updated = …`), so the desk and the CLI saving at once can't both pass it. The loser gets `StaleBeat` and nothing is written.
- **What the settings can't hold is kept as written.** A hand-written `## Editorial line` longer than the setting allows, or a `beat.yaml` value beyond step 1's range (80 stories a day), reads as unset and is listed in `BeatSettings.kept`; a change leaves it exactly as it was, and the CLI says "as written in the beat's files" rather than guessing (never "neutral" for a line it couldn't show). So is a publish list made only of channels step 1 doesn't offer: the page never shows "The site" for a beat that doesn't publish there.
- **Every change is validated.** `newsroom beat validate`'s fact-source check moves to `newsroom_core.beats.check_data`, and a change runs it before saving, as `docs/memory.md` asks.
- **The CLI.** `newsroom beat settings <slug>` shows every setting; the same flags as `beat probe` change them, and `--quiet off` clears quiet hours.

## The desk API
- `GET /api/beats/{slug}/settings` answers `BeatSettingsPage`: every setting with its default, how the voice came about, what's `kept` as written, and `updated`, the exact time the beat was last saved (ISO 8601, microseconds and zone).
- `POST /api/beats/{slug}/settings` takes `BeatSettingsChange`, every setting plus that `updated`, required, so a page can't skip the stale check by accident. It answers the new page; 422 with the problems a check found; 409 if the beat was saved since; 404 for no such beat. It goes through the same JSON-and-origin guard as every other action.
- The contract's `StepSettings` is a copy of `beat_profile.schema.json`'s `Settings`, so the web app's types are generated from `desk_api.schema.json` like the rest; a test fails if the two drift.

## The page
- `/beats/settings?beat=<slug>`, opened from a gear on the beat's row in the sidebar; on hover or focus it takes the place of the waiting count (on touch screens they sit side by side).
- The step-1 form (`BeatSettingsForm`) in an edit mode, on the white page of the Settings recipe (style guide §7): the voice the beat has is offered as "Keep…" unless it's a preset as it is; a custom voice from samples isn't offered; a setting in `kept` reads "Kept as written"; a schedule of the beat's own cron is offered as "As set: …".
- An audience the beat has can be changed, not emptied: the engine treats an unset audience as "keep it", so the page says so and holds Save rather than appear to clear it.
- One Save for the whole set, enabled only when something would change, and Undo changes. A 409 says someone saved since and offers Reload; a 422 shows the problems.

## Consequences
- A running `newsroom run` reads its beat once, at start, so it uses changed settings from its next start; the CLI says so.
- Not yet: "Tune this beat" (rerunning the probe on a beat), and the rest of the beat.
