"""Prism's SSH tool: run one command on a host declared in ``~/.ssh/config``.

Scope is deliberately narrow:

* a target must be a concrete ``Host`` alias from the user's own SSH config —
  ``user@address`` strings, wildcard patterns and values starting with ``-`` are
  refused, so a call cannot smuggle options into the ``ssh`` argv;
* every call runs with ``BatchMode=yes`` (no password prompts),
  ``StrictHostKeyChecking=yes`` and ``PasswordAuthentication=no``: only keys or
  an agent work, and an unknown host key fails instead of being accepted;
* passwords never appear in an argument: a command mentioning ``password=``,
  ``--password`` or ``sshpass`` is rejected before ssh is started;
* read-only commands (an explicit allowlist, no shell chaining) run directly;
  anything else needs ``confirm=true`` plus a live Prism approval card.

Transport failures are mapped to stable codes (``host_not_found``,
``auth_failed``, ``timeout`` for the three contract errors, plus
``ssh_host_key_unverified``/``ssh_connection_refused``/... for the rest) with
Russian text from the shared ops table; a remote command's own non-zero exit is
a normal result, not a tool failure.
"""

from __future__ import annotations

import os
import re
import shlex
import shutil
import time
from pathlib import Path
from typing import Any

from tools import prism_ops_common as ops
from tools.registry import registry

DEFAULT_TIMEOUT = 30
MAX_TIMEOUT = 600
MAX_COMMAND_CHARS = 8000
MAX_HOSTS = 500
MAX_OUTPUT_LINES = 400
MAX_ERROR_LINES = 120
_SSH_FALLBACKS = ("/usr/bin/ssh", "/bin/ssh", "/usr/local/bin/ssh")

_MESSAGES: dict[str, str] = {
    "ssh_action_invalid": (
        "Неизвестное действие «{action}» для ssh_control. Доступны: list, run."
    ),
    "ssh_unavailable": (
        "SSH-клиент не найден на этом компьютере; подключение к удалённым хостам недоступно"
    ),
    "ssh_config_unreadable": "Не удалось прочитать ~/.ssh/config: {detail}",
    "ssh_host_required": "Укажите хост: точный алиас из ~/.ssh/config",
    "ssh_host_invalid": (
        "Недопустимый хост «{host}». Укажите алиас из ~/.ssh/config без пробелов, «@», «/» "
        "и без ведущего дефиса"
    ),
    "host_not_found": (
        "Хост «{host}» не найден среди алиасов ~/.ssh/config. Доступные хосты: {known}"
    ),
    "ssh_host_wildcard": (
        "Шаблон «{host}» не является конкретным хостом: выберите именованный алиас из ~/.ssh/config"
    ),
    "ssh_command_required": "Укажите команду для выполнения на удалённом хосте",
    "ssh_command_invalid": "Команда содержит недопустимый нулевой символ",
    "ssh_command_too_long": "Команда длиннее {limit} символов; сократите её",
    "ssh_password_in_arguments": (
        "Пароль нельзя передавать в аргументах ({match}). Используйте SSH-ключ или ssh-agent; "
        "команда не выполнена"
    ),
    "ssh_timeout_invalid": "Параметр timeout должен быть целым числом от 1 до {maximum} секунд",
    "timeout": (
        "SSH-команда не завершилась за {seconds} с; соединение прервано"
    ),
    "auth_failed": (
        "Не удалось войти на хост «{host}»: сервер отклонил ключ. Проверьте ключ, ssh-agent "
        "и разрешённые методы входа (пароли отключены)"
    ),
    "ssh_host_key_unverified": (
        "Ключ хоста «{host}» отсутствует в known_hosts или не совпадает. Подключитесь один раз "
        "вручную через ssh, чтобы проверить и принять ключ"
    ),
    "ssh_host_unresolvable": "Не удалось разрешить имя хоста «{host}»: проверьте HostName в ~/.ssh/config",
    "ssh_connection_refused": "Хост «{host}» отклонил соединение: SSH-сервер не запущен или порт закрыт",
    "ssh_connection_failed": "Соединение с хостом «{host}» не установлено: {detail}",
    "ssh_permission_denied": "Недостаточно прав для запуска SSH-клиента",
}
ops.OPS_MESSAGES.update(_MESSAGES)

#: Hints that ssh itself failed (exit 255), never a remote command's own error.
_TRANSPORT_HINTS: tuple[tuple[str, str], ...] = (
    ("permission denied (publickey", "auth_failed"),
    ("permission denied (keyboard-interactive", "auth_failed"),
    ("too many authentication failures", "auth_failed"),
    ("no supported authentication methods", "auth_failed"),
    ("host key verification failed", "ssh_host_key_unverified"),
    ("remote host identification has changed", "ssh_host_key_unverified"),
    ("could not resolve hostname", "ssh_host_unresolvable"),
    ("name or service not known", "ssh_host_unresolvable"),
    ("connection refused", "ssh_connection_refused"),
    ("connection timed out", "timeout"),
    ("operation timed out", "timeout"),
    ("no route to host", "ssh_connection_failed"),
    ("network is unreachable", "ssh_connection_failed"),
    ("kex_exchange_identification", "ssh_connection_failed"),
    ("connection closed by", "ssh_connection_failed"),
    ("broken pipe", "ssh_connection_failed"),
)

#: Commands that only read state and are safe with arbitrary flags.
_READ_ONLY_COMMANDS = frozenset({
    "ls", "pwd", "whoami", "id", "uname", "uptime", "df", "du", "free", "ps",
    "cat", "head", "tail", "wc", "stat", "file", "date", "echo", "printf",
    "printenv", "dig", "nslookup", "host", "ping", "traceroute", "ping6",
    "traceroute6", "netstat", "ss", "lsof", "nproc", "lscpu", "lsblk", "dmesg",
    "journalctl", "grep", "egrep", "fgrep", "sha256sum", "shasum", "md5sum",
    "cksum", "which", "whereis", "type", "locale", "getconf", "vmstat", "iostat",
    "sw_vers", "system_profiler", "who", "w",
})
#: Commands that are read-only only without arguments (a bare invocation lists).
_READ_ONLY_BARE = frozenset({"hostname", "mount", "ifconfig", "env"})
#: Commands whose first argument must be one of the listed read-only subcommands.
_READ_ONLY_SUBCOMMANDS: dict[str, frozenset[str]] = {
    "systemctl": frozenset({
        "status", "is-active", "is-enabled", "is-failed", "list-units",
        "list-timers", "list-sockets", "show", "cat", "help",
    }),
    "service": frozenset({"status", "--status-all"}),
    "docker": frozenset({"ps", "images", "logs", "inspect", "version", "info"}),
    "podman": frozenset({"ps", "images", "logs", "inspect", "version", "info"}),
    "kubectl": frozenset({"get", "describe", "logs", "top", "version", "api-resources", "explain"}),
    "launchctl": frozenset({"list", "print", "blame"}),
    "brew": frozenset({"list", "info", "outdated", "--version"}),
    "npm": frozenset({"list", "ls", "view", "--version"}),
    "git": frozenset({"status", "log", "diff", "show", "rev-parse", "describe", "blame"}),
    "tailscale": frozenset({"status", "ip", "version"}),
}
#: Flags that turn an otherwise read-only command into a mutation.
_MUTATING_FLAGS = (
    "--delete", "-delete", "-exec", "-execdir", "-ok", "-okdir",
    "--remove-source-files", "--output", "--vacuum-size", "--vacuum-time",
    "--vacuum-files", "--rotate", "--flush", "--sync", "--setup-keys",
)
#: Per-command flags that mutate despite the command being on the read-only list.
_COMMAND_MUTATING_FLAGS: dict[str, tuple[str, ...]] = {
    "date": ("-s", "--set"),
    "dmesg": ("-c", "-C", "--clear", "--read-clear"),
    "ping": ("-f",),
}
_SH_CANDIDATES = (";", "&&", "||", "|", ">", "<", "`", "$(", "\n", "\r")
_ENV_ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_PASSWORD_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?i)\b(?:password|passwd|passphrase)\s*=\s*\S"), "password=..."),
    (re.compile(r"(?i)(?:^|\s)--?password(?:=|\s+)\S"), "--password ..."),
    (re.compile(r"(?i)(?:^|\s)SSHPASS\s*=\s*\S"), "SSHPASS=..."),
    (re.compile(r"(?i)\b(?:PGPASSWORD|MYSQL_PWD|REDISCLI_AUTH)\s*=\s*\S"), "PGPASSWORD=..."),
    (re.compile(r"(?i)(?:^|\s)sshpass(?:\s|$)"), "sshpass"),
    (re.compile(r"(?i)\b(?:mysql|mysqldump|mariadb)\b[^|;&]*\s-p\S+"), "mysql -p<пароль>"),
)
_WRAPPERS = frozenset({"sudo", "doas", "su", "pkexec"})
_PATTERN_CHARS = frozenset("*?!")

_SCHEMA = {
    "name": "ssh_control",
    "description": (
        "Run a command on a remote server declared in ~/.ssh/config. list shows the configured "
        "Host aliases (hostname, user, port, identity file); run executes ONE command on an exact "
        "alias (never user@address or a wildcard). Every call uses BatchMode=yes, "
        "PasswordAuthentication=no and StrictHostKeyChecking=yes, so only keys/agent work and an "
        "unknown host key is refused. Passwords in arguments are rejected. Read-only commands "
        "(ls, df, systemctl status, docker ps, git log, ... with no shell chaining) run directly; "
        "any other command needs confirm=true plus a Prism approval card. Host, auth and timeout "
        "failures return coded Russian errors (host_not_found, auth_failed, timeout)."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["list", "run"],
                "description": "list: configured hosts. run: one remote command.",
            },
            "host": {
                "type": "string",
                "description": "run: exact Host alias from ~/.ssh/config, e.g. web-1.",
            },
            "command": {
                "type": "string",
                "description": (
                    "run: command line passed to the remote shell as a single argument, "
                    f"max {MAX_COMMAND_CHARS} characters."
                ),
            },
            "timeout": {
                "type": "integer",
                "minimum": 1,
                "maximum": MAX_TIMEOUT,
                "default": DEFAULT_TIMEOUT,
                "description": "run: whole-call timeout in seconds.",
            },
            "confirm": {
                "type": "boolean",
                "default": False,
                "description": (
                    "run: required for a command that is not read-only; the Prism approval card "
                    "is the second gate."
                ),
            },
            "filter": {
                "type": "string",
                "description": "list: case-insensitive substring of the alias.",
            },
        },
        "required": ["action"],
        "additionalProperties": False,
    },
}


# ---------------------------------------------------------------------------
# ~/.ssh/config
# ---------------------------------------------------------------------------


def _config_path() -> Path:
    return Path.home() / ".ssh" / "config"


def _unquote(value: str) -> str:
    text = str(value or "").strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in {"'", '"'}:
        return text[1:-1]
    return text


def _split_patterns(value: str) -> list[str]:
    return [token for token in (_unquote(item) for item in value.split()) if token]


def _strip_comment(line: str) -> str:
    """Drop a trailing ``# ...`` comment that is separated by whitespace."""
    marker = line.find(" #")
    return line[:marker].rstrip() if marker != -1 else line


def _parse_config_text(text: str, source: Path) -> tuple[dict[str, dict[str, Any]], list[str]]:
    """Parse one config file into alias -> settings, plus its Include patterns."""
    hosts: dict[str, dict[str, Any]] = {}
    includes: list[str] = []
    block: dict[str, str] = {}
    patterns: list[str] | None = None
    defaults: dict[str, str] = {}

    def flush() -> None:
        if not patterns:
            return
        for alias in patterns:
            entry = hosts.setdefault(
                alias,
                {"alias": alias, "source": str(source), "settings": {}},
            )
            for key, value in defaults.items():
                entry["settings"].setdefault(key, value)
            for key, value in block.items():
                entry["settings"].setdefault(key, value)

    for raw in text.splitlines():
        line = _strip_comment(raw.strip())
        if not line or line.startswith("#"):
            continue
        parts = line.split(None, 1)
        keyword = parts[0].lower()
        value = parts[1].strip() if len(parts) > 1 else ""
        if keyword == "host":
            flush()
            patterns = _split_patterns(value) or None
            block = {}
        elif keyword == "match":
            flush()
            patterns = None
            block = {}
        elif keyword == "include":
            flush()
            patterns = None
            block = {}
            includes.extend(_split_patterns(value))
        elif patterns is None and not block:
            # Global directives before the first Host apply as defaults.
            if keyword in {"hostname", "user", "port", "identityfile", "proxyjump"}:
                defaults.setdefault(keyword, _unquote(value))
        elif patterns is not None:
            if keyword in {"hostname", "user", "port", "identityfile", "proxyjump"}:
                block.setdefault(keyword, _unquote(value))
    flush()
    return hosts, includes


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        raise ops.OpsError(
            "ssh_config_unreadable", detail=f"{type(exc).__name__}: {exc}"
        ) from exc


def _expand_include(pattern: str, base: Path) -> list[Path]:
    import glob

    expanded = os.path.expanduser(pattern)
    if not os.path.isabs(expanded):
        expanded = str(base / expanded)
    return [Path(item) for item in sorted(glob.glob(expanded)) if Path(item).is_file()]


def load_ssh_hosts() -> dict[str, Any]:
    """All Host aliases from ~/.ssh/config, following Include one level deep."""
    path = _config_path()
    if not path.exists():
        return {"path": str(path), "exists": False, "hosts": []}
    files: list[Path] = [path]
    seen = {path.resolve()}
    merged: dict[str, dict[str, Any]] = {}
    includes: list[str] = []
    for index, current in enumerate(files):
        text = _read_text(current)
        hosts, found = _parse_config_text(text, current)
        includes.extend(found)
        for alias, entry in hosts.items():
            if alias in merged:
                for key, value in entry["settings"].items():
                    merged[alias]["settings"].setdefault(key, value)
            else:
                merged[alias] = entry
        if index == 0 and len(files) < 8:
            for pattern in includes:
                for candidate in _expand_include(pattern, current.parent):
                    resolved = candidate.resolve()
                    if resolved in seen:
                        continue
                    seen.add(resolved)
                    files.append(candidate)
    wildcard_defaults = merged.get("*", {}).get("settings", {})
    rows: list[dict[str, Any]] = []
    for alias in sorted(merged, key=str.casefold):
        settings = dict(merged[alias]["settings"])
        for key, value in wildcard_defaults.items():
            settings.setdefault(key, value)
        wildcard = any(char in alias for char in _PATTERN_CHARS)
        port_text = str(settings.get("port") or "")
        rows.append(
            {
                "alias": alias,
                "hostname": settings.get("hostname"),
                "user": settings.get("user"),
                "port": int(port_text) if port_text.isdigit() else None,
                "identity_file": settings.get("identityfile"),
                "proxy_jump": settings.get("proxyjump"),
                "selectable": not wildcard,
                "source": merged[alias]["source"],
            }
        )
    return {"path": str(path), "exists": True, "hosts": rows}


# ---------------------------------------------------------------------------
# command classification
# ---------------------------------------------------------------------------


def _find_password_argument(command: str) -> str | None:
    for pattern, label in _PASSWORD_PATTERNS:
        if pattern.search(command):
            return label
    return None


def _reject_password_arguments(command: str) -> None:
    match = _find_password_argument(command)
    if match is not None:
        raise ops.OpsError("ssh_password_in_arguments", match=match)


def _command_words(command: str) -> list[str] | None:
    try:
        return shlex.split(command, posix=True)
    except ValueError:
        return None


def _classify_command(command: str) -> tuple[bool, str]:
    """Return ``(read_only, reason)``; anything uncertain is treated as mutating."""
    if any(token in command for token in _SH_CANDIDATES):
        return False, "shell_metacharacter"
    words = _command_words(command)
    if not words:
        return False, "unparsable"
    index = 0
    while index < len(words) and _ENV_ASSIGNMENT.match(words[index]):
        index += 1
    if index >= len(words):
        return False, "no_command"
    executable = Path(words[index]).name
    if executable in _WRAPPERS:
        return False, "privilege_wrapper"
    rest = words[index + 1:]
    lowered = [item.casefold() for item in rest]

    def _matches(flag: str) -> bool:
        flag = flag.casefold()
        return any(token == flag or token.startswith(f"{flag}=") for token in lowered)

    if any(_matches(flag) for flag in _MUTATING_FLAGS):
        return False, "mutating_flag"
    if any(_matches(flag) for flag in _COMMAND_MUTATING_FLAGS.get(executable, ())):
        return False, "mutating_flag"
    if executable == "date" and any(not item.startswith(("-", "+")) for item in rest):
        # BSD date treats a positional argument as a new system time.
        return False, "arguments_mutate"
    if executable in _READ_ONLY_BARE:
        return (True, "read_only") if not rest else (False, "arguments_mutate")
    allowed = _READ_ONLY_SUBCOMMANDS.get(executable)
    if allowed is not None:
        if not rest:
            return False, "missing_subcommand"
        return (True, "read_only") if rest[0].casefold() in allowed else (False, "mutating_subcommand")
    if executable in _READ_ONLY_COMMANDS:
        return True, "read_only"
    return False, "unknown_command"


# ---------------------------------------------------------------------------
# ssh invocation
# ---------------------------------------------------------------------------


def _ssh_binary() -> str:
    found = shutil.which("ssh")
    if found:
        return found
    for candidate in _SSH_FALLBACKS:
        if os.path.exists(candidate):
            return candidate
    raise ops.OpsError("ssh_unavailable")


def _known_aliases(hosts: list[dict[str, Any]]) -> str:
    names = [item["alias"] for item in hosts if item["selectable"]]
    if not names:
        return "нет именованных хостов"
    shown = ", ".join(names[:10])
    return shown + (f" и ещё {len(names) - 10}" if len(names) > 10 else "")


def _resolve_host(raw: Any) -> tuple[dict[str, Any], dict[str, Any]]:
    name = str(raw or "").strip()
    if not name:
        raise ops.OpsError("ssh_host_required")
    if (
        len(name) > 200
        or any(char.isspace() for char in name)
        or any(char in name for char in "@/\\")
        or name.startswith("-")
    ):
        raise ops.OpsError("ssh_host_invalid", host=name[:120])
    config = load_ssh_hosts()
    hosts = config["hosts"]
    if not config["exists"]:
        raise ops.OpsError("host_not_found", host=name, known="файл ~/.ssh/config не найден")
    for entry in hosts:
        if entry["alias"].casefold() != name.casefold():
            continue
        if not entry["selectable"]:
            raise ops.OpsError("ssh_host_wildcard", host=entry["alias"])
        return entry, config
    raise ops.OpsError("host_not_found", host=name, known=_known_aliases(hosts))


def _validate_command(raw: Any) -> str:
    command = str(raw or "").strip()
    if not command:
        raise ops.OpsError("ssh_command_required")
    if "\x00" in command:
        raise ops.OpsError("ssh_command_invalid")
    if len(command) > MAX_COMMAND_CHARS:
        raise ops.OpsError("ssh_command_too_long", limit=MAX_COMMAND_CHARS)
    _reject_password_arguments(command)
    return command


def _classify_transport_failure(host: str, stderr: str) -> ops.OpsError:
    lowered = stderr.casefold()
    lines = stderr.strip().splitlines()
    detail = lines[-1] if lines else "ssh завершился с кодом 255"
    for hint, code in _TRANSPORT_HINTS:
        if hint in lowered:
            return ops.OpsError(code, host=host, detail=detail)
    return ops.OpsError("ssh_connection_failed", host=host, detail=detail)


def _run_remote(host: str, command: str, timeout: int) -> dict[str, Any]:
    binary = _ssh_binary()
    connect_timeout = min(10, timeout)
    argv = [
        binary,
        "-T",
        "-o", "BatchMode=yes",
        "-o", "PasswordAuthentication=no",
        "-o", "KbdInteractiveAuthentication=no",
        "-o", "StrictHostKeyChecking=yes",
        "-o", f"ConnectTimeout={connect_timeout}",
        "-o", "LogLevel=ERROR",
        "-o", "RequestTTY=no",
        host,
        command,
    ]
    started = time.monotonic()
    try:
        result = ops.run_command(argv, timeout=timeout)
    except ops.OpsError as exc:
        if exc.code == "command_timeout":
            raise ops.OpsError("timeout", seconds=timeout) from exc
        if exc.code == "command_not_found":
            raise ops.OpsError("ssh_unavailable") from exc
        if exc.code == "permission_denied":
            raise ops.OpsError("ssh_permission_denied", detail=exc.detail) from exc
        raise
    elapsed_ms = int((time.monotonic() - started) * 1000)
    stdout = result.stdout or ""
    stderr = result.stderr or ""
    if result.returncode == 255:
        raise _classify_transport_failure(host, stderr)
    out, out_cut = ops.clip_text(stdout, max_lines=MAX_OUTPUT_LINES)
    err, err_cut = ops.clip_text(stderr, max_lines=MAX_ERROR_LINES, max_chars=40_000)
    payload: dict[str, Any] = {
        "host": host,
        "command": command,
        "command_argv": argv[1:],
        "returncode": int(result.returncode),
        "failed": result.returncode != 0,
        "stdout": out,
        "stderr": err,
        "stdout_truncated": out_cut,
        "stderr_truncated": err_cut,
        "duration_ms": elapsed_ms,
        "timeout_seconds": timeout,
    }
    if result.returncode != 0:
        payload["note"] = (
            f"Удалённая команда завершилась с кодом {result.returncode}; "
            "это результат команды, а не сбой SSH-соединения"
        )
    return payload


# ---------------------------------------------------------------------------
# actions
# ---------------------------------------------------------------------------


def _list(filter_text: str) -> dict[str, Any]:
    config = load_ssh_hosts()
    hosts = config["hosts"]
    needle = filter_text.casefold()
    if needle:
        hosts = [item for item in hosts if needle in item["alias"].casefold()]
    total = len(hosts)
    limited = hosts[:MAX_HOSTS]
    return {
        "action": "list",
        "config_path": config["path"],
        "config_exists": config["exists"],
        "total": total,
        "returned": len(limited),
        "truncated": total > len(limited),
        "filter": filter_text or None,
        "hosts": limited,
    }


def _run(host: Any, command: Any, timeout: Any, confirm: Any) -> dict[str, Any] | str:
    entry, _config = _resolve_host(host)
    text = _validate_command(command)
    seconds = ops.as_int(
        timeout, field="timeout", minimum=1, maximum=MAX_TIMEOUT, code="ssh_timeout_invalid"
    )
    read_only, reason = _classify_command(text)
    confirmed = False
    if not read_only:
        refusal = ops.require_confirmation(
            "ssh_control",
            {
                "action": "run",
                "host": entry["alias"],
                "command": text,
                "timeout": seconds,
                "classification": reason,
            },
            confirm=confirm,
            subject=f"команда на хосте {entry['alias']}",
            description=(
                "Команда не распознана как безопасная только для чтения: она может изменить "
                f"состояние удалённого хоста {entry['hostname'] or entry['alias']}. "
                "Проверьте её текст и подтвердите выполнение."
            ),
        )
        if refusal is not None:
            return refusal
        confirmed = True
    result = _run_remote(entry["alias"], text, seconds)
    result.update(
        {
            "action": "run",
            "read_only": read_only,
            "classification": reason,
            "confirmed": confirmed,
            "resolved": {
                "hostname": entry["hostname"],
                "user": entry["user"],
                "port": entry["port"],
            },
        }
    )
    return result


def ssh_control_tool(
    action: str,
    *,
    host: str = "",
    command: str = "",
    timeout: Any = DEFAULT_TIMEOUT,
    confirm: Any = False,
    filter_text: str = "",
) -> str:
    """Run one SSH action and return the shared ops JSON envelope."""
    try:
        name = str(action or "").strip().lower()
        if name == "list":
            return ops.ok_result(**_list(str(filter_text or "").strip()[:120]))
        if name == "run":
            result = _run(host, command, timeout, confirm)
            if isinstance(result, str):
                return result
            return ops.ok_result(**result)
        raise ops.OpsError("ssh_action_invalid", action=str(action))
    except ops.OpsError as exc:
        return ops.error_from(exc)
    except Exception as exc:  # noqa: BLE001 - a tool call must always return its JSON envelope
        return ops.error_result("internal_error", detail=f"{type(exc).__name__}: {exc}")


def _handle_ssh_control(args: dict[str, Any], **_: Any) -> str:
    return ssh_control_tool(
        args.get("action", ""),
        host=args.get("host", ""),
        command=args.get("command", ""),
        timeout=args.get("timeout", DEFAULT_TIMEOUT),
        confirm=args.get("confirm", False),
        filter_text=args.get("filter", ""),
    )


registry.register(
    name="ssh_control",
    toolset="prism_system",
    schema=_SCHEMA,
    handler=_handle_ssh_control,
    description=(
        "List ~/.ssh/config Host aliases and run one command on an exact alias with BatchMode, "
        "strict host-key checking and confirmation for mutating commands."
    ),
    emoji="🔐",
)
