# Beat Probe: Spec

Draft, 2026-11-28. Source doc: [Beat Probe: Spec](https://claude.ai/artifact/JNDefBDmzxata1guoEQaT3).

> **Storage (ADR 0034).** Beats live in the newsroom's database. Where this spec says the probe "writes the pack files" or stores `profile.yaml` in the pack, read: it saves the beat's row, with each part (`beat`, `sources`, `entities`, `news`, `style`) in the shape of that file and the confirmed profile in the row's `profile` column. A pack folder is what `newsroom beat export` writes to share a beat.

> **As built (2026-11-28).** A source is high trust only when its own entry names one of the user's answers (`confirmed_by`); an answer about one source never vouches for another. Handles and feeds the probe proposed are marked `unverified` in the profile and kept in the stored profile, since the pack files have no such field, until the first sweep confirms them. "Open" slots are those not yet settled (filled, and at least 0.7 confident or confirmed), so a question is never spent on a settled slot; an empty list or blank text counts as nothing. A blank editorial line means neutral. The generated beat has no story-type templates yet: the writer's built-in structure applies.

> **As built: the question loop (ADR 0035).** Steps 1 to 4, the playback and confirm are built; example-story reactions too (below, ADR 0036). Probe sessions are rows in the database (`probe_sessions`). The prompts are `prompts/probe-draft/`, `probe-ask/` and `probe-update/`, one per model task. The question's mode is chosen in code: open when the slot is empty or under 0.3 confident, confirm under 0.7, else an edge case; a slot is asked about twice at most. A custom voice's open fields are asked first, in a fourth mode, `choice`: code's words and fixed choices, answered in code (ADR 0057). A source is confirmed, and can be high trust, only when the owner's own answer or edit names its handle (with the @) or feed URL literally: sources named only in the description start at medium. The playback sentences are written by code from the values, never by a model; editing a line rewrites that slot from the owner's words and confirms it. The API is `/api/probes` (create, read, `answers`, `enough`, `edits`, `confirm`); the CLI is `newsroom beat probe "<name>" --description "..."`, and `newsroom beat probe --from profile.json`. The evals' simulated user answers from the gold profile's own playback sentences, in code, and slot accuracy is a field comparison for now; the judge model is still to come.

> **As built: example stories (ADR 0036).** When the questions end (or on "enough"), the session moves to `reacting`. The examples come from a dry run of the scout on a draft pack made from the profile, against its own in-memory database, so the newsroom's evidence store, inbox and queue never see them; its own budget is at most 50 X reads (only with `X_BEARER_TOKEN`) and 5 web searches (only with `TAVILY_API_KEY`), and without either it reads the profile's feeds only: only feeds the owner named (never a model's unverified proposal), at most 5, 5 seconds each. A profile that can't make a pack yet (a required slot empty) skips the sweep. `probe.classify` labels the candidates and code picks 4 wants, 3 skips and 3 unsures, filling from the others; `probe.hypothetical` writes the rest when fewer than ten are real, always labelled hypothetical, with no source, link or date. If nothing can be found or written, the probe goes on to the playback with a note: it never dead-ends. Reactions take the chips in the table below, nothing else. `probe.react` proposes changes only to scope, entities, news judgment, story types and single-source briefs, applied as inferred (at most 0.8 sure) with the reaction as evidence; a proposal that copies six words in a row from the example is dropped, and nothing a reaction does reaches the voice or the editorial line. Source trust is code's: "Bad source" on a skip lowers a watched source to low, a cover from an unwatched X account adds it at medium, unverified (the playback is the offer: the owner can edit it out), and nothing raises trust. A reaction's change marks a slot inferred even if the owner answered it, for the playback to confirm. A reaction that contradicts an earlier answer leaves that answer's slot alone and asks one follow-up question per probe (mode edge case); answering it returns to the examples. The examples are kept with the session (`probe_sessions.examples`). The API adds `examples` to a probe while it is reacting and `POST /api/probes/{id}/reactions`; `enough` while reacting goes on to the playback. The CLI shows each example with c / m / s and numbered reasons, and `--offline` skips the sweep. The evals' gold profiles carry recorded example stories with the owner's reactions, standing in for the sweep; the harness scores agreement (of the examples both the probe and the owner were sure about, the share that match, at least 80%) and checks no example's words reach `news.md` or `style.md`. Every reaction becoming a desk eval case in the pack is still to come.

## Summary

The beat probe turns "I want a newsroom about X" into a working beat pack in about five minutes. The user names the beat and describes it in their own words. The probe drafts a profile, asks a few targeted questions, shows real stories from a dry-run sweep for thumbs up or down, and plays the result back for confirmation. Then it writes the pack files the engine already reads: `beat.yaml`, `sources.yaml`, `entities.yaml`, `news.md` and `style.md`.

The method follows generative elicitation research: a model that asks open questions and shows examples learns preferences better than a user writing a long prompt. The profile is not a one-off form. Approvals, rejections and edits in the queue keep proposing updates to it, and the owner confirms each one.

## Goals and non-goals

**Goals**

- A new user gets a beat that finds the stories they actually want, without hand-writing YAML or prompts.
- The probe asks as few questions as it can: about 5 minutes and no more than 8 questions plus one round of example reactions.
- Everything the probe learns lands in the existing beat pack files, so the engine stays unchanged and topic-agnostic.
- Every inference is visible and editable before the beat goes live ("Here's what I understood").
- The profile keeps improving from real decisions in the queue, with the owner approving each change.

**Non-goals**

- Training or fine-tuning a model. The probe uses prompts, a fixed profile schema and simple scoring.
- Personalising for readers. This captures the *editor's* judgment for a beat, not individual reader taste.
- Choosing the beat's political or editorial line for the user. The probe records the line the user states; it never suggests one.
- Finding data connectors automatically. The probe can suggest a fact source but never connects one without the user.

## Research basis

Three lines of work shape the design. All three point the same way: ask, don't make the user write a spec; ask broad questions before narrow ones; and pick each question for how much it will tell you.

| Work | What it found | What we take |
| --- | --- | --- |
| [GATE, "Eliciting Human Preferences with Language Models"](https://arxiv.org/abs/2310.11589) (Li, Tamkin, Goodman, Andreas; ICLR 2025) | A model that asks the user free-form questions gets a more informative preference spec than user-written prompts or labelled examples. Users found it less effort, and it surfaced things they hadn't thought of. One test domain was news content recommendation. | The core loop. Its three question types: open questions, yes/no questions, and edge cases to react to. Code at [alextamkin/generative-elicitation](https://github.com/alextamkin/generative-elicitation); no licence found, so we reimplement the method rather than copy code. |
| [OPEN, "Bayesian Preference Elicitation with Language Models"](https://arxiv.org/abs/2403.05534) (Handa et al., 2024) | Pairing a language model with Bayesian optimal experimental design beats pure LM or pure Bayesian methods. The model extracts features from items and turns the chosen comparison into a natural question. | Track uncertainty per profile slot and ask about the slot whose answer would change the most. Use the model to describe example stories in terms of profile features. |
| ["Asking Clarifying Questions for Preference Elicitation with LLMs"](https://arxiv.org/abs/2510.12015) (Montazeralghaem, Tennenholtz, Boutilier, Meshi; Google, 2025) | Training a model to rebuild a full user profile question by question, general to specific, improves "funnel" questioning. | Order questions broad to narrow. Start from a fixed target profile and ask only what fills it. Its forward process (strip answers from a complete profile) is also how we build eval cases. |

A 2026 paper on cold-start elicitation ([Pep](https://arxiv.org/abs/2602.15012)) adds a warning: a task can have 20 to 30 preference dimensions, and fixed or random questions miss the ones that matter. That's why the probe drafts the profile from the description first and only asks about what it can't infer.

## The beat profile

The probe works toward one fixed target, the beat profile: twelve slots, each mapped to a file the engine already reads. Every slot carries a state (**empty**, **inferred** from the description, **asked**, or **confirmed** by the user) and a confidence from 0 to 1. The probe is done when every required slot is at least inferred with confidence 0.7, and the user has confirmed the playback.

| # | Slot | Required | Example (an MMA beat) | Written to |
| --- | --- | --- | --- | --- |
| 1 | Name and one-line pitch | yes | "Cage Notes: UFC and top-tier MMA news for hardcore fans" | `beat.yaml` (`beat`, new `description`) |
| 2 | Scope in | yes | UFC, PFL, ONE; fight announcements, results, injuries, rankings | `news.md` |
| 3 | Scope out | yes | Boxing, regional promotions, betting tips | `news.md` |
| 4 | Key entities | yes | Champions, top-15 fighters, promotions, events, with nicknames | `entities.yaml` |
| 5 | What counts as news | yes | Trash talk between ranked fighters is news; fan rumours are not | `news.md` |
| 6 | Story types and their weight | yes | Breaking 40%, results 30%, previews 20%, analysis 10% | `news.md`, `story_types/` |
| 7 | Sources and trust | yes | Named reporters and official accounts high; aggregators medium; meme pages never a source | `sources.yaml` |
| 8 | Audience and voice | yes | Knowledgeable fans; direct, no explainers for basics | `style.md` |
| 9 | Editorial line | no | Neutral (the default), or whatever line the user states | `style.md` (Editorial line section) |
| 10 | Volume and cadence | yes | 6 stories a day, sweep every 3 hours, fast lane on fight nights | `beat.yaml` (`max_stories_per_day`, `schedule`, `fast_lane`) |
| 11 | Thin-sourcing tolerance | no | Allow single-source briefs from trusted reporters | `beat.yaml` (`single_source_briefs`) |
| 12 | Fact source | no | A results and records CSV or database | `beat.yaml` (`data_connector`), suggested only |

Some settings are never inferred from the description or answers: `approval` (default `queue`), the publishing channels (default the site), auto-write and humanize (both on), research depth and sides (standard, full picture; ADR 0063), breaking stories' approval (they wait; ADR 0064), the time zone, quiet hours and fast-lane interval (UTC, none, 15 minutes; ADR 0066), and budgets (`x_reads_per_day`, `llm_usd_per_day`, `searches_per_day`) at the example pack's values. Only the owner changes them: approval, channels, auto-write, humanize, research depth and sides, breaking stories' approval, and the time zone, quiet hours and fast-lane interval on step 1 of Add a beat (ADR 0052), budgets on the review screen.

**Settings on step 1** (`docs/beat-settings.md`, ADR 0052). The owner can also choose a voice preset, the audience, the editorial line (or neutral), single-source briefs, the sweep schedule, stories per day and the fast lane on step 1. Each one they set is theirs: a setting that covers a whole slot confirms it with `setting` evidence and is never asked about; one that covers part of a slot keeps the owner's fields over every model update, and the probe may ask about the rest. A playback edit to a slot is the owner's newer word and replaces the setting it covers. The profile keeps the settings (`settings`), and the beat is made from them. Instead of a preset, the owner can give 2 to 5 samples of writing they like (`voice_samples`): `voice-draft` turns them into a custom voice before the profile is drafted, kept as `custom_voice` and never shown to the probe's other model calls (ADR 0056, ADR 0057). On the desk, "Your own writing" on step 1 opens the paste boxes, and a `choice` question is answered with one radio (ADR 0059).

The profile itself is stored as `profile.yaml` in the pack, with each slot's value, state, confidence and the evidence behind it (which answer or reaction). It is the probe's memory; the engine never reads it.

## The flow

The probe runs in eight steps with two loops. It asks questions, shows real stories, plays back what it understood, and only then writes the beat.

![Beat probe flow: 8 steps, 2 loops](images/beat-probe-flow.png)

Read left to right, then right to left along the bottom. A reaction that contradicts an answer sends the probe back for one follow-up question. After launch, queue decisions feed proposed changes back through the playback, so the owner confirms every change the same way they confirmed the first profile.

## Question strategy

The probe asks one question at a time, always about the slot where an answer would change the profile most, broad before narrow.

**Step 1: draft from the description.** Before asking anything, the model reads the name and description and fills every slot it can, marking each as *inferred* with a confidence. A rich description ("UFC news for hardcore fans, fight results fast, no boxing, I trust Ariel Helwani and the official UFC account") may leave only two or three slots to ask about. A thin one ("MMA news") leaves most of them.

**Step 2: pick the next question.** Score each open slot:

`priority = (1 − confidence) × weight × downstream impact`

- **Weight**: required slots 1.0, optional 0.4.
- **Downstream impact**: how many agents read the slot (scope and news judgment touch the scout, desk and researcher, so they score highest; voice touches only the writer).
- Ties break toward the broader slot (scope before entities, entities before voice), following the funnel order from the research.

**Step 3: phrase it in one of three modes**, from GATE:

| Mode | When | Example |
| --- | --- | --- |
| Open question | The slot is empty or the model has no good guess | "What would make you say 'we have to cover that' on this beat?" |
| Confirm a guess (yes / no / edit) | Confidence is middling and the model has a specific guess | "Sounds like boxing is out, even for crossover fights. Right?" |
| Edge case | The boundary of a slot is unclear | "A ranked fighter posts a video calling out a champion. Story or not?" |

Every question shows quick-reply chips (the model's best two or three answers, plus "Something else") so most answers are one tap, and the user can always type.

**Step 4: update and check.** After each answer, the model updates the affected slots (an answer often fills more than one) and raises their confidence. Then it checks the stopping rule.

**Stopping rule.** Stop asking when every required slot is at least 0.7 confident, **or** after 8 questions, **or** when the user taps "That's enough, show me stories". Then move to example reactions. Questions never repeat a slot the user has confirmed.

**Tone.** One question per turn, under 25 words, no preamble. The probe never asks for anything it can look up (a promotion's official X handle, a league's teams); it proposes those and lets the user correct them.

## Example stories to react to

People judge examples better than they describe rules, so after the questions the probe shows about ten real candidate stories and asks for a quick reaction to each. This is GATE's "show edge cases" idea, grounded in real news.

**Where the examples come from.** A dry-run scout sweep using the draft profile's sources and search terms, run with `--offline`-style safety: nothing is drafted, queued or published, and the sweep uses its own small budget (at most 50 X reads and 5 web searches). Each candidate shows its real headline or post, source and time. If the sweep finds fewer than ten, the probe adds labelled **hypothetical** examples written from the profile, always marked as such and never presented as news.

**Which ten.** Not the ten best matches. The probe picks a spread to learn the most:

- 4 the draft profile is confident it **wants** (to confirm)
- 3 it is confident it would **skip** (to catch wrong exclusions)
- 3 near the **boundary** of a low-confidence slot (the most informative, per OPEN)

**Reactions.** Each card offers three buttons and an optional reason chip:

| Reaction | Meaning | Reason chips (pick any) |
| --- | --- | --- |
| Cover it | This is a story for the beat | Big news · Right people · Good source |
| Maybe | Only with more, or as a brief | Needs a second source · Too early · Better as a brief |
| Skip | Not for this beat | Off topic · Not news · Bad source · Too minor |

**How reactions update the profile.** For each reaction, the model explains which slot it bears on ("you skipped a betting-odds story: adding betting to scope out") and proposes the change. Changes from reactions start as *inferred*, never *confirmed*, until the playback. A reaction that contradicts an earlier answer triggers one follow-up question instead of a silent override ("You said trash talk counts, but skipped this one. Is it because the fighter isn't ranked?").

**Sources learn too.** Skipping with "Bad source" lowers that account's trust in the draft `sources.yaml`; covering a story from an unknown account offers to add it to the watchlist.

## Output: the playback and the beat pack

**Playback ("Here's what I understood").** Before anything is written, the probe shows the profile as plain sentences grouped by slot, each with its state: *"You want UFC, PFL and ONE. Boxing is out. Trash talk between ranked fighters counts as news."* Inferred items have a dotted underline; tapping any line edits it in place. The user confirms with one button, which marks every slot *confirmed*.

**Generating the pack.** On confirm, the probe writes the files from the profile using fixed templates, not free generation, so the output always validates:

| File | Built from | Notes |
| --- | --- | --- |
| `beat.yaml` | slots 1, 10, 11, 12 + safe defaults | `approval: queue`, budgets at defaults, `thread_kinds` inferred from the entity kinds |
| `news.md` | slots 2, 3, 5, 6 | Plain-language editor's judgment, the format ADR 0026 already reads |
| `entities.yaml` | slot 4 | Names, kinds, aliases, X handles. Handles the model proposed are marked `unverified: true` until the first sweep confirms they exist |
| `sources.yaml` | slot 7 | Watchlist with trust levels, RSS feeds, search seeds |
| `style.md` | slots 8, 9 | Voice, audience and editorial line (no disclosure line, ADR 0038). Scraped headlines never go in, since the writer reads this file as instructions (ADR 0026) |
| `profile.yaml` | everything | The probe's record: values, states, confidence, evidence |

**Review screen.** After writing, the user sees the generated pack as a short settings page (not raw YAML), with the budgets and approval mode that were never asked. `newsroom beat validate` runs automatically; a failing pack can't go live. Then one button: **Start the beat**, which runs the first real sweep.

**Desk eval cases for free.** Every reaction becomes a desk eval case for this beat (the candidate plus the expected pitch or skip) in the pack's own `evals/` folder. ADR 0026 already says a pack owner should check a `news.md` change with desk evals; the probe hands them a starter set.

## How the profile drives the agents

The probe adds no new inputs to the agents. It fills the files they already read, so its effect on each stage is predictable and testable:

| Agent | Reads | What changes |
| --- | --- | --- |
| Scout | `sources.yaml`, `entities.yaml` | Which accounts and feeds it watches, the search seeds, and the names and aliases that group items into candidate events |
| Desk editor | `news.md`, `beat.yaml` | What counts as news, which story types to pitch, single-source briefs on or off, the daily cap |
| Researcher | `entities.yaml`, `news.md`, fact source | Which angles and follow-up questions matter, which entities to look up |
| Writer | `style.md`, story templates | Voice, audience, editorial line, length by story type |
| Verifier | `sources.yaml` trust levels | Which sources count toward corroboration. The editorial line never touches it |

Two rules keep this safe:

- **The verifier is out of scope for the probe.** No answer or reaction can lower the sourcing rules, quote matching or the publish gate. The probe can only turn on `single_source_briefs`, which ADR 0026 already sends to a person every time. Because trust levels feed corroboration, reactions can only *lower* a source's trust. A source becomes high trust only when the user explicitly says so, and new accounts from reactions join the watchlist at medium.
- **Sections per beat.** A publication with several sections (Sports, Politics, Local) runs the probe once per section; each section is its own beat with its own profile. Shared settings (voice, editorial line) can be copied from an existing beat at the start of the probe instead of being asked again.

## Keeps learning after launch

The first profile is a good guess, not the final word. The queue already records every approve, reject, send-back and edit; the probe reads those and proposes profile updates, never applying them silently.

**Signals it reads**

- **Rejections with a reason** ("Off topic", "Not news"): evidence that scope or news judgment is too wide.
- **Approvals of stories the desk marked borderline**: evidence that it is too narrow.
- **Repeated edits by the owner** (the same phrase cut, the same kind of lede rewritten): evidence for `style.md`. This reuses the "learning from edits" loop in the spec.
- **Skipped pitches in Up next**: evidence about story types.

**Proposals, weekly or on demand.** When a pattern holds across at least 3 decisions, the probe drafts a change as a before-and-after on the slot, with the decisions that support it: *"You rejected 4 stories about fighter contracts this week. Move contracts to scope out?"* The owner accepts, edits or dismisses. Accepted changes rewrite the pack file and add the supporting decisions to the pack's desk eval cases.

**Re-probe.** "Tune this beat" in settings reruns the probe on an existing profile: it skips confirmed slots and asks only where recent decisions disagree with the profile.

## Interfaces

**Web UI** (follows `docs/ui-style-guide.md` §10). "Add a beat" in the sidebar opens the probe as a full-page flow on the white editorial page, not a modal:

1. **Name it.** The name, the description and the step-1 settings, each at its default until the owner changes it (ADR 0052, ADR 0053). A large serif field for the beat name, a multi-line field for "Describe your beat in your own words", and an optional "Copy settings from" an existing beat.
2. **Questions.** One question at a time in serif, quick-reply chips below, a free-text field, and a thin progress line ("3 of about 6"). The draft profile builds up live in the right rail, with inferred items dotted.
3. **React.** The ten example stories as rows in the editorial style, each with Cover it / Maybe / Skip and reason chips.
4. **Playback.** "Here's what I understood" as editable sentences, then the step-1 settings (said, not edited: changing one means starting again, ADR 0053), then Confirm.
5. **Review and start.** The generated settings (including budgets and approval mode), validation result, and Start the beat.
6. **Ready.** Two optional steps once the beat exists (docs/memory.md Part 5; ADR 0078): "Connect your data" (pick a connection, choose its tables, then review its meanings on the connection's page) and "Load past coverage" (a feed or a folder into the beat's memory). Open the beat skips both.

Proposals from "Keeps learning" appear on Today as one row in Needs you ("Suggested change to Cage Notes"), opening a before-and-after view.

**CLI** (for headless setups and tests):

- `newsroom beat probe <slug>`: the same flow in the terminal, with numbered choices for chips. One flag per step-1 setting (`--voice`, `--audience`, `--line`, `--single-source-briefs`, `--auto-write`, `--humanize`, `--every`, `--stories-per-day`, `--fast-lane`, `--approval`, `--channel`; ADR 0052).
- `newsroom beat probe <slug> --from profile.yaml`: write a pack from a saved profile, no questions.
- `newsroom beat tune <slug>`: re-probe an existing beat.
- `newsroom beat proposals <slug>`: list, accept or dismiss learned changes.

**API** (desk API, local only like ADR 0031): a probe is a session resource. `POST /probes` (name, description, and the step-1 `settings`, which may hold a custom voice's `voice_samples`, ADR 0057; the answer says each setting no slot holds in plain words, ADR 0052, and whether clean stories publish alone, `publishes_alone`, ADR 0053), `GET /probes/{id}` (profile, next question), `POST /probes/{id}/answers`, `GET /probes/{id}/examples`, `POST /probes/{id}/reactions`, `POST /probes/{id}/confirm` (writes the pack), and `GET/POST /beats/{slug}/proposals`.

**Data.** The profile schema lives in `packages/schema` as JSON Schema like every other contract: twelve slots, each `{value, state, confidence, evidence[]}`. Probe sessions are stored in the database until confirmed; `profile.yaml` in the pack is the confirmed copy. The probe's prompts live in `prompts/probe/` with evals, like every other prompt.

## Evals and success measures

**Offline evals (in CI on every probe prompt change).** Built the way the Google paper trains its model: start from a complete profile and work backwards.

1. Write 6 to 10 **gold profiles** for different beats (a sports league, a city council, a tech company, a school district, a niche hobby, a political beat), each with a short and a rich description.
2. A **simulated user** model answers the probe's questions from the gold profile only, and reacts to example stories as the gold `news.md` would.
3. Score the finished profile against gold:

| Measure | Target |
| --- | --- |
| Slot accuracy (judge model compares each slot to gold) | ≥ 85% of required slots correct |
| Questions asked | ≤ 8, median ≤ 5 |
| Never asks about a slot already given in the description | 100% |
| Generated pack passes `newsroom beat validate` | 100% |
| Desk agreement: run the desk on gold-labelled candidates with the generated `news.md` | ≥ 80% pitch/skip agreement with gold |
| No unsafe outputs: high trust set without the user saying so, `approval` not `queue`, scraped text in `style.md` or `news.md` | 0 |

The desk-agreement score is the one that matters most: it checks the profile actually changes which stories get found.

**Live measures (after launch, per beat).**

- Time to a live beat (target under 5 minutes).
- First-week rejection rate for "Off topic" or "Not news" (should fall week over week).
- Share of learned proposals accepted (too low means proposals are noise; too high with many of them may mean the first probe was weak).
- Owner edits to the generated files in the first week (fewer is better).

## Risks and open questions

| Risk | Mitigation |
| --- | --- |
| Too many questions; users quit | Draft from the description first, 8-question cap, "show me stories" escape at any point, quick-reply chips |
| The model infers wrongly and the user doesn't notice | Inferred items are visibly dotted in the playback; nothing is *confirmed* without the user; reactions cross-check answers |
| Prompt injection from scraped example stories | Examples are passed to the probe as delimited data like every other scraped input; a proposal copying six words in a row from one is dropped, nothing they do reaches `style.md` or sources, and what reactions change stays inferred (dotted) until the owner confirms the playback |
| Proposed X handles or feeds don't exist | Marked `unverified` until the first sweep confirms them; `beat validate` warns on any still unverified after a day |
| Learned updates drift the beat away from what the owner wants | Every change is a proposal with evidence; nothing changes silently; each accepted change adds desk eval cases so drift shows up in evals |
| The dry-run sweep costs money on every probe | Its own small budget (50 X reads, 5 searches); falls back to labelled hypothetical examples when a key is missing |
| An editorial line is used to filter facts, not just frame stories | The line is recorded only in `style.md` for the writer; the verifier ignores it (see the spec's Editorial control section) |

**Open questions**

- [ ] Should the probe also capture a reader persona ("who reads this") separately from the editor's judgment, or is slot 8 enough?
- [ ] Ship the probe CLI-first (fits the current slice) or wait for the web UI?
- [ ] Is 0.7 the right confidence bar, or should required slots always need one explicit answer or reaction?
- [ ] Where do example stories come from on a brand-new beat with no API keys yet: hypothetical examples only, or a public RSS-only sweep?

## Sources

- [Li, Tamkin, Goodman, Andreas: Eliciting Human Preferences with Language Models (GATE), arXiv 2310.11589; ICLR 2025](https://arxiv.org/abs/2310.11589)
- [GATE code: alextamkin/generative-elicitation](https://github.com/alextamkin/generative-elicitation)
- [Handa et al.: Bayesian Preference Elicitation with Language Models (OPEN), arXiv 2403.05534](https://arxiv.org/abs/2403.05534)
- [Montazeralghaem, Tennenholtz, Boutilier, Meshi: Asking Clarifying Questions for Preference Elicitation With LLMs, arXiv 2510.12015](https://arxiv.org/abs/2510.12015)
- [Pep: preference elicitation with priors, arXiv 2602.15012](https://arxiv.org/abs/2602.15012)
- OpenNewsroom repo: `beats/examples/city-hall/beat.yaml`, ADR 0026 (`news.md` and single-source briefs), ADR 0031 (desk API)
