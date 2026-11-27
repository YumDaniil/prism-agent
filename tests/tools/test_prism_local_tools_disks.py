"""list_disks must never report negative/contradictory usage as fact."""

from __future__ import annotations

import json
from collections import namedtuple
from pathlib import Path

from tools import prism_local_tools


_Usage = namedtuple("usage", "total used free")


def _patch_usage(monkeypatch, value):
    if isinstance(value, BaseException):
        def _raise(_p):
            raise value

        monkeypatch.setattr(prism_local_tools, "usage_for_path", _raise)
    else:
        monkeypatch.setattr(prism_local_tools, "usage_for_path", lambda _p: value)


def test_normal_usage_is_reported(monkeypatch):
    _patch_usage(monkeypatch, _Usage(1000, 400, 600))
    entry = prism_local_tools._disk_usage_entry(Path("/"))
    assert entry == {
        "mountpoint": "/",
        "total_bytes": 1000,
        "total_bytes_kind": "volume",
        "volume_capacity_bytes": 1000,
        "used_bytes": 400,
        "free_bytes": 600,
        "used_percent": 40.0,
    }


def test_used_bytes_is_not_reconstructed_as_total_minus_free(monkeypatch):
    """APFS: used + free < total; total-free would report the container's used bytes."""
    _patch_usage(monkeypatch, _Usage(1000, 150, 850))
    entry = prism_local_tools._disk_usage_entry(Path("/"))
    assert entry["used_bytes"] == 150
    assert entry["used_percent"] == 15.0


def test_negative_free_space_becomes_unknown(monkeypatch):
    """WebDAV/FUSE mounts can answer free < 0 (bpo-style statvfs overflow)."""
    _patch_usage(monkeypatch, _Usage(1000, 1200, -200))
    entry = prism_local_tools._disk_usage_entry(Path("/Volumes/webdav"))
    assert entry["total_bytes"] == 1000
    assert entry["used_bytes"] is None
    assert entry["free_bytes"] is None
    assert entry["used_percent"] is None


def test_free_greater_than_total_becomes_unknown(monkeypatch):
    _patch_usage(monkeypatch, _Usage(1000, -50, 1500))
    entry = prism_local_tools._disk_usage_entry(Path("/Volumes/odd"))
    assert entry["used_bytes"] is None
    assert entry["used_percent"] is None


def test_zero_total_marks_every_value_unknown(monkeypatch):
    _patch_usage(monkeypatch, _Usage(0, 0, 0))
    entry = prism_local_tools._disk_usage_entry(Path("/Volumes/empty"))
    assert entry["total_bytes"] is None
    assert entry["used_bytes"] is None
    assert entry["used_percent"] is None


def test_unreadable_mount_is_skipped(monkeypatch):
    _patch_usage(monkeypatch, OSError("statvfs failed"))
    assert prism_local_tools._disk_usage_entry(Path("/bad")) is None


def test_tool_serializes_all_disks(monkeypatch, tmp_path):
    monkeypatch.setattr(prism_local_tools.sys, "platform", "linux")
    monkeypatch.setattr(Path, "iterdir", lambda self: iter(()))
    monkeypatch.setattr(prism_local_tools, "data_mountpoint", lambda: None)
    _patch_usage(monkeypatch, _Usage(1000, 900, 100))
    payload = json.loads(prism_local_tools.list_disks_tool())
    assert payload["disks"][0]["mountpoint"] == "/"
    assert payload["disks"][0]["used_percent"] == 90.0
