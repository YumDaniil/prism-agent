"""Sandbox-denial hints in prism_terminal results (0.1.6.13).

The sandbox denies network access and cannot reach GUI applications.  Some
commands report that denial as ordinary success: curl/wget/ping/dig exit 0 with
no output (curl may print only ``000``), and osascript fails with "Connection is
invalid".  The tool must keep stdout/stderr/exit_code exactly as produced and
add an explicit ``sandbox_hint``.
"""

from __future__ import annotations

import json

import pytest


@pytest.mark.parametrize(
    ("command", "stdout"),
    [
        ("curl -s https://example.com", ""),
        ("curl -s -o /dev/null -w '%{http_code}' https://example.com", "000"),
        ("wget -q https://example.com", ""),
        ("ping -c 1 example.com", ""),
        ("dig example.com", ""),
    ],
)
def test_silent_network_success_is_reported_as_a_sandbox_denial(command, stdout):
    from tools.prism_terminal_tool import sandbox_hint_for

    hint = sandbox_hint_for(command, 0, stdout, "")

    assert hint is not None
    assert hint["code"] == "sandbox_network_blocked"
    assert hint["command"] in {"curl", "wget", "ping", "dig"}
    assert "Сеть запрещена песочницей" in hint["message"]
    # The hint names a working alternative so the model can retry.
    assert "web_request" in hint["message"] or "dns_lookup" in hint["message"]


def test_a_real_curl_answer_is_not_flagged():
    from tools.prism_terminal_tool import sandbox_hint_for

    assert sandbox_hint_for("curl -s https://example.com", 0, "200", "") is None
    assert sandbox_hint_for("curl -s https://example.com", 0, "<html></html>", "") is None


def test_a_real_network_error_is_not_relabelled():
    from tools.prism_terminal_tool import sandbox_hint_for

    # A connection failure keeps its own exit code and stderr; the hint exists
    # for the resolver shape and the silent shape only.  (0.1.7.1: curl's own
    # "Could not resolve host" *is* the sandbox shape and is covered in
    # tests/tools/test_prism_0171_curl_sandbox_hint.py.)
    assert sandbox_hint_for("curl -s https://nope.invalid", 7, "", "Failed to connect") is None


def test_a_silent_non_network_command_is_not_flagged():
    from tools.prism_terminal_tool import sandbox_hint_for

    assert sandbox_hint_for("true", 0, "", "") is None
    assert sandbox_hint_for("printf ''", 0, "", "") is None
    assert sandbox_hint_for("mkdir -p build", 0, "", "") is None


def test_command_paths_and_wrappers_still_identify_the_network_command():
    from tools.prism_terminal_tool import sandbox_hint_for

    for command in (
        "/usr/bin/curl -s https://example.com",
        "sudo -u root curl -s https://example.com",
        "env HTTPS_PROXY= curl -s https://example.com",
        "nohup wget -q https://example.com",
        "cd /tmp && curl -s https://example.com",
        "cd /tmp; dig example.com",
    ):
        hint = sandbox_hint_for(command, 0, "", "")
        assert hint is not None and hint["code"] == "sandbox_network_blocked", command


def test_an_argument_that_merely_names_a_command_is_not_flagged():
    from tools.prism_terminal_tool import sandbox_hint_for

    # ``echo`` is the command; "curl" is only text it would print.  Redirecting
    # that text away leaves no output, but nothing touched the network.
    assert sandbox_hint_for("echo curl >/dev/null", 0, "", "") is None


def test_a_redirected_version_probe_is_not_flagged():
    from tools.prism_terminal_tool import sandbox_hint_for

    assert sandbox_hint_for("curl --version >/dev/null", 0, "", "") is None
    assert sandbox_hint_for("wget --help >/dev/null", 0, "", "") is None


def test_osascript_connection_invalid_is_a_gui_sandbox_denial():
    from tools.prism_terminal_tool import sandbox_hint_for

    stderr = "0:100: execution error: Connection is invalid. (-609)"
    hint = sandbox_hint_for("osascript -e 'tell application \"Calendar\" to ...'", 1, "", stderr)

    assert hint is not None
    assert hint["code"] == "sandbox_gui_blocked"
    assert hint["command"] == "osascript"
    assert "GUI-приложения недоступны" in hint["message"]
    assert "notes" in hint["message"] and "calendar" in hint["message"]


def test_osascript_noise_on_a_successful_call_is_not_a_denial():
    from tools.prism_terminal_tool import sandbox_hint_for

    # Observed on macOS: the XPC warning is printed even when the script
    # returns its answer, so the answer must not be relabelled as blocked.
    stderr = (
        "2026-11-15 13:55:03.236 osascript[1:2] Connection Invalid error for service "
        "com.apple.hiservices-xpcservice.\n"
        "2026-11-15 13:55:03.236 osascript[1:2] Error received in message reply handler: Connection invalid"
    )
    assert sandbox_hint_for("osascript -e '...'", 0, "Calendar\n", stderr) is None
    # A silent run with the same warning is still a failure to report.
    silent = sandbox_hint_for("osascript -e '...'", 0, "", stderr)
    assert silent is not None and silent["code"] == "sandbox_gui_blocked"


def test_osascript_other_errors_and_success_are_not_flagged():
    from tools.prism_terminal_tool import sandbox_hint_for

    assert sandbox_hint_for("osascript -e 'return 1'", 0, "1\n", "") is None
    assert (
        sandbox_hint_for(
            "osascript -e 'tell application \"Calendar\" to ...'",
            1,
            "",
            'execution error: Can\'t get application "Calendar". (-1728)',
        )
        is None
    )


def test_attach_keeps_the_original_output_and_exit_code():
    from tools.prism_terminal_tool import _attach_sandbox_hint

    result = {
        "returncode": 0,
        "stdout": "",
        "stderr": "",
        "cwd": "/tmp",
        "background_pids": [],
        "background_detached": False,
    }

    _attach_sandbox_hint(result, "curl -s https://example.com")

    assert result["returncode"] == 0
    assert result["stdout"] == ""
    assert result["stderr"] == ""
    assert result["sandbox_hint"]["code"] == "sandbox_network_blocked"
    # JSON-safe: the payload is serialized by the tool.
    json.dumps(result)


def test_attach_is_additive_only():
    from tools.prism_terminal_tool import _attach_sandbox_hint

    result = {"returncode": 0, "stdout": "ok", "stderr": ""}
    assert _attach_sandbox_hint(result, "curl -s https://example.com") == {
        "returncode": 0,
        "stdout": "ok",
        "stderr": "",
    }
    assert "sandbox_hint" not in result


class _SilentProcess:
    """A fake sandbox-exec/zsh that exits 0 without writing anything."""

    def __init__(self, argv, **kwargs):
        self.argv = argv
        kwargs["stdout"].write(b"")
        kwargs["stderr"].write(b"")
        self.returncode = 0
        self.pid = 424242

    def wait(self, timeout=None):
        return 0

    def poll(self):
        return 0


def test_run_sandboxed_command_surfaces_the_hint(monkeypatch, tmp_path):
    from tools import prism_terminal_tool as terminal

    monkeypatch.setattr(terminal, "sandbox_available", lambda: True)
    monkeypatch.setattr(terminal, "_sandbox_profile", lambda *_a, **_k: "(version 1)")
    monkeypatch.setattr(terminal.subprocess, "Popen", _SilentProcess)

    result = terminal.run_sandboxed_command("curl -s https://example.com", tmp_path, timeout=5)

    assert result["returncode"] == 0
    assert result["stdout"] == ""
    assert result["stderr"] == ""
    assert result["sandbox_hint"]["code"] == "sandbox_network_blocked"


def test_run_sandboxed_command_omits_the_hint_for_a_normal_command(monkeypatch, tmp_path):
    from tools import prism_terminal_tool as terminal

    monkeypatch.setattr(terminal, "sandbox_available", lambda: True)
    monkeypatch.setattr(terminal, "_sandbox_profile", lambda *_a, **_k: "(version 1)")
    monkeypatch.setattr(terminal.subprocess, "Popen", _SilentProcess)

    result = terminal.run_sandboxed_command("true", tmp_path, timeout=5)

    assert result["returncode"] == 0
    assert "sandbox_hint" not in result
