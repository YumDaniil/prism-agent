"""0.1.6.4 terminal approval audit: ``approved`` and ``auto_approved`` agree.

``approved: true`` with ``auto_approved: false`` may only mean that a person
pressed "once".  A read-only command or the global auto-approval switch skipped
the card, so both must report the bypass, and the extra ``approval`` field names
which path produced the answer.  A mutating command with no card and the switch
off must not report approval at all.
"""

from __future__ import annotations

import json

import pytest

from gateway import session_context


def _scope(monkeypatch, tmp_path, task_id: str):
    from tools import prism_terminal_tool
    from tools.prism_workspace import clear_workspace_scope, register_workspace_scope

    root = tmp_path / task_id
    root.mkdir()
    token = session_context._SESSION_PLATFORM.set("prism")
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

    def cleanup() -> None:
        clear_workspace_scope(task_id)
        session_context._SESSION_PLATFORM.reset(token)

    return root, cleanup


def test_read_only_command_is_audited_as_not_requiring_a_card(monkeypatch, tmp_path):
    from tools import prism_terminal_tool

    _root, cleanup = _scope(monkeypatch, tmp_path, "audit-read-only-0164")
    monkeypatch.setattr(
        prism_terminal_tool,
        "request_prism_terminal_approval",
        lambda *_args, **_kwargs: pytest.fail("read-only command asked for a card"),
    )
    try:
        result = json.loads(prism_terminal_tool.prism_terminal_tool(
            "ls", task_id="audit-read-only-0164"
        ))
    finally:
        cleanup()

    assert result["approved"] is True
    assert result["read_only"] is True
    # No card was shown; the audit must not imply a person approved it.
    assert result["auto_approved"] is True
    assert result["approval"] == "read_only"


def test_auto_approval_switch_reports_auto_and_journals_the_tool(monkeypatch, tmp_path):
    from tools import prism_terminal_tool
    from tools.prism_auto_approve import (
        auto_approval_journal,
        reset_auto_approval_state,
        set_auto_approve_all_actions,
    )

    monkeypatch.setenv("PRISM_HOME", str(tmp_path / "runtime"))
    _root, cleanup = _scope(monkeypatch, tmp_path, "audit-auto-0164")
    reset_auto_approval_state()
    set_auto_approve_all_actions(True, source="test")
    try:
        result = json.loads(prism_terminal_tool.prism_terminal_tool(
            "mkdir -p built", task_id="audit-auto-0164"
        ))
        journal = auto_approval_journal()
    finally:
        reset_auto_approval_state()
        cleanup()

    assert result["approved"] is True
    assert result["read_only"] is False
    assert result["auto_approved"] is True
    assert result["approval"] == "auto"
    assert journal[-1]["tool_name"] == "prism_terminal"
    assert journal[-1]["surface"] == "prism-action"


def test_a_person_pressing_once_is_the_only_user_approved_answer(monkeypatch, tmp_path):
    from tools import prism_terminal_tool

    _root, cleanup = _scope(monkeypatch, tmp_path, "audit-manual-0164")
    monkeypatch.setattr(
        prism_terminal_tool,
        "request_prism_terminal_approval",
        lambda *_args, **_kwargs: (None, False),
    )
    try:
        result = json.loads(prism_terminal_tool.prism_terminal_tool(
            "mkdir -p built", task_id="audit-manual-0164"
        ))
    finally:
        cleanup()

    assert result["approved"] is True
    assert result["auto_approved"] is False
    assert result["approval"] == "user_once"


def test_no_card_with_the_switch_off_cannot_report_approval(monkeypatch, tmp_path):
    from tools import prism_terminal_tool

    _root, cleanup = _scope(monkeypatch, tmp_path, "audit-no-route-0164")
    # The real approval seam is left in place: this Prism turn has no registered
    # window route and the global switch is off, so no card can be delivered.
    try:
        result = json.loads(prism_terminal_tool.prism_terminal_tool(
            "mkdir -p built", task_id="audit-no-route-0164"
        ))
    finally:
        cleanup()

    assert result["approved"] is False
    assert result["auto_approved"] is False
    assert result["approval"] == "denied"
    assert "Подтверждение не доставлено" in result["error"]


@pytest.mark.parametrize(
    "seam",
    [
        (None, False),
        (None, True),
        "Пользователь запретил действие",
        None,
    ],
)
def test_approval_seam_forms_never_claim_a_card_that_did_not_happen(
    monkeypatch, tmp_path, seam
):
    from tools import prism_terminal_tool

    _root, cleanup = _scope(monkeypatch, tmp_path, "audit-shapes-0164")
    monkeypatch.setattr(
        prism_terminal_tool,
        "request_prism_terminal_approval",
        lambda *_args, **_kwargs: seam,
    )
    try:
        result = json.loads(prism_terminal_tool.prism_terminal_tool(
            "mkdir -p built", task_id="audit-shapes-0164"
        ))
    finally:
        cleanup()

    if result["approved"] and not result["auto_approved"]:
        assert result["approval"] == "user_once"
    if not result["approved"]:
        assert result["auto_approved"] is False
