# 18. Verifier v2, part 3: consistency with what we've published

Date: 2026-11-27

## Status
Accepted. Third part of verifier v2, after the claim judge (ADR 0016) and claim extraction (ADR 0017).

## Context
The spec's fifth check: "New claims are compared with the claim ledger. A contradiction with something we published triggers a correction note or a block." News changes, so a new claim that contradicts an old one is often the story itself: a vote set for Feb. 2 moves to March 12. Sometimes it means we were wrong. Either way, the reader should be told.

## Decision
- **The pipeline gathers what we've said before.** It collects the claims of our stories that share the candidate's entities and went out: `published`, or `approved` with a channel live. It takes the 10 newest stories and at most 40 claims. Queued, rejected and never-live stories don't count.
- **A separate consistency judge compares each new claim with those claims.** It uses `prompts/judge-consistency/`, with golden cases in `evals/consistency/`, and the claim judge's strict machinery (`ClaimJudge` with the task name `judge.consistency`): position ids, exact spans, and doubtful answers never read in the story's favour.
  - Its question is different from the claim judge's: if the new claim is right, is the earlier claim no longer accurate, or was it wrong?
  - An earlier stage of the same storyline is not a contradiction.
- **Two kinds of new text are compared:** the listed claims that passed their own checks, and the copy's statements that passed the claim judge (ADR 0017). Nothing is compared once a story is already blocked. Each text is compared once per pipeline run, so revisions reuse the answer.
- **A contradiction doesn't fail the story; it isn't the writer's to fix.** It becomes a reason a person must approve, naming our earlier story and the exact words: "If the news changed, say so; if we were wrong, run a correction." An unusable or unproven answer asks the person to compare them.
- **An outage or a spent budget stops the run,** as elsewhere.
- **A person still approves every story.** If the publish gate is ever opened, a consistency flag must always send the story to a person.

## Consequences
- Each verify makes one more strong-model call per passing claim, and only when there is earlier coverage.
- Correction notes aren't written automatically yet. The spec's corrections feature (v1.0) can build on these flags.
- Approval re-verifies with code only, so the flags come from when the story was written. Approval keeps every stored reason in the story file's `review.needs_human`, retries included, so the record never loses them.
- Calls scale with the number of passing claims and statements, each carrying up to 40 earlier claims. The per-run cache stops revisions from repeating them.

## Amendment: a hard-blocked story is compared too (#300)
Until #261 a hard-blocked story's claims never reached the consistency judge: it might never run. Now a person can approve a blocked story over its block, and its passing claims become dated facts that can close an older one (ADR 0074). So the approver must see any contradiction first.
- **The check runs on every story with past coverage**, blocked or not, on the claims that didn't fail and on the copy's supported statements, as before. A claim that failed its own checks is still never compared.
- **What it costs:** one judge call per compared text on a hard-blocked story with past coverage, under the same per-run cache. Stories blocked as "fixable" after their revisions were already compared.
- **An outage or a spent budget during the check stops the run,** on a blocked story as on any other, as the claim judge already does on blocked stories: the story isn't saved, and the next sweep tries it again.
- **The prompt doesn't change.** The consistency eval was run after the change.

