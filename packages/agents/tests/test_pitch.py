"""The pitch (spec: Assignments): a topic a person assigned, researched, comes back as findings,
possible angles and sourcing strength before anything is written."""

from datetime import UTC, datetime

import pytest

from newsroom_agents.models import ModelError, ScriptedModel
from newsroom_agents.pitch import Pitcher
from newsroom_agents.prompts import load_prompt
from newsroom_memory.evidence import EvidenceItem, StoredEvidence

T = datetime(2026, 11, 24, 13, 30, tzinfo=UTC)
_TEXT = "The full council vote moves to March 12."
_ITEM = EvidenceItem("https://x.com/CityCouncil/status/1", "x_post", "high", _TEXT,
                     "@CityCouncil", None, T)  # fmt: skip
POST = StoredEvidence("ev_a", _ITEM, T)


def answer(**changes: object) -> dict[str, object]:
    base = {"findings": [{"text": "The council said the vote moves to March 12.",
                          "evidence_ids": ["ev_a"]}],
            "angles": [{"angle": "The council vote moves to March 12.", "story_type": "breaking",
                        "evidence_ids": ["ev_a"]}],
            "sourcing": "moderate", "sourcing_reason": "One official account."}  # fmt: skip
    return base | changes


def test_a_pitch_cites_only_what_was_found() -> None:
    model = ScriptedModel({"pitch.assignment": [answer()]})
    pitch = Pitcher(model, load_prompt("pitch")).pitch("city-hall", "the transit vote", [POST])
    assert pitch.angles[0].evidence_ids == ("ev_a",) and pitch.sourcing == "moderate"
    [task] = model.tasks
    assert "the transit vote" in task.request and [d.id for d in task.data] == ["ev_a"]
    assert "@CityCouncil" in task.data[0].text and "high trust" in task.data[0].text


def test_an_id_it_wasnt_shown_is_refused() -> None:
    bad = answer(angles=[{"angle": "x", "story_type": "breaking", "evidence_ids": ["ev_zz"]}])
    with pytest.raises(ModelError):
        Pitcher(ScriptedModel({"pitch.assignment": [bad]}), load_prompt("pitch")).pitch(
            "city-hall", "t", [POST]
        )


def test_nothing_found_means_no_model_call_and_no_angles() -> None:
    model = ScriptedModel({})
    pitch = Pitcher(model, load_prompt("pitch")).pitch("city-hall", "a quiet topic", [])
    assert pitch.angles == () and pitch.sourcing == "weak" and model.tasks == []
