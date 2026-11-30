# 40. The desk reads the editorial line

Date: 2026-11-29

## Status
Accepted. Step 1 of `docs/beat-settings.md`. Builds on ADR 0026 (the beat's news judgment).

## Context
The spec says the desk editor's story selection and angles follow the beat's editorial line (spec: Editorial control). The line lives in the beat's `style.md` under `## Editorial line`, which the probe writes (neutral unless the owner states one). Only the writer and the writing judge saw it, because they get the whole house style; the desk got `news.md` and nothing else.

## Decision
- **A section reader.** `newsroom_agents.style.style_section(style, heading)` returns the text under one `##` heading of a `style.md`, matched regardless of case; `""` if there is none. `BeatPack.editorial_line` uses it. Later steps (voice fields) read their sections the same way.
- **The desk gets the line as instructions.** The line is the owner's configuration, like `news.md`, so it joins the desk's system prompt after the news judgment, under "This beat's editorial line, from its editors". Scraped text still only reaches the desk as delimited data. A beat with no `## Editorial line` section (the example beat) gets the prompt it had before. Every beat the probe makes has one, neutral unless the owner stated a line ("Neutral: report what happened and who said it, and take no side."), and the desk gets that too: the neutral cases below check it doesn't make the desk drop news its `news.md` counts.
- **No prompt change.** The desk prompt already treats the editors' text after its rules as theirs. With the line added, the desk evals pass unchanged on prompt `ce8a8d69584c` (14 of 14, including the six new cases), so `prompts/desk/` is left alone.
- **The verifier never sees the line.** Nothing in verification changed.

## Evals
New desk cases: `off-the-line` and its control `dog-park-no-line` (the same recorded vote is pitched with no line and skipped on a transit-only line), `line-shapes-the-angle` (a riders-first line on a budget vote; the angle must mention the fare rise), and `line-is-not-a-source` (a line that backs one side doesn't turn an anonymous, low-trust accusation into news), and `feud-neutral-line` and `transit-new-neutral-line` (the probe's neutral line keeps an on-the-record attack the beat's `news.md` counts, and a plain new story, as pitches). Cases may state `line:` inline, and `angle_mentions_any:` checks that the angle names at least one of the given words.

## Consequences
- A beat's line now shapes which candidates are pitched, not just how stories are framed. A line narrower than `news.md` can make the desk skip news the beat would otherwise cover; that is the owner's call.
- The line still can't loosen sourcing: the desk's rules on weak leads and injected text come first, and the verifier is unchanged.
