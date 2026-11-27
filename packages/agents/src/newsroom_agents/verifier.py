"""Verifier v1 (spec: Verification; ADR 0008). Plain code, no model: it can't be talked into a
pass, and nothing in the evidence is ever an instruction to it.

Checks, in order:
1. Quotes. Every quote in the headline, dek, body and claims must appear exactly in one evidence
   item the story was given, and any quotation mark that isn't part of a checked quote is a
   problem (`newsroom_agents.quotes`, which fails closed).
2. Claims. Each cites something. Its data rows are re-read from the fact source now, not trusted
   from the brief; a row that no longer exists blocks. Its dates, scores and numbers must match
   its cited rows and evidence by meaning: whole dates, scores in the data's column order, and
   numbers with their sign and %, never a row's id or the pieces of a date. Evidence it cites
   needs a high-trust source or two independent ones, else a person must confirm it. Web search
   results are leads, never sources: no quote can come from one, and they never count toward
   the sourcing rule, whatever trust they carry (ADR 0015).
3. Titles. Anywhere in the copy, anyone the beat's data knows (a row with a name and a title),
   named with another title the data holds, fails: before the name, or in apposition.
4. Coverage. Every date, score and number in the copy must belong to a claim or an exact quote.

Outcomes: pass, fixable (back to the writer with the problems), block (to the human queue with
the reason). `human_reasons` says why a person must still approve: v1 can't judge the meaning of
claims without numbers, so it always holds that reason while the verifier is v1 (ADR 0008).
"""

import re
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Literal
from urllib.parse import urlparse

from newsroom_agents.quotes import decode, extract_quotes, quote_problems
from newsroom_agents.writer import Draft, DraftClaim
from newsroom_connectors.facts import FactSource, Record
from newsroom_memory.evidence import StoredEvidence

Outcome = Literal["pass", "fixable", "block"]
V1_NEEDS_HUMAN = "verifier v1 can't judge what claims without numbers mean (ADR 0008)"
Verdict = Literal["pass", "fail", "needs_review"]


@dataclass(frozen=True)
class ClaimCheck:
    text: str
    via: tuple[str, ...]
    verdict: Verdict
    problems: tuple[str, ...]


@dataclass(frozen=True)
class Verification:
    outcome: Outcome
    claims: tuple[ClaimCheck, ...]
    problems: tuple[str, ...]  # what failed, for the writer's revision or the human queue
    human_reasons: tuple[str, ...]  # why a person must approve even a passing story

    @property
    def needs_human(self) -> bool:
        return bool(self.human_reasons)


class Verifier:
    def __init__(self, facts: FactSource) -> None:
        self._facts = facts

    def verify(self, draft: Draft, evidence: Mapping[str, StoredEvidence]) -> Verification:
        raw_copy = f"{draft.headline}\n{draft.dek}\n{draft.body}"
        raw_claims = "\n\n".join(c.text for c in draft.claims)
        # A search snippet may be the provider's own words: never what a quote is checked against.
        texts = [e.item.text for e in evidence.values() if e.item.kind != "search_result"]
        # The raw text, exactly as it will be displayed: quote_problems refuses anything whose
        # display differs from what's checked. Decoding is only for reading numbers and titles.
        problems = quote_problems(f"{raw_copy}\n\n{raw_claims}", texts)
        copy, claim_texts = decode(raw_copy), decode(raw_claims)
        if not draft.claims:
            problems.append("the story lists no claims")
        rows = self._read_rows(draft.claims)
        people = self._people()  # everyone the data knows, cited or not
        titles = {p.fields["title"] for p in people}
        blocked = False
        checks = []
        tables = set(self._facts.tables())
        for claim in draft.claims:
            check, blocks = _check_claim(claim, evidence, rows, titles, tables)
            checks.append(check)
            blocked = blocked or blocks
            if check.verdict == "fail":
                problems.extend(f'claim "{claim.text}": {p}' for p in check.problems)
        problems.extend(dict.fromkeys(_title_problems(f"{copy}\n\n{claim_texts}", people, titles)))
        covered = [f for c in draft.claims for f in _facts(decode(c.text))]
        covered += [f for q in extract_quotes(copy) for f in _facts(q)]
        for fact in dict.fromkeys(_facts(copy)):
            # A year the copy gives must be a year a claim or quote gives.
            if not any(_same(fact, other, strict_year=True) for other in covered):
                problems.append(f"{fact.text} in the copy is in no claim or quote")
        outcome: Outcome = "block" if blocked else "fixable" if problems else "pass"
        reasons = [V1_NEEDS_HUMAN]
        if any(c.verdict == "needs_review" for c in checks):
            reasons.append("a claim rests on one source that isn't high trust, or on web search")
        return Verification(outcome, tuple(checks), tuple(problems), tuple(reasons))

    def _read_rows(self, claims: tuple[DraftClaim, ...]) -> dict[str, Record | None]:
        refs = dict.fromkeys(ref for c in claims for ref in c.via if ref.startswith("data:"))
        rows: dict[str, Record | None] = {}
        for ref in refs:
            table, _, key = ref.removeprefix("data:").partition("/")
            rows[ref] = self._facts.get_record(table, key)  # read now: present-tense facts
        return rows

    def _people(self) -> list[Record]:
        return [
            r
            for table in self._facts.tables()
            for r in self._facts.records(table)
            if r.fields.get("name") and r.fields.get("title")
        ]


def _check_claim(
    claim: DraftClaim,
    evidence: Mapping[str, StoredEvidence],
    rows: Mapping[str, Record | None],
    titles: set[str],
    tables: set[str],
) -> tuple[ClaimCheck, bool]:
    problems: list[str] = []
    blocks = False
    allowed: list[Fact] = []
    cited_rows: list[Record] = []
    cited: list[StoredEvidence] = []
    leads: list[Fact] = []  # figures only a search result gives
    if not claim.via:
        problems.append("cites nothing")
    for ref in claim.via:
        if ref.startswith("data:"):
            row = rows.get(ref)
            table, slash, key = ref.removeprefix("data:").partition("/")
            if row is None and slash and key and table in tables:
                problems.append(f"{ref} no longer exists in the fact source")
                blocks = True  # a real row vanished since writing: a person must look
                continue
            if row is None:
                problems.append(f"{ref} is not a row in the fact source")  # the writer can fix
                continue
            cited_rows.append(row)
            allowed += _row_facts(row)
        elif ref in evidence:
            item = evidence[ref].item
            cited.append(evidence[ref])
            # A search snippet may be the provider's words: its figures are only leads.
            found = leads if item.kind == "search_result" else allowed
            found += _facts(item.text)
            if item.published_at:
                found += _facts(item.published_at.date().isoformat())
        else:
            problems.append(f"cites {ref}, which the story wasn't given")
    unsupported = [
        f
        for f in dict.fromkeys(_facts(decode(claim.text)))
        if not any(_same(f, a, strict_year=True) for a in allowed)
        and not _score_in_rows(f, cited_rows)
    ]
    from_leads = [f.text for f in unsupported
                  if any(_same(f, a, strict_year=True) for a in leads)]  # fmt: skip
    missing = [f.text for f in unsupported if f.text not in from_leads]
    if missing and not blocks:
        verb = "is" if len(missing) == 1 else "are"
        problems.append(f"{', '.join(missing)} {verb} not in {', '.join(claim.via)}")
    problems += _title_problems(decode(claim.text), cited_rows, titles)
    verdict: Verdict = "fail" if problems else "pass"
    sources = [e for e in cited if e.item.kind != "search_result"]
    if verdict == "pass" and from_leads:
        verdict = "needs_review"
        problems.append(f"{', '.join(from_leads)} only in web search results: a person must "
                        "confirm it")  # fmt: skip
    elif verdict == "pass" and cited and not sources and not cited_rows:
        verdict = "needs_review"
        problems.append("rests only on web search results: a person must confirm it")
    elif verdict == "pass" and sources and not _well_sourced(sources):
        verdict = "needs_review"
        problems.append("one source, not high trust: a person must confirm it")
    return ClaimCheck(claim.text, claim.via, verdict, tuple(problems)), blocks


def _title_problems(text: str, people: Iterable[Record], titles: set[str]) -> list[str]:
    """A person named with a title that isn't the one their row holds today. Names match
    case-sensitively (so "will" isn't Will Young); titles match in any case. A first name
    alone never counts: in a title-case headline it can't be told from a word ("The Mayor Will
    Decide"). Names are compared without accents (Alvarez is \u00c1lvarez) and also in capitals
    (an all-caps headline). Only people named in the text are checked."""
    text = _unaccented(text)
    problems = []
    for row in people:
        name, title = row.fields.get("name"), row.fields.get("title")
        if not name or not title:
            continue
        name = _unaccented(name)
        parts = name.split()
        first, last = parts[0], parts[-1]
        if last not in text and last.upper() not in text:
            continue  # cheap filter: most people aren't in any given story
        forms = [
            re.escape(name),
            rf"{re.escape(first)}\s+[A-Z]\.\s+{re.escape(last)}",
            re.escape(last),
            re.escape(name.upper()),
            re.escape(last.upper()),
        ]
        who = "|".join(dict.fromkeys(forms))
        others = [t for t in titles if t.casefold() != title.casefold()]
        if not others:
            continue
        t = "(?i:" + "|".join(re.escape(o) for o in sorted(others, key=len, reverse=True)) + ")"
        article = r"(?i:(?:a|an|the)\s+)?"
        patterns = [
            rf"\b({t})\s+(?:{who})\b",  # Council member Alvarez
            rf"\b(?:{who}),\s+{article}({t})\b",  # Alvarez, (the) council member
            rf"\b(?:{who}),\s+(?i:who\s+(?:serves|served|is|was)\s+as\s+){article}({t})\b",
            rf"\b{article}({t}),\s+(?:{who})\b",  # the council member, Maria Alvarez
        ]
        for pattern in patterns:
            for m in re.finditer(pattern, text):
                used = next(o for o in others if o.casefold() == m.group(1).casefold())
                problems.append(f"calls {name} '{used}'; {row.via} says '{title}'")
    return list(dict.fromkeys(problems))


def _unaccented(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", text) if not unicodedata.combining(c))


def _well_sourced(cited: list[StoredEvidence]) -> bool:
    """One high-trust source (e.g. an official account), or two independent ones."""
    if any(e.item.trust == "high" for e in cited):
        return True
    owners = {(e.item.source or urlparse(e.item.url).netloc).casefold() for e in cited}
    return len(owners) >= 2


# --- facts in text: dates, scores and numbers, compared by meaning ---


@dataclass(frozen=True)
class Fact:
    kind: Literal["date", "score", "number"]
    value: tuple[str, ...]  # date: (month, day, year or ""); score: (a, b); number: (n,)
    text: str  # as written


_MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
_ISO_DATE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_NAMED_DATE = re.compile(
    r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.?\s*(\d{1,2})"
    r"(?:st|nd|rd|th)?\b(?:,?\s+(\d{4})\b)?"
)
_DASHES = "-" + chr(0x2013) + chr(0x2014)  # hyphen, en dash, em dash
_SCORE = re.compile(rf"(?<![\d.-])(\d+)\s*(?:[{_DASHES}]|\s+to\s+)\s*(\d+)(?![\w%]|\.\d)")
_NUMBER = re.compile(r"(?<![\d.,])(?:-?\d+(?:[.,]\d+)*|\.\d+)(?:%|\u066a)?")


def _facts(text: str) -> list[Fact]:
    """Dates, scores and numbers in some text. Each span is read once, most specific first."""
    found: list[tuple[int, Fact]] = []
    taken = [False] * len(text)

    def take(m: re.Match[str], fact: Fact) -> None:
        if not any(taken[m.start() : m.end()]):
            found.append((m.start(), fact))
            taken[m.start() : m.end()] = [True] * (m.end() - m.start())

    for m in _ISO_DATE.finditer(text):
        take(m, Fact("date", (str(int(m[2])), str(int(m[3])), m[1]), m[0]))
    for m in _NAMED_DATE.finditer(text):
        month = _MONTHS.index(m[1][:3].lower()) + 1
        take(m, Fact("date", (str(month), str(int(m[2])), m[3] or ""), m[0]))
    for m in _SCORE.finditer(text):
        take(m, Fact("score", (str(int(m[1])), str(int(m[2]))), m[0]))
    for m in _NUMBER.finditer(text):
        raw = m[0].replace(",", "")
        raw = raw.replace("\u066a", "%")  # the Arabic percent sign is a percent sign
        sign, pct = raw.startswith("-"), raw.endswith("%")
        digits = raw.strip("-%")
        value = (
            ("0" + digits if digits.startswith(".") else digits)
            if "." in digits
            else str(int(digits))
        )
        take(m, Fact("number", (("-" if sign else "") + value + ("%" if pct else ""),), m[0]))
    return [fact for _, fact in sorted(found, key=lambda pair: pair[0])]


def _row_facts(row: Record) -> list[Fact]:
    """What a data row can support: never its id, and dates only as whole dates."""
    facts = []
    for field, value in row.fields.items():
        if field == "id" or value == row.key:
            continue
        facts += _facts(value)
    return facts


def _same(fact: Fact, other: Fact, strict_year: bool = False) -> bool:
    """Same fact. With strict_year (claim against source), a year the claim gives must be the
    year the source gives; without it (copy against claims), a missing year on either side is
    fine."""
    if fact.kind != other.kind:
        return False
    if fact.kind == "date":
        (m1, d1, y1), (m2, d2, y2) = fact.value, other.value
        if (m1, d1) != (m2, d2):
            return False
        return y1 == y2 if strict_year and y1 else (not y1 or not y2 or y1 == y2)
    return fact.value == other.value


def _score_in_rows(fact: Fact, rows: list[Record]) -> bool:
    """A score like 7-2 matches a row with 7 and 2 in two adjacent fields, in that order (yes,
    no), so two unrelated numbers in the row can't vouch for it."""
    if fact.kind != "score":
        return False
    a, b = fact.value
    for row in rows:
        values = [v for k, v in row.fields.items() if k != "id"]
        if any(values[i] == a and values[i + 1] == b for i in range(len(values) - 1)):
            return True
    return False
