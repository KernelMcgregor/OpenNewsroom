# 64. Breaking stories' approval

Date: 2026-11-30

## Status
Accepted. Step 11 of `docs/beat-settings.md`, first part: breaking stories' approval, in the publish gate and on step 1. Narrows the publish gate (ADR 0022). The cadence settings (time zone, quiet hours, fast-lane interval) follow in their own change.

## Context
With the publish gate on, a story that passes every check with no doubt, and rests on more than one source, publishes on its own (ADR 0022). Breaking stories are the likeliest to rest on one early report and to be overtaken by the next. The spec says a breaking story always waits for a person by default, even on a beat that publishes clean stories alone, and that the owner can let them follow the beat's approval.

## Decision
- **`beat.yaml` `breaking.approval`:** `queue` (the default) or `follow_beat`.
- **In the gate.** `_may_publish_alone` gains one more reason to wait: a story saved as type `breaking`, unless the beat's `breaking.approval` is `follow_beat`. It can only make the gate stricter: with the gate off, or a story that isn't clean, nothing publishes alone whatever this says. The pipeline's result now carries the story's saved type, so the gate reads what was saved, not what was planned (a breaking story on one source is saved as a brief, and already waits as thin). A story whose type isn't known waits too: the gate never assumes a story isn't breaking.
- **Never inferred.** `settings.breaking_approval` joins the profile's never-inferred settings. `follow_beat` is accepted only with `approval: auto_after_checks`, where it changes something. The playback's approval sentence says whether breaking stories wait.
- **Step 1.** Under Approval, when clean stories publish on their own, "Breaking stories": "Always wait for me" (default) or "Follow the approval above". Sent only then.
- **CLI.** `newsroom beat probe --breaking {wait,follow}`.
- **Left out: `on_new_facts`.** The spec's "new facts on a covered story" setting has one usable value until updating the original story ships (v1.0); a setting with one choice isn't added.

## Consequences
- Beats that publish clean stories alone stop publishing breaking stories alone, unless their owner opts in. Their breaking stories now wait in Needs you.
