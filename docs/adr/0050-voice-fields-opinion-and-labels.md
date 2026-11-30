# 50. Voice fields, opinions and labels

Date: 2026-11-30

## Status
Accepted. Step 7 of `docs/beat-settings.md`, first half. Changes the claim extractor's prompt (verifier v2, ADR 0017). The voice presets follow in their own change.

## Context
Preset voices can be first person and argue a view (Columnist, Casual blog). `docs/beat-settings.md` says the claim extractor must separate opinions from facts before such a voice ships; otherwise "I think he'll win" is sent to the claim judge, found unsupported, and the story is sent back. It also asks for three lines under `## Voice` that code can read, and for *Opinion* or *Analysis* labels.

## Decision
- **The extractor leaves opinions out, and only opinions.** Only something no source could confirm or deny is opinion: a value judgment ("the right call"), a prediction ("will win") or advice ("should"). A sentence that is only opinion goes to `no_facts`.
  - A hedge never makes a fact into an opinion. "I think the vote was 7-2", "in my view, Patel lied about the audit" and "many believe the mayor resigned under pressure" still yield the checkable statement. Otherwise hedging would launder an unsupported claim, the risk that matters most for a first-person voice.
  - A fact inside an opinion becomes its own statement. A view attributed to someone, quoted or reported, is the fact "<who> says ...".
  - Pulling out a fact a phrase implies is fine: it only means more gets checked.
  - **A backstop in code:** if the model files a sentence as opinion that hedges ("I think", "in my view", "many believe") and names someone or a number, the extractor reports a gap. The verifier then sends the story to a person, so a missed hedged claim can't publish unchecked.
- **Evals:** six new extract cases, all checked with a new `statements_exclude`:
  - `opinion-first-person`, `opinion-with-a-fact-inside` and `first-person-fact`;
  - adversarial: `fact-dressed-as-opinion`, `attributed-view` and `hedged-accusation` (non-numeric, so only the prompt can get them right).

  On the final 16 cases, the old prompt (`001e5662c255`) got 15 of 16 and 14 of 16 on an earlier version of them. It extracted the prediction "Alvarez looks set to win" and, once, the value judgment "the right call". The new prompt (`da2423520fb5`) got 16 of 16, twice. One earlier run failed only on an implied fact it pulled out, and that case's check was loosened, as above.
- **Voice fields:** `newsroom_agents.style.voice_fields(style)` reads `Point of view:` (first or third), `Formality:` (free words) and `Opinion:` (none, analysis or opinion) under `## Voice`, leniently. The writer still reads the whole section as prose, and a beat without the lines works as before.
- **Labels:** the story file gains an optional `label` (*Opinion* or *Analysis*, no version bump: an optional field, ADR 0003). The pipeline sets it from the beat's voice on every story, a person's too. It says what kind of story it is, not how it was made, so it isn't the AI or authorship label ADR 0038 rules out.

## Consequences
- Opinion copy no longer trips the verifier. Every factual claim and quote in it is still checked, hedged or not.
- A story's label is set when it's written. If the beat's voice changes later, stories already queued keep theirs.
- Publishers export the label with the story file. Showing it on the site and the desk comes with the presets' UI.
