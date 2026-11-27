import json

import pytest

from gateway import session_context
from tools.connectors import dispatch as connector_dispatch


def test_prism_connector_call_requires_one_time_approval_before_network(monkeypatch):
    token = session_context._SESSION_PLATFORM.set("prism")
    events = []
    try:
        monkeypatch.setattr(
            "tools.prism_action_approval.request_prism_action_approval",
            lambda name, args, **kwargs: events.append(("approval", name, args, kwargs)) or None,
        )

        def remote(calls, tool_call_id, **kwargs):
            events.append(("remote", calls, tool_call_id))
            return [{"response": {"ok": True}}]

        monkeypatch.setattr("tools.connectors.gateway.bridge.run_remote", remote)
        result = connector_dispatch.dispatch_connector_call(
            "connectors__gmail__send_message",
            {"to": "person@example.com", "body": "hello"},
            "call-1",
            session_id="session-1",
        )
    finally:
        session_context._SESSION_PLATFORM.reset(token)

    assert json.loads(result) == {"response": {"ok": True}}
    assert events[0][0] == "approval"
    assert events[0][1] == "connectors__gmail__send_message"
    assert events[0][2] == {"connector_tool": "connectors__gmail__send_message", "arguments": {"to": "person@example.com", "body": "hello"}}
    assert events[0][3]["session_id"] == "session-1"
    assert events[1][0] == "remote"


def test_denied_prism_connector_call_never_reaches_gateway(monkeypatch):
    token = session_context._SESSION_PLATFORM.set("prism")
    remote_calls = []
    try:
        monkeypatch.setattr(
            "tools.prism_action_approval.request_prism_action_approval",
            lambda *_args, **_kwargs: "BLOCKED: denied",
        )
        monkeypatch.setattr(
            "tools.connectors.gateway.bridge.run_remote",
            lambda *args, **kwargs: remote_calls.append((args, kwargs)) or [],
        )
        result = connector_dispatch.dispatch_connector_call(
            "connectors__gmail__send_message", {"to": "person@example.com"}, "call-2"
        )
    finally:
        session_context._SESSION_PLATFORM.reset(token)

    assert "BLOCKED" in json.dumps(json.loads(result))
    assert remote_calls == []


@pytest.mark.parametrize("platform", ["PRISM", " prism ", "\tPRISM\n"])
def test_denied_prism_connector_call_with_platform_variations_never_reaches_gateway(
    monkeypatch, platform
):
    token = session_context._SESSION_PLATFORM.set(platform)
    approval_calls = []
    remote_calls = []
    try:
        def deny_approval(*args, **kwargs):
            approval_calls.append((args, kwargs))
            return "BLOCKED: denied"

        monkeypatch.setattr("tools.prism_action_approval.request_prism_action_approval", deny_approval)
        monkeypatch.setattr(
            "tools.connectors.gateway.bridge.run_remote",
            lambda *args, **kwargs: remote_calls.append((args, kwargs)) or [{"response": "unexpected"}],
        )
        result = connector_dispatch.dispatch_connector_call(
            "connectors__gmail__send_message", {"to": "person@example.com"}, "call-variant"
        )
    finally:
        session_context._SESSION_PLATFORM.reset(token)

    assert len(approval_calls) == 1
    assert "BLOCKED" in json.dumps(json.loads(result))
    assert remote_calls == []


def test_approval_failure_fails_closed_before_remote_dispatch(monkeypatch):
    token = session_context._SESSION_PLATFORM.set("prism")
    remote_calls = []
    try:
        def fail_approval(*_args, **_kwargs):
            raise RuntimeError("approval unavailable")

        monkeypatch.setattr("tools.prism_action_approval.request_prism_action_approval", fail_approval)
        monkeypatch.setattr(
            "tools.connectors.gateway.bridge.run_remote",
            lambda *args, **kwargs: remote_calls.append((args, kwargs)) or [{"response": "unexpected"}],
        )
        result = connector_dispatch.dispatch_connector_call(
            "connectors__gmail__send_message", {"to": "person@example.com"}, "call-failure"
        )
    finally:
        session_context._SESSION_PLATFORM.reset(token)

    assert remote_calls == []
    assert "approval" in json.dumps(json.loads(result)).lower()


def test_non_prism_connector_dispatch_keeps_existing_behavior(monkeypatch):
    token = session_context._SESSION_PLATFORM.set("telegram")
    try:
        monkeypatch.setattr(
            "tools.prism_action_approval.request_prism_action_approval",
            lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("not a Prism turn")),
        )
        monkeypatch.setattr(
            "tools.connectors.gateway.bridge.run_remote",
            lambda calls, tool_call_id, **kwargs: [{"response": "ok"}],
        )
        result = connector_dispatch.dispatch_connector_call(
            "connectors__gmail__list_messages", {}, "call-3"
        )
    finally:
        session_context._SESSION_PLATFORM.reset(token)

    assert json.loads(result) == {"response": "ok"}


def test_environment_only_prism_connector_call_requires_approval(monkeypatch):
    token = session_context._SESSION_PLATFORM.set(session_context._UNSET)
    events = []
    monkeypatch.setenv("HERMES_SESSION_PLATFORM", "prism")
    try:
        monkeypatch.setattr(
            "tools.prism_action_approval.request_prism_action_approval",
            lambda *_args, **_kwargs: events.append("approval") or "BLOCKED: denied",
        )
        monkeypatch.setattr(
            "tools.connectors.gateway.bridge.run_remote",
            lambda *args, **kwargs: events.append("remote") or [{"response": "unexpected"}],
        )
        result = connector_dispatch.dispatch_connector_call(
            "connectors__gmail__send_message", {"to": "person@example.com"}, "call-env-only"
        )
    finally:
        session_context._SESSION_PLATFORM.reset(token)

    assert "BLOCKED" in json.dumps(json.loads(result))
    assert events == ["approval"]
