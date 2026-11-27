"""A tool registered after the agent's name snapshot must still be callable.

Regression for the one-off `Tool 'subtitles_make' does not exist` answer whose
"Available tools" list omitted every media tool, while the very next identical
call succeeded.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest


class _Function:
    def __init__(self, name: str) -> None:
        self.name = name
        self.arguments = "{}"


class _ToolCall:
    def __init__(self, name: str) -> None:
        self.id = f"call-{name}"
        self.function = _Function(name)


def _agent(valid_names: set[str]) -> SimpleNamespace:
    agent = SimpleNamespace(
        valid_tool_names=set(valid_names),
        log_prefix="",
        _invalid_tool_retries=0,
        _buffer_vprint=lambda *_a, **_k: None,
        _vprint=lambda *_a, **_k: None,
        _flush_status_buffer=lambda: None,
        _uniquify_tool_call_ids=lambda calls: None,
        _repair_tool_call=lambda name: None,
        _build_assistant_message=lambda msg, reason: {"role": "assistant"},
    )
    return agent


def test_late_registered_tool_is_accepted(monkeypatch):
    from tools import registry as registry_module

    registry = registry_module.registry
    if registry.get_entry("subtitles_make") is None:
        from tools.registry import discover_builtin_tools

        discover_builtin_tools()
    if registry.get_entry("subtitles_make") is None:
        pytest.skip("media tools are not registered in this checkout")

    from agent.turn_tool_validation import validate_tool_calls

    agent = _agent({"read_workspace_file"})
    message = SimpleNamespace(tool_calls=[_ToolCall("subtitles_make")])

    verdict = validate_tool_calls(
        agent,
        message,
        "tool_calls",
        messages=[],
        conversation_history=None,
        api_call_count=1,
        effective_task_id="late-tool",
    )

    assert "subtitles_make" in agent.valid_tool_names
    assert verdict.mixed_invalid_batch is False
    # An accepted call proceeds; an unknown one is turned into an error result.
    assert verdict.action != "return"


def test_unknown_tool_is_still_rejected(monkeypatch):
    from agent.turn_tool_validation import validate_tool_calls

    agent = _agent({"read_workspace_file"})
    message = SimpleNamespace(tool_calls=[_ToolCall("definitely_not_a_tool")])
    agent._append_tool_error_results = lambda *_a, **_k: None

    verdict = validate_tool_calls(
        agent,
        message,
        "tool_calls",
        messages=[],
        conversation_history=None,
        api_call_count=1,
        effective_task_id="late-tool-unknown",
    )

    assert "definitely_not_a_tool" not in agent.valid_tool_names
    assert verdict.action == "return" or verdict.action == "continue"
