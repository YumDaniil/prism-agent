"""Prism approvals must fail fast when the desktop window is gone."""

from __future__ import annotations

import time
from types import SimpleNamespace

from gateway import session_context
from prism_cli.main import register_prism_gateway_handlers
from tools import approval
from tools.approval_context import reset_current_session_key, set_current_session_key
from tools.prism_action_approval import request_prism_action_approval
from tui_gateway import server

register_prism_gateway_handlers(server)


class _PrismApprovalWindow:
    """A Prism session with a registered notifier but no live transport."""

    def __init__(self, *, runtime_id: str, session_key: str):
        self.runtime_id = runtime_id
        self.session_key = session_key
        self._tokens = None
        self._key_token = None

    def __enter__(self):
        approval.register_gateway_notify(self.session_key, lambda _data: None)
        self._tokens = session_context.set_session_vars(
            platform="prism", session_key=self.session_key, ui_session_id=self.runtime_id,
        )
        self._key_token = set_current_session_key(self.session_key)
        server._sessions[self.runtime_id] = {
            "session_key": self.session_key,
            # A real closed desktop transport is a dead object, not ``None``.
            "transport": SimpleNamespace(_closed=True),
            "prism_session": True,
        }
        return self

    def __exit__(self, *_exc):
        server._sessions.pop(self.runtime_id, None)
        reset_current_session_key(self._key_token)
        session_context.clear_session_vars(self._tokens)
        approval.unregister_gateway_notify(self.session_key)


def test_action_approval_refuses_immediately_when_no_window_is_attached():
    with _PrismApprovalWindow(runtime_id="closed-runtime", session_key="closed-session"):
        started = time.monotonic()
        result = request_prism_action_approval(
            "skill_manage", {"action": "create", "name": "blocked"}, session_id="closed-runtime",
        )
        elapsed = time.monotonic() - started

    assert result is not None
    assert "окно Prism" in result
    assert result.startswith("Подтверждение не доставлено:")
    # The old path parked the agent thread for the full confirmation window.
    assert elapsed < 2.0


def test_file_mutation_approval_refuses_immediately_without_a_window(tmp_path):
    from tools.prism_local_tools import request_prism_file_mutation_approval
    from tools.prism_workspace import clear_workspace_scope, register_workspace_scope

    root = tmp_path / "workspace"
    root.mkdir()
    register_workspace_scope("closed-window-file-task", root)
    try:
        with _PrismApprovalWindow(runtime_id="closed-file-runtime", session_key="closed-file-session"):
            started = time.monotonic()
            result = request_prism_file_mutation_approval(
                "write_file", [root / "note.txt"], task_id="closed-window-file-task",
            )
            elapsed = time.monotonic() - started
    finally:
        clear_workspace_scope("closed-window-file-task")

    assert result is not None
    assert "окно Prism" in result
    assert result.startswith("Подтверждение не доставлено:")
    assert elapsed < 2.0


def test_emit_approval_request_raises_for_a_prism_session_without_transport():
    import pytest

    server._sessions["no-transport-runtime"] = {
        "session_key": "no-transport-session",
        "transport": None,
        "prism_session": True,
    }
    try:
        with pytest.raises(RuntimeError, match="no connected Prism window"):
            server._emit_approval_request("no-transport-runtime", {"command": "echo hi"})
    finally:
        server._sessions.pop("no-transport-runtime", None)


def test_prism_execute_replaces_a_stale_approval_callback_and_restores_it(monkeypatch, tmp_path):
    import threading

    from prism_core.adapters import hermes_compat

    stored_id = "stale-callback-stored"
    runtime_id = "stale-callback-runtime"
    observed = {}

    class SuccessBackend:
        def execute(self, request, **_kwargs):
            callback = approval._gateway_notify_cb(stored_id)
            callback({"command": "echo hi"})
            return hermes_compat.HermesExecutionResponse(answer="ok")

        def stream(self, request):
            raise AssertionError("not used")

    def stale(_data):
        observed["stale_called"] = True

    def emit(requested_runtime_id, _data):
        observed["runtime_id"] = requested_runtime_id

    approval.register_gateway_notify(stored_id, stale)
    server._sessions[runtime_id] = {
        "agent": None,
        "session_key": stored_id,
        "profile_home": str(tmp_path),
        "history_lock": threading.Lock(),
    }
    monkeypatch.setattr(hermes_compat, "create_hermes_execution_backend", lambda _runtime: SuccessBackend())
    monkeypatch.setattr(server, "_emit_approval_request", emit)
    try:
        response = server._methods["prism.execute"]("rpc-stale-approval", {
            "mode_id": "universal",
            "input": "hello",
            "session_id": stored_id,
            "runtime_session_id": runtime_id,
            "execution_id": "execution-stale-approval",
            "capabilities": [],
            "workspace": {},
        })
    finally:
        restored = approval._gateway_notify_cb(stored_id)
        server._sessions.pop(runtime_id, None)
        approval.unregister_gateway_notify(stored_id)

    assert response["result"]["status"] == "success"
    assert observed.get("runtime_id") == runtime_id
    assert "stale_called" not in observed
    assert restored is stale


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


def _dead_transport():
    return SimpleNamespace(_closed=True)


def test_approval_request_reaches_a_reconnected_window(monkeypatch):
    """A stale session transport must not hide the live Prism connection."""
    from tui_gateway import server_requests
    from tui_gateway.transport import bind_transport, reset_transport

    runtime_id, session_key = "reconnected-runtime", "reconnected-session"
    live = _LiveTransport()
    server._sessions[runtime_id] = {
        "session_key": session_key, "transport": _dead_transport(), "prism_session": True,
    }
    token = bind_transport(live)
    try:
        server._emit_approval_request(runtime_id, {"command": "echo hi", "request_id": "req-reconnected"})
    finally:
        reset_transport(token)
        server_requests.reset_for_tests()
        server._sessions.pop(runtime_id, None)

    assert len(live.frames) == 1
    frame = live.frames[0]
    assert frame["method"] == "approval"
    assert frame["params"]["session_id"] == runtime_id
    # The record now points at the connection that can actually answer.
    assert server._session_has_live_transport({"transport": live})


def test_approval_response_returns_to_the_runtime_queue(monkeypatch):
    """Publishing the prompt and resolving its response is one round trip."""
    from tui_gateway import server_requests
    from tui_gateway.transport import bind_transport, reset_transport
    from tools.approval_gateway_wait import _ApprovalEntry

    runtime_id, session_key = "roundtrip-runtime", "roundtrip-session"
    live = _LiveTransport()
    server._sessions[runtime_id] = {
        "session_key": session_key, "transport": _dead_transport(), "prism_session": True,
    }
    entry = _ApprovalEntry({"command": "echo hi", "request_id": "req-roundtrip"})
    with approval._lock:
        approval._gateway_queues.setdefault(session_key, []).append(entry)
    token = bind_transport(live)
    try:
        server._emit_approval_request(runtime_id, dict(entry.data))
        request_id = live.frames[0]["id"]
        assert server_requests.resolve_response({
            "jsonrpc": "2.0", "id": request_id, "result": {"choice": "once"},
        }) is True
    finally:
        reset_transport(token)
        server_requests.reset_for_tests()
        server._sessions.pop(runtime_id, None)
        with approval._lock:
            approval._gateway_queues.pop(session_key, None)

    assert entry.result == "once"
    assert entry.event.is_set()


def test_approval_still_fails_fast_when_no_window_is_connected(monkeypatch):
    runtime_id = "really-closed-runtime"
    server._sessions[runtime_id] = {
        "session_key": "really-closed-session", "transport": _dead_transport(), "prism_session": True,
    }
    monkeypatch.setattr(server, "_live_transports", set())
    try:
        import pytest

        with pytest.raises(RuntimeError, match="no connected Prism window"):
            server._emit_approval_request(runtime_id, {"command": "echo hi"})
    finally:
        server._sessions.pop(runtime_id, None)


def test_surface_precheck_accepts_the_connected_window_behind_a_stale_record(monkeypatch):
    from tools.prism_action_approval import live_prism_approval_surface_error

    runtime_id = "stale-surface-runtime"
    live = _LiveTransport()
    server._sessions[runtime_id] = {
        "session_key": "stale-surface-session", "transport": _dead_transport(), "prism_session": True,
    }
    monkeypatch.setattr(server, "_live_transports", {live})
    try:
        assert live_prism_approval_surface_error(runtime_id) is None
        monkeypatch.setattr(server, "_live_transports", set())
        assert live_prism_approval_surface_error(runtime_id) is not None
    finally:
        server._sessions.pop(runtime_id, None)


def test_prism_execute_binds_the_transport_that_delivered_it(monkeypatch, tmp_path):
    """The runtime record must follow a reconnected window before tools ask for approval."""
    import threading

    from prism_core.adapters import hermes_compat
    from tui_gateway.transport import bind_transport, reset_transport

    stored_id, runtime_id = "rebind-stored", "rebind-runtime"
    live = _LiveTransport()

    class SuccessBackend:
        def execute(self, request, **_kwargs):
            return hermes_compat.HermesExecutionResponse(answer="ok")

        def stream(self, request):
            raise AssertionError("not used")

    session = {
        "agent": None, "session_key": stored_id, "profile_home": str(tmp_path),
        "history_lock": threading.Lock(), "transport": _dead_transport(),
    }
    server._sessions[runtime_id] = session
    monkeypatch.setattr(hermes_compat, "create_hermes_execution_backend", lambda _runtime: SuccessBackend())
    token = bind_transport(live)
    try:
        response = server._methods["prism.execute"]("rpc-rebind", {
            "mode_id": "universal",
            "input": "hello",
            "session_id": stored_id,
            "runtime_session_id": runtime_id,
            "execution_id": "execution-rebind",
            "capabilities": [],
            "workspace": {},
        })
    finally:
        reset_transport(token)
        server._sessions.pop(runtime_id, None)

    assert response["result"]["status"] == "success"
    assert server._session_has_live_transport(session)


def test_prism_execute_is_pool_routed_so_the_ws_reader_stays_live():
    """The same socket carries approval responses: a blocking inline turn would lose them."""
    assert "prism.execute" in server._LONG_HANDLERS


def test_request_action_approval_round_trip_through_a_reconnected_window():
    """The public approval API publishes and receives the decision end to end."""
    import threading as _threading

    from gateway import session_context
    from tools.approval_context import reset_current_session_key, set_current_session_key
    from tui_gateway import server_requests
    from tui_gateway.transport import bind_transport, reset_transport

    runtime_id, session_key = "public-roundtrip-runtime", "public-roundtrip-session"
    live = _LiveTransport()
    server._sessions[runtime_id] = {
        "session_key": session_key, "transport": _dead_transport(), "prism_session": True,
    }
    approval.register_gateway_notify(
        session_key, lambda data: server._emit_approval_request(runtime_id, data),
    )
    tokens = session_context.set_session_vars(
        platform="prism", session_key=session_key, ui_session_id=runtime_id,
    )
    key_token = set_current_session_key(session_key)
    transport_token = bind_transport(live)

    def respond():
        for _ in range(400):
            if live.frames:
                break
            _threading.Event().wait(0.01)
        if live.frames:
            server_requests.resolve_response({
                "jsonrpc": "2.0", "id": live.frames[0]["id"], "result": {"choice": "once"},
            })

    responder = _threading.Timer(0.1, respond)
    responder.start()
    try:
        assert request_prism_action_approval(
            "skill_manage", {"action": "create", "name": "approved"}, session_id=runtime_id,
        ) is None
    finally:
        responder.join(5)
        reset_transport(transport_token)
        reset_current_session_key(key_token)
        session_context.clear_session_vars(tokens)
        approval.unregister_gateway_notify(session_key)
        server_requests.reset_for_tests()
        server._sessions.pop(runtime_id, None)

    assert len(live.frames) == 1
    assert live.frames[0]["method"] == "approval"
