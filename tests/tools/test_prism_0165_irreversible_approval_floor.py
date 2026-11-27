"""0.1.6.5 hard floor: irreversible actions always show the confirmation card.

The owner's global auto-approval switch may skip the card only for reversible
work.  Deleting a file, a destructive shell command (``rm -rf`` and peers),
killing a process, and a git rollback always reach the inline card, so their
answer can only be ``user_once`` or ``denied`` — never ``auto``.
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
    irreversible_action_reason,
    reset_auto_approval_state,
    set_auto_approve_all_actions,
)

FLOOR_CASES = [
    ("delete_file", {"path": "/tmp/prism-floor.txt"}, IRREVERSIBLE_DELETE),
    ("prism_terminal", {"command": "rm -rf build"}, IRREVERSIBLE_DESTRUCTIVE_COMMAND),
    ("process_control", {"action": "kill", "pid": 4242}, IRREVERSIBLE_PROCESS_KILL),
    ("git", {"action": "rollback", "backup_ref": "before-floor"}, IRREVERSIBLE_GIT_ROLLBACK),
]


@pytest.fixture(autouse=True)
def _clean_auto_state(monkeypatch, tmp_path):
    monkeypatch.setenv("PRISM_HOME", str(tmp_path / "runtime"))
    monkeypatch.setenv("PRISM_APPROVAL_TIMEOUT_SECONDS", "5")
    reset_auto_approval_state()
    yield
    reset_auto_approval_state()


@contextmanager
def prism_session(session_key="prism-floor-session", *, runtime_id="prism-floor-runtime"):
    """A Prism turn with a registered notifier, as the desktop app provides."""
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


# ---------------------------------------------------------------------------
# The floor itself
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("tool_name,arguments,reason", FLOOR_CASES)
def test_irreversible_action_is_classified(tool_name, arguments, reason):
    assert irreversible_action_reason(tool_name, arguments) == reason


@pytest.mark.parametrize("tool_name,arguments,reason", FLOOR_CASES)
def test_auto_switch_never_approves_an_irreversible_action(tool_name, arguments, reason):
    set_auto_approve_all_actions(True, source="test")

    assert auto_approve_if_enabled("some_safe_tool", surface="test") is True
    assert auto_approve_if_enabled(tool_name, surface="test", arguments=arguments) is False
    # Only the safe action was journaled; the floor refusal is not an approval.
    assert [entry["tool_name"] for entry in auto_approval_journal()] == ["some_safe_tool"]


@pytest.mark.parametrize("tool_name,arguments,reason", FLOOR_CASES)
def test_irreversible_action_always_reaches_the_card(monkeypatch, tool_name, arguments, reason):
    from tools.prism_action_approval import request_prism_action_approval_outcome

    cards, decide = _decision_recorder("once")
    monkeypatch.setattr(approval, "await_gateway_decision", decide)
    set_auto_approve_all_actions(True, source="test")

    with prism_session() as (runtime_id, _payloads):
        error, auto_approved = request_prism_action_approval_outcome(
            tool_name, arguments, session_id=runtime_id
        )

    assert error is None
    assert auto_approved is False, "an irreversible action must never report auto"
    assert len(cards) == 1, "the confirmation card must always be requested"
    assert cards[0]["tool_name"] == tool_name
    assert auto_approval_journal() == []


@pytest.mark.parametrize("tool_name,arguments,reason", FLOOR_CASES)
def test_denied_irreversible_action_is_denied_not_auto(monkeypatch, tool_name, arguments, reason):
    from tools.prism_action_approval import APPROVAL_DENIED_MESSAGE, request_prism_action_approval_outcome

    cards, decide = _decision_recorder("deny")
    monkeypatch.setattr(approval, "await_gateway_decision", decide)
    set_auto_approve_all_actions(True, source="test")

    with prism_session() as (runtime_id, _payloads):
        error, auto_approved = request_prism_action_approval_outcome(
            tool_name, arguments, session_id=runtime_id
        )

    assert error == APPROVAL_DENIED_MESSAGE
    assert auto_approved is False
    assert len(cards) == 1
    assert auto_approval_journal() == []


def test_reversible_file_write_can_still_be_auto_approved(monkeypatch):
    from tools.prism_action_approval import request_prism_action_approval_outcome

    def must_not_show_a_card(*_args, **_kwargs):
        pytest.fail("a reversible write asked for a card with auto-approval on")

    monkeypatch.setattr(approval, "await_gateway_decision", must_not_show_a_card)
    set_auto_approve_all_actions(True, source="test")

    with prism_session() as (runtime_id, payloads):
        error, auto_approved = request_prism_action_approval_outcome(
            "write_file", {"path": "/tmp/created.txt", "content": "ok"}, session_id=runtime_id
        )

    assert error is None
    assert auto_approved is True
    assert payloads == []
    assert auto_approval_journal()[-1]["tool_name"] == "write_file"


@pytest.mark.parametrize(
    "command",
    [
        "rm -rf build",
        "rm -fr build",
        "rm build/output.txt",
        "rmdir old-folder",
        "find . -name '*.tmp' -delete",
        "sudo rm -rf /tmp/prism",
        "git reset --hard HEAD~1",
        "python3 -c 'import shutil; shutil.rmtree(\"build\")'",
        "echo $(rm -rf build)",
        "true `rm -rf build`",
        "eval 'rm -rf build'",
    ],
)
def test_destructive_terminal_commands_are_never_auto_approved(command):
    set_auto_approve_all_actions(True, source="test")
    assert auto_approve_if_enabled(
        "prism_terminal", surface="test", arguments={"command": command}
    ) is False
    assert auto_approval_journal() == []


def test_safe_mutating_terminal_command_stays_auto_approved():
    set_auto_approve_all_actions(True, source="test")
    assert auto_approve_if_enabled(
        "prism_terminal", surface="test", arguments={"command": "mkdir -p build"}
    ) is True
    assert auto_approval_journal()[-1]["tool_name"] == "prism_terminal"


def test_non_destructive_actions_of_the_same_tools_stay_auto_approved():
    set_auto_approve_all_actions(True, source="test")
    assert auto_approve_if_enabled(
        "process_control", surface="test", arguments={"action": "list"}
    ) is True
    assert auto_approve_if_enabled(
        "git", surface="test", arguments={"action": "commit"}
    ) is True
    assert [entry["tool_name"] for entry in auto_approval_journal()] == [
        "process_control",
        "git",
    ]


# ---------------------------------------------------------------------------
# Tool answers
# ---------------------------------------------------------------------------


def test_terminal_rm_rf_answers_user_once_with_auto_on(monkeypatch, tmp_path):
    from tools import prism_terminal_tool

    task_id = "floor-terminal"
    _root, cleanup = _terminal_scope(monkeypatch, tmp_path, task_id)
    cards, decide = _decision_recorder("once")
    monkeypatch.setattr(approval, "await_gateway_decision", decide)
    set_auto_approve_all_actions(True, source="test")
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
    assert result["auto_approved"] is False
    assert result["approval"] == "user_once"
    assert result["approval"] != "auto"
    assert len(cards) == 1
    assert auto_approval_journal() == []


def test_terminal_refuses_a_seam_that_claims_auto_for_rm_rf(monkeypatch, tmp_path):
    from tools import prism_terminal_tool

    task_id = "floor-terminal-seam"
    _root, cleanup = _terminal_scope(monkeypatch, tmp_path, task_id)
    monkeypatch.setattr(
        prism_terminal_tool,
        "request_prism_terminal_approval",
        lambda *_args, **_kwargs: (None, True),
    )
    try:
        with prism_session() as (_runtime_id, _payloads):
            result = json.loads(
                prism_terminal_tool.prism_terminal_tool("rm -rf build", task_id=task_id)
            )
    finally:
        cleanup()

    assert result["approved"] is False
    assert result["auto_approved"] is False
    assert result["approval"] == "denied"
    assert "irreversible" in result["error"]


def test_delete_file_answers_user_once_with_auto_on(monkeypatch, tmp_path):
    from tools.prism_local_tools import delete_file_tool
    from tools.prism_workspace import clear_workspace_scope, register_workspace_scope

    root = tmp_path / "floor-delete"
    root.mkdir()
    target = root / "keep.txt"
    target.write_text("keep", encoding="utf-8")
    task_id = "floor-delete"
    register_workspace_scope(task_id, root)
    cards, decide = _decision_recorder("once")
    monkeypatch.setattr(approval, "await_gateway_decision", decide)
    set_auto_approve_all_actions(True, source="test")
    try:
        with prism_session() as (_runtime_id, _payloads):
            result = json.loads(delete_file_tool(str(target), task_id=task_id))
    finally:
        clear_workspace_scope(task_id)

    assert result["deleted"] is True
    assert result["approval"] == "user_once"
    assert not target.exists()
    assert len(cards) == 1
    assert cards[0]["tool_name"] == "delete_file"
    assert auto_approval_journal() == []


def test_delete_file_denied_reports_denied_and_keeps_the_file(monkeypatch, tmp_path):
    from tools.prism_local_tools import delete_file_tool
    from tools.prism_workspace import clear_workspace_scope, register_workspace_scope

    root = tmp_path / "floor-delete-denied"
    root.mkdir()
    target = root / "keep.txt"
    target.write_text("keep", encoding="utf-8")
    task_id = "floor-delete-denied"
    register_workspace_scope(task_id, root)
    _cards, decide = _decision_recorder("deny")
    monkeypatch.setattr(approval, "await_gateway_decision", decide)
    set_auto_approve_all_actions(True, source="test")
    try:
        with prism_session() as (_runtime_id, _payloads):
            result = json.loads(delete_file_tool(str(target), task_id=task_id))
    finally:
        clear_workspace_scope(task_id)

    assert result["deleted"] is False
    assert result["approval"] == "denied"
    assert result["code"] == "approval_denied"
    assert target.read_text(encoding="utf-8") == "keep"
    assert auto_approval_journal() == []


def test_process_kill_answers_user_once_with_auto_on(monkeypatch):
    pytest.importorskip("psutil")
    from tools.prism_ops_process import process_control_tool

    sleeper = subprocess.Popen(["sleep", "30"])
    cards, decide = _decision_recorder("once")
    monkeypatch.setattr(approval, "await_gateway_decision", decide)
    set_auto_approve_all_actions(True, source="test")
    try:
        with prism_session() as (_runtime_id, _payloads):
            result = json.loads(process_control_tool("kill", pid=sleeper.pid, confirm=True))
            assert sleeper.wait(timeout=5) is not None
    finally:
        if sleeper.poll() is None:
            sleeper.kill()
            sleeper.wait(timeout=5)

    assert result["ok"] is True, result
    assert result["approval"] == "user_once"
    assert len(cards) == 1
    assert cards[0]["tool_name"] == "process_control"
    assert auto_approval_journal() == []


def _git(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True)


def test_git_rollback_answers_user_once_with_auto_on(monkeypatch, tmp_path):
    if shutil.which("git") is None:
        pytest.skip("git is not installed")
    from tools.prism_ops_git import git_tool
    from tools.prism_workspace import clear_workspace_scope, register_workspace_scope

    root = tmp_path / "floor-git"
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

    task_id = "floor-git"
    register_workspace_scope(task_id, root)
    cards, decide = _decision_recorder("once")
    monkeypatch.setattr(approval, "await_gateway_decision", decide)
    set_auto_approve_all_actions(True, source="test")
    try:
        with prism_session() as (_runtime_id, _payloads):
            result = json.loads(
                git_tool(
                    "rollback",
                    path=".",
                    task_id=task_id,
                    target="HEAD~1",
                    backup_ref="before-floor",
                    confirm=True,
                )
            )
    finally:
        clear_workspace_scope(task_id)

    assert result["ok"] is True, result
    assert result["approval"] == "user_once"
    assert result["previous_head"] == second
    assert result["head"] == first
    assert len(cards) == 1
    assert cards[0]["tool_name"] == "git"
    assert auto_approval_journal() == []
