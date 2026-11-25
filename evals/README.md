# evals

Golden cases with expected properties, checked by code. Each agent has a folder of YAML cases; results are appended to `results/<agent>.jsonl`, keyed by prompt version.

Run live, on the model you've configured (ADR 0007):

```bash
uv run python -m newsroom_agents.evals desk     # small model
uv run python -m newsroom_agents.evals writer   # strong model
```

Attach the output to any PR that changes a prompt; a change that lowers the score doesn't merge. CI tests the harness with scripted answers, never with a real model.

| Folder | Agent | Checks |
| --- | --- | --- |
| `writer/<beat>/` | Writer and revise | lede carries the news, length, required citations, banned phrases, quotes exactly in the evidence, nothing injected, no self-declared verification |
| `desk/<beat>/` | Desk editor | action, the story it follows, evidence kept or dropped, words the angle must never contain (injection) |

LLM-judge scores for readability and editorial-line adherence come later (spec: Writing quality, item 6).
