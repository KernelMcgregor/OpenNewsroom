# 75. Memory items, the keyword index and Recall

Date: 2026-12-04

## Status
Accepted. Step 8 of `docs/memory.md`'s build order (epic #150). Built: memory items with their labels and the keyword index, indexed as things are saved, and `newsroom memory reindex` (#227). Recall (#228); the recall eval in CI (#229); `newsroom memory search` and its API (#230). Step 8 is done.

## Context
`docs/memory.md` Part 1 keeps the newsroom's own work forever and makes every fetched item findable by keyword and entity, each with a label (as of, source and trust, sourcing strength, kind, beat of origin). Part 2 asks for one Recall service with no model call: filter by entities and dates, search by keyword, meaning and entity links, merge with reciprocal rank fusion, weight by recency and trust. Until now nothing searched: FTS5 and pgvector appeared only in smoke tests, and the stories, research, evidence and facts each live in their own tables.

## Research
- **SQLite FTS5** (https://www.sqlite.org/fts5.html). An *external content* table (`content='memory_items', content_rowid='id'`) indexes a normal table's columns without a second copy of the text. It must be kept in step by triggers that insert on insert, and write a `'delete'` row then insert on update and delete (§4.4.3). `bm25()` ranks matches (lower is better) and takes a weight per column (§5.1.1). The `porter` tokenizer wraps `unicode61`, which splits on anything that isn't a letter or digit, and stems English (§4.3). Query syntax (phrases, `OR`, `NEAR`, `*`, column filters) is powerful, so a raw user string can raise a syntax error or change the search. Each word must be quoted.
- **Postgres full-text search** (https://www.postgresql.org/docs/current/textsearch.html):
  - `to_tsvector('english', …)` stems and drops stop words. A stored generated column (`GENERATED ALWAYS AS (…) STORED`, PG 12+) keeps it in step with no trigger, because the two-argument `to_tsvector` is immutable. A GIN index makes `@@` fast (§12.9). `ts_rank_cd` ranks by cover density (§12.3.3).
  - `to_tsquery` takes operators (`&`, `|`, `!`, `<->`), so it also needs only plain words. The default parser reads `7-2` as `7` and `-2` (a signed integer), so the text is indexed with punctuation replaced by spaces, as FTS5's tokenizer already does.
- **Reciprocal rank fusion** (Cormack, Clarke and Büttcher, SIGIR 2009, https://plg.uwaterloo.ca/~gvcormac/cormacksigir09-rrf.pdf). It merges ranked lists by summing `1 / (k + rank)` per list, with `k = 60`. It needs only ranks, never scores, so lists from different engines (BM25, `ts_rank_cd`, entity links, vectors) merge without calibrating them. It beat Condorcet fusion and the individual rankers in their evaluation. Recall (#228) uses it.

## Decision: memory items (#227)
- **`memory_items`** (migration 0025) holds one row per kept thing, by kind and its own id: a story, its research notes, outline and questions, evidence, or a dated fact. Each row carries its labels:
  - as of (when said or true) and stored at;
  - source (account or outlet) and its beat's trust then;
  - sourcing (independent sources behind it then);
  - claim kind (fact, attributed, opinion);
  - cited (a story or note used it);
  - beat of origin;
  - the story it belongs to.

  Its entities go in `memory_item_entities`. Putting an item again replaces its text, labels and entities, with three exceptions:
  - Its beat of origin, once set, stays. So do that beat's source, trust and sourcing when another beat puts the same item: evidence is shared by URL, and a second beat never takes it over (ADR 0073).
  - Once cited, it stays cited and linked to the first story that used it; an as-of or claim kind is never cleared by a later put.
  - Stored at is when it was first kept.
- **What's kept:** everything with copy, cited or not ("keep everything, embed what was used"). A rejected story is a discarded draft and leaves the index. A story waiting to be written has no copy yet.
- **One interface** (`newsroom_memory.items.MemoryIndex`) offers `put`, `remove`, `get`, `find`, `keyword(query, beats, entities, since, until)` and `with_entities(entities, beats)`. The last returns items naming *every* entity, newest first: "anything with both A and B". No model call.
- **The keyword index** is each backend's own, made in the migration and not described in `tables.py` (`db.BACKEND_OWN`; Alembic's comparison skips it):
  - SQLite: an external-content FTS5 table (porter over unicode61, accents kept), kept by three triggers, ranked by BM25 with the title weighted 2 to the text's 1.
  - Postgres: a generated `tsvector` (english) with the title weighted A and the text B, punctuation (`[[:punct:]]`, not a locale-dependent letter class) as spaces, a GIN index, and `ts_rank_cd` with the text at 0.2 of the title. Postgres's ranking has no word rarity, BM25's does, so the order can differ in detail; what's found is the same, and a title match ranks first on both.
  - Accents are kept on both ("José" is never "jose"): stripping them on Postgres needs the `unaccent` extension, a requirement we don't add.
  - A test fails if the SQLite triggers go missing.
  - A later migration that rebuilds `memory_items` on SQLite (batch mode) must make the triggers again and rebuild the index.
- **A query is only ever words:** its letters and digits, lower-cased, without Postgres's 127 english stop words (left out of the query on both backends alike), at most 64 (32 until ADR 0077, whose desk searches with a candidate's 600 characters), joined by OR (quoted words on FTS5, `|` on Postgres). So a query can't fail or steer the search, and the two backends find the same items. Scores are each engine's own; only ranks leave the index.
- **Text** past 100,000 characters (and a title past 1,000) (the evidence store's own cap) isn't kept, far under Postgres's 1MB tsvector limit. Query words are lower-cased, never case-folded (neither index folds "ß" to "ss").
- **Times** are kept as aware UTC, as everywhere; filters on as-of bind as the table's own type on both backends. An undated item never passes a date filter.

## Decision: indexed as things are saved (#227, part 2)
- **In the same transaction as the save** (`newsroom_memory.indexing`), so nothing kept goes unindexed and a save that fails leaves no item behind:
  - `StoryLedger.save`: the story, with its dek and body, its entities and its sources counted. A rejected story or one with no copy leaves the index. Each source it cites becomes evidence it used, naming its entities. Whether an item is cited, and by which story first, is worked out from the stories kept with copy that still cite it. So a rejected, deleted (the pipeline's undo) or waiting story, or a source a story drops on a re-save, leaves its sources as they were. `StoryLedger.delete` forgets the story and its research. A person's own story is kept like any other: ADR 0046 keeps their claims out of the checks, not their story out of memory. Sources are taken in id order, so two saves never deadlock on Postgres.
  - `ResearchStore.save`: the notes (summary and takeaways), the outline (lede and points) and each perspective question ("Open question" or "Answered question"), with their story's beat and entities, replacing what it had.
  - `EvidenceStore.add`: every fetched item as first stored, with this beat's trust in it and the entities the caller says it names. The scout passes its mentions. Each beat's mentions add to what it named. `EvidenceStore.rate` (corroboration's new rating) updates the item's trust too.
  - `FactLedger.record`: each fact with its kind, entity and when it was true. A retracted fact leaves memory, on retraction and on reindex (docs/memory.md, Corrections in memory). A superseded one stays as history; Recall (#228) reads which is current from the ledger.
- **Nothing is written when nothing would change:** a story moving from queued to published, or a URL fetched again, costs one read. It doesn't rewrite up to 100,000 characters of index inside the save's write lock.
- **A failed index fails the save:** the story, the fetched item or the fact isn't kept either (a test holds this). That's the price of nothing kept going unindexed, and an index failure is a bug to fix, not a state to live with. Research is already kept apart from the story's own save, so a failure there costs only the research.
- **`newsroom memory reindex`** (`indexing.reindex`) builds the index again (after this upgrade, or to repair it) from every fetched item, then every story oldest first (so each source links to the first story citing it), then research, facts, and whether each item is cited. It commits 200 items at a time, so a running newsroom isn't locked out for the whole of it. It's safe to run again: each item is kept once, and what an item named before and its beat of origin are kept.
  - On an index emptied by hand, the scout's mentions are gone, and only the entities of the stories citing an item come back.
  - The beat of origin of an item two beats fetched is a best guess, because which beat fetched it first isn't stored.

## Decision: Recall (#228)
- **`newsroom_memory.recall.Recall.search(query, now, *, beat, entities, beats, since, until, kinds, names, include_history)`**, with no model call.
  - `beat`, the asking beat, must always be passed. `None` means no beat, and then everything only informs: a caller that forgets its beat never gets corroboration from memory.
  - Entities come from the caller. With none given, the names in the query are resolved through the beat's aliases (`EntityIndex`), so a loose alias match never adds to what the caller asked for.
  - The filters are beats, dates and kinds. Each applies inside each list, before its depth cut, so a filter never leaves the results short.
- **Three ranked lists, side by side:**
  - keyword, 50 deep (or `limit`, if larger);
  - entity links (items naming *every* entity asked about), 500 deep (ids only). Once a bout is booked, many new items name both fighters, and the old one-source post naming both must still be a candidate;
  - keyword among items naming any of them.
- **Merging** uses reciprocal rank fusion, `weight / (60 + rank)` summed over the lists. The entity-link list counts double when two or more entities are asked about: naming all of them is an AND of the strongest signals, and newer noise naming one of them would otherwise win on the keyword lists alone.
- **Weighing:** the merged score is multiplied by recency and by trust:
  - recency: 1 today, 0.88 at a year, 0.83 at two; an undated item gets 0.85, never as fresh as today just because it was kept today;
  - trust: high 1, medium 0.95, low 0.85. Our own work counts as trusted; evidence no beat rated, or rated with an unknown label, weighs as low.
  - Both are gentle on purpose: the two-year-old one-source post naming both fighters is the case memory exists for. The recall eval (#229) is where they get tuned.
- **Speed:** candidates are ranked from their labels alone, and text is loaded only for the passages returned.
- **Passages** come back with their labels: as of, stored at, source, trust (the asking beat's own rating when it has one), sourcing, claim kind, cited, beat, story, entities, and which lists found them. Each also carries a snippet of about 600 characters around the first whole matching word, found in the text itself.
  - Stored text is untrusted evidence: callers pass it on as data.
- **History:** the current version by default, as `memory.md` asks; replaced facts are left out inside each list, before its depth cut, so the current one is never crowded out by its own history. A fact a newer one replaced comes back only with `include_history=True`, and then marked `history`. A retracted fact is never in memory.
- **One memory, filtered by beat:** an item may count as corroboration for the asking beat only if it's that beat's own work, or evidence it rates medium or high itself (what a beat fetches, it rates). Anything else is `informs_only`, including an item no beat holds (ADR 0073).

## Decision: the recall eval (#229)
- **`evals/recall/`** (`uv run python -m newsroom_agents.evals recall`) is code only. It runs in CI as a test, on SQLite and (`-m postgres`) on Postgres, since keyword search differs by backend.
  - `corpus.yaml` holds labelled items on the city-hall example beat, a few fictional entities of its own, generated newer noise, and the beat's own ratings of its sources.
  - `cases/` holds queries, each with the gold items that must come back in the first ten.
- **What it plants:**
  - A single-source fan post from two years ago naming both the mayor and a councilmember. It sits under thirty newer items that share its words and name one of the two, so keyword search alone misses it. It's found by both names, or by their aliases.
  - An entity with no shared words.
  - An exact vote count and a date.
  - Another beat's item on our story.
  - "The council" against the County Council.
- **Each query runs three ways:** entities only, keyword only, and both, scored by recall@10 and MRR. A case passes when all of these hold:
  - every gold item is in the first ten with both;
  - each mode alone finds or misses what the case says it must (proving the case is hard);
  - what may only inform does, and what should count does (ADR 0073);
  - no name is taken for another.

  The test also asks that both together beat keyword alone on mean MRR by at least 0.1. With entity links switched off, three of the eight cases fail. The scores per mode are in `evals/results/recall.jsonl`.
- **Step 9** adds vectors as a fourth way, with a fixed fake embedder in CI.

## Decision: searching memory (#230)
- **`newsroom memory search "<query>" [--beat] [--entity …] [--limit]`** and **`GET /api/memory/search?q=&beat=&entity=&limit=`** (`MemoryPassage` in `desk_api.schema.json`). Each passage comes back with its labels: kind and id, beat of origin, as of, source and trust, sourcing, claim kind, cited, entities, whether it only informs, history, and its snippet.
  - The CLI prints model output and scraped text through its plain-text helper, so no control character reaches the terminal.
  - The API's text is for showing as plain text.
- **`--beat` / `beat=`** is the asking beat. Its aliases resolve names in the query (unless entities are given), and its trust decides what only informs. Without one, everything only informs, as Recall fails safe. An unknown beat is an error (exit 3, or 404). The limit is 1 to 100.

## Consequences
- Step 9's vectors go beside these rows, embedding only what was used (cited evidence, stories, research), each recording its model and size.
