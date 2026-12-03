# prompts

Versioned prompts for every agent. Change one only with an eval run attached (see the `edit-prompt` skill). One exception: `connection-check/`, whose answer is fixed (`{"ok": true}`, checked by its schema) and judges nothing; its live test (`uv run pytest -m live packages/agents/tests/test_connection.py`) stands in for an eval (ADR 0037).

Each agent has a folder:

- `system.md`: the agent's instructions.
- `request.md`: what to do this time, with `$placeholders` filled only from our own values (beat name, entity ids). Scraped text never goes in a template; it reaches the model as untrusted data blocks (ADR 0007).

A prompt's version is the first 12 hex characters of a hash of both files. Eval results record it, so a score always points at the exact prompt that earned it.

Voice presets live in `voices/<slug>/style.md` (ADR 0051): one file each, versioned the same way (a hash of the file), and a change needs a `voices` eval run.

| Prompt | Agent | Model |
| --- | --- | --- |
| `desk/` | Desk editor: pitch, follow_up or skip a candidate | small |
| `pitch/` | Assignment pitch: findings, angles and sourcing strength for a topic a person assigned | strong |
| `research-notes/` | Researcher: per source, the facts it states and exact quotes, and a summary, kept with the story (ADR 0041) | small |
| `outline/` | Outline: the lede and points in order, each citing its sources and naming what it still needs from the beat's data, kept with the story and written from (ADRs 0042, 0071) | strong |
| `humanize/` | Humanize: take the AI tells out of a flagged draft in the beat's voice, quotes and claims unchanged (ADR 0049) | strong |
| `judge-voice/` | Voice judge: how closely a story reads in a given voice, 1-5, and nothing else (ADR 0051) | strong |
| `research-perspectives/` | The perspective step, ported from STORM: who would care about a story and the one question each would ask, with a search, at research depth Deep (ADR 0060) | strong |
| `voice-draft/` | Voice draft: a custom voice's Voice and Rules sections from the owner's samples, with at most two questions about what they leave open (ADR 0056) | strong |
| `writer/` | Writer: a story from a structured brief, every claim citing its evidence or data | strong |
| `writer-revise/` | Writer: fix exactly what the verifier flagged | strong |
| `extract-claims/` | Claim extractor: every factual statement in the copy, with its exact sentence, and each quote's speaker | strong |
| `judge-consistency/` | Consistency judge: does a new claim make something we published no longer accurate? | strong |
| `judge-claims/` | Claim judge: supports, contradicts or silent per cited passage, with the exact span | strong |
| `writer-edit/` | Writer: fix only the sentences the editor flagged | strong |
| `probe-draft/` | Beat probe: draft a beat's profile from its owner's name and description | strong |
| `probe-ask/` | Beat probe: one short question about one slot, with quick replies | small |
| `probe-update/` | Beat probe: the slots an owner's answer or correction bears on | strong |
| `probe-classify/` | Beat probe: label example stories want, skip or unsure by the profile | small |
| `probe-hypothetical/` | Beat probe: labelled hypothetical example stories, when the trial sweep finds too few | strong |
| `probe-react/` | Beat probe: the slot changes an owner's reaction to an example suggests, and any contradiction | strong |
| `connection-check/` | The Settings page's Test connection: answer `{"ok": true}` (ADR 0037; fixed answer, no eval) | small |
| `describe-schema/` | Data dictionary: what each usable table and column means, with its kind, unit and what an empty value means, flagging what it can't tell; never a value from the data (ADR 0070) | strong |
| `write-sql/` | Database check and research: one read-only SELECT that returns what a claim or an outline's question is about, from a few usable tables shown as data; abstains when they can't show it (ADR 0071) | strong |
| `judge-writing/` | Writing judge: readability and line scores, quoted problem sentences; never rewrites | strong |
