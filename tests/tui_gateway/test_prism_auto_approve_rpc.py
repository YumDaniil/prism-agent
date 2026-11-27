"""The native switch reaches Core over the documented approval RPCs."""

from __future__ import annotations

from contextlib import contextmanager

import pytest

from gateway import session_context
from prism_cli.main import register_prism_gateway_handlers
from tools import approval
from tools.approval_context import reset_current_session_key, set_current_session_key
from tools.prism_auto_approve import (
    auto_approval_journal,
    auto_approve_all_actions_enabled,
    reset_auto_approval_state,
)
from tui_gateway import server

register_prism_gateway_handlers(server)


def _assert_flags(payload: dict, *, enabled: bool, irreversible: bool) -> None:
    """The RPC returns extra diagnostics; only the flags and scope are contractual."""
    assert payload["enabled"] is enabled
    assert payload["irreversible"] is irreversible
    assert payload["scope"] == "all_actions"


@pytest.fixture(autouse=True)
def _clean_auto_approval_state():
    reset_auto_approval_state()
    yield
    reset_auto_approval_state()


@contextmanager
def prism_session(session_key="prism-auto-rpc-session", *, runtime_id="prism-auto-rpc-runtime"):
    payloads = []

    def notify(payload):
        payloads.append(dict(payload))

    approval.register_gateway_notify(session_key, notify)
    platform_token = session_context._SESSION_PLATFORM.set("prism")
    key_token = session_context._SESSION_KEY.set(session_key)
    ui_token = session_context._SESSION_UI_SESSION_ID.set(runtime_id)
    approval_token = set_current_session_key(session_key)
    try:
        yield runtime_id, payloads
    finally:
        reset_current_session_key(approval_token)
        session_context._SESSION_UI_SESSION_ID.reset(ui_token)
        session_context._SESSION_KEY.reset(key_token)
        session_context._SESSION_PLATFORM.reset(platform_token)
        approval.unregister_gateway_notify(session_key)


def test_set_and_get_rpcs_toggle_the_same_process_state():
    set_handler = server._methods["prism.approvals.set_auto_approve"]
    get_handler = server._methods["prism.approvals.get_auto_approve"]

    enabled = set_handler(1, {"enabled": True})
    _assert_flags(enabled["result"], enabled=True, irreversible=False)
    assert auto_approve_all_actions_enabled() is True

    read_back = get_handler(2, {})
    _assert_flags(read_back["result"], enabled=True, irreversible=False)

    disabled = set_handler(3, {"enabled": False})
    assert disabled["result"]["enabled"] is False
    assert get_handler(4, {})["result"]["enabled"] is False


def test_set_rpc_rejects_a_non_boolean_value():
    response = server._methods["prism.approvals.set_auto_approve"](1, {"enabled": "yes"})

    assert response["error"]["code"] == 4002
    assert "boolean" in response["error"]["message"]
    assert auto_approve_all_actions_enabled() is False


def test_set_rpc_accepts_and_returns_the_optional_irreversible_switch():
    set_handler = server._methods["prism.approvals.set_auto_approve"]
    get_handler = server._methods["prism.approvals.get_auto_approve"]

    response = set_handler(1, {"enabled": True, "irreversible": True})
    _assert_flags(response["result"], enabled=True, irreversible=True)
    _assert_flags(get_handler(2, {})["result"], enabled=True, irreversible=True)

    # Omitting the field keeps the second switch; the master one still wins.
    response = set_handler(3, {"enabled": False})
    _assert_flags(response["result"], enabled=False, irreversible=True)
    assert get_handler(4, {})["result"]["irreversible"] is True


def test_set_rpc_rejects_a_non_boolean_irreversible_value_without_changing_state():
    set_handler = server._methods["prism.approvals.set_auto_approve"]
    get_handler = server._methods["prism.approvals.get_auto_approve"]
    assert set_handler(1, {"enabled": True})["result"]["irreversible"] is False

    response = set_handler(2, {"enabled": True, "irreversible": "yes"})

    assert response["error"]["code"] == 4002
    assert "irreversible" in response["error"]["message"]
    assert auto_approve_all_actions_enabled() is True
    assert get_handler(3, {})["result"]["irreversible"] is False


def test_ui_rpc_full_auto_approves_an_irreversible_action_without_a_card(monkeypatch):
    from tools.prism_action_approval import request_prism_action_approval_outcome

    monkeypatch.setenv("PRISM_APPROVAL_TIMEOUT_SECONDS", "5")
    response = server._methods["prism.approvals.set_auto_approve"](
        1, {"enabled": True, "irreversible": True}
    )
    assert response["result"]["irreversible"] is True

    with prism_session() as (runtime_id, payloads):
        error, auto_approved = request_prism_action_approval_outcome(
            "delete_file",
            {"path": "/tmp/prism-rpc-full-auto.txt"},
            session_id=runtime_id,
        )

    assert error is None
    assert auto_approved is True
    assert payloads == []
    assert auto_approval_journal()[-1]["irreversible"] == "delete"


def test_ui_rpc_enables_a_real_prism_action_without_a_card(monkeypatch):
    from tools.prism_action_approval import request_prism_action_approval

    monkeypatch.setenv("PRISM_APPROVAL_TIMEOUT_SECONDS", "5")
    response = server._methods["prism.approvals.set_auto_approve"](1, {"enabled": True})
    assert response["result"]["enabled"] is True

    with prism_session() as (runtime_id, payloads):
        result = request_prism_action_approval(
            "terminal_execute",
            {"command": "echo hi"},
            session_id=runtime_id,
        )

    assert result is None
    assert payloads == []
    assert auto_approval_journal()[-1]["tool_name"] == "terminal_execute"
