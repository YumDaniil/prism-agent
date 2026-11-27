"""0.1.5.5 core regressions: workspace roots, capability alignment, subagents.

These tests stay offline: a catalog backend records exactly what Prism Core
would hand the runtime, so a missing toolset is visible without a provider.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from prism_cli.main import register_prism_gateway_handlers
from prism_core.adapters import hermes_compat
from tui_gateway import server

register_prism_gateway_handlers(server)

MODE_IDS = ("universal", "coder", "research", "automation", "documents")


class CatalogBackend:
    """Record the request Core hands the provider boundary."""

    def __init__(self) -> None:
        self.requests = []

    def execute(self, request, *, on_delta=None, on_agent=None, is_cancelled=None):
        self.requests.append(request)
        return hermes_compat.HermesExecutionResponse(answer="offline answer")

    def stream(self, request):
        raise AssertionError("prism.execute must not run a second provider request")


def _use_backend(monkeypatch, backend):
    monkeypatch.setattr(
        hermes_compat,
        "create_hermes_execution_backend",
        lambda runtime: backend if runtime == "live" else None,
    )


def _execute(monkeypatch, backend, **params):
    _use_backend(monkeypatch, backend)
    payload = {
        "mode_id": "universal",
        "input": "hello",
        "session_id": "stored-capability-session",
        "workspace": {},
        **params,
    }
    response = server._methods["prism.execute"]("rpc-0155", payload)
    assert "result" in response, response
    return response["result"], backend.requests[-1]


# ── Capability alignment: the same mode must not lose tools per session ─────


@pytest.mark.parametrize("mode", MODE_IDS)
def test_missing_capabilities_default_to_the_mode_workspace_grants(monkeypatch, tmp_path, mode):
    backend = CatalogBackend()
    payload, sent = _execute(
        monkeypatch, backend, mode_id=mode, workspace={"workspace_root": str(tmp_path)}
    )

    assert payload["status"] == "success"
    assert {"file_read", "file_write", "file_delete"} <= set(sent.requested_capabilities)


def test_empty_capabilities_use_mode_defaults_instead_of_an_empty_toolset(monkeypatch, tmp_path):
    backend = CatalogBackend()
    _payload, sent = _execute(
        monkeypatch,
        backend,
        mode_id="coder",
        capabilities=[],
        workspace={"workspace_root": str(tmp_path)},
    )

    assert {"file_read", "file_write", "file_delete"} <= set(sent.requested_capabilities)
    # Coder grants the terminal too; mutating commands still require approval and
    # read-only ones are classified by the core terminal policy.
    assert "terminal_execute" in sent.requested_capabilities


def test_explicit_capability_selection_is_honoured_except_for_the_mode_terminal(monkeypatch, tmp_path):
    backend = CatalogBackend()
    _payload, sent = _execute(
        monkeypatch,
        backend,
        mode_id="coder",
        capabilities=["file_read"],
        workspace={"workspace_root": str(tmp_path)},
    )

    # A client list still disables optional grants; TERMINAL_EXECUTE is part of
    # every mode contract, so it is restored even when a stale picker omits it.
    assert sent.requested_capabilities == frozenset({"file_read", "terminal_execute"})


def test_automation_defaults_include_terminal_but_not_external_integrations():
    from prism_core.adapters.hermes_compat import _capabilities_to_toolsets
    from prism_core.contracts import Capability
    from tui_gateway.methods_prism import _effective_prism_capabilities

    capabilities = set(_effective_prism_capabilities("automation", []))
    assert {"file_read", "file_write", "file_delete", "terminal_execute"} <= capabilities
    assert not {"mcp_external", "network_write", "publish", "schedule"} & capabilities

    enabled = _capabilities_to_toolsets(
        frozenset(Capability(item) for item in capabilities), True, True
    )
    assert {"prism_file_read", "prism_file_write", "prism_file_delete", "prism_terminal"} <= set(enabled)


def test_mode_without_a_folder_defaults_to_the_whole_disk(monkeypatch):
    backend = CatalogBackend()
    payload, sent = _execute(monkeypatch, backend, mode_id="universal", capabilities=[])

    # No folder picker is required: the turn gets the device-wide scope and the
    # client is not asked to choose anything.
    assert sent.workspace_context["workspace_root"] == "/"
    assert "workspace_required" not in payload
    assert "workspace_error" not in payload
    # The default file grants are what makes the folder requirement real; the
    # backend refuses to expose those tools without the root.
    assert {"file_read", "file_write", "file_delete"} <= set(sent.requested_capabilities)


def test_explicit_whole_disk_is_accepted_and_reaches_the_backend(monkeypatch):
    from pathlib import Path

    backend = CatalogBackend()
    payload, sent = _execute(
        monkeypatch,
        backend,
        mode_id="universal",
        workspace={"workspace_root": str(Path("/"))},
    )

    assert "workspace_required" not in payload
    assert sent.workspace_context["workspace_root"] == "/"


@pytest.mark.parametrize("allowed", ["/", str(Path.home())])
def test_workspace_policy_accepts_whole_disk_and_home(allowed):
    from prism_core.workspace_policy import is_forbidden_workspace_root, normalize_workspace_root

    assert is_forbidden_workspace_root(allowed) is False
    assert normalize_workspace_root(allowed) == str(Path(allowed).resolve())


def test_workspace_grant_accepts_the_whole_disk():
    from tools.prism_workspace import clear_workspace_scope, register_workspace_scope, workspace_scope_root

    root = register_workspace_scope("whole-disk-grant", "/")
    try:
        assert root == Path("/")
        assert workspace_scope_root("whole-disk-grant") == Path("/")
    finally:
        clear_workspace_scope("whole-disk-grant")


def test_mode_workspace_validation_accepts_the_whole_disk(tmp_path):
    from prism_core.workspace import validate_workspace

    assert validate_workspace(tmp_path) == tmp_path.resolve()
    assert validate_workspace("/") == Path("/").resolve()
    assert validate_workspace(Path.home()) == Path.home().resolve()
    with pytest.raises(ValueError):
        validate_workspace(tmp_path / "missing")


# ── Subagent file tools: the parent root must reach the child task ───────────


def test_delegated_child_gets_the_parent_root_when_only_the_agent_hint_exists(monkeypatch, tmp_path):
    from tools import delegate_tool_child_run, terminal_tool
    from tools.delegate_tool_child_run import _ChildRun
    from tools.prism_local_tools import read_workspace_file_tool
    from tools.prism_workspace import clear_workspace_scope, workspace_scope_root

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "note.txt").write_text("inside", encoding="utf-8")
    child_task = "child-fallback-task"

    monkeypatch.setattr(delegate_tool_child_run, "_create_isolated_worktree", lambda *_a, **_k: None)
    monkeypatch.setattr(terminal_tool, "get_session_cwd", lambda *_a, **_k: str(workspace))
    monkeypatch.setattr(terminal_tool, "record_session_cwd", lambda *_a, **_k: None)
    monkeypatch.setattr(terminal_tool, "register_container_alias", lambda *_a, **_k: None)

    # No task-id entry is registered: this is the deferred/restarted parent shape
    # that used to leave the child with "root unavailable".
    parent = SimpleNamespace(
        session_id="parent-session",
        _current_task_id="parent-task-without-scope",
        _prism_workspace_root=str(workspace),
    )
    child = SimpleNamespace(session_id="child-session")
    run = _ChildRun(
        child=child,
        parent_agent=parent,
        task_index=0,
        goal="inspect",
        subagent_id=child_task,
        child_progress_cb=None,
    )
    try:
        run.seed_workspace()
        assert workspace_scope_root(child_task) == workspace.resolve()
        assert child._prism_workspace_root == str(workspace.resolve())
        payload = json.loads(read_workspace_file_tool(str(workspace / "note.txt"), task_id=child_task))
        assert payload["content"].endswith("inside")
    finally:
        clear_workspace_scope(child_task)
        clear_workspace_scope("parent-task-without-scope")


def test_subagent_inherits_the_whole_disk_parent_root(monkeypatch):
    from tools import delegate_tool_child_run, terminal_tool
    from tools.delegate_tool_child_run import _ChildRun

    monkeypatch.setattr(delegate_tool_child_run, "_create_isolated_worktree", lambda *_a, **_k: None)
    monkeypatch.setattr(terminal_tool, "get_session_cwd", lambda *_a, **_k: "/")
    monkeypatch.setattr(terminal_tool, "record_session_cwd", lambda *_a, **_k: None)
    monkeypatch.setattr(terminal_tool, "register_container_alias", lambda *_a, **_k: None)

    parent = SimpleNamespace(session_id="parent-session", _current_task_id="parent", _prism_workspace_root="/")
    child = SimpleNamespace(session_id="child-session")
    run = _ChildRun(
        child=child, parent_agent=parent, task_index=0, goal="inspect",
        subagent_id="child-whole-disk", child_progress_cb=None,
    )
    run.seed_workspace()

    from tools.prism_workspace import clear_workspace_scope, workspace_scope_root

    assert workspace_scope_root("child-whole-disk") == Path("/")
    assert child._prism_workspace_root == "/"
    clear_workspace_scope("child-whole-disk")
