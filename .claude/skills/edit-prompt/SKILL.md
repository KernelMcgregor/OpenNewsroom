---
name: edit-prompt
description: Use when changing any prompt or writing template in prompts/ or a beat pack's story_types/.
---

# Edit a prompt

Track the work on its GitHub issue with the `work-an-issue` skill: label it when you start, comment your plan and your report, and file an issue for anything you find outside the task.

Prompts are code. They change only with evidence.

1. Run the evals for the affected agent first and save the baseline scores.
2. Make the smallest change that addresses the problem. Note the problem in the PR.
3. Re-run the same evals. Attach both score sets to the PR.
4. If any score drops, revise or abandon the change. A prompt change that lowers scores does not merge.
5. If the change came from a recurring human edit in the approval queue, add that case to `evals/` as a new golden example.

Never weaken a trust rule in a prompt (quote handling, attribution, untrusted-content delimiters) to improve a style score.
