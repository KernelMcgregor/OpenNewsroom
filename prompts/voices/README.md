# Voice presets

Ready-made `style.md` sections a beat can start from (docs/beat-settings.md; ADR 0051). Each folder holds one `style.md`: a title, a one-line summary, then `## Voice` (with `Point of view:`, `Formality:` and `Opinion:`), `## Rules`, `## Banned phrasings` and `## Example articles`.

The example paragraphs were written for this project, about made-up places and people. They show a voice, never facts: nothing in them may reach a story as a fact.

A preset is a prompt: its version is a hash of its `style.md`, and a change needs a voice eval run (`python -m newsroom_agents.evals voices`).
