# 23. "Research this topic" assignments, from the CLI

Date: 2026-11-27

## Status
Accepted

## Context
The spec puts assignments in the v0.1 MVP: "From the UI the user types a topic. Agents search X, news and the knowledge base, then come back with a pitch (findings, possible angles, sourcing strength) before writing. The user picks an angle and the normal pipeline takes over." The web UI is v0.2, so the MVP needs the same flow from the CLI.

## Decision
- **`newsroom assign new <beat> "<topic>"` researches the topic:**
  - **X:** recent search for the topic, one page of at most 12 posts, inside the beat's daily read budget (`XApiSource.search`). With `--offline` or no token, it uses the pack's recorded posts that mention the topic's words.
  - **The web:** up to 8 results, inside the search budget, when `TAVILY_API_KEY` is set.

  A source that fails is noted on the pitch, and the rest carry on.

  Everything found is stored as untrusted evidence. Accounts on the watchlist keep their trust and anyone else is low trust; web search results are `search_result` leads (ADR 0015). Low-trust posts, like search results, never count toward the thin-material rule's independent sources, so posts from strangers alone stay a lead.
- **The pitch agent** (`newsroom_agents.pitch`, prompt `prompts/pitch/`, golden cases `evals/pitch/`) comes back with:
  - findings;
  - one to four angles (each with a story type);
  - sourcing strength (strong, moderate or weak) and the reason.

  Every finding and angle may cite only the evidence it was shown, and the schema enforces it. Nothing found means no model call and no angles.
- **Pitches are stored** in an `assignments` table (migration 0006). `newsroom assign list` and `show <id>` print them.
- **`newsroom assign pick <id> <n>` writes the chosen angle.** It becomes the desk's decision, because the person is the desk. The desk's own rules still apply: the action and type checks, and no evidence our stories already cite. Then the normal pipeline takes over: threads, the thin-material rule (a lead stays a lead, ADR 0021), the writer, the editor pass and the full verifier.
  - An assigned story always waits in the queue for a person; the publish gate is for sweeps.
  - It doesn't count against the daily cap.
  - `pick` takes the beat's lock, and model calls go through the beat's budget.
  - The pitch never offers a follow-up: threads decide that.

## Consequences
- An assignment's story is held to exactly the same checks as any other.
- The knowledge base isn't searched yet: it comes with memory recall, in v0.2.
- The UI's "research this topic" box (v0.2) can call `research` and `write` directly.
