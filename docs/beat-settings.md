# Beat Settings: Spec

Approved 2026-11-29; on `docs/build-plan.md` (Beat settings). Extends `docs/beat-probe.md`: the first step of "Add a beat" becomes where the owner sets up the beat, and the probe asks follow-up questions only where it is unsure.

## Summary

Today "Add a beat" asks for a name and a description, then the probe infers the rest and asks about what it can't. This spec moves the beat's settings to that first step: **voice**, **angle**, **research depth**, **auto-write**, **cadence**, **story handling**, **publishing** and **breaking news**. Each has a safe default, so a name and description alone still work. Every setting the owner sets there is confirmed; the probe then asks clarifying questions only about slots it is still unsure of, mostly when the owner builds a custom voice instead of picking a preset.

Four decisions shape the rest:

- **A voice is a `style.md`, not a new kind of file.** Presets are ready-made `style.md` sections the owner picks and edits. The writer already reads `style.md`.
- **Humanizer is a real step in the pipeline.** After the draft and the editor pass, a humanize step rewrites the story to remove AI tells and match the beat's voice, adapted from the MIT-licensed [blader/humanizer](https://github.com/blader/humanizer). The verifier runs **after** it, so the final wording is what gets fact-checked.
- **Research is always visible.** Every story keeps its research: the outline, the sources, what was taken from each, and a summary. With **auto-write** off, the pipeline stops there and the story waits for "Write article".
- **A story the owner writes themselves is the owner's.** It skips the verifier, publishes on the owner's say-so, and is recorded as human-written (internally; no authorship label, ADR 0038; an Opinion or Analysis label from the beat's voice still applies, ADR 0050).

## Goals and non-goals

**Goals**

- The owner sets how a beat sounds, what angle it takes, how much it researches, whether it writes on its own, how often it works and how stories go out, on one page, in plain words.
- Presets for the common voices, and a custom voice built from writing the owner likes.
- Stories that read as written by a person, through a proven humanizer, without weakening fact-checking.
- The owner can see what the agents found and how they got there, for every story.
- The trust guarantees in `CLAUDE.md` hold for every machine-written story, whatever the settings.

**Non-goals**

- No setting can lower the verifier, quote matching, the sourcing rules or the publish gate for machine-written copy. Thin briefs and blocked stories always wait for a person.
- No default slant. The project ships no editorial line; the owner states one or the beat is neutral (spec: Editorial control).
- No per-voice fine-tuning. Voice is inference-time: rules plus examples.
- No promise that stories pass AI detectors. The aim is good writing, not evasion.

## Research basis

| Work | What it found | What we take |
| --- | --- | --- |
| [STORM](https://arxiv.org/abs/2402.14207) (Shao et al., Stanford, 2024); [code](https://github.com/stanford-oval/storm), MIT | Long, grounded articles come from pre-writing: discover perspectives, have simulated writers ask questions from each, gather cited answers, refine an outline, write section by section, then polish. | The perspective step, scaled down for news (below), and the outline as its own step. Section-by-section writing doesn't apply to 60 to 300-word stories. |
| [How Well Do LLMs Imitate Human Writing Style?](https://arxiv.org/abs/2509.24930) (IEEE UEMCON 2025) | Few-shot examples match an author's style up to 23.5 times better than zero-shot. But matched style isn't human unpredictability: human essays averaged perplexity 29.5, the imitations 15.2. | Every voice, preset or custom, ships example paragraphs, not just adjectives. Matches spec: "Examples teach voice far better than adjectives." |
| [Catch Me If You Can? Not Yet](https://arxiv.org/abs/2509.14543) (EMNLP Findings 2025) | Over 400 real authors: models approximate a person's style in structured writing like news and email, but struggle with informal blog and forum writing. | News presets are the easy case. The Casual blog preset and custom voices from informal samples will be weaker; their evals get a lower bar at first, and more examples. |
| [PersonalBench](https://arxiv.org/abs/2608.19746) (2026) | Inference-time personalization changes the model's style but doesn't close the gap to the human author; the model's own fingerprint dominates. | Keep expectations honest. Score voice with evals, don't claim human authorship. |
| [blader/humanizer](https://github.com/blader/humanizer), MIT, about 75k stars | An agent skill built on Wikipedia's "Signs of AI writing": 26 patterns in six groups, some acted on only when they cluster. It marks the tells, drafts a rewrite, then checks the rewrite against the patterns and the original claims before the final version. Optional voice calibration from a writing sample. | The humanize step: its patterns, its draft-then-check loop and its claim check, as a prompt in `prompts/humanize/`. |
| [adelaidasofia/humanizer](https://github.com/adelaidasofia/humanizer), MIT, a fork of the above | Adds a voice fingerprint built from an author's own corpus (rewrites anchored to their rhythm and vocabulary, and a 0 to 100 score for a draft), bilingual rules, and a density pre-check that picks a light, mixed or full pass. Some of this is offered back upstream. | The fingerprint, adapted to one per beat, for custom voices and for scoring voice in evals. The density pre-check, to skip a full rewrite on clean drafts. |
| [conorbronsdon/avoid-ai-writing](https://github.com/conorbronsdon/avoid-ai-writing), MIT, about 5k stars | 74 pattern categories in tiers, a word-replacement table, voice profiles (casual, professional, technical, warm, blunt), and a deterministic, zero-dependency detector that scores 0 to 100. | A detector in code to score the evals, cheap and testable with no model. Its voice profiles are a cross-check for our presets. |

**Licences.** All three skills are MIT. We adapt their text into our prompts and code, keep their copyright notices in `NOTICE` and in each adapted file's header. The fork's own additions are MIT too: its README and LICENSE file both say so. Wikipedia's "Signs of AI writing" page is CC BY-SA, and its text stays share-alike even when an MIT project copies it. So we write the pattern descriptions in our own words, cite the page, and never paste its wording, whether from Wikipedia or from a skill that quotes it.

## What exists today (audit, 2026-11-29)

**Research and writing against STORM.** The pipeline adapts STORM; it doesn't run it.

| STORM stage | Ours | Status |
| --- | --- | --- |
| Perspective discovery | None in sweeps. The desk picks one angle from the candidate. Spec mentions STORM perspectives for package sidebars (not built). | **Gap** |
| Simulated question-asking, grounded in search | None. Research is the scout's sweep (watchlist, feeds, search seeds) plus corroboration: up to 2 more outlets, pure code, one search on the angle (ADR 0030). Assignments research a topic into angles (ADR 0023). | **Gap**, partly covered by assignments |
| Outline | The first field of the writer's answer: lede and fact order (ADR 0024). It guides the draft and is then thrown away. | Built, but **not kept** |
| Section-by-section writing | One call; stories are short. | Not needed |
| Polish | Editor pass flags, writer fixes flagged sentences only (ADR 0021). | Built |
| Citation check | Far stronger than STORM: claim extraction, claim judge, quotes matched to evidence, consistency (ADRs 0016 to 0018). | Built |

So the pipeline fits STORM's method where it matters for news, with one gap: research doesn't look at a story from more than one perspective. The spec already plans STORM-style perspectives for package sidebars (Editorial control, Packages) and the researcher (Editorial line), and ADR 0030 keeps them as the plan for assignments' research. That gap is also where the angle plugs in, so this spec fills both at once.

**Settings already in the beat.** `schedule`, `fast_lane` (watchlist sweep 15 minutes after the last one; no search seeds, though corroboration may still search, ADR 0030), `max_stories_per_day`, `approval` (`queue`, or `auto_after_checks` / its alias `auto`), `single_source_briefs`, `budget`, `publish` and `target_words` in `beat.yaml`; voice, banned phrasings, examples and the editorial line in `style.md`. The probe fills these from its slots.

**Gaps.** The desk never sees the editorial line (it reads only `news.md`), though the spec says selection follows the line (closed by step 1, ADR 0040). There's no researcher agent, so "researcher prioritises perspectives the line cares about" isn't built. The outline isn't stored, and the research behind a story is only visible as evidence ids in the event log. Follow-ups are built (threads, ADR 0013); updating a story in place is the roadmap's "live stories" (v1.0). Breaking news has no settings of its own beyond the fast lane.

## The pipeline with these settings

```
sweep (full on schedule; fast lane between, if on)
  -> desk: news? which angle? (reads news.md and the editorial line)
  -> threads in code: new story, or follow-up to one we covered
  -> research: corroboration; at Deep, the perspective step and its searches
  -> research notes: per-source takeaways and a summary          (always, kept)
  -> outline: lede and structure, each point citing sources       (always, kept)
     | auto-write off: stop. The story waits as "Ready to write".
     |   "Write article" -> continue below
     |   "I'll write it"  -> the owner's draft, human-written path (below)
  -> draft: the writer, from the outline
  -> editor pass: flags problems; writer fixes only those sentences
  -> humanize: rewrite to remove AI tells and match the voice
  -> verifier: claims, quotes, consistency on the humanized copy
       fixable -> writer revises the flagged sentences -> verifier (up to two revisions)
  -> queue / publish gate, by the beat's approval and breaking settings
```

## The settings

All on step 1, under the description, grouped, each with its default already chosen.

**Never inferred.** Approval, breaking stories' approval, auto-write, humanize, research depth and sides (ADR 0063), the time zone, quiet hours and fast-lane interval (ADR 0066) and budgets are never inferred from the description or answers (beat probe: safe defaults). Each starts at its safe default unless the owner sets it on step 1 or the review screen. Every other setting left at its default stays a normal probe slot: inferred from the description, and asked about if the probe is unsure.

| Group | Setting | Options | Default | Lands in | New? |
| --- | --- | --- | --- | --- | --- |
| Voice | Preset | Wire, Analyst, Columnist, Casual blog, Fan, Custom | Inferred | `style.md` | Presets new |
| Voice | Point of view | Third person, first person | From preset | `style.md` `## Voice` | New field |
| Voice | Opinion | None, analysis, opinion | From preset | `style.md`, story label | New field |
| Voice | Humanize | On, off | On | `beat.yaml` `writing.humanize` | New |
| Angle | Editorial line | Free text in the owner's words, or Neutral | Neutral | `style.md` `## Editorial line` | Exists |
| Angle | Perspectives | Full picture, lean to our line, mostly our side | Full picture | `beat.yaml` `research.perspectives` | New |
| Angle | Audience | Free text | Inferred | `style.md` `## Audience` | Exists |
| Research | Depth | Quick, standard, deep | Standard | `beat.yaml` `research.depth` | New |
| Research | Single-source briefs | Off, on | Off | `beat.yaml` | Exists |
| Writing | Auto-write | On, off | On | `beat.yaml` `writing.auto_write` | New |
| Cadence | Sweep every | 1, 3, 6, 12 hours, or a cron | 3 hours | `schedule` | Exists |
| Cadence | Time zone | An IANA name | UTC | `beat.yaml` `timezone` | New |
| Cadence | Quiet hours | None, or a window | None | `beat.yaml` `quiet_hours` | New |
| Cadence | Stories per day | 1 to 50 | 6 | `max_stories_per_day` | Exists |
| Stories | New facts on a covered story | Follow-up story, update the original | Follow-up | `beat.yaml` `on_new_facts` | New (update is v1.0) |
| Publishing | Approval | I approve everything; publish clean stories, I approve the rest | Approve everything | `approval` | Exists |
| Publishing | Channels | Site, X thread, webhook | Site | `publish` | Exists |
| Breaking | Fast lane | Off, every 5, 15, 30 minutes | 15 when on | `fast_lane`, new `fast_lane_minutes` | Interval new |
| Breaking | Breaking stories | Always wait for me; follow the beat's approval | Always wait for me | `beat.yaml` `breaking.approval` | New |

### How the probe uses them

As built (ADR 0052): state stays per slot, not per field. A setting that covers only part of a slot keeps the owner's fields, with `setting` evidence, over every model update, and leaves the slot open for the probe. A preset voice alone therefore doesn't settle the audience-and-voice slot, though its voice part is the preset's whatever the answer says. The one confirm question for an ambiguous editorial line isn't built yet. The settings that belong to no slot are chosen on step 1's form (ADR 0053); the rail and the playback say them as sentences, marking the ones left at their default "(default)", and don't edit them: changing one after Start means starting again, until an API to change a probe's settings is built. A preset shows its example paragraph when selected, not on focus.

Step 1 sets the beat up; the probe fills in the rest.

- **A setting chosen on step 1** is confirmed (confidence 1), with a new evidence kind, `setting`, beside description, answer, reaction and decision. The probe never asks about it again, and the playback shows it as a sentence the owner can still edit. Some slots hold several settings (`audience_voice` holds voice and audience; `volume_cadence` holds stories per day, schedule and fast lane), so state and confidence move to the field: confirming the voice leaves the audience open for the probe.
- **A preset voice** is complete: the probe asks nothing about voice.
- **A custom voice** gets clarifying questions, because samples leave things open. After drafting the voice from the samples, the probe asks about whatever the samples don't settle, at most two questions: for example, "Your samples use 'I' in some places and not others. Should stories use first person?" or "Some samples argue a side. Should news stories, or only labelled opinion pieces?" As built (ADR 0057): the open fields are asked first, in code's words with fixed choices, and answered in code; the rest of the probe's questions follow.
- **A stated editorial line** gets one confirm question if it's ambiguous ("Lean to our line" with a line that names no side, say). The probe still never suggests a line.
- **Everything left at default** is inferred from the description and asked about only below 0.7 confidence, as the probe does today.

### Voice

As built (ADR 0051, owner's decision 2026-11-30): only Wire and Columnist ship in `prompts/voices/`; Analyst, Casual blog and Fan wait in `docs/voice-drafts/` until they meet the target. Voice adherence is scored by a separate voice judge (`judge-voice`), not the writing judge, at a mean of 4 or more per preset.

**Presets** live in `prompts/voices/<preset>/style.md`, a folder per preset like every other prompt, hashed for its version the same way (`prompts/README.md`), so a change to one needs an eval run like any prompt. Each is a `style.md` fragment: `## Voice` (point of view, formality and opinion), `## Rules`, `## Banned phrasings` and `## Example articles` with 3 example paragraphs written for this project on neutral, made-up subjects. They're topic-agnostic, as the engine must be; a beat pack can still ship its own.

| Preset | Sounds like | Point of view | Opinion |
| --- | --- | --- | --- |
| Wire | Plain, fast, inverted pyramid, no adjectives it can't source | Third | None |
| Analyst | Data first, measured, explains why a number matters | Third | Analysis |
| Columnist | Argued, personal, "I think" and "in my view" | First | Opinion |
| Casual blog | Relaxed, conversational, short paragraphs, first person allowed | First | Analysis |
| Fan | Knowledgeable and excited, assumes the reader knows the basics | Third | Analysis |

**Custom voice.** The owner pastes 2 to 5 paragraphs of writing they like (their own, or their outlet's). A new model task, `voice-draft`, proposes the `## Voice` and `## Rules` sections from them; the paragraphs go into `## Example articles`. Code builds the beat's **voice fingerprint** from the same samples (sentence-length rhythm, function words, punctuation habits), adapted from the fork's fingerprint mode, so humanize can anchor to it and evals can score against it. Then the probe asks its clarifying questions (above), and the owner confirms the voice in the playback. The samples are style guidance, never a source: the writer's schema already limits citations to evidence and records, and a copy guard adapted from ADR 0036's (which keeps example stories' words out of profile slots) checks that no run of six words from a sample reaches a story. As built (ADR 0055), the guard is in the verifier and covers every voice's example articles, preset or custom: a copied stretch is fixable, a surviving one blocks, and a run the story's cited evidence has too is allowed. The samples land in `## Example articles`, which the writer reads as instructions: they are the owner's own configuration, like the rest of `style.md`, so that's by design, but `voice-draft` reads them as delimited data.

**Opinion and first person.** A voice set to opinion labels every story *Opinion*; analysis labels *Analysis* (spec: Editorial control, labels). First person never changes what's checked: every factual claim and quote still goes through the verifier. An opinion stated as the writer's ("I think he'll win") isn't a factual claim and the claim extractor should leave it out; a fact inside it ("he's won six straight") is still checked.

### Humanize

As built (ADR 0049, owner's decision 2026-11-30): humanize runs only on a draft the tells detector flags beyond a light pass (a clean or light draft skips it); its length check is the draft's own length, give or take 30% and 15 words; it also refuses a rewrite that adds a name or number; and the voice fingerprint joins its inputs with the custom voice (step 9; ADR 0058: given as a profile in a data block, and a rewrite that loses more than 10 points of the fingerprint score is thrown away). Where the text below differs, ADR 0049 is what's built.

A new step, after the editor pass and before the verifier. It is a prompt (`prompts/humanize/`), not an agent skill, because the engine is provider-agnostic and runs no skill runtime: the procedure from blader/humanizer is adapted into the prompt with its MIT notice.

**What it gets:** the draft, the beat's `style.md` (voice, rules, banned phrasings, examples), the fingerprint if the beat has one, and the draft's claims list.

**What it does:** marks the tells, rewrites, then checks its own rewrite for tells that survived and for any claim that changed, and returns the final version in the writer's schema: headline, dek, body and claims, citing only the ids the draft cited.

**Rules it must keep, enforced in code after it runs:**

- Quoted text is untouchable. Before humanize, code finds the draft's quote spans and blockquote lines with the same code the verifier uses (`newsroom_agents.quotes`, which already normalises curly, straight and look-alike quote marks). After it, code checks two things: every span appears in the humanized copy as the exact same string, and the humanized copy has no quoted span the draft didn't have. If either fails, humanize's answer is thrown away and the un-humanized draft goes on to the verifier. That draft, never the failed rewrite, is what gets queued or published, and the event log records why.
- No new claims: every claim in its answer must cite ids the draft already cited (the schema enforces it).
- Length stays within the story type's target.

**Then the verifier** checks the humanized copy exactly as it checks a draft today: claim extraction from the copy, the claim judge, quotes against stored evidence, consistency with our coverage. If it sends the story back as fixable, the writer fixes only the flagged sentences and the verifier runs again; humanize doesn't run a second time, so a fix is never re-worded after it was checked. The tells detector scores revised sentences, and its count is logged with the story for the evals.

**Cost and the pre-check.** Humanize is one model call a story. A density pre-check in code (the fork's idea) counts tells in the draft: a clean draft gets a light pass that only fixes what was found; a draft with many gets the full rewrite. The owner can turn humanize off per beat.

**The editor pass stays.** It reviews and never rewrites, as the spec says; it catches structure problems (weak lede, buried news, unsupported claim, off the line) that humanize isn't for.

### Angle

The editorial line stays the owner's words, never suggested (the probe's rule). It now reaches three places, never the verifier:

- **Desk:** the editorial line joins `news.md` in the desk's system prompt, so selection and angles follow it (closes the gap above).
- **Research:** the perspective step generates questions from the perspectives the setting allows.
- **Writer and humanize:** framing, emphasis and headline.

**Perspectives** come from the spec's own range, "mostly our side" to "full picture". Even at "mostly our side", a story whose news is a claim against someone still seeks that side's response when the evidence store has one: accuracy is the verifier's, fairness of framing is the owner's.

### Research depth: the perspective step

A new model task, `research-perspectives`, runs after the desk plans a story and before corroboration. From the angle, the candidate's evidence and the perspective setting, it writes 2 to 4 perspectives (who would care about this, and why) and one question per perspective. In code, the questions become corroboration's search queries and a "questions this story should answer" list for the outline. This is STORM's perspective-guided question asking, cut down to one round with no simulated conversation, because a news story has minutes and a search budget, not hours.

| Depth | What runs | Cost |
| --- | --- | --- |
| Quick | Scout and the desk only: the story is written from what the sweep found. Corroboration still runs from stored articles (free). | Lowest |
| Standard | As today: corroboration with up to one search on the angle (ADR 0030). | As now |
| Deep | The perspective step, and up to one search per question, inside the beat's `searches_per_day`. | Up to 4 searches a story |

Depth never changes the sourcing rule: what research adds is leads until the verifier says a source states the claim (ADRs 0015, 0027). At Deep, each question's search keeps corroboration's limits: capped at `MAX_QUERY_CHARS`, limited to the hosts of the beat's known outlets, and stored with that outlet's trust (ADR 0030). The perspective step runs on every story at Deep, but the extra searches run only when corroboration would (fewer than two outlets and none high trust); a well-sourced story keeps its questions for the outline without spending searches.

As built (ADR 0060, the owner's decision 2026-11-30): the perspective step is ported from STORM's code (MIT, credited in `NOTICE`), not written fresh: its persona generator, its default "basic fact writer" added in code, its persona-guided question and its question-to-query step, in one call (`research.perspectives`). The model gives one to three perspectives, so two to four with the basic facts. At Deep its searches run after the angle's, and stop once enough is found, every outlet the story lacked is found, or the budget is spent. At Quick, corroboration reads stored articles only. As built (ADR 0061): the step runs on every story at Deep, before corroboration; its questions go to the research notes, which say which the sources answer and keep them with the story, and to the outline, which plans an answer only where a source gives one. The Research panel and `queue show` list them, each answered or open (ADR 0062). Depth and sides are chosen on step 1, sides only at Deep (ADR 0063).

### Untrusted content in the new steps

Three new model tasks read text that came from scraped sources: `research-perspectives`, `research-notes` and humanize (through the draft). They follow the hard rule:

- Evidence reaches them only as delimited `Untrusted` data blocks, never in the system prompt or request.
- Their output is model output derived from untrusted text, so notes, outline and perspective questions reach the writer and humanize as delimited data too, never as instructions; the writer still gets the evidence itself, and cites it, not the notes.
- Perspective questions become search queries only through code: length-capped and host-limited as above.
- None of these tasks gets a tool, and none can write, publish or change a story's row; code stores their answers after schema checks.

### Research notes and the outline: on every story

Every story keeps what its research found, whatever the auto-write setting, and the story page shows it.

- **Research notes** (new task `research-notes`): for each source used, what was taken from it (the facts, each citing that source's evidence id, and any quotes, copied exactly and checked in code against the stored evidence, like the verifier's quote check), and a short summary of the story so far. Includes the perspective questions and which were answered, and what corroboration found or didn't.
- **Outline** (now its own step, `outline`): the lede, and the points in order, each citing the sources it rests on. Today the outline is the first field of the writer's answer and then discarded (ADR 0024); it becomes a separate call whose answer is stored, and the writer drafts from it.

Both are stored in their own table keyed by story id, not in the story row's file-shaped fields (ADR 0033), so they are never exported or published (see Data model). They reach the desk only through `GET /api/stories/{id}`, and show on the story page in a "Research" panel (sources, what was taken from each, summary, outline). They are also what the writer gets, so the owner sees exactly what the story will be written from.

### Auto-write

**On (the default):** the pipeline runs straight through, as above.

**Off:** the pipeline stops after the outline. The story waits in Needs you as **Ready to write**, showing its research notes and outline, with two actions:

- **Write article:** the pipeline continues from the stored outline: draft, editor pass, humanize, verifier, then the beat's approval setting as normal. The owner can edit the outline first; the writer follows the edited version.
- **I'll write it:** opens an editor with the outline and notes beside it. The result is a human-written story (below).

A story waiting to be written counts toward the day's story cap, so turning auto-write off doesn't make the desk pitch more. Research older than 24 hours is marked stale on the card, since facts about the present come from fact sources at publish time. Assignments already stop for a person at the pitch (ADR 0023), so auto-write doesn't change them: picking an angle with `assign pick` runs research notes and the outline, then writes on, unless the beat has auto-write off, when the story waits as Ready to write like any other.

### Stories the owner writes

A story the owner writes themselves, from "I'll write it", is the owner's work:

- **It skips the verifier** and publishes when the owner approves it. This keeps the hard rule: nothing publishes without passing the verifier *or an explicit human approval*. Publishing it is that approval, so the publish gate never auto-publishes one.
- **It is recorded as human-written, internally only.** The story row records `author: human`, for the desk, the ledger and the evals. Like every story, it carries no AI disclaimer or label on the site or any channel (ADR 0038). The research panel stays with it in the desk.
- **Its quotes are checked, as warnings.** The quote matcher still runs on the owner's draft against stored evidence, and shows any quote it can't find as a warning beside the draft, without blocking. The owner decides; the editor also shows the stored quotes beside the draft to make copying them exact easy. This needs `CLAUDE.md`'s quote rule and `docs/spec.md` (Verification) to say the rule blocks machine-written copy only, with an ADR, in step 5, before anything here is built.
- **Its claims go in the ledger as `needs_review`.** The claim extractor runs on it (no judge), and each claim is stored with that verdict and no `via`, so a later machine-written story never treats it as checked. The consistency check (ADR 0018) compares new stories against verified claims only, so a human-written story never blocks one.

### Cadence

The sweep options write the same cron `schedule` the scheduler reads (ADR 0012). Quiet hours skip full sweeps and the fast lane inside the window; a sweep due inside the window waits for its end. Beats had no time zone (cron was read in UTC), so the beat gains a `timezone` field (IANA name, default UTC) that both the schedule and quiet hours are read in. As built (ADR 0065): the scheduler reads the cron in the beat's time zone (a time a clock change skips doesn't run; one it repeats runs once), keeps every sweep out of quiet hours (a due one waits for the window's end, which may be past midnight), and runs the fast lane every `fast_lane_minutes`; a manual `newsroom run --once` isn't held by quiet hours. Stories per day stays the desk's cap; budgets stay on the review screen at their safe defaults (beat probe: never inferred).

### Story handling: follow-up or update

When a new item lands on a thread that already has a story, threads in code decide it belongs there (ADR 0013). This setting chooses what's written:

- **Follow-up story** (built, the default): a new `follow_up` story that links the earlier one.
- **Update the original** (roadmap v1.0, live stories): the earlier story gets a timestamped update block, and its summary is rewritten. The update goes through humanize and the verifier like a new story, and a changed version of a published story goes through approval again under the beat's approval setting. Needs its own ADR before it's built; until then the option is shown but disabled, "coming with live stories".

### Publishing

The two existing modes, in plain words: **I approve everything** (`queue`) and **Publish clean stories, I approve the rest** (`auto_after_checks`, ADR 0022). That second one is the hybrid: clean stories go out; blocked stories, thin briefs and anything a person must see wait. There is no "publish everything" option, by design: nothing machine-written publishes without passing the verifier or a person's approval.

### Breaking news

Today breaking news is the fast lane (a watchlist sweep 15 minutes after the last one, without the search seeds, ADRs 0012, 0014; corroboration can still search on it, ADR 0030), the `breaking` story type (120 words, inverted pyramid) and threads, which turn anything further on the story into follow-ups. The settings add:

- **Fast-lane interval:** 5, 15 or 30 minutes. A shorter interval costs more X reads, and each story it finds can also spend corroboration searches and model calls; the review screen estimates all three against the beat's budgets.
- **Breaking stories' approval:** by default a breaking story always waits for a person, even on a beat that publishes clean stories alone, because breaking stories are the likeliest to rest on one early report. The owner can let them follow the beat's approval setting. As built (ADR 0064): a story saved as type breaking waits in the publish gate unless `breaking.approval` is `follow_beat`; on step 1 and in the probe, follow_beat can be chosen only with `auto_after_checks`, and the choice shows only then (a hand-written `beat.yaml` may pair it with `auto`, the same gate); a story of unknown type waits too.
- **Auto-write and breaking:** with auto-write off, a breaking story waits as Ready to write like any other, marked Breaking at the top of Needs you.

## Interfaces

**Web UI** (style guide §10). Step 1 ("Name it") has the name, the description, then the settings groups in the order of the table, each with its default chosen. Voice presets show their example paragraph on focus; "Custom" opens a paste field. (As built, ADR 0059: the choice is labelled "Your own writing" and opens two to five paste boxes, and a voice question is answered with one radio.) Each chosen setting appears in the right rail as confirmed, not dotted. The probe's questions follow, then the playback shows every setting as an editable sentence ("Stories are written in first person and labelled Opinion."). The review screen keeps budgets and the final approval check.

The story page gains a **Research** panel: sources with what was taken from each, the summary, the perspective questions, and the outline. A Ready to write story opens on that panel, with **Write article** and **I'll write it**.

**API.** `POST /api/probes` accepts a `settings` object; each present key sets its slot as confirmed. `GET /api/voices` lists presets with their example paragraph. `GET /api/stories/{id}` includes `research` and `outline`. `POST /api/stories/{id}/write` continues the pipeline from the outline (with an optional edited outline); `POST /api/stories/{id}/human-draft` saves the owner's own story, and `POST /api/stories/{id}/human-draft/check` checks its quotes while they write; `StorySummary.author` says whose a story is (ADR 0047).

**CLI.** `newsroom beat probe "<name>" --description "..." --voice columnist --auto-write off ...` with one flag per setting; `newsroom voices list`; `newsroom queue show <id>` prints the research and outline; `newsroom queue write <id>` writes a Ready to write story.

## Data model

- **`beat.yaml`** (`packages/schema`), all optional with the defaults above: `writing.auto_write`, `writing.humanize`, `research.depth`, `research.perspectives`, `timezone`, `quiet_hours`, `fast_lane_minutes`, `on_new_facts`, `breaking.approval`.
- **`style.md`** `## Voice` gains three lines the probe writes and a parser reads: `Point of view:`, `Formality:` and `Opinion:`.
- **Beat:** the custom voice fingerprint, stored on the beat's row as JSON (ADR 0034), exported with the pack as `voice.json`. As built (ADR 0054): its schema is `voice_fingerprint.schema.json`; it keeps sentence and paragraph lengths, punctuation rates, the samples' top connectors and paragraph openers, and type-token ratio, and leaves out the fork's Spanish ratio and top content words. Its 0 to 100 score weighs sentence length 3, connectors 3 and punctuation 2.
- **Story file schema:** `story.schema.json` gains `author` (`agent` or `human`, default `agent`) and the status `ready_to_write`, and `schema_version` goes up to 3 (ADR 0003; 2 is ADR 0038's); old files read as `author: agent`.
- **Research and outline** are internal working material, not part of the story file: they live in their own table keyed by story id, not in the row's file-shaped fields (ADR 0033), so they're never exported or published.
- **Probe profile:** new optional slots (`research`, `writing`, `story_handling`, `breaking`), per-field state where a slot holds several settings, and the `setting` evidence kind, so existing profiles stay valid.

## How the settings drive the agents

| Agent | New input | What changes |
| --- | --- | --- |
| Scheduler | `quiet_hours`, `fast_lane_minutes` | When sweeps run |
| Desk | Editorial line | Selection and angles follow the line |
| Perspectives (new) | Angle, evidence, `research.perspectives` | Questions for research and the outline |
| Corroboration | Perspective questions, `research.depth` | Search queries, how many |
| Research notes (new) | Evidence used | Per-source takeaways and summary, stored |
| Outline (new, split from the writer) | Notes, questions, story type | Stored outline; where auto-write off stops |
| Writer | Outline, voice fields | Drafts from the stored outline |
| Humanize (new) | Draft, `style.md`, fingerprint | Final wording before checking |
| Verifier | Nothing new | Checks the humanized copy; unchanged by rule |
| Publish gate | `breaking.approval`, `author` | Breaking waits by default; human-written never auto-publishes |

## Evals and success measures

- **Humanize:** on the writing golden briefs, the detector's score drops (target: no flag-on-sight tells left) and the judge's readability score rises, with **zero** changed quotes and no claim citing a new id. Verifier pass rates on the humanized copy must not fall versus the un-humanized draft; a fall blocks the merge.
- **Voice:** for each preset, the golden briefs in that voice. The judge scores voice adherence (target 4 of 5); point of view and opinion are checked in code. Custom voices also score against their fingerprint.
- **Custom voice and the probe:** gold samples from three made-up writers; the drafted rules are judged against hand-written ones, the probe asks no more than two voice questions, and no six-word run from a sample reaches a story. As built (ADR 0056): instead of comparing rules with hand-written ones, the voice judge scores each writer's held-out paragraph against the drafted voice (it should read in it) and another writer's (it shouldn't).
- **Angle:** the desk's evals gain cases where the line should change the pick. The verifier's evals are rerun with each preset and line, and must not change.
- **Research notes and outline:** every takeaway cites a source it came from, every quote matches evidence exactly, and every outline point cites a source.
- **Perspectives:** on gold candidates, the questions are judged for relevance; at "full picture", a story about a claim against someone includes a question for their side.

## Build order (small PRs)

1. **Desk reads the editorial line.** Smallest, closes a spec gap. ADR.
2. **Outline as its own step, stored, and research notes in their own table.** ADR (supersedes part of 0024); eval run attached.
3. **Research panel** on the story page and in `queue show`. ADR (the API's new fields); screenshots.
4. **Auto-write:** the `ready_to_write` status, Write article, and the setting. ADR.
5. **Human-written stories:** I'll write it, `author: human`, the ledger verdict and the gate. ADR; `CLAUDE.md` and spec.md update (Verification, Editorial control).
6. **Humanize step** with the quote guard, density pre-check and `NOTICE`. ADR; eval run attached.
7. **Voice fields and presets:** schema for the `## Voice` lines, `prompts/voices/`, opinion labels. ADR; eval run attached.
8. **Settings on step 1:** API `settings`, CLI flags, per-field slot state, the `setting` evidence kind, the never-inferred list, the probe's clarifying questions, then the web form. ADR; screenshots.
9. **Custom voice:** `voice-draft`, the fingerprint on the beat's row, and their evals. ADR.
10. **Research depth and the perspective step.** ADR; eval run attached.
11. **Cadence and breaking:** `timezone`, quiet hours, fast-lane interval, breaking approval. ADR.
12. **Update the original:** only with live stories (v1.0), its own spec section and ADR.

Every step changes behaviour, so each updates `docs/spec.md` and adds its ADR, per `CLAUDE.md`.

**Where it fits.** The owner approved it and added it to `docs/build-plan.md` (Beat settings) on 2026-11-29, so its steps are now on the build plan. `docs/beat-probe.md` is unchanged until step 8, which updates its safe-defaults section (approval can be set on step 1), its review screen and its interfaces. Steps 1 to 6 change the pipeline every story goes through, so they come first; steps 7 to 11 extend the probe, are mostly roadmap v0.2 work, and come after its web flow. There is no two-week run to wait for (ADR 0039).

## Risks and open questions

- **Humanize changing meaning.** A rewrite can soften "denied" into "disputed" with no quote touched. The verifier catches claims that lose their support, but not every change of tone. The evals compare claims before and after, and the editor shows the owner a before-and-after diff on request.
- **Cost.** Humanize, research notes and the separate outline add up to three model calls a story. The density pre-check and the per-beat humanize switch are the levers; the review screen shows the estimate.
- **Human-written stories and trust.** They skip the verifier by the owner's choice, and readers can't tell them from checked stories. Their claims stay `needs_review` in the ledger so the newsroom itself never mistakes them for checked.
- **"Mostly our side" and trust.** This spec still seeks the other side's response for stories that accuse someone; the owner decides.
- **First person and opinion.** The claim extractor must separate opinions from facts, or opinions get sent back as unsupported. The extractor's evals need opinion cases before preset voices with opinion ship.
- **Custom samples.** Pasted samples could be someone else's copyrighted writing. They stay private to the beat, are only used as style examples, and the six-word rule stops them reaching stories.
- **The fork is small.** adelaidasofia/humanizer has a handful of stars. We adapt its ideas into our own tested code rather than depend on it.

## Sources

- [STORM paper](https://arxiv.org/abs/2402.14207) and [code](https://github.com/stanford-oval/storm)
- [How Well Do LLMs Imitate Human Writing Style?](https://arxiv.org/abs/2509.24930)
- [Catch Me If You Can? Not Yet](https://arxiv.org/abs/2509.14543)
- [PersonalBench](https://arxiv.org/abs/2608.19746)
- [blader/humanizer](https://github.com/blader/humanizer)
- [adelaidasofia/humanizer](https://github.com/adelaidasofia/humanizer)
- [conorbronsdon/avoid-ai-writing](https://github.com/conorbronsdon/avoid-ai-writing)
- [Wikipedia: Signs of AI writing](https://en.wikipedia.org/wiki/Wikipedia:Signs_of_AI_writing)
