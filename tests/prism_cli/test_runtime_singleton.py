"""One Core per runtime home, and no orphan Core after a force-quit parent."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from prism_cli.runtime_singleton import (
    CoreAlreadyRunning,
    acquire_core_lock,
    read_core_lock,
    release_core_lock,
)

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def _release_after_test():
    release_core_lock()
    yield
    release_core_lock()


def _holder(home: Path, port: int = 23123) -> subprocess.Popen:
    code = (
        "import sys, time\n"
        "from prism_cli.runtime_singleton import acquire_core_lock\n"
        "acquire_core_lock(sys.argv[1], port=int(sys.argv[2]))\n"
        "print('ready', flush=True)\n"
        "time.sleep(60)\n"
    )
    proc = subprocess.Popen(
        [sys.executable, "-c", code, str(home), str(port)],
        cwd=REPO,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    assert proc.stdout is not None
    assert proc.stdout.readline().strip() == "ready"
    return proc


def _stop(proc: subprocess.Popen) -> None:
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)


def test_second_process_is_refused_with_holder_pid(tmp_path):
    home = tmp_path / "runtime"
    holder = _holder(home)
    try:
        with pytest.raises(CoreAlreadyRunning) as excinfo:
            acquire_core_lock(home)
        assert excinfo.value.pid == holder.pid
        info = read_core_lock(home)
        assert info.pid == holder.pid
        assert info.port == 23123
        assert "Prism Core уже запущен" in str(excinfo.value)
    finally:
        _stop(holder)


def test_lock_is_released_when_holder_dies(tmp_path):
    home = tmp_path / "runtime"
    holder = _holder(home)
    _stop(holder)

    deadline = time.monotonic() + 5
    while True:
        try:
            path = acquire_core_lock(home)
            break
        except CoreAlreadyRunning:
            if time.monotonic() > deadline:
                raise
            time.sleep(0.05)
    assert path.exists()
    assert read_core_lock(home).pid == os.getpid()


def test_stale_lock_file_does_not_block(tmp_path):
    home = tmp_path / "runtime"
    home.mkdir()
    (home / "core.lock").write_text('{"pid": 999999, "port": 1}\n', encoding="utf-8")

    assert acquire_core_lock(home).exists()
    assert read_core_lock(home).pid == os.getpid()


def test_idempotent_acquire_updates_missing_port(tmp_path):
    home = tmp_path / "runtime"
    acquire_core_lock(home)
    assert read_core_lock(home).port is None
    acquire_core_lock(home, port=24567)
    info = read_core_lock(home)
    assert info.pid == os.getpid()
    assert info.port == 24567


def _process_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    result = subprocess.run(
        ["ps", "-p", str(pid), "-o", "stat="],
        capture_output=True, text=True, check=False,
    )
    state = result.stdout.strip()
    return bool(state) and not state.startswith("Z")


PARENT_CODE = r"""
import os, subprocess, sys, time
child_code = (
    "import sys, time\n"
    "from prism_cli.runtime_singleton import install_parent_watchdog\n"
    "install_parent_watchdog(interval=0.1, exit_grace=0.2)\n"
    "print('ready', flush=True)\n"
    "time.sleep(60)\n"
)
child = subprocess.Popen(
    [sys.executable, "-c", child_code],
    cwd=sys.argv[1],
    env={**os.environ, "PRISM_PARENT_PID": str(os.getpid())},
    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
)
print(child.pid, flush=True)
time.sleep(60)
"""


def test_watchdog_stops_core_when_app_parent_disappears(tmp_path):
    parent = subprocess.Popen(
        [sys.executable, "-c", PARENT_CODE, str(REPO)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    child_pid = None
    try:
        assert parent.stdout is not None
        child_pid = int(parent.stdout.readline().strip())
        time.sleep(0.4)  # let the child install the watchdog
        parent.kill()
        parent.wait(timeout=5)

        deadline = time.monotonic() + 8
        while _process_alive(child_pid):
            if time.monotonic() > deadline:
                pytest.fail("Core survived its parent; orphan watchdog did not fire")
            time.sleep(0.1)
    finally:
        if parent.poll() is None:
            parent.kill()
            parent.wait(timeout=5)
        if child_pid and _process_alive(child_pid):
            try:
                os.kill(child_pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
