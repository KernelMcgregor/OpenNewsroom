# Open Newsroom: Project Overview & Spec

*Last updated Dec 3, 2026*

## Overview

An open-source, self-hosted newsroom that remembers what it has covered and fact-checks itself before it publishes. You pick a beat, and on a schedule its agents watch X, news and the web, check what they find against your own data, write stories, and save them as markdown that publishes to your site, X or anywhere else.

**The problem.** Building a researcher plus a writer agent takes an afternoon, and hundreds of repos already do it. What doesn't exist is a pipeline you can trust to publish unattended: one that never invents a quote, never states a stale record, and knows it already covered the story last week. Every public AI-news failure so far comes from that gap, not from bad prose.

**Goals**

- A GitHub project people star and fork, and a strong portfolio piece. Revenue is not a goal.

- A reusable framework, not a single site. Anyone can point it at a new beat with a config file.

- Quality over volume: a few correct, sourced, data-backed stories a day, not 50 rewrites.

**Non-goals**

- An SEO content farm or WordPress autoblogger.

- A general-purpose deep-research agent (we reuse existing ones).

- Replacing human reporters on original interviews.

**Topic-agnostic by design.** Nothing in the core is tied to one subject. Any beat where news breaks fast and facts can be checked fits: a sports league, a city council, a company or industry, a political beat, a niche hobby. The repo ships two or three example beat packs in different domains to prove it. This spec's running example is a fictional city-hall desk: votes and budgets are checkable data, news breaks on X, and stories run in threads from proposal to vote to fallout.

**Product surface.** Backend and frontend together. The UI is an editor-in-chief's desk: a morning story list to approve, an approval queue, a "research this topic" box for assignments, sections (desks) with their own quotas and editorial lines, and package pages that group a lead story with its sidebars. Left alone, the newsroom runs on a schedule up to a daily story target and either auto-publishes or queues for approval.

**Working pitch:** "A newsroom that remembers and fact-checks itself."

## Landscape and positioning

Every piece of this exists somewhere, but no open-source project combines scheduled beat coverage, grounding in your own data, newsroom memory, claim checking and multi-channel publishing.

| Category                | Examples                                                                                                                                                                             | What they do                                      | What's missing                                            |
|-------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|---------------------------------------------------|-----------------------------------------------------------|
| Deep-research engines   | [STORM](https://github.com/stanford-oval/storm) (~24k stars, MIT), [GPT Researcher](https://github.com/assafelovic/gpt-researcher) (~28k stars, Apache-2.0)                          | One query in, one cited report out                | No schedule, no memory, no publishing. We reuse them.     |
| AI news digests         | [auto-news](https://github.com/finaldie/auto-news), Horizon, [ShonP/newsroom](https://github.com/ShonP/newsroom), OpenClaw newsroom, [ARA](https://github.com/guzus/ai-research-arm) | Scan feeds, dedupe, score, summarize              | Curation, not original stories. Almost all cover AI/tech. |
| Tutorial demos          | Hundreds of CrewAI/LangGraph researcher + writer repos                                                                                                                               | Single-shot article from a query                  | Toys: no verification, state or ops.                      |
| No-code templates       | n8n news-to-WordPress templates (some sold for \$19 to \$25)                                                                                                                         | Fetch news every few hours, rewrite, auto-post    | The content-farm path that Google penalizes.              |
| Paid autobloggers       | WordPress AI autoblogging SaaS, Pressmaster.ai (~\$74/month)                                                                                                                         | Volume + SEO articles                             | Sell quantity. Closed, hosted, no trust layer.            |
| Enterprise vendors      | United Robots, Narrativa                                                                                                                                                             | Data-to-text sports and local news for publishers | Structured data only, closed, enterprise contracts.       |
| Autonomous publications | [Dr. Headline](https://headlinesquare.github.io/)                                                                                                                                    | Daily political briefings, no human editors       | 1 to 2 errors per article, mostly stale titles.           |
| Research                | Data2Story (Inspector agent), AI-Press                                                                                                                                               | Virtual newsroom papers                           | Not packaged as usable tools.                             |

**Where this fits:** the open-source, self-hosted, quality-first option. Paid tools compete on volume. Enterprise vendors are closed. Open-source projects stop at curation. The defining features are the ones nobody ships: a story ledger with memory, a claim and quote checker, and beat packs grounded in structured data.

**Lessons we're taking from others**

- Duplicate stories with slightly different headlines are the \#1 practical pain (OpenClaw newsroom).

- Stale facts, not bad writing, cause most errors (Dr. Headline). Fix: check entity facts against live data.

- Fabricated quotes end credibility (Ars Technica retraction, Feb 2026). Fix: quotes must match a stored source word for word.

- Write editorial preferences down or they drift (OpenClaw newsroom). Fix: the beat pack holds the style guide and the approval log.

**What paid tools offer that we should match**

| Feature                                    | Who has it                         | Our version                                                | Phase |
|--------------------------------------------|------------------------------------|------------------------------------------------------------|-------|
| Direct CMS publishing with scheduling gaps | Autoblogging.ai, Koala, Junia      | Publisher plug-ins + `schedule_gap`                        | v0.2  |
| Signed webhooks with retries               | Volteruno and others               | HMAC-signed `webhook` publisher                            | v0.1  |
| Automatic images                           | Koala, Autoblogging.ai             | Licensed sources + vision check                            | v0.2  |
| YouTube and social embeds                  | Autoblogging.ai                    | oEmbed from verified evidence                              | v0.1  |
| Internal linking across a site             | Koala                              | Entity-based auto-linking                                  | v1.0  |
| Analytics feeding back into topic choice   | Koala (Search Console + Analytics) | Reader stats inform the morning story list                 | v1.0  |
| MCP server for AI assistants               | Koala (beta), Getty                | Newsroom MCP: assign stories, read the queue, query memory | v1.0  |

**What none of them do:** breaking-news coverage, verification against the user's data, newsroom memory, packages, corrections or per-section editorial lines. They all sell SEO volume; we sell trustworthy, timely coverage.

## Core principles

Every design decision below follows from these six rules.

1.  **Trust over volume.** A missed story costs little. A wrong one costs the site its credibility. Default caps keep output to a handful of stories per beat per day.

2.  **Tweets are leads, not facts.** A post on X triggers research. Nothing is published until a second independent source or the user's own data backs it up. A story with one source is written short (breaking news as a brief), and only if that source is high trust or the beat's data covers the story's own subject; otherwise it stays a lead (ADR 0021). A beat can opt in to `single_source_briefs`: then one medium-trust outlet also makes a short story (breaking news becomes a brief), which always waits for a person (ADR 0026).

3.  **Your data is the source of truth.** Records, stats, rankings and titles come from the user's structured database, never from the model's memory or a scraped page.

4.  **Every claim has a receipt.** Each factual sentence links to the source or data row that supports it, and every quote matches a stored source word for word.

5.  **Remember everything.** The newsroom knows what it has published, who it was about and what it found, so it writes follow-ups instead of duplicates.

6.  **Human in the loop by default, removable by choice.** New installs send stories to an approval queue. Users can turn on auto-publish per beat once they trust it. Stories carry no AI disclaimer or label: the newsroom publishes them as the owner's own (owner decision, ADR 0038).

## Architecture

Each candidate story moves through seven stages as its own state machine. The scheduler runs a full sweep every few hours, plus a 15-minute fast lane on the watchlist. Sweeps run one at a time per beat. X is read from where the last full read started (a minute's overlap aside), and candidates come from the beat's inbox of evidence the desk hasn't decided on, so a candidate reaches the desk once however often its posts are read (ADR 0012).

![Story pipeline: 7 stages, 2 shared stores](images/architecture.png)

Agents run top to bottom, one story at a time. Memory and your own data sit beside them. The verifier is the only route to publishing, and fixable failures go back to the writer.

**Model split.** Scout and desk editor use a small, cheap model (triage, scoring, dedupe). Writer and verifier use a strong model. The verifier should be a separate call with no access to the writer's reasoning, so it isn't grading its own work.

**Story statuses:** `candidate → planned → researched → drafted → verified → queued → approved → published`, with `rejected` and `merged` (folded into an existing thread) as exits. Every transition is logged, so a run can be replayed and debugged. The event log also records the verifier's sub-steps between `drafted` and `verified`: `fixable` (sent back) and `revised` (ADR 0009); and between `researched` and `drafted`, `noted` when its research notes are written (or `notes_skipped`) and `outlined` for its outline (or `outline_skipped`); they're kept, in their own table beside the story and never in the story file, once the story is saved, and a failed save is logged as `research_not_saved` without costing the story (ADRs 0041, 0042). The story page shows them in a Research panel, and `newsroom queue show` prints them (ADR 0043). A beat with auto-write off stops after them: the story is saved as `ready_to_write` (logged `ready_to_write`) with its sources and no copy, and counts toward the day's cap; Write article (`newsroom queue write`) picks it up from the stored plan and outline, or a person's edit of the outline, logs `writing`, and runs on to `queued` as usual, under the beat's approval setting. A failed write logs `write_failed` and the story keeps waiting (ADR 0044). On the desk, waiting stories lead Needs you (breaking news first), and the story page offers Write article, with the outline editable first; it writes in the background and the page follows it to the queue (ADR 0045). At research depth Deep, the perspective step runs on every story before corroboration and logs `perspectives` (or `perspectives_failed`) on the candidate; its searches go to corroboration, and its questions to the research notes, which say which the sources answer and keep them with the story, and to the outline (ADRs 0060, 0061). The Research panel and `newsroom queue show` list them, each answered or open (ADR 0062). The pipeline stops at `queued`. A person approves, unless the beat turns the publish gate on and the story passed every check with no doubt (ADR 0022); a breaking story waits even then, unless the owner lets it follow the gate (ADR 0064).

## Beat packs

A beat teaches the newsroom one topic. The core stays topic-agnostic, so a contributor can add F1, crypto or local politics without touching the engine. Each beat is a row in the newsroom's database (ADR 0034), made with "Add a beat" (the beat probe, `docs/beat-probe.md`) or imported from a beat pack: a folder in the shape below. Packs are how beats are shared, and the main way the project grows on GitHub: people share packs, exported from one newsroom and imported into another.

Every setting chosen in "Add a beat" can be seen and changed later, on the beat's settings (ADR 0067; `docs/memory.md`, Settings pages): the same mapping the probe writes a beat with, the same checks before anything is saved, and nothing else in the beat touched. So can the rest of the beat: its name and description, `news.md`, its sources, entities and budgets. A source's trust set there is stored as set: the owner's own word, unlike the probe, which caps trust at medium unless the owner vouched for the source in an answer (ADR 0052). A change made on settings read before someone else's save is refused, not merged. A running sweep picks changes up when it next starts.

A pack contains:

| File            | Purpose                                                      |
|-----------------|--------------------------------------------------------------|
| `beat.yaml`     | Schedule, caps, publish targets, approval mode               |
| `sources.yaml`  | X watchlist, RSS feeds, sites, search seed terms; `x_fixture` (recorded posts), used for `--offline` runs and when no `X_BEARER_TOKEN` is set |
| `entities.yaml` | Canonical people/teams/events with aliases and X handles     |
| `data/`        | The user's structured data for the built-in read-only fact source (e.g. one CSV per table) |
| `style.md`      | House style, story types, banned phrasings                   |
| `story_types/`  | Templates: breaking, follow-up, preview, recap, stat feature |
| `news.md`       | Optional: what counts as news on this beat (opinion, feuds, trash talk...), for the desk editor (ADR 0026) |
| `voice.json`    | Optional: a custom voice's fingerprint, measured in code from its writing samples: rates and counts, never their text (ADR 0054) |

Example `beat.yaml` for the city-hall example pack:

``` yaml
beat: city-hall
schedule: "0 */3 * * *"        # every 3 hours
fast_lane: true                 # watchlist polled between full sweeps
# fast_lane_minutes: 15         # optional: how often, 5, 15 (default) or 30 (ADR 0065)
# timezone: America/Chicago     # optional: the schedule and quiet hours are read here; UTC by default
# quiet_hours: {start: "23:00", end: "06:00"}   # optional: no sweeps; one due inside waits for the end
max_stories_per_day: 6         # today's (UTC) stories: waiting to be written, queued, approved, published; blocked ones count
writing:
  auto_write: true              # false: stop after the research and outline, as ready_to_write, until Write article (ADR 0044)
research:
  depth: standard               # quick: corroboration reads stored articles only | standard: one search on the angle | deep: the perspective step's searches too (ADR 0060)
  perspectives: full_picture    # full_picture | lean_to_line | mostly_our_side: the sides the perspective step looks from
thread_kinds: [event]           # entity kinds that anchor story threads (ADR 0013)
approval: queue                 # the publish gate (required): queue = off | auto or auto_after_checks = on (ADR 0022)
breaking:
  approval: queue               # queue: a breaking story always waits for a person, gate or not | follow_beat: it follows approval (ADR 0064)
single_source_briefs: false     # true: one medium-trust outlet makes a short story that waits for a person (ADR 0026)
sources: sources.yaml
entities: entities.yaml
data_connector:                 # built-in, read-only (ADR 0005)
  kind: csv
  dir: data                     # one <table>.csv per table, each with an id column
  tables: {event: votes}        # table per entity kind; unlisted kinds use their own name
  events: events                # dated table (id, date, ...) for recent_events
style: style.md
budget:
  x_reads_per_day: 1500         # ~$7.50/day at $0.005 per read
  llm_usd_per_day: 5
  searches_per_day: 20          # web searches; full sweeps run each search seed (ADR 0014)
publish:
  - site_markdown
  - x_thread
```

Example `entities.yaml` entry:

``` yaml
- id: person/maria-alvarez      # fictional example
  name: Maria Alvarez
  aliases: ["Mayor Alvarez", "the mayor"]
  x_handles: ["@MayorAlvarez"]
  data_key: 1234                # row id in the user's records database
```

The fact connector exposes a small interface the verifier calls: `get_entity(id)`, `get_fact(entity, field)`, `search(query)` and `recent_events(since)`. It is read-only by contract. Beat packs configure a built-in fact source rather than shipping code, so installing a shared pack never runs someone else's Python (ADR 0005).

## Your knowledge base

Grounding data is whatever the user already has, not just tables. A beat pack can attach any mix of **fact sources** (tables, APIs) and **document sources** (past articles, notes, PDFs, transcripts in a folder, blob storage or a CMS). Documents need an index with embeddings, but embeddings alone aren't enough to verify against.

The detailed design, with research memory, recall, database connections with editable column meanings, checking claims against them and the build order, is in `docs/memory.md`.

A database connection is read-only three ways (ADR 0068): a read-only database user, a read-only connection and transaction, and a SQL checker that lets through only one SELECT, checked on its whole parsed tree (a write can hide inside a SELECT), with an allow-list of functions and a row limit. Its structure is read from the database's own catalog, never a value, and fingerprinted, so a schema change is noticed rather than trusted (ADR 0069): it's read again before every sweep and at the gate, each change is kept until the owner reviews it, and until then a claim on what it touched goes to a person (ADR 0072). A story's claims whose words tie them to the beat's attached databases are checked against them: one SELECT per claim (tried once more on an error), written by the model from a few usable tables, whose values must come straight from the tables, judged by the claim judge; not enough info never counts in the claim's favour, and a contradiction goes to a person (ADR 0071). The databases are research as well as a check: what an outline's points still need is asked of them before the story is written, and an answer is material the writer may cite, judged and read again at the gate like any other. A need they don't answer is asked of memory: evidence the beat kept before, really about it and never a lead, joins the material labelled "from our memory" with its date (ADR 0077). Each check and each answer is shown with its SQL and rows on the story's page and in `queue show`.

**Two connector kinds**

| Kind            | Examples                                                                              | Interface                                                    | Answers                                     |
|-----------------|---------------------------------------------------------------------------------------|--------------------------------------------------------------|---------------------------------------------|
| Fact source     | SQL database, stats API, CSV                                                          | `get_entity`, `get_fact(entity, field)`, `search`            | "What is X's record right now?"             |
| Document source | Local folder, S3/GCS/Azure blob, Postgres articles table, WordPress/Ghost API, Notion | `list_changed(since)`, `fetch(id)` returning text + metadata | "What have we or our sources said about X?" |

**Ingestion pipeline (document sources)**

1.  **Sync.** Poll `list_changed(since)` on a schedule. Hash each document and re-index only what changed.

2.  **Parse.** Convert HTML, markdown, PDF and DOCX to clean text. Keep the title, date, author, URL and section headings.

3.  **Chunk.** Split by section and paragraph (about 200 to 500 words), so every chunk carries its parent document's metadata and date.

4.  **Tag entities.** Run entity resolution with `entities.yaml` aliases, so each chunk lists the people, organizations and events it mentions.

5.  **Index three ways.** Full-text (BM25) for names and exact phrases, embeddings for meaning, and the entity tags for exact filtering. All three go in the same database as newsroom memory.

6.  **Extract facts (optional, v0.2).** An LLM pulls dated factual statements from documents into a `doc_facts` table with provenance, so frequent claims can be checked by key lookup instead of search.

**Retrieval for grounding.** Filter by entity and date first. Then run BM25 and vector search in parallel, merge the results, and rerank. The researcher and writer get the top passages with citations. Vector-only search misses exact names and numbers, and full-text-only misses paraphrases, so both are required.

**Trust and freshness order.** When sources disagree: current fact source \> the user's own documents (newest first) \> high-trust external sources \> everything else. A past article is true *as of its date*, so claims about the present (titles, rankings, status) always prefer the fact source or the newest document.

## Sourcing

Sourcing uses two layers: a cheap curated watchlist catches most breaking news, and agentic search expands only when something spikes. This keeps X costs bounded, which matters because X's API is now pay-per-use (about \$0.005 per post read, so a 100-post search costs about \$0.50).

**Layer 1: watchlist (fast lane, every `fast_lane_minutes`, 15 by default; ADR 0065)**

- X timelines of known reporters, official accounts, and the people and organizations the beat covers, from `sources.yaml`.

- RSS feeds of established outlets and official sites. For a new item that names the beat's entities, the scout reads the full article on the feed's own site, since the feed holds only a headline and a teaser (ADR 0025). A pack can turn this off per feed with `full_text: false`.

- The user's own data connector: new events, results and ranking changes are story triggers too.

**Layer 2: agentic expansion (on a spike or on schedule)**

So far, full sweeps run the pack's `search_seeds` through web search as low-trust leads (ADR 0014); the steps below are the plan.

1.  **Detect.** Group incoming items into candidate events by entity and keyword ("resigns" + a person's name). Items group by who they are about, the entities in their headline and lede, and two items join when they share two of those, or one of them has only that one subject (ADR 0028). A spike in mentions, or one post from a high-trust account, opens a candidate.

2.  **Plan.** Borrowing STORM's question-asking step, the planner writes the questions a reporter would ask: who is affected, is it confirmed, what changes, what's the history?

3.  **Search.** So far, corroboration (ADR 0030): a story with one outlet first looks for the same news among the last few days' articles from the beat's other outlets, then, with web search, in one search limited to those outlets' sites. Questions become targeted queries: X recent search built from entity aliases, handles and opponents, plus web search (Tavily or similar) and the GPT Researcher deep-research tool for background.

4.  **Score.** Each source gets a trust score from account history, whether trusted accounts confirm it, and how fast it is spreading (from the rumor-detection literature).

**Cost controls**

- Daily read budgets per beat, enforced before every X call, and a daily web search budget (ADR 0014).

- Dedupe before enrichment, so a story already in the ledger never triggers a second search.

- Cache fetched pages and posts by URL in the evidence store.

- Pluggable X provider: official API by default, third-party read APIs as an option.

**Open research gap:** published work on agents and X is mostly about simulated feeds. Almost nothing covers an agent deciding what to search on X while reporting. Writing up our query-planning approach, with an eval, is a chance for a blog post or short paper.

## Newsroom memory

Newsroom memory is the headline feature. Every published story and the research behind it are stored and indexed, so the next related story starts from what we already know. This gives three wins: automatic "as we reported last week" links, less repeat research, and no contradicting ourselves.

The detailed design, with research memory, recall, database connections with editable column meanings, checking claims against them and the build order, is in `docs/memory.md`.

**What gets stored (one SQLite or Postgres database)**

| Store          | Holds                                                                        | Used for                                               |
|----------------|------------------------------------------------------------------------------|--------------------------------------------------------|
| Stories        | Every published and rejected story, with its markdown, status and channels   | Dedupe, follow-ups, archive                            |
| Story threads  | Ongoing storylines ("the transit budget"), each linking its stories in order | Continuity: proposal, hearing, vote, fallout           |
| Entity index   | Which entities each story and source mentions                                | Exact lookup: "everything we have on Maria Alvarez"    |
| Evidence store | Every fetched page and post: URL, timestamp, raw text; each beat's own trust in it (ADR 0073) | Quote checks, citations, no refetching                 |
| Claim ledger   | Each checked claim, its verdict and supporting evidence or data row          | Verification and consistency                           |
| Memory items   | Each kept story, note, outline, question, evidence item and fact with its labels (as of, source, trust, sourcing, kind, beat), keyword-indexed by FTS5 or Postgres full-text (ADR 0075); past coverage imported from a feed or folder (`newsroom memory import`), labelled imported, only ever informing (ADR 0078) | Recall by keyword, entity, beat and date |
| Open questions | What a story's research left open (a perspective question its sources didn't answer, an outline need nothing answered), kept on the entities it's about (ADR 0079) | Leads when new evidence answers one |
| Leads          | New evidence that says other than what we published as current (a date moved, a score changed), found in code; or that answers a question a story left open (ADR 0079) | Follow-ups in Needs you, used or dismissed by a person; and the desk's context, as data, never a source |
| Embeddings     | Optional (an embedding model through LiteLLM): vectors for what was used (stories, research, cited evidence in chunks), each with its model and size, in sqlite-vec or pgvector (ADR 0076) | Fuzzy recall of related but differently worded stories |

**Retrieval is hybrid, not vector-only.** When a new candidate arrives:

1.  Resolve its entities through `entities.yaml` aliases, so "the mayor" and "Maria Alvarez" are the same key.

2.  Pull stories and threads that share those entities from the past N days (exact match).

3.  Add related stories that name different people: this beat's stories Recall finds for the candidate's own words, by keyword and, with an embedding model, by meaning. The desk sees them as related, as context for news we already ran under other names; they're never followed and never anchor a thread (ADR 0077).

4.  Rank by recency and overlap, then give the planner a short brief: what we published, open questions, and claims already verified.

**Two kinds of memory, kept separate.** News memory records what happened and what we said. The user's fact sources record what is true right now. When they disagree (a record has changed since our last story), current data wins, and the writer says so.

**Dedupe rule:** a candidate that matches an existing thread becomes a follow-up or an update to that thread, never a new standalone story. Threads are assigned in code, not by a model: the beat's `thread_kinds` (default `event`) name the entities that anchor a storyline, a candidate naming one belongs to its thread, and once that thread has a story (one the verifier didn't block, and nobody rejected) anything new on it follows that story: the thread's latest, or an older one on the same thread if the desk named it. News on a thread is typed `follow_up`; a preview, recap or stat feature keeps its type. The desk can still skip it. Thread ids are `thread/<kind>-<slug>` (ADR 0013).

## Verification

The verifier runs between draft and publish and can block a story. It checks every claim and quote against stored evidence and the user's data. A story publishes only if every check passes, or if a human approves the flagged items.

**Stories a person writes (ADR 0046).** Everything here is for machine-written copy. A story a person writes themselves, from a story waiting to be written ("I'll write it"), is theirs: it skips the verifier, and it publishes only when a person approves it, never through the publish gate. Its quotes are still matched against stored evidence, and any that don't match are shown to the person as warnings, not blocks; the person decides. Its facts about the present (titles, numbers, statuses) are the person's too: nothing re-reads them against the data. Its claims are extracted (no judge) and kept in the claim ledger as `needs_review`, with no sources, and a later story's consistency check ignores them, so the newsroom never treats them as checked. The story records `author: human`, internally only: like every story it carries no label (ADR 0038). Agents never write or edit a person's story. On the desk, I'll write it opens an editor with the outline, notes and checked quotes beside it, and checks quotes as the person writes (ADR 0047).

**Checks, in order**

1.  **Claim extraction.** Split the draft into atomic factual claims ("the plan cleared committee 7-2", "the vote was moved to March 12"). Only what no source could confirm or deny is opinion and goes unchecked: a value judgment, a prediction or advice ("riders deserve better", "he'll win"). A hedge never excuses a fact ("I think the vote was 7-2" is checked), a fact inside an opinion is checked, and a view attributed to someone is checked as their having said it (ADR 0050).

2.  **Data claims.** Claims about numbers, votes, dates, titles or rankings are checked against the fact connector (or extracted doc facts). Any mismatch fails, and the fix comes from the data, not the model.

3.  **News claims.** Each must cite evidence in the evidence store. Breaking claims need two independent sources, or one high-trust source (an official account) labelled as "reported by". Web search results are leads and never count as a source (ADR 0015).

4.  **Quotes.** Any text in quotation marks must match a stored post, article or knowledge-base document exactly (never a web search snippet, ADR 0015), apart from whitespace, typographic quote marks and a trailing comma or full stop inside the closing mark. Paraphrases cannot appear in quotation marks, and a quotation mark that isn't part of a checked quote fails (ADR 0008). This rule alone prevents the Ars Technica-style failure.

5.  **Consistency.** New claims are compared with the claim ledger. A contradiction with something we published triggers a correction note or a block. So far, a contradiction with an approved or published story is flagged for the approver with the exact words, as a possible update or correction (ADR 0018). A claim a newer fact on the same entity and attribute has replaced, or one we retracted, is history, never something a new story must agree with: each claim of a story that goes out is kept in a dated facts ledger, and only current ones are compared (ADR 0074). Related claims we published, found through memory even when they name other entities, are compared too (ADR 0077).

6.  **Freshness.** Titles and statuses ("mayor", "committee chair", "ranked \#3") are re-read from data at publish time, not draft time.

7.  **The copy guard.** No run of six words from the voice's example articles (`style.md`'s `## Example articles`) may appear in the copy or its claims, compared casefolded with punctuation, markdown and invisible marks ignored, part by part (headline, dek, body, each claim). A run that what a claim cites also has (evidence above low trust, or a data row) is the source's, and allowed. A copied stretch is named and sent back to the writer like any fixable problem; one that survives the revisions blocks the story (ADR 0055). It runs when the story is written, not again at approval.

**Claim routing.** Each claim is first typed, then sent to the cheapest check that can settle it:

| Claim type              | Example                             | Checked against                 | Method                                                                                                           |
|-------------------------|-------------------------------------|---------------------------------|------------------------------------------------------------------------------------------------------------------|
| Attribute or number     | "The plan cleared committee 7-2"    | Fact source                     | Key lookup, exact compare                                                                                        |
| Quote                   | "We're not done yet," Alvarez said  | Evidence store + knowledge base | Exact substring match, no embeddings                                                                             |
| Narrative or historical | "Alvarez was first elected in 2022" | Knowledge base + evidence store | Hybrid retrieval, then an LLM judge labels each passage *supports*, *contradicts* or *silent* and cites the span |
| Breaking news           | "The vote moved to March 12"        | External evidence               | Two independent sources, or one official source attributed                                                       |

A claim passes only with at least one *supports* passage and no newer *contradicts* passage. The judge sees only the claim and the retrieved passages, never the draft, so it can't be steered by the writer's framing. So far the judge checks each listed claim against the passages it cites, with an exact span for every label (ADR 0016), and every statement the copy makes, quotes' speakers included, against the story's own sources (ADR 0017). The judge also gets the beat's own list of names for the entities involved (pack configuration, not evidence), so a passage that calls someone by a nickname, or quotes them after naming them, can support a claim about them (ADR 0029).

**Outcomes:** `pass` publishes or queues by beat setting. `fixable` sends it back to the writer with the failed claims (max 2 retries). `block` goes to the human queue with a reason.

**Prompt-injection handling.** Scraped posts and pages are untrusted input. They are passed to models as quoted data inside clear delimiters, never as instructions. Tools available to agents that read raw content are limited (no publish or write tools). Sanitize and length-limit fetched text, as GPT Researcher's recent "sanitize untrusted content" fixes do.

**Transparency on the page.** Each story's frontmatter carries its claim list and sources, so a site can show a "How we verified this" box.

## Writing quality

Good articles come from a writing system, not one clever prompt: structured inputs, a house style with examples, separate draft and edit passes, and evals that catch regressions.

**1. Structured brief, not a topic.** The writer never gets just "write about X". It gets a brief: story type, chosen angle, the editorial line, the verified facts packet with source IDs, prior coverage from memory, target length and the audience.

**2. Story-type templates.** Each type (breaking, follow-up, preview, recap, stat feature, opinion) has its own structure: for breaking news, an inverted pyramid with the key fact in the first sentence; for previews, matchup stakes and data. Templates live in the beat pack (`story_types/<type>.md`, built, ADR 0024). Opinion isn't a story type yet.

**3. Style guide with real examples.** `style.md` holds rules plus 3 to 5 example articles the user admires. Examples teach voice far better than adjectives. Voice presets are ready-made `style.md`s to start from, each with its voice fields, rules and three made-up example paragraphs (`prompts/voices/`; `newsroom voices list`, `GET /api/voices`). A voice judge, separate from the writing judge, scores how closely copy reads in a voice. Wire and Columnist meet its target and ship; Analyst, Casual blog and Fan wait as drafts (ADR 0051). A banned list covers AI tells: "not just X but Y", "in a world where", "delve", stacked adjectives, rhetorical questions, summary endings.

**4. Draft, then edit, as separate calls.**

1.  Outline: a lede and structure planned from the brief and its research notes, each point citing its sources. Its own step, kept with the story, and the writer drafts from it (ADR 0042); if it fails, the writer outlines in its own answer, as first built (ADR 0024).

2.  Draft: full article in markdown, every fact tagged with its source ID.

3.  Editor pass: a separate model call reviews, never rewrites. It quotes each problem sentence and labels it (slop phrase, weak lede, buried news, repetition, unsupported claim, off-line with the editorial line). Built (ADR 0021).

4.  Revise: the writer fixes only the flagged sentences.

5.  Humanize: only when the AI-tells detector (code, ADR 0048) flags the draft beyond a light pass, a line edit takes the tells out in the beat's voice. Its rewrite is used only if every quote is unchanged, no quote is added, its claims cite only what the draft cited and its length stays close; otherwise the draft goes on as it was. The beat can turn it off (`writing.humanize`), and a person's own story never goes through it (ADR 0049).

6.  Verifier: the factual checks above, on whatever comes out.

**5. Skills, prompts and functions: which is which.** Prompts and templates set voice and structure, and are versioned in `prompts/`. Functions (tools) give the writer facts, never memory: `get_fact`, `search_memory`, `get_quote(evidence_id)`. Skills package a whole procedure (for example, "write a vote preview") with its template, examples and checklist, so a beat pack can ship its own writing skills.

**6. Evals.** A golden set of briefs with expected properties is run on every prompt change: lede contains the news, no banned phrases, all facts tagged, length within range, plus an LLM-judge score for readability and line adherence. Track scores over time; a prompt change that lowers them does not merge.

**7. Learning from edits.** Every human edit in the approval queue is diffed against the draft. Recurring fixes become new style rules or examples, reviewed by the user.

## Output format and publishers

The source of truth for every story is its row in the database (ADR 0033), in the shape of one markdown file with YAML frontmatter, which is also how a story is exported once it goes live. Publishers are small plug-ins that turn the story into a channel's format. Users add API keys only for the channels they want, and contributors can add a publisher without touching the core.

**Story file**, as exported (`stories/2026/11/24/transit-budget-vote-delayed.md`):

``` markdown
---
schema_version: 3
author: agent                  # agent | human (a person wrote it: not fact-checked, ADR 0046)
id: st_01JD8K...
beat: city-hall
type: follow_up                # breaking | follow_up | preview | recap | stat_feature
headline: "Council delays transit budget vote to March 12"
dek: "The plan cleared committee 7-2 last week, but..."
status: approved               # draft | queued | approved | published | rejected
created: "2026-11-24T14:05:00Z"  # sets the stories/YYYY/MM/DD/ folder
thread: thread/event-transit-budget-vote
entities: [person/maria-alvarez, org/city-council, event/transit-budget-vote]
related: [st_01JC2X..., st_01JB9Q...]
sources:
  - {id: ev_123, url: "https://x.com/...", kind: x_post, trust: high}
  - {id: ev_124, url: "https://...", kind: article, trust: medium}
claims:
  - {text: "The plan cleared committee 7-2", verdict: pass, via: [data:votes/5521]}  # pass | fail | needs_review
  - {text: "The vote moves to March 12", verdict: pass, via: [ev_123, ev_124]}
channels:
  x_thread: {status: pending}
review:                        # the verifier's report, for the person who approves (ADR 0009)
  outcome: pass                # pass | block (still failing after two revisions)
  problems: []
  needs_human: ["verifier v1 can't judge what claims without numbers mean (ADR 0008)"]
---

Story body in markdown...
```

The full contract is the JSON Schema in `packages/schema` (`story.schema.json`); the Python models are generated from it. `via` lists what supports a claim: fact-source rows (`data:<table>/<key>`), evidence ids, database answers (`q_<16 hex>`, with what ran listed under `queries`; ADR 0071), or any of them together. Optional fields: `dek`, `thread`, `related`, `channels` and `hero`. See ADR 0003.

**Publishers (plug-in interface: `render(story) -> payload`, `publish(payload) -> result`)**

| Publisher             | Output                                                                     | Priority |
|-----------------------|----------------------------------------------------------------------------|----------|
| `site_markdown`       | Writes the approved story as a markdown page into a site folder for static sites (Astro, Next, Hugo); built (ADR 0010) | MVP      |
| `webhook`             | POSTs HMAC-signed story JSON to any URL, with retries (built, ADR 0020)                      | MVP      |
| `x_thread`            | Hook post, up to 5 posts of the story's own words, a last post with the link (built, ADR 0019; no disclosure, ADR 0038)               | MVP      |
| `x_article`           | Long-form X post from the body                                             | v0.2     |
| `ghost` / `wordpress` | Draft or published post via their APIs                                     | v0.2     |
| `newsletter`          | Daily digest of approved stories (Buttondown or similar)                   | v1       |

**Approval queue.** A minimal web UI (or CLI, then a Telegram/Discord bot) lists queued stories with their claim checks highlighted. Approve, edit or reject. Every decision is logged and fed back into the beat's style guide.

**How paid tools publish, and how we match it.** Paid tools push straight to CMS APIs (a WordPress plugin or REST API, Ghost, Webflow, Shopify, Wix), as drafts or live, with a time gap between posts. For anything else they fire a signed webhook with retries. We do the same: the story row is the master copy, publisher plug-ins call each platform's API, and the `webhook` publisher sends HMAC-signed JSON with automatic retries, so any site can verify and receive stories. A `schedule_gap` setting spaces posts out.

## Media: embeds, images and video

Every story can carry embeds, inline images with captions and a hero image or video. Media goes through the same verification idea as text: the right subject, a clear licence and a credit.

**Embeds (v0.1).** The writer places a source URL (an X post, YouTube video, TikTok or Instagram post) on its own line. At publish time each publisher converts it via oEmbed into the platform's native embed, with a plain link as fallback if the post is deleted. Embedded posts must already be in the evidence store, so we never embed something we didn't verify.

**Image sourcing, in order of preference (v0.2)**

| Source                                               | Best for                                      | Licence and credit                                       |
|------------------------------------------------------|-----------------------------------------------|----------------------------------------------------------|
| User's own media library (folder or blob storage)    | Site photos, logos, staff shots               | User-owned                                               |
| Getty Images API or MCP server (user's own licence)  | Sports and news action photos, event coverage | Editorial licence; credit Getty and the photographer     |
| Wikimedia Commons / Openverse                        | Headshots, venues, historical photos          | CC licences; credit and licence link required            |
| Stills and thumbnails from embedded posts and videos | Breaking news                                 | Shown as an embed or linked to the original              |
| AI-generated illustrations (opt-in, off by default)  | Abstract or explainer art only                | Never real people or events; no AI label (ADR 0038)      |

Top search-engine results are never used directly; copyright and wrong-subject risk is too high.

**Vision check.** Before an image is placed, a vision model confirms the subject matches the story (the right person, the right event), checks it suits the context (not misleading, not graphic, no watermark), and writes alt text and a caption. The credit line comes from the licence metadata, not the model. Failed or uncertain matches fall back to the next source or to no image.

**Hero media.** Each story gets a hero: a verified image, or for video-led stories an embedded video. Frontmatter carries `hero: {type, url, caption, credit, licence}` so every publisher can render it.

**Auto-linking (v1.0).** Entity mentions link automatically to the site's own pages: a person's profile, an event page, or the package for an ongoing story. Built from the entity index, the first mention per article is linked.

## Tech stack and reused components

Build the orchestration, memory, verification and publishing layers. Reuse research. Keep everything runnable from a clone with `uv sync` and keys set on the desk's Settings page (saved in the home's private `settings.env`; a `.env` or exported variable still works and wins, ADR 0037): local runs use SQLite + sqlite-vec, so Docker and a database server are optional, not required (ADR 0002).

| Layer                     | Choice                                                                                     | Notes                                                                      |
|---------------------------|--------------------------------------------------------------------------------------------|----------------------------------------------------------------------------|
| Language                  | Python 3.12                                                                                | Matches GPT Researcher and STORM, so we can import them                    |
| Agent orchestration       | LangGraph, or a plain typed pipeline                                                       | A state machine per story makes retries and human steps explicit           |
| LLM access                | Claude Code CLI on the user's login (default), or LiteLLM with API keys (ADR 0007) | Small model for triage and scoring, strong model for writing and verifying |
| Deep research             | [GPT Researcher](https://github.com/assafelovic/gpt-researcher) as a library or MCP server | Background research for a candidate                                        |
| Outline/question planning | Ideas from [STORM](https://github.com/stanford-oval/storm) / Co-STORM                      | Perspective-guided questions feed X and web queries                        |
| Web search                | Tavily by default, pluggable                                                               | Same interface for Serper, Brave and others                                |
| X                         | Official API (pay-per-use), pluggable provider                                             | Hard daily budget                                                          |
| Storage                   | SQLite + sqlite-vec for local (default), Postgres + pgvector for hosted                    | One schema, two backends; both tested in CI. Docker optional (ADR 0002)    |
| Scheduler                 | In-process loop with a cron reader (ADR 0012); GitHub Actions cron option                  | ARA shows Actions-only setups are popular for zero-infra users             |
| Approval UI               | FastAPI desk API (`newsroom serve`, ADR 0031) + Next.js web app styled with Pane (`docs/ui-style-guide.md`), both started by `newsroom desk` (ADR 0032); Telegram bot later | Local-only first; accounts before anything is hosted |

**Licences**

| Project        | Licence                            | What it means for us                                                                                                                            |
|----------------|------------------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------|
| STORM          | MIT                                | Copy, modify, ship. Keep the copyright notice.                                                                                                  |
| GPT Researcher | Apache-2.0 (per repo LICENSE file) | Same freedoms. Keep the notice, mark changed files, include NOTICE if present. One optional AGPL dependency (markdown to PDF) must be left out. |

Prefer importing these as dependencies over vendoring their code; it avoids licence bookkeeping and keeps upstream fixes. Re-check each LICENSE file before copying any code. Recommended licence for this project: MIT or Apache-2.0.

## Editorial control and the always-on newsroom

The newsroom runs on its own by default, and the user steers it like an editor-in-chief: setting the output target, sections, editorial line and approval rules, and assigning stories on demand. On a beat with auto-write off, the user can also write a researched story themselves (ADR 0046; Verification, above).

**Always-on loop.** A cron sweep every 2 to 3 hours finds candidates, researches them and writes them, up to a daily target (for example 10 stories). Each finished story either auto-publishes or lands in the approval queue, per section setting.

**Morning story list.** Once a day the desk editors pitch the day's lineup: ranked candidates with the angle, sourcing strength and which package each belongs to. The user approves, cuts or reorders, and the scheduler works through the list, adding breaking stories as they arrive.

**Assignments ("research this topic").** From the UI the user types a topic. Agents search X, news and the knowledge base, then come back with a pitch (findings, possible angles, sourcing strength) before writing. The user picks an angle and the normal pipeline takes over. Built for the CLI (`newsroom assign`, ADR 0023). Memory is searched first: what the beat already has on the topic is shown to the pitch as what we already have, and a picked angle takes it as background, never as the story's own sources (ADR 0077). The beat's databases are asked about the topic too: an answer is data the pitch may lead with, read again before the story is written and at the gate (ADR 0071, ADR 0023).

**Sections (desks).** Each section (Sports, Politics, Local) is a desk with its own beat pack, sources, editor agent, daily quota, editorial line and approval mode. A package can be cross-listed in several sections.

**Packages: leads and sub-leads.** A package is a main story plus related sidebars (for an impeachment: the main story, the president's reaction, Congress's reaction, an expert's take). Structure is explicit, stored as a tree in the database, not inferred from embeddings:

- The desk editor proposes sidebars when planning a lead, using STORM-style perspectives (each perspective can become a sidebar).

- Embeddings and entity tags file new incoming items into the right existing package, or flag a new one.

- The site renders a package page; each article links to its siblings.

**Live and auto-updating stories.** A package marked *developing* keeps a live lead article. New verified facts are appended as timestamped updates, the summary at the top is rewritten, and big turns spawn a new sidebar. Each update goes through the verifier like a new story.

**Corrections workflow.** When new evidence contradicts a published claim (from the claim ledger), or a reader or the user flags an error, the system drafts a correction. It fixes the text, adds a dated correction note, and updates every story in the package that repeated the claim. Corrections are logged publicly per story.

**Editorial line (angle and voice).** Each publication or section sets its own line in plain language: political leaning, team allegiance ("Steelers-first coverage"), tone and audience. The project ships no default slant; the user decides.

- **Writer:** framing, emphasis, tone and headline follow the line.

- **Desk editor:** story selection and angles follow the line, which joins the desk's instructions after the beat's news judgment (ADR 0040).

- **Researcher:** prioritises sources and perspectives the line cares about, configurable from "mostly our side" to "full picture".

- **Verifier:** unchanged by the line. Every factual claim and quote is still checked, so a slanted story stays accurate.

- **Labels:** *Opinion* or *Analysis*, from the beat's voice (`Opinion:` under `## Voice` in `style.md`), on every story the beat publishes (ADR 0050).

## Roadmap

Ship a narrow MVP on one example beat first, then add memory and channels, then turn it into a framework other people can adopt. Each phase ends at a gate, not a date.

![Roadmap: 3 phases; the v0.1 gate shown, two weeks live, is retired (ADR 0039)](images/roadmap.png)

The v0.1 gate in the image, two weeks live, is retired (ADR 0039): v0.1 is done when its build is, and zero fabricated quotes is a guarantee the verifier and its tests hold, not a run to wait for. The later gates are proposals to tune once there's real output to measure.

**Where the editorial features land**

Status as of 2026-12-03:

| Feature | Phase | Status |
| --- | --- | --- |
| Daily story target, cron sweeps, approval queue | v0.1 MVP | Built; the target is each beat's daily cap (`max_stories_per_day`) |
| "Research this topic" assignments with a pitch step | v0.1 MVP | Built for the CLI (ADR 0023); not yet on the desk |
| Web UI: morning story list, queue, assignments | v0.2 | Mostly built, started early: the desk API (ADR 0031), `newsroom desk` (ADR 0032), Today with Needs you, the queue and the story page, Add a beat (the probe's web flow), Write (ADRs 0046, 0047), Published and Settings (ADR 0037), each beat's settings page (ADR 0067), and database connections with their pages (ADRs 0068 to 0070). Still to do: assignments and the agent activity trace on the desk |
| Packages (leads and sub-leads) | v0.2 | Not started |
| Editorial line per section (angle and voice) | v0.2 | Built per beat: the desk reads the line (ADR 0040), and voices set the writing (ADRs 0050 to 0059) |
| Beat settings (`docs/beat-settings.md`): research notes, outline, auto-write, humanize, voices, research depth, cadence, breaking approval, settings on "Add a beat" | v0.2 | Built, started early (ADRs 0040 to 0066), except two leftovers: an API to change a probe's settings so the playback can edit them, and the confirm question for an ambiguous editorial line. "Update the original" waits for live stories (v1.0) |
| Sections as desks with their own quotas | v0.2 | Not started as its own feature; each beat already has its own daily cap |
| Live auto-updating developing stories | v1.0 | Not started |
| Corrections workflow across packages | v1.0 | Not started |
| Newsroom memory and your own data (`docs/memory.md`) | v0.2 | Milestone 1 built, started early (ADRs 0067 to 0071): database connections, column meanings, and database facts in research and checking, shown with their queries. Milestone 2 (schema drift, dated claims, recall, embeddings, memory in every agent, import) is in progress (epic #178) |

## Risks and open questions

The biggest risk is being mistaken for another AI slop generator. The project's framing, defaults and README must lead with trust.

| Risk                                           | Impact                                      | Mitigation                                                                       |
|------------------------------------------------|---------------------------------------------|----------------------------------------------------------------------------------|
| Published error or fabricated quote            | Site credibility; bad press for the project | Verifier blocks, quote exact-match rule, approval queue on by default            |
| Seen as a content-farm tool                    | Fewer stars, community backlash             | Daily caps, the verifier, README positions it against volume                      |
| Google scaled-content penalties for users      | Traffic loss for sites using it             | Few, data-backed stories; follow-ups merge into threads                          |
| X API cost creep                               | Surprise bills                              | Hard daily budgets, watchlist-first design, pluggable provider                   |
| Audience hostility to AI content in some beats | Low engagement on the reference site        | Quality over volume; lead with data-backed stories readers can't get elsewhere   |
| Prompt injection via scraped posts             | Hijacked agent output                       | Untrusted-content isolation; no write tools for readers                          |
| Scope creep                                    | Never ships                                 | MVP is one beat, two publishers, the queue                                       |

**Open questions**

- How do we measure quality publicly? A small benchmark of claim accuracy and duplicate rate would make a strong README section.

- A real, public beat for a live demo, and a second reference beat in another domain (F1 or an AI-news beat) to prove the framework is topic-agnostic. Both need public data and an active X presence.

**Settled**

- **Name:** Open Newsroom, as in the README and the desk's nameplate (PR #67).
- **Languages:** Python for the engine, the API and the publishers; TypeScript only for the web desk (`apps/web`, `packages/ui`), as the Stack section of `CLAUDE.md` and `docs/monorepo.md` already set out.
- **First example pack:** `beats/examples/city-hall`, a fictional city-hall desk with its own data and fixtures, so it runs offline.

## Sources

- [STORM repository](https://github.com/stanford-oval/storm)

- [GPT Researcher repository](https://github.com/assafelovic/gpt-researcher)

- [auto-news](https://github.com/finaldie/auto-news) and [ShonP/newsroom](https://github.com/ShonP/newsroom)

- [OpenClaw newsroom pipeline write-up](https://coclaw.pages.dev/stories/openclaw-newsroom-pipeline)

- [ARA: ai-research-arm on Product Hunt](https://www.producthunt.com/posts/1187900)

- [Dr. Headline patch notice on recurring errors](https://headlinesquare.github.io/about/20250515_patch_notice)

- [n8n news-to-WordPress template](https://n8n.io/workflows/3888)

- [United Robots in sports reporting (journalism.co.uk)](https://www.journalism.co.uk/robot-journalists-revive-hyperlocal-communities-left-behind-by-declining-regional-media/)

- [X API pay-per-use pricing summary (Postproxy)](https://postproxy.dev/blog/x-api-pricing-2026)

- [Ars Technica fabricated-quote retraction (MediaPost)](https://mediapost.com/publications/article/412853/ai-goes-awry-ars-technica-retracts-article-with.html)

- [AI football sites with fabricated quotes (Press Gazette)](https://pressgazette.co.uk/news/ai-reporters-churn-out-error-strewn-stories-for-football-websites/)

- [Google March 2026 scaled content abuse update (NoGood)](https://nogood.io/blog/google-ai-slop/)
