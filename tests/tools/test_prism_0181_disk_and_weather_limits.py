"""Regressions for the two P3 findings of the 0.1.7.20 self-test report."""

from __future__ import annotations

import json
import time


def test_disk_rows_explain_the_apfs_container_versus_volume_numbers():
    from tools.prism_local_tools import list_disks_tool

    payload = json.loads(list_disks_tool())
    disks = payload.get("disks") or []
    assert disks, payload

    root = next((d for d in disks if d.get("mountpoint") == "/"), disks[0])
    assert "total_bytes_kind" in root
    assert "volume_capacity_bytes" in root
    # The capacity the percentage divides by is used + free, never the container.
    if root.get("used_bytes") is not None and root.get("free_bytes") is not None:
        assert root["volume_capacity_bytes"] == root["used_bytes"] + root["free_bytes"]
    if root.get("total_bytes") and root["total_bytes_kind"] == "container":
        assert root["total_bytes"] > root["volume_capacity_bytes"]


def test_a_slow_provider_attempt_is_cut_at_its_budget():
    from tools.prism_daily_tools import _call_with_deadline

    started = time.monotonic()
    try:
        _call_with_deadline(lambda: time.sleep(3), 0.4, "slow-provider")
    except TimeoutError as exc:
        assert "0.4" in str(exc) or "бюджет" in str(exc)
    else:  # pragma: no cover - the deadline must fire
        raise AssertionError("the attempt was not cut at its budget")

    assert time.monotonic() - started < 2.0


def test_a_fast_provider_attempt_returns_its_value():
    from tools.prism_daily_tools import _call_with_deadline

    assert _call_with_deadline(lambda: {"ok": True}, 5, "fast-provider") == {"ok": True}
