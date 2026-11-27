# packages/connectors

Read-only adapters to the user's data. Fact sources (`get_entity`, `get_fact`, `search`, `recent_events`) and document sources (`list_changed`, `fetch`), plus the document ingestion pipeline (parse, chunk, tag, index).

Must not: write to the user's data. Connectors are read-only by contract.

So far: the `FactSource` interface (`newsroom_connectors.facts`) and the built-in CSV fact source (`newsroom_connectors.csv_source.CsvFactSource`, ADR 0005). Facts carry their row as `data:<table>/<key>`, the format story claims cite. Document sources and ingestion come later.

`open_fact_source(root, beat, entities)` opens whichever built-in source a pack's `data_connector` names; `check()` lists entities it can't resolve, which `newsroom beat validate` reports.

A beat without a `data_connector` gets `EmptyFactSource`: it knows nothing, so stories rest on their sources alone.
