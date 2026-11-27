"""The Prism confirmation window is bounded and fails closed.

A card that is never answered must not run the action, and the card itself
must learn the real deadline from the gateway instead of guessing one.
"""

from __future__ import annotations

from types import SimpleNamespace

from gateway import session_context
from prism_cli.main import register_prism_gateway_handlers
from tools import approval
from tools.approval_context import reset_current_session_key, set_current_session_key
from tools.prism_action_approval import request_prism_action_approval
from tui_gateway import server
from tui_gateway import server_requests
from tui_gateway.transport import bind_transport, reset_transport

register_prism_gateway_handlers(server)


class _LiveTransport:
    """Minimal live peer: not the stdio/detached sentinel and not closed."""

    _closed = False

    def __init__(self):
        self.frames = []

    def write(self, obj):
        self.frames.append(obj)
        return True

    def close(self):
        self._closed = True


def test_prism_action_timeout_is_a_fail_closed_refusal(monkeypatch):
    monkeypatch.setenv("PRISM_APPROVAL_TIMEOUT_SECONDS", "0.2")
    runtime_id, session_key = "timeout-runtime", "timeout-session"
    live = _LiveTransport()
    server._sessions[runtime_id] = {
        "session_key": session_key,
        "transport": SimpleNamespace(_closed=True),
        "prism_session": True,
    }
    approval.register_gateway_notify(
        session_key, lambda data: server._emit_approval_request(runtime_id, data)
    )
    tokens = session_context.set_session_vars(
        platform="prism", session_key=session_key, ui_session_id=runtime_id,
    )
    key_token = set_current_session_key(session_key)
    transport_token = bind_transport(live)
    try:
        result = request_prism_action_approval(
            "skill_manage",
            {"action": "create", "name": "never-approved"},
            session_id=runtime_id,
        )
    finally:
        reset_transport(transport_token)
        reset_current_session_key(key_token)
        session_context.clear_session_vars(tokens)
        approval.unregister_gateway_notify(session_key)
        approval._gateway_queues.pop(session_key, None)
        server_requests.reset_for_tests()
        server._sessions.pop(runtime_id, None)

    assert result is not None
    assert "Действие отменено, изменений нет" in result
    assert live.frames, "the card was never delivered"
    frame = live.frames[0]
    assert frame["method"] == "approval"
    params = frame["params"]
    assert params["timeout_seconds"] == 1
    assert params["choices"] == ["once", "deny"]
