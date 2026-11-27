"""Regression coverage for the 0.1.5.3 Core fixes.

Covers: durable Prism chat history, per-session token/cost usage, delegated
workspace-root and approval inheritance, terminal access for delegated agents,
and multi-local ``tool_call`` batches.
"""

from __future__ import annotations

import json
import time
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest


# ── 1. Chat history: prism.execute writes a row and hands the DB to the agent ──


def test_prism_execute_persists_the_chat_row_and_passes_its_db(monkeypatch, tmp_path):
    from prism_cli.main import register_prism_gateway_handlers
    from prism_core.gateway import GatewayResult
    import prism_core.adapters.hermes_compat as hermes_compat
    from hermes_state import SessionDB
    from tui_gateway import server

    register_prism_gateway_handlers(server)
    runtime_id = f"prism-history-runtime-{uuid.uuid4().hex}"
    stored_id = f"prism-history-stored-{uuid.uuid4().hex}"
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    observed: dict = {}

    class RecordingGateway:
        def __init__(self, adapter, *, workspace_context=None):
            self.workspace_context = dict(workspace_context or {})

        def complete(self, request, **_kwargs):
            db = self.workspace_context.get("_session_db")
            assert isinstance(db, SessionDB)
            observed["db_path"] = db.db_path
            db.append_messages_batch(request["session_id"], [{
                "role": "assistant", "content": "persisted reply", "timestamp": time.time(),
            }])
            return GatewayResult.success("ok")

    monkeypatch.setattr(hermes_compat, "HermesModelGateway", RecordingGateway)
    session = {
        "agent": None, "cwd": str(workspace), "explicit_cwd": True,
        "history_lock": __import__("threading").Lock(), "profile_home": str(tmp_path),
        "session_key": stored_id,
    }
    server._sessions[runtime_id] = session
    try:
        handler = server._methods.get("prism.execute")
        assert callable(handler)
        response = handler(1, {
            "mode_id": "universal", "input": "hello", "session_id": stored_id,
            "runtime_session_id": runtime_id, "execution_id": f"exec-{uuid.uuid4().hex}",
            "capabilities": [], "workspace": {},
        })
    finally:
        server._sessions.pop(runtime_id, None)

    assert response["result"]["status"] == "success"
    db = SessionDB(tmp_path / "state.db")
    try:
        row = db.get_session(stored_id)
        assert row is not None, "prism.execute must create the session row before running the turn"
        messages = db.get_messages(stored_id)
        assert [m["content"] for m in messages] == ["persisted reply"]
    finally:
        db.close()
    assert Path(observed["db_path"]) == tmp_path / "state.db"


def test_runtime_backend_hands_session_db_to_the_agent_and_keeps_the_row_open(monkeypatch):
    import hermes_cli.config as config_module
    import hermes_cli.oneshot as oneshot_module
    import hermes_cli.runtime_provider as runtime_provider_module
    import run_agent
    import prism_core.adapters.hermes_compat as hermes_compat
    from prism_core.adapters.hermes_compat import HermesExecutionRequest, HermesRuntimeExecutionBackend

    captured: dict = {}
    instances: list = []
    sentinel_db = object()

    class CapturingAgent:
        def __init__(self, **kwargs):
            captured.update(kwargs)
            self.session_id = kwargs.get("session_id", "")
            instances.append(self)

        def run_conversation(self, _prompt, **_kwargs):
            return {"final_response": "ok"}

        def close(self):
            pass

    monkeypatch.setattr(config_module, "load_config", lambda: {})
    monkeypatch.setattr(
        oneshot_module, "_resolve_model_and_provider",
        lambda *_args, **_kwargs: SimpleNamespace(provider="fixture", model="fixture-model"),
    )
    monkeypatch.setattr(
        runtime_provider_module, "resolve_runtime_provider",
        lambda **_kwargs: {
            "provider": "fixture", "requested_provider": "fixture", "api_mode": "openai",
            "api_key": None, "base_url": "https://example.invalid",
        },
    )
    monkeypatch.setattr(run_agent, "AIAgent", CapturingAgent)
    monkeypatch.setattr(hermes_compat, "_resolve_prism_model_route", lambda *_args, **_kwargs: None)

    result = HermesRuntimeExecutionBackend().execute(HermesExecutionRequest(
        user_input="fixture", session_id="stored-session", workspace_context={"_session_db": sentinel_db},
        mode_id="universal", mode_version="1.0.0", system_prompt_fragment="",
    ))

    assert result.answer == "ok"
    assert captured["session_db"] is sentinel_db
    assert captured["session_id"] == "stored-session"
    # The per-turn agent is closed after every message; it must not end the chat.
    assert instances and instances[0]._end_session_on_close is False


# ── 2. Usage: real tokens and cost from state.db after the live agent is gone ──


def test_usage_snapshot_reads_real_tokens_and_cost_from_state_db(monkeypatch, tmp_path):
    from hermes_state import SessionDB
    from prism_cli.main import register_prism_gateway_handlers
    from tui_gateway import server

    register_prism_gateway_handlers(server)
    stored_id = f"prism-usage-{uuid.uuid4().hex}"
    runtime_id = f"prism-usage-runtime-{uuid.uuid4().hex}"
    db = SessionDB(tmp_path / "state.db")
    try:
        db.create_session(stored_id, source="prism", model="claude-sonnet-4-5")
        db.update_token_counts(
            stored_id, input_tokens=100, output_tokens=40, cache_read_tokens=10,
            reasoning_tokens=5, estimated_cost_usd=0.0123, model="claude-sonnet-4-5",
            billing_provider="anthropic", api_call_count=1, source="prism",
        )
        db.flush_token_counts()
    finally:
        db.close()

    session = {"agent": None, "profile_home": str(tmp_path), "session_key": stored_id}
    usage = server._session_usage_snapshot(session)
    assert usage["input"] == 100
    assert usage["output"] == 40
    assert usage["prompt"] == 110
    assert usage["total"] == 150
    assert usage["calls"] == 1
    assert usage["estimated_cost_usd"] == pytest.approx(0.0123)
    assert usage["model"] == "claude-sonnet-4-5"

    server._sessions[runtime_id] = session
    try:
        handler = server._methods.get("prism.usage.snapshot")
        response = handler(2, {"runtime_session_id": runtime_id, "session_id": stored_id})
    finally:
        server._sessions.pop(runtime_id, None)

    result = response["result"]
    assert result["available"] is True
    assert result["input_tokens"] == 100
    assert result["output_tokens"] == 40
    assert result["total_tokens"] == 150
    assert result["api_calls"] == 1
    assert result["estimated_cost_usd"] == pytest.approx(0.0123)


# ── 3. Delegated workspace root reaches the child task and its tools ──


def test_delegated_child_inherits_the_parent_prism_workspace_scope(monkeypatch, tmp_path):
    from tools.delegate_tool_child_run import _ChildRun
    from tools import delegate_tool_child_run, terminal_tool
    from tools.prism_workspace import (
        clear_workspace_scope, inherit_workspace_scope, workspace_scope_root,
    )

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "note.txt").write_text("inside", encoding="utf-8")
    parent_task = f"parent-{uuid.uuid4().hex}"
    child_task = f"child-{uuid.uuid4().hex}"

    monkeypatch.setattr(delegate_tool_child_run, "_create_isolated_worktree", lambda *_a, **_k: None)
    monkeypatch.setattr(terminal_tool, "get_session_cwd", lambda *_a, **_k: str(workspace))
    monkeypatch.setattr(terminal_tool, "record_session_cwd", lambda *_a, **_k: None)
    monkeypatch.setattr(terminal_tool, "register_container_alias", lambda *_a, **_k: None)

    from tools.prism_workspace import register_workspace_scope
    register_workspace_scope(parent_task, workspace)
    try:
        run = _ChildRun(
            child=SimpleNamespace(session_id="child-session"),
            parent_agent=SimpleNamespace(session_id="parent-session", _current_task_id=parent_task),
            task_index=0, goal="inspect", subagent_id=child_task, child_progress_cb=None,
        )
        run.seed_workspace()

        assert run.child_task_id == child_task
        assert workspace_scope_root(child_task) == workspace
        # The child's local tool now resolves inside the parent root.
        from tools.prism_local_tools import read_workspace_file_tool
        payload = json.loads(read_workspace_file_tool(str(workspace / "note.txt"), task_id=child_task))
        assert payload["content"].endswith("inside")

        # A nested child inherits through the same chain.
        nested = f"nested-{uuid.uuid4().hex}"
        assert inherit_workspace_scope(child_task, nested) == workspace
        clear_workspace_scope(nested)
    finally:
        clear_workspace_scope(parent_task)
        clear_workspace_scope(child_task)


# ── 4. Delegated terminal: toolset survives and the child approval is live ──


def test_delegated_child_keeps_prism_terminal_and_can_get_approval(monkeypatch, tmp_path):
    from gateway import session_context
    from tools import approval, prism_terminal_tool
    from tools.delegate_tool_toolsets import _resolve_child_toolsets
    from tools.prism_action_approval import clear_inherited_prism_approval, inherit_prism_approval
    from tools.prism_workspace import clear_workspace_scope, register_workspace_scope

    parent_session = f"parent-session-{uuid.uuid4().hex}"
    child_session = f"child-session-{uuid.uuid4().hex}"
    child_task = f"child-task-{uuid.uuid4().hex}"
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    register_workspace_scope(child_task, workspace)

    parent = SimpleNamespace(
        enabled_toolsets=["prism_system", "prism_file_read", "prism_terminal"],
        disabled_toolsets=[], _prism_terminal_granted=True, session_id=parent_session,
        _current_task_id=f"parent-task-{uuid.uuid4().hex}",
    )
    monkeypatch.setattr(prism_terminal_tool, "sandbox_available", lambda: True)
    monkeypatch.setattr(prism_terminal_tool, "run_sandboxed_command", lambda command, root, **kw: {
        "returncode": 0, "stdout": "ok\n", "stderr": "", "cwd": str(root),
    })
    approval_calls: list = []

    def fake_gateway_decision(session_key, notify, data, *, surface="gateway"):
        approval_calls.append((session_key, notify))
        return {"resolved": True, "choice": "once"}

    monkeypatch.setattr(approval, "_await_gateway_decision", fake_gateway_decision)

    approval.register_gateway_notify(parent_session, lambda _data: None)
    tokens = session_context.set_session_vars(
        platform="prism", session_key=parent_session, session_id=parent_session,
        ui_session_id="runtime-ui-session",
    )
    try:
        enabled, _disabled = _resolve_child_toolsets(parent, None, "leaf")
        assert "prism_terminal" in enabled

        assert inherit_prism_approval(parent_session, child_session) is True
        assert approval._gateway_notify_cb(child_session) is approval._gateway_notify_cb(parent_session)

        payload = json.loads(prism_terminal_tool._handle_prism_terminal(
            {"command": "mkdir -p child-dir"}, task_id=child_task, session_id=child_session,
        ))
        assert payload["approved"] is True
        assert payload["returncode"] == 0
        # The child id is only an alias; the wait resolves on the parent's key.
        assert approval_calls and approval_calls[0][0] == parent_session
    finally:
        clear_inherited_prism_approval(child_session, parent_session)
        approval.unregister_gateway_notify(parent_session)
        session_context.clear_session_vars(tokens)
        clear_workspace_scope(child_task)


# ── 5. A tool_call batch may carry several local calls ──


def test_multi_local_tool_call_batch_runs_in_order(monkeypatch, tmp_path):
    import json

    from model_tools import handle_function_call
    from tools.registry import registry
    from tools.tool_search import LOCAL_BATCH_SENTINEL, resolve_underlying_call

    # Prism's own file tools are now a direct surface (no bridge), so the batch
    # path is exercised with deferred tools: it must still run them in order.
    seen = []

    def handler(args, **kwargs):
        seen.append(args["value"])
        return json.dumps({"ok": True, "value": args["value"]})

    toolset = "batch-probe"
    for suffix in ("a", "b", "c"):
        registry.register(
            name=f"mcp_batch_probe_{suffix}",
            toolset=toolset,
            handler=handler,
            schema={
                "name": f"mcp_batch_probe_{suffix}",
                "description": "Ordered batch probe",
                "parameters": {
                    "type": "object",
                    "properties": {"value": {"type": "string"}},
                    "required": ["value"],
                },
            },
        )
    name, args, error = resolve_underlying_call({"calls": [
        {"name": "mcp_batch_probe_a", "arguments": {"value": "a"}},
        {"name": "mcp_batch_probe_b", "arguments": {"value": "b"}},
        {"name": "mcp_batch_probe_c", "arguments": {"value": "c"}},
    ]})
    assert error is None
    assert name == LOCAL_BATCH_SENTINEL

    payload = json.loads(handle_function_call(
        "tool_call", args, enabled_toolsets=[toolset],
    ))
    assert payload["success_count"] == 3
    assert payload["error_count"] == 0
    assert [entry["index"] for entry in payload["results"]] == [0, 1, 2]
    assert [entry["response"]["value"] for entry in payload["results"]] == ["a", "b", "c"]
    assert seen == ["a", "b", "c"]
