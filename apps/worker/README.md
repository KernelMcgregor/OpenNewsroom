# apps/worker

Scheduler and agent runner: cron sweeps, the fast lane, daily story targets. Also hosts the CLI (`newsroom run`, `newsroom queue`). Built in slices 4 and 5.

Must not: contain pipeline logic; it calls `packages/core`.

So far: beats live in the newsroom's database (ADR 0034). `newsroom beat list | import <folder> [--replace] | export <slug> <folder> | remove <slug>` manage them. A newsroom starts with no beats: add one in the desk (Add a beat) or import a pack folder; after import the folder isn't read again. Running a beat the newsroom doesn't have names the matching folder in `./beats` or `./beats/examples` (or `--beats-dir`, `NEWSROOM_BEATS`) to import. `newsroom beat validate <name or path>` checks a beat and its fact-source data, listing every problem with its file and field: a name is the newsroom's beat (or, before it's imported, the pack folder of that name); a path is a pack folder. Exit codes: 0 valid, 1 problems, 2 usage error, 3 not found.

`newsroom beat probe "<name>" --description "..."` sets up a new beat by asking a few questions in the terminal (numbered quick replies or your own words, `enough` to stop), shows example stories to react to (c / m / s with numbered reasons, ADR 0036; `--offline` skips the trial sweep for hypothetical examples only), plays back what it understood for you to correct a line or confirm, and saves the beat (ADR 0035). `newsroom beat probe --from profile.json` saves a beat from a profile file with no questions.

`newsroom queue list | show ID | approve ID [--despite-problems] | reject ID --reason R` works on a newsroom home folder (`--home`, `$NEWSROOM_HOME`, default `./newsroom-data`). Approve re-verifies against today's data before publishing, to `site_markdown` and, when set up, `x_thread` (the posting account's X keys, ADR 0019) and `webhook` (`WEBHOOK_URL`, `WEBHOOK_SECRET`, ADR 0020).

`newsroom assign new <beat> "<topic>" [--offline]` researches a topic you assign (X and web search, inside the beat's budgets) and prints a pitch: findings, numbered angles and sourcing strength. `newsroom assign list | show <id>` show pitches, and `newsroom assign pick <id> <n>` writes angle n through the normal pipeline to the queue (ADR 0023).

`newsroom run <beat> [--offline]` keeps sweeping on the beat's `schedule` (cron, UTC) plus the 15-minute fast lane when `fast_lane` is on, one sweep at a time, until Ctrl-C (ADR 0012). The first sweep is the next one due (at most 15 minutes away with the fast lane on); run `--once` first for an immediate one. X is read from where the last full read started; candidates come from the beat's inbox (ADR 0012).

`newsroom run <beat> --once [--offline] [--hours N]` sweeps a beat once (by default reading X from the cursor; `--hours` reads a fixed window and doesn't move it unless the window covers it): it finds candidates, writes and verifies stories, and queues them for a person, up to the beat's daily cap. With `X_BEARER_TOKEN` set (and no `--offline`) it reads the watchlist live from X inside the beat's daily read budget; otherwise it uses the pack's recorded posts. Model calls stop for the day at the beat's `llm_usd_per_day` (ADR 0011). Full sweeps also run the pack's search seeds through web search when `TAVILY_API_KEY` is set, inside `searches_per_day` (ADR 0014).
