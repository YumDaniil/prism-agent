"""0.1.5.12 terminal policy: ``cd`` chains and file redirections need approval."""

from __future__ import annotations

import pytest


READ_ONLY = (
    "ls",
    "ls -la",
    "cat notes.txt",
    "ls | wc -l",
    "ls; pwd; whoami",
    "git status",
    "sed -n '1,5p' notes.txt",
    # Writing to /dev/null is an intentional no-op, kept as read-only.
    "echo done > /dev/null",
    "ls 2>&1 | head",
)


MUTATING = (
    # ``cd`` changes shell state; the tool's workdir parameter replaces it.
    "cd /tmp",
    "cd /tmp && ls",
    "cd ~/Downloads && ls -l && cat report.txt",
    "cd . && rm -f marker",
    # A real file redirection is a write even without rm/mv.
    "ls > out.txt",
    "echo hi >> log.txt",
    "printf note > note.txt && cat note.txt",
    "cat notes.txt | tee copy.txt",
)


@pytest.mark.parametrize("command", READ_ONLY)
def test_read_only_commands_stay_read_only(command):
    from prism_core.terminal_policy import classify_terminal_command

    assert classify_terminal_command(command).value == "read_only"


@pytest.mark.parametrize("command", MUTATING)
def test_cd_and_redirect_chains_require_approval(command):
    from prism_core.terminal_policy import command_requires_approval

    assert command_requires_approval(command) is True


def test_auto_approval_outcome_is_reported_separately_from_manual_consent(monkeypatch, tmp_path):
    from gateway import session_context
    from tools.prism_action_approval import (
        request_prism_action_approval,
        request_prism_action_approval_outcome,
    )
    from tools.prism_auto_approve import reset_auto_approval_state, set_auto_approve_all_actions

    monkeypatch.setenv("PRISM_HOME", str(tmp_path / "runtime"))
    platform_token = session_context._SESSION_PLATFORM.set("prism")
    reset_auto_approval_state()
    set_auto_approve_all_actions(True, source="test")
    try:
        outcome = request_prism_action_approval_outcome(
            "prism_terminal", {"command": "mkdir built"}, session_id=None
        )
        # The legacy signature keeps returning only the blocking error.
        legacy = request_prism_action_approval(
            "prism_terminal", {"command": "mkdir built"}, session_id=None
        )
    finally:
        reset_auto_approval_state()
        session_context._SESSION_PLATFORM.reset(platform_token)

    assert outcome == (None, True)
    assert legacy is None
