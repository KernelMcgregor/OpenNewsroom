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
   the sourcing rule, whatever trust they carry (ADR 0015). Low-trust posts never count as an
   independent source either (ADR 0027).
3. Titles. Anywhere in the copy, anyone the beat's data knows (a row with a name and a title),
   named with another title the data holds, fails: before the name, or in apposition.
4. Coverage. Every date, score and number in the copy must belong to a claim or an exact quote.
   Database answers (q_ ids, ADR 0071) are read again from the owner's database before checking,
   like data rows: a claim's numbers must be in what the answer holds now; one whose rows changed
   since writing goes back to the writer; one that can't be read now blocks for a person; and
   one resting on an unconfirmed meaning, a model's output or a changed schema needs a person.

5. Judged (v2, ADR 0016), when the verifier has a claim judge: every claim the code checks
   passed goes to a separate model call that sees only the claim and the passages it cites. A
   claim needs a passage that supports it, with an exact span, and no contradicting passage as
   new as its newest support. The judge can only fail claims; it never passes one the code failed.
   The sourcing rule then runs again on what the judge found supports the claim, so a citation
   it found silent never counts as a source (ADR 0027).

Outcomes: pass, fixable (back to the writer with the problems), block (to the human queue with
the reason). `human_reasons` says why a person should look. A person approves every story unless
the beat turns the publish gate on (ADR 0022), and then only a fully checked story whose only
reason is the standard note (`auto_publishable`) may publish alone.
"""

import re
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from types import MappingProxyType
from typing import Literal
from urllib.parse import urlparse

from newsroom_agents.articles import site
from newsroom_agents.claim_judge import ClaimJudge, Judgement, Passage, span_rows
from newsroom_agents.copying import copied
from newsroom_agents.extractor import ClaimExtractor
from newsroom_agents.models import ModelError, ModelUnavailable
from newsroom_agents.quotes import decode, extract_quotes, quote_problems
from newsroom_agents.writer import Draft, DraftClaim
from newsroom_connectors.facts import FactSource, Record
from newsroom_memory.evidence import StoredEvidence

Outcome = Literal["pass", "fixable", "block"]
V1_NEEDS_HUMAN = "verifier v1 can't judge what claims without numbers mean (ADR 0008)"
JUDGED_NEEDS_HUMAN = (
    "claims were judged against their sources (ADRs 0016, 0017); a person approves unless "
    "the beat lets clean stories publish alone (ADR 0022)"
)
Verdict = Literal["pass", "fail", "needs_review"]
_NEWEST = datetime.max.replace(tzinfo=UTC)
_OLDEST = datetime.min.replace(tzinfo=UTC)
_SOURCING = ("not high trust", "web search")  # the sourcing rule's needs_review problems


@dataclass(frozen=True)
class Answer:
    """A database answer a claim cites (ADR 0071), read again now by the caller, through the
    beat's own policy-bound runner. Values are the owner's data: read as data, never as
    instructions, here or by the claim judge."""

    ref: str  # q_<16 hex>
    columns: tuple[str, ...]
    rows: tuple[tuple[str, ...], ...]  # as read now, each value as text
    # Its rows differ from when the story was last checked. A claim is checked against what
    # the answer holds now: one whose figures moved fails, as a changed data row does; one that
    # code can't hold to the rows (a name, a status) needs a person to confirm it still holds.
    changed: bool = False
    review: tuple[str, ...] = ()  # why a person must confirm a claim resting on it
    gone: str = ""  # why it can't be read now
    rows_hash: str = ""  # of what it holds now, to keep with the story
    scope: str = ""  # which rows it covers (its filters, order and limit), for the judge

    def record(self) -> Record:
        """The answer as one data row for the checks: each value under its row and column."""
        fields = {f"{n}.{c}" if len(self.rows) > 1 else c: str(v)
                  for n, row in enumerate(self.rows, 1)
                  for c, v in zip(self.columns, row, strict=False)}  # fmt: skip
        return AnswerRecord(ANSWER, self.ref, MappingProxyType(fields), self.scope, self.rows_hash)


@dataclass(frozen=True)
class AnswerRecord(Record):
    scope: str = ""  # which rows the answer covers: shown to the judge beside it
    rows_hash: str = ""  # of the rows it holds


ANSWER = "database answer"  # a Record's table, for an answer read as a row


def answer_text(row: Record) -> str:
    """A database answer for a judge to read: each of its rows on one line ("title: Transit
    budget; result: passed"), so a span can hold a row's facts together. An empty value is
    said, never dropped: "nothing matched" isn't "not asked"."""
    return "\n".join(answer_rows(row))


def answer_rows(row: Record) -> list[str]:
    """Each of a database answer's rows as the judge reads it, in order (a value may itself
    hold a line break)."""
    lines: dict[str, list[str]] = {}
    for field, value in row.fields.items():
        value = value or "(empty)"
        number, dot, column = field.partition(".")
        key, name = (number, column) if dot and number.isdigit() else ("1", field)
        lines.setdefault(key, []).append(f"{name}: {value}")
    return ["; ".join(parts) for parts in lines.values()]


def answer_header(row: Record) -> str:
    """What a database answer is, for the judge: read now, and which rows it covers, so a count
    of some rows never reads as a count of all of them."""
    header = f"{ANSWER} {row.key}, read from the owner's database now"
    scope = row.scope if isinstance(row, AnswerRecord) else ""
    return f"{header}; it covers {scope}: nothing outside them" if scope else header


def answer_passage(row: Record) -> Passage:
    """A database answer as the judge reads it: its header, with which rows it covers, kept
    whole (the checker refuses a query whose scope wouldn't fit), never quotable."""
    return Passage(row.key, answer_header(row), answer_text(row), None, about_chars=600)


ANSWER_NEEDS_HUMAN = "a claim rests on a database answer a person must confirm"


@dataclass(frozen=True)
class AnswerSpan:
    """What the claim judge's verdict on a claim rests on in a database answer: the exact span
    it quoted, and the answer's rows (counted from 1) that span covers, as read now. The
    owner's data: for the desk, never in a problem or a story file (ADR 0071)."""

    ref: str  # q_<16 hex>
    label: Literal["supports", "contradicts"]
    span: str
    rows: tuple[int, ...]
    rows_hash: str  # of the rows it was read against


@dataclass(frozen=True)
class ClaimCheck:
    text: str
    via: tuple[str, ...]
    verdict: Verdict
    problems: tuple[str, ...]
    supported_by: tuple[str, ...] = ()  # what the claim judge found supports it (ADR 0022)
    answer_spans: tuple[AnswerSpan, ...] = ()  # the judge's reading of each answer it cites


@dataclass(frozen=True)
class Verification:
    outcome: Outcome
    claims: tuple[ClaimCheck, ...]
    problems: tuple[str, ...]  # what failed, for the writer's revision or the human queue
    human_reasons: tuple[str, ...]  # why a person must approve even a passing story
    # Every v2 check was set up: the claim judge, statement extraction and consistency.
    fully_checked: bool = False
    # The passing claims rest on two or more independent sources, or on the beat's own data
    # (spec: nothing publishes on one source without a person).
    backed: bool = False

    @property
    def needs_human(self) -> bool:
        return bool(self.human_reasons)

    @property
    def auto_publishable(self) -> bool:
        """May this story publish without a person, if the beat allows it (ADR 0022)? Only a
        pass from every check, every claim passing, and no reason beyond the standard one: any
        doubt, flag or unjudged claim keeps it for a person."""
        return (
            self.fully_checked
            and self.backed
            and self.outcome == "pass"
            and bool(self.claims)
            and all(c.verdict == "pass" for c in self.claims)
            and self.human_reasons == (JUDGED_NEEDS_HUMAN,)
        )


class Verifier:
    def __init__(
        self,
        facts: FactSource,
        judge: ClaimJudge | None = None,
        extractor: ClaimExtractor | None = None,
        consistency: ClaimJudge | None = None,
        examples: str = "",
    ) -> None:
        self._facts = facts
        self._examples = examples  # the voice's example articles: never to reach a story (ADR 0055)
        self._judge = judge
        self._extractor = extractor  # used only with a judge
        self._consistency = consistency  # compares claims with what we published (ADR 0018)
        # Across revisions: keyed by the earlier claims' text too, so a corrected one is re-read.
        self._compared: dict[tuple[str, tuple[tuple[str, str], ...]], list[str]] = {}

    def verify(
        self,
        draft: Draft,
        evidence: Mapping[str, StoredEvidence],
        records: Iterable[str] = (),
        past: Sequence[Passage] = (),
        answers: Mapping[str, Answer] | None = None,
        background: frozenset[str] = frozenset(),
    ) -> Verification:
        """`records`: data rows the writer was given (data:<table>/<key>), re-read now; the copy's
        statements are judged against them as well as against what the claims cite. `past`: the
        claims of stories we published on the same subject (ADR 0018); a new claim they
        contradict is flagged for the approver as a possible correction or update.
        `background`: evidence ids from memory (ADR 0077), checked like the rest but never
        counted toward backing the story."""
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
        answers = answers or {}
        rows = self._read_rows(draft.claims)
        for ref in dict.fromkeys(r for c in draft.claims for r in c.via if r.startswith("q_")):
            got = answers.get(ref)
            rows[ref] = got.record() if got is not None and not got.gone else None
        problems.extend(self._copied(draft, evidence, rows))
        people = self._people()  # everyone the data knows, cited or not
        titles = {p.fields["title"] for p in people}
        blocked = False
        checks = []
        tables = set(self._facts.tables())
        for claim in draft.claims:
            check, blocks = _check_claim(claim, evidence, rows, titles, tables, answers, background)
            checks.append(check)
            blocked = blocked or blocks
            if check.verdict == "fail":
                problems.extend(f'claim "{claim.text}": {p}' for p in check.problems)
        judge_failed = judged_any = False
        if self._judge is not None:
            for i, claim in enumerate(draft.claims):
                if checks[i].verdict == "fail":
                    continue  # the judge never sees a claim the code failed
                checks[i], unusable = _judged(
                    self._judge, claim, checks[i], evidence, rows, background
                )
                judge_failed = judge_failed or unusable
                judged_any = judged_any or not unusable
                if checks[i].verdict == "fail":
                    problems.extend(f'claim "{claim.text}": {p}' for p in checks[i].problems)
        doubts: list[str] = []
        supported: list[str] = []  # statements in the copy that passed the judge
        if self._judge is not None and self._extractor is not None:
            given = self._read_refs([r for r in records if r not in rows])
            every_row = {**rows, **given}
            refs = [*evidence, *(r for r, row in every_row.items() if row)]
            pool = _passages(refs, evidence, every_row)
            found, doubts, supported = _statements(self._judge, self._extractor, raw_copy, pool)
            problems.extend(found)
        # A hard-blocked story is compared too (#300): a person may approve it over the block,
        # and its passing claims then become facts that can close older ones (ADR 0074)
        if self._consistency is not None and past:
            texts = [c.text for c, check in zip(draft.claims, checks, strict=True)
                     if check.verdict != "fail"]  # fmt: skip
            for text in dict.fromkeys([*texts, *supported]):
                key = (text, tuple((p.id, p.text) for p in past))
                if key not in self._compared:
                    self._compared[key] = _consistency(self._consistency, text, list(past))
                doubts += self._compared[key]
        problems.extend(dict.fromkeys(_title_problems(f"{copy}\n\n{claim_texts}", people, titles)))
        covered = [f for c in draft.claims for f in _facts(decode(c.text))]
        covered += [f for q in extract_quotes(copy) for f in _facts(q)]
        for fact in dict.fromkeys(_facts(copy)):
            # A year the copy gives must be a year a claim or quote gives.
            if not any(_same(fact, other, strict_year=True) for other in covered):
                problems.append(f"{fact.text} in the copy is in no claim or quote")
        outcome: Outcome = "block" if blocked else "fixable" if problems else "pass"
        reasons = [JUDGED_NEEDS_HUMAN if judged_any else V1_NEEDS_HUMAN, *doubts]
        if any(c.verdict == "needs_review" and any(p in q for q in c.problems for p in _SOURCING)
               for c in checks):  # fmt: skip
            reasons.append("a claim rests on one source that isn't high trust, or on web search")
        if judge_failed:
            reasons.append("the claim judge couldn't judge a claim: a person must check it")
        if any(c.verdict == "needs_review" and any(r.startswith("q_") and answers.get(r)
               and answers[r].review for r in c.via) for c in checks):  # fmt: skip
            reasons.append(ANSWER_NEEDS_HUMAN)
        full = None not in (self._judge, self._extractor, self._consistency)
        backed = _backed(checks, evidence, rows, background)
        return Verification(outcome, tuple(checks), tuple(problems), tuple(reasons), full, backed)

    def _copied(
        self,
        draft: Draft,
        evidence: Mapping[str, StoredEvidence],
        rows: Mapping[str, Record | None],
    ) -> list[str]:
        """The copy guard (ADR 0055): no run of the voice's example articles in the copy or its
        claims. What a claim cites can excuse a run, as the source's own words: evidence above
        low trust, and data rows. Each part is checked alone, so no run spans two of them."""
        if not self._examples.strip():
            return []
        refs = {r for c in draft.claims for r in c.via}
        cited = [e.item.text for r, e in evidence.items() if r in refs and e.item.trust != "low"]
        cited += [str(value) for r, row in rows.items() if r in refs and row is not None
                  for value in row.fields.values()]  # each field alone  # fmt: skip
        parts = [draft.headline, draft.dek, draft.body, *(c.text for c in draft.claims)]
        found = dict.fromkeys(s for part in parts for s in copied(part, self._examples, cited))
        return [f'the copy repeats "{s}" from the voice\'s example articles: say it in the'
                " story's own words" for s in found]  # fmt: skip

    def _read_rows(self, claims: tuple[DraftClaim, ...]) -> dict[str, Record | None]:
        return self._read_refs([ref for c in claims for ref in c.via])

    def _read_refs(self, refs_in: Iterable[str]) -> dict[str, Record | None]:
        refs = dict.fromkeys(ref for ref in refs_in if ref.startswith("data:"))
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


def _judged(
    judge: ClaimJudge,
    claim: DraftClaim,
    check: ClaimCheck,
    evidence: Mapping[str, StoredEvidence],
    rows: Mapping[str, Record | None],
    background: frozenset[str] = frozenset(),
) -> tuple[ClaimCheck, bool]:
    """The check after the claim judge. Returns it and whether the judge's answer was
    unusable. An outage (ModelUnavailable) propagates: the run stops, nothing is judged."""
    passages = _passages(claim.via, evidence, rows)
    if not passages:
        return check, False  # only web search: already needs a person
    try:
        problems, doubt, supporters, judgement = _assess(judge, claim.text, passages)
    except ModelUnavailable:  # an outage or a spent budget: stop, judge nothing
        raise
    except ModelError:
        problem = "the claim judge's answer was unusable: a person must confirm it"
        verdict: Verdict = "needs_review"
        return ClaimCheck(check.text, check.via, verdict, (*check.problems, problem)), True
    spans = _answer_spans(judgement, rows)
    if problems:  # proven failures fail the claim, whatever else the judge said
        return ClaimCheck(check.text, check.via, "fail", (*check.problems, *problems),
                          answer_spans=spans), False  # fmt: skip
    if doubt:
        return ClaimCheck(check.text, check.via, "needs_review", (*check.problems, doubt),
                          answer_spans=spans), True  # fmt: skip
    # The sourcing rule again, on what the judge found supports the claim: a citation it found
    # silent is no source, so padding a claim with a second outlet doesn't make it two.
    backing = [evidence[ref] for ref in supporters
               if ref in evidence and evidence[ref].item.kind != "search_result"]  # fmt: skip
    if check.verdict == "pass" and backing and not _well_sourced(backing, background):
        problem = "one source, not high trust: a person must confirm it"
        return ClaimCheck(check.text, check.via, "needs_review", (*check.problems, problem),
                          supporters, spans), False  # fmt: skip
    return replace(check, supported_by=supporters, answer_spans=spans), False


def _answer_spans(
    judgement: Judgement, rows: Mapping[str, Record | None]
) -> tuple[AnswerSpan, ...]:
    """The judge's span on each database answer it supported or contradicted from, with the
    rows that span covers. The judge keeps only a span its passage holds."""
    kept = []
    for lab in judgement.labels:
        row = rows.get(lab.id)
        if not isinstance(row, AnswerRecord) or lab.label not in ("supports", "contradicts"):
            continue
        kept.append(AnswerSpan(lab.id, lab.label, lab.span, span_rows(answer_rows(row), lab.span),
                               row.rows_hash))  # fmt: skip
    return tuple(kept)


def _consistency(judge: ClaimJudge, claim: str, past: list[Passage]) -> list[str]:
    """Flags for the approver where a new claim contradicts a claim we published (ADR 0018).
    News changes, so this isn't the writer's to fix: a person decides whether the new story
    needs a correction or update note."""
    try:
        judgement = judge.judge(claim, past)
    except ModelUnavailable:
        raise
    except ModelError:
        return [f'the consistency judge couldn\'t compare "{claim[:80]}" with our earlier stories: '
                "a person must check it against them"]  # fmt: skip
    flags = []
    for lab in judgement.labels:
        if lab.label == "contradicts":
            story = lab.id.split("#", 1)[0]
            said = f'claim "{claim[:80]}" contradicts our story {story}: "{lab.span[:80]}"'
            flags.append(f"{said}. If the news changed, say so; if we were wrong, run a correction")
    for ref in judgement.unproven:
        flags.append(f'claim "{claim[:80]}" may contradict our story {ref.split("#", 1)[0]}: '
                     "a person must compare them")  # fmt: skip
    return flags


def _statements(
    judge: ClaimJudge, extractor: ClaimExtractor, copy: str, pool: list[Passage]
) -> tuple[list[str], list[str], list[str]]:
    """Every factual statement in the copy, judged against the story's own sources (ADR 0017).
    Returns problems for the writer, doubts for the person who approves, and the statements
    that passed (compared with our earlier coverage next, ADR 0018)."""
    try:
        extraction = extractor.extract(copy)
    except ModelUnavailable:
        raise
    except ModelError:
        unusable = "the claim extractor's answer was unusable: a person must check every statement"
        return [], [unusable], []
    doubts = [f"the claim extractor {'; '.join(extraction.gaps[:3])}: a person must check "
              "the copy"] if extraction.gaps else []  # fmt: skip
    if not pool:
        doubts.append("statements in the copy weren't judged: the story has no evidence or data "
                      "rows to check them against")  # fmt: skip
        return [], doubts, []
    problems, passed = [], []
    for statement in extraction.statements:
        try:
            found, doubt, _, _ = _assess(judge, statement.text, pool)
        except ModelUnavailable:
            raise
        except ModelError:
            doubts.append(f'the claim judge couldn\'t judge "{statement.sentence[:80]}"')
            continue
        found = [p.replace("nothing it cites supports it", "nothing the story cites supports it")
                 for p in found]  # fmt: skip
        said = f'the copy says "{statement.sentence[:120]}" ({statement.text[:120]})'
        problems += [f"{said}: {p}" for p in found]
        if doubt and not found:
            doubts.append(f'"{statement.sentence[:80]}": {doubt}')
        elif not found:
            passed.append(statement.text)
    return problems, doubts, passed


def _passages(
    refs: Iterable[str], evidence: Mapping[str, StoredEvidence], rows: Mapping[str, Record | None]
) -> list[Passage]:
    """What a judge may read: data rows and evidence, never web search results (ADR 0015)."""
    passages = []
    for ref in dict.fromkeys(refs):
        row = rows.get(ref)
        if row is not None and row.table == ANSWER:
            passages.append(answer_passage(row))
        elif row is not None:
            text = "\n".join(f"{k}: {v}" for k, v in row.fields.items() if v and k != "id")
            passages.append(Passage(ref, f"data row {row.table}/{row.key}", text, None))
        elif ref in evidence and evidence[ref].item.kind != "search_result":
            item = evidence[ref].item
            when = item.published_at.date().isoformat() if item.published_at else "undated"
            header = f"{item.kind} from {item.source or 'unknown'}, {when}"
            trusted = item.kind == "x_post"  # its handle and date come from X, not its own text
            passages.append(Passage(ref, header, item.text, item.published_at, trusted))
    return passages


def _assess(
    judge: ClaimJudge, text: str, passages: list[Passage]
) -> tuple[list[str], str, tuple[str, ...], Judgement]:
    """The judge's proven problems with `text`, and a doubt a person must settle ("" if none).
    Raises ModelError when the answer is unusable."""
    judgement = judge.judge(text, passages)
    # Data rows are current. Undated evidence is as old as can be when it supports, and as
    # new as can be when it contradicts: it never outranks a dated passage in its favour.
    rows_now = {p.id for p in passages if p.published is None
                and (p.id.startswith("data:") or p.id.startswith("q_"))}  # fmt: skip
    published = {p.id: p.published for p in passages}

    def age(ref: str, supporting: bool) -> datetime:
        if ref in rows_now:
            return _NEWEST
        return published[ref] or (_OLDEST if supporting else _NEWEST)

    labels = judgement.labels
    supported = [age(lab.id, True) for lab in labels if lab.label == "supports"]
    latest = max(supported) if supported else None
    problems = [] if supported else ["nothing it cites supports it"]
    for lab in labels:
        # A contradiction older than the newest support is history the support replaced
        # (a vote moved, then moved again).
        if lab.label == "contradicts" and (latest is None or age(lab.id, False) >= latest):
            # A database answer's span is the owner's data, and problems are kept with the
            # story: it's named, never quoted (ADR 0071).
            said = "" if lab.id.startswith("q_") else f': "{lab.span}"'
            problems.append(f"{lab.id} contradicts it{said}")
    doubt = ""
    if judgement.unproven:
        doubt = (f"the claim judge said {', '.join(judgement.unproven)} contradicts it but "
                 "couldn't show where: a person must confirm it")  # fmt: skip
    supporters = tuple(lab.id for lab in labels if lab.label == "supports")
    return problems, doubt, supporters, judgement


def _check_claim(
    claim: DraftClaim,
    evidence: Mapping[str, StoredEvidence],
    rows: Mapping[str, Record | None],
    titles: set[str],
    tables: set[str],
    answers: Mapping[str, Answer] | None = None,
    background: frozenset[str] = frozenset(),
) -> tuple[ClaimCheck, bool]:
    answers = answers or {}
    problems: list[str] = []
    review: list[str] = []  # why a person must confirm what a database answer says
    blocks = False
    allowed: list[Fact] = []
    cited_rows: list[Record] = []
    cited: list[StoredEvidence] = []
    leads: list[Fact] = []  # figures only a search result gives
    if not claim.via:
        problems.append("cites nothing")
    for ref in claim.via:
        if ref.startswith("q_"):
            given = answers.get(ref)
            if given is None:
                problems.append(f"cites {ref}, which the story wasn't given")
                continue
            if given.gone:
                problems.append(f"{ref} can't be read now: {given.gone}")
                blocks = True  # the owner's data, or their choices, moved under it: a person
                continue
            row = rows.get(ref)
            if row is not None:
                cited_rows.append(row)
                allowed += _row_facts(row)
            review += [f"{ref}: {r}" for r in given.review]
            if given.changed:
                review.append(f"{ref} changed since it was last checked: a person must confirm "
                              "the claim still holds")  # fmt: skip
        elif ref.startswith("data:"):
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
    # A database answer's values are the owner's data: never quoted into a problem, which is
    # kept with the story; a title it contradicts is named, its own value left unsaid.
    problems += _title_problems(decode(claim.text),
                                [r for r in cited_rows if r.table != ANSWER], titles)  # fmt: skip
    problems += _title_problems(decode(claim.text),
                                [r for r in cited_rows if r.table == ANSWER], titles,
                                quiet=True)  # fmt: skip
    verdict: Verdict = "fail" if problems else "pass"
    sources = [e for e in cited if e.item.kind != "search_result"]
    if verdict == "pass" and from_leads:
        verdict = "needs_review"
        problems.append(f"{', '.join(from_leads)} only in web search results: a person must "
                        "confirm it")  # fmt: skip
    elif verdict == "pass" and cited and not sources and not cited_rows:
        verdict = "needs_review"
        problems.append("rests only on web search results: a person must confirm it")
    elif verdict == "pass" and sources and not _well_sourced(sources, background):
        verdict = "needs_review"
        problems.append("one source, not high trust: a person must confirm it")
    if verdict != "fail" and review:
        verdict = "needs_review"
        problems += review
    return ClaimCheck(claim.text, claim.via, verdict, tuple(problems)), blocks


def _title_problems(
    text: str, people: Iterable[Record], titles: set[str], quiet: bool = False
) -> list[str]:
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
                if quiet:  # a database answer: its value is the owner's data, never quoted
                    problems.append(f"calls {name} '{used}'; {row.key} says otherwise")
                else:
                    problems.append(f"calls {name} '{used}'; {row.via} says '{title}'")
    return list(dict.fromkeys(problems))


def _unaccented(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", text) if not unicodedata.combining(c))


def _backed(
    checks: list[ClaimCheck],
    evidence: Mapping[str, StoredEvidence],
    rows: Mapping[str, Record | None],
    background: frozenset[str] = frozenset(),
) -> bool:
    """Is the story backed (ADR 0022)? Counting only what the claim judge found supports each
    passing claim, never a citation it found silent: the claims' supporting sources span two or
    more independent owners, or every passing claim with a supporting source also has a
    supporting row of the beat's data. Counted per story, not per claim. Web search results
    never count (ADR 0015), nor does `background`, evidence from memory: what was true before
    the story never makes it better sourced (ADR 0077). Without a judge nothing is supported,
    so nothing is backed."""
    passing = [c for c in checks if c.verdict == "pass"]

    def sources(claim: ClaimCheck) -> list[StoredEvidence]:
        return [evidence[ref] for ref in claim.supported_by
                if ref in evidence and ref not in background
                and evidence[ref].item.kind != "search_result"
                and evidence[ref].item.trust != "low"]  # fmt: skip

    def memory_only(claim: ClaimCheck) -> bool:  # supported by memory and nothing else
        refs = [ref for ref in claim.supported_by if ref in evidence]
        return (bool(refs) and all(ref in background for ref in refs)
                and not any(rows.get(ref) is not None for ref in claim.supported_by))  # fmt: skip

    if any(memory_only(c) for c in passing):  # a claim only memory backs: never backed
        return False
    if count_owners(e for c in passing for e in sources(c)) >= 2:
        return True
    with_sources = [c for c in passing if sources(c)]
    return bool(with_sources) and all(
        any(rows.get(ref) is not None for ref in c.supported_by) for c in with_sources
    )


def owner(e: StoredEvidence) -> str:
    """Who stands behind a piece of evidence, for "independent" sources: an X account for a
    post, the website for anything else (ADR 0030). One outlet counts once, whatever name its
    feed gives it and whichever of its hosts a page is on."""
    if e.item.kind == "x_post" and e.item.source:
        return e.item.source.casefold()
    host = urlparse(e.item.url).hostname or ""
    return site(host) if host else (e.item.source or "").casefold()


def count_owners(items: Iterable[StoredEvidence]) -> int:
    """How many independent owners some evidence has (ADR 0030). Two items share an owner
    when they share a website or a feed's name for its outlet (an X post: its account), so one
    outlet counts once whether its feed links to two domains or its pages are stored under two
    names. Never less strict than either rule alone."""
    items = list(items)
    parent = list(range(len(items)))

    def root(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    first: dict[str, int] = {}
    for i, e in enumerate(items):
        keys = {f"owner:{owner(e)}"}
        if e.item.kind != "x_post" and e.item.source:
            keys.add(f"name:{' '.join(e.item.source.casefold().split())}")
        for key in keys:
            if key in first:
                parent[root(i)] = root(first[key])
            else:
                first[key] = i
    return len({root(i) for i in range(len(items))})


def _well_sourced(cited: list[StoredEvidence], background: frozenset[str] = frozenset()) -> bool:
    """One high-trust source (e.g. an official account), or two independent ones. Evidence
    from memory (`background`, ADR 0077) is neither: what was said before the story never
    makes a claim well sourced, so a claim resting on memory alone goes to a person."""
    if any(e.item.trust == "high" and e.id not in background for e in cited):
        return True
    # A low-trust post is a lead (spec: tweets are leads; ADR 0026): echoing a claim doesn't
    # make it a second source.
    return count_owners(e for e in cited
                        if e.item.trust != "low" and e.id not in background) >= 2  # fmt: skip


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


def facts_in(text: str) -> list[Fact]:
    """The dates, scores and numbers in some text, as the verifier reads them: for code that
    compares what text says with what we said (change detection, ADR 0079)."""
    return _facts(text)


def same_fact(fact: Fact, other: Fact) -> bool:
    """The same date, score or number, as the verifier compares them (a missing year matches
    any year)."""
    return _same(fact, other)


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
