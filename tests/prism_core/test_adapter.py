from __future__ import annotations

import importlib
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Iterator

import pytest

import prism_core.adapters.hermes_compat as hermes_compat
from prism_core.adapters.hermes_compat import (
    HermesCompatibilityAdapter,
    HermesExecutionResponse,
    HermesExecutionRequest,
    HermesModelGateway,
    HermesRuntimeExecutionBackend,
)
from prism_core.contracts import GenerationSettings, ModeId, ModeRequest, ResultStatus, UnknownModeError, UnsupportedVersionError
from prism_core.registry import ModeRegistry
from tests.prism_core.test_contracts import make_definition


@dataclass
class FakeHermesRunner:
    calls: list[HermesExecutionRequest]

    def execute(self, request):
        self.calls.append(request)
        return HermesExecutionResponse(answer="offline result", verification_status="verified")

    def stream(self, request) -> Iterator[str]:
        return iter(("offline result",))


@dataclass
class ResponseRunner:
    response: HermesExecutionResponse

    def execute(self, request):
        return self.response

    def stream(self, request) -> Iterator[str]:
        return iter((self.response.answer,))


def test_adapter_is_the_only_boundary_used_by_core_request() -> None:
    runner = FakeHermesRunner([])
    adapter = HermesCompatibilityAdapter(ModeRegistry((make_definition(),)), runner)
    request = ModeRequest(
        user_input="hello",
        mode_id=ModeId.UNIVERSAL,
        workspace_context={"root": "/tmp/prism-test"},
        session_id="session-1",
    )

    result = adapter.execute(request)

    assert result.status is ResultStatus.SUCCESS
    assert result.final_answer == "offline result"
    assert result.mode_id is ModeId.UNIVERSAL
    assert len(runner.calls) == 1
    assert runner.calls[0].mode_id == ModeId.UNIVERSAL.value


def test_adapter_rejects_unknown_mode_before_runner() -> None:
    runner = FakeHermesRunner([])
    adapter = HermesCompatibilityAdapter(ModeRegistry((make_definition(ModeId.CODER),)), runner)
    request = ModeRequest(
        user_input="hello",
        mode_id=ModeId.UNIVERSAL,
        workspace_context={},
        session_id="session-1",
    )
    with pytest.raises(UnknownModeError):
        adapter.execute(request)
    assert runner.calls == []


@pytest.mark.parametrize(
    ("status", "expected_error"),
    [
        ("timeout", "provider_timeout"),
        ("cancelled", "provider_cancelled"),
    ],
)
def test_adapter_normalizes_timeout_and_cancellation(status: str, expected_error: str) -> None:
    adapter = HermesCompatibilityAdapter(
        ModeRegistry((make_definition(),)),
        ResponseRunner(HermesExecutionResponse(answer="not completed", status=status)),
    )
    request = ModeRequest("hello", ModeId.UNIVERSAL, {}, "session-1")

    result = adapter.execute(request)

    assert result.status is ResultStatus.FAILED
    assert result.errors == (expected_error,)


def test_adapter_normalizes_approval_required_without_executing_a_second_path() -> None:
    adapter = HermesCompatibilityAdapter(
        ModeRegistry((make_definition(),)),
        ResponseRunner(
            HermesExecutionResponse(
                answer="Approval is required.",
                status="approval_required",
                pending_approvals=("file_write",),
            )
        ),
    )
    result = adapter.execute(ModeRequest("write this", ModeId.UNIVERSAL, {}, "session-1"))

    assert result.status is ResultStatus.PENDING_APPROVAL
    assert result.pending_approvals == ("file_write",)


def test_model_gateway_preserves_approval_state_and_receipt_metadata() -> None:
    adapter = HermesCompatibilityAdapter(
        ModeRegistry((make_definition(),)),
        ResponseRunner(HermesExecutionResponse(
            answer="Approval is required.",
            status="approval_required",
            pending_approvals=("file_write",),
            receipt="receipt-1",
        )),
    )

    result = HermesModelGateway(adapter).complete({
        "mode": "universal", "input": "write this", "session_id": "session-1"})

    assert result.status.value == "pending_approval"
    assert result.metadata == {
        "execution_backend": "hermes-compatible",
        "pending_approvals": ("file_write",),
        "receipt": "receipt-1",
    }


def test_model_gateway_forwards_supported_mode_version_to_fake_backend() -> None:
    runner = FakeHermesRunner([])
    adapter = HermesCompatibilityAdapter(ModeRegistry((make_definition(),)), runner)

    result = HermesModelGateway(adapter).complete({
        "mode": "universal",
        "mode_version": "1.0.0",
        "input": "read this",
        "session_id": "session-1",
    })

    assert result.status.value == "success"
    assert result.error is None
    assert runner.calls[0].mode_version == "1.0.0"


def test_model_gateway_forwards_generation_settings_as_a_typed_core_field() -> None:
    runner = FakeHermesRunner([])
    adapter = HermesCompatibilityAdapter(ModeRegistry((make_definition(),)), runner)

    result = HermesModelGateway(adapter).complete({
        "mode": "universal",
        "input": "read this",
        "session_id": "session-1",
        "workspace_context": {"workspace_root": "/safe/workspace"},
        "generation_settings": {
            "reasoning_effort": "high",
            "max_response_tokens": 2048,
            "max_tool_steps": 7,
        },
    })

    assert result.status.value == "success"
    settings = runner.calls[0].generation_settings
    assert settings.reasoning_effort == "high"
    assert settings.max_response_tokens == 2048
    assert settings.max_tool_steps == 7
    assert "generation_settings" not in runner.calls[0].workspace_context


def test_runtime_backend_maps_generation_settings_to_agent_constructor(monkeypatch) -> None:
    config_module = importlib.import_module("hermes_cli.config")
    oneshot_module = importlib.import_module("hermes_cli.oneshot")
    provider_module = importlib.import_module("hermes_cli.runtime_provider")
    run_agent_module = importlib.import_module("run_agent")
    captured: dict = {}

    class CapturingAgent:
        def __init__(self, **kwargs):
            captured.update(kwargs)

        def run_conversation(self, user_input, **kwargs):
            return {"final_response": "offline runtime fixture", "interrupted": False}

        def close(self):
            pass

    monkeypatch.setattr(config_module, "load_config", lambda: {})
    monkeypatch.setattr(
        oneshot_module,
        "_resolve_model_and_provider",
        lambda *_args, **_kwargs: SimpleNamespace(provider="fixture", model="fixture-model"),
    )
    monkeypatch.setattr(
        provider_module,
        "resolve_runtime_provider",
        lambda **_kwargs: {
            "provider": "fixture", "requested_provider": "fixture", "api_mode": "openai",
            "api_key": None, "base_url": "https://example.invalid",
        },
    )
    monkeypatch.setattr(run_agent_module, "AIAgent", CapturingAgent)
    monkeypatch.setattr(hermes_compat, "_resolve_prism_model_route", lambda *_args, **_kwargs: None)

    response = HermesRuntimeExecutionBackend().execute(HermesExecutionRequest(
        user_input="fixture only",
        session_id="generation-settings-test",
        workspace_context={},
        mode_id="universal",
        mode_version="1.0.0",
        system_prompt_fragment="",
        generation_settings=GenerationSettings("high", 2048, 7),
    ))

    assert response.answer == "offline runtime fixture"
    assert captured["reasoning_config"] == {"enabled": True, "effort": "high"}
    assert captured["max_tokens"] == 2048
    assert captured["max_iterations"] == 7


def test_registry_rejects_unsupported_mode_version_before_fake_backend() -> None:
    runner = FakeHermesRunner([])
    adapter = HermesCompatibilityAdapter(ModeRegistry((make_definition(),)), runner)

    with pytest.raises(UnsupportedVersionError):
        adapter.resolve_request("universal", "read this", {}, "session-1", mode_version="9.9.9")

    assert runner.calls == []
