"""Per-volume disk usage with ``df``-compatible semantics for APFS containers.

Why this module exists
----------------------
On macOS every APFS volume in one container answers ``statvfs`` with the
*container's* numbers.  ``shutil.disk_usage("/")`` therefore reports the Data
volume's usage (89% on a typical Mac) for the read-only system snapshot, which
actually uses about 15%.  ``df /`` shows the truth because it reads the
volume's own used bytes.

``psutil.disk_usage`` reads that per-volume value.  This wrapper prefers it and
falls back to ``shutil`` when psutil is unavailable (or errors on an exotic
FUSE mount), so callers get one honest measurement on every platform.

``used_percent`` follows ``df``'s Capacity column: ``used / (used + free)``.
On APFS ``used + free`` is smaller than the container total, and dividing by
the total would under-report a nearly full volume.
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path
from typing import NamedTuple, Union

#: The APFS volume that backs ``/Users``, ``/Applications`` and user data.
DATA_MOUNT = Path("/System/Volumes/Data")

PathLike = Union[str, os.PathLike]


class DiskUsage(NamedTuple):
    """The three measured byte counts; ``used`` is this volume's own usage."""

    total: int
    used: int
    free: int


def usage_for_path(path: PathLike) -> DiskUsage:
    """Measure *path*'s volume; psutil first so macOS APFS is per-volume.

    Raises ``OSError``/``ValueError`` exactly as ``shutil.disk_usage`` does when
    the filesystem cannot be read at all.
    """
    try:
        import psutil  # local import: the fallback must work without it
    except Exception:  # noqa: BLE001 - an unavailable optional reader is not an error
        psutil = None
    if psutil is not None:
        try:
            usage = psutil.disk_usage(str(path))
            return DiskUsage(int(usage.total), int(usage.used), int(usage.free))
        except (OSError, ValueError):
            pass
    usage = shutil.disk_usage(path)
    return DiskUsage(int(usage.total), int(usage.used), int(usage.free))


def used_percent(used: int, free: int, total: int) -> float | None:
    """``df`` Capacity: used / (used + free), rounded to one decimal.

    Falls back to used/total only when used+free is not a usable denominator.
    ``None`` when no honest percentage exists.
    """
    denominator = used + free
    if denominator > 0:
        return round(used / denominator * 100, 1)
    if total > 0:
        return round(used / total * 100, 1)
    return None


def data_mountpoint() -> Path | None:
    """The macOS Data volume when it is mounted; ``None`` elsewhere.

    ``os.path.ismount`` is not usable here: root and Data live in one APFS
    container and share ``st_dev``, so macOS does not report Data as a separate
    mount at that level.  ``psutil.disk_partitions`` lists it; if psutil is not
    available, the well-known directory existing is enough for a read.
    """
    if sys.platform != "darwin":
        return None
    try:
        import psutil

        for partition in psutil.disk_partitions(all=True):
            if Path(partition.mountpoint) == DATA_MOUNT:
                return DATA_MOUNT
    except Exception:  # noqa: BLE001 - fall through to the directory check
        pass
    try:
        if DATA_MOUNT.is_dir():
            return DATA_MOUNT
    except OSError:
        return None
    return None


def volume_role(mountpoint: PathLike) -> str:
    """``root`` / ``data`` / ``volume`` — machine-readable, not a guess."""
    path = Path(mountpoint)
    if path == Path("/"):
        return "root"
    if path == DATA_MOUNT:
        return "data"
    return "volume"


def volume_name(mountpoint: PathLike) -> str:
    """A clear human label for a row: System, Data, or the mount's own name."""
    path = Path(mountpoint)
    role = volume_role(path)
    if role == "root":
        return "System"
    if role == "data":
        return "Data"
    return path.name or str(path)
