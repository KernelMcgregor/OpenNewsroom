# packages/agents

Scout, desk editor, researcher, writer, editor pass and verifier. Each agent takes typed input and returns typed output; prompts come from `prompts/`. Agents that read raw scraped content get no write or publish tools.

Must not: give an agent that reads raw scraped content any write or publish tool, or put scraped text anywhere but delimited data.

So far: the scout (`newsroom_agents.scout`). It reads the watchlist (a recorded-posts fixture until the live X client in slice 5) and RSS feeds, stores every item that names a beat entity in the evidence store, and groups items that share an entity into candidates. It is plain code with no model, and it never writes anywhere but the evidence store.

Model access (`newsroom_agents.models`, ADR 0007): every agent calls a `Model` with a `ModelTask`. Trusted instructions are kept apart from untrusted text, which only appears in `<untrusted_data>` blocks, and answers are checked against a JSON Schema. The backends are `ClaudeCodeModel` (the default, `claude -p` locked down), `LiteLLMModel` and `ScriptedModel` for tests.

The desk editor (`newsroom_agents.desk.Desk`) skips a candidate whose evidence is all already cited, with no model call. Otherwise it asks the small model to pitch, follow up or skip. The answer can only name evidence and stories it was shown. Prompts load from `prompts/` (`newsroom_agents.prompts`). The eval harness is `newsroom_agents.evals`.

The writer (`newsroom_agents.writer.Writer`) turns a `Brief` (type, angle, evidence, fact-source records, coverage, house style) into a `Draft` whose every claim cites ids it was given. `revise` fixes only the verifier's problems.

The verifier (`newsroom_agents.verifier`, ADR 0008) is plain code. It checks exact quotes (`newsroom_agents.quotes`), re-reads cited data rows now, checks numbers and titles against them, applies the news-sourcing rule, and requires every number in the copy to belong to a claim. Outcomes: pass, fixable or block. With a claim judge (`newsroom_agents.claim_judge`, ADR 0016) it also checks each claim the code passed against the passages it cites, in a separate call that never sees the draft. With a claim extractor too (`newsroom_agents.extractor`, ADR 0017), every factual statement in the copy, and each quote's speaker, is judged against the story's own sources. With a consistency judge (ADR 0018), each passing claim is compared with the claims of our published stories, and a contradiction is flagged for the approver. Changes here follow the `verifier-change` skill.

The writing judge (`newsroom_agents.judge.WritingJudge`) grades a draft for readability and editorial-line adherence (1-5) and quotes each problem sentence with a label. It never rewrites, and it sees the angle, style and draft only as untrusted data. For now only the evals use it; the editor pass will.

The connection check (`newsroom_agents.connection.check_connection`, ADR 0037) runs one fixed task (`prompts/connection-check/`, answer `{"ok": true}`) on a model for the desk's Settings page. No data, nothing stored.

Corroboration (`newsroom_agents.corroborate`, ADR 0030) looks for a second outlet before a one-outlet story is written: recent stored articles from the beat's other known outlets first, then one web search limited to their sites. Plain code; it reads only the beat's own outlets and never changes a stored item's kind or trust.

The article reader (`newsroom_agents.articles`, ADR 0025) fetches the page behind a feed item for the scout: only on the feed's own site, only public addresses, with size and time limits. It is read-only: it returns untrusted text and never gets any write or publish ability.

The beat probe's model tasks (`newsroom_agents.probe.Prober`, ADR 0035): `draft` a profile from the owner's name and description, `ask` one short question with quick replies, and `update` the profile from an answer or a playback edit. The owner's words and the profile are untrusted data, and the answers are applied in code: a source is confirmed, and can be high trust, only when the owner's answer names its handle or URL literally; whatever the owner didn't type is `unverified`; the slug and confirmed slots never change except by the owner's own edit. For example stories (ADR 0036): `classify` labels candidates want / skip / unsure, `hypothetical` writes labelled hypothetical ones, and `react` reads an owner's reaction into slot proposals and a possible contradiction; `apply_reaction` applies them as `inferred` to the slots a reaction may change only, dropping any that copy the example's words, and `react_to_source` holds the trust rules (a reaction only lowers trust). Example stories are untrusted data.

The live X source (`newsroom_agents.x_api.XApiSource`, ADR 0011) searches the watchlist within the beat's daily read budget, and `newsroom_agents.budget.BudgetedModel` enforces the daily model-spend limit.

The schema describer (`newsroom_agents.describe.SchemaDescriber`, ADR 0070) drafts a connection's data dictionary from what the usage policy leaves usable and its samples, as untrusted data; code drops anything it wasn't shown and any field that quotes a sampled value, and everything it returns is inferred.

The database checker (`newsroom_agents.db_check.DatabaseChecker`, ADR 0071) checks a claim against the owner's database (routed by a number, a date or a name and one word shared with the tables, or two shared words otherwise): it writes one SELECT from a few usable tables (shown as data), which the caller runs through the beat's checker and runner, and judges the answer with the claim judge; anything short of support or contradiction is not enough info. It keeps the answer as the judge read it (`DbCheck.shown`), which the reviser is given (`Brief.read`, `AnswerRead`) to correct a claim the database contradicts. `find` answers a question the same way, with no judge, for research.

The research gaps (`newsroom_agents.gaps`, ADR 0071): what an outline's points still need (`Point.needs`), asked of the database through a caller's `find`, at most 4; what answers is material the outline is redone with, the rest stays open. Must not: ask anything but what the outline named, or treat an answer as a verdict.
