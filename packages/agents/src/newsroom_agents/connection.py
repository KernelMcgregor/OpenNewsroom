"""A connection check for the desk's Settings page (ADR 0037): one tiny task on a model, with a
fixed answer, so a person can see their model access works before a sweep needs it. No data,
nothing scraped, nothing stored; the answer's schema is the whole check."""

from typing import Any

from newsroom_agents.models import Model, ModelTask
from newsroom_agents.prompts import Prompt, load_prompt

SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["ok"],
    "properties": {"ok": {"const": True}},
}


def check_connection(model: Model, prompt: Prompt | None = None) -> None:
    """Raise ModelError (ModelUnavailable when the backend can't answer at all) unless the
    model answers the check."""
    prompt = prompt or load_prompt("connection-check")
    task = ModelTask(
        name="settings.check", system=prompt.system, request=prompt.fill(), data=(), schema=SCHEMA
    )
    model.complete(task)  # the answer is checked against SCHEMA: only {"ok": true} gets here
