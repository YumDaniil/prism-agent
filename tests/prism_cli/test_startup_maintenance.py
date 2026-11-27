"""Startup cleanup of artifacts left by earlier Prism builds."""

from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from prism_cli.startup_maintenance import cleanup_runtime_artifacts


def _write(path: Path, text: str = "x", *, age: float = 0.0) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    if age:
        stamp = time.time() - age
        os.utime(path, (stamp, stamp))
    return path


def _planned_stop(home: Path, *, age_seconds: float, target_pid: int = 12345) -> Path:
    written = datetime.now(timezone.utc) - timedelta(seconds=age_seconds)
    return _write(
        home / ".gateway-planned-stop.json",
        json.dumps({"target_pid": target_pid, "written_at": written.isoformat()}),
    )


def test_removes_stale_planned_stop_but_keeps_fresh(tmp_path):
    stale = _planned_stop(tmp_path, age_seconds=3600)
    report = cleanup_runtime_artifacts(tmp_path)
    assert report["planned_stop"] == 1
    assert not stale.exists()

    fresh = _planned_stop(tmp_path, age_seconds=1)
    report = cleanup_runtime_artifacts(tmp_path)
    assert report["planned_stop"] == 0
    assert fresh.exists()


def test_removes_old_idle_locks_and_keeps_fresh(tmp_path):
    old = _write(tmp_path / "auth.lock", age=48 * 3600)
    fresh = _write(tmp_path / "state.db.quarantine.lock", age=60)
    report = cleanup_runtime_artifacts(tmp_path)
    assert report["locks"] == 1
    assert not old.exists()
    assert fresh.exists()


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX flock semantics")
def test_keeps_a_lock_held_by_another_process(tmp_path):
    import fcntl

    lock = _write(tmp_path / "state.db.fts_rebuild.lock", age=48 * 3600)
    with lock.open("a+b") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            report = cleanup_runtime_artifacts(tmp_path)
            assert report["locks"] == 0
            assert lock.exists()
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)

    report = cleanup_runtime_artifacts(tmp_path)
    assert report["locks"] == 1
    assert not lock.exists()


def test_removes_only_old_request_dumps(tmp_path):
    old = _write(tmp_path / "sessions" / "request_dump_a_1.json", age=8 * 24 * 3600)
    recent = _write(tmp_path / "sessions" / "request_dump_b_2.json", age=2 * 24 * 3600)
    keep = _write(tmp_path / "sessions" / "20260101_000000.json", age=30 * 24 * 3600)
    logs_old = _write(tmp_path / "logs" / "request_dump_c_3.json", age=9 * 24 * 3600)

    report = cleanup_runtime_artifacts(tmp_path)

    assert report["request_dumps"] == 2
    assert not old.exists() and not logs_old.exists()
    assert recent.exists() and keep.exists()


def test_never_follows_a_symlink(tmp_path):
    outside = _write(tmp_path / "outside.json", age=30 * 24 * 3600)
    link = tmp_path / "sessions" / "request_dump_link.json"
    link.parent.mkdir(parents=True, exist_ok=True)
    try:
        link.symlink_to(outside)
        old = time.time() - 30 * 24 * 3600
        os.utime(link, (old, old), follow_symlinks=False)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks unavailable")

    cleanup_runtime_artifacts(tmp_path)

    assert outside.exists()
    assert link.is_symlink()


def test_missing_home_is_a_noop(tmp_path):
    report = cleanup_runtime_artifacts(tmp_path / "does-not-exist")
    assert report == {"planned_stop": 0, "locks": 0, "request_dumps": 0}
