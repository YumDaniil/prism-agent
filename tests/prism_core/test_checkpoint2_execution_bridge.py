"""Checkpoint 2 tests for the provider-neutral execution bridge."""
from __future__ import annotations

from dataclasses import dataclass, field

import pytest

from prism_core.adapters.hermes_compat import (
    HermesCompatibilityAdapter,
    HermesExecutionResponse,
    create_hermes_execution_backend,
)
from prism_core.contracts import Capability, ModeId, ModeRequest, ResultStatus
from prism_core.gateway import GatewayStatus, StreamingMetadata
from prism_core.registry import ModeRegistry
from tests.prism_core.test_contracts import make_definition


@dataclass
class RecordingBackend:
    response: HermesExecutionResponse = field(
        default_factory=lambda: HermesExecutionResponse(answer="answer")
    )
    calls: list[object] = field(default_factory=list)
    chunks: tuple[str, ...] = ()

    def execute(self, request):
        self.calls.append(request)
        return self.response

    def stream(self, request):
        self.calls.append(request)
        yield from self.chunks


def make_gateway(backend):
    adapter = HermesCompatibilityAdapter(ModeRegistry((make_definition(),)), backend)
    from prism_core.adapters.hermes_compat import HermesModelGateway

    return HermesModelGateway(adapter, workspace_context={"root": "/workspace"})


def test_request_maps_context_mode_and_policy_metadata_without_credentials():
    backend = RecordingBackend()
    gateway = make_gateway(backend)

    result = gateway.complete(
        {
            "mode": "universal",
            "input": "hello",
            "session_id": "s-2",
            "workspace_context": {"root": "/workspace", "branch": "main"},
            "requested_capabilities": {Capability.FILE_READ},
            "plan_context": {"plan_id": "p-1"},
        }
    )

    assert result.status is GatewayStatus.SUCCESS
    request = backend.calls[0]
    assert request.session_id == "s-2"
    assert request.mode_id == ModeId.UNIVERSAL.value
    assert request.mode_version == "1.0.0"
    assert request.workspace_context["branch"] == "main"
    assert request.requested_capabilities == frozenset({Capability.FILE_READ.value})
    assert request.plan_context == {"plan_id": "p-1"}
    assert not any("key" in name or "token" in name for name in vars(request))


def test_backend_statuses_normalize_to_typed_gateway_results():
    for backend_status, expected in (("timeout", GatewayStatus.TIMEOUT), ("cancelled", GatewayStatus.ERROR)):
        gateway = make_gateway(RecordingBackend(response=HermesExecutionResponse(answer="", status=backend_status)))
        result = gateway.complete({"input": "hello"})
        assert result.status is expected
        assert result.text == ""
        if backend_status == "cancelled":
            assert result.error == "provider_cancelled"
            assert result.metadata == {"cancellation_origin": "provider"}


def test_streaming_is_exposed_only_as_provider_neutral_text_chunks():
    backend = RecordingBackend(chunks=("one", " two"))
    gateway = make_gateway(backend)

    chunks = list(gateway.stream({"input": "hello", "session_id": "stream-1"}))

    assert chunks == ["one", " two"]
    assert gateway.last_streaming == StreamingMetadata(streamed=True, chunks=2, completed=True)


def test_streaming_is_explicitly_unsupported_when_backend_has_no_stream():
    class NoStreamBackend:
        def execute(self, request):
            return HermesExecutionResponse(answer="answer")

    backend = NoStreamBackend()
    gateway = make_gateway(backend)

    with pytest.raises(NotImplementedError):
        list(gateway.stream({"input": "hello"}))


def test_runtime_backend_selection_is_explicit_and_keeps_fake_backend_available():
    fake = RecordingBackend()
    assert create_hermes_execution_backend("fake", fake_backend=fake) is fake
    with pytest.raises(ValueError, match="explicit runtime"):
        create_hermes_execution_backend("unknown")


def test_adapter_keeps_prism_policy_boundary_before_backend():
    backend = RecordingBackend()
    adapter = HermesCompatibilityAdapter(ModeRegistry((make_definition(),)), backend)
    request = ModeRequest(
        user_input="unsafe",
        mode_id=ModeId.UNIVERSAL,
        workspace_context={},
        session_id="s-3",
        requested_capabilities=frozenset({Capability.FILE_WRITE}),
    )

    with pytest.raises(ValueError):
        adapter.execute(request)
    assert backend.calls == []
