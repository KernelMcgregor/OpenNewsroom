# Voice preset drafts

Three voice presets held back from `prompts/voices/` (ADR 0051): Analyst, Casual blog and Fan. They pass every check in code (point of view, banned phrasings, quotes, ledes). But the voice judge scored them below the 4.0 target on the writer's golden briefs: Analyst about 3.0, Casual blog and Fan 2.0 to 3.0, against 4.0 for Wire and Columnist. Those briefs are all dry council-budget news, which suits Fan and Casual blog least.

To ship one, move its folder into `prompts/voices/`. Then add golden briefs that suit it (a sports result for Fan, a data story for Analyst, a local-life story for Casual blog) and run `python -m newsroom_agents.evals voices` until its mean is at least 4.
