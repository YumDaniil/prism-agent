"""End-to-end Prism approval delivery over a real gateway WebSocket.

The bug this guards against lived between the gateway and the desktop window:
an approval request was published as a server->client JSON-RPC request, the
renderer never answered, and the agent thread sat until its 180 s window
expired.  Unit tests that call ``PrismRPCRequest.respondToServerRequest``
directly cannot see that failure because they skip the frame, the transport
and the response routing.

This test drives the production path with no approval seam patched:

    write_workspace_file_tool
      -> request_prism_file_mutation_approval
      -> approval.await_gateway_decision         (real queue)
      -> server._emit_approval_request
      -> server_requests.send_async
      -> WSTransport.write                       (real JSON-RPC frame)
      -> client (this test's WebSocket surface)
      -> response frame
      -> server_requests.resolve_response
      -> resolve_gateway_approval
      -> file written

Only the browser/desktop renderer is replaced by a scripted socket peer; the
publication, framing, id matching, response routing and the gated action are
the real implementation.
"""

from __future__ import annotations

import asyncio
import json
import threading
import time
import uuid
from pathlib import Path

import pytest

from tui_gateway import server
from tui_gateway import ws as ws_mod


def test_prism_file_approval_roundtrip_over_real_websocket(tmp_path: Path, monkeypatch):
    from gateway.session_context import clear_session_vars, set_session_vars
    from tools import approval
    from tools import prism_local_tools
    from tools.prism_workspace import clear_workspace_scope, register_workspace_scope

    sid = uuid.uuid4().hex[:8]
    session_key = f"20261112_{uuid.uuid4().hex[:12]}"
    approval_frame: dict = {}
    ready = threading.Event()
    worker_done = threading.Event()
    result_box: dict = {}
    inbound: asyncio.Queue = asyncio.Queue()
    loop_holder: dict = {}
    transport_box: dict = {}

    monkeypatch.setenv("PRISM_APPROVAL_TIMEOUT_SECONDS", "5")
    monkeypatch.setattr(server, "_WS_ORPHAN_REAP_GRACE_S", 0)
    monkeypatch.setattr(server, "_finalize_session", lambda *a, **k: None)

    real_transport = ws_mod.WSTransport

    def capture_transport(ws, loop, **kwargs):
        transport = real_transport(ws, loop, **kwargs)
        transport_box.setdefault("transport", transport)
        return transport

    monkeypatch.setattr(ws_mod, "WSTransport", capture_transport)

    class ClientSurface:
        """Minimal renderer: receive frames, answer the approval request."""

        async def accept(self):
            return None

        async def send_text(self, line: str):
            frame = json.loads(line)
            if frame.get("method") == "event" and (frame.get("params") or {}).get("type") == "gateway.ready":
                transport = transport_box["transport"]
                server._sessions[sid]["transport"] = transport
                server._attach_session_transport(server._sessions[sid], transport)
                ready.set()
                return
            if frame.get("method") != "approval":
                return
            params = frame.get("params") or {}
            approval_frame.update(frame)
            # The desktop sends the same JSON-RPC id back with the chosen
            # option; nothing else resolves the waiting queue entry.
            response = {
                "jsonrpc": "2.0",
                "id": frame.get("id"),
                "result": {"choice": "once"},
            }
            loop_holder["loop"].call_soon_threadsafe(
                inbound.put_nowait, json.dumps(response)
            )

        async def receive_text(self):
            item = await inbound.get()
            if isinstance(item, BaseException):
                raise item
            return item

        async def close(self):
            return None

    server._sessions.clear()
    server._sessions[sid] = {
        "transport": None,
        "session_key": session_key,
        "prism_session": True,
        "close_on_disconnect": False,
        "history_lock": threading.Lock(),
        "slash_worker": None,
        "viewers": {},
    }
    register_workspace_scope(sid, tmp_path)
    approval.register_gateway_notify(
        session_key, lambda data: server._emit_approval_request(sid, data)
    )

    def run_gated_action() -> None:
        tokens = set_session_vars(
            platform="prism",
            session_key=session_key,
            ui_session_id=sid,
        )
        try:
            started = time.monotonic()
            result_box["result"] = prism_local_tools.write_workspace_file_tool(
                str(tmp_path / "approved.txt"), "APPROVED-LIVE", task_id=sid
            )
            result_box["elapsed"] = time.monotonic() - started
        except BaseException as exc:  # surfaced as a test failure below
            result_box["error"] = exc
        finally:
            clear_session_vars(tokens)
            worker_done.set()

    async def scenario() -> None:
        loop_holder["loop"] = asyncio.get_running_loop()
        task = asyncio.create_task(ws_mod.handle_ws(ClientSurface()))
        assert await asyncio.to_thread(ready.wait, 5), "gateway never became ready"

        worker = threading.Thread(target=run_gated_action, name="prism-approved-action")
        worker.start()
        for _ in range(200):
            if worker_done.is_set():
                break
            await asyncio.sleep(0.05)
        assert worker_done.is_set(), "approval wait never resolved"

        inbound.put_nowait(ws_mod._WebSocketDisconnect())
        await asyncio.wait_for(task, timeout=5)

    try:
        asyncio.run(scenario())
    finally:
        approval.unregister_gateway_notify(session_key)
        approval._gateway_queues.pop(session_key, None)
        server._sessions.pop(sid, None)
        clear_workspace_scope(sid)

    assert "error" not in result_box, result_box.get("error")
    assert approval_frame, f"the approval request never reached the client: {result_box}"
    params = approval_frame["params"]
    assert params["session_id"] == sid
    assert params["tool_name"] == "write_workspace_file"
    assert params["choices"] == ["once", "deny"]
    assert params["request_id"]
    # The card's deadline comes from the same window the queue waits on.
    assert params["timeout_seconds"] == 5

    payload = json.loads(result_box["result"])
    assert payload["written"] is True, payload
    assert (tmp_path / "approved.txt").read_text() == "APPROVED-LIVE"
    assert result_box["elapsed"] < 5, "approval answered, but only after the timeout"
