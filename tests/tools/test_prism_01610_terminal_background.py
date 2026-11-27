"""0.1.6.10: a background '&' command returns at once and reports its pid.

Field report: ``sleep 300 & echo pid=$!`` in ``prism_terminal`` hung until the
30 s timeout (rc 124).  The shell exited immediately, but the background child
inherited the shell's stdout pipe and ``communicate()`` kept reading until that
child closed it.  The runner now captures output in regular scratch files and
waits only for the shell, so the call returns as soon as the shell does.
"""

from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import sys
import time

import pytest

from tools import prism_terminal_tool as terminal

_MACOS_ONLY = pytest.mark.skipif(
    sys.platform != "darwin", reason="the Prism host sandbox uses macOS sandbox-exec"
)


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _stop(pid: int) -> None:
    try:
        os.kill(pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


def _wait_gone(pid: int, timeout: float = 3.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not _alive(pid):
            return True
        time.sleep(0.05)
    return not _alive(pid)


def _require_sandbox():
    if not terminal.sandbox_available():
        pytest.skip("macOS sandbox profile is unavailable")


@_MACOS_ONLY
@pytest.mark.live_system_guard_bypass  # cleanup really signals the detached job
def test_background_command_returns_immediately_with_pid():
    """The exact reported command: must finish fast, rc=0, and leave a live job."""
    _require_sandbox()
    pid = None
    started = time.monotonic()
    try:
        result = terminal.run_sandboxed_command(
            "sleep 300 & echo pid=$!", "/", timeout=30
        )
        elapsed = time.monotonic() - started

        match = re.search(r"pid=(\d+)", result["stdout"])
        if match:
            pid = int(match.group(1))
        assert elapsed < 5, f"background command blocked for {elapsed:.1f}s: {result}"
        assert result["returncode"] == 0, result
        assert match, result["stdout"]
        assert pid in result.get("background_pids", []), result
        assert result["background_detached"] is True
        assert "disown" in result["background_note"]
        assert _alive(pid), "the background job must still be running"

        command = subprocess.run(
            ["/bin/ps", "-p", str(pid), "-o", "command="],
            capture_output=True,
            text=True,
            timeout=5,
        ).stdout.strip()
        assert command.startswith("sleep 300"), command
    finally:
        if pid is not None:
            _stop(pid)
            assert _wait_gone(pid), f"failed to clean up background pid {pid}"


@_MACOS_ONLY
@pytest.mark.live_system_guard_bypass  # cleanup really signals the detached job
def test_redirected_disowned_background_command_returns_immediately():
    """The documented manual form: explicit redirect + disown also returns at once."""
    _require_sandbox()
    pid = None
    started = time.monotonic()
    try:
        result = terminal.run_sandboxed_command(
            "sleep 300 >/dev/null 2>&1 & disown; echo pid=$!", "/", timeout=5
        )
        elapsed = time.monotonic() - started

        match = re.search(r"pid=(\d+)", result["stdout"])
        if match:
            pid = int(match.group(1))
        assert elapsed < 5, f"redirected background command blocked for {elapsed:.1f}s"
        assert result["returncode"] == 0, result
        assert match, result["stdout"]
        assert pid in result.get("background_pids", []), result
        assert result["background_detached"] is True
        assert _alive(pid)
    finally:
        if pid is not None:
            _stop(pid)
            assert _wait_gone(pid)


@_MACOS_ONLY
def test_foreground_timeout_is_still_bounded_and_returns_124():
    _require_sandbox()
    started = time.monotonic()
    result = terminal.run_sandboxed_command("sleep 30", "/", timeout=1)
    elapsed = time.monotonic() - started

    assert result["returncode"] == 124, result
    assert elapsed < 10, f"timeout took {elapsed:.1f}s"
    assert "Timed out after 1s" in result["stderr"], result


@_MACOS_ONLY
def test_output_after_a_background_job_still_arrives_before_return():
    _require_sandbox()
    result = terminal.run_sandboxed_command(
        "printf ready; (sleep 0.2; printf late >/dev/null) & echo ' pid='$!",
        "/",
        timeout=5,
    )
    assert result["returncode"] == 0, result
    assert result["stdout"].startswith("ready pid="), result


def test_background_pids_parses_zsh_job_lines_and_drops_dead_pids(tmp_path):
    dead = subprocess.Popen(["/usr/bin/true"])
    dead.wait()
    report = tmp_path / "jobs"
    report.write_text(
        f"[1]  + {os.getpid()} running    sleep 300\n"
        f"[2]  - {dead.pid} done    true\n"
        "[3]  + done    true\n"
        f"LAST {os.getppid()}\n",
        encoding="utf-8",
    )

    pids = terminal._background_pids(report)

    assert pids == [os.getpid(), os.getppid()]
    assert dead.pid not in pids


def test_wrapper_records_the_job_table_at_exit(tmp_path):
    script = terminal._instrumented_command(
        "sleep 300 & echo pid=$!", tmp_path / "cwd", tmp_path / "jobs"
    )

    assert "__prism_jobs_report" in script
    assert "jobs -p" in script
    assert script.endswith("sleep 300 & echo pid=$!")


def test_terminal_description_documents_both_background_ways():
    description = terminal._terminal_description()

    assert "background_pids" in description
    assert "scratch files" in description
    assert "disown" in description


def test_terminal_result_surfaces_background_fields(monkeypatch, tmp_path):
    """The public JSON payload must carry the pid and the detached note."""
    from gateway import session_context
    from tools.prism_workspace import clear_workspace_scope, register_workspace_scope

    root = tmp_path / "workspace"
    root.mkdir()
    token = session_context._SESSION_PLATFORM.set("prism")
    register_workspace_scope("background-payload", root)
    monkeypatch.setattr(terminal, "sandbox_available", lambda: True)
    monkeypatch.setattr(
        terminal, "request_prism_terminal_approval", lambda *_a, **_k: (None, False)
    )
    monkeypatch.setattr(
        terminal,
        "run_sandboxed_command",
        lambda *_a, **_k: {
            "returncode": 0,
            "stdout": "pid=4242",
            "stderr": "",
            "cwd": str(root),
            "background_pids": [4242],
            "background_detached": True,
            "background_note": terminal._BACKGROUND_NOTE,
        },
    )
    try:
        payload = json.loads(
            terminal.prism_terminal_tool("sleep 300 & echo pid=$!", task_id="background-payload")
        )
    finally:
        clear_workspace_scope("background-payload")
        session_context._SESSION_PLATFORM.reset(token)

    assert payload["approved"] is True
    assert payload["background_pids"] == [4242]
    assert payload["background_detached"] is True
    assert "disown" in payload["background_note"]
