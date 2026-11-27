"""0.1.6.18: sandbox network hints cover real client failure shapes.

The sandbox denies network access, but the clients report it differently:
curl prints ``000`` from ``-w`` (and may exit 0 or 6), ping/dig/host/nslookup
return resolver/socket errors, and wget returns an empty body.  Each shape must
add ``sandbox_hint`` with ``code``, ``message`` and ``alternatives`` while
leaving stdout, stderr and the exit code untouched.
"""

from __future__ import annotations

import json
import sys

import pytest


@pytest.mark.parametrize(
    ("command", "returncode", "stdout", "stderr", "expected_command"),
    [
        # curl's write-out prints 000 when no HTTP response ever arrived.
        ("curl -s -o /dev/null -w '%{http_code}' https://example.org", 0, "000", "", "curl"),
        ("curl -s -o /dev/null -w '%{http_code}' https://example.org", 6, "000", "", "curl"),
        # macOS ping reports a denied resolver this way (exit 68).
        (
            "ping -c 1 example.org",
            68,
            "",
            "ping: cannot resolve example.org: Unknown host\n",
            "ping",
        ),
        (
            "ping -c 1 example.org",
            2,
            "",
            "ping: Unknown host example.org\n",
            "ping",
        ),
        # BIND tools fail while binding the sandboxed socket.
        (
            "dig example.org",
            10,
            "",
            "dig: isc_socket_bind: unexpected error\n",
            "dig",
        ),
        (
            "host example.org",
            1,
            "",
            "host: isc_socket_bind: unexpected error\n",
            "host",
        ),
        (
            "nslookup example.org",
            1,
            "",
            "nslookup: Host not found\n",
            "nslookup",
        ),
        (
            "nslookup example.org",
            10,
            "",
            "nslookup: isc_socket_bind: unexpected error\n",
            "nslookup",
        ),
        # An explicitly empty wget response, with or without its own error.
        ("wget -q -O /dev/null https://example.org", 0, "", "", "wget"),
        (
            "wget -q -O /dev/null https://example.org",
            4,
            "",
            "wget: unable to resolve host address 'example.org'\n",
            "wget",
        ),
    ],
)
def test_network_denial_shapes_produce_a_hint(
    command, returncode, stdout, stderr, expected_command
):
    from tools.prism_terminal_tool import sandbox_hint_for

    hint = sandbox_hint_for(command, returncode, stdout, stderr)

    assert hint is not None
    assert hint["code"] == "sandbox_network_blocked"
    assert hint["command"] == expected_command
    assert "Сеть запрещена песочницей" in hint["message"]
    assert isinstance(hint["alternatives"], list) and hint["alternatives"]
    if expected_command in {"ping", "dig", "host", "nslookup"}:
        assert hint["alternatives"] == ["dns_lookup"]
    else:
        assert "web_request" in hint["alternatives"]


def test_curl_000_is_a_hint_even_when_the_exit_code_is_nonzero():
    from tools.prism_terminal_tool import sandbox_hint_for

    hint = sandbox_hint_for(
        "curl -s -m 5 -o /dev/null -w '%{http_code}' https://example.org",
        6,
        "000\n",
        "",
    )

    assert hint is not None and hint["code"] == "sandbox_network_blocked"
    assert "000" in hint["message"]


def test_total_silence_is_a_denial_even_with_a_nonzero_exit_code():
    from tools.prism_terminal_tool import sandbox_hint_for

    # ``curl -s`` suppresses its own error text, so a denied request can exit
    # non-zero with both streams empty.  That is still the sandbox shape.
    for command in ("curl -s https://example.org", "ping -c 1 example.org", "dig example.org"):
        hint = sandbox_hint_for(command, 6, "", "")
        assert hint is not None and hint["code"] == "sandbox_network_blocked", command


def test_a_real_http_answer_is_not_flagged():
    from tools.prism_terminal_tool import sandbox_hint_for

    assert sandbox_hint_for("curl -s https://example.org", 0, "200", "") is None
    assert sandbox_hint_for("curl -s https://example.org", 0, "<html></html>", "") is None
    assert sandbox_hint_for("wget -q -O - https://example.org", 0, "<html></html>", "") is None
    assert sandbox_hint_for("dig +short example.org", 0, "93.184.216.34\n", "") is None
    assert sandbox_hint_for("host example.org", 0, "example.org has address 93.184.216.34\n", "") is None


def test_a_curl_resolver_error_is_the_sandbox_shape():
    from tools.prism_terminal_tool import sandbox_hint_for

    # 0.1.7.1: inside the sandbox every resolver answer is denied, so curl's
    # own "(6) Could not resolve host" is the denial, not an ordinary DNS typo.
    # The exit code and stderr stay untouched; only the hint is added.
    hint = sandbox_hint_for("curl -s https://nope.invalid", 6, "", "Could not resolve host")
    assert hint is not None and hint["code"] == "sandbox_network_blocked"
    # A connection failure with no resolver text is not relabelled.
    assert sandbox_hint_for("curl -s https://nope.invalid", 7, "", "Failed to connect") is None


def test_an_answer_plus_a_resolver_warning_is_not_a_denial():
    from tools.prism_terminal_tool import sandbox_hint_for

    # Some resolvers print a warning but still answer; the answer wins.
    assert (
        sandbox_hint_for(
            "dig example.org",
            0,
            "example.org. 60 IN A 93.184.216.34\n",
            ";; warning: query response not matched\n",
        )
        is None
    )


def test_a_silent_non_network_command_is_not_flagged():
    from tools.prism_terminal_tool import sandbox_hint_for

    assert sandbox_hint_for("true", 0, "", "") is None
    assert sandbox_hint_for("printf ''", 0, "", "") is None
    assert sandbox_hint_for("mkdir -p build", 0, "", "") is None


def test_version_and_help_probes_are_not_network_attempts():
    from tools.prism_terminal_tool import sandbox_hint_for

    assert sandbox_hint_for("curl --version >/dev/null", 0, "", "") is None
    assert sandbox_hint_for("wget --help >/dev/null", 0, "", "") is None
    assert sandbox_hint_for("dig -v", 0, "", "") is None


def test_attach_keeps_output_and_exit_code_and_adds_alternatives():
    from tools.prism_terminal_tool import _attach_sandbox_hint

    result = {
        "returncode": 68,
        "stdout": "",
        "stderr": "ping: cannot resolve example.org: Unknown host\n",
        "cwd": "/tmp",
        "background_pids": [],
        "background_detached": False,
    }

    _attach_sandbox_hint(result, "ping -c 1 example.org")

    assert result["returncode"] == 68
    assert result["stdout"] == ""
    assert result["stderr"] == "ping: cannot resolve example.org: Unknown host\n"
    assert result["sandbox_hint"]["code"] == "sandbox_network_blocked"
    assert result["sandbox_hint"]["alternatives"] == ["dns_lookup"]
    json.dumps(result)


def test_the_sandbox_profile_allows_libressl_config_reads():
    from pathlib import Path

    from tools.prism_terminal_tool import _sandbox_profile

    profile = _sandbox_profile(Path("/tmp"), Path("/tmp"))
    # curl reads its CA bundle/openssl.cnf before opening a socket; denying it
    # produced "Auto configuration failed" instead of the 000 network shape.
    assert '(allow file-read* (subpath "/private/etc/ssl"))' in profile


@pytest.mark.skipif(sys.platform != "darwin", reason="the Prism host sandbox uses macOS sandbox-exec")
def test_live_curl_reports_000_and_a_hint(tmp_path):
    from pathlib import Path

    from tools.prism_terminal_tool import run_sandboxed_command, sandbox_available

    if not sandbox_available() or not Path("/usr/bin/curl").is_file():
        pytest.skip("macOS sandbox-exec or curl is unavailable")

    result = run_sandboxed_command(
        "curl -s -m 5 -o /dev/null -w '%{http_code}' https://example.org",
        tmp_path,
        timeout=10,
    )

    assert result["stdout"].strip() == "000", result
    assert result["sandbox_hint"]["code"] == "sandbox_network_blocked", result
    assert result["sandbox_hint"]["alternatives"][0] == "web_request"


@pytest.mark.skipif(sys.platform != "darwin", reason="the Prism host sandbox uses macOS sandbox-exec")
def test_live_ping_cannot_resolve_and_reports_a_hint(tmp_path):
    from tools.prism_terminal_tool import run_sandboxed_command, sandbox_available

    if not sandbox_available():
        pytest.skip("macOS sandbox profile is unavailable")

    result = run_sandboxed_command("ping -c 1 -t 3 example.org", tmp_path, timeout=10)

    assert "cannot resolve" in result["stderr"].lower() or "unknown host" in result["stderr"].lower(), result
    assert result["sandbox_hint"]["code"] == "sandbox_network_blocked", result
    assert result["sandbox_hint"]["alternatives"] == ["dns_lookup"]
