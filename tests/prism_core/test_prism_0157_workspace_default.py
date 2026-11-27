"""0.1.5.7: Prism's default working folder is the whole disk ("/")."""

from __future__ import annotations

import json

import pytest


def test_prism_workspace_root_defaults_to_the_whole_disk():
    from tui_gateway.methods_prism import _prism_workspace_root

    assert _prism_workspace_root({}, None) == ("/", None)
    assert _prism_workspace_root({"workspace": {}}, {"cwd": "/", "explicit_cwd": False}) == ("/", None)


def test_file_tools_work_at_the_whole_disk_root_without_a_folder_choice():
    from tools.prism_local_tools import list_directory_tool, read_workspace_file_tool
    from tools.prism_workspace import clear_workspace_scope, register_workspace_scope

    register_workspace_scope("whole-disk-tools", "/")
    try:
        listing = json.loads(list_directory_tool("/", task_id="whole-disk-tools", limit=10))
        assert "error" not in listing, listing
        assert listing["entries"]

        read = json.loads(read_workspace_file_tool("/etc/hosts", task_id="whole-disk-tools"))
        assert "error" not in read, read
        assert "content" in read
    finally:
        clear_workspace_scope("whole-disk-tools")


def test_terminal_runs_at_the_whole_disk_root():
    from tools.prism_terminal_tool import run_sandboxed_command, sandbox_available

    if not sandbox_available():
        pytest.skip("macOS sandbox-exec is unavailable in this environment")

    result = run_sandboxed_command("pwd", "/")
    assert result["returncode"] == 0, result
    # 0.1.5.12: cwd is absolute; a "/" root no longer degrades to ".".
    assert result["cwd"] == "/"


def test_prism_session_create_defaults_cwd_to_root(monkeypatch):
    from tui_gateway import server

    monkeypatch.setenv("PRISM_HOME", "/tmp/prism-0157-home")
    monkeypatch.setattr(server, "_schedule_agent_build", lambda _sid: None)
    monkeypatch.setattr(server, "_schedule_session_cap_enforcement", lambda: None)

    response = server.handle_request({
        "id": "rpc-create-root", "method": "session.create",
        "params": {"title": "root default", "source": "desktop"},
    })
    sid = response["result"]["session_id"]
    try:
        session = server._sessions[sid]
        assert session["cwd"] == "/"
        assert session["cwd_unset"] is False
        assert response["result"]["info"]["cwd"] == "/"
    finally:
        server._sessions.pop(sid, None)
