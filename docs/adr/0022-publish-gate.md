# 22. The publish gate: clean stories may publish on their own, off by default

Date: 2026-11-27

## Status
Accepted. Replaces ADR 0008's "a person approves every story" when, and only when, a beat turns the gate on.

## Context
`beat.yaml` has always had `approval: queue | auto | auto_after_checks`, but ADR 0008 ignored it: a person approved every story, because verifier v1 couldn't judge what a claim means. With verifier v2 (ADRs 0016 to 0018), every claim and every statement in the copy is judged against the story's sources, and claims are compared with our coverage. The user decided the gate should be a setting that can be turned on or off, off by default.

## Decision
- **The setting is `approval` in `beat.yaml`.** It's required, and the example pack sets `queue`, which means off: a person approves every story. Only the exact values `auto` and `auto_after_checks` turn the gate on; a missing or invalid value fails validation. `auto` and `auto_after_checks` mean on, and both behave the same, conservative way: only clean stories publish alone.
- **A story publishes without a person only if `Verification.auto_publishable` holds:**
  - every v2 check was set up for the run: the claim judge, statement extraction and the consistency check;
  - the outcome is `pass`, and every claim's verdict is `pass` (none needing review);
  - the only reason a person might look is the standard note. Any extra reason keeps the story queued: an extractor gap or unusable answer, an unproven contradiction, a consistency flag about our earlier stories, a sourcing doubt, a statement with nothing to judge it against, or a judge that couldn't judge.

  A verifier v1 run, or a partly set-up v2, never qualifies. "Set up" isn't "ran": the consistency check compares only with stories we published on the same entities (10 newest, 40 claims), so a first story on a subject is compared with nothing, which is acceptable since there's nothing to contradict. A skipped editor pass isn't a doubt (the verifier checks the final draft either way), and a draft that needed revisions may publish alone, since it was fully re-verified.
- **A story with one source never publishes alone,** even from a high-trust account (spec: nothing publishes on one source without a person). This is checked twice:
  - the thin-material rule (ADR 0021) marks a story whose chosen material has one source;
  - the verifier's `backed` flag checks the finished story, counting only what the claim judge found supports each passing claim (`ClaimCheck.supported_by`), never a citation it found silent. The supporting sources must span two or more independent owners between them (search results never count), or every passing claim with a supporting source must also have a supporting row of the beat's data. A story made only of data rows has no source and is never backed, so it waits for a person. Data backs the claim that cites it, never the story at large, so one post for the news plus a background row about the mayor isn't backed, whatever the desk picked. Backing is counted per story, not per claim: a news claim on one account and a quote claim on another together count as two sources.
- **The way out is the same as a person's.** `run_once` calls `Queue.approve` with `by="newsroom (auto)"` (never with `despite_problems`), which re-verifies against today's data and publishes to the beat's set-up channels. A refusal leaves the story queued, with the reason in the run's report. An approval that reaches no channel, or any other error, is reported as an error for a person to retry, and the sweep goes on. The event log records who approved it.
- **Blocked stories, and anything less than a clean pass, wait in the queue as before.**
- **The CLI and the scheduler** give `run_once` the queue they're set up with (channels from the environment). The run summary and the scheduler's log count stories published alone.

## Consequences
- With the gate on, a story can go live within one sweep. The hard rule holds: nothing publishes without passing the verifier, now its full v2, or an explicit human approval.
- What the gate can't catch is what verifier v2 can't. The judge can be wrong in the lenient direction, and a sentence with no number or quote rests on the extractor model (ADR 0017). Turning the gate on is the beat owner's choice to accept that, and the default stays off.
- For an MVP run, keep it off for at least the first days and review what the verifier passes, before turning it on.
