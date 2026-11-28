# 29. The claim judge knows who a span is about

Date: 2026-11-27

## Status
Accepted

## Context
On the first live sports run with full articles, the verifier blocked claims that their sources plainly support:
- "the teammate once again praised Jones", where the source says "He once again praised 'Bones'";
- "Sherdog calls Adesanya a two-time champion", where the source says "if the two-time champion wins";
- "Du Plessis said he asked for Chimaev", where the source quotes "I have asked for Khamzat now", right after "Du Plessis said".

Two things failed.

- **The judge model didn't know who a nickname means.** Its prompt says never to use what it knows about the world, so it can't know that "Bones" is Jon Jones, let alone a local official's nickname.
- **The code's span check couldn't see who a span is about.** ADR 0016 requires the judge's span to share three real words with the claim, so a passage about something else can't count as support. Articles name a person once, then quote them or call them "he", "the champion" or a nickname. The span carries what was said, and the name sits in the attribution before it.

## Decision
- **The judge is told the beat's names.**
  - Its instructions list, for each entity the claim or its passages name, every name, alias and handle the pack gives it, under "Names on this beat, from its editors".
  - That list is the pack owner's configuration, like `style.md` for the writer and `news.md` for the desk (ADR 0026), so it goes in the instructions. Passage text never does.
  - At most 30 entities are listed per claim.
  - The prompt adds one rule: a passage may call someone by any of their listed names, and the list says nothing else about anyone.
- **The span check may take who from the names around the span.**
  - The beat's entities named in the span, or in the 300 characters before it (the attribution before a quote, the sentence before a "he"), lend every word of their names and aliases toward the three shared words.
  - The span itself must still carry what the claim says: two of the claim's words that aren't those names, or its one such word if it has only one. A name and a title lent from nearby are who, never what.
  - The span is found case-insensitively in the passage's own text, so the window's offsets can't drift (some characters change length when lowercased).
  - Numbers are checked as before.
  - Without the beat's entities (`names=None`), the check is exactly as before.
- **The pipeline passes `pack.index`** to the claim judge, which also judges the extractor's statements (ADR 0017). The consistency judge is unchanged.
- **Claims evals take an optional `entities:` list per case.** There are three new cases:
  - a quote after its attribution: supports;
  - a nickname: supports;
  - the same words attributed to someone else: silent or contradicts.

## Consequences
- **Live claims eval:** 20/20 on prompt `31f34bdfb72f`. The nickname case failed (19/20) before the judge was given the names. Extraction evals are unchanged at 10/10.
- **On the live run's blocked stories, re-checked with the live verifier:**
  - one went from block to pass, so it waits for a person;
  - the other went from block to fixable, so it goes back to the writer.

  Its remaining doubts are a quote whose speaker was named more than 300 characters earlier, and an alias the pack didn't list.
- **Adversarial guards in code, each with a test:**
  - a span of names alone stays silent;
  - a name and title from nearby don't make a one-word span enough;
  - a name far before the span doesn't count, and neither does one after it;
  - an outlet's name never stands in for the subject;
  - a quote given to someone else doesn't count when the subject isn't named nearby.
- **Attribution between two people named near a quote is the judge model's to decide, not the code's.** For example: "Ruiz chaired. Gomez said: 'I asked for a recount.'" The code check passes a claim that Ruiz asked, because Ruiz is named within the window. The judge model must say who said it (its "Attribution matters" rule), and the live `quote-from-someone-else` eval case checks that it does.
- **The judge's quality now depends on the pack's aliases,** as dedupe and memory already do. A missing nickname makes a claim look unsupported, never the other way round.
- **Pronoun resolution is a heuristic for the same reason.** The code check is a backstop against spans about something else. The judge model is the main guard.
