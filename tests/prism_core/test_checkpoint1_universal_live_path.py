"""Checkpoint 1 vertical Universal-to-Hermes execution contract."""
from __future__ import annotations

from dataclasses import dataclass, field

from prism_core.adapters.hermes_compat import (
    HermesExecutionRequest,
    HermesCompatibilityAdapter,
    HermesExecutionResponse,
    HermesModelGateway,
)
from prism_core.contracts import ModeId, ResultStatus
from prism_core.gateway import GatewayStatus
from prism_core.session import PrismSessionAdapter
from prism_core.universal import UniversalCheckout
from prism_modes import PRODUCTION_MODE_REGISTRY
from typing import cast


@dataclass
class RecordingHermesBackend:
    calls: list[object] = field(default_factory=list)

    def execute(self, request):
        self.calls.append(request)
        return HermesExecutionResponse(answer="offline Hermes answer")


@dataclass
class SessionDB:
    rows: dict[str, dict] = field(default_factory=dict)

    def create_session(self, session_id: str, source: str, **kwargs) -> str:
        self.rows.setdefault(session_id, {"id": session_id, "source": source, **kwargs})
        return session_id

    def get_session(self, session_id: str):
        return self.rows.get(session_id)

    def update_session_meta(self, session_id: str, model_config_json: str, model=None) -> None:
        self.rows[session_id]["model_config"] = model_config_json


def test_universal_text_crosses_gateway_hermes_backend_and_returns_safe_receipt(tmp_path):
    backend = RecordingHermesBackend()
    gateway = HermesModelGateway(
        HermesCompatibilityAdapter(PRODUCTION_MODE_REGISTRY, backend),
        workspace_context={"root": str(tmp_path)},
    )
    db = SessionDB()
    checkout = UniversalCheckout(
        session=PrismSessionAdapter(db, prism_home=str(tmp_path)),
        gateway=gateway,
        executor=None,
    )

    result = checkout.handle("What is two plus two?", session_id="checkpoint-1")

    assert result.status is ResultStatus.SUCCESS
    assert result.final_answer == "offline Hermes answer"
    assert result.receipt.metadata["execution_backend"] == "hermes-compatible"
    assert result.receipt.metadata["side_effects"] == ()
    assert result.receipt.metadata["tool_calls"] == ()
    assert result.receipt.metadata["mode"] == "universal"
    assert len(backend.calls) == 1
    request = cast(HermesExecutionRequest, backend.calls[0])
    assert request.user_input == "What is two plus two?"
    assert request.mode_id == ModeId.UNIVERSAL.value
    assert request.workspace_context == {"root": str(tmp_path)}
    # TERMINAL_EXECUTE is a mode contract grant, restored by the adapter even
    # though this request named only the read-only web capabilities.
    assert request.requested_capabilities == frozenset({"web_search", "web_extract", "terminal_execute"})


def test_gateway_normalizes_hermes_failure_without_exposing_provider_error(tmp_path):
    class FailingBackend:
        def execute(self, request):
            return HermesExecutionResponse(answer="", errors=("provider detail",))

    gateway = HermesModelGateway(
        HermesCompatibilityAdapter(PRODUCTION_MODE_REGISTRY, FailingBackend()),
        workspace_context={"root": str(tmp_path)},
    )

    result = gateway.complete({"mode": "universal", "input": "safe question", "session_id": "s1"})

    assert result.status is GatewayStatus.ERROR
    assert result.error == "provider_error"
    assert result.text == ""
    assert "provider detail" not in result.error


def test_unexpected_exception_is_reported_with_its_type_and_text(tmp_path, monkeypatch, caplog):
    """0.1.10.60: a bare provider_error hid the real cause of a failed turn."""
    import logging

    class ExplodingBackend:
        def execute(self, request):
            raise ConnectionRefusedError("connection refused by api.example.invalid:443")

    # The journal writes under HERMES_HOME; keep it inside the test sandbox.
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    gateway = HermesModelGateway(
        HermesCompatibilityAdapter(PRODUCTION_MODE_REGISTRY, ExplodingBackend()),
        workspace_context={"root": str(tmp_path)},
    )

    with caplog.at_level(logging.ERROR):
        result = gateway.complete({"mode": "universal", "input": "hi", "session_id": "s1"})

    assert result.status is GatewayStatus.ERROR
    assert result.error == (
        "provider_error:ConnectionRefusedError:"
        "connection refused by api.example.invalid:443"
    )
    assert result.text == ""
    # The traceback goes to the core log / journal, never to the error text.
    assert "Traceback" not in result.error
    logged = "\n".join(record.getMessage() for record in caplog.records)
    assert "provider_error:ConnectionRefusedError" in logged
    assert "Traceback" in logged
    journal = (tmp_path / "logs" / "errors.log").read_text(encoding="utf-8")
    assert "provider_error:ConnectionRefusedError" in journal
    assert "Traceback" in journal


def test_provider_error_code_redacts_credentials_and_stays_one_line():
    from prism_core.adapters.hermes_compat import provider_error_code

    code = provider_error_code(
        RuntimeError("401 for key sk-live-abcdef0123456789\nwith Authorization: Bearer abcdef0123456789")
    )

    assert code.startswith("provider_error:RuntimeError:")
    assert "\n" not in code
    assert "sk-live-abcdef0123456789" not in code
    assert "abcdef0123456789" not in code
    assert provider_error_code(ValueError("")) == "provider_error:ValueError:*"
