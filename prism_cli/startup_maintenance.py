"""One-time cleanup of artifacts left behind by earlier Prism builds.

The private-beta runtime home accumulates small control files whose owning
process is long gone:

* ``.gateway-planned-stop.json`` — a 60-second takeover marker; a stale one can
  make the next shutdown look planned and hide an unclean exit;
* ``state.db.quarantine.lock`` / ``state.db.fts_rebuild.lock`` / ``auth.lock`` —
  advisory lock files.  The kernel releases the lock when the holder dies, but
  the zero-byte file stays forever;
* ``request_dump_*.json`` — request breadcrumbs written on provider errors.
  They are useful for a few days and then only consume space.

Safety rules: only regular files (never symlinks), only paths directly under the
runtime home, only files older than the configured age, and a lock file is
removed only while this process holds its exclusive non-blocking lock — so an
active holder is never deleted.
"""

from __future__ import annotations

import json
import logging
import os
import stat
import sys
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, Optional

logger = logging.getLogger("prism_cli.startup_maintenance")

PLANNED_STOP_FILENAME = ".gateway-planned-stop.json"
PLANNED_STOP_TTL_SECONDS = 300.0

# Zero-byte advisory locks.  Their owners may hold them for the whole process
# lifetime, so age alone is not enough — we also take the lock before unlinking.
LOCK_FILENAMES = (
    "state.db.quarantine.lock",
    "state.db.fts_rebuild.lock",
    "auth.lock",
)
LOCK_MIN_AGE_SECONDS = 24 * 60 * 60

REQUEST_DUMP_GLOBS = (
    ("sessions", "request_dump_*.json"),
    ("logs", "request_dump_*.json"),
)
REQUEST_DUMP_MAX_AGE_SECONDS = 7 * 24 * 60 * 60
# Even when a caller lowers the retention (tests), a file written within this
# window is treated as live and kept.
REQUEST_DUMP_ACTIVE_GRACE_SECONDS = 60 * 60


def _is_regular_file(path: Path) -> bool:
    try:
        mode = path.lstat().st_mode
    except OSError:
        return False
    return stat.S_ISREG(mode)


def _age_seconds(path: Path, now: float) -> Optional[float]:
    try:
        return max(0.0, now - path.lstat().st_mtime)
    except OSError:
        return None


def _unlink_if_regular(path: Path) -> bool:
    if not _is_regular_file(path):
        return False
    try:
        path.unlink()
        return True
    except OSError as exc:
        logger.debug("Could not remove %s: %s", path, exc)
        return False


@contextmanager
def _exclusive_file_lock(path: Path) -> Iterator[tuple[bool, Any]]:
    """Hold an exclusive non-blocking advisory lock on *path*; yields (acquired, handle)."""
    handle = None
    acquired = False
    try:
        # O_RDWR (no O_CREAT): probing a vanished lock must not recreate it.
        fd = os.open(path, os.O_RDWR)
        handle = os.fdopen(fd, "r+b")
        if sys.platform == "win32":
            import msvcrt

            if os.fstat(fd).st_size == 0:
                handle.write(b" ")
                handle.flush()
            handle.seek(0)
            try:
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                acquired = True
            except OSError:
                acquired = False
        else:
            import fcntl

            try:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                acquired = True
            except OSError:
                acquired = False
        yield acquired, handle
    except OSError:
        yield False, None
    finally:
        if handle is not None:
            try:
                if acquired:
                    if sys.platform == "win32":
                        import msvcrt

                        handle.seek(0)
                        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                    else:
                        import fcntl

                        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            except (OSError, ImportError):
                pass
            finally:
                handle.close()


def _remove_stale_lock(path: Path, *, now: float, min_age: float) -> bool:
    """Remove *path* only when it is old and no live process holds its lock."""
    age = _age_seconds(path, now)
    if age is None or age < min_age or not _is_regular_file(path):
        return False
    with _exclusive_file_lock(path) as (acquired, handle):
        if not acquired or handle is None:
            logger.debug("Keeping live lock file %s", path)
            return False
        # Re-check after acquiring: the path may have been replaced by a fresh lock.
        age = _age_seconds(path, now)
        if age is None or age < min_age:
            return False
        try:
            if os.fstat(handle.fileno()).st_ino != path.lstat().st_ino:
                return False  # a different file now owns this name; not ours to delete
        except OSError:
            return False
        return _unlink_if_regular(path)


def _planned_stop_age(path: Path, now: float) -> Optional[float]:
    """Age of a planned-stop marker, from ``written_at`` when parseable else mtime."""
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        record = None
    written_at = record.get("written_at") if isinstance(record, dict) else None
    if isinstance(written_at, str):
        try:
            parsed = datetime.fromisoformat(written_at)
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            return max(0.0, (datetime.now(timezone.utc) - parsed).total_seconds())
        except ValueError:
            pass
    return _age_seconds(path, now)


def cleanup_runtime_artifacts(
    home: Path | str,
    *,
    now: Optional[float] = None,
    lock_min_age: float = LOCK_MIN_AGE_SECONDS,
    request_dump_max_age: float = REQUEST_DUMP_MAX_AGE_SECONDS,
    planned_stop_ttl: float = PLANNED_STOP_TTL_SECONDS,
) -> Dict[str, int]:
    """Best-effort cleanup under *home*; returns per-category removal counts.

    Never raises: startup maintenance must not be able to block the Core.
    """
    report: Dict[str, int] = {"planned_stop": 0, "locks": 0, "request_dumps": 0}
    try:
        root = Path(home).expanduser()
        current = time.time() if now is None else float(now)
        if root.is_symlink() or not root.is_dir():
            return report

        marker = root / PLANNED_STOP_FILENAME
        if _is_regular_file(marker):
            age = _planned_stop_age(marker, current)
            if age is not None and age > planned_stop_ttl and _unlink_if_regular(marker):
                report["planned_stop"] += 1

        for name in LOCK_FILENAMES:
            if _remove_stale_lock(root / name, now=current, min_age=lock_min_age):
                report["locks"] += 1

        cutoff = max(0.0, request_dump_max_age - REQUEST_DUMP_ACTIVE_GRACE_SECONDS)
        for directory, pattern in REQUEST_DUMP_GLOBS:
            base = root / directory
            if base.is_symlink() or not base.is_dir():
                continue
            try:
                candidates = list(base.glob(pattern))
            except OSError:
                continue
            for candidate in candidates:
                age = _age_seconds(candidate, current)
                if age is None or age < max(cutoff, REQUEST_DUMP_ACTIVE_GRACE_SECONDS):
                    continue
                if _unlink_if_regular(candidate):
                    report["request_dumps"] += 1
    except Exception as exc:  # noqa: BLE001 - maintenance is best effort
        logger.warning("Startup artifact cleanup failed: %s", exc, exc_info=True)
    return report


__all__ = ["cleanup_runtime_artifacts", "LOCK_FILENAMES", "PLANNED_STOP_FILENAME"]
