"""Prism's process tool: bounded process listing and exact-PID termination.

The kill path is deliberately narrow:

* only an exact PID is accepted — never a name, pattern, or "newest match";
* PID 1 and the Prism process itself are refused;
* another user's process is refused unless ``allow_other_users=true``;
* an optional ``process_name`` must match exactly, and the ``(pid, create_time)``
  identity is re-checked after approval, so a recycled PID is never signalled;
* ``confirm=true`` plus a live Prism approval card are both required, unless
  the owner enabled full auto-approval for irreversible actions.
"""

from __future__ import annotations

import getpass
import json
import os
import signal
import time
from datetime import datetime
from typing import Any

from tools import prism_ops_common as ops
from tools.registry import registry

_MAX_LIMIT = 100
_MAX_CMDLINE = 300
_MAX_FILTER = 200
#: Names that must never be signalled even when the caller owns the PID.  PID 1
#: and the current process are refused separately; the ancestor chain is refused
#: because killing the shell/Prism parent ends the session that asked for it.
_PROTECTED_NAMES = frozenset(
    {"launchd", "kernel_task", "windowserver", "loginwindow", "sshd", "systemd", "init"}
)

_SCHEMA = {
    "name": "process_control",
    "description": (
        "List running processes (sorted by CPU, memory, or PID, with an optional name "
        "filter or exact-PID filter) or "
        "terminate ONE process by its exact PID. Termination never accepts a name or pattern: it "
        "requires confirm=true and a Prism approval card (skipped only when the owner enabled full "
        "auto-approval for irreversible actions), "
        "refuses PID 1, Prism itself, its ancestors, and protected system processes, refuses another "
        "user's process unless allow_other_users=true, and re-checks the process start time after "
        "approval so a recycled PID cannot be hit."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["list", "kill"],
                "default": "list",
                "description": "Operation to run; omit it to list processes.",
            },
            "pid": {
                "type": "integer",
                "description": (
                    "kill: exact process ID (required). "
                    "list: optional exact-PID filter; returns at most that one process."
                ),
            },
            "signal": {
                "type": "string",
                "enum": ["TERM", "KILL"],
                "default": "TERM",
                "description": "kill: TERM asks the process to exit; KILL cannot be caught. TERM first.",
            },
            "process_name": {
                "type": "string",
                "description": "kill: optional exact process name guard. If it does not match, no signal is sent.",
            },
            "allow_other_users": {
                "type": "boolean",
                "default": False,
                "description": "kill: allow terminating a process owned by another user (normally refused).",
            },
            "filter": {
                "type": "string",
                "description": "list: case-insensitive substring matched against process name and command line.",
            },
            "sort": {
                "type": "string",
                "enum": ["cpu", "memory", "pid"],
                "default": "cpu",
                "description": "list: order by CPU descending, memory descending, or PID ascending.",
            },
            "limit": {
                "type": "integer",
                "minimum": 1,
                "maximum": 100,
                "default": 25,
                "description": "list: maximum rows returned.",
            },
            "confirm": {
                "type": "boolean",
                "default": False,
                "description": "kill: must be true. Together with the Prism approval card this is the second consent gate.",
            },
        },
        "required": [],
        "additionalProperties": False,
    },
}


def _import_psutil():
    try:
        import psutil
    except ImportError as exc:
        raise ops.OpsError("psutil_unavailable") from exc
    return psutil


def _validated_pid(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ops.OpsError("pid_invalid")
    if value > 2**31 - 1:
        raise ops.OpsError("pid_invalid")
    return value


def _signal_for(value: Any) -> signal.Signals:
    text = str(value or "TERM").strip().upper()
    if text in {"TERM", "SIGTERM", "15"}:
        return signal.SIGTERM
    if text in {"KILL", "SIGKILL", "9"}:
        return signal.SIGKILL
    raise ops.OpsError("process_signal_invalid", signal=str(value))


def _iso(timestamp: float) -> str:
    return datetime.fromtimestamp(timestamp).astimezone().isoformat()


def _process_identity(pid: int) -> tuple[str, float]:
    """(name, create_time) — the pair that survives a PID-reuse check."""
    psutil = _import_psutil()
    try:
        process = psutil.Process(pid)
        return process.name(), float(process.create_time())
    except psutil.NoSuchProcess as exc:
        raise ops.OpsError("pid_not_found", pid=pid) from exc
    except psutil.AccessDenied as exc:
        raise ops.OpsError("permission_denied", detail=str(exc)) from exc


def _process_username(pid: int) -> str | None:
    psutil = _import_psutil()
    try:
        return psutil.Process(pid).username()
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        return None


def _process_details(pid: int) -> dict[str, Any]:
    """Parent and command line for the consent preview; best-effort, never fatal."""
    psutil = _import_psutil()
    try:
        process = psutil.Process(pid)
        return {"ppid": process.ppid(), "cmdline": _cmdline_for(process) or None}
    except (psutil.NoSuchProcess, psutil.AccessDenied, OSError):
        return {"ppid": None, "cmdline": None}


def _protected_pids() -> set[int]:
    """PIDs that must never receive a signal from a tool call."""
    psutil = _import_psutil()
    protected = {1, os.getpid()}
    try:
        protected.update(parent.pid for parent in psutil.Process().parents())
    except (psutil.Error, OSError):
        # A missing ancestor view narrows the guard to PID 1 and this process;
        # it must not fail the kill path by itself.
        pass
    return protected


def _send_signal(pid: int, sig: signal.Signals) -> None:
    """Send one signal to one PID through a live process handle."""
    psutil = _import_psutil()
    process = psutil.Process(pid)
    process.send_signal(sig)


def _cmdline_for(process: Any) -> str:
    try:
        raw = " ".join(process.cmdline() or [])
    except Exception:  # noqa: BLE001 - cmdline is best-effort for other users' processes
        return ""
    text = raw.strip()
    if len(text) > _MAX_CMDLINE:
        text = text[:_MAX_CMDLINE] + "…"
    try:
        from agent.redact import redact_sensitive_text

        redacted = redact_sensitive_text(text, force=True)
        return redacted if isinstance(redacted, str) else text
    except Exception:  # noqa: BLE001 - never fail a listing over redaction
        return text


def _list_processes(
    *, filter_text: str, sort: str, limit: int, pid: int | None = None
) -> dict[str, Any]:
    psutil = _import_psutil()
    attributes = [
        "pid",
        "ppid",
        "name",
        "username",
        "status",
        "cpu_percent",
        "memory_percent",
        "memory_info",
        "create_time",
    ]
    # process_iter's first cpu_percent is always 0.0; prime once and sample a
    # short window so the listed numbers are real rather than a cold start.
    # An exact-PID lookup needs neither: the row is identified by its PID.
    if pid is None:
        first_pass = list(psutil.process_iter(attributes))
        for process in first_pass:
            try:
                process.cpu_percent(None)
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        time.sleep(0.15)

    needle = filter_text.casefold()
    rows: list[dict[str, Any]] = []
    for process in psutil.process_iter(attributes):
        try:
            info = process.info
            row_pid = info.get("pid") or 0
            if pid is not None and row_pid != pid:
                continue
            name = info.get("name") or ""
            cmdline = _cmdline_for(process)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
        if needle and needle not in name.casefold() and needle not in cmdline.casefold():
            continue
        created = info.get("create_time")
        memory_info = info.get("memory_info")
        rows.append(
            {
                "pid": row_pid,
                "ppid": info.get("ppid"),
                "name": name,
                "username": info.get("username"),
                "status": info.get("status"),
                "cpu_percent": ops.round_number(info.get("cpu_percent")),
                "memory_percent": ops.round_number(info.get("memory_percent")),
                "rss_bytes": getattr(memory_info, "rss", None),
                "create_time": _iso(created) if created else None,
                "cmdline": cmdline or None,
            }
        )

    if sort == "memory":
        rows.sort(key=lambda item: (item["memory_percent"] or 0, item["pid"]), reverse=True)
    elif sort == "pid":
        rows.sort(key=lambda item: item["pid"])
    else:
        rows.sort(key=lambda item: (item["cpu_percent"] or 0, item["pid"]), reverse=True)

    total = len(rows)
    limited = rows[:limit]
    return {
        "total": total,
        "returned": len(limited),
        "truncated": total > len(limited),
        "sort": sort,
        # ``filter`` echoes whatever narrowing was really applied: the PID for
        # an exact-PID lookup, otherwise the text substring (or null).  A pid
        # filter never silently falls back to the whole process table.
        "filter": pid if pid is not None else (filter_text or None),
        "filter_kind": "pid" if pid is not None else ("text" if filter_text else None),
        "pid": pid,
        "items": limited,
    }


def _denied_refusal(refusal: str) -> str:
    """Keep the coded refusal text and add the audit outcome ``denied``."""
    try:
        payload = json.loads(refusal)
    except (TypeError, ValueError):
        return refusal
    if isinstance(payload, dict):
        payload.setdefault("approval", "denied")
        return json.dumps(payload, ensure_ascii=False)
    return refusal


def _kill_process(
    *,
    pid: Any,
    signal_name: Any,
    process_name: Any,
    allow_other_users: bool,
    confirm: bool,
) -> dict[str, Any]:
    psutil = _import_psutil()
    target = _validated_pid(pid)
    sig = _signal_for(signal_name)

    if target in _protected_pids():
        raise ops.OpsError("process_kill_forbidden", pid=target)

    name, created = _process_identity(target)
    if name.casefold() in _PROTECTED_NAMES:
        raise ops.OpsError("process_kill_forbidden", pid=target)
    expected_name = str(process_name or "").strip() or None
    if expected_name is not None and name != expected_name:
        raise ops.OpsError("process_name_mismatch", pid=target, actual=name, expected=expected_name)

    username = _process_username(target)
    details = _process_details(target)
    if username is not None and not allow_other_users:
        try:
            current_user = psutil.Process().username() or getpass.getuser()
        except (psutil.Error, OSError):
            current_user = getpass.getuser()
        if username != current_user:
            raise ops.OpsError("process_other_user", pid=target, username=username)

    refusal = ops.require_confirmation(
        "process_control",
        {
            "action": "kill",
            "pid": target,
            "name": name,
            "username": username,
            "create_time": _iso(created),
            "ppid": details.get("ppid"),
            "cmdline": details.get("cmdline"),
            "signal": sig.name,
        },
        confirm=confirm,
        subject=f"завершение процесса {target} ({name})",
        description=(
            "Prism отправит сигнал одному процессу по точному PID. "
            "Проверьте имя, пользователя и время запуска перед подтверждением."
        ),
    )
    if refusal is not None:
        return {"__refusal__": _denied_refusal(refusal)}

    # Approval took time: prove the PID still means the same process before signalling.
    try:
        name_after, created_after = _process_identity(target)
    except ops.OpsError as exc:
        if exc.code == "pid_not_found":
            raise ops.OpsError("pid_not_found", pid=target) from exc
        raise
    if abs(created_after - created) > 0.001:
        raise ops.OpsError("pid_reused", pid=target)
    if name_after != name:
        raise ops.OpsError("pid_reused", pid=target)
    if expected_name is not None and name_after != expected_name:
        raise ops.OpsError(
            "process_name_mismatch", pid=target, actual=name_after, expected=expected_name
        )

    try:
        _send_signal(target, sig)
    except psutil.NoSuchProcess as exc:
        raise ops.OpsError("pid_not_found", pid=target) from exc
    except psutil.AccessDenied as exc:
        raise ops.OpsError("permission_denied", detail=str(exc)) from exc
    except OSError as exc:
        raise ops.OpsError("kill_failed", pid=target, detail=str(exc)) from exc

    process = None
    exit_code: int | None = None
    terminated = False
    try:
        process = psutil.Process(target)
    except psutil.NoSuchProcess:
        terminated = True
    if process is not None:
        try:
            exit_code = process.wait(timeout=3.0)
            terminated = True
        except psutil.TimeoutExpired:
            try:
                terminated = process.status() == psutil.STATUS_ZOMBIE
            except psutil.NoSuchProcess:
                terminated = True
        except psutil.NoSuchProcess:
            terminated = True
        except psutil.Error:
            # The signal was delivered; only the exit observation failed.
            terminated = False

    from tools.prism_auto_approve import irreversible_approval_fields

    return {
        "pid": target,
        "name": name,
        "signal": sig.name,
        "terminated": terminated,
        "exit_code": exit_code,
        # Kill is irreversible: only the owner's second, full-auto switch can
        # skip its card, so an automatic kill is reported as "auto" and a
        # card-backed one as a person's "once".
        **irreversible_approval_fields(),
        "hint": None
        if terminated
        else "Процесс ещё работает; при необходимости повторите с signal=KILL",
    }


def process_control_tool(
    action: str = "list",
    *,
    pid: Any = None,
    signal_name: Any = "TERM",
    process_name: Any = None,
    allow_other_users: bool = False,
    filter_text: str = "",
    sort: str = "cpu",
    limit: int = 25,
    confirm: bool = False,
) -> str:
    """Run one process action and return the shared ops JSON envelope.

    ``action`` defaults to ``list``: a call that names no operation is a
    read-only listing, never a kill — the destructive path still requires an
    explicit ``action="kill"`` plus its consent gates.
    """
    try:
        # Only an omitted/blank action means "list": a non-string or a typo
        # stays an error instead of silently becoming a different operation.
        name = "list" if action is None else str(action).strip().lower()
        if not name:
            name = "list"
        if name == "list":
            text = str(filter_text or "").strip()
            if len(text) > _MAX_FILTER:
                text = text[:_MAX_FILTER]
            order = str(sort or "cpu").strip().lower()
            if order not in {"cpu", "memory", "pid"}:
                order = "cpu"
            count = ops.as_int(limit, field="limit", minimum=1, maximum=_MAX_LIMIT)
            # An explicit pid narrows list to exactly that process; invalid
            # values are refused instead of being silently ignored.
            target_pid = None if pid is None else _validated_pid(pid)
            return ops.ok_result(
                action="list",
                **_list_processes(
                    filter_text=text, sort=order, limit=count, pid=target_pid
                ),
            )
        if name == "kill":
            payload = _kill_process(
                pid=pid,
                signal_name=signal_name,
                process_name=process_name,
                allow_other_users=bool(allow_other_users),
                confirm=confirm,
            )
            if "__refusal__" in payload:
                return payload["__refusal__"]
            return ops.ok_result(action="kill", **payload)
        raise ops.OpsError("action_invalid", action=str(action), tool="process_control")
    except ops.OpsError as exc:
        return ops.error_from(exc)
    except Exception as exc:  # noqa: BLE001 - a tool call must always return its JSON envelope
        return ops.error_result("internal_error", detail=f"{type(exc).__name__}: {exc}")


def _handle_process_control(args: dict[str, Any], **_: Any) -> str:
    return process_control_tool(
        args.get("action"),
        pid=args.get("pid"),
        signal_name=args.get("signal", "TERM"),
        process_name=args.get("process_name"),
        allow_other_users=args.get("allow_other_users", False),
        filter_text=args.get("filter", ""),
        sort=args.get("sort", "cpu"),
        limit=args.get("limit", 25),
        confirm=args.get("confirm", False),
    )


registry.register(
    name="process_control",
    toolset="prism_system",
    schema=_SCHEMA,
    handler=_handle_process_control,
    description=(
        "List processes, or terminate exactly one PID with confirm=true and a Prism approval card; "
        "PID reuse, ancestors, and other users' processes are refused."
    ),
    emoji="⚙️",
)
