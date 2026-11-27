"""0.1.6.11: read-only diagnostics stay card-free.

``ping``/``dig``/``nslookup``/``host`` were already allowlisted but untested;
``scutil --dns``, a plain ``get`` through ``osascript`` and one-shot
``top -l 1`` were classified mutating, so a routine DNS or load check asked
the owner for approval.  Every entry below must stay read-only, while the
same binaries keep their genuinely mutating forms gated.
"""

from __future__ import annotations

import json

import pytest

READ_ONLY = (
    # DNS / reachability probes: they only read the network and the resolver.
    "ping -c 1 1.1.1.1",
    "ping -c 3 -W 1000 example.com",
    "/sbin/ping -c1 localhost",
    "dig example.com",
    "dig +short example.com",
    "dig @8.8.8.8 example.com MX",
    "nslookup example.com",
    "nslookup -type=MX example.com 8.8.8.8",
    "host example.com",
    "host -t MX example.com",
    "host -W 2 example.com",
    # SystemConfiguration queries.
    "scutil --dns",
    "scutil --proxy",
    "scutil --get HostName",
    "scutil -q DNS",
    # AppleScript that only asks for a value.
    "osascript -e 'tell application \"Finder\" to get name of startup disk'",
    "osascript -e 'tell application \"System Events\" to get name of every process'",
    "osascript -e 'get volume settings'",
    "osascript -l AppleScript -e 'get name of startup disk'",
    # One-shot process sampling; without -l top is interactive and unbounded.
    "top -l 1",
    "top -l1",
    "top -l 1 -n 5",
    "top -l 2 -o cpu -stats pid,cpu",
    # A chain of proven reads stays a read.
    "ping -c 1 example.com && dig +short example.com",
    "scutil --dns | head -5",
)

MUTATING = (
    # scutil can write preferences, renew an interface, or run an editor.
    "scutil",
    "scutil --set HostName other",
    "scutil --set=HostName other",
    "scutil --renew en0",
    "scutil --prefs",
    "scutil --nc start VPN",
    # AppleScript mutations, opaque script files, stdin and JXA.
    "osascript -e 'set volume output volume 0'",
    "osascript -e 'delete every item of folder \"x\"'",
    "osascript -e 'do shell script \"rm -rf /tmp/x\"'",
    "osascript -e 'tell application \"Finder\" to open location \"https://example.com\"'",
    "osascript -e 'get name of startup disk' -e 'set x to 1'",
    "osascript script.scpt",
    "osascript -",
    "osascript -i",
    "osascript -l JavaScript -e 'Application(\"Finder\").name()'",
    # top without a bounded sample count.
    "top",
    "top -l 0",
    "top -l -1",
    "top -l",
    "top -l abc",
    "top -o cpu",
)


@pytest.mark.parametrize("command", READ_ONLY)
def test_read_only_diagnostics_need_no_approval(command):
    from prism_core.terminal_policy import classify_terminal_command

    assert classify_terminal_command(command).value == "read_only"


@pytest.mark.parametrize("command", MUTATING)
def test_mutating_forms_of_the_same_tools_are_gated(command):
    from prism_core.terminal_policy import command_requires_approval

    assert command_requires_approval(command) is True


def test_top_without_log_mode_is_interactive():
    from prism_core.terminal_policy import _top_read_only

    assert _top_read_only(["-l", "1"]) is True
    assert _top_read_only(["-l1", "-n", "3"]) is True
    assert _top_read_only([]) is False
    assert _top_read_only(["-n", "5"]) is False


def test_osascript_get_is_read_only_but_any_mutating_statement_is_not():
    from prism_core.terminal_policy import _osascript_read_only

    assert _osascript_read_only(["-e", 'tell application "Finder" to get name of startup disk'])
    assert not _osascript_read_only(["-e", 'set name of startup disk to "x"'])
    assert not _osascript_read_only(["-e", 'get name of startup disk', "-e", "delete it"])


def test_terminal_tool_marks_a_diagnostic_as_read_only(monkeypatch, tmp_path):
    """The wiring, not just the classifier: no card, read_only true in the answer."""
    from gateway import session_context
    from tools import prism_terminal_tool
    from tools.prism_workspace import clear_workspace_scope, register_workspace_scope

    root = tmp_path / "scope"
    root.mkdir()
    token = session_context._SESSION_PLATFORM.set("prism")
    register_workspace_scope("dns-read-only", root)
    monkeypatch.setattr(prism_terminal_tool, "sandbox_available", lambda: True)
    monkeypatch.setattr(
        prism_terminal_tool,
        "request_prism_terminal_approval",
        lambda *_a, **_k: pytest.fail("read-only diagnostic asked for approval"),
    )
    monkeypatch.setattr(
        prism_terminal_tool,
        "run_sandboxed_command",
        lambda *_a, **_k: {
            "returncode": 0, "stdout": ";; ->>HEADER<<- opcode: QUERY\n", "stderr": "",
            "cwd": str(root), "background_pids": [], "background_detached": False,
        },
    )
    try:
        payload = json.loads(
            prism_terminal_tool.prism_terminal_tool("dig +short example.com", task_id="dns-read-only")
        )
    finally:
        clear_workspace_scope("dns-read-only")
        session_context._SESSION_PLATFORM.reset(token)

    assert payload["approved"] is True
    assert payload["read_only"] is True
    assert payload["approval"] == "read_only"
