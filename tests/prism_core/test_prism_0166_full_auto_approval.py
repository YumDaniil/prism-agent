"""0.1.6.6 full auto-approval: the second switch and the four combinations.

0.1.6.5 added a hard floor: the master auto-approval switch never skipped the
card for deletion, a destructive terminal command, a process kill, or a git
rollback.  0.1.6.6 keeps that floor by default and adds a separate, off-by-
default switch.  Only ``master + irreversible`` may approve those calls without
a card, and their tool answer must say ``approval="auto"``.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from contextlib import contextmanager
from pathlib import Path

import pytest

from gateway import session_context
from tools import approval
from tools.approval_context import reset_current_session_key, set_current_session_key
from tools.prism_auto_approve import (
    IRREVERSIBLE_DELETE,
    IRREVERSIBLE_DESTRUCTIVE_COMMAND,
    IRREVERSIBLE_GIT_ROLLBACK,
    IRREVERSIBLE_PROCESS_KILL,
    auto_approval_journal,
    auto_approve_if_enabled,
    auto_approve_irreversible_actions_enabled,
    full_auto_approval_enabled,
    reset_auto_approval_state,
    set_auto_approve_all_actions,
    set_auto_approve_irreversible_actions,
)


@pytest.fixture(autouse=True)
def _clean_auto_state(monkeypatch, tmp_path):
    monkeypatch.setenv("PRISM_HOME", str(tmp_path / "runtime"))
    monkeypatch.setenv("PRISM_APPROVAL_TIMEOUT_SECONDS", "5")
    reset_auto_approval_state()
    yield
    reset_auto_approval_state()


@contextmanager
def prism_session(session_key="prism-full-auto-session", *, runtime_id="prism-full-auto-runtime"):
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


def _decision_recorder(choice: str = "once"):
    cards = []

    def decide(_session_key, _notify, data, *, surface, timeout):
        cards.append(dict(data))
        return {"resolved": True, "choice": choice}

    return cards, decide


# ---------------------------------------------------------------------------
# Four combinations
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "master,irreversible,expected_auto",
    [
        (False, False, False),
        (True, False, False),
        (False, True, False),
        (True, True, True),
    ],
)
def test_four_switch_combinations(monkeypatch, master, irreversible, expected_auto):
    from tools.prism_action_approval import request_prism_action_approval_outcome

    cards, decide = _decision_recorder("once")
    monkeypatch.setattr(approval, "await_gateway_decision", decide)
    set_auto_approve_all_actions(master, irreversible=irreversible, source="test")

    with prism_session() as (runtime_id, _payloads):
        error, auto_approved = request_prism_action_approval_outcome(
            "delete_file", {"path": "/tmp/prism-full-auto.txt"}, session_id=runtime_id
        )

    assert error is None
    assert auto_approved is expected_auto
    assert len(cards) == (0 if expected_auto else 1)
    if expected_auto:
        entry = auto_approval_journal()[-1]
        assert entry["tool_name"] == "delete_file"
        assert entry["irreversible"] == IRREVERSIBLE_DELETE
    else:
        assert auto_approval_journal() == []


def test_irreversible_switch_alone_does_not_bypass_the_master_switch():
    assert set_auto_approve_irreversible_actions(True, source="test") is True
    assert auto_approve_irreversible_actions_enabled() is True
    assert full_auto_approval_enabled() is False
    assert auto_approve_if_enabled(
        "delete_file", surface="test", arguments={"path": "/tmp/x"}
    ) is False
    assert auto_approval_journal() == []


def test_full_switch_approves_every_floor_kind_and_journals_the_reason():
    set_auto_approve_all_actions(True, irreversible=True, source="test")
    cases = [
        ("delete_file", {"path": "/tmp/x"}, IRREVERSIBLE_DELETE),
        ("prism_terminal", {"command": "rm -rf build"}, IRREVERSIBLE_DESTRUCTIVE_COMMAND),
        ("process_control", {"action": "kill", "pid": 1}, IRREVERSIBLE_PROCESS_KILL),
        ("git", {"action": "rollback"}, IRREVERSIBLE_GIT_ROLLBACK),
    ]
    for tool_name, arguments, reason in cases:
        assert auto_approve_if_enabled(tool_name, surface="test", arguments=arguments) is True
        entry = auto_approval_journal()[-1]
        assert entry["tool_name"] == tool_name
        assert entry["irreversible"] == reason


def test_turning_the_second_switch_off_restores_the_floor():
    set_auto_approve_all_actions(True, irreversible=True, source="test")
    assert auto_approve_if_enabled(
        "prism_terminal", surface="test", arguments={"command": "rm -rf build"}
    ) is True

    set_auto_approve_irreversible_actions(False, source="test")
    assert auto_approve_if_enabled(
        "prism_terminal", surface="test", arguments={"command": "rm -rf build"}
    ) is False
    assert [entry["tool_name"] for entry in auto_approval_journal()] == ["prism_terminal"]


def test_omitting_irreversible_keeps_the_second_switch_value():
    set_auto_approve_all_actions(True, irreversible=True, source="test")
    set_auto_approve_all_actions(True, source="test")
    assert auto_approve_irreversible_actions_enabled() is True

    set_auto_approve_all_actions(False, source="test")
    assert auto_approve_irreversible_actions_enabled() is True
    assert auto_approve_if_enabled(
        "delete_file", surface="test", arguments={"path": "/tmp/x"}
    ) is False
    reset_auto_approval_state()
    assert auto_approve_irreversible_actions_enabled() is False


# ---------------------------------------------------------------------------
# Tool answers say "auto" only under full auto-approval
# ---------------------------------------------------------------------------


def _terminal_scope(monkeypatch, tmp_path, task_id: str):
    from tools import prism_terminal_tool
    from tools.prism_workspace import clear_workspace_scope, register_workspace_scope

    root = tmp_path / task_id
    root.mkdir()
    register_workspace_scope(task_id, root)
    monkeypatch.setattr(prism_terminal_tool, "sandbox_available", lambda: True)
    monkeypatch.setattr(
        prism_terminal_tool,
        "run_sandboxed_command",
        lambda command, workspace, *, timeout, workdir: {
            "returncode": 0,
            "stdout": "ok\n",
            "stderr": "",
            "cwd": str(root),
        },
    )
    return root, lambda: clear_workspace_scope(task_id)


def test_terminal_rm_rf_answers_auto_with_full_approval(monkeypatch, tmp_path):
    from tools import prism_terminal_tool

    task_id = "full-auto-terminal"
    _root, cleanup = _terminal_scope(monkeypatch, tmp_path, task_id)
    cards, decide = _decision_recorder("once")
    monkeypatch.setattr(approval, "await_gateway_decision", decide)
    set_auto_approve_all_actions(True, irreversible=True, source="test")
    try:
        with prism_session() as (runtime_id, _payloads):
            result = json.loads(
                prism_terminal_tool.prism_terminal_tool(
                    "rm -rf build", task_id=task_id, session_id=runtime_id
                )
            )
    finally:
        cleanup()

    assert result["approved"] is True
    assert result["auto_approved"] is True
    assert result["approval"] == "auto"
    assert cards == []
    assert auto_approval_journal()[-1]["tool_name"] == "prism_terminal"


def test_delete_file_answers_auto_with_full_approval(monkeypatch, tmp_path):
    from tools.prism_local_tools import delete_file_tool
    from tools.prism_workspace import clear_workspace_scope, register_workspace_scope

    root = tmp_path / "full-auto-delete"
    root.mkdir()
    target = root / "gone.txt"
    target.write_text("delete me", encoding="utf-8")
    task_id = "full-auto-delete"
    register_workspace_scope(task_id, root)
    cards, decide = _decision_recorder("once")
    monkeypatch.setattr(approval, "await_gateway_decision", decide)
    set_auto_approve_all_actions(True, irreversible=True, source="test")
    try:
        with prism_session() as (_runtime_id, payloads):
            result = json.loads(delete_file_tool(str(target), task_id=task_id))
    finally:
        clear_workspace_scope(task_id)

    assert result["deleted"] is True
    assert result["approval"] == "auto"
    assert not target.exists()
    assert cards == [] and payloads == []
    assert auto_approval_journal()[-1]["irreversible"] == IRREVERSIBLE_DELETE


def test_process_kill_answers_auto_with_full_approval(monkeypatch):
    pytest.importorskip("psutil")
    from tools.prism_ops_process import process_control_tool

    sleeper = subprocess.Popen(["sleep", "30"])
    cards, decide = _decision_recorder("once")
    monkeypatch.setattr(approval, "await_gateway_decision", decide)
    set_auto_approve_all_actions(True, irreversible=True, source="test")
    try:
        with prism_session() as (_runtime_id, _payloads):
            result = json.loads(process_control_tool("kill", pid=sleeper.pid, confirm=True))
            assert sleeper.wait(timeout=5) is not None
    finally:
        if sleeper.poll() is None:
            sleeper.kill()
            sleeper.wait(timeout=5)

    assert result["ok"] is True, result
    assert result["approval"] == "auto"
    assert cards == []


def _git(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True)


def test_git_rollback_answers_auto_with_full_approval(monkeypatch, tmp_path):
    if shutil.which("git") is None:
        pytest.skip("git is not installed")
    from tools.prism_ops_git import git_tool
    from tools.prism_workspace import clear_workspace_scope, register_workspace_scope

    root = tmp_path / "full-auto-git"
    root.mkdir()
    assert _git(root, "init", "-b", "work").returncode == 0
    assert _git(root, "config", "user.email", "prism@example.com").returncode == 0
    assert _git(root, "config", "user.name", "Prism Test").returncode == 0
    (root / "a.txt").write_text("one\n", encoding="utf-8")
    assert _git(root, "add", "a.txt").returncode == 0
    assert _git(root, "commit", "-m", "one").returncode == 0
    first = _git(root, "rev-parse", "HEAD").stdout.strip()
    (root / "b.txt").write_text("two\n", encoding="utf-8")
    assert _git(root, "add", "b.txt").returncode == 0
    assert _git(root, "commit", "-m", "two").returncode == 0
    second = _git(root, "rev-parse", "HEAD").stdout.strip()

    task_id = "full-auto-git"
    register_workspace_scope(task_id, root)
    cards, decide = _decision_recorder("once")
    monkeypatch.setattr(approval, "await_gateway_decision", decide)
    set_auto_approve_all_actions(True, irreversible=True, source="test")
    try:
        with prism_session() as (_runtime_id, _payloads):
            result = json.loads(
                git_tool(
                    "rollback",
                    path=".",
                    task_id=task_id,
                    target="HEAD~1",
                    backup_ref="before-full-auto",
                    confirm=True,
                )
            )
    finally:
        clear_workspace_scope(task_id)

    assert result["ok"] is True, result
    assert result["approval"] == "auto"
    assert result["previous_head"] == second
    assert result["head"] == first
    assert cards == []
