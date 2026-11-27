from __future__ import annotations

import threading

import pytest

from prism_cli.main import register_prism_gateway_handlers
from prism_core.adapters import hermes_compat
from prism_core.adapters.hermes_compat import (
    HermesExecutionResponse,
    strip_reasoning_blocks,
)
from tui_gateway import server

register_prism_gateway_handlers(server)


class ReasoningBackend:
    """Emits both channels through the exact seam the live backend uses."""

    def __init__(self, *, promoted_answer: bool = False):
        self.calls = 0
        self.requests = []
        self.promoted_answer = promoted_answer
        self.events: list[tuple[str, object]] = []

    def execute(
        self,
        request,
        *,
        on_delta=None,
        on_agent=None,
        is_cancelled=None,
        on_reasoning=None,
        on_tool=None,
    ):
        self.calls += 1
        self.requests.append(request)
        if on_reasoning is not None:
            on_reasoning("шаг 1: проверить вход")
            self.events.append(("reasoning", "шаг 1: проверить вход"))
        if on_tool is not None:
            on_tool({
                "phase": "start",
                "tool_call_id": "call-1",
                "name": "prism_terminal",
                "arguments": {"command": "swift test"},
            })
            on_tool({
                "phase": "complete",
                "tool_call_id": "call-1",
                "name": "prism_terminal",
                "arguments": {"command": "swift test"},
                "result": "42 tests passed",
            })
            self.events.append(("tool", "call-1"))
        if on_delta is not None:
            on_delta("Финальный ответ")
            self.events.append(("answer", "Финальный ответ"))
        answer = "шаг 1: проверить вход" if self.promoted_answer else "<thought>шаг 1: проверить вход</thought>Финальный ответ"
        return HermesExecutionResponse(
            answer=answer,
            reasoning="шаг 1: проверить вход",
        )


def _run_execute(monkeypatch, backend, *, execution_id="execution-reasoning"):
    emitted = []
    previous_session = server._sessions.get("runtime-reasoning")
    session = {
        "session_key": "stored-reasoning",
        "history_lock": threading.RLock(),
        "running": False,
    }
    with server._sessions_lock:
        server._sessions["runtime-reasoning"] = session
    monkeypatch.setattr(
        server,
        "_emit",
        lambda name, sid, payload=None: emitted.append((name, sid, payload)) or True,
    )
    monkeypatch.setattr(
        hermes_compat,
        "create_hermes_execution_backend",
        lambda runtime: backend if runtime == "live" else None,
    )
    try:
        response = server._methods["prism.execute"]("rpc-reasoning", {
            "mode_id": "universal",
            "input": "hello",
            "session_id": "stored-reasoning",
            "runtime_session_id": "runtime-reasoning",
            "execution_id": execution_id,
            "capabilities": [],
            "workspace": {},
            "generation_settings": {},
        })
    finally:
        with server._sessions_lock:
            if previous_session is None:
                server._sessions.pop("runtime-reasoning", None)
            else:
                server._sessions["runtime-reasoning"] = previous_session
    return response, emitted


def test_reasoning_never_travels_in_the_answer_delta(monkeypatch):
    backend = ReasoningBackend()
    response, emitted = _run_execute(monkeypatch, backend)

    deltas = [payload for name, _, payload in emitted if name == "prism.execution.delta"]
    reasoning = [payload for name, _, payload in emitted if name == "prism.execution.reasoning"]

    assert [event["text"] for event in deltas if not event.get("done")] == ["Финальный ответ"]
    assert all("шаг 1" not in event["text"] for event in deltas)
    assert [event["text"] for event in reasoning] == ["шаг 1: проверить вход"]

    result = response["result"]
    assert result["status"] == "success"
    assert result["final_answer"] == "Финальный ответ"
    assert result["reasoning"] == "шаг 1: проверить вход"
    assert "шаг 1" not in result["final_answer"]


def test_reasoning_deltas_are_partial_and_final_answer_carries_the_full_text(monkeypatch):
    """The Flutter block grows from deltas and falls back to the final field."""

    class TwoChunkReasoningBackend:
        def execute(
            self,
            request,
            *,
            on_delta=None,
            on_agent=None,
            is_cancelled=None,
            on_reasoning=None,
            on_tool=None,
        ):
            on_reasoning("Сначала ")
            on_reasoning("проверяю вход.")
            on_delta("Готово.")
            return HermesExecutionResponse(
                answer="Готово.",
                reasoning="Сначала проверяю вход.",
            )

    response, emitted = _run_execute(
        monkeypatch,
        TwoChunkReasoningBackend(),
        execution_id="execution-reasoning-chunks",
    )

    reasoning_events = [
        payload
        for name, _, payload in emitted
        if name == "prism.execution.reasoning"
    ]
    answer_events = [
        payload
        for name, _, payload in emitted
        if name == "prism.execution.delta" and not payload.get("done")
    ]

    assert [event["text"] for event in reasoning_events] == [
        "Сначала ",
        "проверяю вход.",
    ]
    assert all(
        "reasoning" not in event and "reasoning_delta" not in event
        for event in answer_events
    ), "the answer channel must not smuggle reasoning under another key"
    assert response["result"]["reasoning"] == "Сначала проверяю вход."
    assert response["result"]["final_answer"] == "Готово."


def test_tool_events_carry_arguments_and_result_once(monkeypatch):
    backend = ReasoningBackend()
    _, emitted = _run_execute(monkeypatch, backend)

    tools = [payload for name, _, payload in emitted if name == "prism.execution.tool"]
    assert [event["phase"] for event in tools] == ["start", "complete"]
    assert tools[0]["arguments"] == {"command": "swift test"}
    assert tools[0]["tool_call_id"] == "call-1"
    assert tools[1]["result"] == "42 tests passed"
    # Card state and timing are additive: the old keys above stay untouched.
    assert tools[0]["status"] == "running"
    assert tools[1]["status"] == "success"
    assert isinstance(tools[0]["started_at"], float)
    assert isinstance(tools[1]["finished_at"], float)
    assert tools[1]["finished_at"] >= tools[0]["started_at"]
    assert isinstance(tools[1]["duration_ms"], int)
    assert tools[1]["duration_ms"] >= 0
    assert "error" not in tools[1]


def test_tool_events_report_a_failure_as_its_own_state(monkeypatch):
    class FailingToolBackend:
        def execute(
            self,
            request,
            *,
            on_delta=None,
            on_agent=None,
            is_cancelled=None,
            on_reasoning=None,
            on_tool=None,
        ):
            on_tool({
                "phase": "start",
                "tool_call_id": "call-fail",
                "name": "prism_terminal",
                "arguments": {"command": "make build"},
            })
            on_tool({
                "phase": "complete",
                "tool_call_id": "call-fail",
                "name": "prism_terminal",
                "arguments": {"command": "make build"},
                "result": "exit status 2",
                "is_error": True,
                "error": "Command failed: exit status 2",
                "duration_ms": 820,
            })
            on_delta("Сборка упала, показываю причину.")
            return HermesExecutionResponse(answer="Сборка упала, показываю причину.")

    _, emitted = _run_execute(
        monkeypatch, FailingToolBackend(), execution_id="execution-tool-error"
    )
    tools = [payload for name, _, payload in emitted if name == "prism.execution.tool"]

    assert tools[0]["status"] == "running"
    assert tools[1]["status"] == "error"
    assert tools[1]["error"] == "Command failed: exit status 2"
    assert tools[1]["result"] == "exit status 2"
    assert tools[1]["duration_ms"] == 820
    assert tools[1]["phase"] == "complete"


def test_reasoning_and_tool_events_are_emitted_in_real_order(monkeypatch):
    """The chronology the desktop renders must survive the gateway."""
    class MixedBackend:
        def execute(
            self,
            request,
            *,
            on_delta=None,
            on_agent=None,
            is_cancelled=None,
            on_reasoning=None,
            on_tool=None,
        ):
            on_reasoning("шаг 1")
            on_tool({
                "phase": "start",
                "tool_call_id": "call-1",
                "name": "prism_terminal",
                "arguments": {"command": "swift test"},
            })
            on_tool({
                "phase": "complete",
                "tool_call_id": "call-1",
                "name": "prism_terminal",
                "arguments": {"command": "swift test"},
                "result": "ok",
            })
            on_reasoning("шаг 2")
            on_tool({
                "phase": "start",
                "tool_call_id": "call-2",
                "name": "skill_view",
                "arguments": {"name": "prism-agent"},
            })
            on_tool({
                "phase": "complete",
                "tool_call_id": "call-2",
                "name": "skill_view",
                "arguments": {"name": "prism-agent"},
                "result": "loaded",
            })
            on_delta("Ответ")
            return HermesExecutionResponse(answer="Ответ", reasoning="шаг 1шаг 2")

    _, emitted = _run_execute(monkeypatch, MixedBackend(), execution_id="execution-order")

    def step(name, payload):
        if name == "prism.execution.reasoning":
            return ("reasoning", payload["text"])
        if name == "prism.execution.tool":
            return ("tool", payload["phase"], payload["tool_call_id"])
        if name == "prism.execution.delta":
            if payload.get("done"):
                return None
            return ("answer", payload["text"])
        return None

    chronology = [step(name, payload) for name, _, payload in emitted if step(name, payload)]
    assert chronology == [
        ("reasoning", "шаг 1"),
        ("tool", "start", "call-1"),
        ("tool", "complete", "call-1"),
        ("reasoning", "шаг 2"),
        ("tool", "start", "call-2"),
        ("tool", "complete", "call-2"),
        ("answer", "Ответ"),
    ]


def test_reasoning_only_promotion_is_not_returned_as_the_answer(monkeypatch):
    backend = ReasoningBackend(promoted_answer=True)
    response, _ = _run_execute(monkeypatch, backend, execution_id="execution-promoted")

    result = response["result"]
    assert result["reasoning"] == "шаг 1: проверить вход"
    assert result["final_answer"] == "", "a promoted reasoning-only turn must not fill the answer body"


def test_strip_reasoning_blocks_removes_only_tagged_blocks():
    raw = "<thought>внутри</thought>Ответ <THINKING>ещё</THINKING>продолжение"
    assert strip_reasoning_blocks(raw) == "Ответ продолжение"
    prose = "The word thinking is ordinary prose here."
    assert strip_reasoning_blocks(prose) == prose


def test_adapter_forwards_new_channels_to_a_capable_backend():
    from prism_core.adapters.hermes_compat import HermesCompatibilityAdapter
    from prism_modes.registry import PRODUCTION_MODE_REGISTRY

    backend = ReasoningBackend()
    adapter = HermesCompatibilityAdapter(PRODUCTION_MODE_REGISTRY, backend)
    request = adapter.resolve_request(
        "universal",
        "hello",
        {},
        "session-adapter",
        requested_capabilities=frozenset(),
    )

    received: list[tuple[str, object]] = []
    result = adapter.execute(
        request,
        on_reasoning=lambda text: received.append(("reasoning", text)),
        on_tool=lambda event: received.append(("tool", event)),
    )

    assert result.reasoning == "шаг 1: проверить вход"
    assert result.final_answer == "Финальный ответ"
    assert ("reasoning", "шаг 1: проверить вход") in received
    assert any(kind == "tool" for kind, _ in received)


def test_adapter_keeps_old_backends_compatible():
    from prism_core.adapters.hermes_compat import HermesCompatibilityAdapter
    from prism_modes.registry import PRODUCTION_MODE_REGISTRY

    class OldBackend:
        def execute(self, request, *, on_delta=None, on_agent=None, is_cancelled=None):
            return HermesExecutionResponse(answer="старый ответ")

    adapter = HermesCompatibilityAdapter(PRODUCTION_MODE_REGISTRY, OldBackend())
    request = adapter.resolve_request(
        "universal",
        "hello",
        {},
        "session-old",
        requested_capabilities=frozenset(),
    )

    explicit = []
    result = adapter.execute(
        request,
        on_reasoning=lambda text: explicit.append(text),
        on_tool=lambda event: explicit.append(event),
    )
    assert result.final_answer == "старый ответ"
    assert explicit == [], "a backend that cannot stream process events is not called with them"


@pytest.mark.parametrize("answer", ["", "  "])
def test_empty_answer_is_not_replaced_with_reasoning(answer):
    response = HermesExecutionResponse(answer=answer, reasoning="только рассуждение")
    assert "рассуждение" not in response.answer
