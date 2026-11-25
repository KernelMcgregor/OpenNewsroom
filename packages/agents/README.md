# packages/agents

Scout, desk editor, researcher, writer, editor pass and verifier. Each agent takes typed input and returns typed output; prompts come from `prompts/`. Agents that read raw scraped content get no write or publish tools.

Must not: give an agent that reads raw scraped content any write or publish tool, or put scraped text anywhere but delimited data.

So far: the scout (`newsroom_agents.scout`). It reads the watchlist (a recorded-posts fixture until the live X client in slice 5) and RSS feeds, stores every item that names a beat entity in the evidence store, and groups items that share an entity into candidates. It is plain code with no model, and it never writes anywhere but the evidence store.

Model access (`newsroom_agents.models`, ADR 0007): every agent calls a `Model` with a `ModelTask`. Trusted instructions are kept apart from untrusted text, which only appears in `<untrusted_data>` blocks, and answers are checked against a JSON Schema. The backends are `ClaudeCodeModel` (the default, `claude -p` locked down), `LiteLLMModel` and `ScriptedModel` for tests.
