"""0.1.6.2: root, Data and home are three different things on macOS APFS.

Regression: ``list_disks`` fed ``shutil.disk_usage("/")``, which on APFS answers
with the container's numbers (the Data volume's 89.4%) while ``df /`` shows the
read-only system volume's own ~15%.  ``system_snapshot`` had the right numbers
but called the Data volume "home".  These tests pin the semantics.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from tools import prism_disk_usage, prism_local_tools, prism_ops_system

_DATA = Path("/System/Volumes/Data")
_TOTAL = 994_662_584_320
_ROOT_USED = 19_161_329_664
_DATA_USED = 839_793_000_448
_FREE = 105_804_996_608


def _row(mountpoint: str, used: int, free: int = _FREE, total: int = _TOTAL) -> dict:
    return {
        "mountpoint": mountpoint,
        "total_bytes": total,
        "used_bytes": used,
        "free_bytes": free,
        "used_percent": prism_disk_usage.used_percent(used, free, total),
    }


def _usage(total: int, used: int, free: int, percent: float) -> SimpleNamespace:
    return SimpleNamespace(total=total, used=used, free=free, percent=percent)


# ---------------------------------------------------------------------------
# percentage semantics
# ---------------------------------------------------------------------------


def test_percent_uses_df_capacity_not_used_over_container_total():
    # 19 GB of a 994 GB container is 1.9%, but df / says 15% because the
    # denominator is used+available for that volume, not the container size.
    assert prism_disk_usage.used_percent(_ROOT_USED, _FREE, _TOTAL) == 15.3
    assert prism_disk_usage.used_percent(_DATA_USED, _FREE, _TOTAL) == 88.8
    assert round(_ROOT_USED / _TOTAL * 100, 1) == 1.9  # the trap


def test_used_bytes_comes_from_the_measurement_not_total_minus_free(monkeypatch):
    monkeypatch.setattr(
        prism_local_tools,
        "usage_for_path",
        lambda _path: prism_disk_usage.DiskUsage(_TOTAL, _ROOT_USED, _FREE),
    )
    entry = prism_local_tools._disk_usage_entry(Path("/"))
    assert entry["used_bytes"] == _ROOT_USED
    assert entry["used_percent"] == 15.3


# ---------------------------------------------------------------------------
# list_disks: root and Data are separate rows even on one APFS container
# ---------------------------------------------------------------------------


def test_list_disks_keeps_root_and_data_apart_on_one_device(monkeypatch):
    rows = {"/": _row("/", _ROOT_USED), str(_DATA): _row(str(_DATA), _DATA_USED)}
    monkeypatch.setattr(prism_local_tools, "_disk_usage_entry", lambda path: rows.get(str(path)))
    # APFS root and Data share st_dev; deduping on it was part of the bug.
    monkeypatch.setattr(prism_local_tools, "_mount_device", lambda _path: 42)
    monkeypatch.setattr(prism_local_tools, "data_mountpoint", lambda: _DATA)

    result = prism_local_tools._visible_disk_entries([Path("/"), _DATA])

    assert [row["mountpoint"] for row in result] == ["/", str(_DATA)]
    root, data = result
    assert (root["name"], root["role"]) == ("System", "root")
    assert (data["name"], data["role"]) == ("Data", "data")
    assert root["used_bytes"] == _ROOT_USED
    assert data["used_bytes"] == _DATA_USED
    assert root["used_percent"] == 15.3
    assert data["used_percent"] == 88.8
    assert root["used_percent"] != data["used_percent"]


@pytest.mark.macos_only
def test_list_disks_live_matches_df_on_macos():
    if not _DATA.exists():
        pytest.skip("not a macOS APFS layout")
    payload = json.loads(prism_local_tools.list_disks_tool())
    by_role = {row["role"]: row for row in payload["disks"]}
    assert "root" in by_role and "data" in by_role

    for role, path in (("root", "/"), ("data", str(_DATA))):
        df_used, df_free, df_capacity = _df_capacity(path)
        row = by_role[role]
        # Transient writes between the tool read and df read; root and Data
        # differ by ~800 GB, so this tolerance cannot hide a swapped volume.
        tolerance = max(64 * 1024**2, int(df_used * 0.01))
        assert abs(row["used_bytes"] - df_used) <= tolerance, (role, row, df_used)
        assert row["used_percent"] == pytest.approx(df_capacity, abs=1.0), (role, row, df_capacity)

    assert by_role["root"]["used_bytes"] != by_role["data"]["used_bytes"]
    assert by_role["root"]["used_percent"] < by_role["data"]["used_percent"]


def _df_capacity(path: str) -> tuple[int, int, float]:
    output = subprocess.check_output(["df", "-Pk", path], text=True).splitlines()
    fields = output[1].split()
    used = int(fields[2]) * 1024
    available = int(fields[3]) * 1024
    return used, available, used / (used + available) * 100


# ---------------------------------------------------------------------------
# system_snapshot: root, data, home are labelled for what they are
# ---------------------------------------------------------------------------


class _FakePsutil:
    def __init__(self, home: str, home_used: int):
        self.home = home
        self.home_used = home_used

    def disk_usage(self, path: str) -> SimpleNamespace:
        if path == "/":
            return _usage(_TOTAL, _ROOT_USED, _FREE, 15.3)
        if path == str(_DATA) or path == self.home:
            return _usage(
                _TOTAL,
                self.home_used,
                _FREE,
                prism_disk_usage.used_percent(self.home_used, _FREE, _TOTAL),
            )
        return _usage(1_000, 100, 900, 10.0)

    def disk_partitions(self, all: bool = False):  # noqa: A002 - psutil's parameter name
        return []


def test_snapshot_separates_root_data_and_home(monkeypatch):
    home = os.path.expanduser("~")
    monkeypatch.setattr(prism_ops_system, "data_mountpoint", lambda: _DATA)

    disk = prism_ops_system._disk_section(_FakePsutil(home, _DATA_USED))

    assert (disk["root"]["path"], disk["root"]["name"], disk["root"]["role"]) == ("/", "System", "root")
    assert disk["root"]["percent"] == 15.3
    assert disk["data"] is not None
    assert (disk["data"]["path"], disk["data"]["name"], disk["data"]["role"]) == (
        str(_DATA),
        "Data",
        "data",
    )
    assert disk["data"]["percent"] == 88.8
    assert disk["home"]["role"] == "home"
    assert disk["home"]["percent"] == 88.8
    assert disk["home"]["volume_mountpoint"] == str(_DATA)
    assert disk["home"]["volume_name"] == "Data"
    assert disk["home"]["used_bytes"] != disk["root"]["used_bytes"]
    assert disk["mounts"] == []


def test_snapshot_home_on_root_volume_is_named_as_root(monkeypatch):
    home = os.path.expanduser("~")
    monkeypatch.setattr(prism_ops_system, "data_mountpoint", lambda: None)

    disk = prism_ops_system._disk_section(_FakePsutil(home, _ROOT_USED))

    assert disk["data"] is None
    assert disk["home"]["volume_mountpoint"] == "/"
    assert disk["home"]["volume_name"] == "System"
    assert disk["home"]["percent"] == 15.3


@pytest.mark.macos_only
def test_live_snapshot_labels_home_volume_as_data():
    if not _DATA.exists():
        pytest.skip("not a macOS APFS layout")
    disk = json.loads(prism_ops_system.system_snapshot_tool())["disk"]

    assert disk["root"]["role"] == "root"
    assert disk["data"]["role"] == "data"
    assert disk["data"]["path"] == str(_DATA)
    assert disk["home"]["role"] == "home"
    assert disk["home"]["volume_mountpoint"] == str(_DATA)
    assert disk["home"]["volume_name"] == "Data"
    assert disk["root"]["percent"] < disk["data"]["percent"]
    assert disk["home"]["percent"] == pytest.approx(disk["data"]["percent"], abs=0.2)
