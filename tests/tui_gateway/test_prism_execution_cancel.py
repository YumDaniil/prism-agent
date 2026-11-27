from __future__ import annotations

import pytest

from prism_cli.main import register_prism_gateway_handlers
from tui_gateway import server

register_prism_gateway_handlers(server)


def test_session_interrupt_routes_execution_scoped_cancel_without_touching_tui_turn(monkeypatch):
    calls = []
    legacy_interrupts = []
    dummy_session = {"history_lock": __import__("threading").RLock()}

    monkeypatch.setattr(server, "_tts_stream_stop", lambda: None)
    monkeypatch.setattr(
        server,
        "_cancel_prism_execution",
        lambda runtime_id, execution_id: calls.append((runtime_id, execution_id)) or True,
        raising=False,
    )
    monkeypatch.setattr(server, "_sess_nowait", lambda *_: (dummy_session, None))
    monkeypatch.setattr(server, "_session_uses_compute_host", lambda _session: False)
    monkeypatch.setattr(server, "_sess", lambda *_: (dummy_session, None))
    monkeypatch.setattr(server, "_interrupt_session_turn", lambda *args, **kwargs: legacy_interrupts.append(args))
    monkeypatch.setattr(server, "_retire_turn_marker", lambda *_: None)

    response = server.handle_request({
        "id": "rpc-cancel",
        "method": "session.interrupt",
        "params": {
            "session_id": "runtime-stage12",
            "expected_prism_execution_id": "execution-stage12",
        },
    })

    assert calls == [("runtime-stage12", "execution-stage12")]
    assert legacy_interrupts == []
    assert response["result"]["status"] == "interrupted"
    assert response["result"]["interrupted"] is True


def test_session_interrupt_with_prism_execution_id_does_not_cancel_other_execution(monkeypatch):
    import threading

    from tui_gateway import methods_prism

    class InterruptibleAgent:
        def __init__(self):
            self.interrupts = 0

        def hard_interrupt(self, message=None):
            self.interrupts += 1

    target = methods_prism._begin_prism_execution(
        "execution-selected", "runtime-selected", "stored-selected"
    )
    other = methods_prism._begin_prism_execution(
        "execution-other", "runtime-other", "stored-other"
    )
    assert target is not None and other is not None
    target_agent, other_agent = InterruptibleAgent(), InterruptibleAgent()
    methods_prism._attach_prism_agent(target, target_agent)
    methods_prism._attach_prism_agent(other, other_agent)
    legacy_interrupts, tts_stops = [], []
    dummy_session = {"history_lock": threading.RLock(), "session_key": "stored-selected"}
    monkeypatch.setattr(server, "_tts_stream_stop", lambda: tts_stops.append(True))
    monkeypatch.setattr(server, "_sess_nowait", lambda *_: (dummy_session, None))
    monkeypatch.setattr(server, "_sess", lambda *_: (dummy_session, None))
    monkeypatch.setattr(
        server, "_interrupt_session_turn", lambda *args, **kwargs: legacy_interrupts.append(args)
    )

    try:
        response = server._methods["session.interrupt"]("rpc-selected", {
            "session_id": "runtime-selected",
            "expected_prism_execution_id": "execution-selected",
        })

        assert target["cancel_requested"].is_set()
        assert not other["cancel_requested"].is_set()
        assert target_agent.interrupts == 1
        assert other_agent.interrupts == 0
        assert legacy_interrupts == []
        assert tts_stops == []
        assert response["result"]["status"] == "interrupted"
        assert response["result"]["interrupted"] is True
    finally:
        methods_prism._finish_prism_execution(target)
        methods_prism._finish_prism_execution(other)


@pytest.mark.parametrize(
    ("runtime_id", "stored_id", "execution_id"),
    [
        pytest.param("runtime-cancel-e2e", "stored-cancel-e2e", "execution-cancel-e2e", id="plain-ids"),
        pytest.param(
            " runtime-cancel-e2e ", " stored-cancel-e2e ", " execution-cancel-e2e ",
            id="outer-whitespace-is-preserved",
        ),
    ],
)
def test_session_interrupt_cancels_only_the_matching_live_prism_execution(
    monkeypatch, runtime_id, stored_id, execution_id
):
    import threading
    from concurrent.futures import ThreadPoolExecutor

    from prism_core.adapters import hermes_compat

    class InterruptibleAgent:
        def __init__(self):
            self.interrupted = threading.Event()

        def hard_interrupt(self, message=None):
            self.interrupted.set()

    class BlockingBackend:
        def __init__(self):
            self.started = threading.Event()
            self.agent = None

        def execute(self, request, *, on_delta=None, on_agent=None, is_cancelled=None):
            self.agent = InterruptibleAgent()
            if on_agent is not None:
                on_agent(self.agent)
            self.started.set()
            if not self.agent.interrupted.wait(2):
                return self._response("success", "not cancelled")
            if is_cancelled is not None and is_cancelled():
                return self._response("cancelled", "partial answer", ("user_cancelled",))
            return self._response("success", "cancel signal was not correlated")

        @staticmethod
        def _response(status, answer, errors=()):
            from prism_core.adapters.hermes_compat import HermesExecutionResponse
            return HermesExecutionResponse(answer=answer, status=status, errors=errors)

        def stream(self, request):
            return iter(())

    backend = BlockingBackend()

    previous_session = server._sessions.get(runtime_id)
    with server._sessions_lock:
        server._sessions[runtime_id] = {"session_key": stored_id}
    monkeypatch.setattr(server, "_tts_stream_stop", lambda: None)
    monkeypatch.setattr(server, "_emit", lambda *_args, **_kwargs: True)
    monkeypatch.setattr(
        hermes_compat,
        "create_hermes_execution_backend",
        lambda runtime: backend if runtime == "live" else None,
    )

    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            execution = pool.submit(server._methods["prism.execute"], "rpc-execute", {
                "mode_id": "universal",
                "input": "harmless test turn",
                "session_id": stored_id,
                "runtime_session_id": runtime_id,
                "execution_id": execution_id,
                "action_id": "plan",
                "capabilities": [],
                "workspace": {},
            })
            assert backend.started.wait(1), "Prism execution did not reach the backend"
            interrupt = server._methods["session.interrupt"]("rpc-interrupt", {
                "session_id": runtime_id,
                "expected_prism_execution_id": execution_id,
            })
            response = execution.result(timeout=2)
    finally:
        with server._sessions_lock:
            if previous_session is None:
                server._sessions.pop(runtime_id, None)
            else:
                server._sessions[runtime_id] = previous_session

    assert interrupt["result"]["interrupted"] is True
    assert response["result"]["status"] == "cancelled"
    assert response["result"]["errors"] == ["user_cancelled"]
    assert response["result"]["final_answer"] == "partial answer"


def test_prism_execute_routes_workspace_write_approval_to_ui_runtime(monkeypatch, tmp_path):
    from types import SimpleNamespace

    import hermes_cli.config as config_module
    import hermes_cli.oneshot as oneshot_module
    import hermes_cli.runtime_provider as runtime_provider_module
    import run_agent
    from gateway.session_context import get_session_env
    from tools import approval
    from tools.approval_context import get_current_session_key
    import json

    from tools.prism_auto_approve import APPROVAL_REASON_POLICY, APPROVAL_SOURCE_POLICY
    from tools.prism_local_tools import write_workspace_file_tool
    from tools.prism_workspace import workspace_scope_root

    root = tmp_path / "workspace"
    root.mkdir()
    runtime_id = "runtime-prism-approval"
    stored_id = "stored-prism-approval"
    execution_id = "execution-prism-approval"
    seen = {}

    def emit(requested_runtime_id, data):
        seen["runtime_id"] = requested_runtime_id
        seen["approval"] = dict(data)

    def grant_once(session_key, notify, data, *, surface):
        notify(data)
        return {"resolved": True, "choice": "once"}

    previous_session = server._sessions.get(runtime_id)
    with server._sessions_lock:
        server._sessions[runtime_id] = {"session_key": stored_id}
    monkeypatch.setattr(server, "_emit_approval_request", emit)
    monkeypatch.setattr(approval, "_await_gateway_decision", grant_once)
    monkeypatch.setattr(config_module, "load_config", lambda: {})
    monkeypatch.setattr(
        oneshot_module,
        "_resolve_model_and_provider",
        lambda *_: SimpleNamespace(provider="openai-codex", model="gpt-6-luna"),
    )
    monkeypatch.setattr(runtime_provider_module, "resolve_runtime_provider", lambda **_: {})

    class FakeAgent:
        def __init__(self, **kwargs):
            seen["enabled_toolsets"] = kwargs["enabled_toolsets"]

        def run_conversation(self, prompt, *, stream_callback=None, task_id=None):
            assert task_id is not None
            seen["platform"] = get_session_env("HERMES_SESSION_PLATFORM", "")
            seen["runtime_context"] = get_session_env("HERMES_UI_SESSION_ID", "")
            seen["approval_key"] = get_current_session_key(default="")
            seen["workspace_root"] = workspace_scope_root(task_id)
            seen["write_result"] = write_workspace_file_tool(
                str(root / "approved.txt"), "approved content", task_id=task_id
            )
            return {"final_response": "approval round trip verified"}

        def close(self):
            pass

    monkeypatch.setattr(run_agent, "AIAgent", FakeAgent)
    try:
        response = server._methods["prism.execute"]("rpc-approval", {
            "mode_id": "coder",
            "input": "Create approved.txt",
            "session_id": stored_id,
            "runtime_session_id": runtime_id,
            "execution_id": execution_id,
            "action_id": "fix",
            "capabilities": ["file_write"],
            "workspace": {"workspace_root": str(root)},
        })
    finally:
        with server._sessions_lock:
            if previous_session is None:
                server._sessions.pop(runtime_id, None)
            else:
                server._sessions[runtime_id] = previous_session

    assert response["result"]["status"] == "success"
    assert seen["platform"] == "prism"
    assert seen["runtime_context"] == runtime_id
    assert seen["approval_key"] == stored_id
    assert seen["workspace_root"] == root.resolve()
    assert "prism_file_write" in seen["enabled_toolsets"]
    assert json.loads(seen["write_result"]) == {
        "written": True,
        "path": str((root / "approved.txt").resolve()),
        "bytes_written": len("approved content".encode("utf-8")),
        "approval": "user_once",
        "approval_source": APPROVAL_SOURCE_POLICY,
        "approval_reason": APPROVAL_REASON_POLICY,
        "read_only": False,
    }
    assert seen["runtime_id"] == runtime_id
    assert seen["approval"]["allow_session"] is False
    assert seen["approval"]["allow_permanent"] is False
    assert f"Цель: {(root / 'approved.txt').resolve()}" in seen["approval"]["command"]
    assert (root / "approved.txt").read_text() == "approved content"
    assert stored_id not in approval._gateway_notify_cbs
