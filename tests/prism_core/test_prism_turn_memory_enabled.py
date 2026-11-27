"""Prism turns must run with chat memory enabled.

0.1.8.1 shipped with ``skip_memory=True`` in the Prism execution adapter: the
provider was configured for the desktop agent, but every Prism turn built a
fresh ``AIAgent`` with memory switched off, so nothing was ever recorded and the
recall block never reached the prompt.
"""

from __future__ import annotations

import pytest

from prism_core.adapters import hermes_compat


class _Captured(Exception):
    """Raised by the fake AIAgent so the test stops before any model call."""

    def __init__(self, kwargs: dict) -> None:
        self.kwargs = kwargs
        super().__init__("captured")


class _Choice:
    provider = "commandcode"
    model = "deepseek/deepseek-v4.1-flash"


def _run_with_capture(monkeypatch) -> dict:
    captured: dict = {}

    def fake_agent(**kwargs):
        captured.update(kwargs)
        raise _Captured(kwargs)

    import run_agent

    monkeypatch.setattr(run_agent, "AIAgent", fake_agent)
    import hermes_cli.oneshot as oneshot
    import hermes_cli.runtime_provider as runtime_provider

    monkeypatch.setattr(runtime_provider, "resolve_runtime_provider", lambda **kw: {"api_key": "test"})
    monkeypatch.setattr(oneshot, "_resolve_model_and_provider", lambda *a, **kw: _Choice())
    monkeypatch.setattr(hermes_compat, "_compose_system_instruction", lambda *a, **kw: "prompt")

    request = hermes_compat.HermesExecutionRequest(
        user_input="привет",
        session_id="test-session",
        workspace_context={},
        mode_id="default",
        mode_version="1",
        system_prompt_fragment="",
    )
    backend = hermes_compat.HermesRuntimeExecutionBackend()
    with pytest.raises(_Captured):
        backend.execute(request)
    return captured


def test_prism_turns_run_with_memory_enabled(monkeypatch):
    kwargs = _run_with_capture(monkeypatch)
    assert kwargs["skip_memory"] is False
    assert "memory" in kwargs["enabled_toolsets"]
    # Prism still keeps project rule files out of the prompt.
    assert kwargs["skip_context_files"] is True


def test_memory_toolset_is_added_only_once(monkeypatch):
    kwargs = _run_with_capture(monkeypatch)
    toolsets = list(kwargs["enabled_toolsets"])
    assert toolsets.count("memory") == 1
