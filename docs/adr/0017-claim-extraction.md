# 17. Verifier v2, part 2: every statement in the copy, and who said each quote

Date: 2026-11-27

## Status
Accepted. Second part of verifier v2, after the claim judge (ADR 0016).

## Context
The claim judge checks the claims the writer lists. A writer can still state something in the copy that no listed claim covers, and v1's coverage rule only catches numbers. Nothing checks who said a quote: the quote check proves the words exist in some evidence, not that the person the copy names said them. The spec's first verification step is claim extraction: split the draft into atomic factual claims.

## Decision
- **`newsroom_agents.extractor.ClaimExtractor`** (prompt `prompts/extract-claims/`, golden cases in `evals/extract/`) makes one call that sees only the copy: headline, dek and body. It returns:
  - every factual statement, each with the sentence it comes from, copied exactly;
  - one statement per quotation saying who said it, with the quoted words;
  - the sentences that state no fact.
- **Code reads the answer strictly.** Code splits the copy into sentences itself: it doesn't break on common abbreviations, it includes blockquote lines, and it leaves out list and heading markers. The answer has a gap when:
  - it names a sentence that isn't in the copy;
  - any character of a copy sentence isn't covered by a named sentence or no-fact entry that holds a number or a real word, so a one-letter entry, or half of a merged sentence, covers nothing;
  - a number in a sentence isn't in a statement drawn from that sentence;
  - a quotation or blockquote isn't in a statement drawn from the sentence that holds it.

  Any gap, or an unusable answer, is a reason a person must check the copy. It is never a pass.
- **Each statement goes to the claim judge** (ADR 0016), against the story's own sources: all the evidence it was given (never web search results), plus every data row the writer was given, re-read now. A story with nothing to judge against says so to the person who approves. The judge's rules apply unchanged: exact spans, support needing a real overlap, and the claim's numbers in the passage or in its recorded publish date. A statement that nothing supports, or that a source contradicts, sends the story back to the writer with the sentence named. Attribution is checked this way: "Mayor Alvarez wrote …" is not supported by a passage someone else published.
- **`Pipeline.open(judge=…)`** turns on both parts. `run_once` uses the budgeted strong model for both.
- **Extraction can only add failures and doubts,** like the judge.
- **A person still approves every story.** Letting the verifier publish on its own, through the `auto` approval modes, is a separate decision about the publish gate.

## Consequences
- Cost and time: one extraction call, plus one judge call per statement, on every verify (up to three per story with revisions). Live runs on the example beat took about 2 to 6 minutes for one story, depending on revisions and machine load.
- **False failures:** in live runs on the example beat, good stories passed after one or two revisions. Statements sent back for a revision included:
  - ones combining facts from two sources;
  - absences ("the post didn't give a date");
  - borderline judgements ("the council announced the date").

  This fails safe, but it costs revisions, and a story can end up blocked for a person. More atomic extraction and writer guidance against absence statements are prompt improvements for later, with their evals.
- **The extractor's statement is what gets judged,** and the model writes it from the copy. The floor above ties numbers and quotes to their own sentences, but a statement that drops part of a sentence's meaning, in a sentence with no number or quote, isn't caught, and neither is a factual sentence the extractor files under "no facts" ("The mayor (who was indicted Monday) spoke" read as "The mayor spoke"). For those sentences, completeness rests on the extractor model and its evals. A person still approves every story.
