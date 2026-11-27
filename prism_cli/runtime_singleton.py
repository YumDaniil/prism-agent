"""One Prism Core per runtime home, and no Core left behind when the app exits.

The macOS app can launch a second Core when two app instances run, or when a restart is
re-entered while the previous child is still draining. Both Cores share ``PRISM_HOME``
(SQLite state, sessions, logs), so the second one duplicates work and the UI's WebSocket
is torn down/reopened at random (close codes 1012/1006).

Two guards live here:

* :func:`acquire_core_lock` — an exclusive ``flock`` on ``<runtime home>/core.lock``. The
  kernel drops it when the process dies (including SIGKILL), so a stale file never blocks a
  later launch; a *live* holder is refused with a clear, actionable message.
* :func:`install_parent_watchdog` — a daemon thread that shuts the Core down when the app
  process that launched it disappears. Without it a crashed/force-quit app left an orphan
  Core holding the state DB and the old WebSocket port.
"""

from __future__ import annotations

import atexit
import fcntl
import json
import os
import signal
import sys
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Mapping, Optional

LOCK_FILE_NAME = "core.lock"
PARENT_PID_ENV = "PRISM_PARENT_PID"


class CoreAlreadyRunning(RuntimeError):
    """Another live Prism Core owns this runtime home."""

    def __init__(self, pid: Optional[int], lock_path: Path) -> None:
        self.pid = pid
        self.lock_path = lock_path
        holder = f" (pid {pid})" if pid else ""
        super().__init__(
            f"Prism Core уже запущен{holder} для этого профиля: {lock_path.parent}. "
            "Второй экземпляр Core не запускается, чтобы не повредить сессии и WebSocket. "
            "Закройте другой экземпляр Prism Agent и повторите попытку."
        )


@dataclass(frozen=True)
class CoreLockInfo:
    pid: Optional[int] = None
    port: Optional[int] = None
    started_at: Optional[str] = None


_lock_fd: Optional[int] = None
_lock_path: Optional[Path] = None
_lock_guard = threading.Lock()
_atexit_registered = False


def core_lock_path(runtime_home: str | os.PathLike[str]) -> Path:
    return Path(runtime_home).expanduser() / LOCK_FILE_NAME


def read_core_lock(runtime_home: str | os.PathLike[str]) -> CoreLockInfo:
    """Best-effort metadata for the current holder; never raises."""
    path = core_lock_path(runtime_home)
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return CoreLockInfo()
    if not isinstance(payload, dict):
        return CoreLockInfo()

    def _positive_int(value: object) -> Optional[int]:
        try:
            number = int(value)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            return None
        return number if number > 0 else None

    started_at = payload.get("started_at")
    return CoreLockInfo(
        pid=_positive_int(payload.get("pid")),
        port=_positive_int(payload.get("port")),
        started_at=started_at if isinstance(started_at, str) else None,
    )


def _write_lock_payload(fd: int, *, port: Optional[int], started_at: str) -> None:
    payload = {"pid": os.getpid(), "port": port, "started_at": started_at}
    data = (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")
    os.ftruncate(fd, 0)
    os.lseek(fd, 0, os.SEEK_SET)
    view = memoryview(data)
    while view:
        written = os.write(fd, view)
        if written <= 0:
            raise OSError("short write to the Core lock file")
        view = view[written:]
    os.fsync(fd)


def acquire_core_lock(
    runtime_home: str | os.PathLike[str],
    *,
    port: Optional[int] = None,
) -> Path:
    """Take the exclusive Core lock for *runtime_home*.

    Idempotent inside one process. Raises :class:`CoreAlreadyRunning` when another live
    process holds it. The file is deliberately never unlinked on release: unlinking opens a
    race where two processes lock different inodes with the same path.
    """
    global _lock_fd, _lock_path
    with _lock_guard:
        if _lock_fd is not None and _lock_path is not None:
            # A caller later in boot may learn the port; keep the holder metadata current.
            if port is not None:
                info = read_core_lock(runtime_home)
                _write_lock_payload(
                    _lock_fd,
                    port=port,
                    started_at=info.started_at or datetime.now(timezone.utc).isoformat(timespec="seconds"),
                )
            return _lock_path

        path = core_lock_path(runtime_home)
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            os.set_inheritable(fd, False)  # a forked child must not keep the lock after we exit
        except OSError:
            pass
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            info = read_core_lock(runtime_home)
            os.close(fd)
            raise CoreAlreadyRunning(info.pid, path) from None
        except OSError:
            os.close(fd)
            raise

        try:
            _write_lock_payload(
                fd,
                port=port,
                started_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
            )
        except OSError:
            os.close(fd)
            raise
        _lock_fd = fd
        _lock_path = path
        return path


def release_core_lock() -> None:
    """Release the process's Core lock (also happens automatically on exit)."""
    global _lock_fd, _lock_path
    with _lock_guard:
        if _lock_fd is None:
            return
        fd, _lock_fd = _lock_fd, None
        _lock_path = None
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def parent_is_gone(parent_pid: int, *, getppid=None) -> bool:
    """True when the launching app process is no longer the parent (or no longer alive)."""
    current_parent = (getppid or os.getppid)()
    return current_parent != parent_pid or not _pid_alive(parent_pid)


def _configured_parent_pid(environ: Optional[Mapping[str, str]] = None) -> Optional[int]:
    source = os.environ if environ is None else environ
    raw = (source.get(PARENT_PID_ENV) or "").strip()
    if not raw.isdigit():
        return None
    pid = int(raw)
    return pid if pid > 1 else None


def install_parent_watchdog(
    parent_pid: Optional[int] = None,
    *,
    interval: float = 1.0,
    exit_grace: float = 3.0,
    environ: Optional[Mapping[str, str]] = None,
) -> Optional[threading.Thread]:
    """Shut this Core down when its app parent disappears.

    Returns the daemon thread, or ``None`` outside a launched app (no
    ``PRISM_PARENT_PID`` / explicit pid). The check uses ``getppid`` as well as
    ``kill(pid, 0)`` so a recycled PID cannot keep the orphan alive.
    """
    pid = parent_pid if parent_pid is not None else _configured_parent_pid(environ)
    if pid is None:
        return None

    def _watch() -> None:
        while True:
            if parent_is_gone(pid):
                print(
                    f"Prism Core: parent process {pid} is gone; shutting down to avoid "
                    "an orphan Core.",
                    file=sys.stderr,
                    flush=True,
                )
                try:
                    os.kill(os.getpid(), signal.SIGTERM)
                except OSError:
                    pass
                deadline = time.monotonic() + max(0.0, exit_grace)
                while time.monotonic() < deadline:
                    time.sleep(0.1)
                os._exit(0)  # SIGTERM was ignored or a shutdown handler stalled
            time.sleep(max(0.05, interval))

    thread = threading.Thread(target=_watch, name="prism-parent-watchdog", daemon=True)
    thread.start()
    return thread


def install_core_guard(
    runtime_home: str | os.PathLike[str],
    *,
    port: Optional[int] = None,
    parent_pid: Optional[int] = None,
) -> Path:
    """Acquire the Core lock and start the parent watchdog (idempotent)."""
    global _atexit_registered
    path = acquire_core_lock(runtime_home, port=port)
    if not _atexit_registered:
        atexit.register(release_core_lock)
        _atexit_registered = True
    install_parent_watchdog(parent_pid)
    return path


__all__ = [
    "CoreAlreadyRunning",
    "CoreLockInfo",
    "LOCK_FILE_NAME",
    "PARENT_PID_ENV",
    "acquire_core_lock",
    "core_lock_path",
    "install_core_guard",
    "install_parent_watchdog",
    "parent_is_gone",
    "read_core_lock",
    "release_core_lock",
]
