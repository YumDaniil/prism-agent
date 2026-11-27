"""Safe, bounded workspace snapshots used by the technical Coder MVP."""
from __future__ import annotations

import ctypes
from dataclasses import dataclass
from difflib import unified_diff
import errno
import json
import os
from pathlib import Path
import re
import stat
import sys
from typing import Mapping
import uuid

_SECRET_NAMES = frozenset({".env", ".env.local", ".envrc", "credentials.json", "secrets.json"})
_SECRET_PARTS = ("token", "secret", "password", "credential", "api_key", "apikey", "private_key")
_SECRET_KEY_PARTS = ("token", "secret", "password", "credential", "apikey", "accesskey", "privatekey", "authorization")
_SECRET_LINE = re.compile(r"(?i)(token|secret|password|credential|api[_-]?key|access[_-]?key|private[_-]?key|authorization)\s*[:=]")
_IGNORED_DIRS = frozenset({".git", ".prism", ".hermes", "__pycache__", ".pytest_cache"})
MAX_SNAPSHOT_FILE_BYTES = 64_000
MAX_SNAPSHOT_FILES = 1_000
MAX_SNAPSHOT_TOTAL_BYTES = 4 * 1024 * 1024
MAX_SNAPSHOT_ENTRIES = 100_000
MAX_SNAPSHOT_DEPTH = 128


def _is_secret_key(value: object) -> bool:
    normalized = re.sub(r"[^a-z0-9]", "", str(value).lower())
    return normalized == "auth" or any(part in normalized for part in _SECRET_KEY_PARTS)


def _redact_string(value: str) -> tuple[str, bool]:
    if value.lstrip().startswith(("{", "[")):
        try:
            parsed = json.loads(value)
        except (TypeError, ValueError):
            pass
        else:
            safe, changed = _redact_json(parsed)
            if changed:
                return json.dumps(safe, ensure_ascii=False, indent=2), True
    redacted = "\n".join(
        "[REDACTED]" if _SECRET_LINE.search(line) else line
        for line in value.splitlines()
    )
    return redacted, redacted != value


def _redact_json(value: object) -> tuple[object, bool]:
    if isinstance(value, dict):
        result: dict[str, object] = {}
        changed = False
        for key, item in value.items():
            if _is_secret_key(key):
                result[key] = "[REDACTED]"
                changed = True
            else:
                result[key], item_changed = _redact_json(item)
                changed |= item_changed
        return result, changed
    if isinstance(value, list):
        result = []
        changed = False
        for item in value:
            safe_item, item_changed = _redact_json(item)
            result.append(safe_item)
            changed |= item_changed
        return result, changed
    if isinstance(value, str):
        return _redact_string(value)
    return value, False


@dataclass(frozen=True)
class WorkspaceSnapshot:
    files: Mapping[str, str]
    max_bytes: int = MAX_SNAPSHOT_FILE_BYTES
    max_files: int = MAX_SNAPSHOT_FILES
    max_total_bytes: int = MAX_SNAPSHOT_TOTAL_BYTES

    @property
    def changed_files(self) -> tuple[str, ...]:
        return tuple(sorted(self.files))


def validate_workspace(value: str | Path) -> Path:
    root = Path(value).expanduser()
    if not root.is_dir():
        raise ValueError("invalid_workspace")
    resolved = root.resolve()
    # ``/`` is the default Prism scope; an existing directory is a valid
    # workspace.  Only a missing/unresolvable path is refused.
    from .workspace_policy import is_forbidden_workspace_root

    if is_forbidden_workspace_root(resolved):
        raise ValueError("invalid_workspace")
    return resolved


def resolve_workspace_path(root: Path, target: str, *, allow_missing: bool = True) -> Path:
    if not isinstance(target, str) or not target.strip() or Path(target).is_absolute():
        raise ValueError("invalid_workspace")
    path = (root / target).resolve(strict=False)
    try:
        path.relative_to(root)
    except ValueError as exc:
        raise ValueError("invalid_workspace") from exc
    if not allow_missing and not path.exists():
        raise ValueError("missing_target")
    return path


class WorkspacePathError(ValueError):
    """A workspace component could not be opened without following links."""


def _workspace_root_path(root: Path) -> Path:
    root_path = Path(root).expanduser()
    if not root_path.is_absolute() or ".." in root_path.parts:
        raise WorkspacePathError("invalid_workspace")
    from .workspace_policy import is_forbidden_workspace_root

    if is_forbidden_workspace_root(root_path):
        raise WorkspacePathError("invalid_workspace")
    return root_path


def _workspace_root_and_parts(
    root: Path, target: str, *, allow_absolute: bool = False,
) -> tuple[Path, tuple[str, ...]]:
    if not isinstance(target, str) or not target.strip() or "\x00" in target:
        raise WorkspacePathError("invalid_workspace")
    canonical_root = _workspace_root_path(root)
    candidate = Path(target).expanduser()
    if candidate.is_absolute():
        if not allow_absolute:
            raise WorkspacePathError("invalid_workspace")
        try:
            candidate = candidate.relative_to(canonical_root)
        except ValueError as exc:
            raise WorkspacePathError("invalid_workspace") from exc
    parts: list[str] = []
    for part in candidate.parts:
        if part in ("", "."):
            continue
        if part == "..":
            if not parts:
                raise WorkspacePathError("invalid_workspace")
            parts.pop()
        else:
            parts.append(part)
    if not parts:
        raise WorkspacePathError("invalid_workspace")
    return canonical_root, tuple(parts)


def workspace_path(root: Path, target: str, *, allow_absolute: bool = False) -> Path:
    """Return a lexically contained path without resolving its child entries."""
    canonical_root, parts = _workspace_root_and_parts(root, target, allow_absolute=allow_absolute)
    return canonical_root.joinpath(*parts)


def _directory_open_flags() -> int:
    if not hasattr(os, "O_NOFOLLOW") or not hasattr(os, "O_DIRECTORY") or os.open not in os.supports_dir_fd:
        raise WorkspacePathError("workspace_filesystem_unsupported")
    return os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)


def _open_workspace_root(root: Path) -> int:
    root_path = _workspace_root_path(root)
    flags = _directory_open_flags()
    current_fd = os.open(os.sep, flags)
    try:
        for part in root_path.parts[1:]:
            next_fd = os.open(part, flags, dir_fd=current_fd)
            os.close(current_fd)
            current_fd = next_fd
        if not stat.S_ISDIR(os.fstat(current_fd).st_mode):
            raise WorkspacePathError("invalid_workspace")
        return current_fd
    except OSError as exc:
        os.close(current_fd)
        if exc.errno in (errno.ELOOP, errno.ENOTDIR):
            raise WorkspacePathError("invalid_workspace") from exc
        raise
    except Exception:
        os.close(current_fd)
        raise


def _open_parent_fd(
    root_fd: int, parts: tuple[str, ...], *, create_parents: bool = False,
) -> tuple[int, str]:
    flags = _directory_open_flags()
    current_fd = os.dup(root_fd)
    try:
        for part in parts[:-1]:
            try:
                next_fd = os.open(part, flags, dir_fd=current_fd)
            except FileNotFoundError:
                if not create_parents:
                    raise
                try:
                    os.mkdir(part, mode=0o700, dir_fd=current_fd)
                except FileExistsError:
                    pass
                next_fd = os.open(part, flags, dir_fd=current_fd)
            os.close(current_fd)
            current_fd = next_fd
        return current_fd, parts[-1]
    except OSError as exc:
        os.close(current_fd)
        if exc.errno in (errno.ELOOP, errno.ENOTDIR):
            raise WorkspacePathError("invalid_workspace") from exc
        raise
    except Exception:
        os.close(current_fd)
        raise


def _read_fd(fd: int, limit: int | None) -> bytes:
    chunks: list[bytes] = []
    remaining = limit
    while remaining is None or remaining > 0:
        chunk = os.read(fd, 64 * 1024 if remaining is None else min(64 * 1024, remaining))
        if not chunk:
            break
        chunks.append(chunk)
        if remaining is not None:
            remaining -= len(chunk)
    return b"".join(chunks)


def read_workspace_bytes(
    root: Path,
    target: str,
    *,
    max_bytes: int | None = None,
    truncate: bool = False,
    allow_absolute: bool = False,
) -> tuple[bytes, int]:
    """Read a regular workspace file through no-follow directory descriptors.

    ``max_bytes`` bounds bytes read. When ``truncate`` is false, one extra byte
    is read so callers can detect a file that exceeds the requested size.
    The returned size is at least the opened file's initial ``st_size``.
    """
    if max_bytes is not None and max_bytes < 1:
        raise ValueError("invalid_file_limit")
    _canonical_root, parts = _workspace_root_and_parts(root, target, allow_absolute=allow_absolute)
    root_fd = _open_workspace_root(_canonical_root)
    parent_fd = -1
    file_fd = -1
    try:
        parent_fd, name = _open_parent_fd(root_fd, parts)
        flags = os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NONBLOCK", 0)
        try:
            file_fd = os.open(name, flags, dir_fd=parent_fd)
        except OSError as exc:
            if exc.errno in (errno.ELOOP, errno.ENOTDIR):
                raise WorkspacePathError("invalid_workspace") from exc
            raise
        file_stat = os.fstat(file_fd)
        if not stat.S_ISREG(file_stat.st_mode):
            raise WorkspacePathError("invalid_workspace")
        read_limit = None
        if max_bytes is not None:
            read_limit = max_bytes if truncate else max_bytes + 1
        raw = _read_fd(file_fd, read_limit)
        if truncate and max_bytes is not None:
            raw = raw[:max_bytes]
        return raw, max(file_stat.st_size, len(raw))
    finally:
        if file_fd >= 0:
            os.close(file_fd)
        if parent_fd >= 0:
            os.close(parent_fd)
        os.close(root_fd)


def workspace_file_exists(root: Path, target: str, *, allow_absolute: bool = False) -> bool:
    """Check a workspace regular-file entry without following any symlink."""
    _canonical_root, parts = _workspace_root_and_parts(root, target, allow_absolute=allow_absolute)
    root_fd = _open_workspace_root(_canonical_root)
    parent_fd = -1
    try:
        try:
            parent_fd, name = _open_parent_fd(root_fd, parts)
        except FileNotFoundError:
            return False
        try:
            entry_stat = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
        except FileNotFoundError:
            return False
        if not stat.S_ISREG(entry_stat.st_mode):
            raise WorkspacePathError("invalid_workspace")
        return True
    finally:
        if parent_fd >= 0:
            os.close(parent_fd)
        os.close(root_fd)


def _rename_exclusive_at(dir_fd: int, source: str, target: str) -> None:
    if sys.platform == "darwin":
        symbol = "renameatx_np"
        flags = 0x00000004  # Darwin RENAME_EXCL
    elif sys.platform.startswith("linux"):
        symbol = "renameat2"
        flags = 0x00000001  # Linux RENAME_NOREPLACE
    else:
        raise WorkspacePathError("secure_no_overwrite_unavailable")
    try:
        rename_exclusive = getattr(ctypes.CDLL(None, use_errno=True), symbol)
    except (AttributeError, OSError) as exc:
        raise WorkspacePathError("secure_no_overwrite_unavailable") from exc
    rename_exclusive.argtypes = (
        ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint,
    )
    rename_exclusive.restype = ctypes.c_int
    ctypes.set_errno(0)
    result = rename_exclusive(
        dir_fd, os.fsencode(source), dir_fd, os.fsencode(target), flags,
    )
    if result == 0:
        return
    error = ctypes.get_errno()
    if error == errno.EEXIST:
        raise FileExistsError(error, os.strerror(error), target)
    raise OSError(error, os.strerror(error), target)


def write_workspace_bytes(
    root: Path,
    target: str,
    content: bytes,
    *,
    overwrite: bool = False,
) -> bytes:
    """Atomically publish bytes using only root-relative no-follow operations."""
    if not isinstance(content, bytes):
        raise TypeError("content_must_be_bytes")
    if os.mkdir not in os.supports_dir_fd or os.rename not in os.supports_dir_fd or os.unlink not in os.supports_dir_fd:
        raise WorkspacePathError("workspace_filesystem_unsupported")
    _canonical_root, parts = _workspace_root_and_parts(root, target)
    root_fd = _open_workspace_root(_canonical_root)
    parent_fd = -1
    temporary_fd = -1
    readback_fd = -1
    temporary_name: str | None = None
    published = False
    try:
        parent_fd, name = _open_parent_fd(root_fd, parts, create_parents=True)
        temporary_name = f".{name}.prism-{uuid.uuid4().hex}.tmp"
        temporary_flags = (
            os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
            | getattr(os, "O_CLOEXEC", 0)
        )
        temporary_fd = os.open(
            temporary_name, temporary_flags, 0o600, dir_fd=parent_fd,
        )
        view = memoryview(content)
        offset = 0
        while offset < len(view):
            written = os.write(temporary_fd, view[offset:])
            if written <= 0:
                raise OSError(errno.EIO, "short workspace write")
            offset += written
        os.fsync(temporary_fd)
        os.lseek(temporary_fd, 0, os.SEEK_SET)
        temporary_readback = _read_fd(temporary_fd, len(content) + 1)
        if temporary_readback != content:
            raise OSError(errno.EIO, "workspace temporary readback mismatch")

        if overwrite:
            os.rename(
                temporary_name, name, src_dir_fd=parent_fd, dst_dir_fd=parent_fd,
            )
        else:
            _rename_exclusive_at(parent_fd, temporary_name, name)
        published = True

        readback_flags = (
            os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
            | getattr(os, "O_NONBLOCK", 0)
        )
        try:
            readback_fd = os.open(name, readback_flags, dir_fd=parent_fd)
        except OSError as exc:
            if exc.errno in (errno.ELOOP, errno.ENOTDIR):
                raise WorkspacePathError("invalid_workspace") from exc
            raise
        if not stat.S_ISREG(os.fstat(readback_fd).st_mode):
            raise WorkspacePathError("invalid_workspace")
        readback = _read_fd(readback_fd, len(content) + 1)
        if readback != content:
            raise OSError(errno.EIO, "workspace destination readback mismatch")
        return readback
    finally:
        if readback_fd >= 0:
            os.close(readback_fd)
        if temporary_fd >= 0:
            os.close(temporary_fd)
        if temporary_name is not None and not published and parent_fd >= 0:
            try:
                os.unlink(temporary_name, dir_fd=parent_fd)
            except FileNotFoundError:
                pass
        if parent_fd >= 0:
            os.close(parent_fd)
        os.close(root_fd)


def delete_workspace_entry(root: Path, target: str) -> None:
    """Remove one regular file through root-relative no-follow descriptors."""
    if os.unlink not in os.supports_dir_fd:
        raise WorkspacePathError("workspace_filesystem_unsupported")
    canonical_root, parts = _workspace_root_and_parts(root, target)
    root_fd = _open_workspace_root(canonical_root)
    parent_fd = -1
    try:
        parent_fd, name = _open_parent_fd(root_fd, parts)
        try:
            entry_stat = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
        except OSError as exc:
            if exc.errno in (errno.ELOOP, errno.ENOTDIR):
                raise WorkspacePathError("invalid_workspace") from exc
            raise
        if not stat.S_ISREG(entry_stat.st_mode):
            raise WorkspacePathError("invalid_workspace")
        os.unlink(name, dir_fd=parent_fd)
    except OSError as exc:
        if exc.errno in (errno.ELOOP, errno.ENOTDIR):
            raise WorkspacePathError("invalid_workspace") from exc
        raise
    finally:
        if parent_fd >= 0:
            os.close(parent_fd)
        os.close(root_fd)



def _is_secret(path: Path) -> bool:
    name = path.name.lower()
    return name in _SECRET_NAMES or any(part in name for part in _SECRET_PARTS)


def _bounded_text(text: str, max_bytes: int) -> str:
    if len(text.encode("utf-8")) <= max_bytes:
        return text
    return "[REDACTED]"[:max_bytes]


def _safe_text(path: Path, max_bytes: int, *, raw: bytes) -> str:
    text = raw.decode("utf-8", errors="replace")
    if path.suffix.lower() == ".json" or text.lstrip().startswith(("{", "[")):
        try:
            parsed = json.loads(text)
        except (TypeError, ValueError):
            return _bounded_text("[REDACTED: JSON is invalid or truncated]", max_bytes)
        safe, changed = _redact_json(parsed)
        if changed:
            pretty = json.dumps(safe, ensure_ascii=False, indent=2)
            if len(pretty.encode("utf-8")) <= max_bytes:
                return pretty
            compact = json.dumps(safe, ensure_ascii=False, separators=(",", ":"))
            return _bounded_text(compact, max_bytes)
        return _bounded_text(text, max_bytes)
    redacted = "\n".join("[REDACTED]" if _SECRET_LINE.search(line) else line for line in text.splitlines())
    return _bounded_text(redacted, max_bytes)


def read_context(root: Path, files: list[str] | tuple[str, ...], *, max_bytes: int = 16_000) -> dict[str, str]:
    if max_bytes < 1:
        raise ValueError("invalid_context_limit")
    canonical_root = _workspace_root_path(root)
    root_fd = _open_workspace_root(canonical_root)
    os.close(root_fd)
    result: dict[str, str] = {}
    for target in files:
        path = workspace_path(canonical_root, target)
        if _is_secret(path):
            continue
        try:
            raw, _size = read_workspace_bytes(
                canonical_root, target, max_bytes=max_bytes, truncate=True,
            )
        except FileNotFoundError as exc:
            raise ValueError("missing_target") from exc
        except WorkspacePathError:
            continue
        result[str(path.relative_to(canonical_root))] = _safe_text(path, max_bytes, raw=raw)
    return result


def snapshot(
    root: Path,
    *,
    max_bytes: int = MAX_SNAPSHOT_FILE_BYTES,
    max_files: int = MAX_SNAPSHOT_FILES,
    max_total_bytes: int = MAX_SNAPSHOT_TOTAL_BYTES,
) -> WorkspaceSnapshot:
    if (
        max_bytes < 1 or max_bytes > MAX_SNAPSHOT_FILE_BYTES
        or max_files < 1 or max_files > MAX_SNAPSHOT_FILES
        or max_total_bytes < 1 or max_total_bytes > MAX_SNAPSHOT_TOTAL_BYTES
    ):
        raise ValueError("invalid_snapshot_limit")
    files: dict[str, str] = {}
    total_read_bytes = 0
    total_output_bytes = 0
    canonical_root = _workspace_root_path(root)
    root_fd = _open_workspace_root(canonical_root)
    stack: list[tuple[int, tuple[str, ...], object, int]] = []
    try:
        stack.append((root_fd, (), os.scandir(root_fd), 0))
        visited_entries = 0
        while stack:
            parent_fd, parent_parts, scanner, depth = stack[-1]
            try:
                entry = next(scanner)
            except StopIteration:
                stack.pop()
                scanner.close()
                if parent_fd != root_fd:
                    os.close(parent_fd)
                continue
            visited_entries += 1
            if visited_entries > MAX_SNAPSHOT_ENTRIES:
                raise ValueError("snapshot_entry_limit_exceeded")
            name = entry.name
            if name in _IGNORED_DIRS or _is_secret(Path(name)):
                continue
            relative_parts = (*parent_parts, name)
            try:
                entry_stat = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
            except OSError:
                continue
            if stat.S_ISLNK(entry_stat.st_mode):
                continue
            if stat.S_ISDIR(entry_stat.st_mode):
                if depth >= MAX_SNAPSHOT_DEPTH:
                    raise ValueError("snapshot_depth_limit_exceeded")
                try:
                    child_fd = os.open(name, _directory_open_flags(), dir_fd=parent_fd)
                except OSError:
                    continue
                if not stat.S_ISDIR(os.fstat(child_fd).st_mode):
                    os.close(child_fd)
                    continue
                try:
                    child_scanner = os.scandir(child_fd)
                except OSError:
                    os.close(child_fd)
                    continue
                stack.append((child_fd, relative_parts, child_scanner, depth + 1))
                continue
            if not stat.S_ISREG(entry_stat.st_mode):
                continue
            relative_path = Path(*relative_parts)
            if any(part in _IGNORED_DIRS for part in relative_parts) or _is_secret(relative_path):
                continue
            if len(files) >= max_files:
                raise ValueError("snapshot_file_limit_exceeded")
            relative = "/".join(relative_parts)
            try:
                file_fd = os.open(
                    name,
                    os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NONBLOCK", 0),
                    dir_fd=parent_fd,
                )
            except OSError:
                continue
            try:
                file_stat = os.fstat(file_fd)
                if not stat.S_ISREG(file_stat.st_mode):
                    continue
                read_size = min(file_stat.st_size, max_bytes)
                if total_read_bytes + read_size > max_total_bytes:
                    raise ValueError("snapshot_total_bytes_exceeded")
                raw = _read_fd(file_fd, max_bytes)
            finally:
                os.close(file_fd)
            if total_read_bytes + len(raw) > max_total_bytes:
                raise ValueError("snapshot_total_bytes_exceeded")
            safe_text = _safe_text(relative_path, max_bytes, raw=raw)
            output_size = len(safe_text.encode("utf-8"))
            if total_output_bytes + output_size > max_total_bytes:
                raise ValueError("snapshot_total_bytes_exceeded")
            files[relative] = safe_text
            total_read_bytes += len(raw)
            total_output_bytes += output_size
        return WorkspaceSnapshot(files, max_bytes, max_files, max_total_bytes)
    finally:
        while stack:
            directory_fd, _parts, scanner, _depth = stack.pop()
            try:
                scanner.close()
            finally:
                if directory_fd != root_fd:
                    os.close(directory_fd)
        os.close(root_fd)


def diff_snapshots(before: WorkspaceSnapshot | Mapping[str, str], after: WorkspaceSnapshot) -> dict[str, object]:
    old = dict(before.files if isinstance(before, WorkspaceSnapshot) else before)
    new = dict(after.files)
    changed = tuple(sorted(name for name in set(old) | set(new) if old.get(name) != new.get(name)))
    chunks: list[str] = []
    for name in changed:
        chunks.extend(unified_diff(
            old.get(name, "").splitlines(keepends=True),
            new.get(name, "").splitlines(keepends=True),
            fromfile=f"a/{name}", tofile=f"b/{name}",
        ))
    return {"changed_files": changed, "diff": "".join(chunks)}


__all__ = ["WorkspaceSnapshot", "diff_snapshots", "read_context", "resolve_workspace_path", "snapshot", "validate_workspace"]
