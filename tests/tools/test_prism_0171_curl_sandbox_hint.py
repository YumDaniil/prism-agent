"""0.1.7.1: curl's own resolver text and a suffixed ``000`` still produce the hint.

The 0.1.6.18 report showed two misses inside the Prism sandbox::

    $ curl --max-time 5 https://httpbin.org/get
    rc=6  stderr "curl: (6) Could not resolve host: httpbin.org"   -> no hint
    $ curl -s -o /dev/null -w '%{http_code}' https://httpbin.org/get
    stdout "000 exit=6"                                             -> no hint

The first was a marker mismatch: the list said ``cannot resolve`` while curl
says ``Could not resolve host`` (different verb and case).  The second was an
exact ``body == "000"`` comparison: the caller appends `` exit=<code>`` to the
write-out.  Markers are now compared casefolded with whitespace collapsed, and
the HTTP code is read as the leading token of stdout.  A real HTTP answer
(200/404) must stay unflagged, and the reported streams are never rewritten.
"""

from __future__ import annotations

import json
import shutil
import sys

import pytest


@pytest.mark.parametrize(
    "stderr",
    [
        # The exact 0.1.6.18 text, and the case variants a client may print.
        "curl: (6) Could not resolve host: httpbin.org\n",
        "curl: (6) could not resolve host: httpbin.org\n",
        "curl: (6) COULD NOT RESOLVE HOST: HTTPBIN.ORG\n",
        # A wrapped message must still match after whitespace collapsing.
        "curl: (6) Could not resolve\nhost: httpbin.org\n",
        # Resolver wording from other libc builds.
        "curl: (6) Temporary failure in name resolution\n",
        "curl: (6) Name or service not known\n",
        "curl: (6) Could not resolve proxy: default.mitmproxy.hub.ace-research.openai.org\n",
    ],
)
def test_curl_resolver_text_is_a_sandbox_denial(stderr):
    from tools.prism_terminal_tool import sandbox_hint_for

    hint = sandbox_hint_for(
        "curl --max-time 5 https://httpbin.org/get", 6, "", stderr
    )

    assert hint is not None, stderr
    assert hint["code"] == "sandbox_network_blocked"
    assert hint["command"] == "curl"
    assert "DNS-запрос не выполнен" in hint["message"]
    assert hint["message"].count("could not resolve host") <= 1
    assert "web_request" in hint["alternatives"]


@pytest.mark.parametrize(
    "stdout",
    [
        "000",
        "000 exit=6",
        "000\nexit=6",
        "000  exit=6\n",
        "000exit=6",
        " 000 exit=6 \n",
    ],
)
def test_curl_000_is_read_before_an_appended_exit_suffix(stdout):
    from tools.prism_terminal_tool import sandbox_hint_for

    hint = sandbox_hint_for(
        "curl -s -o /dev/null -w '%{http_code}' https://httpbin.org/get",
        6,
        stdout,
        "",
    )

    assert hint is not None, stdout
    assert hint["code"] == "sandbox_network_blocked"
    assert "000" in hint["message"]


@pytest.mark.parametrize(
    ("command", "returncode", "stdout"),
    [
        ("curl -s https://example.org", 0, "200"),
        ("curl -s https://example.org", 0, "404"),
        ("curl -s -o /dev/null -w '%{http_code}' https://example.org", 0, "200"),
        ("curl -s -o /dev/null -w '%{http_code}' https://example.org", 0, "404"),
        # An exit-code suffix must not turn a real answer into a denial.
        ("curl -s -o /dev/null -w '%{http_code}' https://example.org", 0, "404 exit=6"),
        ("curl -s https://example.org", 0, "<html>not found</html>"),
    ],
)
def test_a_real_http_answer_is_not_flagged(command, returncode, stdout):
    from tools.prism_terminal_tool import sandbox_hint_for

    assert sandbox_hint_for(command, returncode, stdout, "") is None


def test_a_real_http_answer_wins_over_resolver_noise():
    from tools.prism_terminal_tool import sandbox_hint_for

    # The server did answer, so the request was not blocked; a stray resolver
    # warning in stderr must not relabel a 404.
    assert (
        sandbox_hint_for(
            "curl -s https://example.org/missing",
            0,
            "404",
            "curl: (6) Could not resolve host: cdn.example.org\n",
        )
        is None
    )


def test_a_non_dns_curl_failure_is_not_relabelled():
    from tools.prism_terminal_tool import sandbox_hint_for

    assert (
        sandbox_hint_for(
            "curl -s https://nope.invalid", 7, "", "curl: (7) Failed to connect to nope.invalid port 443"
        )
        is None
    )


def test_the_hint_keeps_the_reported_streams_and_exit_code():
    from tools.prism_terminal_tool import _attach_sandbox_hint

    result = {
        "returncode": 6,
        "stdout": "000 exit=6",
        "stderr": "curl: (6) Could not resolve host: httpbin.org\n",
        "cwd": "/tmp",
        "background_pids": [],
        "background_detached": False,
    }

    _attach_sandbox_hint(result, "curl --max-time 5 https://httpbin.org/get")

    assert result["returncode"] == 6
    assert result["stdout"] == "000 exit=6"
    assert result["stderr"] == "curl: (6) Could not resolve host: httpbin.org\n"
    assert result["sandbox_hint"]["code"] == "sandbox_network_blocked"
    json.dumps(result)


def test_the_reported_commands_reach_execution_without_a_card():
    """Both 0.1.6.18 commands are proven reads, so no approval card gates them."""
    from prism_core.terminal_policy import is_read_only_command

    assert is_read_only_command("curl --max-time 5 https://httpbin.org/get")
    assert is_read_only_command(
        "curl -s -o /dev/null -w '%{http_code}' https://httpbin.org/get"
    )


@pytest.mark.skipif(sys.platform != "darwin", reason="the Prism host sandbox uses macOS sandbox-exec")
def test_live_curl_resolver_failure_produces_a_hint(tmp_path):
    from pathlib import Path

    from tools.prism_terminal_tool import run_sandboxed_command, sandbox_available

    if not sandbox_available() or not Path("/usr/bin/curl").is_file():
        pytest.skip("macOS sandbox-exec or curl is unavailable")

    result = run_sandboxed_command(
        "curl --max-time 5 https://httpbin.org/get",
        tmp_path,
        timeout=15,
    )

    assert result["returncode"] == 6, result
    assert "could not resolve host" in result["stderr"].casefold(), result
    assert result["sandbox_hint"]["code"] == "sandbox_network_blocked", result
    assert result["sandbox_hint"]["command"] == "curl"


@pytest.mark.skipif(sys.platform != "darwin", reason="the Prism host sandbox uses macOS sandbox-exec")
def test_live_curl_write_out_000_produces_a_hint(tmp_path):
    from pathlib import Path

    from tools.prism_terminal_tool import run_sandboxed_command, sandbox_available

    if not sandbox_available() or not Path("/usr/bin/curl").is_file():
        pytest.skip("macOS sandbox-exec or curl is unavailable")

    result = run_sandboxed_command(
        "curl -s -o /dev/null -w '%{http_code}' https://httpbin.org/get",
        tmp_path,
        timeout=15,
    )

    assert result["stdout"].strip() == "000", result
    assert result["sandbox_hint"]["code"] == "sandbox_network_blocked", result


def test_real_curl_200_and_404_output_gets_no_hint(tmp_path):
    """Real curl streams (local server, outside the sandbox) stay unflagged."""
    import http.server
    import subprocess
    import threading

    from tools.prism_terminal_tool import sandbox_hint_for

    curl = shutil.which("curl")
    if curl is None:
        pytest.skip("curl is unavailable")

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802 - http.server API
            code = 200 if self.path == "/ok" else 404
            body = b"ok" if code == 200 else b"missing"
            self.send_response(code)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{server.server_address[1]}"
        for path, expected in (("/ok", "200"), ("/missing", "404")):
            completed = subprocess.run(
                [curl, "-s", "-o", "/dev/null", "-w", "%{http_code}", f"{base}{path}"],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            assert completed.returncode == 0, completed
            assert completed.stdout == expected, completed
            assert (
                sandbox_hint_for(
                    f"curl -s -o /dev/null -w '%{{http_code}}' {base}{path}",
                    completed.returncode,
                    completed.stdout,
                    completed.stderr,
                )
                is None
            ), completed
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
