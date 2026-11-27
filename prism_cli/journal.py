"""One writer for the Core journal: complete lines, never interleaved JSON.

The desktop app launches the Core with stdout AND stderr pointing at the same
``<runtime home>/logs/core.log`` handle, so a Python stream that buffers a JSON
frame and a log record that flushes mid-frame can interleave inside one line.
The result is torn JSON in the journal and unreadable diagnostics.

This module replaces both streams with ONE lock-shared writer over an
``O_APPEND`` descriptor: every completed line leaves as a single ``write(2)``,
and stdout/stderr cannot race each other because they are the same object.

Install once, as the very first thing a Prism process does — before
``tui_gateway.server`` captures ``sys.stdout`` for its stdio transport.
"""

from __future__ import annotations

import io
import os
import sys
import threading
from pathlib import Path
from typing import Any, Mapping, Optional

_installed = False
_install_lock = threading.Lock()

# Bounds the Core journal.  Without rotation every build's tracebacks and launch
# banners accumulate in one file forever (the 0.1.5.x journal already held weeks
# of unrelated runs), which buries the current crash.
DEFAULT_CORE_LOG_MAX_BYTES = 2 * 1024 * 1024
DEFAULT_CORE_LOG_BACKUPS = 3


def _env_int(name: str, default: int, *, minimum: int = 0) -> int:
    try:
        return max(minimum, int(os.environ.get(name, "").strip()))
    except (TypeError, ValueError):
        return default


def rotate_journal(path: Path | str, *, max_bytes: Optional[int] = None,
                   backups: Optional[int] = None) -> list[Path]:
    """Rotate *path* to ``.1``…``.N`` when it exceeds *max_bytes*.

    Returns the files touched (newest first).  Best effort: an unreadable or
    non-regular file is left untouched.  Rotation is skipped for empty files and
    when *backups* is zero (keep truncating behaviour explicit: callers that pass
    ``backups=0`` opt out entirely rather than silently deleting the journal).
    """
    target = Path(path)
    limit = _env_int("PRISM_CORE_LOG_MAX_BYTES", DEFAULT_CORE_LOG_MAX_BYTES) \
        if max_bytes is None else max(0, int(max_bytes))
    keep = _env_int("PRISM_CORE_LOG_BACKUPS", DEFAULT_CORE_LOG_BACKUPS) \
        if backups is None else max(0, int(backups))
    if limit <= 0 or keep <= 0:
        return []
    try:
        if target.is_symlink() or not target.is_file():
            return []
        if target.stat().st_size <= limit:
            return []
    except OSError:
        return []

    touched: list[Path] = []
    # Drop the oldest, then shift .N-1 -> .N so at most `keep` archives remain.
    try:
        for index in range(keep, 0, -1):
            source = target.with_name(f"{target.name}.{index}")
            if not source.exists():
                continue
            if index == keep:
                source.unlink()
                touched.append(source)
                continue
            destination = target.with_name(f"{target.name}.{index + 1}")
            os.replace(source, destination)
            touched.append(destination)
        rotated = target.with_name(f"{target.name}.1")
        os.replace(target, rotated)
        touched.append(rotated)
    except OSError:
        return touched
    return touched



def _journal_path(environ: Mapping[str, str] | None = None) -> Path | None:
    source = os.environ if environ is None else environ
    for name in ("PRISM_PRIVATE_BETA_RUNTIME_HOME", "PRISM_HOME", "HERMES_HOME"):
        value = (source.get(name) or "").strip()
        if value:
            return Path(value).expanduser() / "logs" / "core.log"
    return None


def _write_all(fd: int, data: bytes) -> None:
    view = memoryview(data)
    while view:
        written = os.write(fd, view)
        if written <= 0:
            raise OSError("short write to the Core journal")
        view = view[written:]


class _RawJournal:
    """``sys.stdout.buffer``-shaped adapter; bytes are appended as-is."""

    def __init__(self, stream: "AtomicLineStream") -> None:
        self._stream = stream

    def write(self, data: bytes | bytearray) -> int:
        if not data:
            return 0
        self._stream._write_bytes(bytes(data))
        return len(data)

    def flush(self) -> None:
        self._stream.flush()

    def writable(self) -> bool:
        return True


class AtomicLineStream(io.TextIOBase):
    """Text stream that emits each complete line with one append write."""

    encoding = "utf-8"
    errors = "replace"
    newlines = None

    def __init__(self, fd: int) -> None:
        super().__init__()
        self._fd = fd
        self._lock = threading.RLock()
        self._buffer = ""
        self.buffer = _RawJournal(self)

    # -- identity ---------------------------------------------------------
    def fileno(self) -> int:
        return self._fd

    def isatty(self) -> bool:
        return False

    def writable(self) -> bool:
        return True

    def readable(self) -> bool:
        return False

    def seekable(self) -> bool:
        return False

    def reconfigure(self, **_: Any) -> None:  # libraries call this defensively
        return None

    # -- writes -----------------------------------------------------------
    def _write_bytes(self, data: bytes) -> None:
        if not data:
            return
        with self._lock:
            _write_all(self._fd, data)

    def write(self, text: str) -> int:  # type: ignore[override]
        if not isinstance(text, str):
            text = str(text)
        if not text:
            return 0
        with self._lock:
            self._buffer += text
            if "\n" not in self._buffer:
                return len(text)
            head, _, tail = self._buffer.rpartition("\n")
            self._buffer = tail
            _write_all(self._fd, (head + "\n").encode(self.encoding, self.errors))
        return len(text)

    def writelines(self, lines) -> None:  # type: ignore[override]
        for line in lines:
            self.write(line)

    def flush(self) -> None:
        with self._lock:
            if self._buffer:
                _write_all(self._fd, self._buffer.encode(self.encoding, self.errors))
                self._buffer = ""
            try:
                os.fsync(self._fd)
            except OSError:
                pass

    def close(self) -> None:  # never close the process's journal fd
        self.flush()


def install_journal_streams(environ: Mapping[str, str] | None = None) -> bool:
    """Route Python stdout/stderr through one atomic line writer.

    No-op (returns False) outside a Prism runtime: the shared Hermes CLI keeps
    its normal streams. Idempotent.
    """
    global _installed
    with _install_lock:
        if _installed:
            return True
        source = os.environ if environ is None else environ
        # Only the bundled Prism app (or its manual launcher) owns this journal.
        if not ((source.get("PRISM_PRIVATE_BETA_RUNTIME_HOME") or "").strip()
                or (source.get("PRISM_CLI") or "").strip()):
            return False
        path = _journal_path(source)
        if path is None:
            return False
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            # Bound the journal before this run appends to it; a failed rotation
            # must never prevent the Core from starting.
            try:
                rotate_journal(path)
            except OSError:
                pass
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        except OSError:
            return False
        # The child inherits stdout/stderr as two descriptors of the same file;
        # point both at our append descriptor so raw fd writes stay in the journal too.
        for target in (1, 2):
            try:
                os.dup2(fd, target)
            except OSError:
                pass
        stream = AtomicLineStream(fd)
        sys.stdout = stream  # type: ignore[assignment]
        sys.stderr = stream  # type: ignore[assignment]
        _installed = True
        return True


__all__ = ["AtomicLineStream", "install_journal_streams"]
