"""0.1.5.13: ``list_disks`` must not repeat the root volume as Recovery.

On APFS, ``/Volumes/Recovery`` has its own ``st_dev`` but ``statvfs`` returns
the shared container's total/free, so the old tool printed two identical rows.
The fix drops a mount that shares the root ``st_dev``, and a Recovery mount
with no capacity of its own, while keeping real external/network volumes.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

import pytest

from tools import prism_local_tools


def _entry(path: str, total, free) -> dict:
    if total is None or free is None:
        return {
            "mountpoint": path,
            "total_bytes": total,
            "used_bytes": None,
            "free_bytes": free,
            "used_percent": None,
        }
    used = total - free
    return {
        "mountpoint": path,
        "total_bytes": total,
        "used_bytes": used,
        "free_bytes": free,
        "used_percent": round(used / total * 100, 1),
    }


def _fixture(monkeypatch, rows: dict[str, dict], devices: dict[str, int]):
    monkeypatch.setattr(prism_local_tools, "_disk_usage_entry", lambda path: rows.get(str(path)))
    monkeypatch.setattr(prism_local_tools, "_mount_device", lambda path: devices.get(str(path)))


_ROOT_ROW = _entry("/", 1000, 600)


def test_recovery_with_the_root_device_is_hidden(monkeypatch):
    rows = {"/": _ROOT_ROW, "/Volumes/Recovery": _entry("/Volumes/Recovery", 1000, 600)}
    _fixture(monkeypatch, rows, {"/": 10, "/Volumes/Recovery": 10})

    result = prism_local_tools._visible_disk_entries([Path("/"), Path("/Volumes/Recovery")])

    assert [row["mountpoint"] for row in result] == ["/"]


def test_recovery_with_shared_apfs_capacity_is_hidden(monkeypatch):
    """The live Mac case: different st_dev, identical container numbers."""
    rows = {"/": _ROOT_ROW, "/Volumes/Recovery": _entry("/Volumes/Recovery", 1000, 600)}
    _fixture(monkeypatch, rows, {"/": 10, "/Volumes/Recovery": 11})

    result = prism_local_tools._visible_disk_entries([Path("/"), Path("/Volumes/Recovery")])

    assert [row["mountpoint"] for row in result] == ["/"]


def test_recovery_without_own_capacity_is_hidden(monkeypatch):
    rows = {
        "/": _ROOT_ROW,
        "/Volumes/Recovery": _entry("/Volumes/Recovery", None, None),
    }
    _fixture(monkeypatch, rows, {"/": 10, "/Volumes/Recovery": 12})

    result = prism_local_tools._visible_disk_entries([Path("/"), Path("/Volumes/Recovery")])

    assert [row["mountpoint"] for row in result] == ["/"]


def test_recovery_with_own_capacity_and_device_is_kept(monkeypatch):
    rows = {
        "/": _ROOT_ROW,
        "/Volumes/Recovery": _entry("/Volumes/Recovery", 2000, 1500),
    }
    _fixture(monkeypatch, rows, {"/": 10, "/Volumes/Recovery": 12})

    result = prism_local_tools._visible_disk_entries([Path("/"), Path("/Volumes/Recovery")])

    assert [row["mountpoint"] for row in result] == ["/", "/Volumes/Recovery"]


def test_root_mount_alias_with_the_same_device_is_hidden(monkeypatch):
    rows = {"/": _ROOT_ROW, "/Volumes/Macintosh HD": _ROOT_ROW | {"mountpoint": "/Volumes/Macintosh HD"}}
    _fixture(monkeypatch, rows, {"/": 10, "/Volumes/Macintosh HD": 10})

    result = prism_local_tools._visible_disk_entries([Path("/"), Path("/Volumes/Macintosh HD")])

    assert [row["mountpoint"] for row in result] == ["/"]


def test_real_external_and_network_volumes_remain(monkeypatch):
    rows = {
        "/": _ROOT_ROW,
        "/Volumes/Recovery": _entry("/Volumes/Recovery", 1000, 600),
        "/Volumes/External": _entry("/Volumes/External", 2000, 1500),
        "/Volumes/webdav.yandex.ru": _entry("/Volumes/webdav.yandex.ru", 5000, 4000),
    }
    _fixture(
        monkeypatch,
        rows,
        {"/": 10, "/Volumes/Recovery": 11, "/Volumes/External": 20, "/Volumes/webdav.yandex.ru": 30},
    )

    result = prism_local_tools._visible_disk_entries(
        [
            Path("/"),
            Path("/Volumes/Recovery"),
            Path("/Volumes/External"),
            Path("/Volumes/webdav.yandex.ru"),
        ]
    )

    assert [row["mountpoint"] for row in result] == [
        "/",
        "/Volumes/External",
        "/Volumes/webdav.yandex.ru",
    ]


def test_live_recovery_is_not_a_duplicate_row():
    """Runs on a real Mac; skipped when Recovery has a capacity of its own."""
    if sys.platform != "darwin":
        pytest.skip("macOS-only live volume check")
    recovery = Path("/Volumes/Recovery")
    if not recovery.exists():
        pytest.skip("/Volumes/Recovery is not mounted")
    try:
        root_usage = shutil.disk_usage("/")
        recovery_usage = shutil.disk_usage(recovery)
        same_device = os.stat("/").st_dev == os.stat(recovery).st_dev
    except OSError as exc:
        pytest.skip(f"cannot read the Recovery volume: {exc}")
    shares_capacity = (root_usage.total, root_usage.free) == (
        recovery_usage.total,
        recovery_usage.free,
    )
    if not (same_device or shares_capacity or recovery_usage.total <= 0):
        pytest.skip("this Mac gives Recovery its own capacity")

    payload = json.loads(prism_local_tools.list_disks_tool())
    mountpoints = [row["mountpoint"] for row in payload["disks"]]

    assert "/" in mountpoints
    assert "/Volumes/Recovery" not in mountpoints
    root_row = next(row for row in payload["disks"] if row["mountpoint"] == "/")
    assert root_row.get("role") == "root"
    for row in payload["disks"]:
        if row["mountpoint"] == "/":
            continue
        if row.get("role") == "data":
            # 0.1.6.2: the Data volume is a distinct row even though APFS gives
            # it the same container total/free; its own used bytes differ.
            assert row["used_bytes"] != root_row["used_bytes"], row
            continue
        assert (row["total_bytes"], row["free_bytes"]) != (
            root_row["total_bytes"],
            root_row["free_bytes"],
        ), row
