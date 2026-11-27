# 26. A beat's own news judgment, and single-source briefs

Date: 2026-11-27

## Status
Accepted

## Context
The first live run on a real beat skipped items its owner wanted covered:
- **Opinion and trash talk.** On some beats (sport, politics), what people say about each other is the news. The desk prompt's general rule skips "opinion without news", and a beat had no way to say otherwise.
- **Stories one outlet reported.** The thin-material rule (ADR 0021) makes a story from one source only if that source is high trust or the beat's data covers the subject. A beat without a data connector, reading medium-trust outlets, lost every story only one outlet had yet.

## Decision
- **`news.md`, optional in the pack: what counts as news on this beat.**
  - The desk gets it as instructions, after its own rules, under "What counts as news on this beat, from its editors". It's the pack owner's configuration, like `style.md` is for the writer; scraped text never goes there.
  - The desk prompt says the editors' judgment replaces the general one on *what is news*, while the other rules (only the material given, injection, evidence ids, coverage) still apply.
  - An empty file or one that isn't UTF-8 is a validation problem.
  - The city-hall example ships one.
- **`single_source_briefs` in `beat.yaml`, off by default.**
  - When it's on, one medium-trust outlet, with no second source and no data on the subject, makes a short story instead of a lead, as a high-trust one already does (ADR 0021). Breaking news becomes a brief, and other types are kept to the brief's length.
  - Low-trust posts and web search results still never count as a source, so they never get here.
  - Such a story is thin, so the publish gate (ADR 0022) never publishes it alone. Its claims also rest on a single medium-trust source, so the verifier's sourcing rule marks them for a person.
- **Desk evals take an optional `news:` file per case.** There are two new cases on the city-hall example's `news.md`: an official's on-record attack (pitch) and an outside column (skip).

## Consequences
- A beat can cover what its readers care about without changing the engine. The engine stays topic-agnostic: what counts as news lives in the pack.
- With `single_source_briefs` on, a beat gets more stories, and every one of them waits for a person. The setting trades the owner's time for coverage, and it's the owner's choice.
- `news.md` changes the desk's decisions, so a pack owner should check its effect. A pack's own desk eval cases, like those in `evals/desk/`, are the way to do that.
- **Desk evals, live:**
  - On the old desk prompt, with the harness passing `news.md`, the result was 8/8, prompt `9ca3be08aebb`. So the editors' section alone already steered both new cases.
  - With the added line stating that the editors' judgment takes precedence, the result was 8/8, prompt `ce8a8d69584c`, cases `eb503fd5e8fb`.
  - The line makes the precedence explicit for cases these two don't cover, and it costs nothing on the existing ones.
