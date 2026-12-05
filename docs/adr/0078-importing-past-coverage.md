# 78. Importing past coverage into memory

Date: 2026-12-04

## Status
Accepted. Step 12 of `docs/memory.md`'s build order (epic #156), first part (#239): `newsroom memory import` and the desk API; second part (#240): Add a beat's "Connect your data?" and "Load past coverage?" steps. Third part (#297): retention for uncited X posts. Fourth part (#298): Memory on the Settings page. Then (#293): the desk sees imported coverage.

## Context
`docs/memory.md` Part 5 and Interfaces: "Load past coverage? from a feed or folder, so memory isn't empty on day one", and `newsroom memory import <beat> --from <feed or folder>`. A beat added today has no history: Recall finds nothing until it has swept for a while, though the owner has often covered the beat elsewhere for years.

## Decision
- **Sources:** a feed (an http(s) URL, fetched with the scout's `HttpFeedFetcher`, its timeout and 5 MB cap; or a local `.xml`, `.rss` or `.atom` file of at most 5 MB), or a folder of `.md`, `.markdown`, `.txt`, `.html` and `.htm` files. A folder is walked as it's read, in name order, never into a hidden folder, and stops at the item cap, so a big tree is never listed whole. A file with no feed items is refused, saying so.
  - **Feeds:** read with `feedparser`, already the scout's (now declared by core too).
  - **Markdown:** the frontmatter's `title` and `date` when it has them, else the first heading or line. Frontmatter is untrusted: read with the safe loader stories use (no aliases, dates kept as written), and one that doesn't read, or isn't a mapping, or a date that isn't one, never stops the import. A byte-order mark is dropped.
  - **Text:** the first line is the title.
  - **HTML:** the `<title>` and the body as plain text, never what's in `<script>` or `<style>`.
  - **Limits:** a feed item without a web link is skipped, and so is a hidden file, a file over 1 MB or a symlink. At most 2,000 items an import; the rest are noted. What's skipped is said at most 50 times, then counted.
- **What's kept:** each item is a memory item of a new kind, `imported`:
  - the beat's;
  - its title and plain text;
  - as of its own date (undated when it has none, never the import's date);
  - from the feed's title or the folder's name;
  - tagged with the entities it names through the beat's aliases.

  Its ref is a hash of the beat and the item's feed id (else its link) or path, so importing again replaces what was kept, never duplicates it, even when a feed changes an item's link.
- **Never checked, so it only informs:** imported coverage is our past copy, but our verifier never saw it. So:
  - Recall marks it `informs_only` for every beat, its own included, so it never counts as corroboration. It weighs as unknown trust.
  - It isn't embedded: only what was used is (ADR 0076).
  - No agent cites it. Recall's agent callers ask for stories, facts or evidence, so for now it's found by memory search (`newsroom memory search`, `/api/memory/search`), labelled `imported`.
  - Everything read is untrusted text, kept as data.
  - `memory reindex` leaves it as it is: it has no other table to rebuild from.
- **Interfaces:**
  - `newsroom memory import <beat> --from <source>` prints how many items it kept and notes what it skipped.
  - `POST /api/beats/{beat}/memory/import` takes `{source}` (`CoverageImport`) and returns `{imported, problems}` (`CoverageImported`). A bad source is a 400 that says why.
  - `MemoryPassage.kind` gains `imported`.

## Decision: Add a beat's two optional steps (#240)
`docs/memory.md` Part 5: after the description, "Connect your data?" and "Load past coverage?", both skippable.
- **Where:** on the Ready step, once the beat exists, above "Open <name>". Both need the beat's slug, and connecting and importing are what a new beat is for. Opening the beat skips both; neither blocks it.
- **Connect your data:** the newsroom's connections, one to pick. Then everything usable on it, or only some of its usable tables, then Attach: the same attach the connection's page makes (ADR 0069). Afterwards the step shows what the beat reads now, the notes on what its choice leaves out, and how many meanings on the tables it reads wait for review (tables and their columns, flagged first), linked to the connection's page, where they're reviewed (ADR 0070). With no connections, it says so and links to Settings. Adding a connection isn't done here: its form takes a secret and a test, and it stays in Settings.
- **Load past coverage:** a feed URL or a folder, then Import (`POST /api/beats/{beat}/memory/import`). Then how many stories came in and what was skipped, or why it failed, with the source kept to fix.
- **States:** loading (skeletons), an unreachable API (the desk's Problem with retry), a failed action (an alert where it happened), empty and done. No API change: every endpoint existed. Screenshots `add-beat-*`.

## Decision: retention for uncited X posts (#297)
`docs/memory.md` Part 1: "An optional retention setting can trim raw scraped X posts that were never cited after N months, off by default."
- **The setting:** `NEWSROOM_UNCITED_X_MONTHS`, a whole number of months from 1 to 120. Empty means off, the default; anything else is refused when saved. It sits in Settings' Memory group (#298).
- **What's trimmed:** an X post fetched longer ago than that, that nothing uses. Nothing uses it when:
  - no story of any status names it, as a source or anywhere in its frontmatter (a rejected one included);
  - no dated fact rests on it;
  - no research note, outline or waiting plan names it;
  - no assignment's pitch offers it;
  - and no beat's inbox still waits to decide on it.

  Its raw text is cleared, and its memory item leaves memory (and stays out: a reindex skips a trimmed row). A month is 30 days. It's trimmed in batches of 200, each checking again for a story saved meanwhile.
- **A story written while a trim ran:** a trim in another process can clear a post a story is being written from. Once the story is saved (and so keeps its sources), the pipeline stores again the text it was written from. The store only fills an item with no text, so a kept text never changes.
- **Trimmed, not deleted:** the row stays (id, URL, who posted it, when), so the inbox, each beat's rating, and the scout's dedupe still hold. With no text it reads as a placeholder does: if the post is fetched again, the store fills its text back in. It keeps its first fetch time, so if nothing uses it by the next daily trim, it's trimmed again: that's the rule working, not a fault.
- **When:** at most once a day, from a full sweep (an offline one too), under a newsroom-wide lock (`locks/trim.lock`, last run in `locks/trim.last`). Also `newsroom memory trim [--dry-run]`, which says how many it trimmed or would trim.
- **Off means off:** with the setting unset, nothing is ever trimmed. Only X posts are trimmed: articles, documents and imported coverage are kept whole.

## Decision: Memory on the Settings page (#298)
`docs/memory.md` Part 5: Settings gains Memory: the embedding model, retention for uncited X posts, and "import past coverage".
- **A Memory group,** last among the saved settings: `NEWSROOM_EMBEDDING_MODEL` (ADR 0076) and `NEWSROOM_UNCITED_X_MONTHS` move there from the Model group. They're saved, masked and refused exactly as before; only their group changes.
- **Past coverage,** a section right after the Memory group, so Memory reads as one place: pick a beat, then the same form Add a beat's "Load past coverage?" step shows (one shared component), posting to the same import endpoint. With no beats, it says so and links to Add a beat. It imports at any time, not only on a beat's first day.

## Decision: the desk sees imported coverage (#293)
- **What it sees:** besides our stories (ADR 0077), the desk's coverage holds up to 3 of this beat's imported items that Recall finds for the candidate's words. An item counts only when it's really about the same thing, by the same test related stories pass: near in meaning, or at least 3 shared words. Another beat's archive never shows.
- **How it's shown:** labelled "a story we ran before this newsroom, <date or undated>: from our archive", with its title and up to 400 characters of the passage Recall found in it (for a long text, the part about the candidate's words), as delimited data like any coverage. The shared words are counted over that same title and passage, so the desk always reads what made the item count.
- **What it can't be:** it's nearby coverage, so it's never followed (it isn't in the desk's follows list) and never anchors a thread. It cites nothing, so no evidence counts as reported because of it. The writer never sees it.
- **The prompt:** unchanged. Its rule for related stories names only "a related story of ours", yet the desk reads the archive label the same way on its own: `imported-same-news` skips and `imported-other-news` pitches in 3 of 3 runs. That relies on the model reading the label, so naming it in the prompt is #325, with its own eval.

## Consequences
- A new beat's memory search has its history from the first day.
- Removing a beat keeps its imported items, on purpose, like its stories and data files (ADR 0034): importing the beat again brings them back, and `beat remove` says so (#294).
- An import writes each item in its own short transaction and doesn't take the desk API's write lock, which serialises only that process's own writes, not a sweep's.
- The desk API reads a local path or fetches a URL the person gives it. That's the same trust as connecting a SQLite file: the desk is the owner's own, on their machine. Only the desk's own web app on this machine can ask: the API answers only requests addressed to this machine (no DNS rebinding), and an action must be JSON from the web app's origin (no other site, no no-preflight form). A test holds the import endpoint to each.
