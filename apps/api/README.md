# apps/api

The desk API the web UI talks to (`newsroom_api.app`, ADR 0031): stories with their claims, sources and event trace, and the queue's approve and reject, and the beat probe (`/api/probes`, ADR 0035): start one from a name and description, answer its questions, react to example stories (`reactions`, ADR 0036; found by a dry-run sweep with its own budget, never stored in the newsroom), say "enough", edit the playback, confirm it into a beat. The models open on the first model call; reading a probe never changes it. Thin layer over `packages/*`; no business logic here. Run it with `uv run newsroom serve` (127.0.0.1 only).

Must not: contain business logic (it calls `packages/*`), listen on anything but this machine, or answer requests addressed to any host but localhost.
