"""0.1.6.11: a foreground terminal answer never claims a background job.

Field report: every ordinary foreground command (``ls``, ``git status``,
``pwd``) came back with ``background_pids: [0]``, ``background_detached: true``
and the "Background job detached" note.  zsh expands an unset ``$!`` to 0, the
wrapper wrote ``LAST 0``, and ``os.kill(0, 0)`` succeeds because pid 0 means
"this process group" -- so the liveness filter kept it.  A caller obeying the
note could signal its own process group.

The contract now is: ``background_pids`` is always a list and
``background_detached`` always a bool; a foreground call returns ``[]`` and
``false`` and carries no ``background_note``.
"""

from __future__ import annotations

import json
import os
import sys

import pytest

from tools import prism_terminal_tool as terminal

_MACOS_ONLY = pytest.mark.skipif(
    sys.platform != "darwin", reason="the Prism host sandbox uses macOS sandbox-exec"
)


def _require_sandbox():
    if not terminal.sandbox_available():
        pytest.skip("macOS sandbox profile is unavailable")


@_MACOS_ONLY
@pytest.mark.parametrize(
    ("command", "workdir"),
    [
        ("pwd", None),
        ("ls /tmp | head -1", None),
        ("git status --short", "repo"),
    ],
)
def test_foreground_commands_report_no_background_job(command, workdir):
    """The exact reported shapes: no pid 0, no detached flag, no note."""
    _require_sandbox()
    from pathlib import Path

    repo = Path(__file__).resolve().parents[2]
    result = terminal.run_sandboxed_command(
        command, "/", timeout=15, workdir=repo if workdir == "repo" else None
    )

    assert isinstance(result["background_pids"], list), result
    assert result["background_pids"] == [], result
    assert result["background_detached"] is False, result
    assert "background_note" not in result, result
    assert result["returncode"] in (0, 128), result  # 128 = not a git checkout in a fork


@_MACOS_ONLY
def test_foreground_timeout_keeps_the_same_empty_contract():
    _require_sandbox()
    result = terminal.run_sandboxed_command("sleep 5", "/", timeout=1)

    assert result["returncode"] == 124, result
    assert result["background_pids"] == [], result
    assert result["background_detached"] is False, result
    assert "background_note" not in result, result


def test_background_pids_drops_zero_and_negative_pids(tmp_path):
    """``LAST 0`` is zsh's "no job" spelling, not a pid to report or signal."""
    report = tmp_path / "jobs"
    report.write_text(
        "LAST 0\n"
        "[1]  + 0 running    nothing\n"
        f"[2]  - -{os.getpid()} running    bogus\n"
        f"[3]  + {os.getpid()} running    sleep 300\n"
        f"LAST {os.getppid()}\n",
        encoding="utf-8",
    )

    assert terminal._background_pids(report) == [os.getpid(), os.getppid()]


def test_wrapper_only_records_a_positive_last_pid(tmp_path):
    script = terminal._instrumented_command(
        "pwd", tmp_path / "cwd", tmp_path / "jobs"
    )

    assert '"$!" -gt 0' in script
    # The old form recorded "LAST 0" for every foreground call.
    assert '[[ -n "$!" ]]' not in script


def test_foreground_payload_has_empty_background_fields(monkeypatch, tmp_path):
    """The public JSON keeps the stable keys, and no detached note."""
    from gateway import session_context
    from tools.prism_workspace import clear_workspace_scope, register_workspace_scope

    root = tmp_path / "workspace"
    root.mkdir()
    token = session_context._SESSION_PLATFORM.set("prism")
    register_workspace_scope("foreground-payload", root)
    monkeypatch.setattr(terminal, "sandbox_available", lambda: True)
    monkeypatch.setattr(
        terminal,
        "run_sandboxed_command",
        lambda *_a, **_k: {
            "returncode": 0,
            "stdout": "/\n",
            "stderr": "",
            "cwd": str(root),
            "background_pids": [],
            "background_detached": False,
        },
    )
    try:
        payload = json.loads(terminal.prism_terminal_tool("pwd", task_id="foreground-payload"))
    finally:
        clear_workspace_scope("foreground-payload")
        session_context._SESSION_PLATFORM.reset(token)

    assert payload["approved"] is True
    assert payload["read_only"] is True
    assert payload["background_pids"] == []
    assert payload["background_detached"] is False
    assert "background_note" not in payload


def test_terminal_description_states_the_foreground_contract():
    description = terminal._terminal_description()

    assert "background_pids: []" in description
    assert "background_detached" in description
