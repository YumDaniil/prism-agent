"""Prism's port tool: listening TCP/UDP sockets via ``lsof``.

``psutil.net_connections()`` is deliberately not used.  On macOS 27 it raises
``AccessDenied`` for a normal user, so a port view built on it is empty exactly
when it is needed.  ``lsof -nP -F...`` returns machine-readable fields and is the
supported path on this platform; ``-n``/``-P`` keep it from resolving names or
service ports, so one call stays fast and deterministic.
"""

from __future__ import annotations

import os
import re
import shutil
from typing import Any

from tools import prism_ops_common as ops
from tools.registry import registry

_MAX_LIMIT = 500
_MAX_ENTRIES = 2000
_LSOF_TIMEOUT = 15.0
_LSOF_FALLBACKS = ("/usr/sbin/lsof", "/usr/bin/lsof", "/bin/lsof")
_PORT_RE = re.compile(r"^(?P<host>.*):(?P<port>\d{1,5})$")

_SCHEMA = {
    "name": "port_control",
    "description": (
        "List listening TCP/UDP sockets and the processes that own them (lsof, not psutil: "
        "psutil.net_connections raises AccessDenied on macOS 27). Filter by exact port or PID, "
        "choose tcp/udp/all, and cap the number of rows. Read-only."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "protocol": {
                "type": "string",
                "enum": ["tcp", "udp", "all"],
                "default": "tcp",
                "description": "Transport to inspect.",
            },
            "listening_only": {
                "type": "boolean",
                "default": True,
                "description": "TCP: only sockets in LISTEN. UDP has no listen state, so all bound UDP sockets are shown.",
            },
            "port": {
                "type": "integer",
                "minimum": 1,
                "maximum": 65535,
                "description": "Only rows whose local port equals this value.",
            },
            "pid": {
                "type": "integer",
                "minimum": 1,
                "description": "Only rows owned by this exact PID.",
            },
            "limit": {
                "type": "integer",
                "minimum": 1,
                "maximum": 500,
                "default": 100,
                "description": "Maximum rows returned.",
            },
        },
        "required": [],
        "additionalProperties": False,
    },
}


def _lsof_path() -> str | None:
    found = shutil.which("lsof")
    if found:
        return found
    for candidate in _LSOF_FALLBACKS:
        if os.path.exists(candidate):
            return candidate
    return None


def _run_lsof(args: list[str]) -> str:
    binary = _lsof_path()
    if binary is None:
        raise ops.OpsError("lsof_unavailable")
    result = ops.run_command([binary, *args], timeout=_LSOF_TIMEOUT)
    # lsof exits 1 both for "nothing matched" and for partial warnings; stdout is
    # still the authoritative field stream in that case.  Exit >= 2 is a real error.
    if result.returncode > 1 and not (result.stdout or "").strip():
        detail = (result.stderr or "").strip().splitlines()
        raise ops.OpsError(
            "port_query_failed", detail=detail[-1] if detail else f"lsof exit {result.returncode}"
        )
    return result.stdout or ""


def _parse_lsof_output(raw: str) -> list[dict[str, Any]]:
    """Parse ``lsof -F pcuLPnfT`` records into one row per socket address.

    ``lsof`` emits a process block (``p`` plus ``c``/``L``/``u``) followed by one
    ``f`` block per file descriptor; ``n`` carries an address and ``T`` its state.
    Keeping the state at the file level matters when a caller lists established
    connections too: two sockets of one process can be in different states.
    """
    rows: list[dict[str, Any]] = []
    process: dict[str, Any] = {}

    def flush_file(file_entry: dict[str, Any] | None) -> None:
        if not file_entry or not process.get("pid"):
            return
        protocol = str(process.get("protocol") or "").upper()
        for raw_name in file_entry.get("names", []):
            local = str(raw_name).split("->", 1)[0].strip()
            match = _PORT_RE.match(local)
            if not match:
                continue
            host = match.group("host").strip()
            if host.startswith("[") and host.endswith("]"):
                host = host[1:-1]
            rows.append(
                {
                    "protocol": protocol or None,
                    "address": host or "*",
                    "port": int(match.group("port")),
                    "state": file_entry.get("state"),
                    "pid": process.get("pid"),
                    "command": process.get("command"),
                    "user": process.get("user"),
                }
            )

    file_entry: dict[str, Any] | None = None
    for line in (raw or "").splitlines():
        if not line:
            continue
        field, value = line[0], line[1:]
        if field == "p":
            flush_file(file_entry)
            file_entry = None
            process = {"pid": int(value)} if value.isdigit() else {}
        elif field == "f":
            flush_file(file_entry)
            file_entry = {"names": [], "state": None}
        elif not process:
            continue
        elif field == "c":
            process["command"] = value
        elif field == "L":
            process["user"] = value
        elif field == "u":
            process["uid"] = value
        elif field == "P":
            process["protocol"] = value.upper()
        elif field == "n":
            if file_entry is None:
                file_entry = {"names": [], "state": None}
            file_entry["names"].append(value)
        elif field == "T":
            if file_entry is not None:
                for token in value.split():
                    if token.startswith("ST="):
                        file_entry["state"] = token[3:]
    flush_file(file_entry)
    return rows


def _collect(protocol: str, listening_only: bool) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    if protocol in {"tcp", "all"}:
        args = ["-nP", "-iTCP"]
        if listening_only:
            args.append("-sTCP:LISTEN")
        args.append("-FpcuLPnfT")
        rows.extend(_parse_lsof_output(_run_lsof(args)))
    if protocol in {"udp", "all"}:
        rows.extend(_parse_lsof_output(_run_lsof(["-nP", "-iUDP", "-FpcuLPnfT"])))
    return rows


def port_control_tool(
    *,
    protocol: str = "tcp",
    listening_only: bool = True,
    port: Any = None,
    pid: Any = None,
    limit: int = 100,
) -> str:
    """List sockets and return the shared ops JSON envelope."""
    try:
        proto = str(protocol or "tcp").strip().lower()
        if proto not in {"tcp", "udp", "all"}:
            raise ops.OpsError("protocol_invalid")
        wanted_port = None if port is None else ops.as_int(
            port, field="port", minimum=1, maximum=65535, code="port_invalid"
        )
        wanted_pid = None if pid is None else ops.as_int(
            pid, field="pid", minimum=1, maximum=2**31 - 1
        )
        count = ops.as_int(limit, field="limit", minimum=1, maximum=_MAX_LIMIT)

        rows = _collect(proto, bool(listening_only))
        if wanted_port is not None:
            rows = [row for row in rows if row["port"] == wanted_port]
        if wanted_pid is not None:
            rows = [row for row in rows if row["pid"] == wanted_pid]

        seen: set[tuple[Any, ...]] = set()
        unique: list[dict[str, Any]] = []
        for row in rows:
            key = (row["protocol"], row["address"], row["port"], row["pid"], row["state"])
            if key not in seen:
                seen.add(key)
                unique.append(row)
        unique.sort(key=lambda row: (row["port"], row["pid"] or 0, row["protocol"] or ""))

        total = len(unique)
        limited = unique[: min(count, _MAX_ENTRIES)]
        payload: dict[str, Any] = {
            "action": "list",
            "protocol": proto,
            "listening_only": bool(listening_only),
            "port": wanted_port,
            "pid": wanted_pid,
            "total": total,
            "returned": len(limited),
            "truncated": total > len(limited),
            "entries": limited,
        }
        if total == 0 and wanted_port is not None:
            payload["note"] = f"Порт {wanted_port} не слушается ни одним процессом"
        return ops.ok_result(**payload)
    except ops.OpsError as exc:
        return ops.error_from(exc)
    except Exception as exc:  # noqa: BLE001 - a tool call must always return its JSON envelope
        return ops.error_result("internal_error", detail=f"{type(exc).__name__}: {exc}")


def _handle_port_control(args: dict[str, Any], **_: Any) -> str:
    return port_control_tool(
        protocol=args.get("protocol", "tcp"),
        listening_only=args.get("listening_only", True),
        port=args.get("port"),
        pid=args.get("pid"),
        limit=args.get("limit", 100),
    )


registry.register(
    name="port_control",
    toolset="prism_system",
    schema=_SCHEMA,
    handler=_handle_port_control,
    description=(
        "Listening TCP/UDP ports and owning processes via lsof, with exact port/PID filters."
    ),
    emoji="🔌",
)
