"""The Settings page's connection check (ADR 0037): one fixed task, the schema is the check."""

import pytest

from newsroom_agents.connection import check_connection
from newsroom_agents.models import ClaudeCodeModel, ModelError, ScriptedModel


def test_a_model_that_answers_passes() -> None:
    model = ScriptedModel({"settings.check": [{"ok": True}]})
    check_connection(model)
    (task,) = model.tasks
    assert task.data == ()  # nothing untrusted, nothing scraped
    assert '{"ok": true}' in task.request


def test_a_wrong_answer_fails() -> None:
    with pytest.raises(ModelError, match="does not match the schema"):
        check_connection(ScriptedModel({"settings.check": [{"ok": False}]}))


@pytest.mark.live
def test_live_connection_check_on_claude_code() -> None:
    """The prompt's eval stand-in: the real small model on the local login answers the check.
    Run with: uv run pytest -m live packages/agents/tests/test_connection.py"""
    check_connection(ClaudeCodeModel("haiku"))


def test_no_answer_fails() -> None:
    with pytest.raises(ModelError):
        check_connection(ScriptedModel({}))
