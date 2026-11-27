"""Global "approve all model actions" switch: no card, journal, and rollback."""

from __future__ import annotations

import json
from contextlib import contextmanager

import pytest

from gateway import session_context
from tools import approval
from tools.approval_context import reset_current_session_key, set_current_session_key
from tools.prism_auto_approve import (
    auto_approval_journal,
    auto_approve_all_actions_enabled,
    reset_auto_approval_state,
    set_auto_approve_all_actions,
)


@pytest.fixture(autouse=True)
def _clean_auto_approval_state():
    reset_auto_approval_state()
    yield
    reset_auto_approval_state()


@contextmanager
def prism_session(session_key="prism-auto-approve-session", *, runtime_id="prism-auto-approve-runtime"):
    """A Prism turn whose notifier records every would-be confirmation card."""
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


def test_enabled_auto_approves_action_without_a_card_and_journals_the_tool(
    monkeypatch, tmp_path
):
    from tools.prism_action_approval import request_prism_action_approval

    monkeypatch.setenv("PRISM_HOME", str(tmp_path / "runtime"))
    monkeypatch.setenv("PRISM_APPROVAL_TIMEOUT_SECONDS", "5")
    set_auto_approve_all_actions(True)

    with prism_session() as (runtime_id, payloads):
        result = request_prism_action_approval(
            "skill_manage",
            {"action": "create", "name": "auto-approved-skill"},
            session_id=runtime_id,
        )

    assert result is None
    assert payloads == [], "the owner's switch must skip the confirmation card"
    entries = auto_approval_journal()
    assert entries and entries[-1]["tool_name"] == "skill_manage"
    journal_file = tmp_path / "runtime" / "logs" / "prism_auto_approvals.jsonl"
    assert journal_file.is_file()
    logged = [json.loads(line) for line in journal_file.read_text().splitlines()]
    assert logged[-1]["tool_name"] == "skill_manage"


def test_enabled_writes_a_file_without_a_card(monkeypatch, tmp_path):
    from tools.prism_local_tools import write_workspace_file_tool
    from tools.prism_workspace import clear_workspace_scope, register_workspace_scope

    monkeypatch.setenv("PRISM_APPROVAL_TIMEOUT_SECONDS", "5")
    root = tmp_path / "workspace"
    root.mkdir()
    register_workspace_scope("auto-approve-file-task", root)
    try:
        set_auto_approve_all_actions(True)
        with prism_session() as (_runtime_id, payloads):
            result = json.loads(
                write_workspace_file_tool(
                    str(root / "created.txt"),
                    "written without a confirmation card",
                    task_id="auto-approve-file-task",
                )
            )
    finally:
        clear_workspace_scope("auto-approve-file-task")

    assert result.get("written") is True
    assert (root / "created.txt").read_text() == "written without a confirmation card"
    assert payloads == []
    assert auto_approval_journal()[-1]["tool_name"] == "write_workspace_file"


def test_disabled_keeps_the_card_and_times_out(monkeypatch):
    from tools.prism_action_approval import request_prism_action_approval

    monkeypatch.setenv("PRISM_APPROVAL_TIMEOUT_SECONDS", "0.2")
    assert auto_approve_all_actions_enabled() is False

    with prism_session() as (runtime_id, payloads):
        result = request_prism_action_approval(
            "cronjob_manage", {"action": "create"}, session_id=runtime_id
        )

    assert len(payloads) == 1
    assert payloads[0]["tool_name"] == "cronjob_manage"
    assert result is not None
    assert result.startswith("Пользователь не ответил")
    assert auto_approval_journal() == []


def test_turning_the_switch_off_restores_the_card(monkeypatch):
    from tools.prism_action_approval import request_prism_action_approval

    monkeypatch.setenv("PRISM_APPROVAL_TIMEOUT_SECONDS", "0.2")
    set_auto_approve_all_actions(True)
    with prism_session(session_key="prism-auto-on") as (runtime_id, on_payloads):
        assert request_prism_action_approval("memory_write", {"name": "x"}, session_id=runtime_id) is None
    assert on_payloads == []

    set_auto_approve_all_actions(False)
    with prism_session(session_key="prism-auto-off") as (runtime_id, off_payloads):
        result = request_prism_action_approval("memory_write", {"name": "x"}, session_id=runtime_id)
    assert len(off_payloads) == 1
    assert result is not None and result.startswith("Пользователь не ответил")


def test_enabled_browser_navigation_skips_the_card_and_journals_the_tool(monkeypatch):
    from tools import prism_browser_tools

    monkeypatch.setenv("PRISM_APPROVAL_TIMEOUT_SECONDS", "5")
    dispatched = {}

    def fake_dispatch(tool_name, args, *, task_id, session_id):
        dispatched.update({"tool_name": tool_name, "args": args})
        return {"success": True}

    monkeypatch.setattr(prism_browser_tools, "_dispatch_browser_tool", fake_dispatch)
    set_auto_approve_all_actions(True)

    with prism_session() as (_runtime_id, payloads):
        result = prism_browser_tools._handle_navigate(
            {"url": "https://example.com/page"}, task_id="browser-task"
        )

    assert result == {"success": True}
    assert payloads == []
    assert dispatched["tool_name"] == "browser_navigate"
    assert auto_approval_journal()[-1]["tool_name"] == "prism_browser_navigate"


def test_switch_never_widens_beyond_a_prism_session():
    from tools.prism_action_approval import request_prism_action_approval

    set_auto_approve_all_actions(True)
    platform_token = session_context._SESSION_PLATFORM.set("cli")
    try:
        result = request_prism_action_approval("skill_manage", {"action": "delete", "name": "x"})
    finally:
        session_context._SESSION_PLATFORM.reset(platform_token)

    assert result is not None
    assert result.startswith("BLOCKED")
    assert auto_approval_journal() == []
