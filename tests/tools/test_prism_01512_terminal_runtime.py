"""0.1.5.12 terminal runtime: real HOME, embedded Python first, absolute cwd.

The sandbox tests execute the real ``sandbox-exec`` profile on macOS; they are
skipped elsewhere because Prism's terminal is a macOS-only capability.
"""

from __future__ import annotations

import json
import os
import pwd
import sys
from pathlib import Path

import pytest


def _sandbox_ready() -> bool:
    from tools.prism_terminal_tool import sandbox_available

    return (
        sys.platform == "darwin"
        and Path("/usr/bin/sandbox-exec").is_file()
        and sandbox_available()
    )


requires_sandbox = pytest.mark.skipif(
    not _sandbox_ready(), reason="the macOS terminal sandbox is unavailable"
)


def _real_home() -> Path:
    return Path(pwd.getpwuid(os.getuid()).pw_dir)


# ── 1. HOME / TMPDIR / PATH ─────────────────────────────────────────────────


def test_clean_environment_uses_the_real_home_and_keeps_scratch_isolated(tmp_path):
    from tools.prism_terminal_tool import _clean_environment

    workspace = tmp_path / "workspace"
    temporary = tmp_path / "scratch"
    workspace.mkdir()
    temporary.mkdir()

    environment = _clean_environment(workspace, temporary)

    assert environment["HOME"] == str(_real_home())
    assert environment["HOME"] != str(temporary)
    assert environment["TMPDIR"] == str(temporary)
    assert environment["PATH"].split(os.pathsep)[0] == str(Path(sys.executable).parent)


@requires_sandbox
def test_sandbox_reports_real_home_and_working_tilde(tmp_path):
    from tools.prism_terminal_tool import run_sandboxed_command

    root = tmp_path / "workspace"
    root.mkdir()
    home = _real_home()

    result = run_sandboxed_command(
        'printf "HOME=%s\\n" "$HOME"; '
        'printf "TMPDIR=%s\\n" "$TMPDIR"; '
        'printf "TILDE=%s\\n" "$(cd ~ && pwd)"; '
        'printf "TMPDIR_EXISTS=%s\\n" "$([ -d "$TMPDIR" ] && echo yes || echo no)"',
        root,
        timeout=10,
    )

    assert result["returncode"] == 0, result
    values = dict(line.split("=", 1) for line in result["stdout"].splitlines() if "=" in line)
    assert values["HOME"] == str(home)
    assert values["TILDE"] == str(home)
    assert values["TMPDIR"] != str(home)
    assert "prism-terminal-" in values["TMPDIR"]
    assert values["TMPDIR_EXISTS"] == "yes"


@requires_sandbox
def test_first_path_entry_is_the_interpreter_that_runs_prism(tmp_path):
    from tools.prism_terminal_tool import run_sandboxed_command

    root = tmp_path / "workspace"
    root.mkdir()
    interpreter = Path(sys.executable).parent / f"python{sys.version_info.major}"
    if not interpreter.exists():
        pytest.skip("this interpreter has no python3-named launcher")

    result = run_sandboxed_command(
        'printf "WHICH=%s\\n" "$(command -v python3)"; '
        'printf "VERSION=%s\\n" "$(python3 -c \'import sys; print(".".join(map(str, sys.version_info[:2])))\')"; '
        'printf "FIRST=%s\\n" "${PATH%%:*}"',
        root,
        timeout=15,
    )

    assert result["returncode"] == 0, result
    values = dict(line.split("=", 1) for line in result["stdout"].splitlines() if "=" in line)
    assert values["FIRST"] == str(Path(sys.executable).parent)
    assert Path(values["WHICH"]).resolve() == interpreter.resolve()
    assert values["VERSION"] == f"{sys.version_info.major}.{sys.version_info.minor}"


@requires_sandbox
def test_cwd_is_absolute_for_the_device_root_and_a_nested_workdir(tmp_path):
    from tools.prism_terminal_tool import run_sandboxed_command

    device = run_sandboxed_command("/bin/pwd", "/", timeout=5)
    assert device["returncode"] == 0, device
    assert device["cwd"] == "/"

    root = tmp_path / "workspace"
    nested = root / "src"
    nested.mkdir(parents=True)
    nested_result = run_sandboxed_command("/bin/pwd", root, workdir="src", timeout=5)
    assert nested_result["returncode"] == 0, nested_result
    assert nested_result["cwd"] == str(nested.resolve())


@requires_sandbox
def test_project_root_may_read_home_but_not_write_it(tmp_path):
    from tools.prism_terminal_tool import run_sandboxed_command

    root = tmp_path / "workspace"
    root.mkdir()
    home = _real_home()
    probe = home / "prism-01512-home-write-probe.txt"
    try:
        read = run_sandboxed_command('ls ~ >/dev/null && echo readable', root, timeout=10)
        write = run_sandboxed_command(f"printf nope > {probe}", root, timeout=10)
        assert read["returncode"] == 0, read
        assert "readable" in read["stdout"]
        assert write["returncode"] != 0, write
        assert not probe.exists()
    finally:
        probe.unlink(missing_ok=True)


@requires_sandbox
def test_device_root_keeps_the_whole_disk_writable(tmp_path):
    """Requirement 5: root "/" intentionally grants device-wide writes."""
    from tools.prism_terminal_tool import run_sandboxed_command

    target = Path("/private/tmp/prism-01512-device-write-probe.txt")
    try:
        result = run_sandboxed_command(f"printf device > {target}", "/", timeout=10)
        assert result["returncode"] == 0, result
        assert target.read_text(encoding="utf-8") == "device"
    finally:
        target.unlink(missing_ok=True)


# ── 2. Confirmation result: auto-approved is explicit ───────────────────────


def test_auto_approved_command_reports_the_flag(monkeypatch, tmp_path):
    from gateway import session_context
    from tools import prism_terminal_tool
    from tools.prism_auto_approve import (
        auto_approval_journal,
        reset_auto_approval_state,
        set_auto_approve_all_actions,
    )
    from tools.prism_workspace import clear_workspace_scope, register_workspace_scope

    root = tmp_path / "workspace"
    root.mkdir()
    register_workspace_scope("terminal-auto-01512", root)
    platform_token = session_context._SESSION_PLATFORM.set("prism")
    monkeypatch.setenv("PRISM_HOME", str(tmp_path / "runtime"))
    monkeypatch.setattr(prism_terminal_tool, "sandbox_available", lambda: True)
    monkeypatch.setattr(
        prism_terminal_tool,
        "run_sandboxed_command",
        lambda command, workspace, *, timeout, workdir: {
            "returncode": 0, "stdout": "created", "stderr": "", "cwd": str(root),
        },
    )
    reset_auto_approval_state()
    set_auto_approve_all_actions(True, source="test")
    try:
        result = json.loads(prism_terminal_tool.prism_terminal_tool(
            "mkdir -p built", task_id="terminal-auto-01512"
        ))
        journal = auto_approval_journal()
    finally:
        reset_auto_approval_state()
        clear_workspace_scope("terminal-auto-01512")
        session_context._SESSION_PLATFORM.reset(platform_token)

    assert result["approved"] is True
    assert result["read_only"] is False
    assert result["auto_approved"] is True
    assert journal[-1]["tool_name"] == "prism_terminal"


def test_read_only_runs_skip_the_card_and_manual_runs_keep_user_approval(monkeypatch, tmp_path):
    from gateway import session_context
    from tools import prism_terminal_tool
    from tools.prism_workspace import clear_workspace_scope, register_workspace_scope

    root = tmp_path / "workspace"
    root.mkdir()
    register_workspace_scope("terminal-manual-01512", root)
    platform_token = session_context._SESSION_PLATFORM.set("prism")
    monkeypatch.setattr(prism_terminal_tool, "sandbox_available", lambda: True)
    monkeypatch.setattr(
        prism_terminal_tool,
        "run_sandboxed_command",
        lambda command, workspace, *, timeout, workdir: {
            "returncode": 0, "stdout": "ok", "stderr": "", "cwd": str(root),
        },
    )
    monkeypatch.setattr(
        prism_terminal_tool, "request_prism_terminal_approval",
        lambda *_args, **_kwargs: (None, False),
    )
    try:
        read_only = json.loads(prism_terminal_tool.prism_terminal_tool(
            "ls", task_id="terminal-manual-01512"
        ))
        manual = json.loads(prism_terminal_tool.prism_terminal_tool(
            "mkdir -p built", task_id="terminal-manual-01512"
        ))
    finally:
        clear_workspace_scope("terminal-manual-01512")
        session_context._SESSION_PLATFORM.reset(platform_token)

    assert read_only["read_only"] is True
    # No card was required: the audit says so instead of implying consent.
    assert read_only["auto_approved"] is True
    assert read_only["approval"] == "read_only"
    assert manual["read_only"] is False
    assert manual["auto_approved"] is False
    assert manual["approval"] == "user_once"


# ── 3. Chains with cd and > must ask first ──────────────────────────────────


def test_cd_chain_is_not_read_only_and_asks_before_running(monkeypatch, tmp_path):
    from gateway import session_context
    from tools import prism_terminal_tool
    from tools.prism_workspace import clear_workspace_scope, register_workspace_scope

    root = tmp_path / "workspace"
    root.mkdir()
    register_workspace_scope("terminal-cd-01512", root)
    platform_token = session_context._SESSION_PLATFORM.set("prism")
    seen: list[str] = []
    monkeypatch.setattr(prism_terminal_tool, "sandbox_available", lambda: True)

    def deny(command, **_kwargs):
        seen.append(command)
        return "Пользователь запретил действие", False

    monkeypatch.setattr(prism_terminal_tool, "request_prism_terminal_approval", deny)
    monkeypatch.setattr(
        prism_terminal_tool,
        "run_sandboxed_command",
        lambda *_args, **_kwargs: pytest.fail("cd chain ran without approval"),
    )
    try:
        result = json.loads(prism_terminal_tool.prism_terminal_tool(
            "cd /tmp && ls && cat /etc/hosts", task_id="terminal-cd-01512"
        ))
    finally:
        clear_workspace_scope("terminal-cd-01512")
        session_context._SESSION_PLATFORM.reset(platform_token)

    assert seen == ["cd /tmp && ls && cat /etc/hosts"]
    assert result["approved"] is False
    assert result["error"] == "Пользователь запретил действие"


def test_write_redirection_chain_asks_before_running(monkeypatch, tmp_path):
    from gateway import session_context
    from tools import prism_terminal_tool
    from tools.prism_workspace import clear_workspace_scope, register_workspace_scope

    root = tmp_path / "workspace"
    root.mkdir()
    register_workspace_scope("terminal-redirect-01512", root)
    platform_token = session_context._SESSION_PLATFORM.set("prism")
    seen: list[str] = []
    monkeypatch.setattr(prism_terminal_tool, "sandbox_available", lambda: True)

    def deny(command, **_kwargs):
        seen.append(command)
        return "Пользователь запретил действие", False

    monkeypatch.setattr(prism_terminal_tool, "request_prism_terminal_approval", deny)
    monkeypatch.setattr(
        prism_terminal_tool,
        "run_sandboxed_command",
        lambda *_args, **_kwargs: pytest.fail("redirecting command ran without approval"),
    )
    try:
        result = json.loads(prism_terminal_tool.prism_terminal_tool(
            "printf note > note.txt && cat note.txt", task_id="terminal-redirect-01512"
        ))
    finally:
        clear_workspace_scope("terminal-redirect-01512")
        session_context._SESSION_PLATFORM.reset(platform_token)

    assert seen == ["printf note > note.txt && cat note.txt"]
    assert result["approved"] is False
    assert not (root / "note.txt").exists()


def test_confirmation_card_reports_an_absolute_workdir(monkeypatch, tmp_path):
    from tools import prism_terminal_tool
    from tools.prism_workspace import clear_workspace_scope, register_workspace_scope

    root = tmp_path / "workspace"
    workdir = root / "src"
    workdir.mkdir(parents=True)
    register_workspace_scope("terminal-card-01512", root)
    captured: dict = {}

    def outcome(tool_name, arguments, **_kwargs):
        captured.update(tool_name=tool_name, arguments=arguments)
        return None, False

    monkeypatch.setattr(prism_terminal_tool, "request_prism_action_approval_outcome", outcome)
    try:
        blocked, auto = prism_terminal_tool.request_prism_terminal_approval(
            "mkdir -p built", task_id="terminal-card-01512", session_id=None,
            workdir=workdir, timeout=12,
        )
    finally:
        clear_workspace_scope("terminal-card-01512")

    assert (blocked, auto) == (None, False)
    assert captured["tool_name"] == "prism_terminal"
    assert captured["arguments"]["workdir"] == str(workdir.resolve())
