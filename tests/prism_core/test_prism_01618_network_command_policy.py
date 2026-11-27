"""0.1.6.18: read-only network probes must not ask for approval.

``curl`` and ``wget`` were absent from the read-only allowlist entirely, so
``curl -o /dev/null`` (a pure read whose body is discarded) was confirmation
gated.  The classifier now understands their output flags: a request is a read
only when it cannot write a local file and cannot change remote state.
``ping``/``dig``/``host``/``nslookup`` stay read-only as before.
"""

from __future__ import annotations

import pytest

READ_ONLY = (
    # curl: body to stdout, discarded, or re-emitted by -w only.
    "curl -s https://example.org",
    "curl https://example.org",
    "curl -s -m 5 -o /dev/null -w '%{http_code}' https://example.org",
    "curl --silent --output /dev/null https://example.org",
    "curl -o - https://example.org",
    "curl -sSo /dev/null https://example.org",
    "curl -s -o/dev/null https://example.org",
    "curl -s -D /dev/null https://example.org",
    "curl -s -c /dev/null https://example.org",
    "curl -s -I https://example.org",
    "curl -s --head https://example.org",
    "/usr/bin/curl -s -o /dev/null https://example.org",
    "command curl -s -o /dev/null https://example.org",
    "env HTTPS_PROXY= curl -s -o /dev/null https://example.org",
    # wget: only a discarded/streamed body or a spider probe is a read.
    "wget -q -O /dev/null https://example.org",
    "wget -O - https://example.org",
    "wget --output-document=/dev/null https://example.org",
    "wget --output-document /dev/null https://example.org",
    "wget --spider https://example.org",
    "wget -q --spider https://example.org",
    "wget -q -o /dev/null -O /dev/null https://example.org",
    "curl -sk https://example.org",
    # DNS / reachability probes.
    "ping -c 1 example.org",
    "dig example.org",
    "dig +short example.org",
    "host example.org",
    "host -t MX example.org",
    "nslookup example.org",
    "nslookup -type=MX example.org 8.8.8.8",
    # A proven read chained with another proven read stays read-only.
    "curl -s -o /dev/null https://example.org && dig +short example.org",
)

MUTATING = (
    # curl: a local file, a server-named file, or a remote mutation.
    "curl -o out.html https://example.org",
    "curl -oout.html https://example.org",
    "curl --output out.html https://example.org",
    "curl --output=out.html https://example.org",
    "curl -O https://example.org/file",
    "curl -sSLO https://example.org/file",
    "curl --remote-name https://example.org/file",
    "curl --remote-name-all https://example.org/file",
    "curl -c cookies.txt https://example.org",
    "curl -D headers.txt https://example.org",
    "curl --dump-header headers.txt https://example.org",
    "curl --trace trace.txt https://example.org",
    "curl -T upload.bin https://example.org",
    "curl -d a=1 https://example.org",
    "curl -F file=@a.txt https://example.org",
    "curl -X POST https://example.org",
    "curl --output-dir downloads https://example.org",
    "curl -K config.txt -o /dev/null https://example.org",
    "curl --config config.txt -o /dev/null https://example.org",
    # wget: bare wget writes index.html, and every explicit output/log does.
    "wget https://example.org",
    "wget -q https://example.org",
    "wget -O out.html https://example.org",
    "wget -Oout.html https://example.org",
    "wget --output-document out.html https://example.org",
    "wget --output-document=out.html https://example.org",
    "wget -o log.txt https://example.org",
    "wget -a log.txt https://example.org",
    "wget -P downloads https://example.org",
    "wget --post-data a=1 https://example.org",
    "wget --config=wgetrc -O /dev/null https://example.org",
    "wget -e output_document=out.html -O /dev/null https://example.org",
    "wget --spider -O out.html https://example.org",
    # A shell redirection to a real file is still a write.
    "curl -s https://example.org > page.html",
    "wget -q -O - https://example.org > page.html",
    # Backgrounding outlives the call even when the client only reads.
    "curl -s -o /dev/null https://example.org &",
)


@pytest.mark.parametrize("command", READ_ONLY)
def test_network_reads_need_no_approval(command):
    from prism_core.terminal_policy import classify_terminal_command

    assert classify_terminal_command(command).value == "read_only"


@pytest.mark.parametrize("command", MUTATING)
def test_network_writes_and_remote_mutations_stay_gated(command):
    from prism_core.terminal_policy import command_requires_approval

    assert command_requires_approval(command) is True


def test_discarding_curl_body_is_read_only_but_a_file_is_not():
    from prism_core.terminal_policy import is_read_only_command

    assert is_read_only_command("curl -s -o /dev/null https://example.org")
    assert is_read_only_command("curl -s -o - https://example.org")
    assert not is_read_only_command("curl -s -o report.json https://example.org")
    assert not is_read_only_command("curl -s -O https://example.org/report.json")


def test_bare_wget_is_mutating_because_it_saves_a_file():
    from prism_core.terminal_policy import is_read_only_command

    # ``wget URL`` writes index.html (or the server-named file) in the cwd.
    assert not is_read_only_command("wget https://example.org")
    assert is_read_only_command("wget -O /dev/null https://example.org")
