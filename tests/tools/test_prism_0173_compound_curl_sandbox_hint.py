"""0.1.7.3: sandbox hints for curl inside compound commands.

0.1.7.1 read the HTTP code only as the leading token of the whole stdout.  A
compound command prints its earlier output first::

    $ date; curl -s -o /dev/null -w '%{http_code}\\n' https://httpbin.org/get
    Mon Nov 16 16:20:00 MSK 2026
    000
    rc=6                                                            -> no hint

The code now comes from every stdout line (a bare ``000``/``200``/``404``
line, optionally with the terminal's `` exit=<code>`` suffix), and the last
line may carry a fused trailing code.  Any real HTTP answer (200, 404, ...)
in stdout wins over resolver text, which is still searched across all of
stdout and the whole stderr.  Streams and the exit code stay untouched.
"""

from __future__ import annotations

import json
import sys

import pytest

CURL = "curl -s -o /dev/null -w '%{http_code}\\n' https://httpbin.org/get"


@pytest.mark.parametrize(
    ("command", "stdout"),
    [
        # The reported shape: date output first, then curl's write-out.
        ("date;curl " + CURL, "Mon Nov 16 16:20:00 MSK 2026\n000\n"),
        ("date; curl " + CURL, "Mon Nov 16 16:20:00 MSK 2026\n000\n"),
        # A failed earlier command must not hide the curl denial either.
        ("echo x && " + CURL, "x\n000\n"),
        ("cd /tmp && " + CURL, "000\n"),
        # Several curls in a row: every write-out is its own line.
        (CURL + "; " + CURL, "000\n000\n"),
        (CURL + " && " + CURL + " && " + CURL, "000\n000\n000\n"),
        # The write-out does not have to be the last line.
        (CURL + "; date", "000\nMon Nov 16 16:20:00 MSK 2026\n"),
        # A fused last line: an earlier command without a trailing newline.
        ("printf x; " + CURL, "x000"),
        # The terminal's appended exit suffix survives on a non-first line.
        ("echo x && " + CURL, "x\n000 exit=6\n"),
    ],
)
def test_curl_000_in_a_compound_command_is_a_hint(command, stdout):
    from tools.prism_terminal_tool import sandbox_hint_for

    hint = sandbox_hint_for(command, 6, stdout, "")

    assert hint is not None, stdout
    assert hint["code"] == "sandbox_network_blocked"
    assert hint["command"] == "curl"
    assert "000" in hint["message"]
    assert hint["alternatives"][0] == "web_request"


@pytest.mark.parametrize(
    ("stdout", "stderr"),
    [
        # The date's year must not be read as HTTP 202; the real 000 still is.
        ("Mon Nov 16 16:20:00 MSK 2026\n000\n", ""),
        # A resolver failure merged into stdout (2>&1) is still a denial.
        (
            "Mon Nov 16 16:20:00 MSK 2026\n"
            "curl: (6) Could not resolve host: httpbin.org\n",
            "",
        ),
        # The same message on stderr, with the date alone on stdout.
        (
            "Mon Nov 16 16:20:00 MSK 2026\n",
            "curl: (6) Could not resolve host: httpbin.org\n",
        ),
    ],
)
def test_compound_stdout_and_stderr_are_both_searched(stdout, stderr):
    from tools.prism_terminal_tool import sandbox_hint_for

    hint = sandbox_hint_for("date;curl " + CURL, 6, stdout, stderr)

    assert hint is not None
    assert hint["code"] == "sandbox_network_blocked"
    assert "DNS-запрос не выполнен" in hint["message"] or "000" in hint["message"]


@pytest.mark.parametrize(
    "stdout",
    [
        # A real HTTP answer before the curl that was blocked, and after it.
        "Mon Nov 16 16:20:00 MSK 2026\n200\n000\n",
        "Mon Nov 16 16:20:00 MSK 2026\n000\n200\n",
        "Mon Nov 16 16:20:00 MSK 2026\n404\n",
        "ok 200\n404\n",
        # A real answer plus resolver noise: the answer wins.
        "200\ncurl: (6) Could not resolve host: cdn.example.org\n",
    ],
)
def test_a_real_http_code_in_a_compound_command_suppresses_the_hint(stdout):
    from tools.prism_terminal_tool import sandbox_hint_for

    assert (
        sandbox_hint_for("date;curl " + CURL, 0, stdout, "Could not resolve host")
        is None
    ), stdout


def test_a_number_in_ordinary_output_is_not_an_http_status():
    from tools.prism_terminal_tool import sandbox_hint_for

    # ``2026-11-16`` ends with digits but is a date; the only real write-out
    # is 000, so the command is still reported as blocked.
    hint = sandbox_hint_for(
        "date;curl " + CURL,
        6,
        "2026-11-16\n000\n",
        "",
    )
    assert hint is not None and "000" in hint["message"]
    # A non-zero exit with a date and no HTTP code/marker is not guessed.
    assert sandbox_hint_for("date;curl " + CURL, 6, "2026-11-16\n", "") is None


def test_the_compound_hint_keeps_streams_and_exit_code():
    from tools.prism_terminal_tool import _attach_sandbox_hint

    stdout = "Mon Nov 16 16:20:00 MSK 2026\n000\n"
    result = {
        "returncode": 6,
        "stdout": stdout,
        "stderr": "",
        "cwd": "/tmp",
        "background_pids": [],
        "background_detached": False,
    }

    _attach_sandbox_hint(result, "date;curl " + CURL)

    assert result["returncode"] == 6
    assert result["stdout"] == stdout
    assert result["stderr"] == ""
    assert result["sandbox_hint"]["code"] == "sandbox_network_blocked"
    json.dumps(result)


@pytest.mark.skipif(sys.platform != "darwin", reason="the Prism host sandbox uses macOS sandbox-exec")
@pytest.mark.parametrize(
    "command",
    [
        "date; curl -s -o /dev/null -w '%{http_code}\\n' https://httpbin.org/get",
        "echo x && curl -s -o /dev/null -w '%{http_code}\\n' https://httpbin.org/get",
        "curl -s -o /dev/null -w '%{http_code}\\n' https://httpbin.org/get; "
        "curl -s -o /dev/null -w '%{http_code}\\n' https://example.org",
    ],
)
def test_live_compound_curl_produces_a_hint(command, tmp_path):
    from pathlib import Path

    from tools.prism_terminal_tool import run_sandboxed_command, sandbox_available

    if not sandbox_available() or not Path("/usr/bin/curl").is_file():
        pytest.skip("macOS sandbox-exec or curl is unavailable")

    result = run_sandboxed_command(command, tmp_path, timeout=20)

    assert result["returncode"] == 6, result
    assert result["stdout"].splitlines()[-1] == "000", result
    assert result["sandbox_hint"]["code"] == "sandbox_network_blocked", result
    assert result["sandbox_hint"]["command"] == "curl"


def test_live_compound_command_with_a_real_200_gets_no_hint(tmp_path):
    """A local server answers; the compound stdout carries the real 200."""
    import http.server
    import subprocess
    import threading

    from tools.prism_terminal_tool import sandbox_hint_for

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802 - http.server API
            body = b"ok"
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        url = f"http://127.0.0.1:{server.server_address[1]}/ok"
        command = (
            "printf 'Mon Nov 16 16:20:00 MSK 2026\\n'; "
            f"curl -s -o /dev/null -w '%{{http_code}}\\n' {url}"
        )
        completed = subprocess.run(
            ["/bin/sh", "-c", command],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        assert completed.returncode == 0, completed
        assert completed.stdout.splitlines() == ["Mon Nov 16 16:20:00 MSK 2026", "200"], completed
        assert (
            sandbox_hint_for(command, completed.returncode, completed.stdout, completed.stderr)
            is None
        ), completed
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
