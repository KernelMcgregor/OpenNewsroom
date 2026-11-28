# apps/api

The desk API the web UI talks to (`newsroom_api.app`, ADR 0031): stories with their claims, sources and event trace, and the queue's approve and reject. Thin layer over `packages/*`; no business logic here. Run it with `uv run newsroom serve` (127.0.0.1 only).

Must not: contain business logic (it calls `packages/*`), listen on anything but this machine, or answer requests addressed to any host but localhost.
