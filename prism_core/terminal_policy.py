"""Read-only versus mutating classification for Prism's terminal.

Prism exposes one terminal in every mode.  A command that can only read the
filesystem or repository (``pwd``, ``ls``, ``cat``, ``grep``, ``find``,
``git status``, ...) runs immediately; anything that can change the disk, the
repository, packages, processes, or remote state requires a one-time
confirmation.

The classifier is deliberately allowlist-based and fail-closed: a command it
cannot prove read-only is reported as :attr:`TerminalCommandClass.MUTATING`, so
an unknown binary or an opaque interpreter invocation never executes without
the user's consent.  Background execution is mutating even when the command
itself only reads: ``&``, ``nohup``, ``setsid``, ``caffeinate`` and ``disown``
leave a process running after the call returns, which is a side effect the
user must see.  This module is pure stdlib and never touches the filesystem,
which keeps it usable from both the core policy and the tool layer.
"""

from __future__ import annotations

import re
import shlex
from enum import StrEnum
from pathlib import Path

__all__ = [
    "TerminalCommandClass",
    "classify_terminal_command",
    "command_requires_approval",
    "is_read_only_command",
]


class TerminalCommandClass(StrEnum):
    """How a shell command must be treated by the Prism terminal."""

    READ_ONLY = "read_only"
    MUTATING = "mutating"


# Executables that only report information.  Each entry is checked with
# ``_flag_allows_read_only`` for the few tools that can also write.
#
# ``cd`` is deliberately absent: it changes the shell's state, so a chain such
# as ``cd X && ls`` is not a pure read.  The working directory is chosen with
# the terminal tool's ``workdir`` parameter instead.
_READ_ONLY_COMMANDS = frozenset({
    "pwd", "ls", "cat", "head", "tail", "wc", "file", "stat", "du", "df",
    "grep", "egrep", "fgrep", "rg", "ag", "ack",
    "sort", "uniq", "cut", "tr", "diff", "cmp", "comm", "join", "paste",
    "column", "nl", "rev", "tac", "expand", "unexpand", "fold", "fmt", "pr",
    "strings", "hexdump", "xxd", "od", "md5", "md5sum", "shasum", "sha1sum",
    "sha256sum", "cksum", "basename", "dirname", "realpath", "readlink",
    "whoami", "id", "groups", "uname", "sw_vers", "system_profiler", "arch",
    "uptime", "w", "who", "last", "date", "cal", "which", "whereis", "type",
    "echo", "printf", "true", "false", "test", "[", ":", "export",
    "set", "unset", "alias", "unalias", "history", "jobs", "ps", "pgrep",
    "lsof", "netstat", "ifconfig", "route", "arp", "ping", "traceroute",
    "dig", "host", "nslookup", "mdfind", "locate", "tree", "jq", "pbpaste",
    "vm_stat", "sysctl", "lsregister", "getconf", "locale", "tty", "stty",
    "printenv", "env", "command", "wait", "sleep", "yes", "seq",
    "base64",
})

# Commands that detach, keep alive, or hand a job to the shell's background
# table.  None of them is a read: the process (or its supervision) outlives the
# call even when the wrapped program only reads.  ``nohup`` is deliberately not
# a transparent wrapper and not part of the read-only allowlist.
_BACKGROUND_EXECUTABLES = frozenset({
    "nohup", "disown", "setsid", "caffeinate",
})

# Git subcommands that do not change the repository, refs, index, or remotes.
_READ_ONLY_GIT_SUBCOMMANDS = frozenset({
    "status", "log", "diff", "show", "blame", "shortlog", "describe",
    "rev-parse", "rev-list", "ls-files", "ls-tree", "cat-file", "show-ref",
    "for-each-ref", "name-rev", "merge-base", "grep", "whatchanged",
    "reflog", "branch", "tag", "remote", "config", "stash", "worktree",
})

# find expressions that execute programs or write files.
_MUTATING_FIND_FLAGS = frozenset({
    "-exec", "-execdir", "-ok", "-okdir", "-delete",
    "-fprint", "-fprint0", "-fprintf", "-fls",
})

# ``scutil`` subcommands/flags that only report SystemConfiguration state.
# ``--set`` and ``--renew`` change persistent preferences or the network
# configuration, ``--prefs``/``--nc`` open an interface that can write, and a
# bare ``scutil`` is an interactive dynamic-store editor.  ``-q`` (quiet) is a
# modifier: macOS rejects it today, but it is never a write, so a query that
# carries it stays a query.
_SCUTIL_READ_FLAGS = frozenset({
    "--dns", "--proxy", "--get", "-r", "--nwi",
    "--get-host", "--get-hostname", "--get-addr", "--get-router",
    "--get-netmask", "--get-v4router", "--get-v6router", "--get-prefix",
})
_SCUTIL_MUTATING_FLAGS = frozenset({"--prefs", "--renew", "--nc", "-w", "--set"})

# AppleScript verbs that change state.  A script is read-only only when it
# contains a ``get`` and none of these; ``set``/``delete`` are the ones the
# field report named, the rest cover the equally common UI/file mutations.
_OSASCRIPT_MUTATING_WORDS = frozenset({
    "set", "delete", "make", "move", "duplicate", "rename", "close", "open",
    "save", "quit", "activate", "launch", "run", "mount", "eject", "erase",
    "install", "download", "upload", "write", "append", "remove", "create",
})
_OSASCRIPT_MUTATING_PHRASES = (
    "do shell script", "key code", "display dialog", "display alert",
    "display notification", "choose file", "choose folder", "choose from list",
    "empty trash", "log out", "shut down", "restart",
)

# Tools that are read-only unless one of these flags is present.
_MUTATING_FLAGS: dict[str, frozenset[str]] = {
    "sort": frozenset({"-o", "--output", "--compress-program"}),
    "tree": frozenset({"-o"}),
    "date": frozenset({"-s", "--set"}),
    "file": frozenset({"-C", "--compile"}),
    "rg": frozenset({"--pre", "--hostname-bin"}),
    "sysctl": frozenset({"-w", "--write"}),
    "base64": frozenset({"-o", "--output"}),
}

# Output sinks that do not change the filesystem.  ``-`` is stdout for both
# curl and wget; ``/dev/null`` and the standard descriptor aliases discard the
# bytes.  A read-only network probe may write its body or headers there.
_SAFE_OUTPUT_TARGETS = frozenset({"-", "/dev/null", "/dev/stdout", "/dev/stderr"})

# curl long options that always make the call mutating: they write a local
# file, create directories, or change remote state (upload/POST/PUT).
_CURL_MUTATING_LONG = frozenset({
    "--remote-name", "--remote-name-all", "--output-dir", "--create-dirs",
    "--upload-file", "--data", "--data-ascii", "--data-binary",
    "--data-raw", "--data-urlencode", "--form", "--form-string", "--json",
    "--request", "--config", "--libcurl", "--etag-save", "--hsts", "--alt-svc",
    "--cookie-jar", "--dump-header", "--trace", "--trace-ascii", "--stderr",
})

# curl short options that take a value; the rest of a cluster (or the next
# argument) is that value, so option scanning must stop there.  ``-k`` is
# --insecure and takes no value, so it is deliberately absent.
_CURL_VALUE_SHORT = frozenset("AbCCdEeFHmPQrTtUuwXxYyz")

# wget long options that write files or change remote state.  ``--output-document``
# is handled separately because ``-O /dev/null`` and ``-O -`` are pure reads.
_WGET_MUTATING_LONG = frozenset({
    "--append-output", "--output-file", "--save-cookies", "--warc-file",
    "--warc-dedup", "--delete-after", "--directory-prefix",
    "--post-data", "--post-file", "--body-data", "--body-file", "--method",
    "--config", "--execute",
})


def _option_value(
    args: list[str], index: int, inline: str | None
) -> tuple[str | None, int]:
    """Value of an option at *index*, plus the index of the next argument.

    *inline* is the text after ``=`` for a long option (or the remainder of a
    short cluster); ``None`` means the value is the next argument.
    """
    if inline is not None:
        return inline, index + 1
    if index + 1 >= len(args):
        return None, index + 1
    return args[index + 1], index + 2


def _safe_output_target(value: str | None) -> bool:
    return value is not None and value in _SAFE_OUTPUT_TARGETS


def _curl_read_only(args: list[str]) -> bool:
    """True only when curl cannot write a file or change remote state.

    ``-o /dev/null``, ``-o -`` and a plain request whose body goes to stdout
    are reads.  ``-O``/``--remote-name`` saves a server-named file, any other
    ``-o FILE``/``--output FILE`` writes one, and upload/data/form options
    change remote state, so all of those stay mutating.
    """
    index = 0
    while index < len(args):
        argument = args[index]
        if argument == "--":
            return True
        if argument.startswith("--"):
            name, separator, inline = argument.partition("=")
            if name in _CURL_MUTATING_LONG:
                return False
            if name == "--output":
                value, index = _option_value(
                    args, index, inline if separator else None
                )
                if not _safe_output_target(value):
                    return False
                continue
            index += 1
            continue
        if argument.startswith("-") and len(argument) > 1:
            position = 1
            while position < len(argument):
                option = argument[position]
                if option == "O":
                    return False
                if option == "o":
                    value, index = _option_value(
                        args, index, argument[position + 1:] or None
                    )
                    if not _safe_output_target(value):
                        return False
                    break
                if option in {"c", "D"}:
                    # ``-c`` writes a cookie jar, ``-D`` writes response
                    # headers; only discard sinks keep the call a read.
                    value, index = _option_value(
                        args, index, argument[position + 1:] or None
                    )
                    if not _safe_output_target(value):
                        return False
                    break
                if option in {"T", "d", "F", "X", "K"}:
                    # Upload, request body, multipart form, an explicit
                    # method, or an opaque config file (whose options can
                    # save files) can change remote or local state.
                    return False
                if option in _CURL_VALUE_SHORT:
                    _, index = _option_value(
                        args, index, argument[position + 1:] or None
                    )
                    break
                position += 1
            else:
                index += 1
            continue
        index += 1
    return True


def _wget_read_only(args: list[str]) -> bool:
    """True only when wget discards its download or only probes the URL.

    Unlike curl, bare wget writes ``index.html`` (or the server-named file), so
    the absence of ``-O`` is *not* a read.  ``--spider`` performs a HEAD-like
    check without saving; ``-O /dev/null`` and ``-O -`` discard or stream the
    body.  A log file, cookie jar, WARC output, directory prefix, or POST body
    makes the call mutating.
    """
    target: str | None = None
    spider = False
    index = 0
    while index < len(args):
        argument = args[index]
        if argument == "--":
            break
        if argument.startswith("--"):
            name, separator, inline = argument.partition("=")
            if name in _WGET_MUTATING_LONG:
                return False
            if name == "--spider":
                spider = True
                index += 1
                continue
            if name == "--output-document":
                target, index = _option_value(
                    args, index, inline if separator else None
                )
                continue
            index += 1
            continue
        if argument.startswith("-") and len(argument) > 1:
            position = 1
            while position < len(argument):
                option = argument[position]
                if option == "O":
                    target, index = _option_value(
                        args, index, argument[position + 1:] or None
                    )
                    break
                if option in {"o", "a"}:
                    # wget's lowercase -o/-a are log files, not output sinks;
                    # discarding the log keeps the call a read.
                    value, index = _option_value(
                        args, index, argument[position + 1:] or None
                    )
                    if not _safe_output_target(value):
                        return False
                    break
                if option == "P":
                    return False
                if option == "e":
                    # ``-e`` accepts arbitrary wgetrc commands, including
                    # output_document/directory_prefix, so it is opaque.
                    return False
                if option in {"t", "T", "w"}:
                    _, index = _option_value(
                        args, index, argument[position + 1:] or None
                    )
                    break
                position += 1
            else:
                index += 1
            continue
        index += 1
    if spider:
        # A spider probe saves nothing; an explicit output file would still be
        # a write if this wget build honours it, so require a discard sink.
        return target is None or _safe_output_target(target)
    return _safe_output_target(target)


def _split_top_level(command: str) -> tuple[list[str], bool, bool]:
    """Split a shell line into simple-command segments.

    Returns ``(segments, writes_file, background)``.  Splits on unquoted ``;``,
    ``&&``, ``||``, ``|``, newlines and a backgrounding ``&``.  ``writes_file``
    is true when the line contains a file redirection, a command substitution,
    or a process substitution.  ``background`` is true when any unquoted ``&``
    actually backgrounds a job — a quoted or backslash-escaped ``&`` is a
    literal word, and ``&&``, ``>&``, ``&>`` are not backgrounding.
    """
    segments: list[str] = []
    current: list[str] = []
    writes_file = False
    background = False
    index = 0
    length = len(command)
    quote: str | None = None
    while index < length:
        char = command[index]
        if quote is not None:
            current.append(char)
            if (
                quote == '"'
                and (char == "`" or command.startswith("$(", index))
            ):
                # Substitutions run even inside double quotes; single quotes are literal.
                writes_file = True
            if char == "\\" and quote == '"' and index + 1 < length:
                current.append(command[index + 1])
                index += 2
                continue
            if char == quote:
                quote = None
            index += 1
            continue
        if char in ("'", '"'):
            quote = char
            current.append(char)
            index += 1
            continue
        if char == "\\" and index + 1 < length:
            current.extend((char, command[index + 1]))
            index += 2
            continue
        if char == "`" or command.startswith(("$(", "<(", ">("), index):
            # Command/process substitution can run anything, including writes.
            writes_file = True
            current.append(char)
            index += 1
            continue
        if char == ">":
            writes_file = writes_file or _redirect_writes_file(command, index)
            current.append(char)
            index += 1
            continue
        if char == "&":
            if command.startswith("&&", index):
                segments.append("".join(current))
                current = []
                index += 2
                continue
            # ``>&2`` / ``2>&1`` duplicate a descriptor and ``&>file`` is a
            # redirection; any other ``&`` backgrounds the preceding command.
            # It must both split the line like ``;`` and mark the whole line
            # mutating: the job survives after this call returns.
            if (index > 0 and command[index - 1] in "<>") or (
                index + 1 < length and command[index + 1] == ">"
            ):
                current.append(char)
                index += 1
                continue
            background = True
            segments.append("".join(current))
            current = []
            index += 1
            continue
        if char == "|" and command.startswith("||", index):
            segments.append("".join(current))
            current = []
            index += 2
            continue
        if char == "|" and index > 0 and command[index - 1] == ">":
            # ``>| file`` is a clobbering redirect, not a pipe.
            current.append(char)
            index += 1
            continue
        if char in (";", "|", "\n"):
            segments.append("".join(current))
            current = []
            index += 1
            continue
        current.append(char)
        index += 1
    segments.append("".join(current))
    return [segment.strip() for segment in segments if segment.strip()], writes_file, background


def _redirection_target(command: str, index: int) -> str:
    """Read the target word of a ``>`` redirection starting at *index*."""
    cursor = index + 1
    if cursor < len(command) and command[cursor] == ">":
        cursor += 1
    # ``>| file`` is zsh's explicit clobber; it still writes a file.
    if cursor < len(command) and command[cursor] == "|":
        cursor += 1
    if cursor < len(command) and command[cursor] == "&":
        cursor += 1
        if cursor < len(command) and (command[cursor].isdigit() or command[cursor] == "-"):
            return "&dup"
    while cursor < len(command) and command[cursor] in " \t":
        cursor += 1
    if cursor >= len(command):
        return ""
    if command[cursor] in ("'", '"'):
        quote = command[cursor]
        cursor += 1
        start = cursor
        while cursor < len(command) and command[cursor] != quote:
            cursor += 1
        return command[start:cursor]
    start = cursor
    while cursor < len(command) and not command[cursor].isspace() and command[cursor] not in ";|&<>":
        cursor += 1
    return command[start:cursor]


def _redirect_writes_file(command: str, index: int) -> bool:
    """True when the ``>`` at *index* writes somewhere other than ``/dev/null``."""
    target = _redirection_target(command, index)
    # ``2>&1`` duplicates a descriptor: no file is changed.  An empty target
    # is a malformed redirect, which still must not be treated as a proven read.
    if target == "&dup":
        return False
    return target not in ("/dev/null", "-")


def _strip_wrappers(words: list[str]) -> list[str]:
    """Drop leading environment assignments and transparent command wrappers."""
    while words:
        first = words[0]
        if re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", first):
            words = words[1:]
            continue
        executable = Path(first).name
        if executable in {"env", "command"}:
            words = words[1:]
            while words and words[0].startswith("-"):
                words = words[1:]
            continue
        break
    return words


def _git_read_only(args: list[str]) -> bool:
    """True for git subcommands that only inspect the repository."""
    subcommand = None
    rest: list[str] = []
    index = 0
    while index < len(args):
        argument = args[index]
        if argument in {"-C", "-c", "--git-dir", "--work-tree", "--namespace"}:
            index += 2
            continue
        if argument.startswith("-"):
            index += 1
            continue
        subcommand = argument
        rest = args[index + 1:]
        break
    if subcommand not in _READ_ONLY_GIT_SUBCOMMANDS:
        return False
    # Output/pager flags make an otherwise read-only git command write a file or
    # execute a program the classifier cannot inspect.
    if any(
        argument.startswith("--output") or argument.startswith("--open-files-in-pager")
        for argument in rest
    ):
        return False
    positionals = [item for item in rest if not item.startswith("-")]
    listing_flags = {
        "-l", "--list", "--contains", "--no-contains", "--merged", "--no-merged",
        "--points-at", "--sort", "--format", "--column", "--omit-empty",
    }
    if subcommand in {"branch", "tag"}:
        # ``git branch`` / ``git tag`` list by default; any positional creates,
        # renames, or deletes — unless an explicit listing flag is present.
        if any(item in listing_flags for item in rest):
            return True
        return not positionals
    if subcommand == "remote":
        if not rest:
            return True
        return rest[0] in {"-v", "--verbose", "show", "get-url"}
    if subcommand == "config":
        if any(item in {"--get", "--get-all", "--list", "-l", "--show-origin"} for item in rest):
            return True
        return len(positionals) <= 1
    if subcommand == "stash":
        return not rest or rest[0] in {"list", "show"}
    if subcommand == "worktree":
        return not rest or rest[0] == "list"
    return True


def _find_read_only(args: list[str]) -> bool:
    return not any(argument in _MUTATING_FIND_FLAGS for argument in args)


def _sed_read_only(args: list[str]) -> bool:
    """``sed`` may not edit in place or run write/execute commands."""
    if any(
        argument == "-i"
        or argument.startswith("-i")
        or argument.startswith("--in-place")
        for argument in args
    ):
        return False
    script = next((argument for argument in args if not argument.startswith("-")), "")
    # ``w file`` writes, ``e command`` executes; ``r file`` only reads.
    return re.search(r"(?:^|[;\n{}])\s*(?:\d+(?:,\d+)?)?\s*[weWE]\s", script) is None


def _flag_allows_read_only(executable: str, args: list[str]) -> bool:
    forbidden = _MUTATING_FLAGS.get(executable, frozenset())
    return not any(argument in forbidden or argument.startswith(tuple(f + "=" for f in forbidden if f.startswith("--"))) for argument in args)


def _defaults_read_only(args: list[str]) -> bool:
    return bool(args) and args[0] in {"read", "read-type", "domains", "find", "-read"}


def _plutil_read_only(args: list[str]) -> bool:
    return "-p" in args or any(argument.startswith("-p") for argument in args)


def _launchctl_read_only(args: list[str]) -> bool:
    return bool(args) and args[0] in {"list", "print", "blame", "dumpstate"}


def _brew_read_only(args: list[str]) -> bool:
    return bool(args) and args[0] in {"list", "info", "search", "config", "--version", "-v"}


def _scutil_read_only(args: list[str]) -> bool:
    """``scutil`` only queries SystemConfiguration; ``--set``/``--renew`` write."""
    if not args:
        # No operands opens the interactive dynamic-store editor, whose ``set``
        # command changes state.
        return False
    if any(
        argument in _SCUTIL_MUTATING_FLAGS or argument.startswith("--set=")
        for argument in args
    ):
        return False
    if any(argument in _SCUTIL_READ_FLAGS for argument in args):
        return True
    # ``scutil -q <key>`` asks for one dynamic-store key quietly.  The bare
    # ``-q`` flag is rejected by macOS today; either way it cannot write.
    return args[0] == "-q" and len(args) >= 2 and not any(
        argument.startswith("-") for argument in args[1:]
    )


def _osascript_script_read_only(script: str) -> bool:
    """True for an AppleScript statement that only reads (a ``get`` verb)."""
    normalized = re.sub(r"\s+", " ", script).strip().lower()
    if not re.search(r"\bget\b", normalized):
        return False
    if any(phrase in normalized for phrase in _OSASCRIPT_MUTATING_PHRASES):
        return False
    words = set(re.findall(r"[a-z]+", normalized))
    return not (words & _OSASCRIPT_MUTATING_WORDS)


def _osascript_read_only(args: list[str]) -> bool:
    """``osascript`` is read-only only for inline ``-e`` scripts that just ``get``.

    A program file and standard input are opaque (the classifier never touches
    the filesystem), ``-i`` opens an interactive shell, and a non-AppleScript
    language (JXA) can reach arbitrary APIs, so all of those stay mutating.
    """
    if not args:
        return False
    scripts: list[str] = []
    index = 0
    while index < len(args):
        argument = args[index]
        if argument == "-e":
            if index + 1 >= len(args) or not args[index + 1].strip():
                return False
            scripts.append(args[index + 1])
            index += 2
            continue
        if argument == "-l":
            if index + 1 >= len(args):
                return False
            if args[index + 1].strip().lower() != "applescript":
                return False
            index += 2
            continue
        if argument == "-s":
            # Output-style flags only affect formatting.
            if index + 1 >= len(args):
                return False
            index += 2
            continue
        # ``-i`` (interactive), ``-`` (stdin) and a program file are all
        # uninspectable or stateful.
        return False
    return bool(scripts) and all(_osascript_script_read_only(script) for script in scripts)


def _top_read_only(args: list[str]) -> bool:
    """``top`` is bounded only with ``-l <positive samples>`` (one-shot summary).

    Without ``-l`` top runs its interactive display until the user quits, which
    is not a bounded read.  ``-l 0`` samples forever.
    """
    samples: str | None = None
    index = 0
    while index < len(args):
        argument = args[index]
        if argument == "-l":
            if index + 1 >= len(args):
                return False
            samples = args[index + 1]
            index += 2
            continue
        if argument.startswith("-l") and len(argument) > 2:
            samples = argument[2:]
        index += 1
    if samples is None:
        return False
    try:
        return int(samples) > 0
    except ValueError:
        return False


def _segment_is_read_only(segment: str) -> bool:
    try:
        words = shlex.split(segment, comments=False, posix=True)
    except ValueError:
        return False
    words = _strip_wrappers(words)
    if not words:
        return True
    executable = Path(words[0]).name
    args = words[1:]
    if executable in _BACKGROUND_EXECUTABLES:
        # ``nohup``/``setsid``/``caffeinate``/``disown`` keep or hand off a
        # process; even a wrapped ``ls`` is not a bounded read.
        return False
    if executable == "git":
        return _git_read_only(args)
    if executable == "curl":
        return _curl_read_only(args)
    if executable == "wget":
        return _wget_read_only(args)
    if executable == "find":
        return _find_read_only(args)
    if executable == "sed":
        return _sed_read_only(args)
    if executable == "defaults":
        return _defaults_read_only(args)
    if executable == "plutil":
        return _plutil_read_only(args)
    if executable == "launchctl":
        return _launchctl_read_only(args)
    if executable == "brew":
        return _brew_read_only(args)
    if executable == "scutil":
        return _scutil_read_only(args)
    if executable == "osascript":
        return _osascript_read_only(args)
    if executable == "top":
        return _top_read_only(args)
    if executable not in _READ_ONLY_COMMANDS:
        return False
    if executable == "hostname" and any(not item.startswith("-") for item in args):
        return False
    if not _flag_allows_read_only(executable, args):
        return False
    return True


def classify_terminal_command(command: str) -> TerminalCommandClass:
    """Classify one shell command as read-only or mutating.

    Empty or unparseable input is mutating: the caller must not run something
    it could not inspect.
    """
    if not isinstance(command, str) or not command.strip() or "\x00" in command:
        return TerminalCommandClass.MUTATING
    segments, writes_file, background = _split_top_level(command)
    if writes_file or background or not segments:
        return TerminalCommandClass.MUTATING
    if all(_segment_is_read_only(segment) for segment in segments):
        return TerminalCommandClass.READ_ONLY
    return TerminalCommandClass.MUTATING


def is_read_only_command(command: str) -> bool:
    """True only when every part of the command provably only reads."""
    return classify_terminal_command(command) is TerminalCommandClass.READ_ONLY


def command_requires_approval(command: str) -> bool:
    """True when the command must be confirmed in the Prism window."""
    return not is_read_only_command(command)
