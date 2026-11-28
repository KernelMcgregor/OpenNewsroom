"""The beat probe's eval harness (evals/probe/), with scripted models that answer from the gold
profile. Live runs use a real model: uv run python -m newsroom_agents.evals probe."""

import json
import re
from typing import Any

import pytest

from newsroom_agents.evals import EVALS_ROOT
from newsroom_agents.models import Models, ModelTask, ScriptedModel
from newsroom_core.probe.evals import (
    MIN_AGREEMENT,
    ProbeCase,
    agreement,
    gold_slots,
    load_probe_cases,
    median_questions,
    run_probe,
    simulated_answer,
    simulated_reaction,
    slot_accuracy,
)
from newsroom_core.probe.examples import Example
from newsroom_schema import BeatProfile

FOLDER = EVALS_ROOT / "probe"


def _model_value(gold: BeatProfile, slot: str, draft: bool) -> Any:
    """The gold value as the model would say it: no slug, no confirmations, no seen flags."""
    value = getattr(gold, slot).model_dump(mode="json", exclude_none=True)["value"]
    if slot == "name_pitch":
        return (
            {"pitch": value["pitch"]} if draft else {k: value[k] for k in ("display_name", "pitch")}
        )
    if slot == "sources":
        for kind in ("x_watchlist", "rss"):
            for item in value.get(kind, []):
                item.pop("confirmed_by", None)
                item.pop("unverified", None)
                if draft:
                    item["trust"] = "medium"
    if slot == "entities":
        for entity in value:
            entity.pop("unverified", None)
    return value


LABEL = {"cover": "want", "skip": "skip", "maybe": "unsure"}


def _gold_model(case: ProbeCase, ask_about: str | None = None) -> Models:
    """Drafts the slots the description gave; asks plainly; reads each answer as the gold;
    labels each example as the owner would react to it; reads no change from a reaction."""

    def draft(task: ModelTask) -> dict[str, Any]:
        out = {
            "name_pitch": {"value": _model_value(case.gold, "name_pitch", True), "confidence": 0.9}
        }
        for slot in case.given:
            out[slot] = {"value": _model_value(case.gold, slot, True), "confidence": 0.9}
        return out

    def ask(task: ModelTask) -> dict[str, Any]:
        return {"text": "Tell me more?", "chips": ["Yes", "No"]}

    def update(task: ModelTask) -> dict[str, Any]:
        found = re.search(r"about the slot (\w+)", task.request)
        assert found
        slot = ask_about or found[1]
        value = getattr(case.gold, slot).value
        if value is None:
            return {}
        return {slot: {"value": _model_value(case.gold, slot, False), "confidence": 0.9}}

    gold = {e.headline: e.gold for e in case.examples}

    def classify(task: ModelTask) -> dict[str, Any]:
        stories = json.loads(next(d.text for d in task.data if d.id == "examples"))
        return {
            "labels": [
                {"id": s["id"], "label": LABEL[gold[s["headline"]]], "slot": "scope_in"}
                for s in stories
            ]
        }

    def react(task: ModelTask) -> dict[str, Any]:
        return {"changes": {}, "contradicts": None, "follow_up": None}

    model = ScriptedModel({"probe.draft": draft, "probe.ask": ask, "probe.update": update,
                           "probe.classify": classify, "probe.react": react})  # fmt: skip
    return Models(model, model)


def test_there_are_gold_profiles_for_different_beats() -> None:
    cases = load_probe_cases(FOLDER)
    assert len({c.name.split("/")[0] for c in cases}) >= 3
    assert {c.name.split("/")[1] for c in cases} == {"short", "rich"}
    for case in cases:
        assert set(gold_slots(case.gold)) >= set(case.expect) | set(case.given)


@pytest.mark.parametrize("case", load_probe_cases(FOLDER), ids=lambda c: c.name)
def test_a_probe_that_hears_the_gold_passes(case: ProbeCase) -> None:
    report = run_probe([case], _gold_model(case), FOLDER)
    [result] = report.results
    assert result.passed, result.failures
    assert result.output["accuracy"] == 1.0 and result.output["asked"] <= 8
    if case.name.endswith("/rich"):  # the rich description saves questions
        short = next(c for c in load_probe_cases(FOLDER) if c.name == case.name[:-4] + "short")
        [thin] = run_probe([short], _gold_model(short), FOLDER).results
        assert result.output["asked"] < thin.output["asked"]


def test_the_simulated_owner_names_the_sources_they_trust() -> None:
    case = next(c for c in load_probe_cases(FOLDER) if c.name == "wnba/rich")
    answer = simulated_answer(case.gold, "sources")
    assert "@WNBA" in answer and "high trust" in answer
    [result] = run_probe([case], _gold_model(case), FOLDER).results
    assert result.passed, result.failures


def test_a_wrong_slot_and_a_question_about_a_given_slot_fail() -> None:
    case = next(c for c in load_probe_cases(FOLDER) if c.name == "keyboards/rich")
    accuracy, wrong = slot_accuracy(case.gold, {**case.expect, "scope_out": ["boxing"]})
    assert accuracy < 1 and wrong[0].startswith("scope_out")

    # A probe that forgets what the description said, and asks about scope anyway.
    def forgetful(task: ModelTask) -> dict[str, Any]:
        return {"name_pitch": {"value": {"pitch": "Keyboards"}, "confidence": 0.9}}

    models = _gold_model(case)
    assert isinstance(models.strong, ScriptedModel)
    models.strong.answers["probe.draft"] = forgetful
    [result] = run_probe([case], models, FOLDER).results
    assert not result.passed
    assert any("which the description gave" in f for f in result.failures)


def test_the_median_is_reported() -> None:
    cases = [c for c in load_probe_cases(FOLDER) if c.name.startswith("city-council")]
    report = run_probe(cases[:1], _gold_model(cases[0]), FOLDER)
    assert median_questions(report) == report.results[0].output["asked"]
    assert len(report.prompt_version) == 12 and len(report.cases_version) == 12


def test_every_gold_profile_has_examples_to_react_to() -> None:
    for case in load_probe_cases(FOLDER):
        golds = [e.gold for e in case.examples]
        assert len(golds) >= 10 and {"cover", "maybe", "skip"} <= set(golds), case.name


def test_the_owner_reacts_to_every_example_and_agreement_is_scored() -> None:
    case = next(c for c in load_probe_cases(FOLDER) if c.name == "wnba/short")
    [result] = run_probe([case], _gold_model(case), FOLDER).results
    assert result.passed, result.failures
    shown = result.output["examples"]
    assert len(shown) == 10 and all(e["reaction"] for e in shown)
    assert {e["kind"] for e in shown} == {"real"} and result.output["agreement"] == 1.0
    # The spread: four wants, three skips, three unsures; only two are unsure, so a skip fills in.
    labels = [e["label"] for e in shown]
    assert (labels.count("want"), labels.count("skip"), labels.count("unsure")) == (4, 4, 2)


def test_a_probe_that_misjudges_the_examples_fails() -> None:
    case = next(c for c in load_probe_cases(FOLDER) if c.name == "keyboards/rich")
    models = _gold_model(case)
    assert isinstance(models.strong, ScriptedModel)

    def backwards(task: ModelTask) -> dict[str, Any]:
        stories = json.loads(next(d.text for d in task.data if d.id == "examples"))
        flip = {"cover": "skip", "skip": "want", "maybe": "unsure"}
        gold = {e.headline: e.gold for e in case.examples}
        return {"labels": [{"id": s["id"], "label": flip[gold[s["headline"]]],
                            "slot": "scope_in"} for s in stories]}  # fmt: skip

    models.strong.answers["probe.classify"] = backwards
    [result] = run_probe([case], models, FOLDER).results
    assert not result.passed and result.output["agreement"] == 0.0
    assert any(f"below {MIN_AGREEMENT:.0%}" in f for f in result.failures)


def test_agreement_counts_only_what_the_probe_was_sure_about() -> None:
    case = next(c for c in load_probe_cases(FOLDER) if c.name == "wnba/rich")
    cover, skip = case.examples[0], case.examples[4]
    assert (cover.gold, skip.gold) == ("cover", "skip")

    def shown(headline: str, label: Any, kind: Any = "real") -> Example:
        return Example("e1", kind, headline, None, None, None, None, label, None)

    assert agreement(case, [shown(cover.headline, "want"), shown(skip.headline, "want")]) == 0.5
    assert agreement(case, [shown(cover.headline, "unsure")]) is None
    maybe = next(e for e in case.examples if e.gold == "maybe")
    # The owner's "maybe" has no desk counterpart: it isn't scored either way.
    assert agreement(case, [shown(cover.headline, "want"), shown(maybe.headline, "skip")]) == 1.0
    assert agreement(case, [shown("Imagined", "want", "hypothetical")]) is None


def test_the_simulated_owner_reacts_to_hypothetical_examples_by_the_gold() -> None:
    case = next(c for c in load_probe_cases(FOLDER) if c.name == "wnba/rich")

    def imagined(headline: str) -> Example:
        return Example("e1", "hypothetical", headline, None, None, None, None, None, None)

    assert simulated_reaction(case, imagined("A college star declares")) == ("skip", ["Off topic"])
    assert simulated_reaction(case, imagined("The Liberty sign a guard"))[0] == "cover"
    assert simulated_reaction(case, imagined("A quiet day"))[0] == "maybe"
    recorded = imagined(case.examples[0].headline)
    assert simulated_reaction(case, recorded) == ("cover", ["Right people"])
