# apps/worker

Scheduler and agent runner: cron sweeps, the fast lane, daily story targets. Also hosts the CLI (`newsroom run`, `newsroom queue`). Built in slices 4 and 5.

Must not: contain pipeline logic; it calls `packages/core`.

So far: `newsroom beat validate <name or path>` checks a beat pack, its YAML and its fact-source data, listing every problem with its file and field. Beat names are looked up in `./beats` (and `./beats/examples`) unless `--beats-dir` or `NEWSROOM_BEATS` says otherwise. Exit codes: 0 valid, 1 problems, 2 usage error, 3 pack not found.

`newsroom queue list | show ID | approve ID [--despite-problems] | reject ID --reason R` works on a newsroom home folder (`--home`, `$NEWSROOM_HOME`, default `./newsroom-data`). Approve re-verifies against today's data before publishing.

`newsroom run <beat> --once [--offline] [--hours N]` sweeps a beat once: it finds candidates, writes and verifies stories, and queues them for a person, up to the beat's daily cap. The scheduler comes in slice 5.
