"""Prism's system snapshot: CPU, memory, disk, network, uptime — and no invented readings.

Honesty rules encoded here:

* every field is either a real measurement or ``null``/``"available": false`` with
  a reason; nothing is estimated to make the payload look complete;
* temperatures come only from ``psutil.sensors_temperatures`` when the platform
  actually exposes it.  macOS has no such API in psutil, so the section is
  explicitly unavailable instead of a fabricated 0 °C;
* one failing section never hides the others — the failure is listed under
  ``unavailable`` and the rest of the snapshot is still returned.
"""

from __future__ import annotations

import os
import platform
import socket
import time
from typing import Any, Callable

from tools import prism_ops_common as ops
from tools.prism_disk_usage import data_mountpoint, volume_name
from tools.registry import registry

_MAX_MOUNTS = 8
_MAX_INTERFACES = 12
_SAMPLE_SECONDS = 0.3

_SCHEMA = {
    "name": "system_snapshot",
    "description": (
        "Read the current machine state: CPU load (total and per core), memory and swap, "
        "disk usage for the root system volume, the macOS Data volume, the home directory "
        "(with the volume that backs it), and real mounted volumes, network throughput and "
        "interface addresses (IPv4, IPv6 and MAC), uptime, battery, and real temperature sensors "
        "when the OS exposes them. Unavailable readings are null or marked available=false with a reason; no value "
        "is invented. Read-only."
    ),
    "parameters": {"type": "object", "properties": {}, "required": []},
}


def _round(value: Any) -> Any:
    return round(value, 1) if isinstance(value, (int, float)) and not isinstance(value, bool) else value


def _iso_now() -> str:
    from datetime import datetime

    return datetime.now().astimezone().isoformat()


def _host_section() -> dict[str, Any]:
    return {
        "hostname": socket.gethostname(),
        "system": platform.system(),
        "release": platform.release(),
        "version": platform.version(),
        "machine": platform.machine(),
        "python": platform.python_version(),
    }


def _cpu_section(psutil: Any) -> tuple[dict[str, Any], float]:
    """One sampling window returns real per-core load and the window length."""
    started = time.monotonic()
    per_core = list(psutil.cpu_percent(interval=_SAMPLE_SECONDS, percpu=True) or [])
    elapsed = max(time.monotonic() - started, 1e-6)
    total = _round(sum(per_core) / len(per_core)) if per_core else None
    try:
        loads = [round(value, 2) for value in os.getloadavg()]
    except (OSError, AttributeError):
        loads = None
    return (
        {
            "available": True,
            "percent": total,
            "per_core_percent": [_round(value) for value in per_core],
            "logical_cores": psutil.cpu_count(logical=True),
            "physical_cores": psutil.cpu_count(logical=False),
            "load_average": loads,
        },
        elapsed,
    )


def _memory_section(psutil: Any) -> dict[str, Any]:
    memory = psutil.virtual_memory()
    swap = psutil.swap_memory()
    return {
        "available": True,
        "total_bytes": memory.total,
        "used_bytes": memory.used,
        "available_bytes": memory.available,
        "free_bytes": memory.free,
        "percent": _round(memory.percent),
        "swap": {
            "total_bytes": swap.total,
            "used_bytes": swap.used,
            "free_bytes": swap.free,
            "percent": _round(swap.percent),
        },
    }


def _disk_entry(psutil: Any, path: str, *, role: str, name: str) -> dict[str, Any]:
    usage = psutil.disk_usage(path)
    capacity = int(usage.used) + int(usage.free)
    # APFS: total is the container, used/free belong to the volume.  Report both
    # so a row that "does not add up" is explained instead of looking wrong.
    total_kind = "volume" if abs(int(usage.total) - capacity) <= max(1, capacity // 100) else "container"
    return {
        "path": path,
        "name": name,
        "role": role,
        "total_bytes": usage.total,
        "total_bytes_kind": total_kind,
        "volume_capacity_bytes": capacity,
        "used_bytes": usage.used,
        "free_bytes": usage.free,
        "percent": _round(usage.percent),
    }


def _same_volume(entry: dict[str, Any], candidate: dict[str, Any] | None) -> bool:
    """Same measured volume, allowing for bytes written between two probes.

    The two reads happen milliseconds apart, so free/used can shift slightly;
    root (19 GB used) and Data (840 GB used) are never within this tolerance.
    """
    if candidate is None:
        return False
    tolerance = max(64 * 1024 * 1024, int(entry["total_bytes"] * 0.001))
    return (
        abs(entry["used_bytes"] - candidate["used_bytes"]) <= tolerance
        and abs(entry["free_bytes"] - candidate["free_bytes"]) <= tolerance
    )


def _disk_section(psutil: Any) -> dict[str, Any]:
    home = os.path.expanduser("~")
    root_entry = _disk_entry(psutil, os.path.abspath(os.sep), role="root", name="System")
    data_path = data_mountpoint()
    data_entry = None
    if data_path is not None:
        try:
            data_entry = _disk_entry(psutil, str(data_path), role="data", name="Data")
        except OSError:
            # An unreadable Data volume must not hide the root and home rows.
            data_entry = None
    home_entry = _disk_entry(psutil, home, role="home", name="Home")
    # A home directory is not a volume: name the volume that actually backs it
    # instead of presenting the directory itself as one.  If it matches neither
    # known volume, its backing volume is unknown rather than assumed.
    backing = next(
        (candidate for candidate in (data_entry, root_entry) if _same_volume(home_entry, candidate)),
        None,
    )
    home_entry["volume_mountpoint"] = backing["path"] if backing is not None else None
    home_entry["volume_name"] = backing["name"] if backing is not None else None

    mounts: list[dict[str, Any]] = []
    seen: set[str] = set()
    dedicated = {"/", str(data_path) if data_path is not None else ""}
    pseudo_types = frozenset({"devfs", "autofs", "devicefs"})
    # macOS hides network volumes from all=False; Linux all=True would flood
    # the list with proc/sysfs/cgroup pseudo filesystems.
    for partition in psutil.disk_partitions(all=platform.system() == "Darwin"):
        if len(mounts) >= _MAX_MOUNTS:
            break
        if not partition.device or not partition.fstype or partition.device in seen:
            continue
        if partition.fstype in pseudo_types:
            continue
        if partition.mountpoint in dedicated:
            continue
        # APFS system helpers (VM/Preboot/Update, Recovery, snapshot aliases) are
        # not user volumes and several repeat the root's capacity numbers.
        if partition.mountpoint.startswith("/System/Volumes/") or partition.mountpoint == "/Volumes/Recovery":
            continue
        seen.add(partition.device)
        try:
            usage = psutil.disk_usage(partition.mountpoint)
        except OSError:
            # An unmounted/exotic volume is skipped, not shown as zero.
            continue
        if usage.total <= 0:
            continue
        mounts.append(
            {
                "mountpoint": partition.mountpoint,
                "name": volume_name(partition.mountpoint),
                "role": "volume",
                "device": partition.device,
                "fstype": partition.fstype,
                "total_bytes": usage.total,
                "used_bytes": usage.used,
                "free_bytes": usage.free,
                "percent": _round(usage.percent),
            }
        )
    return {
        "available": True,
        "root": root_entry,
        "data": data_entry,
        "home": home_entry,
        "mounts": mounts,
    }


def _address_family_kind(psutil: Any, family: Any) -> str | None:
    """Map one psutil address family to ``IPv4``, ``IPv6`` or ``MAC``.

    Modern psutil returns ``socket.AddressFamily`` members (an ``IntEnum``).
    ``str()`` of those is the bare number ("2", "30"), not "AF_INET", so the
    numeric value is compared directly.  ``AF_LINK`` is the MAC-address family
    on macOS/BSD; Linux exposes the same thing as ``AF_PACKET``.
    """
    try:
        numeric = int(family)
    except (TypeError, ValueError):
        return None
    if numeric == socket.AF_INET:
        return "IPv4"
    if numeric == socket.AF_INET6:
        return "IPv6"
    for name in ("AF_LINK", "AF_PACKET"):
        link = getattr(psutil, name, None)
        if link is None:
            link = getattr(socket, name, None)
        if link is None:
            continue
        try:
            if numeric == int(link):
                return "MAC"
        except (TypeError, ValueError):
            continue
    return None


def _counter_delta(before: Any, after: Any, field: str) -> int | None:
    """One counter's growth over the sample window, never negative.

    A counter can go backwards when an interface is reset; clamping to zero
    keeps the rate honest instead of reporting a negative throughput.
    """
    try:
        delta = int(getattr(after, field)) - int(getattr(before, field))
    except (AttributeError, TypeError, ValueError):
        return None
    return max(delta, 0)


def _network_section(psutil: Any, before: Any, after: Any, elapsed: float) -> dict[str, Any]:
    addresses: list[dict[str, Any]] = []
    interfaces_error: str | None = None
    stats = {}
    try:
        stats = psutil.net_if_stats()
    except (OSError, AttributeError):
        stats = {}
    try:
        if_addrs = psutil.net_if_addrs()
    except Exception as exc:  # noqa: BLE001 - reported in the payload, never hidden
        if_addrs = {}
        interfaces_error = f"{type(exc).__name__}: {exc}"
    for name in sorted(if_addrs)[:_MAX_INTERFACES]:
        interface_stats = stats.get(name)
        items = []
        for address in if_addrs[name]:
            kind = _address_family_kind(psutil, address.family)
            if kind is None:
                continue
            items.append({"family": kind, "address": address.address})
        addresses.append(
            {
                "name": name,
                "is_up": bool(interface_stats.isup) if interface_stats is not None else None,
                "addresses": items,
            }
        )
    sent_rate = recv_rate = None
    if before is not None and after is not None:
        window = max(float(elapsed), 1e-6)
        # Each direction is its own counter and its own delta.  Never reuse
        # one delta for both fields: send and recv differ in real traffic,
        # and equal rates are the signature of that mistake.
        sent_delta = _counter_delta(before, after, "bytes_sent")
        recv_delta = _counter_delta(before, after, "bytes_recv")
        if sent_delta is not None:
            sent_rate = _round(sent_delta / window)
        if recv_delta is not None:
            recv_rate = _round(recv_delta / window)
    return {
        "available": before is not None and after is not None,
        "bytes_sent": getattr(after, "bytes_sent", None),
        "bytes_recv": getattr(after, "bytes_recv", None),
        "packets_sent": getattr(after, "packets_sent", None),
        "packets_recv": getattr(after, "packets_recv", None),
        "send_bytes_per_sec": sent_rate,
        "recv_bytes_per_sec": recv_rate,
        "interfaces": addresses,
        "interfaces_error": interfaces_error,
    }


def _thermal_section(psutil: Any) -> dict[str, Any]:
    """Real sensors only. macOS's psutil has no ``sensors_temperatures`` at all."""
    reader = getattr(psutil, "sensors_temperatures", None)
    if not callable(reader):
        return {
            "available": False,
            "sensors": [],
            "reason": "На этой платформе psutil не предоставляет датчики температуры",
        }
    try:
        readings = reader()
    except Exception as exc:  # noqa: BLE001 - a missing sensor API must not fail the snapshot
        return {
            "available": False,
            "sensors": [],
            "reason": f"Датчики температуры недоступны: {type(exc).__name__}",
        }
    if not readings:
        return {
            "available": False,
            "sensors": [],
            "reason": "Система не вернула ни одного значения температуры",
        }
    sensors = []
    for chip, entries in readings.items():
        for entry in entries or []:
            sensors.append(
                {
                    "chip": chip,
                    "label": getattr(entry, "label", None) or None,
                    "current_c": _round(getattr(entry, "current", None)),
                    "high_c": _round(getattr(entry, "high", None)),
                    "critical_c": _round(getattr(entry, "critical", None)),
                }
            )
    return {"available": bool(sensors), "sensors": sensors, "reason": None}


def _battery_section(psutil: Any) -> dict[str, Any]:
    battery = psutil.sensors_battery()
    if battery is None:
        return {"available": False, "reason": "Батарея не обнаружена"}
    seconds_left = battery.secsleft
    if seconds_left in (getattr(psutil, "POWER_TIME_UNLIMITED", -2), getattr(psutil, "POWER_TIME_UNKNOWN", -1)):
        seconds_left = None
    return {
        "available": True,
        "percent": _round(battery.percent),
        "power_plugged": battery.power_plugged,
        "seconds_left": seconds_left,
    }


def _guard(name: str, fn: Callable[[], Any], unavailable: list[dict[str, str]]) -> Any:
    try:
        return fn()
    except Exception as exc:  # noqa: BLE001 - one section must never hide the rest
        unavailable.append({"section": name, "reason": f"{type(exc).__name__}: {exc}"})
        return {"available": False, "reason": f"{type(exc).__name__}: {exc}"}


def system_snapshot_tool() -> str:
    """Collect one snapshot; every reading is measured or explicitly unavailable."""
    try:
        import psutil
    except ImportError:
        return ops.error_result("psutil_unavailable")

    unavailable: list[dict[str, str]] = []
    payload: dict[str, Any] = {"captured_at": _iso_now()}

    before = None
    after = None
    # Time the network window itself: CPU sampling may fail or measure a
    # different span, and a rate divided by the wrong window is wrong even
    # when both deltas are measured.
    network_started = time.monotonic()
    try:
        before = psutil.net_io_counters()
    except (OSError, AttributeError):
        before = None
    try:
        cpu, _ = _cpu_section(psutil)
    except Exception as exc:  # noqa: BLE001 - one section must never hide the rest
        cpu = {"available": False, "reason": f"{type(exc).__name__}: {exc}"}
        unavailable.append({"section": "cpu", "reason": f"{type(exc).__name__}: {exc}"})
    try:
        after = psutil.net_io_counters()
    except (OSError, AttributeError):
        after = None
    network_elapsed = max(time.monotonic() - network_started, 1e-6)

    payload["host"] = _guard("host", _host_section, unavailable)
    payload["cpu"] = cpu
    payload["memory"] = _guard("memory", lambda: _memory_section(psutil), unavailable)
    payload["disk"] = _guard("disk", lambda: _disk_section(psutil), unavailable)
    payload["network"] = _guard(
        "network", lambda: _network_section(psutil, before, after, network_elapsed), unavailable
    )
    network_error = payload["network"].get("interfaces_error") if isinstance(payload["network"], dict) else None
    if network_error:
        unavailable.append({"section": "network.interfaces", "reason": network_error})
    payload["thermal"] = _guard("thermal", lambda: _thermal_section(psutil), unavailable)
    payload["battery"] = _guard("battery", lambda: _battery_section(psutil), unavailable)
    payload["uptime_seconds"] = _guard(
        "uptime", lambda: int(time.time() - psutil.boot_time()), unavailable
    )
    payload["unavailable"] = unavailable
    return ops.ok_result(**payload)


def _handle_system_snapshot(args: dict[str, Any] | None = None, **_: Any) -> str:
    return system_snapshot_tool()


registry.register(
    name="system_snapshot",
    toolset="prism_system",
    schema=_SCHEMA,
    handler=_handle_system_snapshot,
    description=(
        "Machine snapshot: CPU, memory, disk, network, uptime, battery, and real temperature "
        "sensors only when available."
    ),
    emoji="📊",
)
