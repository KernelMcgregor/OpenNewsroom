# apps/api

FastAPI server the web UI talks to: stories, queue actions, assignments, settings. Thin layer over `packages/*`; no business logic here. Not started.

Must not: contain business logic; it calls `packages/*`.
