---
name: verifier-change
description: Use for any change touching verification, claim extraction, quote matching, evidence storage or the publish gate.
---

# Change the verifier

Track the work on its GitHub issue with the `work-an-issue` skill: label it when you start, comment your plan and your report, and file an issue for anything you find outside the task.

The verifier is the product's core promise. Treat every change here as high risk.

1. Write the failing test first, including at least one adversarial case (a fabricated quote, a stale title, a contradicted claim, a prompt-injection string inside evidence).
2. Keep the hard rules intact: exact-match quotes, present-tense facts from fact sources at publish time, nothing publishes without a pass or human approval.
3. The judge model sees only the claim and the retrieved passages, never the draft or writer reasoning.
4. Run the full verifier test suite and the evals. Show the output.
5. Ask for a separate review sub-agent (or human) pass before merging. The author doesn't approve their own verifier change.
