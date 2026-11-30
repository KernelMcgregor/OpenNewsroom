# 51. Voice presets, and a voice judge to measure them

Date: 2026-11-30

## Status
Accepted (the owner chose a voice-adherence judge, then to ship the two presets that meet it, 2026-11-30). Step 7 of `docs/beat-settings.md`, second half. Builds on ADR 0050 (voice fields, opinions, labels).

## Context
`docs/beat-settings.md` asks for five ready-made voices (Wire, Analyst, Columnist, Casual blog, Fan). Each is a `style.md` with the voice fields, rules, banned phrasings and three example paragraphs written for the project. Each must be judged for voice adherence (target 4 of 5), with point of view and opinion checked in code.

The writing judge (ADR 0021) grades news writing, so it marked down every voice built to argue or explain: Wire scored 4.5, the others 3.0–3.5, whatever their rules said. It doesn't measure voice. The owner chose a separate voice judge.

## Decision
- **Presets** live in `prompts/voices/<slug>/style.md`, one file each, versioned by a hash of the file, like prompts. A change needs a voice eval run. `newsroom_agents.voices` lists and loads them. `GET /api/voices` and `newsroom voices list` show each preset's name, summary, point of view, opinion setting, first example and version. The examples are about made-up places and hold no quotes, so nothing in them can reach a story as a fact or a quote.
- **A voice judge** (`prompts/judge-voice/`, `judge.VoiceJudge`, strong model) scores 1–5 how closely a story reads in a voice, and nothing else. The voice and the story go in as data. Its own golden cases (`evals/judge-voice/`) include voices judged against themselves (4–5) and against another voice (1–2). On prompt `e865f46f1cf8`: 6 of 6.
- **The voice eval** (`evals voices`) writes two of the writer's golden briefs in each preset, as the pipeline writes them (notes, outline, editor pass), with the beat's own house style as a control. A preset passes when:
  - the writer's own checks pass (an opinion voice may open with its view);
  - the point of view is right, checked in code (first person outside quotes, or none);
  - none of its banned phrasings appear;
  - the news judge's line score is at least 3 for each draft;
  - the voice judge's mean is at least 4.
- **Two presets ship: Wire and Columnist.** Both met every check and scored 4.0 on the voice judge (runs with `cf5e9b817275` and `ace9110a3517`).
- **Three are held back** in `docs/voice-drafts/`: Analyst (about 3.0), Casual blog and Fan (2.0 to 3.0). Two attempts didn't lift them: putting the beat's voice first in the writer prompt (which also lowered the writer eval's line score, so it was reverted), and dropping the outline step (no change). Part of the cause is the golden briefs: all are dry council-budget news, which doesn't suit Fan or Casual blog.

## Limits of the evidence
- The two shipped presets pass at exactly 4.0 on two drafts each, and the house-style control scores 4.0–4.5. The judge rarely gives a 5, so the gate is a narrow one.
- The voice judge's golden cases test opposite voices (Wire against Columnist), not near ones (Analyst against Wire). That near-voice distinction is behind holding three presets back. It's the next case to add.
- The judge runs on the same model family as the writer, as the writing judge does (evals README).
- A writer eval run of the reverted voice-first prompt (`ca72d0226393`: 6 of 6, readability 4.0, line 3.83, against 4.17 and 4.33) was dropped from `evals/results/writer.jsonl`. That keeps the next writer change's baseline the live prompt's (`ac46b665abac`); the run is recorded here instead. The no-outline diagnostic (Analyst 3.0, Casual blog 3.0, Fan 2.0) was run from a script and isn't in the results file.

## Consequences
- Step 8's form offers Wire and Columnist, plus a custom voice (step 9).
- Shipping a held-back preset needs voice-suited golden briefs and a mean of 4 (`docs/voice-drafts/README.md`).
- In one control run the writer put a source's handle in quote marks ("@CityCouncil"), which the quote check caught. It's the same family as issue #78 and is unrelated to presets.
