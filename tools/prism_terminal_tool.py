"""A foreground-only macOS shell runner bounded by the Prism filesystem root."""

from __future__ import annotations

import json
import os
import pwd
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from prism_core.terminal_policy import is_read_only_command

from tools.prism_action_approval import (
    APPROVAL_SOURCE_AUTO,
    APPROVAL_SOURCE_DENIED,
    APPROVAL_SOURCE_READ_ONLY,
    APPROVAL_SOURCE_USER,
    request_prism_action_approval_outcome,
)
from tools.prism_auto_approve import (
    auto_approve_irreversible_actions_enabled,
    is_destructive_command,
)
from tools.prism_workspace import resolve_workspace_path, workspace_scope_root
from tools.registry import registry


def sandbox_available() -> bool:
    """Return true only when the exact restricted profile can launch a harmless process."""
    if sys.platform != "darwin" or not Path("/usr/bin/sandbox-exec").is_file():
        return False
    try:
        with tempfile.TemporaryDirectory(prefix="prism-sandbox-probe-") as probe_dir:
            base = Path(probe_dir).resolve()
            workspace = base / "workspace"
            temporary = base / "temporary"
            workspace.mkdir()
            temporary.mkdir()
            completed = subprocess.run(
                ["/usr/bin/sandbox-exec", "-p", _sandbox_profile(workspace, temporary), "/usr/bin/true"],
                cwd=str(workspace),
                env=_clean_environment(workspace, temporary),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=3,
                check=False,
            )
            return completed.returncode == 0
    except (OSError, subprocess.SubprocessError, ValueError):
        return False


def _sbpl_quote(value: str) -> str:
    if any(char in value for char in "\x00\n\r"):
        raise ValueError("sandbox paths may not contain NUL or line breaks")
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _user_home() -> Path:
    """The account's real home directory, not the replaced ``HOME``.

    Core gets ``HOME`` from the app, but a terminal that wants ``~`` to mean
    the user's files must resolve the account record itself: the scratch
    directory used for ``TMPDIR`` is deleted after every call.
    """
    try:
        return Path(pwd.getpwuid(os.getuid()).pw_dir)
    except (KeyError, OSError):
        return Path.home()


def _python_bin_directory() -> Path:
    """Directory of the interpreter that runs Core (``PrismRuntime/Python/bin``)."""
    return Path(sys.executable).parent


def _python_runtime_roots() -> list[Path]:
    """Interpreter prefixes whose ``lib/pythonX.Y`` must stay readable.

    ``base_prefix`` is the bundled ``PrismRuntime/Python`` in the app and the
    real Python install behind a dev virtualenv; ``parents[1]`` of the resolved
    executable covers an interpreter launched by absolute path.
    """
    roots: list[Path] = []
    for raw in (getattr(sys, "base_prefix", ""), getattr(sys, "prefix", "")):
        if raw:
            roots.append(Path(raw))
    try:
        resolved = Path(sys.executable).resolve()
        if len(resolved.parents) > 1:
            roots.append(resolved.parents[1])
    except OSError:
        pass
    return list(dict.fromkeys(roots))


def _uv_binary_directory() -> Path | None:
    """Directory that holds ``uv``, if this host has one at all."""
    found = shutil.which("uv")
    if found:
        return Path(found).resolve().parent
    home = _user_home()
    for candidate in (
        Path("/opt/homebrew/bin"), Path("/usr/local/bin"),
        home / ".local" / "bin", home / ".cargo" / "bin",
    ):
        if (candidate / "uv").is_file():
            return candidate
    return None


def _sandbox_profile(workspace: Path, temporary: Path, home: Path | None = None) -> str:
    home = home or _user_home()
    workspace_literal = _sbpl_quote(str(workspace))
    temporary_literal = _sbpl_quote(str(temporary))
    readable_system_paths = [
        "/System", "/usr", "/bin", "/sbin", "/Library/Developer/CommandLineTools",
        "/Applications/Xcode.app", "/opt/homebrew", "/usr/local",
        # curl's LibreSSL backend reads its CA bundle and openssl.cnf before it
        # opens a socket.  Without this path the sandbox turned a network denial
        # into an opaque "Auto configuration failed" with no HTTP code at all.
        "/private/etc/ssl",
    ]
    # The embedded interpreter and its ``lib/python3.11`` live under the app's
    # PrismRuntime prefix, which is outside every system path above.
    for python_root in _python_runtime_roots():
        if python_root.is_dir():
            readable_system_paths.append(str(python_root))
    uv_directory = _uv_binary_directory()
    if uv_directory is not None:
        readable_system_paths.append(str(uv_directory))
    rules = [
        "(version 1)",
        "(deny default)",
        # macOS refuses to exec setuid binaries inside a sandbox at all.  ps and
        # top are setuid root, so they get a narrow, path-exact no-sandbox exec
        # exemption (the same mechanism Apple's own profiles use for system
        # helpers).  Both are read-only process viewers; no shell or arbitrary
        # binary gains this exemption.
        '(allow process-exec (literal "/bin/ps") (with no-sandbox))',
        '(allow process-exec (literal "/usr/bin/top") (with no-sandbox))',
        "(allow process-exec)",
        "(allow process-fork)",
        "(allow sysctl-read)",
        # Read-only process metadata. Together with the sysmond lookup below this
        # lets pgrep inspect the process list; no write/setcontrol operation is
        # granted, so a process cannot be changed or signalled through it.
        "(allow process-info-pidinfo)",
        # pgrep/libproc resolves process names through sysmond. Scope the lookup
        # to that one global service instead of opening all Mach services.
        '(allow mach-lookup (global-name "com.apple.sysmond"))',
        "(allow signal (target self))",
        "(deny network*)",
    ]
    rules.extend(
        f"(allow file-read* (subpath {_sbpl_quote(path)}))"
        for path in dict.fromkeys(readable_system_paths)
    )
    rules.extend([
        # The harmless probe enumerates the filesystem root. Permit that single
        # directory entry only; descendant reads remain explicitly allowlisted.
        "(allow file-read-data (literal \"/\"))",
        # ``~``/``$HOME`` must work for reads; home writes stay denied unless
        # the workspace itself is home or the whole disk.
        f"(allow file-read* (subpath {_sbpl_quote(str(home))}))",
        f"(allow file-read* (subpath {workspace_literal}))",
        f"(allow file-write* (subpath {workspace_literal}))",
        f"(allow file-read* (subpath {temporary_literal}))",
        f"(allow file-write* (subpath {temporary_literal}))",
        "(allow file-read* (literal \"/dev/null\"))",
        "(allow file-read* (literal \"/dev/urandom\"))",
        "(allow file-write* (literal \"/dev/null\"))",
    ])
    # NOTE (0.1.5.12): with the supported default root ``/`` the two rules above
    # grant read and write to the whole disk.  That is the device-wide scope the
    # owner asked for; this sandbox still blocks network access and runs the
    # command in a bounded environment.  A project root narrows writes to that
    # project plus the per-call scratch directory.
    return "\n".join(rules)


def _clean_environment(workspace: Path, temporary: Path, home: Path | None = None) -> dict[str, str]:
    home = home or _user_home()
    allowed_path_parts = [str(_python_bin_directory())]
    uv_directory = _uv_binary_directory()
    if uv_directory is not None:
        allowed_path_parts.append(str(uv_directory))
    workspace_venv = workspace / ".venv" / "bin"
    if workspace_venv.is_dir():
        allowed_path_parts.append(str(workspace_venv))
    allowed_path_parts.extend(
        ["/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin", "/usr/sbin", "/sbin"]
    )
    return {
        # The embedded Python comes first so ``python3`` is Prism's 3.11, not
        # the Xcode 3.9 shim in /usr/bin.
        "PATH": os.pathsep.join(dict.fromkeys(allowed_path_parts)),
        "HOME": str(home),
        # Scratch stays private and disappears with the call; only HOME is real.
        "TMPDIR": str(temporary),
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "TERM": "dumb",
        "CI": "1",
    }


def _zsh_quote(value: str) -> str:
    """Single-quote an arbitrary string for zsh."""
    return "'" + value.replace("'", "'\\''") + "'"


def _instrumented_command(
    command: str,
    cwd_report: Path,
    jobs_report: Path | None = None,
) -> str:
    """Wrap *command* so the shell records the directory it finishes in.

    The prefix defines one recorder, calls it for the starting directory,
    installs it as a ``chpwd`` hook (every ``cd``/``pushd``/``popd``) and as
    ``TRAPEXIT`` (explicit ``exit`` included).  Nothing is appended after the
    command, so its text, stdout/stderr and exit status keep their meaning;
    the only side effects are writes into per-call scratch files.

    When *jobs_report* is given, ``TRAPEXIT`` also records the shell's job
    table (``jobs -p``).  A command such as ``sleep 300 & echo pid=$!`` exits
    at once; the recorded pids let the caller report the still-running job
    instead of leaving it anonymous.  ``jobs -p`` in zsh prints one line per
    job (``[1]  + 1234 running    sleep 300``); :func:`_background_pids`
    parses the pid out of it.
    """
    target = _zsh_quote(str(cwd_report))
    exit_actions = "__prism_cwd_report"
    jobs_function = ""
    if jobs_report is not None:
        jobs_target = _zsh_quote(str(jobs_report))
        # ``jobs -p`` loses a disowned job; ``$!`` still names the last
        # background pid, so record it too and let the Python side drop it if
        # it already exited.
        jobs_function = (
            "__prism_jobs_report() { "
            f"jobs -p >| {jobs_target} 2>/dev/null; "
            # zsh expands ``$!`` to 0 when the shell has no background job;
            # recording that literal produced ``LAST 0`` and every foreground
            # call then reported a bogus pid 0 (``kill 0`` signals a whole
            # process group).  Only a real, positive pid is recorded.
            f'if [[ -n "$!" && "$!" -gt 0 ]]; then print -r -- "LAST $!" >>| {jobs_target}; fi; '
            "}\n"
        )
        exit_actions = f"{exit_actions}; __prism_jobs_report"
    return (
        f"__prism_cwd_report() {{ print -r -- \"$PWD\" >| {target}; }}\n"
        f"{jobs_function}"
        "__prism_cwd_report\n"
        "chpwd_functions+=(__prism_cwd_report)\n"
        f"TRAPEXIT() {{ {exit_actions} }}\n"
        # zsh's default BGNICE lowers the priority of every background job, but
        # the sandbox denies setpriority(): `nohup cmd &` therefore printed
        # "zsh:N: nice(5) failed: operation not permitted" although the job had
        # started.  The priority cannot change inside the sandbox, so the
        # option is switched off instead of imitating a failure.
        "unsetopt bgnice 2>/dev/null\n"
        f"{command}"
    )


_BGNICE_NOISE = re.compile(r"^zsh:\d+: nice\(-?\d+\) failed: operation not permitted$")


def _strip_bgnice_noise(stderr: str) -> str:
    """Drop zsh's spurious BGNICE warning, preserving every other stderr line.

    The wrapper disables BGNICE, but a nested ``zsh -c`` starts with the
    default option again.  That one line only reports that the sandbox refused
    to lower a background job's priority; the job itself is unaffected.
    """
    if not stderr:
        return stderr
    return "".join(
        line
        for line in stderr.splitlines(keepends=True)
        if not _BGNICE_NOISE.match(line.rstrip("\r\n"))
    )


# /bin/ps and /usr/bin/top get a path-exact no-sandbox exec exemption in the
# profile (macOS refuses setuid binaries inside a sandbox).  If an indirect or
# copied invocation still hits the denial, replace zsh's terse message with a
# usable alternative.
_BLOCKED_PROCESS_TOOLS = {
    "ps": "/bin/ps",
    "top": "/usr/bin/top",
}


def _blocked_process_tool_error(tool: str) -> str:
    binary = _BLOCKED_PROCESS_TOOLS[tool]
    return (
        f"{tool} could not run inside the Prism sandbox: macOS refused to execute the setuid "
        f"binary {binary} under sandbox-exec. Use `/bin/ps` or `pgrep -fl <pattern>` for a "
        f"read-only process lookup, or the process_control tool to inspect or manage processes. "
        f"The command was not run."
    )


def _add_sandbox_process_hint(stderr: str) -> str:
    """Explain an indirect ps/top denial (e.g. a copied binary or denied path)."""
    lowered = (stderr or "").lower()
    if "operation not permitted" not in lowered:
        return stderr
    for tool, binary in _BLOCKED_PROCESS_TOOLS.items():
        named = re.search(rf"operation not permitted:\s*{re.escape(tool)}\b", stderr, re.IGNORECASE)
        if binary in stderr or named:
            hint = _blocked_process_tool_error(tool)
            return stderr if hint in stderr else f"{stderr.rstrip()}\n{hint}"
    return stderr


#: Commands whose whole job is a network round-trip.  The sandbox denies
#: ``network*``, and some of them report that denial as a *successful* run with
#: no output at all (observed: curl printing only ``000`` from ``-w``, wget
#: exiting 0 with empty stdout, ping/dig/host/nslookup failing to resolve).
#: A caller that treats that as "the command worked" then reasons from a result
#: that does not exist, so the silence itself is the signal.
_SANDBOX_NETWORK_COMMANDS = frozenset({
    "curl", "wget", "ping", "dig", "host", "nslookup",
})

#: DNS/reachability clients.  Their resolver errors are also how a denied
#: sandbox socket surfaces.  ``curl`` gets its own branch because it reports
#: the same resolver failure as ``curl: (6) Could not resolve host: HOST``
#: (exit 6) alongside an HTTP write-out of ``000``.
_SANDBOX_DNS_COMMANDS = frozenset({"ping", "dig", "host", "nslookup"})

#: Text that means "the resolver never produced an answer".  Covers macOS
#: ping's ``cannot resolve ... Unknown host``, curl's
#: ``Could not resolve host``/glibc's ``Temporary failure in name resolution``
#: and ``Name or service not known``, dig/host/nslookup's
#: ``no servers could be reached``/``communications error``, and the
#: ``bind: Operation not permitted`` shape the sandbox gives BIND tools.
#: Matching is case-insensitive with whitespace collapsed; the longer spellings
#: come first so the reported detail names the most specific marker.
_SANDBOX_DNS_MARKERS = (
    "could not resolve host",
    "could not resolve",
    "cannot resolve host",
    "cannot resolve",
    "temporary failure in name resolution",
    "name or service not known",
    "unknown host",
    "host not found",
    "nodename nor servname",
    "no servers could be reached",
    "communications error",
    "network is unreachable",
    "host is down",
    "operation not permitted",
    "isc_socket_bind",
)

#: wget's own phrasing when its request produced no body.
_SANDBOX_WGET_MARKERS = (
    "unable to resolve host address",
    "could not resolve host",
    "temporary failure in name resolution",
    "name or service not known",
    "network is unreachable",
    "operation not permitted",
    "failed: network is unreachable",
)


def _normalized_text(value: str) -> str:
    """Casefold and collapse whitespace before marker comparison.

    Clients disagree on case (``Could not resolve host`` vs ``could not
    resolve``) and may wrap a message across lines, so a raw substring test on
    raw stderr silently misses a real denial.
    """
    return " ".join((value or "").casefold().split())


def _first_marker(text: str, markers: tuple[str, ...]) -> str | None:
    """The first marker contained in an already-normalized *text*."""
    return next((item for item in markers if item in text), None)


#: A curl ``-w '%{http_code}'`` write-out occupies its own line: exactly the
#: three-digit code, optionally followed by the terminal's `` exit=<code>``
#: suffix (observed: ``000 exit=6``).  Matching the whole line keeps a date
#: (``2026-11-16``), a byte count (``200 file``) or any other number in a
#: compound command's earlier output from being mistaken for a status.
_HTTP_STATUS_LINE = re.compile(r"^\s*(\d{3})(?:\s*exit=\d+)?\s*$", re.IGNORECASE)

#: Fallback for the last line only: ``date; curl ...`` can fuse both outputs
#: when the first command does not terminate its line, leaving the write-out
#: as the trailing token.  The lookbehind prevents reading the tail of a
#: longer number (``2026`` must not yield ``026``).
_HTTP_STATUS_TRAILING = re.compile(
    r"(?<![0-9])(\d{3})(?:\s*exit=\d+)?\s*$", re.IGNORECASE
)


def _http_status_codes(stdout: str) -> list[str]:
    """Every curl ``-w '%{http_code}'`` code printed on stdout, in order.

    A compound command (``date; curl ...``, ``echo x && curl ...``, several
    curls in a row) prints the other commands' output before the write-out, so
    the code is not necessarily the first token of the stream.  Each line is
    examined on its own; only a line that is a bare code (optionally with the
    appended `` exit=<code>``) counts.  The final line may carry a fused code.
    """
    lines = (stdout or "").splitlines()
    codes: list[str] = []
    for line in lines:
        match = _HTTP_STATUS_LINE.match(line)
        if match:
            codes.append(match.group(1))
    if not codes and lines:
        match = _HTTP_STATUS_TRAILING.search(lines[-1])
        if match:
            codes.append(match.group(1))
    return codes


def _is_real_http_status(code: str) -> bool:
    """True for a status a server actually answered with (200, 404, ...)."""
    return code != "000" and code.isdigit() and 100 <= int(code) <= 599


_SANDBOX_HTTP_ALTERNATIVES = ("web_request", "web_extract", "web_check_status")
_SANDBOX_DNS_ALTERNATIVES = ("dns_lookup",)


#: Wrappers that keep the real command in a later token.  Skipped so
#: ``sudo curl ...`` and ``env FOO=1 curl ...`` are still recognised.
_SHELL_WRAPPERS = frozenset({"sudo", "env", "command", "nohup", "time", "caffeinate"})

#: ``NAME=value`` before the command is an environment assignment, not a tool.
_SHELL_ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")

_SANDBOX_NETWORK_MESSAGE = (
    "Сеть запрещена песочницей Prism: команда {command} не получила сетевого "
    "ответа ({detail}). Это не успешный сетевой результат — соединение или "
    "DNS-запрос заблокированы на уровне ОС. Альтернативы вне песочницы: "
    "{alternatives}."
)

_SANDBOX_NETWORK_MESSAGE_MULTIPLE = (
    "Сеть запрещена песочницей Prism: команды {command} не получили сетевого "
    "ответа ({detail}). Это не успешный сетевой результат — соединения или "
    "DNS-запросы заблокированы на уровне ОС. Альтернативы вне песочницы: "
    "{alternatives}."
)

_SANDBOX_GUI_MESSAGE = (
    "GUI-приложения недоступны из песочницы Prism: osascript не смог "
    "подключиться к приложению (Connection is invalid). Используйте инструменты "
    "notes, calendar и reminders — они обращаются к Apple-приложениям вне песочницы."
)

#: macOS's own report that it could not issue a sandbox extension for a path.
#: Observed from ``say -o voice.aiff``: the process still exited 0, but the file
#: it wrote was truncated/corrupt.  The exit code alone therefore claimed a
#: success that never happened, and only stderr carried the refusal.
_SANDBOX_EXTENSION_MARKERS = ("sandbox_extension_issue_file failed",)

#: The generic EPERM text a denied write prints.  On its own it is ambiguous
#: (``chmod``, SIP-protected paths, a file owned by another user), so it becomes
#: a sandbox hint only when the command actually tried to produce a file.
_SANDBOX_PERMISSION_MARKER = "operation not permitted"

#: Commands whose normal job is to write a named file.  A denied write from one
#: of them is a sandbox-shaped EPERM, not a read-only permission complaint.
#: ``say``/``curl``/``pandoc`` are absent on purpose: they only write when given
#: ``-o``/``-O``, which the flag check below already catches, so their ordinary
#: audio/network/permission noise is never mislabelled as a file write.
_SANDBOX_WRITE_COMMANDS = frozenset({
    "tee", "cp", "mv", "install", "dd", "rsync", "ditto", "touch", "mkdir",
    "ln", "unzip", "zip", "tar", "gzip", "gunzip", "afconvert",
    "screencapture", "ffmpeg", "sox", "convert", "magick", "pdftotext",
    "wget", "git",
})

#: ``-o`` is not one flag: it means "output file" for these commands, but
#: ``grep -o`` prints only the match and ``python -o`` does not exist.  Treating
#: it as an output flag everywhere turned a denied *read* (``grep -o``) into a
#: report of a blocked write.
_SANDBOX_SHORT_OUTPUT_COMMANDS = frozenset({
    "say", "curl", "wget", "pandoc", "sort", "sips", "qlmanage",
    "gcc", "clang", "cc", "rustc", "go", "sox", "ffmpeg", "magick", "convert",
})

#: ``-O`` means "write the response/archive to this file" for curl and wget
#: only (elsewhere it can be ``python -O`` or ``ssh -O``).
_SANDBOX_UPPER_OUTPUT_COMMANDS = frozenset({"curl", "wget"})

#: Long output flags name a file unambiguously for any command.
_SANDBOX_WRITE_FLAGS = frozenset({
    "--output", "--out", "--outfile", "--output-file", "--output-dir", "-output",
})

#: Text that makes an EPERM a *network* denial even when the command also
#: carries an output flag (``curl -o page.html URL``).  curl and wget escape
#: the write branch for these, so the network branch names the real cause
#: instead of claiming a file write was refused.
_SANDBOX_NETWORK_FAILURE_MARKERS = (
    "failed to connect",
    "could not resolve",
    "unable to resolve",
    "can't connect",
    "cannot connect",
    "connection refused",
    "network is unreachable",
    "no route to host",
    "connection reset",
)

#: ``> file``/``>> file``/``&> file`` in a shell line.  ``2>&1`` and
#: ``>/dev/null`` are not file writes and are filtered by the target test.
_REDIRECT_TO_FILE = re.compile(r"(?:\d?>>?|&>)\s*(?P<target>[^\s;|&<>]+)")

_SANDBOX_WRITE_MESSAGE = (
    "Запись файла заблокирована песочницей Prism: команда сообщила об отказе ОС "
    "({detail}), но код возврата может остаться 0. Созданный файл может "
    "отсутствовать, быть пустым или повреждённым — не считайте его результатом. "
    "Проверьте файл (размер, тип) перед использованием."
)

_SANDBOX_PARTIAL_FAILURE_WARNING = (
    "Песочница Prism заблокировала часть работы, но команда вернула код 0 — "
    "код возврата не подтверждает успех: результат может быть пустым или повреждённым."
)


def _command_writes_a_file(command: str) -> bool:
    """True when the command names a file it means to create or replace."""
    names = set(_command_names(command))
    if names & _SANDBOX_WRITE_COMMANDS:
        return True
    for token in _shell_tokens(command):
        if token in _SANDBOX_WRITE_FLAGS or token.startswith("--output="):
            return True
        if token == "-o" and names & _SANDBOX_SHORT_OUTPUT_COMMANDS:
            return True
        if token == "-O" and names & _SANDBOX_UPPER_OUTPUT_COMMANDS:
            return True
        if token.startswith("of=") and len(token) > 3:
            return True
    for match in _REDIRECT_TO_FILE.finditer(command or ""):
        target = match.group("target")
        if target.startswith("&") or target.startswith("/dev/"):
            continue
        return True
    return False


def _line_containing(stderr: str, marker: str) -> str:
    """The verbatim stderr line carrying *marker*, so the detail is real evidence."""
    lowered = marker.casefold()
    for line in (stderr or "").splitlines():
        if lowered in line.casefold():
            return line.strip()
    return marker


def _sandbox_write_denial_detail(command: str, stderr: str) -> str | None:
    """Why a write was refused while the command may still report success.

    Two shapes: macOS naming its own failed sandbox extension (conclusive), or
    a plain ``Operation not permitted`` from a command that was writing a file.
    A bare EPERM from a read-only command is ordinary filesystem permissions,
    not a sandbox denial, and stays unflagged.
    """
    text = _normalized_text(stderr)
    if not text:
        return None
    if _first_marker(text, _SANDBOX_EXTENSION_MARKERS) is not None:
        return _line_containing(stderr, "sandbox_extension_issue_file")
    if _SANDBOX_PERMISSION_MARKER not in text:
        return None
    names = set(_command_names(command))
    if names & {"curl", "wget"} and _first_marker(text, _SANDBOX_NETWORK_FAILURE_MARKERS) is not None:
        # ``curl -o``/``wget -O`` also name a file, but this EPERM is a refused
        # connection or DNS lookup.  Let the network branch diagnose it; a
        # "file write was blocked" message would point the caller at the wrong
        # cause and hide the working web_request alternative.
        return None
    if not _command_writes_a_file(command):
        return None
    return _line_containing(stderr, _SANDBOX_PERMISSION_MARKER)


#: Shell operators that start a new simple command.  Scanning every segment
#: (not just the first word) catches `cd /tmp && curl ...` while still ignoring
#: an argument that merely spells a command name (`echo curl`).
_SHELL_SEPARATORS = frozenset({"&&", "||", ";", "|", "&", "(", ")"})


def _shell_tokens(command: str) -> list[str]:
    """Tokenize a shell line, keeping ``;``/``&&``/``|`` as separate tokens."""
    try:
        lexer = shlex.shlex(command or "", posix=True, punctuation_chars=";&|()")
        lexer.whitespace_split = True
        # Match ``shlex.split``: a '#' is data (a URL fragment), not a comment.
        lexer.commenters = ""
        return list(lexer)
    except ValueError:
        return (command or "").split()


def _command_names(command: str) -> list[str]:
    """Executable names of the simple commands in a shell line, in order.

    Wrappers (``sudo``, ``env``, ...) and ``NAME=value`` assignments are
    skipped, so ``sudo -u root curl ...`` still yields ``curl``.  Arguments are
    skipped up to the next separator, so ``echo curl`` yields ``echo`` only.
    An unparseable line falls back to whitespace splitting; an empty list means
    "unknown", never a guess.
    """
    tokens = _shell_tokens(command)
    names: list[str] = []
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if token in _SHELL_SEPARATORS:
            index += 1
            continue
        base = Path(token).name
        if base in _SHELL_WRAPPERS:
            index += 1
            # Skip the wrapper's own options (and the value of ``sudo -u``).
            while index < len(tokens) and tokens[index].startswith("-"):
                option = tokens[index]
                index += 1
                if option in {"-u", "--user", "-g", "--group"} and index < len(tokens):
                    index += 1
            continue
        if _SHELL_ASSIGNMENT.match(token):
            index += 1
            continue
        names.append(base)
        index += 1
        while index < len(tokens) and tokens[index] not in _SHELL_SEPARATORS:
            index += 1
    return names


def _osascript_connection_invalid(stdout: str, stderr: str) -> bool:
    """True for AppleScript's "Connection is invalid" (-609) AppleEvent failure."""
    lowered = f"{stdout or ''}\n{stderr or ''}".casefold()
    return "connection is invalid" in lowered or "connection invalid" in lowered


def _network_denial_detail(
    network: str, stdout: str, stderr: str
) -> str | None:
    """Why *network* produced no network answer, or ``None`` for a real answer.

    Each client reports a sandbox denial differently: curl may exit 0 (or 6)
    after printing only its ``000`` write-out (on any stdout line, including
    after an earlier command in a compound line), or exit 6 with
    ``Could not resolve host``, wget may return an empty body, ping says
    ``cannot resolve ... Unknown host``, and dig/host/nslookup fail while
    binding a socket (``Operation not permitted``).  A real HTTP answer
    (200, 404, ...) printed by curl wins over any resolver text: the request
    was answered, so it is not a denial.  The caller keeps the original
    streams; this only names the shape.
    """
    body = (stdout or "").strip()
    error = (stderr or "").strip()
    combined = _normalized_text(f"{body}\n{error}")
    if not body and not error:
        # Total silence is the sandbox's most common shape for every client;
        # the exit code is not a reliable discriminator (curl can exit 0 or 6).
        return "пустой ответ" if network == "wget" else "пустой вывод"
    if network in _SANDBOX_DNS_COMMANDS:
        marker = _first_marker(combined, _SANDBOX_DNS_MARKERS)
        if marker is not None:
            return f"DNS-запрос не выполнен: {marker}"
        return None
    if network == "curl":
        # ``-w '%{http_code}'`` prints 000 when the request never reached a
        # server.  In a compound command the code is one of several stdout
        # lines (``date; curl ...`` prints the date first), so every line is
        # read, not just the leading token.  A real answer (200, 404, ...)
        # anywhere in stdout proves the request was not blocked and wins over
        # any resolver noise from a later command's stderr.
        codes = _http_status_codes(body)
        if any(_is_real_http_status(code) for code in codes):
            return None
        if "000" in codes:
            return "HTTP-код 000, ответа сервера нет"
        # No HTTP code at all: curl exited with a resolver error, e.g.
        # ``curl: (6) Could not resolve host: httpbin.org``.  Inside the
        # sandbox that is the denied network, not an ordinary DNS typo.  Both
        # streams are searched: curl writes this to stderr, while a compound
        # command may echo it to stdout.
        marker = _first_marker(combined, _SANDBOX_DNS_MARKERS)
        if marker is not None:
            return f"DNS-запрос не выполнен: {marker}"
        return None
    if network == "wget":
        if not body and _first_marker(combined, _SANDBOX_WGET_MARKERS) is not None:
            return "пустой ответ"
        return None
    return None


def sandbox_hint_for(
    command: str, returncode: int, stdout: str, stderr: str
) -> dict[str, Any] | None:
    """Explain a typical sandbox denial that looks like ordinary output.

    Two shapes are recognised:

    * a network command that produced no network answer — curl printing only
      its ``000`` HTTP code (even with an appended `` exit=6``) or failing with
      ``Could not resolve host``, wget returning an empty body, ping saying
      ``cannot resolve``/``Unknown host``, or dig/host/nslookup hitting
      ``Operation not permitted`` while binding a socket — the sandbox denied
      ``network*``;
    * osascript failing (non-zero exit, or no stdout at all) with
      ``Connection is invalid`` — a sandboxed process cannot reach a GUI
      application's AppleEvent port.  The same text as harmless XPC noise on a
      call that did return its answer is deliberately not flagged.

    The result is a ``{"code", "command", "message", "alternatives"}`` hint or
    ``None``.  A compound line that hit the denied network several times names
    every blocked client in ``command`` and lists them in ``commands``; a
    client that returned a real answer is omitted.  It is deliberately
    additive: the caller keeps stdout, stderr and the exit code exactly as the
    command produced them, because the diagnosis must never rewrite what the
    shell reported.

    A third shape is a *partial* refusal: a write-producing command (``say -o``,
    ``cp``, ``tee``, a ``>`` redirect, ...) whose stderr carries
    ``sandbox_extension_issue_file failed`` or ``Operation not permitted`` while
    the process still exits 0.  The file it claims to have written can be empty
    or corrupt, so this returns ``sandbox_write_blocked`` even at exit code 0;
    ``_attach_sandbox_hint`` additionally sets ``sandbox_warning``.
    """
    names = _command_names(command)
    write_detail = _sandbox_write_denial_detail(command, stderr)
    if write_detail is not None:
        return {
            "code": "sandbox_write_blocked",
            "message": _SANDBOX_WRITE_MESSAGE.format(detail=write_detail),
            "detail": write_detail,
        }
    if (
        "osascript" in names
        and _osascript_connection_invalid(stdout, stderr)
        # macOS also prints "Connection Invalid" XPC noise on calls that still
        # return their result (observed: `tell application "Calendar" to get
        # name` exits 0 and prints "Calendar").  Only a failed or silent call is
        # a sandbox denial; a successful one keeps its real answer unlabelled.
        and (returncode != 0 or not (stdout or "").strip())
    ):
        return {
            "code": "sandbox_gui_blocked",
            "command": "osascript",
            "message": _SANDBOX_GUI_MESSAGE,
        }
    network_names = list(
        dict.fromkeys(name for name in names if name in _SANDBOX_NETWORK_COMMANDS)
    )
    if network_names:
        # ``--version``/``--help`` redirected to /dev/null is also "no output";
        # it is a local answer, not a network attempt.
        lowered = (command or "").casefold()
        if "--version" in lowered or "--help" in lowered:
            return None
        # BIND's dig/host spell their version probe ``-v``/``-V``.
        if any(name in {"dig", "host"} for name in network_names):
            tokens = _shell_tokens(command)
            if any(token in {"-v", "-V"} for token in tokens):
                return None
        # A compound line can hit the denied network more than once
        # (``curl ...; host ...``).  Every client that shows its own denial is
        # named, not just the first one: the caller must know that host was
        # blocked too.  A client with a real answer is left out.
        blocked: list[tuple[str, str]] = []
        for name in network_names:
            detail = _network_denial_detail(name, stdout, stderr)
            if detail is not None:
                blocked.append((name, detail))
        if blocked:
            commands = [name for name, _detail in blocked]
            details = list(dict.fromkeys(detail for _name, detail in blocked))
            alternatives: list[str] = []
            for name in commands:
                source = (
                    _SANDBOX_DNS_ALTERNATIVES
                    if name in _SANDBOX_DNS_COMMANDS
                    else _SANDBOX_HTTP_ALTERNATIVES
                )
                for alternative in source:
                    if alternative not in alternatives:
                        alternatives.append(alternative)
            joined = ", ".join(commands)
            template = (
                _SANDBOX_NETWORK_MESSAGE
                if len(commands) == 1
                else _SANDBOX_NETWORK_MESSAGE_MULTIPLE
            )
            return {
                "code": "sandbox_network_blocked",
                "command": joined,
                "commands": commands,
                "message": template.format(
                    command=joined,
                    detail="; ".join(details),
                    alternatives=", ".join(alternatives),
                ),
                "alternatives": alternatives,
            }
    return None


def _attach_sandbox_hint(result: dict[str, Any], command: str) -> dict[str, Any]:
    """Add ``sandbox_hint`` (and a write-only ``sandbox_warning``).

    The warning exists because a refused *write* can leave ``returncode`` at 0:
    ``say -o`` wrote a corrupt file and still exited successfully.  A caller
    that only reads the exit code must see an explicit top-level warning, so
    the field is set for ``sandbox_write_blocked``, zero exit code included.

    A blocked network call or GUI call is not a partial success: it produced
    no result at all, and ``sandbox_hint`` already says so.  Adding the
    write-shaped warning there claimed a file could be corrupt when no file
    was ever part of the command, so those hints carry no ``sandbox_warning``.
    """
    returncode = int(result.get("returncode") or 0)
    hint = sandbox_hint_for(
        command,
        returncode,
        str(result.get("stdout") or ""),
        str(result.get("stderr") or ""),
    )
    if hint is not None:
        result.setdefault("sandbox_hint", hint)
        if hint.get("code") == "sandbox_write_blocked":
            result.setdefault(
                "sandbox_warning",
                _SANDBOX_PARTIAL_FAILURE_WARNING
                if returncode == 0
                else (
                    f"Песочница Prism заблокировала часть работы (код {returncode}); "
                    "результат команды недостоверен."
                ),
            )
    return result


def _reported_cwd(cwd_report: Path, fallback: Path) -> str:
    """The last real directory the shell recorded, or *fallback* when unusable."""
    try:
        lines = cwd_report.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return str(fallback)
    for line in reversed(lines):
        candidate = line.strip()
        if candidate and Path(candidate).is_absolute() and Path(candidate).is_dir():
            return candidate
    return str(fallback)


_JOB_LINE = re.compile(r"^\s*\[\d+\]\s*[+-]?\s*(\d+)\s")

_BACKGROUND_NOTE = (
    "Background job detached: the call returned as soon as the shell exited, and "
    "the job's stdout/stderr go to per-call scratch files that are removed when "
    "this call returns. Output produced after the call is therefore lost. To keep "
    "it, redirect explicitly: `command > /tmp/command.log 2>&1 & disown`."
)


def _background_pids(jobs_report: Path) -> list[int]:
    """Live pids recorded from zsh's job table at shell exit.

    ``jobs -p`` prints ``[1]  + 1234 running    sleep 300`` per job, not just
    the number.  Dead pids (the job finished before the shell exited) are
    dropped so the caller never receives a stale pid to signal.
    """
    try:
        lines = jobs_report.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    pids: list[int] = []
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("LAST "):
            candidate = stripped.split(maxsplit=1)[1]
            if not candidate.isdigit():
                continue
            pid = int(candidate)
        else:
            match = _JOB_LINE.match(line)
            if match is None:
                continue
            pid = int(match.group(1))
        if pid <= 0:
            # pid 0 is not a job: zsh used to record ``LAST 0`` when the shell
            # had no background job, and ``kill 0`` signals the caller's whole
            # process group.  Never report it as a background pid.
            continue
        if pid in pids:
            continue
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            continue
        except PermissionError:
            # The process exists but belongs to someone else; still report it.
            pass
        pids.append(pid)
    return pids


def _stop_process_group(process: subprocess.Popen) -> None:
    """Stop the shell and every process in its session, then reap the shell."""
    try:
        os.killpg(process.pid, signal.SIGTERM)  # windows-footgun: ok — macOS-only sandbox path
    except ProcessLookupError:
        pass
    try:
        process.wait(timeout=1)
        return
    except subprocess.TimeoutExpired:
        pass
    try:
        os.killpg(process.pid, signal.SIGKILL)  # windows-footgun: ok — macOS-only sandbox path
    except ProcessLookupError:
        pass
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        pass


def _read_capture(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def run_sandboxed_command(
    command: str,
    workspace: str | Path,
    *,
    timeout: int = 30,
    workdir: str | Path | None = None,
) -> dict[str, Any]:
    """Run a shell command in the Prism filesystem root with network access denied.

    The shell writes stdout/stderr to regular scratch files, never to pipes
    owned by this process.  That is what makes ``cmd &`` bounded: a pipe stays
    open while any child inherits it, so ``communicate()`` used to sit there
    until the background job exited (or the timeout fired); ``wait()`` on the
    shell exits as soon as the shell itself does.
    """
    if not sandbox_available():
        return {"returncode": 127, "stdout": "", "stderr": "OS-level terminal sandbox is unavailable", "cwd": ""}
    if not isinstance(command, str) or not command.strip():
        return {"returncode": 2, "stdout": "", "stderr": "command must be a non-empty string", "cwd": ""}
    try:
        root = Path(workspace).expanduser().resolve(strict=True)
        if not root.is_dir():
            raise PermissionError("Prism filesystem root is not a directory")
        # ``/`` is the supported default Prism scope; no folder allowlist here.
        if workdir is None:
            cwd = root
        else:
            raw_workdir = Path(workdir).expanduser()
            cwd = raw_workdir if raw_workdir.is_absolute() else root / raw_workdir
            cwd = cwd.resolve(strict=True)
            if not cwd.is_relative_to(root) or not cwd.is_dir():
                raise PermissionError("working directory must be inside the Prism filesystem root")
    except (OSError, RuntimeError, ValueError) as exc:
        return {"returncode": 2, "stdout": "", "stderr": str(exc), "cwd": ""}

    bounded_timeout = min(max(int(timeout), 1), 120)
    process = None
    with tempfile.TemporaryDirectory(prefix="prism-terminal-") as scratch:
        temporary = Path(scratch).resolve()
        profile = _sandbox_profile(root, temporary)
        environment = _clean_environment(root, temporary)
        # The wrapper rewrites $PWD here on every directory change and at exit,
        # and records the still-running background pids (if any) at exit.
        cwd_report = temporary / "reported-cwd"
        jobs_report = temporary / "background-jobs"
        stdout_path = temporary / "stdout"
        stderr_path = temporary / "stderr"
        try:
            # Regular files, not pipes: a background child inheriting the
            # shell's pipe keeps it open, so reading until EOF would wait for
            # that child.  With files, only the shell's own lifetime matters.
            with (
                stdout_path.open("wb") as stdout_file,
                stderr_path.open("wb") as stderr_file,
            ):
                process = subprocess.Popen(
                    # ``-f`` keeps the user's zsh dotfiles out of the bounded run:
                    # with HOME now pointing at the real home, ~/.zshenv would
                    # otherwise reorder PATH and could shadow the embedded Python.
                    [
                        "/usr/bin/sandbox-exec", "-p", profile, "/bin/zsh", "-f", "-c",
                        _instrumented_command(command, cwd_report, jobs_report),
                    ],
                    cwd=str(cwd),
                    env=environment,
                    stdout=stdout_file,
                    stderr=stderr_file,
                    start_new_session=True,
                )
                try:
                    process.wait(timeout=bounded_timeout)
                    timed_out = False
                except subprocess.TimeoutExpired:
                    timed_out = True
                    _stop_process_group(process)
            stdout = _read_capture(stdout_path)
            stderr = _add_sandbox_process_hint(_strip_bgnice_noise(_read_capture(stderr_path)))
            result: dict[str, Any] = {
                "returncode": 124 if timed_out else process.returncode,
                "stdout": stdout[-50000:],
                # The directory the shell actually finished in, which can
                # differ from the starting workdir after an in-command `cd`.
                # Absolute on purpose: a relative cwd loses its leading slash
                # when the workspace root is "/", and the client cannot use it.
                "cwd": _reported_cwd(cwd_report, cwd),
                # Stable foreground contract: an empty list plus ``false`` means
                # no job outlived this call.  The keys are always present so a
                # caller never mistakes their absence for "unknown".
                "background_pids": [],
                "background_detached": False,
            }
            if timed_out:
                result["stderr"] = (stderr + f"\nTimed out after {bounded_timeout}s")[-50000:]
                return _attach_sandbox_hint(result, command)
            result["stderr"] = stderr[-50000:]
            background = _background_pids(jobs_report)
            if background:
                # The shell exited while these jobs kept running.  Their
                # stdout/stderr are the scratch files opened above, so they
                # never hold this call open; report them so the caller can
                # inspect or stop them deliberately.  The note exists only for
                # a real detached job — a foreground call must never carry it.
                result["background_pids"] = background
                result["background_detached"] = True
                result["background_note"] = _BACKGROUND_NOTE
            return _attach_sandbox_hint(result, command)
        except Exception as exc:
            if process is not None and process.poll() is None:
                _stop_process_group(process)
            return {"returncode": 127, "stdout": "", "stderr": f"sandbox launch failed: {type(exc).__name__}", "cwd": ""}


def request_prism_terminal_approval(
    command: str,
    *,
    task_id: str,
    session_id: str | None,
    workdir: str | Path,
    timeout: int,
) -> tuple[str | None, bool]:
    """Ask the active Prism UI to approve this exact command once.

    Returns ``(blocking_error, auto_approved)``.  ``auto_approved`` is true only
    when the owner's global switch allowed the command without a card, so the
    tool result can say how the decision was made.
    """
    root = workspace_scope_root(task_id)
    if root is None:
        return "BLOCKED: Prism filesystem root is unavailable; command was not run", False
    try:
        resolved_workdir = Path(workdir).expanduser().resolve(strict=True)
        return request_prism_action_approval_outcome(
            "prism_terminal",
            {
                "command": command,
                # Absolute: the confirmation card must not show a path with the
                # leading slash stripped by a "/" workspace root.
                "workdir": str(resolved_workdir),
                "timeout": timeout,
            },
            session_id=session_id,
            description=(
                "Prism will run one foreground command in the device-wide filesystem scope, subject to macOS permissions. "
                "The OS sandbox blocks network access and confines file changes to that scope. "
                "Review the exact command and approve this run."
            ),
        )
    except Exception:
        return "BLOCKED: Prism terminal approval could not be requested", False


def _split_approval(value: Any) -> tuple[str | None, bool]:
    """Normalize the approval seam into ``(error, auto_approved)``.

    The real seam returns ``(error, auto_approved)``.  A bare string is a legacy
    denial.  Anything else — including ``None`` — carries no decision at all, so
    it is refused instead of being reported as if a person had approved it.
    """
    if isinstance(value, tuple) and len(value) == 2:
        error, auto_approved = value
        if isinstance(error, str) and error:
            return error, False
        return None, bool(auto_approved)
    if isinstance(value, str) and value:
        return value, False
    return (
        "BLOCKED: the approval seam returned no decision; the command was not run",
        False,
    )


def _terminal_payload(
    *,
    approved: bool,
    auto_approved: bool,
    approval: str,
    error: str | None = None,
    **extra: Any,
) -> str:
    """Serialize one terminal answer with a consistent approval audit trail.

    ``approved`` says the call was allowed to run; ``auto_approved`` says no
    card decided it.  A read-only command is allowed *and* skipped the card, so
    both are true there — never ``approved: true`` with ``auto_approved: false``
    unless a person actually pressed "once".
    """
    payload: dict[str, Any] = {
        "approved": approved,
        "auto_approved": auto_approved,
        "approval": approval,
    }
    if error is not None:
        payload["error"] = error
    payload.update(extra)
    return json.dumps(payload, ensure_ascii=False)


def prism_terminal_tool(
    command: str,
    *,
    task_id: str = "default",
    session_id: str | None = None,
    timeout: int | None = None,
    background: bool = False,
    pty: bool = False,
    workdir: str | None = None,
) -> str:
    """Run one foreground command inside the Prism filesystem root.

    Read-only commands (``ls``, ``cat``, ``grep``, ``find``, ``git status``,
    ...) run immediately; a command that can change files, the repository,
    packages, processes, or remote state is confirmation-gated — through the
    inline card, or without a card when the owner enabled auto-approval.
    Irreversible commands (``rm -rf`` and peers) require the card unless the
    separate full-auto switch for irreversible actions is on.
    """
    try:
        from gateway.session_context import get_session_env
        if get_session_env("HERMES_SESSION_PLATFORM", "").strip().lower() != "prism":
            return _terminal_payload(
                approved=False,
                auto_approved=False,
                approval=APPROVAL_SOURCE_DENIED,
                error="Prism terminal is available only in a Prism execution",
            )
        root = workspace_scope_root(task_id)
        if root is None:
            return _terminal_payload(
                approved=False,
                auto_approved=False,
                approval=APPROVAL_SOURCE_DENIED,
                error="Prism filesystem root is unavailable",
            )
        if background or pty:
            return _terminal_payload(
                approved=False,
                auto_approved=False,
                approval=APPROVAL_SOURCE_DENIED,
                error="Prism terminal supports foreground commands only; background and PTY execution are disabled",
            )
        if not sandbox_available():
            return _terminal_payload(
                approved=False,
                auto_approved=False,
                approval=APPROVAL_SOURCE_DENIED,
                error="OS-level terminal sandbox is unavailable; command was not run",
            )
        if not isinstance(command, str) or not command.strip():
            return _terminal_payload(
                approved=False,
                auto_approved=False,
                approval=APPROVAL_SOURCE_DENIED,
                error="command must be a non-empty string",
            )
        bounded_timeout = min(max(int(timeout or 30), 1), 120)
        safe_workdir = resolve_workspace_path(workdir or ".", task_id)
        if not safe_workdir.is_dir():
            return _terminal_payload(
                approved=False,
                auto_approved=False,
                approval=APPROVAL_SOURCE_DENIED,
                error="working directory is not a directory",
            )
        read_only = is_read_only_command(command)
        if read_only:
            # The policy proved the command cannot change state, so no card was
            # requested.  Reporting ``auto_approved`` here keeps the audit
            # honest: an absent card must never look like a person's consent.
            auto_approved = True
            approval = APPROVAL_SOURCE_READ_ONLY
        else:
            decision = request_prism_terminal_approval(
                command,
                task_id=task_id,
                session_id=session_id,
                workdir=safe_workdir,
                timeout=bounded_timeout,
            )
            blocked, auto_approved = _split_approval(decision)
            if blocked:
                # No card produced a decision (denied, timed out, undelivered,
                # or no live route): the action must not claim approval.
                return _terminal_payload(
                    approved=False,
                    auto_approved=False,
                    approval=APPROVAL_SOURCE_DENIED,
                    error=blocked,
                )
            if (
                auto_approved
                and is_destructive_command(command)
                and not auto_approve_irreversible_actions_enabled()
            ):
                # Defence in depth: the hard floor already refuses this above.
                # If a seam ever reports a card-free approval for a destructive
                # command while full auto-approval is off, refuse instead of
                # running it or mislabelling it.
                return _terminal_payload(
                    approved=False,
                    auto_approved=False,
                    approval=APPROVAL_SOURCE_DENIED,
                    error=(
                        "BLOCKED: an irreversible command cannot be auto-approved; "
                        "the command was not run"
                    ),
                )
            approval = APPROVAL_SOURCE_AUTO if auto_approved else APPROVAL_SOURCE_USER
        result = run_sandboxed_command(
            command, root, timeout=bounded_timeout, workdir=safe_workdir
        )
        return _terminal_payload(
            approved=True,
            auto_approved=auto_approved,
            approval=approval,
            read_only=read_only,
            **result,
        )
    except (OSError, PermissionError, ValueError) as exc:
        return _terminal_payload(
            approved=False,
            auto_approved=False,
            approval=APPROVAL_SOURCE_DENIED,
            error=str(exc),
        )


def _approval_posture() -> str:
    """Live approval wording; a card that will not appear must not be promised."""
    try:
        from tools.prism_auto_approve import auto_approve_all_actions_enabled

        if auto_approve_all_actions_enabled():
            return "без подтверждения (автоодобрение включено)"
    except Exception:
        pass
    return "с подтверждением"


def _irreversible_posture() -> str:
    """Wording for the floor: a card, or full auto when both switches are on."""
    try:
        from tools.prism_auto_approve import full_auto_approval_enabled

        if full_auto_approval_enabled():
            return (
                "Irreversible commands — deleting files or folders, rm -rf and "
                "peers, and killing a process — also run without a card because "
                "the owner enabled full auto-approval for irreversible actions. "
            )
    except Exception:
        pass
    return (
        "Irreversible commands — deleting files or folders, rm -rf and peers, "
        "and killing a process — require the Prism approval card unless the "
        "separate full-auto switch for irreversible actions is on. "
    )


def _terminal_description() -> str:
    return (
        "Run a foreground shell command inside the Prism filesystem scope "
        "(the whole disk by default). Commands start in the scope root — "
        "'/' by default — so use absolute paths or pass workdir to start in a "
        "subdirectory (a relative workdir resolves against that root). "
        "Read-only commands such as ls, cat, grep, "
        "find, and git status run without a prompt; mutating commands (rm, mv, "
        f"git push, installs, file writes) run {_approval_posture()}. "
        f"{_irreversible_posture()}"
        "Network access is denied and the OS sandbox "
        "confines file changes. Read-only process inspection is available with "
        "ps, pgrep -fl, and top -l 1. "
        "Background jobs: appending '&' returns as soon as the shell exits — "
        "the call does not wait for the job, and the response carries its "
        "background_pids, background_detached: true and a background_note. A "
        "foreground call carries background_pids: [] and background_detached: "
        "false, with no background_note. The tool sends shell output to regular scratch files "
        "instead of pipes, so an unredirected background job cannot hold the "
        "call open; output it writes after the call is discarded. Two ways to "
        "run one: (1) plain 'cmd &' — the tool detaches the job automatically "
        "and returns background_pids; (2) 'cmd > /tmp/cmd.log 2>&1 & disown' — "
        "keeps the job's later output in your own file and detaches it from "
        "the shell explicitly. "
        "Sandbox denials are reported explicitly: when curl, wget, ping, dig, "
        "host or nslookup produces no network answer (curl may print only its "
        "000 HTTP code or report Could not resolve host, ping says cannot "
        "resolve/Unknown host, wget returns an empty body), or osascript "
        "reports 'Connection is invalid', "
        "the result keeps stdout, stderr and exit_code unchanged and adds "
        "sandbox_hint with code sandbox_network_blocked or sandbox_gui_blocked. "
        "A compound line names every blocked client (curl, host, dig, ping) in "
        "the hint, not just the first. These hints carry no sandbox_warning. "
        "A write can also be refused while the command still exits 0 — stderr "
        "says 'sandbox_extension_issue_file failed' or 'Operation not permitted' "
        "for a file-producing command (say -o, cp, tee, a > redirect): the "
        "result then adds sandbox_hint sandbox_write_blocked and a top-level "
        "sandbox_warning, because the file may be empty or corrupt and exit "
        "code 0 does not confirm success. Such a call was "
        "blocked, not successful — do not reason from its empty output; use "
        "web_request, web_extract, web_check_status, dns_lookup, notes, "
        "calendar or reminders instead. "
        "exit_code is the shell's own status for the whole line: a compound "
        "command (`cmd1; cmd2`, `a && b`, `x | y`) reports the LAST command, "
        "so a failing step before a later `echo` is not visible there. To know "
        "whether one step succeeded, chain it (`rm -rf dir && echo removed`) "
        "or read its own status immediately (`rm a b; echo rc=$?`). And `rm -f` "
        "exits 0 for a path that does not exist — that is rm's documented "
        "behaviour, not a Prism bug: a non-zero code from `rm -f` means a real "
        "failure (permissions, a busy mount), not a missing file."
    )


PRISM_TERMINAL_SCHEMA = {
    "name": "prism_terminal",
    "description": _terminal_description(),
    "parameters": {
        "type": "object",
        "properties": {
            "command": {"type": "string", "description": "The shell command to run."},
            "workdir": {
                "type": "string",
                "description": (
                    "Working directory inside the Prism filesystem scope; relative paths resolve "
                    "against the scope root. Defaults to the root, which is '/' by default."
                ),
            },
            "timeout": {
                "type": "integer",
                "minimum": 1,
                "maximum": 120,
                "default": 30,
                "description": "Maximum foreground runtime in seconds (1–120).",
            },
        },
        "required": ["command"],
        "additionalProperties": False,
    },
}


def _terminal_schema_overrides() -> dict[str, Any]:
    """Recompute the approval wording on every definitions build (live switch)."""
    return {"description": _terminal_description()}


def _handle_prism_terminal(args: dict[str, Any], **kwargs: Any) -> str:
    return prism_terminal_tool(
        args.get("command", ""),
        task_id=kwargs.get("task_id") or "default",
        session_id=kwargs.get("session_id"),
        timeout=args.get("timeout"),
        workdir=args.get("workdir"),
        background=args.get("background", False),
        pty=args.get("pty", False),
    )


registry.register(
    name="prism_terminal",
    toolset="prism_terminal",
    schema=PRISM_TERMINAL_SCHEMA,
    handler=_handle_prism_terminal,
    # Deliberately no ``check_fn``: the OS sandbox probe gates execution (the
    # handler returns an explicit error when it fails), not the tool's presence.
    # A check_fn here removed the terminal from the whole session catalog on a
    # host where the probe failed, while the system prompt still promised it.
    dynamic_schema_overrides=_terminal_schema_overrides,
    description=_terminal_description(),
    emoji="💻",
)
