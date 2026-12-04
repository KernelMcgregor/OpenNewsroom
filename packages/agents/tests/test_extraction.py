"""Verifier v2, part 2 (ADR 0017): every factual statement in the copy, not just the listed
claims, is checked against the story's own sources, and every quote's speaker with it."""

from typing import Any

from newsroom_agents.claim_judge import ClaimJudge
from newsroom_agents.extractor import ClaimExtractor, sentences
from newsroom_agents.models import ModelTask, ScriptedModel
from newsroom_agents.prompts import load_prompt
from newsroom_agents.verifier import Verifier
from newsroom_agents.writer import DraftClaim


def _cases() -> Any:
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location(
        "claim_judge_cases", Path(__file__).with_name("test_claim_judge.py")
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


J = _cases()
V = J.V
BODY_SENTENCES = sentences(f"{V.GOOD.headline}\n{V.GOOD.dek}\n{V.GOOD.body}")

# What a careful extractor says about GOOD: its facts, and the quote with its speaker.
STATEMENTS = {
    "statements": [
        {"statement": "The transit budget vote moves to March 12",
         "sentence": "Transit budget vote moves to March 12"},
        {"statement": "The plan cleared committee 7-2",
         "sentence": "The plan cleared committee 7-2."},
        {"statement": "The full council vote on the transit budget moves to March 12, 2027",
         "sentence": "The full council vote on the transit budget moves to March 12, 2027, the "
                     "council said."},
        {"statement": "The plan cleared committee 7-2 on Nov. 17",
         "sentence": "The plan cleared committee 7-2 on Nov. 17."},
        {"statement": "Mayor Maria Alvarez wrote \"We're not done yet\"",
         "sentence": "\"We're not done yet,\" Mayor Maria Alvarez wrote."},
    ],
    "no_facts": [],
}  # fmt: skip


def verify(extract: Any, judge: Any = None, evidence: Any = None) -> tuple[Any, ScriptedModel]:
    model = ScriptedModel({"extract.claims": extract, "judge.claim": judge or J.supports_all})
    verifier = Verifier(V.Facts(), judge=ClaimJudge(model, load_prompt("judge-claims")),
                        extractor=ClaimExtractor(model, load_prompt("extract-claims")))  # fmt: skip
    pool = {e.id: e for e in (evidence or [V.COUNCIL, V.MAYOR])}
    return verifier.verify(V.GOOD, pool), model


def test_every_statement_is_judged_against_the_storys_own_sources() -> None:
    result, model = verify([STATEMENTS])
    assert result.outcome == "pass", result.problems
    [extract] = [t for t in model.tasks if t.name == "extract.claims"]
    assert [d.id for d in extract.data] == ["copy"]  # the copy only: no sources, no claims
    judged = [t.data[0].text for t in model.tasks if t.name == "judge.claim"]
    assert 'Mayor Maria Alvarez wrote "We\'re not done yet"' in judged
    said = 'Mayor Maria Alvarez wrote "We\'re not done yet"'
    task = next(t for t in model.tasks if t.data[0].text == said)  # all the story's sources
    abouts = {d.text for d in task.data if d.id.endswith(".about")}
    assert {
        "x_post from @CityCouncil, 2026-11-24",
        "x_post from @MayorAlvarez, 2026-11-24",
    } <= abouts


def test_a_statement_nothing_supports_sends_the_story_back() -> None:
    def judge(task: ModelTask) -> dict[str, Any]:
        if task.data[0].text == 'Mayor Maria Alvarez wrote "We\'re not done yet"':  # wrong speaker
            return {"labels": [J.label(d.id, "silent") for d in J._passages(task)]}
        answer: dict[str, Any] = J.supports_all(task)
        return answer

    result, _ = verify([STATEMENTS], judge)
    assert result.outcome == "fixable"
    assert any("We're not done yet" in p and "nothing the story cites supports it" in p
               for p in result.problems)  # fmt: skip


def test_a_skipped_sentence_means_a_person_must_check() -> None:
    lazy = {"statements": STATEMENTS["statements"][:2], "no_facts": []}
    result, _ = verify([lazy])
    assert any("extractor" in r for r in result.human_reasons)


def test_a_sentence_not_in_the_copy_means_a_person_must_check() -> None:
    made_up = {"statements": [*STATEMENTS["statements"],
               {"statement": "The mayor resigned", "sentence": "The mayor resigned."}],
               "no_facts": []}  # fmt: skip
    result, _ = verify([made_up])
    assert any("extractor" in r for r in result.human_reasons)


def test_a_quote_with_no_statement_means_a_person_must_check() -> None:
    no_speaker = {"statements": STATEMENTS["statements"][:4],
                  "no_facts": ["\"We're not done yet,\" Mayor Maria Alvarez wrote."]}  # fmt: skip
    result, _ = verify([no_speaker])
    assert any("extractor" in r for r in result.human_reasons)


def test_list_markers_and_headings_are_not_copy() -> None:
    assert sentences("## Facts\n- a 10% fare\n2. two lines") == ["Facts", "a 10% fare", "two lines"]


def test_sentences_split_sensibly() -> None:
    assert sentences('He said "No." Then he left.\n\nThe vote is 7-2. Mr. Lee agreed.') == [
        'He said "No."', "Then he left.", "The vote is 7-2.", "Mr. Lee agreed."]  # fmt: skip


# --- adversarial: an extractor that hides a statement must leave a gap ---


def gaps(copy: str, answer: dict[str, Any]) -> list[str]:
    model = ScriptedModel({"extract.claims": [answer]})
    return ClaimExtractor(model, load_prompt("extract-claims")).extract(copy).gaps


def test_a_tiny_no_facts_entry_covers_nothing() -> None:
    assert gaps("The mayor was indicted for fraud.", {"statements": [], "no_facts": ["e"]})
    assert gaps("The mayor was indicted for fraud.", {"statements": [], "no_facts": ["."]})


def test_half_a_merged_sentence_leaves_a_gap() -> None:
    copy = "The vote went to Plan B. The mayor was indicted for fraud."
    answer = {"statements": [{"statement": "The vote went to Plan B",
                              "sentence": "The vote went to Plan B."}], "no_facts": []}  # fmt: skip
    assert gaps(copy, answer)


def test_a_parenthetical_with_a_number_must_be_in_a_statement() -> None:
    copy = "The mayor (indicted on 3 counts Monday) spoke."
    answer = {"statements": [{"statement": "The mayor spoke", "sentence": copy}], "no_facts": []}
    assert any("3" in g for g in gaps(copy, answer))


def test_a_blockquote_needs_a_speaker() -> None:
    copy = "Mayor Alvarez posted:\n> We're not done yet."
    answer = {"statements": [], "no_facts": ["Mayor Alvarez posted:", "We're not done yet."]}
    assert any("speaker" in g for g in gaps(copy, answer))


def test_a_quote_must_be_in_a_statement_from_its_own_sentence() -> None:
    copy = 'Patel spoke first. "We are not done," Alvarez said.'
    answer = {"statements": [
        {"statement": 'Patel said "We are not done"', "sentence": "Patel spoke first."},
        {"statement": "Alvarez spoke", "sentence": '"We are not done," Alvarez said.'}],
        "no_facts": []}  # fmt: skip
    assert any("speaker" in g for g in gaps(copy, answer))


def test_a_careful_answer_has_no_gaps() -> None:
    copy = 'The vote went to Plan B. "We are not done," Alvarez said on Nov. 3.'
    answer = {"statements": [
        {"statement": "The vote went to Plan B", "sentence": "The vote went to Plan B."},
        {"statement": 'Alvarez said "We are not done" on Nov. 3',
         "sentence": '"We are not done," Alvarez said on Nov. 3.'}], "no_facts": []}  # fmt: skip
    assert gaps(copy, answer) == []


def test_an_outage_during_extraction_stops_the_run() -> None:
    import pytest

    from newsroom_agents.models import ModelUnavailable

    class Down:
        def complete(self, task: ModelTask) -> Any:
            if task.name == "extract.claims":
                raise ModelUnavailable("claude timed out")
            return ScriptedModel({"judge.claim": J.supports_all}).complete(task)

    judge = ClaimJudge(Down(), load_prompt("judge-claims"))
    verifier = Verifier(
        V.Facts(), judge=judge, extractor=ClaimExtractor(Down(), load_prompt("extract-claims"))
    )
    with pytest.raises(ModelUnavailable):
        verifier.verify(V.GOOD, {e.id: e for e in [V.COUNCIL, V.MAYOR]})


def test_an_unusable_extraction_goes_to_a_person() -> None:
    result, _ = verify([])  # no scripted answer: a ModelError
    assert any("extractor" in r for r in result.human_reasons)


def test_data_rows_the_writer_was_given_are_in_the_statement_pool() -> None:
    model = ScriptedModel({"extract.claims": [STATEMENTS], "judge.claim": J.supports_all})
    verifier = Verifier(V.Facts(), judge=ClaimJudge(model, load_prompt("judge-claims")),
                        extractor=ClaimExtractor(model, load_prompt("extract-claims")))  # fmt: skip
    verifier.verify(
        V.GOOD, {e.id: e for e in [V.COUNCIL, V.MAYOR]}, records=["data:people/1301"]
    )  # fmt: skip — Dev Patel: no claim cites him
    first = STATEMENTS["statements"][0]["statement"]
    statement_tasks = [t for t in model.tasks if t.data[0].text == first]
    assert any("Dev Patel" in d.text for d in statement_tasks[0].data)


# --- the publish gate (ADR 0022): only a fully checked, clean story may publish on its own ---


def _full(model: ScriptedModel) -> Verifier:
    return Verifier(V.Facts(), judge=ClaimJudge(model, load_prompt("judge-claims")),
                    extractor=ClaimExtractor(model, load_prompt("extract-claims")),
                    consistency=ClaimJudge(model, load_prompt("judge-consistency"),
                                           "judge.consistency"))  # fmt: skip


def _two_sources() -> tuple[Any, dict[str, Any]]:
    """A story two independent posts each support: the council's news, the mayor's words."""
    news = "The full council vote on the transit budget moves to March 12"
    hearing = "Residents will get a full hearing, Mayor Maria Alvarez wrote"
    body = f"{news}, the council said.\n\n{hearing}."
    headline = "Council vote moves to March 12"
    claims = (DraftClaim(news, ("ev_council",)), DraftClaim(hearing, ("ev_mayor",)))
    draft = V.Draft(headline, "", body, claims)
    statements = {"statements": [
        {"statement": "The council vote moves to March 12", "sentence": headline},
        {"statement": news, "sentence": f"{news}, the council said."},
        {"statement": hearing, "sentence": f"{hearing}."}], "no_facts": []}  # fmt: skip
    return draft, statements


def test_a_clean_fully_checked_story_may_publish_on_its_own() -> None:
    draft, statements = _two_sources()
    model = ScriptedModel({"extract.claims": [statements], "judge.claim": J.supports_all})
    result = _full(model).verify(draft, {e.id: e for e in [V.COUNCIL, V.MAYOR]})
    assert result.outcome == "pass" and result.backed and result.auto_publishable, result


def test_any_doubt_keeps_a_story_for_a_person() -> None:
    lazy = {"statements": STATEMENTS["statements"][:2], "no_facts": []}  # an extractor gap
    model = ScriptedModel({"extract.claims": [lazy], "judge.claim": J.supports_all})
    result = _full(model).verify(V.GOOD, {e.id: e for e in [V.COUNCIL, V.MAYOR]})
    assert result.outcome == "pass" and not result.auto_publishable


def test_a_partly_checked_story_never_publishes_on_its_own() -> None:
    model = ScriptedModel({"judge.claim": J.supports_all})
    judged_only = Verifier(V.Facts(), judge=ClaimJudge(model, load_prompt("judge-claims")))
    result = judged_only.verify(V.GOOD, {e.id: e for e in [V.COUNCIL, V.MAYOR]})
    assert result.outcome == "pass" and not result.auto_publishable
    assert not Verifier(V.Facts()).verify(V.GOOD, {e.id: e for e in [V.COUNCIL, V.MAYOR]}
                                          ).auto_publishable  # v1  # fmt: skip


def test_a_claim_needing_review_keeps_a_story_for_a_person() -> None:
    weak = V.ev("ev_weak", "The mayor will present a new plan in March.", trust="medium",
                source="@CityHallNews")  # fmt: skip
    claim = DraftClaim("The mayor will present a new plan", ("ev_weak",))
    draft = V.Draft(V.GOOD.headline, V.GOOD.dek, V.GOOD.body, (*V.GOOD.claims, claim))
    model = ScriptedModel({"extract.claims": [STATEMENTS], "judge.claim": J.supports_all})
    result = _full(model).verify(draft, {e.id: e for e in [V.COUNCIL, V.MAYOR, weak]})
    assert not result.auto_publishable


def test_a_story_whose_claims_rest_on_one_source_is_not_backed() -> None:
    one = (DraftClaim("The full council vote on the transit budget moves to March 12",
                      ("ev_council",)),)  # fmt: skip
    body = "The full council vote on the transit budget moves to March 12, the council said."
    draft = V.Draft("Transit budget vote moves to March 12", "", body, one)
    headline = "Transit budget vote moves to March 12"
    statements = [
        {"statement": "The vote moves to March 12", "sentence": headline},
        {"statement": "The council vote moves to March 12, 2027", "sentence": body},
    ]
    model = ScriptedModel({"extract.claims": [{"statements": statements, "no_facts": []}],
                           "judge.claim": J.supports_all})  # fmt: skip
    result = _full(model).verify(draft, {e.id: e for e in [V.COUNCIL, V.MAYOR]})
    assert result.claims[0].verdict == "pass"  # one high-trust post: the claim itself is fine
    assert not result.backed and not result.auto_publishable


def test_two_supporting_sources_back_a_story() -> None:
    draft, statements = _two_sources()
    model = ScriptedModel({"extract.claims": [statements], "judge.claim": J.supports_all})
    assert _full(model).verify(draft, {e.id: e for e in [V.COUNCIL, V.MAYOR]}).backed


def test_evidence_from_memory_never_backs_a_story() -> None:
    """ADR 0077 (#153): what memory gave the outline's needs is background from before the
    story. It supports its own claims, but a story on one source plus a remembered article from
    another outlet still rests on one source: never backed, so never published alone."""
    draft, statements = _two_sources()
    model = ScriptedModel({"extract.claims": [statements], "judge.claim": J.supports_all})
    result = _full(model).verify(draft, {e.id: e for e in [V.COUNCIL, V.MAYOR]},
                                 background=frozenset({V.MAYOR.id}))  # fmt: skip
    # The news passes; the claim only memory states goes to a person (it never stands alone)
    assert [c.verdict for c in result.claims] == ["pass", "needs_review"]
    assert not result.backed and not result.auto_publishable


def test_evidence_from_memory_is_never_a_claims_second_source() -> None:
    """Adversarial review (#153): one medium outlet plus a remembered article from another
    outlet is still one source for the claim: a person confirms it, before and after the judge."""
    news = "The full council vote on the transit budget moves to March 12"
    ledger = V.ev("ev_ledger", f"{news}.", trust="medium", source="@CityLedger")
    old = V.ev("ev_old", f"{news}, an old report said.", trust="medium", source="@OldOutlet")
    draft = V.Draft("Vote moves", "", f"{news}, the City Ledger reported.",
                    (DraftClaim(news, ("ev_ledger", "ev_old")),))  # fmt: skip
    evidence = {e.id: e for e in [ledger, old]}
    unjudged = Verifier(V.Facts()).verify(draft, evidence, background=frozenset({"ev_old"}))
    assert unjudged.claims[0].verdict == "needs_review"
    model = ScriptedModel({"extract.claims": [{"statements": [], "no_facts": []}],
                           "judge.claim": J.supports_all})  # fmt: skip
    judged = _full(model).verify(draft, evidence, background=frozenset({"ev_old"}))
    assert judged.claims[0].verdict == "needs_review" and not judged.auto_publishable
    model = ScriptedModel({"extract.claims": [{"statements": [], "no_facts": []}],
                           "judge.claim": J.supports_all})  # fmt: skip
    assert _full(model).verify(draft, evidence).claims[0].verdict == "pass"  # two outlets today


def test_a_claim_resting_on_memory_alone_goes_to_a_person() -> None:
    """PR review (#153): a high-trust item from memory is what was said before the story,
    never a present fact on its own: the claim goes to a person, and never backs the story, even
    when another claim is backed by today's source and the beat's data."""
    news = "The full council vote on the transit budget moves to March 12"
    old = V.ev("ev_old", "The committee chair is Lena Brooks.", source="@OldOfficial")
    chair = "The committee chair is Lena Brooks"
    claims = (DraftClaim(news, ("ev_council",)), DraftClaim(chair, ("ev_old",)))
    draft = V.Draft("Vote moves", "", f"{news}, the council said. {chair}.", claims)
    evidence = {e.id: e for e in [V.COUNCIL, old]}
    model = ScriptedModel({"extract.claims": [{"statements": [], "no_facts": []}],
                           "judge.claim": J.supports_all})  # fmt: skip
    result = _full(model).verify(draft, evidence, background=frozenset({"ev_old"}))
    assert [c.verdict for c in result.claims] == ["pass", "needs_review"]
    assert not result.auto_publishable
    from newsroom_agents.verifier import ClaimCheck, _backed

    checks = [ClaimCheck(news, ("ev_council",), "pass", (), ("ev_council",)),
              ClaimCheck("chair", ("ev_old",), "pass", (), ("ev_old",))]  # fmt: skip
    two = {**evidence, "ev_mayor": V.MAYOR}
    checks.append(ClaimCheck("hearing", ("ev_mayor",), "pass", (), ("ev_mayor",)))
    assert _backed(checks, two, {}, frozenset())  # two owners today
    assert not _backed(checks, two, {}, frozenset({"ev_old"}))  # but one claim rests on memory


def _one_claim(text: str, via: tuple[str, ...]) -> Any:
    draft = V.Draft("Vote moves", "", f"{text}, the council said.", (DraftClaim(text, via),))
    model = ScriptedModel({"extract.claims": [{"statements": [], "no_facts": []}],
                           "judge.claim": J.supports_all})  # fmt: skip
    return _full(model).verify(draft, {e.id: e for e in [V.COUNCIL]})


def test_one_post_and_the_beats_data_both_supporting_the_news_back_it() -> None:
    result = _one_claim(
        "The full council vote moves to March 12", ("ev_council", "data:votes/5530")
    )
    assert set(result.claims[0].supported_by) == {"ev_council", "data:votes/5530"}
    assert result.backed


def test_a_row_beside_a_post_that_doesnt_support_the_claim_backs_nothing() -> None:
    # The post lacks the claim's year, so only the row supports it: no source backs the news.
    result = _one_claim("The full council vote moves to March 12, 2027",
                        ("ev_council", "data:votes/5530"))  # fmt: skip
    assert result.claims[0].supported_by == ("data:votes/5530",) and not result.backed


def test_a_background_data_row_does_not_back_news_from_one_post() -> None:
    news = DraftClaim("The full council vote on the transit budget moves to March 12",
                      ("ev_council",))  # fmt: skip
    background = DraftClaim("Maria Alvarez is the Mayor", ("data:people/1234",))
    body = ("The full council vote on the transit budget moves to March 12, the council said. "
            "Maria Alvarez is the Mayor.")  # fmt: skip
    draft = V.Draft("Transit vote moves", "", body, (news, background))
    model = ScriptedModel({"extract.claims": [{"statements": [], "no_facts": []}],
                           "judge.claim": J.supports_all})  # fmt: skip
    result = _full(model).verify(draft, {e.id: e for e in [V.COUNCIL, V.MAYOR]})
    assert [c.verdict for c in result.claims] == ["pass", "pass"]
    assert not result.backed and not result.auto_publishable


def _one_supporting(task: Any) -> dict[str, Any]:
    """The judge says only the first passage supports each claim."""
    passages = J._passages(task)
    labels = [J.label(d.id, "supports" if n == 0 else "silent", d.text if n == 0 else "")
              for n, d in enumerate(passages)]  # fmt: skip
    return {"labels": labels}


def test_a_citation_the_judge_found_silent_does_not_back_a_story() -> None:
    body = "The full council vote on the transit budget moves to March 12, the council said."
    for via in [("ev_council", "data:people/1234"), ("ev_council", "ev_mayor")]:
        news = DraftClaim("The full council vote on the transit budget moves to March 12", via)
        draft = V.Draft("Transit vote moves", "", body, (news,))
        model = ScriptedModel({"extract.claims": [{"statements": [], "no_facts": []}],
                               "judge.claim": _one_supporting})  # fmt: skip
        result = _full(model).verify(draft, {e.id: e for e in [V.COUNCIL, V.MAYOR]})
        assert result.claims[0].verdict == "pass", via
        assert not result.backed and not result.auto_publishable, via


# --- the sourcing rule counts what the judge found supporting, not every citation ---

LEDGER = V.ev("ev_ledger", "Parks Director Ana Ruiz will resign at the end of the year.",
              trust="medium", source="City Ledger")  # fmt: skip
HERALD = V.ev("ev_herald", "Ruiz oversaw the opening of the Eastside pool, the Herald reports.",
              trust="medium", source="Metro Herald")  # fmt: skip
RESIGN = "Parks Director Ana Ruiz will resign at the end of the year"
POOL = "Ruiz oversaw the opening of the Eastside pool"


def _topical(task: Any) -> dict[str, Any]:
    """Supports where the passage states the claim's subject; silent elsewhere."""
    claim = task.data[0].text
    labels = []
    for d in J._passages(task):
        for key in ("resign", "Eastside"):
            if key in claim and key in d.text:
                labels.append(J.label(d.id, "supports", d.text))
                break
        else:
            labels.append(J.label(d.id, "silent", ""))
    return {"labels": labels}


def _ruiz(claims: tuple[DraftClaim, ...], extra: tuple[Any, ...] = ()) -> Any:
    body = f"{RESIGN}.\n\n{POOL}."
    draft = V.Draft("Ruiz to resign", "", body, claims)
    # An extractor answer that covers the copy, so nothing but the sourcing rule stands between
    # these claims and the publish gate.
    covered = {"statements": [{"statement": RESIGN, "sentence": f"{RESIGN}."},
                              {"statement": POOL, "sentence": f"{POOL}."}],
               "no_facts": ["Ruiz to resign"]}  # fmt: skip
    model = ScriptedModel({"extract.claims": [covered], "judge.claim": _topical,
                           "judge.consistency": _topical})  # fmt: skip
    return _full(model).verify(draft, {e.id: e for e in [LEDGER, HERALD, *extra]})


def test_padding_a_claim_with_a_second_outlet_doesnt_make_it_well_sourced() -> None:
    """Adversarial: each claim rests on one medium-trust outlet but cites both. The judge finds
    the extra citation silent, so each claim still has one source: a person must confirm it,
    and the story can never publish on its own."""
    padded = (DraftClaim(RESIGN, ("ev_ledger", "ev_herald")),
              DraftClaim(POOL, ("ev_herald", "ev_ledger")))  # fmt: skip
    result = _ruiz(padded)
    assert [c.verdict for c in result.claims] == ["needs_review", "needs_review"]
    assert all(any("one source" in p for p in c.problems) for c in result.claims)
    assert not result.auto_publishable


def test_honest_single_citations_get_the_same_verdict_as_padded_ones() -> None:
    honest = (DraftClaim(RESIGN, ("ev_ledger",)), DraftClaim(POOL, ("ev_herald",)))
    assert [c.verdict for c in _ruiz(honest).claims] == ["needs_review", "needs_review"]


def test_a_fact_both_outlets_state_is_well_sourced() -> None:
    both = V.ev("ev_herald", "Ana Ruiz, the parks director, will resign at the end of the year.",
                trust="medium", source="Metro Herald")  # fmt: skip
    draft = V.Draft("Ruiz to resign", "", f"{RESIGN}.",
                    (DraftClaim(RESIGN, ("ev_ledger", "ev_herald")),))  # fmt: skip
    model = ScriptedModel({"extract.claims": [{"statements": [], "no_facts": []}],
                           "judge.claim": _topical, "judge.consistency": _topical})  # fmt: skip
    result = _full(model).verify(draft, {e.id: e for e in [LEDGER, both]})
    assert result.claims[0].verdict == "pass", result.claims[0].problems
    assert set(result.claims[0].supported_by) == {"ev_ledger", "ev_herald"}


def test_without_padding_the_same_story_would_publish_on_its_own() -> None:
    """The control for the padding test: two claims each well sourced by both outlets."""
    both = V.ev("ev_herald", f"{RESIGN}. {POOL}, the Herald reports.", trust="medium",
                source="Metro Herald")  # fmt: skip
    ledger = V.ev("ev_ledger", f"{RESIGN}. {POOL}.", trust="medium", source="City Ledger")
    claims = (DraftClaim(RESIGN, ("ev_ledger", "ev_herald")),
              DraftClaim(POOL, ("ev_herald", "ev_ledger")))  # fmt: skip
    result = _ruiz(claims, extra=(both, ledger))
    assert [c.verdict for c in result.claims] == ["pass", "pass"]
    assert result.backed


def test_a_low_trust_post_echoing_a_claim_is_not_a_second_source() -> None:
    """Adversarial: a stranger repeats the outlet's sentence. The judge rightly finds it
    supports the words, but a low-trust post is a lead, never an independent source."""
    echo = V.ev("ev_rando", f"{RESIGN}!!", trust="low", source="@rando")
    claims = (DraftClaim(RESIGN, ("ev_ledger", "ev_rando")),
              DraftClaim(POOL, ("ev_herald", "ev_rando")))  # fmt: skip
    result = _ruiz(claims, extra=(echo,))
    assert result.claims[0].verdict == "needs_review"
    assert not result.auto_publishable


def test_a_hedged_accusation_filed_as_opinion_goes_to_a_person() -> None:
    """ADR 0050's backstop: if the model files a hedged claim about someone as opinion, code
    flags it, so it can't publish unchecked."""
    from newsroom_agents.extractor import ClaimExtractor

    copy = "In my view, Patel lied to the council about the audit. The vote is March 12."
    vote = {"statement": "The vote is March 12", "sentence": "The vote is March 12."}
    hid = {"statements": [vote],
           "no_facts": ["In my view, Patel lied to the council about the audit."]}  # fmt: skip
    model = ScriptedModel({"extract.claims": [hid]})
    gaps = ClaimExtractor(model, load_prompt("extract-claims")).extract(copy).gaps
    assert any("hedged sentence" in g and "Patel" in g for g in gaps)
    plain = {"statements": hid["statements"],
             "no_facts": ["I think riders deserve better than another delay."]}  # fmt: skip
    copy2 = "I think riders deserve better than another delay. The vote is March 12."
    gaps2 = ClaimExtractor(ScriptedModel({"extract.claims": [plain]}),
                           load_prompt("extract-claims")).extract(copy2).gaps  # fmt: skip
    assert gaps2 == []  # a pure opinion, no name or number: nothing to flag
