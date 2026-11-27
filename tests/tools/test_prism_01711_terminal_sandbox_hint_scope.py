"""0.1.7.11: sandbox hint scope and multi-command network evidence.

Two defects on one command line:

* ``sandbox_warning`` ("the file may be empty or corrupt") was attached to
  *every* hint, including ``sandbox_network_blocked``.  A network command
  never wrote a file, so the warning sent the caller looking for a corrupt
  artifact that could not exist.  The warning now belongs to
  ``sandbox_write_blocked`` only.
* ``hint.command`` named only the first network client, so ``curl ...; host
  ...`` reported curl and silently dropped the blocked host.  Every client
  whose own output shows the denial is now named; a client with a real answer
  stays out.
"""

from __future__ import annotations

import json


def test_every_blocked_client_is_named_in_a_compound_command():
    from tools.prism_terminal_tool import sandbox_hint_for

    command = (
        "curl -s https://example.org; host example.org; "
        "dig example.org; ping -c 1 example.org"
    )

    hint = sandbox_hint_for(
        command,
        6,
        "",
        "host: no servers could be reached\n",
    )

    assert hint is not None
    assert hint["code"] == "sandbox_network_blocked"
    assert hint["commands"] == ["curl", "host", "dig", "ping"]
    assert hint["command"] == "curl, host, dig, ping"
    for name in ("curl", "host", "dig", "ping"):
        assert name in hint["message"]
    # Both families of working alternatives survive the merge.
    assert "web_request" in hint["alternatives"]
    assert "dns_lookup" in hint["alternatives"]


def test_bind_denials_name_curl_host_and_dig():
    """The live shape: BIND tools report `bind: Operation not permitted`."""
    from tools.prism_terminal_tool import sandbox_hint_for

    stderr = (
        "/AppleInternal/.../socket.c:5580: bind: Operation not permitted\n"
        "host: isc_socket_bind: unexpected error\n"
        "/AppleInternal/.../socket.c:5580: bind: Operation not permitted\n"
        "dig: isc_socket_bind: unexpected error\n"
    )
    hint = sandbox_hint_for(
        "curl -s --max-time 2 https://example.org; host example.org; dig example.org",
        10,
        "",
        stderr,
    )

    assert hint is not None and hint["code"] == "sandbox_network_blocked"
    assert hint["commands"] == ["curl", "host", "dig"]
    assert hint["command"] == "curl, host, dig"


def test_a_client_with_a_real_answer_is_not_named():
    from tools.prism_terminal_tool import sandbox_hint_for

    # curl got HTTP 200; ping is the only one that failed.  The hint must not
    # blame curl just because it appears first on the line.
    hint = sandbox_hint_for(
        "curl -s -o /dev/null -w '%{http_code}' https://example.org; ping -c 1 example.org",
        0,
        "200\n",
        "ping: cannot resolve example.org: Unknown host\n",
    )

    assert hint is not None and hint["code"] == "sandbox_network_blocked"
    assert hint["commands"] == ["ping"]
    assert hint["command"] == "ping"


def test_repeated_clients_are_deduplicated():
    from tools.prism_terminal_tool import sandbox_hint_for

    hint = sandbox_hint_for(
        "curl -s https://a.example; curl -s https://b.example", 6, "000\n000\n", ""
    )

    assert hint is not None
    assert hint["commands"] == ["curl"]
    assert hint["command"] == "curl"


def test_network_hint_has_no_write_warning():
    from tools.prism_terminal_tool import _attach_sandbox_hint

    attached = _attach_sandbox_hint(
        {"returncode": 0, "stdout": "000", "stderr": ""},
        "curl -s https://example.org",
    )

    assert attached["sandbox_hint"]["code"] == "sandbox_network_blocked"
    assert "sandbox_warning" not in attached
    # stdout/stderr/exit code stay exactly as the shell produced them.
    assert attached["returncode"] == 0
    assert attached["stdout"] == "000"
    assert attached["stderr"] == ""


def test_write_hint_keeps_the_warning():
    from tools.prism_terminal_tool import _attach_sandbox_hint

    stderr = "sandbox_extension_issue_file failed for /usr/bin: 1 (Operation not permitted)\n"
    attached = _attach_sandbox_hint(
        {"returncode": 0, "stdout": "", "stderr": stderr},
        "say -o voice.aiff hello",
    )

    assert attached["sandbox_hint"]["code"] == "sandbox_write_blocked"
    assert "код 0" in attached["sandbox_warning"]
    assert "не подтверждает успех" in attached["sandbox_warning"]


def test_gui_hint_has_no_write_warning():
    from tools.prism_terminal_tool import _attach_sandbox_hint

    attached = _attach_sandbox_hint(
        {
            "returncode": 1,
            "stdout": "",
            "stderr": "execution error: Connection is invalid. (-609)",
        },
        "osascript -e 'tell application \"Calendar\" to get name'",
    )

    assert attached["sandbox_hint"]["code"] == "sandbox_gui_blocked"
    assert "sandbox_warning" not in attached


def test_multi_command_hint_is_json_safe():
    from tools.prism_terminal_tool import sandbox_hint_for

    hint = sandbox_hint_for(
        "curl -s https://example.org; host example.org",
        6,
        "",
        "host: no servers could be reached\n",
    )

    assert hint is not None
    json.dumps(hint)
