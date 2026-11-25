# apps/worker

Scheduler and agent runner: cron sweeps, the fast lane, daily story targets. Also hosts the CLI (`newsroom run`, `newsroom queue`). Built in slices 4 and 5.

Must not: contain pipeline logic; it calls `packages/core`.
