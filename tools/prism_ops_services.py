"""Prism's launchd user-service tool: list, inspect, start and stop GUI jobs.

Scope is deliberately narrow:

* only the caller's own ``gui/<uid>`` domain is read or changed — the tool never
  accepts a domain and never builds one from user input;
* a label must be a single launchd label (letters, digits, ``.``, ``_``, ``-``),
  so a value can never inject a path or a second service target;
* Apple's own jobs and Prism's own job are protected: stopping them can end the
  GUI session or the agent that asked for the action;
* ``start``/``stop`` require ``confirm=true`` plus a live Prism approval card,
  and the service is looked up again after consent so a renamed/removed job is
  never hit by a stale label;
* ``info`` returns structured fields only.  ``launchctl print`` dumps the job's
  whole environment (PATH, HERMES_*, TERMINAL_*, session ids), so the raw text
  is opt-in via ``include_raw=true`` and then has every environment block
  removed and secret-looking values masked.

A failed ``launchctl print`` is not trusted from its exit code alone: on macOS
``print`` exits 0 for a missing service, so the text is checked too.

The module registers its Russian messages into the shared ops table at import,
so every sentence still comes from one renderer (:func:`ops.error_result`).
"""

from __future__ import annotations

import os
import re
import shutil
import time
from typing import Any

from tools import prism_ops_common as ops
from tools.registry import registry

_MAX_LIST = 500
_DEFAULT_LIST = 100
_MAX_RAW_CHARS = 4000
COMMAND_TIMEOUT = 20.0
_VERIFY_DELAY = 0.25
_VERIFY_ATTEMPTS = 4

#: code -> русский шаблон.  Registered into the shared table so
#: ``ops.error_result`` renders these codes exactly like every other ops tool.
_MESSAGES: dict[str, str] = {
    "launchctl_missing": "launchctl не найден: управление службами доступно только в macOS",
    "service_action_invalid": (
        "Неизвестное действие «{action}» для service_control. Доступны: list, info, start, stop."
    ),
    "service_label_required": "Укажите метку службы (label), например com.example.agent",
    "service_label_invalid": (
        "Недопустимая метка службы: {label}. Разрешены буквы, цифры, точка, дефис и подчёркивание."
    ),
    "service_not_found": "Служба «{label}» не найдена в пользовательском домене gui/{uid}",
    "service_system_protected": (
        "Служба «{label}» защищена: это системная служба Apple, GUI-приложение, "
        "служба Prism или критическая служба входа; управление запрещено"
    ),
    "service_domain_unavailable": "Пользовательский домен gui/{uid} недоступен: launchd не отвечает",
    "service_print_failed": "Не удалось прочитать состояние службы «{label}»: {detail}",
    "service_start_failed": "launchd не смог запустить службу «{label}»: {detail}",
    "service_stop_failed": "launchd не смог остановить службу «{label}»: {detail}",
    "service_list_failed": "Не удалось получить список служб: {detail}",
}
ops.OPS_MESSAGES.update(_MESSAGES)

_LABEL_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,254}")
#: ``application.*`` jobs are GUI app instances, not user services; starting or
#: stopping them is really force-quitting an app, which this tool does not do.
_PROTECTED_PREFIXES = ("com.apple.", "system.", "com.openssh.", "application.")
#: Substrings that mark a job as part of the OS session or the running agent.
_PROTECTED_WORDS = ("windowserver", "loginwindow", "systemuiserver", "launchd", "prism", "hermes")

_SCHEMA = {
    "name": "service_control",
    "description": (
        "macOS launchd user services: list the jobs in the caller's gui/<uid> domain (label, PID, "
        "last exit code, running state, protected flag), print one service's state and plist path, "
        "or start/stop ONE service by its exact label. Every action is confined to gui/<uid>: no "
        "domain argument exists and labels cannot contain a slash. Apple jobs, GUI app instances, "
        "critical login jobs and the Prism agent's own job are refused. start/stop require "
        "confirm=true plus a Prism approval card, and the job is re-checked after consent. Read-only "
        "actions run immediately."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["list", "info", "start", "stop"],
                "description": "Operation to run.",
            },
            "label": {
                "type": "string",
                "description": "Exact launchd label, e.g. com.example.agent (info/start/stop).",
            },
            "filter": {
                "type": "string",
                "description": "list: case-insensitive substring matched against the label.",
            },
            "limit": {
                "type": "integer",
                "minimum": 1,
                "maximum": _MAX_LIST,
                "default": _DEFAULT_LIST,
                "description": "list: maximum rows returned.",
            },
            "include_protected": {
                "type": "boolean",
                "default": True,
                "description": "list: include Apple/Prism jobs, marked protected=true.",
            },
            "confirm": {
                "type": "boolean",
                "default": False,
                "description": "start/stop: must be true; the Prism approval card is the second gate.",
            },
            "include_raw": {
                "type": "boolean",
                "default": False,
                "description": (
                    "info: also return the raw launchctl print text. Environment blocks are "
                    "removed and secret-looking values (KEY/TOKEN/SECRET/PASSWORD) are masked."
                ),
            },
        },
        "required": ["action"],
        "additionalProperties": False,
    },
}


def _uid() -> int:
    return os.getuid()


def _domain() -> str:
    return f"gui/{_uid()}"


def _launchctl() -> str:
    path = shutil.which("launchctl")
    if not path:
        raise ops.OpsError("launchctl_missing")
    return path


def _run(argv: list[str], *, timeout: float | None = None):
    # Read COMMAND_TIMEOUT at call time so tests (and future config) can lower it.
    return ops.run_command(argv, timeout=COMMAND_TIMEOUT if timeout is None else timeout)


def _output(result: Any) -> str:
    return ((result.stdout or "") + "\n" + (result.stderr or "")).strip()


def _clip(text: str, limit: int = _MAX_RAW_CHARS) -> tuple[str, bool]:
    if len(text) <= limit:
        return text, False
    return text[:limit], True


#: ``launchctl print`` prints the whole inherited/default/explicit environment.
#: It is useless for diagnosing a job and is exactly where tokens and session
#: ids live, so every environment block is dropped before the text is returned.
_ENV_HEADER_RE = re.compile(r"^\s*(?:inherited\s+|default\s+)?environment\s*=\s*\{\s*$")

#: Key names whose values must never reach the model: ``*_KEY``, ``TOKEN``,
#: ``SECRET``, ``PASSWORD`` and close variants.  Matching is by underscore/dot
#: segment, so ``MONKEY`` does not match a secret name by accident.
_SECRET_KEY_RE = re.compile(
    r"(?i)(?:^|[_.-])(?:api[_-]?key|key|token|secret|password|passwd|pwd|credential)(?:$|[_.-])"
)

#: ``NAME => value`` (launchctl) and ``NAME = value`` (plist-ish) lines.
_KV_RE = re.compile(
    r"^(?P<prefix>\s*(?P<name>[A-Za-z_][A-Za-z0-9_.@-]*)\s*(?P<sep>=>|=)\s*)(?P<value>.*)$"
)


def _mask_secret_values(text: str) -> str:
    """Replace values of secret-looking keys with ``***``, keeping the layout."""
    lines: list[str] = []
    for line in text.splitlines():
        match = _KV_RE.match(line)
        if match and _SECRET_KEY_RE.search(match.group("name")):
            lines.append(f"{match.group('prefix')}***")
        else:
            lines.append(line)
    return "\n".join(lines)


def _strip_environment(text: str) -> str:
    """Drop ``environment = { ... }`` blocks, keeping a short omission marker."""
    lines = text.splitlines()
    out: list[str] = []
    index = 0
    while index < len(lines):
        line = lines[index]
        if not _ENV_HEADER_RE.match(line):
            out.append(line)
            index += 1
            continue
        depth = line.count("{") - line.count("}")
        hidden = 0
        index += 1
        while index < len(lines) and depth > 0:
            current = lines[index]
            depth += current.count("{") - current.count("}")
            if "=>" in current:
                hidden += 1
            index += 1
        out.append(f"\t<окружение скрыто: {hidden}>")
    return "\n".join(out)


def _scrub_print(text: str) -> str:
    """Raw ``launchctl print`` text with environment blocks gone and secrets masked.

    The shared ``agent.redact`` helper is deliberately not used here: on
    ``NAME => value`` lines it rewrites the separator but leaves the value in
    place, which is worse than no redaction at all for this output shape.
    """
    return _mask_secret_values(_strip_environment(text))


def _looks_missing(text: str) -> bool:
    lowered = text.casefold()
    return (
        "could not find service" in lowered
        or "no such process" in lowered
        or "bad request" in lowered
        or "service not found" in lowered
    )


def _print_service(label: str) -> str:
    """Run ``launchctl print gui/<uid>/<label>`` and return its text.

    macOS returns exit code 0 with "Could not find service" on stdout for an
    unknown job, so the exit code alone is not a reliable existence check.
    When the label is absent, the domain itself is probed once: a missing
    service and an unavailable GUI session are different failures.
    """
    result = _run([_launchctl(), "print", f"{_domain()}/{label}"])
    text = _output(result)
    if result.returncode != 0 or _looks_missing(text):
        domain_result = _run([_launchctl(), "print", _domain()])
        domain_text = _output(domain_result).casefold()
        if (
            domain_result.returncode != 0
            or _looks_missing(domain_text)
            or "could not find domain" in domain_text
            or "no such domain" in domain_text
        ):
            raise ops.OpsError("service_domain_unavailable", uid=_uid())
        raise ops.OpsError("service_not_found", label=label, uid=_uid())
    if not text:
        raise ops.OpsError("service_print_failed", label=label, detail="пустой ответ launchctl")
    return text


def _parse_print(text: str) -> dict[str, Any]:
    """Extract the fields a person needs from ``launchctl print``'s block."""
    state: str | None = None
    pid: int | None = None
    program: str | None = None
    plist_path: str | None = None
    keep_alive: bool | None = None
    last_exit: int | None = None
    runs: int | None = None
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("state = "):
            state = stripped[len("state = "):].strip() or None
        elif stripped.startswith("pid = "):
            value = stripped[len("pid = "):].strip()
            pid = int(value) if value.isdigit() else None
        elif stripped.startswith("program = "):
            program = stripped[len("program = "):].strip() or None
        elif stripped.startswith("path = ") and plist_path is None:
            plist_path = stripped[len("path = "):].strip() or None
        elif stripped.startswith("keep alive = "):
            value = stripped[len("keep alive = "):].strip()
            keep_alive = value not in {"0", "false", "no"}
        elif stripped.startswith("last exit code = "):
            value = stripped[len("last exit code = "):].strip()
            token = value.split()[0] if value else ""
            if token.lstrip("-").isdigit():
                last_exit = int(token)
        elif stripped.startswith("runs = "):
            value = stripped[len("runs = "):].strip()
            runs = int(value) if value.isdigit() else None
    return {
        "state": state,
        "running": state == "running" or pid is not None,
        "pid": pid,
        "program": program,
        "plist_path": plist_path,
        "keep_alive": keep_alive,
        "last_exit_code": last_exit,
        "runs": runs,
    }


def _parse_list(text: str) -> list[dict[str, Any]]:
    """Parse ``launchctl list``'s PID/Status/Label table, skipping its header."""
    items: list[dict[str, Any]] = []
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("PID"):
            continue
        parts = line.split("\t")
        if len(parts) < 3:
            parts = re.split(r"\s{2,}|\t", line.strip())
        if len(parts) < 3:
            parts = line.split()
        if len(parts) < 3:
            continue
        pid_text, status_text, label = (part.strip() for part in parts[:3])
        if not label:
            continue
        running = pid_text.isdigit()
        # `launchctl list` prints 0 in the status column for a job that is simply
        # running — that is not an exit code. `launchctl print` says
        # "last exit code = (never exited)" for the same job, so reporting 0 here
        # and null there made the two views disagree. A running job has no exit
        # status in either view.
        exit_status = None
        if not running and status_text.lstrip("-").isdigit():
            exit_status = int(status_text)
        items.append(
            {
                "label": label,
                "pid": int(pid_text) if running else None,
                "running": running,
                "last_exit_status": exit_status,
                "protected": _is_protected(label),
            }
        )
    return items


def _is_protected(label: str) -> bool:
    """True for jobs a tool call must never start or stop."""
    lowered = label.casefold()
    if lowered.startswith(_PROTECTED_PREFIXES):
        return True
    # Prism's own agent job: stopping it ends the session that asked.
    if "prism" in lowered:
        return True
    return any(word in lowered for word in _PROTECTED_WORDS)


def _validate_label(value: Any) -> str:
    label = str(value or "").strip()
    if not label:
        raise ops.OpsError("service_label_required")
    if not _LABEL_RE.fullmatch(label) or ".." in label:
        raise ops.OpsError("service_label_invalid", label=label[:200])
    return label


def _wait_for_state(label: str, *, want_running: bool) -> dict[str, Any]:
    """Poll ``print`` briefly so the answer describes the state after the action."""
    last: dict[str, Any] = {}
    for attempt in range(_VERIFY_ATTEMPTS):
        try:
            last = _parse_print(_print_service(label))
        except ops.OpsError:
            return last
        if bool(last.get("running")) == want_running:
            return last
        if attempt < _VERIFY_ATTEMPTS - 1:
            time.sleep(_VERIFY_DELAY)
    return last


def _list_services(
    *, filter_text: str, limit: int, include_protected: bool
) -> dict[str, Any]:
    result = _run([_launchctl(), "list"])
    text = result.stdout or ""
    if result.returncode != 0:
        raise ops.OpsError(
            "service_list_failed", detail=_output(result)[:400] or f"код {result.returncode}"
        )
    lowered = _output(result).casefold()
    if "could not find domain" in lowered or "no such domain" in lowered:
        raise ops.OpsError("service_domain_unavailable", uid=_uid())
    rows = _parse_list(text)
    needle = filter_text.casefold()
    if needle:
        rows = [row for row in rows if needle in row["label"].casefold()]
    if not include_protected:
        rows = [row for row in rows if not row["protected"]]
    # Running jobs first, then alphabetical: a stable, readable order.
    rows.sort(key=lambda row: (not row["running"], row["label"].casefold()))
    total = len(rows)
    limited = rows[:limit]
    return {
        "domain": _domain(),
        "total": total,
        "returned": len(limited),
        "truncated": total > len(limited),
        "filter": filter_text or None,
        "items": limited,
    }


def _change_service(action: str, *, label: Any, confirm: Any) -> dict[str, Any]:
    target = _validate_label(label)
    if _is_protected(target):
        raise ops.OpsError("service_system_protected", label=target)
    launchctl = _launchctl()
    domain = _domain()
    # Fail before asking for consent when the job is not in this domain at all.
    before = _parse_print(_print_service(target))

    verb = "запуск" if action == "start" else "остановка"
    refusal = ops.require_confirmation(
        "service_control",
        {
            "action": action,
            "domain": domain,
            "label": target,
            "state_before": before.get("state"),
            "pid_before": before.get("pid"),
            "plist_path": before.get("plist_path"),
            "command": (
                f"launchctl kickstart {domain}/{target}"
                if action == "start"
                else f"launchctl kill SIGTERM {domain}/{target}"
            ),
        },
        confirm=confirm,
        subject=f"{verb} службы {target}",
        description=(
            "Действие ограничено вашим пользовательским доменом launchd. "
            "Если у службы включён KeepAlive, launchd может запустить её снова."
        ),
    )
    if refusal is not None:
        return {"__refusal__": refusal}

    # Consent took time; prove the label still names a job in this domain.
    after_text = _print_service(target)
    after = _parse_print(after_text)

    if action == "start" and after.get("running"):
        return {
            "label": target,
            "domain": domain,
            "action": action,
            "started": False,
            "already_running": True,
            "state_before": before.get("state"),
            "state_after": after.get("state"),
            "pid": after.get("pid"),
            "hint": "Служба уже запущена; повторный запуск не выполнялся.",
        }
    if action == "stop" and not after.get("running"):
        return {
            "label": target,
            "domain": domain,
            "action": action,
            "stopped": False,
            "already_stopped": True,
            "state_before": before.get("state"),
            "state_after": after.get("state"),
            "pid": None,
            "hint": "Служба уже остановлена; сигнал не отправлялся.",
        }

    if action == "start":
        result = _run([launchctl, "kickstart", f"{domain}/{target}"])
        if result.returncode != 0:
            raise ops.OpsError(
                "service_start_failed",
                label=target,
                detail=_output(result)[:400] or f"код {result.returncode}",
            )
    else:
        result = _run([launchctl, "kill", "SIGTERM", f"{domain}/{target}"])
        if result.returncode != 0:
            raise ops.OpsError(
                "service_stop_failed",
                label=target,
                detail=_output(result)[:400] or f"код {result.returncode}",
            )

    final = _wait_for_state(target, want_running=action == "start")
    known = bool(final)
    running = bool(final.get("running"))
    payload: dict[str, Any] = {
        "label": target,
        "domain": domain,
        "action": action,
        "state_before": before.get("state"),
        "state_after": final.get("state"),
        "verified": known,
        "pid": final.get("pid"),
        "keep_alive": final.get("keep_alive"),
    }
    if action == "start":
        payload["started"] = running if known else None
        if known and not running:
            payload["hint"] = (
                "launchctl принял команду, но служба не перешла в состояние running; "
                "проверьте поле info и журнал службы."
            )
    else:
        payload["stopped"] = (not running) if known else None
        if known and running:
            payload["hint"] = (
                "launchd снова запустил службу: вероятно, у неё включён KeepAlive. "
                "Остановите её через launchctl bootout, если это ожидаемо."
            )
    if not known:
        payload["hint"] = (
            "Команда принята, но состояние службы прочитать не удалось; проверьте его действием info."
        )
    return payload


def service_control_tool(
    action: str,
    *,
    label: str = "",
    filter_text: str = "",
    limit: Any = _DEFAULT_LIST,
    include_protected: bool = True,
    confirm: Any = False,
    include_raw: bool = False,
) -> str:
    """Run one service action and return the shared ops JSON envelope."""
    try:
        name = str(action or "").strip().lower()
        if name == "list":
            count = ops.as_int(limit, field="limit", minimum=1, maximum=_MAX_LIST)
            return ops.ok_result(
                action="list",
                **_list_services(
                    filter_text=str(filter_text or "").strip()[:200],
                    limit=count,
                    include_protected=bool(include_protected),
                ),
            )
        if name == "info":
            target = _validate_label(label)
            text = _print_service(target)
            payload: dict[str, Any] = {
                "action": "info",
                "domain": _domain(),
                "label": target,
                "protected": _is_protected(target),
                "info": _parse_print(text),
            }
            # The full print dump is ~5 KB of environment noise per call, so it
            # is opt-in; even then the environment is removed and secrets masked.
            if include_raw:
                raw, truncated = _clip(_scrub_print(text))
                payload["raw"] = raw
                payload["truncated"] = truncated
            return ops.ok_result(**payload)
        if name in {"start", "stop"}:
            payload = _change_service(name, label=label, confirm=confirm)
            if "__refusal__" in payload:
                return payload["__refusal__"]
            return ops.ok_result(**payload)
        raise ops.OpsError("service_action_invalid", action=str(action))
    except ops.OpsError as exc:
        return ops.error_from(exc)
    except Exception as exc:  # noqa: BLE001 - a tool call must always return its JSON envelope
        return ops.error_result("internal_error", detail=f"{type(exc).__name__}: {exc}")


def _handle_service_control(args: dict[str, Any], **_: Any) -> str:
    return service_control_tool(
        args.get("action", ""),
        label=args.get("label", ""),
        filter_text=args.get("filter", ""),
        limit=args.get("limit", _DEFAULT_LIST),
        include_protected=args.get("include_protected", True),
        confirm=args.get("confirm", False),
        include_raw=args.get("include_raw", False),
    )


registry.register(
    name="service_control",
    toolset="prism_system",
    schema=_SCHEMA,
    handler=_handle_service_control,
    description=(
        "List, inspect, start or stop launchd user services in gui/<uid> with confirmation; "
        "Apple/Prism jobs are protected."
    ),
    emoji="🛠️",
)
