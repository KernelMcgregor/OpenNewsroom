# evals

Golden cases with expected properties, checked by code. Each agent has a folder of YAML cases; results are appended to `results/<agent>.jsonl`, keyed by prompt version.

Run live, on the model you've configured (ADR 0007):

```bash
uv run python -m newsroom_agents.evals desk
```

Attach the output to any PR that changes a prompt; a change that lowers the score doesn't merge. CI tests the harness with scripted answers, never with a real model.

| Folder | Agent | Checks |
| --- | --- | --- |
| `desk/<beat>/` | Desk editor | action, the story it follows, evidence kept or dropped, words the angle must never contain (injection) |

Writing-quality checks (lede contains the news, no banned phrases, every fact tagged, length) and LLM-judge scores come with the writer's cases.
