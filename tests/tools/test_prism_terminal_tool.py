"""Prism terminal tests: approval comes before execution, and commands are sandboxed."""

import json
import shlex
import sys

import pytest


def test_sandbox_availability_requires_a_successful_restricted_probe(monkeypatch):
    from subprocess import CompletedProcess
    from unittest.mock import Mock
    from tools import prism_terminal_tool

    probe = Mock(return_value=CompletedProcess(["sandbox-exec"], -6, "", ""))
    monkeypatch.setattr(prism_terminal_tool.subprocess, "run", probe)

    assert prism_terminal_tool.sandbox_available() is False
    probe.assert_called_once()


def test_prism_terminal_toolset_resolves_to_its_registered_handler():
    from tools import prism_terminal_tool
    from tools.registry import discover_builtin_tools, registry
    from toolsets import resolve_toolset

    assert "tools.prism_terminal_tool" in discover_builtin_tools()
    names = resolve_toolset("prism_terminal")
    # The terminal capability carries the Python kernel too: every mode that
    # grants terminal_execute gets both tools, not a partial surface.
    assert names == ["execute_code", "prism_terminal"]
    definitions = registry.get_definitions(set(names))
    assert {definition["function"]["name"] for definition in definitions} == {"execute_code", "prism_terminal"}
    entry = registry.get_entry("prism_terminal")
    assert entry is not None
    assert entry.toolset == "prism_terminal"
    assert entry.handler.__module__ == prism_terminal_tool.__name__


@pytest.mark.skipif(sys.platform != "darwin", reason="the Prism host sandbox test uses macOS sandbox-exec")
def test_sandbox_availability_accepts_the_restricted_profile_on_macos():
    from pathlib import Path
    from tools.prism_terminal_tool import sandbox_available

    if not Path("/usr/bin/sandbox-exec").is_file():
        pytest.skip("macOS sandbox-exec is unavailable")
    assert sandbox_available(), "the exact Prism sandbox profile must launch its harmless probe"


@pytest.mark.skipif(sys.platform != "darwin", reason="the Prism host sandbox test uses macOS sandbox-exec")
def test_device_root_scope_is_supported():
    from tools.prism_terminal_tool import run_sandboxed_command

    # 0.1.5.7 made "/" the default Prism scope; the sandbox must accept it.
    result = run_sandboxed_command("/bin/pwd", "/", timeout=5)

    assert result["returncode"] == 0, result
    # 0.1.5.12: the tool reports an absolute cwd; "/" must not become ".".
    assert result["cwd"] == "/"
    assert result["stdout"].strip() == "/"


@pytest.mark.skipif(sys.platform != "darwin", reason="the Prism host sandbox test uses macOS sandbox-exec")
def test_workdir_is_reported_as_an_absolute_path(tmp_path):
    from tools.prism_terminal_tool import run_sandboxed_command

    root = tmp_path / "workspace"
    workdir = root / "src"
    workdir.mkdir(parents=True)
    result = run_sandboxed_command("/bin/pwd", root, workdir="src", timeout=5)

    assert result["returncode"] == 0, result
    assert result["cwd"] == str(workdir.resolve())
    assert result["stdout"].strip() == str(workdir.resolve())


def test_terminal_is_blocked_before_execution_when_approval_is_denied(monkeypatch, tmp_path):
    from gateway import session_context
    from tools import prism_terminal_tool
    from tools.prism_workspace import clear_workspace_scope, register_workspace_scope

    monkeypatch.setattr(prism_terminal_tool, "sandbox_available", lambda: True)
    root = tmp_path / "workspace"
    root.mkdir()
    seen = {}
    platform_token = session_context._SESSION_PLATFORM.set("prism")

    def deny(command, *, task_id, session_id=None, workdir=None, timeout=None):
        seen["command"] = command
        seen["task_id"] = task_id
        seen["session_id"] = session_id
        return "Approval denied"

    monkeypatch.setattr(prism_terminal_tool, "request_prism_terminal_approval", deny)
    monkeypatch.setattr(
        prism_terminal_tool,
        "run_sandboxed_command",
        lambda *_args, **_kwargs: pytest.fail("command executed before approval"),
    )
    register_workspace_scope("terminal-turn", root)
    try:
        result = json.loads(prism_terminal_tool.prism_terminal_tool(
            "mkdir -p should-not-run", task_id="terminal-turn"
        ))
    finally:
        clear_workspace_scope("terminal-turn")
        session_context._SESSION_PLATFORM.reset(platform_token)

    assert result["approved"] is False
    assert "Approval denied" in result["error"]
    assert seen["command"] == "mkdir -p should-not-run"
    assert seen["task_id"] == "terminal-turn"
    assert seen["session_id"] is None


def test_terminal_approval_precedes_execution_and_binds_session(monkeypatch, tmp_path):
    from gateway import session_context
    from tools import prism_terminal_tool
    from tools.prism_workspace import clear_workspace_scope, register_workspace_scope

    root = tmp_path / "workspace"
    workdir = root / "src"
    workdir.mkdir(parents=True)
    events = []
    platform_token = session_context._SESSION_PLATFORM.set("prism")
    register_workspace_scope("terminal-approved-turn", root)
    monkeypatch.setattr(prism_terminal_tool, "sandbox_available", lambda: True)

    def approve(command, *, task_id, session_id, workdir, timeout):
        events.append("approval")
        assert command == "mkdir -p built"
        assert task_id == "terminal-approved-turn"
        assert session_id == "runtime-approved-turn"
        assert workdir == root / "src"
        assert timeout == 12
        return None, False

    def run(command, workspace, *, timeout, workdir):
        events.append("run")
        assert command == "mkdir -p built"
        assert workspace == root
        assert workdir == root / "src"
        assert timeout == 12
        return {"returncode": 0, "stdout": "ok", "stderr": "", "cwd": "src"}

    monkeypatch.setattr(prism_terminal_tool, "request_prism_terminal_approval", approve)
    monkeypatch.setattr(prism_terminal_tool, "run_sandboxed_command", run)
    try:
        result = json.loads(prism_terminal_tool.prism_terminal_tool(
            "mkdir -p built", task_id="terminal-approved-turn", session_id="runtime-approved-turn",
            timeout=12, workdir="src",
        ))
    finally:
        clear_workspace_scope("terminal-approved-turn")
        session_context._SESSION_PLATFORM.reset(platform_token)

    assert result["approved"] is True
    assert result["stdout"] == "ok"
    assert events == ["approval", "run"]


def test_registered_prism_tool_dispatches_to_sandbox_after_approval(monkeypatch, tmp_path):
    import tempfile

    from gateway import session_context
    from model_tools import get_tool_definitions, handle_function_call
    from tools import prism_terminal_tool
    from tools.prism_workspace import clear_workspace_scope, register_workspace_scope
    from tools.registry import discover_builtin_tools

    task_id = "terminal-registry-smoke"
    session_id = "runtime-terminal-registry-smoke"
    root = tmp_path / "workspace"
    root.mkdir()
    sandbox_temporary = tmp_path / "terminal-tmp"
    sandbox_temporary.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(sandbox_temporary))
    approval_calls = []
    register_workspace_scope(task_id, root)
    platform_token = session_context._SESSION_PLATFORM.set("prism")

    def approve(command, **kwargs):
        approval_calls.append((command, kwargs))
        return None, False

    enabled_toolsets = ["prism_system", "prism_terminal"]
    monkeypatch.setattr(prism_terminal_tool, "request_prism_terminal_approval", approve)
    try:
        assert "tools.prism_terminal_tool" in discover_builtin_tools()
        tool_names = {
            definition["function"]["name"]
            for definition in get_tool_definitions(enabled_toolsets=enabled_toolsets, quiet_mode=True)
        }
        # Prism tools are direct: the terminal is not hidden behind tool_search.
        assert {"prism_terminal", "execute_code"} <= tool_names
        search = json.loads(handle_function_call(
            function_name="tool_search",
            function_args={"queries": ["prism_terminal"], "limit": 10},
            enabled_toolsets=enabled_toolsets,
        ))
        assert "prism_terminal" in search["tools"]
        assert search["tools"]["prism_terminal"]["direct"] is True
        raw_result = handle_function_call(
            function_name="prism_terminal",
            function_args={"command": "printf PrismTerminalOK > result.txt && /bin/cat result.txt"},
            task_id=task_id,
            session_id=session_id,
            enabled_toolsets=enabled_toolsets,
        )
    finally:
        clear_workspace_scope(task_id)
        session_context._SESSION_PLATFORM.reset(platform_token)

    assert isinstance(raw_result, str)
    result = json.loads(raw_result)
    assert result["approved"] is True
    assert result["returncode"] == 0
    assert result["stdout"] == "PrismTerminalOK"
    assert (root / "result.txt").read_text(encoding="utf-8") == "PrismTerminalOK"
    assert len(approval_calls) == 1
    command, approval_kwargs = approval_calls[0]
    assert command == "printf PrismTerminalOK > result.txt && /bin/cat result.txt"
    assert approval_kwargs["task_id"] == task_id
    assert approval_kwargs["session_id"] == session_id
    assert approval_kwargs["workdir"] == root


def test_terminal_rejects_background_and_pty_modes(tmp_path):
    from tools.prism_terminal_tool import prism_terminal_tool

    background = json.loads(prism_terminal_tool("true", task_id="x", background=True))
    pty = json.loads(prism_terminal_tool("true", task_id="x", pty=True))

    assert background["approved"] is False
    assert pty["approved"] is False


@pytest.mark.skipif(sys.platform != "darwin", reason="the Prism host sandbox test uses macOS sandbox-exec")
def test_sandbox_allows_workspace_builds_but_denies_writes_outside(tmp_path):
    from tools.prism_terminal_tool import run_sandboxed_command, sandbox_available

    if not sandbox_available():
        pytest.skip("macOS sandbox-exec is unavailable")
    root = tmp_path / "workspace"
    root.mkdir()
    outside = tmp_path / "outside.txt"
    outside_read = tmp_path / "outside-read.txt"
    outside_read.write_text("prism-outside-read-marker", encoding="utf-8")
    outside_directory = tmp_path / "outside-directory"
    outside_directory.mkdir()
    (root / "outside-read-link.txt").symlink_to(outside_read)
    (root / "outside-write-link").symlink_to(outside_directory, target_is_directory=True)

    inside = run_sandboxed_command("printf ok > inside.txt && /bin/cat inside.txt", root, timeout=10)
    denied = run_sandboxed_command(f"printf escaped > '{outside}'", root, timeout=10)
    read_denied = run_sandboxed_command(
        f"/bin/cat {shlex.quote(str(outside_read))}", root, timeout=10
    )
    symlink_read_denied = run_sandboxed_command("/bin/cat outside-read-link.txt", root, timeout=10)
    symlink_write_denied = run_sandboxed_command(
        "printf escaped > outside-write-link/escaped.txt", root, timeout=10
    )

    assert inside["returncode"] == 0
    assert inside["stdout"].strip() == "ok"
    assert (root / "inside.txt").read_text() == "ok"
    assert denied["returncode"] != 0
    assert not outside.exists()
    assert read_denied["returncode"] != 0
    assert "prism-outside-read-marker" not in read_denied["stdout"]
    assert symlink_read_denied["returncode"] != 0
    assert "prism-outside-read-marker" not in symlink_read_denied["stdout"]
    assert symlink_write_denied["returncode"] != 0
    assert not (outside_directory / "escaped.txt").exists()


@pytest.mark.skipif(sys.platform != "darwin", reason="the Prism host sandbox test uses macOS sandbox-exec")
def test_sandbox_denies_loopback_network_access(tmp_path):
    import socket
    from pathlib import Path
    from tools.prism_terminal_tool import run_sandboxed_command, sandbox_available

    if not Path("/usr/bin/sandbox-exec").is_file() or not Path("/usr/bin/curl").is_file():
        pytest.skip("macOS sandbox-exec or curl is unavailable")
    if not sandbox_available():
        pytest.skip("macOS sandbox profile is unavailable")

    listener = socket.socket()
    try:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(0.5)
        port = listener.getsockname()[1]
        root = tmp_path / "workspace"
        root.mkdir()
        result = run_sandboxed_command(
            f"/usr/bin/curl --silent --show-error --max-time 1 http://127.0.0.1:{port}/",
            root,
            timeout=5,
        )
        with pytest.raises(socket.timeout):
            listener.accept()
        assert result["returncode"] != 0
    finally:
        listener.close()


def test_terminal_requires_a_registered_filesystem_root_even_when_approval_is_stubbed(monkeypatch):
    from gateway import session_context
    from tools import prism_terminal_tool
    from tools.prism_workspace import clear_workspace_scope

    token = session_context._SESSION_PLATFORM.set("prism")
    monkeypatch.setattr(prism_terminal_tool, "request_prism_terminal_approval", lambda *_args, **_kwargs: None)
    clear_workspace_scope("no-root-turn")
    try:
        result = json.loads(prism_terminal_tool.prism_terminal_tool("pwd", task_id="no-root-turn"))
    finally:
        session_context._SESSION_PLATFORM.reset(token)

    assert result["approved"] is False
    assert "filesystem root" in result["error"].lower()


def test_setuid_process_tools_get_a_narrow_no_sandbox_exemption():
    from pathlib import Path
    from tools.prism_terminal_tool import _sandbox_profile

    profile = _sandbox_profile(Path("/tmp"), Path("/tmp"))
    assert '(allow process-exec (literal "/bin/ps") (with no-sandbox))' in profile
    assert '(allow process-exec (literal "/usr/bin/top") (with no-sandbox))' in profile
    # The exemption is path-exact: it must not become a blanket no-sandbox exec.
    assert "(allow process-exec (with no-sandbox))" not in profile
    assert "(allow process-info-pidinfo)" in profile


@pytest.mark.skipif(sys.platform != "darwin", reason="the Prism host sandbox test uses macOS sandbox-exec")
def test_ps_reads_the_process_list_inside_the_sandbox():
    from pathlib import Path
    from tools.prism_terminal_tool import run_sandboxed_command, sandbox_available

    if not Path("/usr/bin/sandbox-exec").is_file() or not sandbox_available():
        pytest.skip("macOS sandbox profile is unavailable")

    result = run_sandboxed_command("ps -p $$ -o pid,comm", "/", timeout=5)

    assert result["returncode"] == 0, result
    assert "PID" in result["stdout"]
    assert "operation not permitted" not in result["stderr"].lower()


@pytest.mark.skipif(sys.platform != "darwin", reason="the Prism host sandbox test uses macOS sandbox-exec")
def test_pgrep_can_read_the_process_list_inside_the_sandbox():
    from pathlib import Path
    from tools.prism_terminal_tool import run_sandboxed_command, sandbox_available

    if not Path("/usr/bin/sandbox-exec").is_file() or not Path("/usr/bin/pgrep").is_file():
        pytest.skip("macOS sandbox-exec or pgrep is unavailable")
    if not sandbox_available():
        pytest.skip("macOS sandbox profile is unavailable")

    result = run_sandboxed_command("pgrep -f .", "/", timeout=10)

    assert result["returncode"] == 0, result
    assert result["stdout"].strip(), result
    assert "operation not permitted" not in result["stderr"].lower()


def test_execute_code_prism_description_states_home_cwd_and_workdir():
    from gateway import session_context
    from tools.code_execution_tool import build_execute_code_schema

    token = session_context._SESSION_PLATFORM.set("prism")
    try:
        description = build_execute_code_schema(mode="project")["description"]
    finally:
        session_context._SESSION_PLATFORM.reset(token)

    assert "home folder" in description
    assert "os.getcwd() == Path.home()" in description
    assert "Downloads/report.csv" in description
    assert "workdir" in description
    assert "filesystem root — '/' by default" not in description
