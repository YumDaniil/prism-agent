"""Checkpoint 1 behavioral acceptance tests for Universal.

These tests use the real Prism contracts and production registry.  They do not
read source text, initialize Hermes, load credentials, or open a network.
"""

from __future__ import annotations

import socket

import pytest

from prism_core.contracts import (
    AccessDecision,
    Capability,
    ModeId,
    ModeResult,
    ResultStatus,
    UnknownModeError,
    ValidationError,
)
from prism_modes import PRODUCTION_MODE_REGISTRY


def test_production_registry_contains_immutable_universal_definition() -> None:
    universal = PRODUCTION_MODE_REGISTRY.get("universal")

    assert universal.id.value == "universal"
    assert universal.label == "Universal"
    assert universal.state_namespace == "mode/universal"
    assert isinstance(universal.allowed_capabilities, frozenset)

    with pytest.raises(AttributeError):
        setattr(universal, "label", "Changed")
    with pytest.raises(AttributeError):
        setattr(universal, "allowed_capabilities", frozenset())


def test_unknown_mode_is_not_silently_resolved_as_universal() -> None:
    with pytest.raises(UnknownModeError) as error:
        PRODUCTION_MODE_REGISTRY.resolve_request(
            "not-a-mode",
            "hello",
            {},
            "checkpoint-1",
        )

    assert "unknown" in str(error.value).lower()


def test_universal_receives_read_only_internet_and_approval_gated_terminal_capabilities() -> None:
    universal = PRODUCTION_MODE_REGISTRY.get("universal")

    assert Capability.WEB_SEARCH in universal.allowed_capabilities
    assert Capability.WEB_EXTRACT in universal.allowed_capabilities
    # The terminal is available in every mode; mutating commands stay behind the
    # approval floor, so the capability itself is declared with APPROVAL_REQUIRED.
    assert Capability.TERMINAL_EXECUTE in universal.allowed_capabilities
    assert universal.approval_policy.decisions[Capability.TERMINAL_EXECUTE] is AccessDecision.APPROVAL_REQUIRED
    assert Capability.PUBLISH not in universal.allowed_capabilities
    assert Capability.MCP_EXTERNAL not in universal.allowed_capabilities

    request = PRODUCTION_MODE_REGISTRY.resolve_request(
        "universal",
        "Find current information",
        {},
        "internet-session",
        requested_capabilities=frozenset({Capability.WEB_SEARCH, Capability.WEB_EXTRACT}),
    )
    assert request.requested_capabilities == frozenset({Capability.WEB_SEARCH, Capability.WEB_EXTRACT})


def test_ordinary_mode_request_is_provider_independent_and_offline(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    for name in ("OPENAI_API_KEY", "CODEX_API_KEY", "HERMES_API_KEY"):
        monkeypatch.delenv(name, raising=False)

    def fail_if_network_is_attempted(*args, **kwargs):
        raise AssertionError("ModeRequest construction must not open a network socket")

    monkeypatch.setattr(socket, "socket", fail_if_network_is_attempted)

    request = PRODUCTION_MODE_REGISTRY.resolve_request(
        "universal",
        "read this local workspace",
        {"root": str(tmp_path)},
        "offline-session",
    )

    assert request.mode_id.value == "universal"
    assert request.session_id == "offline-session"
    assert request.workspace_context["root"] == str(tmp_path)


def test_success_cannot_claim_side_effect_without_verification() -> None:
    with pytest.raises(ValidationError):
        ModeResult(
            status=ResultStatus.SUCCESS,
            final_answer="wrote the file",
            mode_id=ModeId.UNIVERSAL,
            mode_version="1.0.0",
            changed_files=("output.txt",),
            verification_status="not_verified",
        )
