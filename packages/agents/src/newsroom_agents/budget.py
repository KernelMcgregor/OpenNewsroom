"""A daily model-spend limit per beat (spec: Cost controls; beat.yaml budget.llm_usd_per_day).
It stops at the first call past the limit (a call can't be cut off part-way). Every call is
counted: failed calls that cost money, and calls whose cost is unknown (recorded as a
conservative estimate, never as free). With the Claude Code backend the cost is Claude Code's
API-equivalent figure: it still bounds how much of the plan's usage a beat can take in a day.
One process at a time: two simultaneous sweeps could each pass the check (ADR 0011)."""

from collections.abc import Callable
from datetime import UTC, datetime

from newsroom_agents.models import Model, ModelError, ModelResult, ModelTask, ModelUnavailable
from newsroom_memory.usage import UsageLedger


class BudgetReached(ModelUnavailable):
    """Today's model budget is spent: no further call will be made today. Like an outage, it
    says nothing about the task, so nothing should be judged or retired because of it."""


class BudgetedModel:
    def __init__(
        self,
        model: Model,
        usage: UsageLedger,
        beat: str,
        limit_usd: float,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        unknown_cost_usd: float = 0.05,
    ) -> None:
        self._model, self._usage, self._beat = model, usage, beat
        self._limit, self._now, self._unknown = limit_usd, now, unknown_cost_usd

    def complete(self, task: ModelTask) -> ModelResult:
        spent = self._usage.today(self._beat, "llm_usd", self._now())
        if spent >= self._limit:
            raise BudgetReached(
                f"{task.name}: daily model budget for {self._beat} reached "
                f"(${spent:.2f} of ${self._limit:.2f})"
            )
        try:
            result = self._model.complete(task)
        except ModelError as exc:
            self._record(exc.cost_usd)
            raise
        self._record(result.cost_usd)
        return result

    def _record(self, cost: float | None) -> None:
        amount = self._unknown if cost is None else cost
        self._usage.add(self._beat, "llm_usd", amount, self._now())
