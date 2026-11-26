"""A hard daily model-spend limit per beat (spec: Cost controls; beat.yaml budget.llm_usd_per_day).
With the Claude Code backend the cost is Claude Code's API-equivalent figure: it still bounds
how much of the plan's usage a beat can take in a day."""

from collections.abc import Callable
from datetime import UTC, datetime

from newsroom_agents.models import Model, ModelError, ModelResult, ModelTask
from newsroom_memory.usage import UsageLedger


class BudgetedModel:
    def __init__(
        self,
        model: Model,
        usage: UsageLedger,
        beat: str,
        limit_usd: float,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._model, self._usage, self._beat, self._limit, self._now = (
            model,
            usage,
            beat,
            limit_usd,
            now,
        )

    def complete(self, task: ModelTask) -> ModelResult:
        spent = self._usage.today(self._beat, "llm_usd", self._now())
        if spent >= self._limit:
            raise ModelError(
                f"{task.name}: daily model budget for {self._beat} reached "
                f"(${spent:.2f} of ${self._limit:.2f})"
            )
        result = self._model.complete(task)
        self._usage.add(self._beat, "llm_usd", result.cost_usd or 0.0, self._now())
        return result
