# Beat packs

A beat pack is a folder that teaches the newsroom one topic. The engine stays topic-agnostic; everything subject-specific lives here.

| File | Purpose |
| --- | --- |
| `beat.yaml` | Schedule, caps, budgets, publish targets, approval mode |
| `sources.yaml` | X watchlist, RSS feeds, search seeds, document sources |
| `entities.yaml` | Canonical people, organizations and events with aliases |
| `data/` | Data for the built-in read-only fact source, set by `data_connector` in `beat.yaml` (built in slice 3) |
| `style.md` | House style, banned phrasings, disclosure line, example articles |
| `story_types/` | Templates: breaking, follow-up, preview, recap, stat feature |

`examples/city-hall/` is a fully fictional example. More examples in other domains are planned (see the roadmap in `docs/spec.md`).

Your own beat packs go in `beats/<name>/` (or any folder, with `--beats-dir` or `NEWSROOM_BEATS`). Git ignores everything in `beats/` except `examples/`, so your packs stay on your machine and are never committed.
