"""Model spend: a hard daily dollar limit per beat, checked before every call."""

from datetime import UTC, datetime
from pathlib import Path

import pytest

from newsroom_agents.budget import BudgetedModel
from newsroom_agents.models import ModelError, ModelResult, ModelTask
from newsroom_memory.db import create_engine, migrate
from newsroom_memory.usage import UsageLedger

NOW = datetime(2026, 11, 24, 18, 0, tzinfo=UTC)
TASK = ModelTask("t", "sys", "Do.", (), {"type": "object"})


class Costly:
    def __init__(self, cost: float | None) -> None:
        self.cost, self.calls = cost, 0

    def complete(self, task: ModelTask) -> ModelResult:
        self.calls += 1
        return ModelResult({}, self.cost)


def test_spend_is_recorded_and_the_limit_is_enforced(tmp_path: Path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'b.db'}")
    migrate(engine)
    usage = UsageLedger(engine)
    inner = Costly(0.30)
    model = BudgetedModel(inner, usage, "city-hall", limit_usd=0.5, now=lambda: NOW)
    model.complete(TASK)
    model.complete(TASK)  # 0.30 spent < 0.5: allowed; now 0.60
    with pytest.raises(ModelError, match="daily model budget"):
        model.complete(TASK)
    assert inner.calls == 2 and usage.today("city-hall", "llm_usd", NOW) == pytest.approx(0.6)


def test_unknown_cost_is_recorded_as_an_estimate_not_zero(tmp_path: Path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'b.db'}")
    migrate(engine)
    usage = UsageLedger(engine)
    model = BudgetedModel(
        Costly(None), usage, "city-hall", 0.5, now=lambda: NOW, unknown_cost_usd=0.2
    )
    model.complete(TASK)
    assert usage.today("city-hall", "llm_usd", NOW) == pytest.approx(0.2)


def test_a_failed_call_that_cost_money_is_still_recorded(tmp_path: Path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'b.db'}")
    migrate(engine)
    usage = UsageLedger(engine)

    class Fails:
        def complete(self, task: ModelTask) -> ModelResult:
            raise ModelError("t: answer does not match the schema", cost_usd=0.4)

    with pytest.raises(ModelError):
        BudgetedModel(Fails(), usage, "city-hall", 0.5, now=lambda: NOW).complete(TASK)
    assert usage.today("city-hall", "llm_usd", NOW) == pytest.approx(0.4)
