from __future__ import annotations

from dataclasses import dataclass
from types import SimpleNamespace

import pytest

from prism_core.adapters.hermes_compat import (
    HermesCompatibilityAdapter,
    HermesExecutionRequest,
    HermesExecutionResponse,
    HermesExecutionStatus,
    HermesModelGateway,
    HermesRuntimeExecutionBackend,
)
from prism_core.contracts import ModeId, ModeRequest
from prism_core.gateway import GatewayStatus
from prism_core.registry import ModeRegistry
from tests.prism_core.test_contracts import make_definition


@dataclass
class StreamingRunner:
    calls: list[HermesExecutionRequest]

    def execute(self, request, *, on_delta=None, on_agent=None):
        self.calls.append(request)
        if on_delta is not None:
            on_delta("first ")
            on_delta("second")
        return HermesExecutionResponse(answer="first second")

    def stream(self, request):
        raise AssertionError("streaming must not execute a second provider request")


def test_core_execution_forwards_deltas_without_running_a_second_request():
    runner = StreamingRunner([])
    adapter = HermesCompatibilityAdapter(ModeRegistry((make_definition(),)), runner)
    chunks: list[str] = []
    request = ModeRequest("hello", ModeId.UNIVERSAL, {}, "stored-session")

    result = adapter.execute(request, on_delta=chunks.append)

    assert result.final_answer == "first second"
    assert chunks == ["first ", "second"]
    assert len(runner.calls) == 1


def test_model_gateway_complete_forwards_deltas_through_core_once():
    runner = StreamingRunner([])
    gateway = HermesModelGateway(HermesCompatibilityAdapter(ModeRegistry((make_definition(),)), runner))
    chunks: list[str] = []

    result = gateway.complete(
        {"mode": "universal", "input": "hello", "session_id": "stored-session"},
        on_delta=chunks.append,
    )

    assert result.text == "first second"
    assert chunks == ["first ", "second"]
    assert len(runner.calls) == 1


def test_live_runtime_backend_forwards_provider_deltas_and_agent(monkeypatch):
    import hermes_cli.config as config_module
    import hermes_cli.oneshot as oneshot_module
    import hermes_cli.runtime_provider as runtime_provider_module
    import run_agent

    calls = {}

    class FakeAgent:
        def __init__(self, **kwargs):
            calls["init"] = kwargs

        def run_conversation(self, prompt, *, stream_callback=None, task_id=None):
            calls["run"] = (prompt, task_id)
            assert stream_callback is not None
            stream_callback("live delta")
            return {"final_response": "live answer"}

        def close(self):
            calls["closed"] = True

    choice = SimpleNamespace(provider="openai-codex", model="gpt-6-luna")
    monkeypatch.setattr(config_module, "load_config", lambda: {})
    monkeypatch.setattr(oneshot_module, "_resolve_model_and_provider", lambda *_: choice)
    monkeypatch.setattr(runtime_provider_module, "resolve_runtime_provider", lambda **_: {})
    monkeypatch.setattr(run_agent, "AIAgent", FakeAgent)

    request = HermesExecutionRequest(
        user_input="hello",
        session_id="stored-session",
        workspace_context={},
        mode_id="universal",
        mode_version="1.0.0",
        system_prompt_fragment="safe test mode",
        action_id="execution-1",
    )
    chunks: list[str] = []
    agents = []

    result = HermesRuntimeExecutionBackend().execute(
        request,
        on_delta=chunks.append,
        on_agent=agents.append,
    )

    assert result.answer == "live answer"
    assert chunks == ["live delta"]
    assert len(agents) == 1 and isinstance(agents[0], FakeAgent)
    assert calls["run"] == ("hello", "execution-1")
    assert calls["closed"] is True


@pytest.mark.parametrize(
    ("provider", "expected_message"),
    [
        # 0.1.10.61: without a saved key the single route gate names the
        # provider ("Провайдер opencode-go не имеет сохранённого ключа"); the
        # old "unavailable in this build" text is gone, and a keyed route is
        # no longer refused just because the build flag is absent.
        ("opencode-go", "не имеет сохранённого ключа"),
        ("opencode-free", "Unsupported Prism model provider"),
    ],
)
def test_live_runtime_backend_rejects_unavailable_or_unsupported_provider_before_model_resolution(
    monkeypatch, provider, expected_message
):
    import hermes_cli.config as config_module
    import hermes_cli.oneshot as oneshot_module
    monkeypatch.setenv("PRISM_MODEL_PROVIDER", provider)
    monkeypatch.setenv("PRISM_MODEL_NAME", "fixture-model")
    monkeypatch.delenv("PRISM_PRIVATE_BETA_BUILD", raising=False)
    monkeypatch.delenv("OPENCODE_GO_API_KEY", raising=False)
    monkeypatch.setattr(config_module, "load_config", lambda: {})

    def unexpected_model_resolution(*args, **kwargs):
        pytest.fail("retired provider reached model resolution")

    monkeypatch.setattr(oneshot_module, "_resolve_model_and_provider", unexpected_model_resolution)

    request = HermesExecutionRequest(
        user_input="hello",
        session_id="stored-session",
        workspace_context={},
        mode_id="universal",
        mode_version="1.0.0",
        system_prompt_fragment="safe test mode",
    )
    with pytest.raises(ValueError, match=expected_message):
        HermesRuntimeExecutionBackend().execute(request)


def test_live_runtime_backend_runs_a_keyed_provider_without_the_build_flag(monkeypatch):
    """0.1.10.61: the Flutter client's env (no `PRISM_PRIVATE_BETA_BUILD`) must
    still run a provider whose key is saved. This is the defect the release fixes:
    the route used to fail with "unavailable in this build" before the key check.
    """
    import hermes_cli.config as config_module
    import hermes_cli.oneshot as oneshot_module
    import hermes_cli.runtime_provider as runtime_provider_module
    import run_agent

    calls = {}

    class FakeAgent:
        def __init__(self, **kwargs):
            calls["init"] = kwargs

        def run_conversation(self, prompt, *, stream_callback=None, task_id=None):
            return {"final_response": "keyed answer"}

        def close(self):
            calls["closed"] = True

    chosen = {}

    def fake_resolve_model_and_provider(config, model=None, provider=None, *args, **kwargs):
        chosen["route"] = (provider, model)
        return SimpleNamespace(provider=provider, model=model)

    monkeypatch.setenv("PRISM_MODEL_PROVIDER", "deepseek")
    monkeypatch.setenv("PRISM_MODEL_NAME", "fixture-model")
    monkeypatch.delenv("PRISM_PRIVATE_BETA_BUILD", raising=False)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "synthetic-deepseek-saved-key")
    monkeypatch.setattr(config_module, "load_config", lambda: {})
    monkeypatch.setattr(oneshot_module, "_resolve_model_and_provider", fake_resolve_model_and_provider)
    monkeypatch.setattr(runtime_provider_module, "resolve_runtime_provider", lambda **_: {})
    monkeypatch.setattr(run_agent, "AIAgent", FakeAgent)

    request = HermesExecutionRequest(
        user_input="hello",
        session_id="stored-session",
        workspace_context={},
        mode_id="universal",
        mode_version="1.0.0",
        system_prompt_fragment="safe test mode",
    )

    result = HermesRuntimeExecutionBackend().execute(request)

    assert result.answer == "keyed answer"
    assert chosen["route"] == ("deepseek", "fixture-model")
    assert calls["closed"] is True


def test_user_requested_cancellation_remains_distinct_from_provider_failure():
    class CancelledRunner:
        def execute(self, request, *, on_delta=None, on_agent=None):
            return HermesExecutionResponse(
                answer="partial answer",
                status="cancelled",
                errors=("user_cancelled",),
            )

        def stream(self, request):
            return iter(())

    gateway = HermesModelGateway(
        HermesCompatibilityAdapter(ModeRegistry((make_definition(),)), CancelledRunner())
    )

    result = gateway.complete({"mode": "universal", "input": "hello", "session_id": "stored-session"})

    assert result.status is GatewayStatus.CANCELLED
    assert result.error == "user_cancelled"
    assert result.metadata["cancellation_origin"] == "user"


def test_provider_cancellation_is_not_reported_as_a_user_cancel():
    class ProviderCancelledRunner:
        def execute(self, request, *, on_delta=None, on_agent=None):
            return HermesExecutionResponse(
                answer="provider stopped",
                status="cancelled",
                errors=("provider_cancelled",),
            )

        def stream(self, request):
            return iter(())

    gateway = HermesModelGateway(
        HermesCompatibilityAdapter(ModeRegistry((make_definition(),)), ProviderCancelledRunner())
    )

    result = gateway.complete({"mode": "universal", "input": "hello", "session_id": "stored-session"})

    assert result.status is GatewayStatus.ERROR
    assert result.error == "provider_cancelled"


def test_live_runtime_backend_stops_before_model_call_when_cancel_is_already_requested(monkeypatch):
    import hermes_cli.config as config_module
    import hermes_cli.oneshot as oneshot_module
    import hermes_cli.runtime_provider as runtime_provider_module
    import run_agent

    calls = []

    class FakeAgent:
        def __init__(self, **kwargs):
            pass

        def run_conversation(self, prompt, *, stream_callback=None, task_id=None):
            calls.append((prompt, task_id))
            return {"final_response": "unexpected model call"}

        def close(self):
            calls.append("closed")

    choice = SimpleNamespace(provider="openai-codex", model="gpt-6-luna")
    monkeypatch.setattr(config_module, "load_config", lambda: {})
    monkeypatch.setattr(oneshot_module, "_resolve_model_and_provider", lambda *_: choice)
    monkeypatch.setattr(runtime_provider_module, "resolve_runtime_provider", lambda **_: {})
    monkeypatch.setattr(run_agent, "AIAgent", FakeAgent)

    request = HermesExecutionRequest(
        user_input="hello",
        session_id="stored-session",
        workspace_context={},
        mode_id="universal",
        mode_version="1.0.0",
        system_prompt_fragment="safe test mode",
        action_id="execution-cancelled",
    )

    result = HermesRuntimeExecutionBackend().execute(request, is_cancelled=lambda: True)

    assert result.status is HermesExecutionStatus.CANCELLED
    assert result.errors == ("user_cancelled",)
    assert calls == ["closed"]
