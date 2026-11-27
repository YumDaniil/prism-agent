from __future__ import annotations

from types import SimpleNamespace

import pytest

from prism_core.adapters import hermes_compat


class FakeAgent:
    """Stands in for AIAgent at the exact seams the live backend uses."""

    last_kwargs: dict = {}

    def __init__(self, **kwargs):
        type(self).last_kwargs = kwargs
        self.valid_tool_names = ()

    def run_conversation(self, content, **kwargs):
        reasoning_callback = self.last_kwargs.get("reasoning_callback")
        if reasoning_callback is not None:
            reasoning_callback("шаг 1: проверить вход")
        stream_callback = kwargs.get("stream_callback")
        if stream_callback is not None:
            stream_callback("Финальный ответ")
        return {
            "final_response": "<thought>шаг 1: проверить вход</thought>Финальный ответ",
            "last_reasoning": "шаг 1: проверить вход",
        }

    def close(self):
        pass


def _request() -> hermes_compat.HermesExecutionRequest:
    return hermes_compat.HermesExecutionRequest(
        user_input="hello",
        session_id="session-live-reasoning",
        workspace_context={},
        mode_id="universal",
        mode_version="1.0",
        system_prompt_fragment="",
    )


def test_live_backend_routes_reasoning_to_its_own_callback(monkeypatch):
    import hermes_cli.config
    import hermes_cli.oneshot
    import hermes_cli.runtime_provider
    import run_agent

    monkeypatch.setattr(hermes_cli.config, "load_config", lambda: {})
    monkeypatch.setattr(
        hermes_cli.oneshot,
        "_resolve_model_and_provider",
        lambda config, model, provider: SimpleNamespace(provider="test", model="test-model"),
    )
    monkeypatch.setattr(
        hermes_cli.runtime_provider,
        "resolve_runtime_provider",
        lambda requested=None, target_model=None: {
            "api_key": "test-key",
            "base_url": "http://127.0.0.1:1",
            "provider": "test",
            "requested_provider": "test",
            "api_mode": "chat_completions",
        },
    )
    monkeypatch.setattr(run_agent, "AIAgent", FakeAgent)

    answer_deltas: list[str] = []
    reasoning_deltas: list[str] = []
    tools: list[dict] = []

    backend = hermes_compat.HermesRuntimeExecutionBackend()
    response = backend.execute(
        _request(),
        on_delta=answer_deltas.append,
        on_reasoning=reasoning_deltas.append,
        on_tool=tools.append,
    )

    assert answer_deltas == ["Финальный ответ"]
    assert reasoning_deltas == ["шаг 1: проверить вход"]
    assert all("шаг 1" not in text for text in answer_deltas)
    assert response.answer == "Финальный ответ"
    assert response.reasoning == "шаг 1: проверить вход"
    assert "reasoning_callback" in FakeAgent.last_kwargs
    assert "tool_start_callback" in FakeAgent.last_kwargs
    assert "tool_complete_callback" in FakeAgent.last_kwargs


def test_live_backend_keeps_answer_empty_when_only_reasoning_was_returned(monkeypatch):
    import hermes_cli.config
    import hermes_cli.oneshot
    import hermes_cli.runtime_provider
    import run_agent

    class ReasoningOnlyAgent(FakeAgent):
        def run_conversation(self, content, **kwargs):
            callback = self.last_kwargs.get("reasoning_callback")
            if callback is not None:
                callback("только рассуждение")
            return {"final_response": "только рассуждение", "last_reasoning": "только рассуждение"}

    monkeypatch.setattr(hermes_cli.config, "load_config", lambda: {})
    monkeypatch.setattr(
        hermes_cli.oneshot,
        "_resolve_model_and_provider",
        lambda config, model, provider: SimpleNamespace(provider="test", model="test-model"),
    )
    monkeypatch.setattr(
        hermes_cli.runtime_provider,
        "resolve_runtime_provider",
        lambda requested=None, target_model=None: {
            "api_key": "test-key",
            "base_url": "http://127.0.0.1:1",
            "provider": "test",
            "requested_provider": "test",
            "api_mode": "chat_completions",
        },
    )
    monkeypatch.setattr(run_agent, "AIAgent", ReasoningOnlyAgent)

    response = hermes_compat.HermesRuntimeExecutionBackend().execute(
        _request(),
        on_reasoning=lambda text: None,
    )

    assert response.reasoning == "только рассуждение"
    assert response.answer == "", "the answer channel must not receive reasoning"


@pytest.mark.parametrize("tag", ["think", "thinking", "thought", "reasoning"])
def test_all_inline_reasoning_delimiters_are_removed(tag):
    raw = f"<{tag}>скрыто</{tag}>Ответ"
    assert hermes_compat.strip_reasoning_blocks(raw) == "Ответ"


def _install_fake_runtime(monkeypatch, agent_class):
    import hermes_cli.config
    import hermes_cli.oneshot
    import hermes_cli.runtime_provider
    import run_agent

    monkeypatch.setattr(hermes_cli.config, "load_config", lambda: {})
    monkeypatch.setattr(
        hermes_cli.oneshot,
        "_resolve_model_and_provider",
        lambda config, model, provider: SimpleNamespace(provider="test", model="test-model"),
    )
    monkeypatch.setattr(
        hermes_cli.runtime_provider,
        "resolve_runtime_provider",
        lambda requested=None, target_model=None: {
            "api_key": "test-key",
            "base_url": "http://127.0.0.1:1",
            "provider": "test",
            "requested_provider": "test",
            "api_mode": "chat_completions",
        },
    )
    monkeypatch.setattr(run_agent, "AIAgent", agent_class)


@pytest.mark.parametrize(
    ("tool_result", "expected_error", "expected_text"),
    [
        ({"success": False, "error": "boom"}, True, "boom"),
        ("Error: nope", True, "Error: nope"),
        ("Traceback (most recent call last): ...", True, "Traceback (most recent call last): ..."),
        ("ok", False, ""),
        ({"success": True, "result": "ok"}, False, ""),
    ],
)
def test_completed_tool_results_expose_only_explicit_failures(
    monkeypatch, tool_result, expected_error, expected_text
):
    """The card gets a failure state only when the result says so."""

    class ToolAgent(FakeAgent):
        def run_conversation(self, content, **kwargs):
            self.last_kwargs["tool_start_callback"]("call-1", "terminal", {"command": "ls"})
            self.last_kwargs["tool_complete_callback"](
                "call-1", "terminal", {"command": "ls"}, tool_result
            )
            return {"final_response": "ok", "last_reasoning": ""}

    _install_fake_runtime(monkeypatch, ToolAgent)

    events: list[dict] = []
    hermes_compat.HermesRuntimeExecutionBackend().execute(
        _request(),
        on_tool=events.append,
    )

    assert [event["phase"] for event in events] == ["start", "complete"]
    assert events[0]["name"] == "terminal"
    assert events[0]["arguments"] == {"command": "ls"}
    completion = events[1]
    assert completion["result"] == tool_result
    if expected_error:
        assert completion["is_error"] is True
        assert completion["error"] == expected_text
    else:
        assert "is_error" not in completion
        assert "error" not in completion
