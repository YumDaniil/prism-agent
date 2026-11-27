"""0.1.7.5: a refused write that still exits 0 is reported as a sandbox denial.

Observed inside the Prism sandbox::

    $ say -o voice.aiff "hello"
    rc=0
    stderr: sandbox_extension_issue_file failed for /usr/bin: 1 (Operation not permitted)
    voice.aiff: present but corrupt

The exit code and a missing hint both claimed success.  A write-producing
command whose stderr carries macOS's failed sandbox extension — or a plain
``Operation not permitted`` — must answer ``sandbox_hint`` with code
``sandbox_write_blocked`` and a top-level ``sandbox_warning``, even at rc=0.
stdout, stderr and returncode stay exactly as the shell produced them.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

SAY_STDERR = (
    "sandbox_extension_issue_file failed for /usr/bin: 1 (Operation not permitted)\n"
)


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


def test_say_output_denial_is_a_write_hint_at_zero_exit():
    from tools.prism_terminal_tool import sandbox_hint_for

    hint = sandbox_hint_for("say -o voice.aiff hello", 0, "", SAY_STDERR)

    assert hint is not None
    assert hint["code"] == "sandbox_write_blocked"
    assert hint["detail"] == (
        "sandbox_extension_issue_file failed for /usr/bin: 1 (Operation not permitted)"
    )
    # The message must warn that the artifact, not the exit code, is the truth.
    assert "повреждённым" in hint["message"]
    assert "код возврата может остаться 0" in hint["message"]
    assert set(hint) >= {"code", "message", "detail"}


def test_attach_reports_warning_and_keeps_streams_unchanged():
    from tools.prism_terminal_tool import _attach_sandbox_hint

    result = {
        "returncode": 0,
        "stdout": "",
        "stderr": SAY_STDERR,
        "cwd": "/tmp",
    }

    attached = _attach_sandbox_hint(result, "say -o voice.aiff hello")

    # The diagnosis is additive: nothing the shell reported is rewritten.
    assert attached["returncode"] == 0
    assert attached["stdout"] == ""
    assert attached["stderr"] == SAY_STDERR
    assert attached["cwd"] == "/tmp"
    assert attached["sandbox_hint"]["code"] == "sandbox_write_blocked"
    assert "код 0" in attached["sandbox_warning"]
    assert "не подтверждает успех" in attached["sandbox_warning"]


@pytest.mark.parametrize(
    "command",
    [
        "say -o voice.aiff hello",
        "cp notes.txt /usr/bin/notes.txt",
        "tee /usr/bin/log.txt",
        "python3 build.py > out.json",
        "dd if=/dev/zero of=/usr/bin/blob bs=1 count=1",
        "curl -s https://example.com -o page.html",
    ],
)
def test_a_denied_write_from_a_file_producer_is_flagged(command):
    from tools.prism_terminal_tool import sandbox_hint_for

    hint = sandbox_hint_for(
        command, 0, "", "touch: /usr/bin/x: Operation not permitted\n"
    )

    assert hint is not None, command
    assert hint["code"] == "sandbox_write_blocked"
    assert "Operation not permitted" in hint["detail"]


def test_a_bare_eperm_from_a_read_only_command_stays_unflagged():
    from tools.prism_terminal_tool import sandbox_hint_for

    # Ordinary filesystem permissions, not the sandbox: chmod is not a writer,
    # and redirecting stderr to /dev/null is not a file write either.
    assert (
        sandbox_hint_for(
            "chmod 644 /usr/bin/tool",
            1,
            "",
            "chmod: Unable to change file mode on '/usr/bin/tool': Operation not permitted\n",
        )
        is None
    )
    assert (
        sandbox_hint_for(
            "grep pattern notes.txt 2>/dev/null",
            1,
            "",
            "grep: notes.txt: Operation not permitted\n",
        )
        is None
    )


def test_say_without_an_output_file_is_not_a_write_denial():
    from tools.prism_terminal_tool import sandbox_hint_for

    # ``say hello`` speaks to the audio device; that refusal is not a file write.
    assert (
        sandbox_hint_for(
            "say hello", 1, "", "say: audio device unavailable: Operation not permitted\n"
        )
        is None
    )


def test_a_short_o_is_an_output_flag_only_for_commands_that_mean_it():
    from tools.prism_terminal_tool import sandbox_hint_for

    # ``grep -o`` prints only the matching part of a line; it writes no file.
    # A denied read must not be reported as a blocked write.
    assert (
        sandbox_hint_for(
            "grep -o 'name' /etc/master.passwd",
            1,
            "",
            "grep: /etc/master.passwd: Operation not permitted\n",
        )
        is None
    )
    # ``sort -o`` does write its output file, so the same EPERM is a write.
    hint = sandbox_hint_for(
        "sort -o out.txt in.txt", 1, "", "sort: out.txt: Operation not permitted\n"
    )
    assert hint is not None and hint["code"] == "sandbox_write_blocked"


def test_a_network_client_eperm_stays_a_network_hint():
    from tools.prism_terminal_tool import sandbox_hint_for

    # ``curl -o``/``wget`` also name an output file, but these errors are the
    # sandbox refusing the connection.  The network hint names the real cause
    # and offers web_request; a write hint would send the caller after a file
    # that was never the problem.
    wget = sandbox_hint_for(
        "wget -q https://example.com",
        4,
        "",
        "wget: can't connect to remote host: Operation not permitted\n",
    )
    assert wget is not None and wget["code"] == "sandbox_network_blocked"

    curl = sandbox_hint_for(
        "curl -s -o page.html https://example.com",
        7,
        "",
        "curl: (7) Failed to connect to example.com port 443: Operation not permitted\n",
    )
    assert curl is not None and curl["code"] == "sandbox_network_blocked"
    assert curl["command"] == "curl"

    # A refused output file is still a write denial, not a network one.
    write = sandbox_hint_for(
        "curl -s -o page.html https://example.com",
        0,
        "",
        "curl: (23) Failed to open the file page.html: Operation not permitted\n",
    )
    assert write is not None and write["code"] == "sandbox_write_blocked"


def test_a_successful_write_is_not_flagged():
    from tools.prism_terminal_tool import sandbox_hint_for

    assert sandbox_hint_for("say -o voice.aiff hello", 0, "", "") is None
    assert (
        sandbox_hint_for(
            "cp a.txt b.txt", 0, "", "cp: a.txt: No such file or directory\n"
        )
        is None
    )


def test_network_and_gui_hints_carry_no_write_warning():
    from tools.prism_terminal_tool import _attach_sandbox_hint, sandbox_hint_for

    network = sandbox_hint_for("curl -s https://example.com", 0, "000", "")
    assert network is not None and network["code"] == "sandbox_network_blocked"
    assert (
        sandbox_hint_for(
            "osascript -e 'tell application \"Calendar\" to get name'",
            1,
            "",
            "execution error: Connection is invalid. (-609)",
        )["code"]
        == "sandbox_gui_blocked"
    )

    # 0.1.7.11: sandbox_warning is a *write* signal.  A blocked network or GUI
    # call produced no file at all, so claiming a corrupt artifact would point
    # the caller at a problem the command never had.
    attached = _attach_sandbox_hint(
        {"returncode": 0, "stdout": "000", "stderr": ""}, "curl -s https://example.com"
    )
    assert attached["sandbox_hint"]["code"] == "sandbox_network_blocked"
    assert "sandbox_warning" not in attached

    gui = _attach_sandbox_hint(
        {"returncode": 1, "stdout": "", "stderr": "execution error: Connection is invalid. (-609)"},
        "osascript -e 'tell application \"Calendar\" to get name'",
    )
    assert gui["sandbox_hint"]["code"] == "sandbox_gui_blocked"
    assert "sandbox_warning" not in gui


@requires_sandbox
def test_live_sandbox_reports_a_denied_write_that_exits_zero(tmp_path):
    """A real denied write after a successful command: rc=0, refusal on stderr."""
    from tools.prism_terminal_tool import run_sandboxed_command

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    target = Path.home() / f".prism-write-probe-{tmp_path.name}"

    result = run_sandboxed_command(f"touch {target}; echo done", workspace, timeout=20)

    try:
        assert result["returncode"] == 0
        assert result["stdout"].strip() == "done"
        assert result["stderr"].strip(), (
            "the sandbox must refuse a write outside the scope"
        )
        assert "operation not permitted" in result["stderr"].casefold()
        assert result["sandbox_hint"]["code"] == "sandbox_write_blocked"
        assert "не подтверждает успех" in result["sandbox_warning"]
        assert not target.exists()
    finally:
        target.unlink(missing_ok=True)
