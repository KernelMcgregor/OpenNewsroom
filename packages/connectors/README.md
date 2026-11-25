# packages/connectors

Read-only adapters to the user's data. Fact sources (`get_entity`, `get_fact`, `search`, `recent_events`) and document sources (`list_changed`, `fetch`), plus the document ingestion pipeline (parse, chunk, tag, index).

Must not: write to the user's data. Connectors are read-only by contract.
