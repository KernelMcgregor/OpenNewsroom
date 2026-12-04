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
- The knowledge base isn't searched yet: it comes with memory recall, in v0.2. *Amended (#288, ADR 0077):* memory is now searched first; see below.
- The UI's "research this topic" box (v0.2) can call `research` and `write` directly.

## Amendment: memory first (#288, ADR 0077)
`docs/memory.md` Part 2, Who gets what: "Assign: the pitch searches memory first and shows 'what we already have', which counts toward sourcing strength and saves X budget." The last part is open: see the X search below (#290).
- **What we already have:** before X and the web, Recall is asked for the topic: this beat's own evidence, kept before the assignment, at most six items. Only what's really about it: an entity the topic names (through the beat's aliases), or three of its words (all of a shorter topic's). Never a web search result or a low-trust post, as this beat rates them. Keyword and entity search only; assignments don't wait on an embedding provider.
- **The pitch** sees those items labelled "from our memory" with their date, and weighs them in its sourcing strength. An item X or the web returns again counts as found today. The assignment keeps the ids (`remembered`), and `assign show` lists them, and which angles use them.
- **On pick:** an angle's memory items go to the pipeline as background (`Pipeline.process(..., remembered=)`, `Brief.remembered`): material for the notes, outline and writer, checked by the verifier, but never the candidate's evidence. So they never count for the sourcing rule (a lead stays a lead), never as a claim's source, never toward backing. An angle only memory supports is refused: research found nothing new to report it from.
- **The pitch prompt** gains one rule: items from our memory are background as old as their date; they add to the sourcing of news found now but are never news themselves, so with nothing new found there are no angles and the sourcing is weak. Without it the pitch rated a memory-only topic "strong". Two new pitch cases (`memory-and-news`, `memory-only`); the eval also fails any angle resting on memory alone. Pitch eval: 5/6 before (prompt f5cad8a48395, `memory-only` rated strong), 6/6 after (fd12e74b91d9), in `evals/results/pitch.jsonl`.
- **The X search still runs.** Memory is background, and the news needs today's sources; narrowing or skipping the search could miss posts memory doesn't hold. Whether memory should save X reads is the owner's call: #290.
