"""0.1.6.7: the User-Agent follows the running build, and nohup stays quiet.

Two field bugs are pinned here:

* ``web_request`` sent ``PrismAgent/0.1.6.2`` while 0.1.6.6 was running,
  because the header version was a hard-coded literal;
* ``nohup cmd &`` in ``prism_terminal`` printed
  ``zsh:N: nice(5) failed: operation not permitted`` although the process had
  started — zsh's default BGNICE lowers background jobs, the sandbox denies
  ``setpriority``, and the refusal surfaced as a fake command error.
"""

from __future__ import annotations

import inspect
import re
import sys

import httpx
import pytest

from tools import prism_web_common as common

_UA_TEMPLATE = "PrismAgent/{version} (+https://prism.app; keyless web tools)"


# ── User-Agent carries the live application version ──────────────────────────


def test_user_agent_reports_the_running_version(monkeypatch):
    import prism_cli

    monkeypatch.setattr(prism_cli, "__version__", "0.1.6.7", raising=False)

    assert common.user_agent() == _UA_TEMPLATE.format(version="0.1.6.7")


def test_user_agent_is_recomputed_after_a_version_change(monkeypatch):
    import prism_cli

    monkeypatch.setattr(prism_cli, "__version__", "0.1.6.7", raising=False)
    first = common.user_agent()
    monkeypatch.setattr(prism_cli, "__version__", "0.1.6.8", raising=False)
    second = common.user_agent()

    assert "0.1.6.7" in first
    assert "0.1.6.8" in second
    assert first != second


def test_fetch_sends_the_live_version_as_user_agent(monkeypatch):
    import prism_cli

    monkeypatch.setattr(prism_cli, "__version__", "0.1.6.7", raising=False)
    monkeypatch.setattr(common, "ensure_safe_url", lambda url: None)
    seen: dict[str, str | None] = {}

    def handler(request):
        seen["user-agent"] = request.headers.get("user-agent")
        return httpx.Response(200, headers={"content-type": "text/plain"}, text="ok")

    def factory(**kwargs):
        kwargs.pop("follow_redirects", None)
        return httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False)

    monkeypatch.setattr(common, "build_client", factory)
    fetched = common.fetch("https://example.com/")

    assert fetched.status == 200
    assert seen["user-agent"] == _UA_TEMPLATE.format(version="0.1.6.7")


def test_user_agent_matches_the_installed_package_version():
    import prism_cli

    assert common.user_agent() == _UA_TEMPLATE.format(version=prism_cli.__version__)
    assert "unknown" not in common.user_agent()


def test_web_common_has_no_baked_in_client_version():
    source = inspect.getsource(common)

    # Only the template ``PrismAgent/{application_version()}`` may remain.
    assert not re.search(r"PrismAgent/\d", source)


# ── nohup must not report zsh's sandbox-refused nice() ───────────────────────


def test_wrapper_disables_zsh_bgnice(tmp_path):
    from tools import prism_terminal_tool as terminal

    script = terminal._instrumented_command("nohup /bin/echo hi &", tmp_path / "cwd")

    assert "unsetopt bgnice" in script
    # The caller's command is still the tail of the script, untouched.
    assert script.endswith("nohup /bin/echo hi &")


def test_bgnice_noise_filter_drops_only_that_line():
    from tools import prism_terminal_tool as terminal

    noisy = (
        "real warning\n"
        "zsh:5: nice(5) failed: operation not permitted\n"
        "real error\n"
    )

    assert terminal._strip_bgnice_noise(noisy) == "real warning\nreal error\n"
    assert terminal._strip_bgnice_noise("") == ""
    assert terminal._strip_bgnice_noise("zsh:1: command not found: nope\n") == (
        "zsh:1: command not found: nope\n"
    )


@pytest.mark.skipif(sys.platform != "darwin", reason="the Prism sandbox uses macOS sandbox-exec")
def test_nohup_background_job_starts_without_nice_warning(tmp_path):
    from tools.prism_terminal_tool import run_sandboxed_command, sandbox_available

    if not sandbox_available():
        pytest.skip("macOS sandbox-exec is unavailable")

    root = tmp_path / "workspace"
    root.mkdir()
    command = (
        "nohup /bin/bash -c 'sleep 0.2; printf finished > bg-marker.txt' "
        "> nohup.out 2> nohup.err & wait; printf started"
    )

    result = run_sandboxed_command(command, root, timeout=20)

    assert result["returncode"] == 0, result
    assert result["stdout"].strip() == "started"
    assert "nice(" not in result["stderr"]
    assert "operation not permitted" not in result["stderr"]
    assert (root / "bg-marker.txt").read_text(encoding="utf-8") == "finished"
    assert (root / "nohup.err").read_text(encoding="utf-8") == ""


@pytest.mark.skipif(sys.platform != "darwin", reason="the Prism sandbox uses macOS sandbox-exec")
def test_nested_zsh_nice_noise_does_not_reach_stderr(tmp_path):
    from tools.prism_terminal_tool import run_sandboxed_command, sandbox_available

    if not sandbox_available():
        pytest.skip("macOS sandbox-exec is unavailable")

    root = tmp_path / "workspace"
    root.mkdir()

    # A nested zsh starts with BGNICE on again; the defence-in-depth filter
    # must remove the one spurious line and keep everything else.
    result = run_sandboxed_command(
        "/bin/zsh -c 'nohup /bin/echo nested >/dev/null 2>&1 &'; printf ok",
        root,
        timeout=15,
    )

    assert result["returncode"] == 0, result
    assert result["stdout"] == "ok"
    assert "nice(" not in result["stderr"]
