"""0.1.5.8 core fixes: terminal classification, listing errors, semantic tool search, approvals.

Everything here is offline: the terminal runner, the provider, and the approval wait are
all replaced at their seams, so the tests assert Prism's decisions rather than a machine's
installed tools.
"""

from __future__ import annotations

import contextlib
import json
from pathlib import Path

import pytest

from gateway import session_context
from tools import approval
from tools.approval_context import reset_current_session_key, set_current_session_key


# ── 1. Terminal classification: read-only runs, mutating asks ────────────────

READ_ONLY_COMMANDS = (
    "pwd",
    "ls -la",
    "cat README.md",
    "grep -rn todo .",
    "find . -name '*.py'",
    "git status",
    "git log --oneline -5",
    "git diff --stat",
    "du -sh .",
    "df -h",
    "head -20 notes.txt",
    "wc -l notes.txt",
    "sed -n '1,5p' notes.txt",
    "ls | wc -l",
    "echo done > /dev/null",
    "pwd 2>&1",
    "ls &> /dev/null",
)

MUTATING_COMMANDS = (
    "rm -rf build",
    "mv old.txt new.txt",
    "cp source.txt copy.txt",
    "mkdir new-folder",
    "touch marker",
    "chmod +x run.sh",
    "git push",
    "git commit -m 'change'",
    "git checkout main",
    "git branch feature",
    "git tag v1.0.0",
    "git log --output=/tmp/prism-log.txt",
    "pip install requests",
    "brew install jq",
    "npm install",
    "sed -i '' 's/a/b/' notes.txt",
    "echo changed > notes.txt",
    "ls && rm -rf build",
    "cd /tmp && ls && cat notes.txt",
    "find . -delete",
    "find . -exec rm {} ;",
    "cat notes.txt | tee copy.txt",
    "python -c 'open(\"x\", \"w\").write(\"y\")'",
    "sudo ls",
    "echo $(whoami)",
    "sleep 5 & rm -rf build",
    # Background state is a side effect even when every command only reads.
    "ls 2>/dev/null &",
    "nohup sleep 300 &",
    "frobnicate --do-it",
)


@pytest.mark.parametrize("command", READ_ONLY_COMMANDS)
def test_read_only_commands_are_classified_read_only(command):
    from prism_core.terminal_policy import classify_terminal_command

    assert classify_terminal_command(command).value == "read_only"


@pytest.mark.parametrize("command", MUTATING_COMMANDS)
def test_mutating_commands_are_classified_mutating(command):
    from prism_core.terminal_policy import classify_terminal_command

    assert classify_terminal_command(command).value == "mutating"


def test_empty_or_unparseable_commands_fail_closed():
    from prism_core.terminal_policy import command_requires_approval

    assert command_requires_approval("") is True
    assert command_requires_approval("cat 'unterminated") is True


@pytest.mark.parametrize("mode", ("universal", "coder", "research", "automation", "documents"))
def test_all_five_modes_expose_the_terminal(mode):
    from prism_core.contracts import Capability
    from prism_core.tools import CapabilityState, resolve_capability
    from prism_modes.registry import PRODUCTION_MODE_REGISTRY
    from tui_gateway.methods_prism import _effective_prism_capabilities

    definition = PRODUCTION_MODE_REGISTRY.get(mode)
    assert Capability.TERMINAL_EXECUTE in definition.allowed_capabilities
    resolution = resolve_capability(definition, Capability.TERMINAL_EXECUTE)
    assert resolution.state is CapabilityState.APPROVAL
    assert resolution.audit.get("mode_allowed") != "false"
    # An empty client capability list falls back to the mode's own grants, so the
    # terminal is not silently lost when a session was created before the picker loaded.
    assert "terminal_execute" in _effective_prism_capabilities(mode, [])


def test_terminal_toolset_is_routed_for_every_mode(monkeypatch):
    from prism_core.adapters.hermes_compat import _capabilities_to_toolsets
    from prism_core.contracts import Capability
    from tools import prism_terminal_tool

    monkeypatch.setattr(prism_terminal_tool, "sandbox_available", lambda: True)
    for mode in ("universal", "coder", "research", "automation", "documents"):
        from tui_gateway.methods_prism import _effective_prism_capabilities

        capabilities = frozenset(
            Capability(item) for item in _effective_prism_capabilities(mode, [])
        )
        assert "prism_terminal" in _capabilities_to_toolsets(capabilities, True, True)


def _terminal_scope(monkeypatch, tmp_path, task_id: str):
    from tools.prism_workspace import clear_workspace_scope, register_workspace_scope

    root = tmp_path / "terminal-root"
    root.mkdir(exist_ok=True)
    token = session_context._SESSION_PLATFORM.set("prism")
    register_workspace_scope(task_id, root)
    monkeypatch.setattr(
        "tools.prism_terminal_tool.sandbox_available", lambda: True
    )

    def cleanup() -> None:
        clear_workspace_scope(task_id)
        session_context._SESSION_PLATFORM.reset(token)

    return root, cleanup


def test_read_only_command_runs_without_asking_for_approval(monkeypatch, tmp_path):
    from tools import prism_terminal_tool

    _root, cleanup = _terminal_scope(monkeypatch, tmp_path, "terminal-read-only")
    monkeypatch.setattr(
        prism_terminal_tool,
        "request_prism_terminal_approval",
        lambda *_args, **_kwargs: pytest.fail("read-only command asked for approval"),
    )
    monkeypatch.setattr(
        prism_terminal_tool,
        "run_sandboxed_command",
        lambda command, workspace, *, timeout, workdir: {
            "returncode": 0, "stdout": "clean\n", "stderr": "", "cwd": ".",
        },
    )
    try:
        result = json.loads(prism_terminal_tool.prism_terminal_tool(
            "git status --short", task_id="terminal-read-only"
        ))
    finally:
        cleanup()

    assert result["approved"] is True
    assert result["read_only"] is True
    assert result["stdout"] == "clean\n"


def test_mutating_command_asks_for_approval_before_running(monkeypatch, tmp_path):
    from tools import prism_terminal_tool

    _root, cleanup = _terminal_scope(monkeypatch, tmp_path, "terminal-mutating")
    seen = []

    def deny(command, *, task_id, session_id=None, workdir=None, timeout=None):
        seen.append(command)
        return "Пользователь запретил действие"

    monkeypatch.setattr(prism_terminal_tool, "request_prism_terminal_approval", deny)
    monkeypatch.setattr(
        prism_terminal_tool,
        "run_sandboxed_command",
        lambda *_args, **_kwargs: pytest.fail("mutating command ran without approval"),
    )
    try:
        result = json.loads(prism_terminal_tool.prism_terminal_tool(
            "git push", task_id="terminal-mutating"
        ))
    finally:
        cleanup()

    assert seen == ["git push"]
    assert result["approved"] is False
    assert result["error"] == "Пользователь запретил действие"


# ── 2. list_directory: distinct errors and home-relative paths ──────────────


def _list_scope(tmp_path, name: str, root: Path | None = None) -> Path:
    from tools.prism_workspace import register_workspace_scope

    scope = root or (tmp_path / "scope")
    scope.mkdir(parents=True, exist_ok=True)
    register_workspace_scope(name, scope)
    return scope


def test_list_directory_reports_a_missing_path(tmp_path):
    from tools.prism_local_tools import list_directory_tool
    from tools.prism_workspace import clear_workspace_scope

    _list_scope(tmp_path, "list-missing")
    try:
        payload = json.loads(list_directory_tool(
            str(tmp_path / "scope" / "no-such-folder"), task_id="list-missing"
        ))
    finally:
        clear_workspace_scope("list-missing")

    assert payload["code"] == "path_not_found"
    assert "не существует" in payload["error"]
    assert payload["entries"] == []


def test_list_directory_reports_a_file_instead_of_a_folder(tmp_path):
    from tools.prism_local_tools import list_directory_tool
    from tools.prism_workspace import clear_workspace_scope

    root = _list_scope(tmp_path, "list-file")
    target = root / "notes.txt"
    target.write_text("hello", encoding="utf-8")
    try:
        payload = json.loads(list_directory_tool(str(target), task_id="list-file"))
    finally:
        clear_workspace_scope("list-file")

    assert payload["code"] == "not_a_directory"
    assert "не папка" in payload["error"]


def test_list_directory_reports_a_path_outside_the_allowed_scope(tmp_path):
    from tools.prism_local_tools import list_directory_tool
    from tools.prism_workspace import clear_workspace_scope

    root = _list_scope(tmp_path, "list-outside")
    outside = tmp_path / "outside"
    outside.mkdir()
    try:
        payload = json.loads(list_directory_tool(str(outside), task_id="list-outside"))
    finally:
        clear_workspace_scope("list-outside")

    assert payload["code"] == "path_outside_workspace"
    assert "вне разрешённой области" in payload["error"]
    assert root.exists()


def test_relative_paths_resolve_from_home_not_from_the_filesystem_root(tmp_path, monkeypatch):
    from tools import prism_local_tools
    from tools.prism_workspace import clear_workspace_scope

    home = tmp_path / "home"
    (home / "projects").mkdir(parents=True)
    (home / "projects" / "note.txt").write_text("inside", encoding="utf-8")
    _list_scope(tmp_path, "list-home", root=tmp_path)
    monkeypatch.setattr(prism_local_tools, "_home_directory", lambda: home)
    try:
        payload = json.loads(prism_local_tools.list_directory_tool("projects", task_id="list-home"))
        absolute = json.loads(prism_local_tools.list_directory_tool(
            str(home / "projects"), task_id="list-home"
        ))
    finally:
        clear_workspace_scope("list-home")

    assert "error" not in payload, payload
    assert payload["path"] == str(home / "projects")
    assert {entry["name"] for entry in payload["entries"]} == {"note.txt"}
    assert absolute["entries"] == payload["entries"]


def test_home_relative_path_outside_the_scope_is_refused(tmp_path, monkeypatch):
    from tools import prism_local_tools
    from tools.prism_workspace import clear_workspace_scope

    home = tmp_path / "home"
    (home / "private").mkdir(parents=True)
    narrow_scope = tmp_path / "narrow"
    narrow_scope.mkdir()
    clear_workspace_scope("list-home-outside")
    from tools.prism_workspace import register_workspace_scope

    register_workspace_scope("list-home-outside", narrow_scope)
    monkeypatch.setattr(prism_local_tools, "_home_directory", lambda: home)
    try:
        payload = json.loads(prism_local_tools.list_directory_tool(
            "private", task_id="list-home-outside"
        ))
    finally:
        clear_workspace_scope("list-home-outside")

    assert payload["code"] == "path_outside_workspace"
    assert "вне разрешённой области" in payload["error"]


# ── 3. tool_search: semantic queries reach list_disks ──────────────────────


def _tool_def(name: str, description: str) -> dict:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {"type": "object", "properties": {}},
        },
    }


def _prism_catalog():
    from tools.tool_search_catalog import build_catalog

    return build_catalog([
        _tool_def("list_disks", "Read-only storage usage for the system volume and mounted user volumes."),
        _tool_def("list_directory", "List one directory level inside the Prism filesystem scope."),
        _tool_def("read_workspace_file", "Read a UTF-8 text file inside the Prism filesystem scope."),
        _tool_def("write_workspace_file", "Create or replace one UTF-8 text file."),
        _tool_def("delete_file", "Permanently delete one regular file."),
        _tool_def("prism_terminal", "Run a foreground shell command inside the Prism filesystem scope."),
    ])


@pytest.mark.parametrize("query", (
    "check disk usage",
    "show disk space",
    "how much storage is free",
    "disk capacity",
))
def test_semantic_disk_queries_find_list_disks(query):
    from tools.tool_search_catalog import search_catalog

    hits = search_catalog(_prism_catalog(), query, limit=5)

    assert hits, query
    assert hits[0].name == "list_disks", [h.name for h in hits]


def test_synonyms_do_not_make_an_unrelated_query_match_everything():
    from tools.tool_search_catalog import search_catalog

    assert search_catalog(_prism_catalog(), "quarterly revenue forecast", limit=5) == []


def test_exact_tool_names_still_rank_first():
    from tools.tool_search_catalog import search_catalog

    hits = search_catalog(_prism_catalog(), "list_directory", limit=3)
    assert hits[0].name == "list_directory"


# ── 4. Approvals: three fixed outcomes and a three-minute window ───────────


@contextlib.contextmanager
def _prism_approval_route(session_key: str = "prism-0158-session"):
    runtime_id = "prism-0158-runtime"
    approval.register_gateway_notify(session_key, lambda _payload: None)
    tokens = session_context.set_session_vars(
        platform="prism", session_key=session_key, ui_session_id=runtime_id,
    )
    key_token = set_current_session_key(session_key)
    try:
        yield runtime_id
    finally:
        reset_current_session_key(key_token)
        session_context.clear_session_vars(tokens)
        approval.unregister_gateway_notify(session_key)


def test_default_confirmation_window_is_three_minutes(monkeypatch):
    from tools.prism_action_approval import prism_approval_timeout

    monkeypatch.delenv("PRISM_APPROVAL_TIMEOUT_SECONDS", raising=False)
    assert prism_approval_timeout() == 180.0


def test_unanswered_confirmation_reports_the_three_minute_cancellation(monkeypatch):
    from tools.prism_action_approval import request_prism_action_approval

    monkeypatch.setattr(
        approval, "await_gateway_decision",
        lambda *_args, **_kwargs: {"resolved": False, "choice": None},
    )
    with _prism_approval_route() as runtime_id:
        result = request_prism_action_approval(
            "cronjob_manage", {"action": "create"}, session_id=runtime_id,
        )

    assert result == (
        "Пользователь не ответил в течение 3 минут. Действие отменено, изменений нет"
    )


def test_delivery_failure_names_the_reason(monkeypatch):
    from tools.prism_action_approval import request_prism_action_approval

    monkeypatch.setattr(
        approval, "await_gateway_decision",
        lambda *_args, **_kwargs: {
            "resolved": False, "choice": None,
            "notify_failed": True, "notify_error": "socket closed",
        },
    )
    with _prism_approval_route() as runtime_id:
        result = request_prism_action_approval(
            "cronjob_manage", {"action": "create"}, session_id=runtime_id,
        )

    assert result == "Подтверждение не доставлено: socket closed. Действие не выполнено"


def test_user_refusal_reports_a_refusal(monkeypatch):
    from tools.prism_action_approval import request_prism_action_approval

    monkeypatch.setattr(
        approval, "await_gateway_decision",
        lambda *_args, **_kwargs: {"resolved": True, "choice": "deny"},
    )
    with _prism_approval_route() as runtime_id:
        result = request_prism_action_approval(
            "cronjob_manage", {"action": "create"}, session_id=runtime_id,
        )

    assert result == "Пользователь запретил действие"


def test_file_mutation_approval_uses_the_same_three_outcomes(monkeypatch, tmp_path):
    from tools.prism_local_tools import request_prism_file_mutation_approval
    from tools.prism_workspace import clear_workspace_scope, register_workspace_scope

    root = tmp_path / "workspace"
    root.mkdir()
    target = root / "note.txt"
    target.write_text("keep", encoding="utf-8")
    register_workspace_scope("approval-file-0158", root)
    try:
        with _prism_approval_route() as runtime_id:
            monkeypatch.setattr(
                approval, "await_gateway_decision",
                lambda *_args, **_kwargs: {"resolved": False, "choice": None},
            )
            timed_out = request_prism_file_mutation_approval(
                "delete_file", [target], task_id="approval-file-0158",
            )
            monkeypatch.setattr(
                approval, "await_gateway_decision",
                lambda *_args, **_kwargs: {
                    "resolved": False, "choice": None,
                    "notify_failed": True, "notify_error": "window gone",
                },
            )
            not_delivered = request_prism_file_mutation_approval(
                "delete_file", [target], task_id="approval-file-0158",
            )
            monkeypatch.setattr(
                approval, "await_gateway_decision",
                lambda *_args, **_kwargs: {"resolved": True, "choice": "deny"},
            )
            refused = request_prism_file_mutation_approval(
                "delete_file", [target], task_id="approval-file-0158",
            )
    finally:
        clear_workspace_scope("approval-file-0158")

    assert timed_out == (
        "Пользователь не ответил в течение 3 минут. Действие отменено, изменений нет"
    )
    assert not_delivered == "Подтверждение не доставлено: window gone. Действие не выполнено"
    assert refused == "Пользователь запретил действие"
    assert target.read_text(encoding="utf-8") == "keep"


def test_notify_exception_text_is_returned_by_the_wait_seam():
    from tools.approval_gateway_wait import _await_gateway_decision

    def notify(_payload):
        raise RuntimeError("surface down")

    decision = _await_gateway_decision(
        "prism-0158-notify-failure", notify, {"command": "x"}, timeout=0.05,
    )

    assert decision["notify_failed"] is True
    assert decision["notify_error"] == "surface down"


def test_the_wait_seam_reports_a_timeout_without_a_delivery_error():
    from tools.approval_gateway_wait import _await_gateway_decision

    decision = _await_gateway_decision(
        "prism-0158-timeout", lambda _payload: None, {"command": "x"}, timeout=0.05,
    )

    assert decision["resolved"] is False
    assert not decision.get("notify_failed")
    assert decision["choice"] is None
