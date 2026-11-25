---
schema_version: 1
id: st_01JD8K3Q5Z7X9V2B4N6M8P0R1T
beat: city-hall
type: follow_up
headline: Council delays transit budget vote to March 12
dek: The plan cleared committee 7-2 last week, but the full council wants more time.
status: approved
created: "2026-11-24T14:05:00Z"
thread: thread/transit-budget
entities:
  - person/maria-alvarez
  - org/city-council
  - event/transit-budget-vote
related:
  - st_01JC2X7H4K9M3N5P8Q1R6S2T4V
  - st_01JB9Q2W5Y8A1C4E7G0H3K6M9N
sources:
  - id: ev_123
    url: https://x.com/CityCouncil/status/1861000000000000000
    kind: x_post
    trust: high
  - id: ev_124
    url: https://example.com/city/news/transit-budget-vote-delayed
    kind: article
    trust: medium
claims:
  - text: The plan cleared committee 7-2
    verdict: pass
    via:
      - data:votes/5521
  - text: The vote moves to March 12
    verdict: pass
    via:
      - ev_123
      - ev_124
ai_disclosure: Researched and drafted by AI agents; verified against council records.
channels:
  x_thread:
    status: pending
---

The City Council has pushed its vote on the transit budget to March 12, two weeks later than planned.

The plan cleared committee 7-2 last week. Council members asked for more time to review the capital spending in the plan.

*This is a fictional example story. All people, places and data are made up.*
