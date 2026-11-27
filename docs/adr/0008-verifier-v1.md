# 8. Verifier v1: deterministic checks, no model, a person approves every story

Date: 2026-11-25

## Status
Accepted. Its "a person approves every story" rule is replaced by ADR 0022 for beats that turn the publish gate on.

## Context
The verifier is the only route to publishing (spec: Verification). Slice 4 asks for v1: data claims against the fact source and exact-match quotes against the evidence store. A verifier built on a model can be argued with; one built on code can't. An independent adversarial review of the first version got bad stories to pass (unrecognised quote marks, a low-trust source hidden beside a data row, stale titles in the body, swapped scores); every one of those is now a test.

## Decision
Verifier v1 is plain code (`newsroom_agents.verifier`, `newsroom_agents.quotes`):
- **Quotes fail closed, and the checked text is the displayed text.** Copy may not contain HTML entities, raw HTML, invisible or control characters, spaces other than the ordinary and no-break space, or any character that NFKC normalisation would change (except the ellipsis): so nothing a reader sees can differ from what was checked. Quote pairs: straight and curly double quotes, German „…“ and »…«, French «…», and single quotes at word boundaries; `<<`, `>>` and `,,` used as quote marks are refused. Every quote in the headline, dek, body and claim texts (double quotes, and single quotes at word boundaries, each allowed across one line break) and every markdown blockquote line must appear inside one evidence item the story was given, starting and ending on word boundaries. Only whitespace, typographic quote marks and apostrophes, and one trailing comma or full stop inside the closing mark may differ. Invisible and control characters (zero-width spaces, soft hyphens, direction overrides: anything in Unicode category C except newline, tab and carriage return) are refused anywhere, because they make what readers see differ from what was checked. Outside a checked quote only an allowlist passes: letters of the copy's main script and combining marks on them (other scripts' letters can look like quote marks), digits, spaces, dashes, currency signs, `+ - = < > | ~ × ÷ ± ≤ ≥ ≈ ≠ ¬ ⁄`, and `. , ; : ! ? ( ) [ ] { } & # % @ * / \ _ … · • § ¶ ¡ ¿ ° ‰`. Everything else, including modifier letters and known letter look-alikes for quote marks, is a problem. A mark between two letters is an apostrophe only before a contraction (It's, We'll) or after a single capital (O'Brien).
- **Claims.** Each must cite something it was given. Cited `data:<table>/<key>` rows are re-read from the fact source at verify time; a row that no longer exists blocks. Dates, scores and numbers in a claim must match its cited rows and evidence by meaning: dates as whole dates (a year the claim gives must be the source's year), scores like 7-2 or "7 to 2" either literally in evidence or as two adjacent row fields in column order, numbers with their sign and %, and never a row's id or a piece of a date.
- **Titles.** Anywhere in the copy, anyone the beat's data knows (a row with a name and a title, cited or not), named with another title the data holds, fails: before the name (full, first + middle initial + last, or surname; names match case-sensitively or in capitals, without accents; titles in any case), or in apposition ("Name, (a/the) T", "Name, who serves as T", "the T, Name").
- **Sourcing.** Any claim citing evidence needs a high-trust source or two independent ones (independent = different source, case-insensitive, else different domain); otherwise it is `needs_review`.
- **Coverage.** Every date, score and number in the copy must match one in a claim or an exact quote.
- **Outcomes.** `pass`, `fixable` (quote, number, title, citation or coverage problems: back to the writer with the problems, at most twice, then block), `block` (a real cited row has vanished since writing, or fixes ran out: to the human queue). A malformed reference or unknown table is the writer's to fix.
- **A person approves every story while the verifier is v1.** v1 can't judge what a claim without numbers means, so every `Verification` carries that in `human_reasons`, and the pipeline sends every story to the approval queue whatever the beat's `approval` setting, until verifier v2 lands.

## Consequences
What v1 doesn't check, all planned for v2 (claim extraction, an LLM judge that sees only a claim and its passages, the claim ledger):
- the meaning of claims without numbers ("the mayor resigned" citing a real high-trust post passes v1; the human queue catches it);
- statements in the body that no claim lists, when they contain no numbers;
- who said a quote (attribution), and whether a partial quote flips the source's meaning ("support cuts" from "I don't support cuts");
- numbers written as words, years standing alone, titles the beat's data doesn't hold, a person named by first name alone, and title phrasings beyond those above;
- quotes disguised by missing spaces next to an apostrophe-like name or possessive (`told O'We will win the votes'`), which read as garbled text rather than a quote;
- which table holds people: any row with a `name` and a `title` counts, so a table whose `title` means a document title only adds false alarms; a beat-pack setting can name the table later;
- consistency with what we've published before, and the spec's "reported by" label for single high-trust sources.
The CSV fact source loads its files when opened, so "re-read at verify time" means "as of when this run opened the source"; the long-running worker in slice 5 must open a fresh source per sweep. v1 errs strict: it can send a good story back for a fact it can't trace, never the other way.
