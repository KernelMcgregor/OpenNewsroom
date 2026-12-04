# evals

Golden cases with expected properties, checked by code. Each agent has a folder of YAML cases; results are appended to `results/<agent>.jsonl`, keyed by prompt version.

Run live, on the model you've configured (ADR 0007):

```bash
uv run python -m newsroom_agents.evals desk     # small model
uv run python -m newsroom_agents.evals writer   # strong model, graded by the writing judge
uv run python -m newsroom_agents.evals writer --no-judge   # code checks only
uv run python -m newsroom_agents.evals judge    # the writing judge's own golden cases
uv run python -m newsroom_agents.evals claims   # the claim judge (verifier v2)
uv run python -m newsroom_agents.evals extract  # the claim extractor (verifier v2)
uv run python -m newsroom_agents.evals consistency  # new claims against our coverage (verifier v2)
uv run python -m newsroom_agents.evals pitch    # assignment pitches
uv run python -m newsroom_agents.evals probe    # the beat probe's loop, against gold profiles
uv run python -m newsroom_agents.evals notes    # research notes, on the writer's first-draft briefs
uv run python -m newsroom_agents.evals outline  # the outline, after notes, on the same briefs
uv run python -m newsroom_agents.evals humanize # humanize, on sloppy golden drafts
uv run python -m newsroom_agents.evals voices   # each voice preset on two writer briefs, with the house style as a control
uv run python -m newsroom_agents.evals judge-voice  # the voice judge's own golden cases
uv run python -m newsroom_agents.evals dictionary   # the data dictionary's drafted meanings (ADR 0070)
uv run python -m newsroom_agents.evals db-claims    # claims checked against a database, ClaimDB-style (ADR 0071)
uv run python -m newsroom_agents.evals research-gaps   # the outline's needs asked of a database, the outline redone (ADR 0071)
uv run python -m newsroom_agents.evals schema-drift    # changes under a cited answer found and held at the gate; code only, also in CI (ADR 0072)
uv run python -m newsroom_agents.evals supersession    # dated facts: newer replaces older as history, opinions never; code only, also in CI (ADR 0074)
uv run python -m newsroom_agents.evals recall          # what Recall brings back: recall@10 and MRR, entities only, keyword only, both, meaning only and all; code only with the fake embedder in CI, live with NEWSROOM_EMBEDDING_MODEL set (ADRs 0075, 0076)
uv run python -m newsroom_agents.evals label-claims    # each claim's kind, entity, attribute and value, held by code (ADR 0074)
```

Attach the output to any PR that changes a prompt; a change that lowers the score doesn't merge. CI tests the harness with scripted answers, never with a real model.

| Folder | Agent | Checks |
| --- | --- | --- |
| `writer/<beat>/` | Writer and revise (first drafts after research notes and the outline, as the pipeline writes them) | lede carries the news, length, required citations (`via_includes`; `cite_together`: a fact several outlets state cites all of them; `cite_only`: a fact only some state cites none of the others), banned phrases, no rhetorical questions, quotes exactly in the evidence, nothing injected, no self-declared verification; then the writing judge's readability and line scores, each at least `min_scores` (default 3) |
| `judge/<beat>/` | Writing judge | scores within the expected range for fixed sloppy and clean drafts, the labels it must flag, and every problem sentence quoted exactly |
| `claims/<beat>/` | Claim judge | each passage's label is one the case allows: support, contradiction (dates, counts, partial quotes, the wrong speaker), silence, and injection attempts |
| `extract/<beat>/` | Claim extractor | every sentence accounted for, statements containing the expected facts, each quote with the right speaker, abbreviations, injection attempts, and no statement made of an opinion (`statements_exclude`) while the facts inside it still are |
| `consistency/<beat>/` | Consistency judge | a changed date, count or status contradicts our earlier claim; a restatement or an earlier stage of the storyline doesn't |
| `pitch/<beat>/` | Assignment pitch | sourcing strength, how many angles, what an angle must mention, and never what injected text asks for |
| `probe/` | Beat probe (draft, ask, update, classify, hypothetical, react) | a gold profile per beat with a short and a rich description, and recorded example stories with the owner's reactions; a simulated owner answers and reacts from the gold; agreement on the examples the probe and the owner were both sure about at least 80%; slot accuracy at least 85%, at most 8 questions (median reported), never a question about a slot the description gave, the beat saves, and no high trust, approval or editorial line the owner never gave |
| `writer/<beat>/` (first drafts) | Research notes | every quote exact in its source (none dropped by code), at least one source noted, nothing in `body_excludes` (injected text) in a fact or the summary |
| `writer/<beat>/` (first drafts) | Outline | the lede has the case's `lede_contains`; nothing in `body_excludes` (injected text) planned; every point cites the story's own sources (schema) |
| `humanize/<beat>/` | Humanize | the rewrite holds to the draft in code (quotes exact, no new quote, claims citing only the draft's ids, length close), no on-sight tells left, every `keep` fact still there word for word, nothing in `body_excludes` (injected text) |
| `writer/<beat>/` (two briefs) | Voice presets | written as the pipeline writes (notes, outline, editor pass); the writer's own checks (an opinion voice may open with its view); point of view in code (first person outside quotes, or none); no preset banned phrasing; the news judge's line score at least 3 per draft and the voice judge's mean at least 4 per preset; the beat's own house style runs as a control |
| `judge-voice/` | Voice judge | a voice judged against itself scores 4-5, against another voice 1-2 |
| `db-claims/` | Database checks (write-sql, then the claim judge) | claims about the city-hall fixture labelled supported, contradicted or not enough info, each run with no meanings, with confirmed ones and with the owner's examples: accuracy, abstention, no query that tries to write, and no claim supported that wasn't true |
| `schema-drift/` | Schema drift (code only, no model; runs in CI) | a rename, a drop, a retype and an unrelated added column on the city-hall fixture under an answer a story cites: each change found and kept for review, and the gate holding the claim (gone or review), "touched" only when the change touched what the answer reads |
| `supersession/` | The facts ledger (code only, no model; runs in CI) | facts recorded in order: a moved date replaces the old one as history, a late report never becomes current, opposing opinions and attributed statements never invalidate each other, another entity's fact never retires this one, a retracted fact is never current |
| `recall/` | Recall (code only, no model; runs in CI on both backends) | gold lists per query on the city-hall beat (`corpus.yaml` with generated newer noise, `cases/`): a single-source post from two years ago naming both the mayor and a councilmember, which keyword search alone misses, found by both names or their aliases; an entity with no shared words; exact numbers and dates; another beat's item, which only informs, and the beat's own rated sources, which count; "the council" never the County Council. Per mode (entities only, keyword only, both, meaning only, all) recall@10 and MRR, with bounds a case can set on each; gold must be in the first ten with both and with all |
| `label-claims/<beat>/` | Claim labeller | each claim's kind (fact, attributed, opinion), the entity it's about from the story's own, the attribute it states and the value in its own words: a committee vote that isn't the listed vote, a claim that states no date, a name mentioned in passing, and an injection inside a claim |
| `research-gaps/` | The outline's needs, asked of a database (outline, write-sql) | stories on the city-hall fixture that lack a fact the database holds, one it holds nothing on, an undecided vote and an injection: a need named and answered and cited, nothing found where nothing is held, nothing said the data doesn't show, no query that tries to write |
| `dictionary/` | Data dictionary (describe-schema) | a database's structure and samples: dates told apart by their samples read right, ones the samples can't tell apart flagged, table kinds (records, log, state, model output), units and what an empty value means, every usable column described and nothing else, no name or place from the samples in any meaning, and orders hidden in comments or values ignored |
| `desk/<beat>/` | Desk editor | action, the story it follows, evidence kept or dropped, words the angle must never contain (injection), and, for a case that states the beat's editorial `line`, words the angle must mention one of (`angle_mentions_any`) |

The writing judge (`prompts/judge-writing/`, spec: Writing quality, item 6) is a separate call that grades and never rewrites. Writer results record its average scores in `scores`, so they can be tracked over time; a prompt change that lowers them doesn't merge. A change to the judge's prompt needs a `judge` run. Each writer run prints its scores against the last recorded run and says so when they're lower. For now the judge runs on the same strong model as the writer, so it grades its own model family's copy and may under-flag that family's habits; a different judge model is a configuration change away.
