"""Prism-scoped local listing, file reading, disk information, and deletion tools."""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import stat
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from agent.redact import _is_secret_file_arg, redact_sensitive_text
from prism_core.file_tool_errors import FileToolError, error_code, file_error_text, times_ru
from prism_core.workspace_policy import display_path
from tools.prism_disk_usage import (
    data_mountpoint,
    usage_for_path,
    used_percent,
    volume_name,
    volume_role,
)
from tools.prism_workspace import resolve_workspace_path, workspace_scope_root
from tools.registry import registry


_MAX_WORKSPACE_FILE_BYTES = 1_048_576
_MAX_WORKSPACE_READ_LINES = 1_000


def _json_error(code: str, message: str | None = None, **extra: Any) -> str:
    """One error shape for every Prism file tool: Russian text + machine code."""
    text = message if message is not None else file_error_text(code, **extra)
    return json.dumps({"error": text, "code": code, **extra}, ensure_ascii=False)


def _json_error_from_exception(exc: BaseException, fallback_code: str, **extra: Any) -> str:
    """Preserve a ``FileToolError`` code; localize a bare OS/Value error."""
    code = error_code(exc, fallback_code)
    if getattr(exc, "code", None):
        message = str(exc)
    else:
        message = file_error_text(fallback_code, **extra)
        extra.setdefault("detail", str(exc))
    return _json_error(code, message, **extra)


def _mutation_approval_fields(tool_name: str, *, irreversible: bool = False) -> dict[str, Any]:
    """The one approval audit shape for a completed mutation (shared composer)."""
    from tools.prism_action_approval import mutation_approval_fields

    return mutation_approval_fields(tool_name, irreversible=irreversible)


def _read_only_fields() -> dict[str, bool]:
    """Read tools report ``read_only: true`` and never claim an approval."""
    from tools.prism_action_approval import read_only_result_fields

    return read_only_result_fields()


def _file_snapshot(path: Path) -> tuple[tuple[int, int, int, int], str]:
    """Return stable file identity/metadata and content hash without following symlinks."""
    descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    try:
        before = os.fstat(descriptor)
        if not stat.S_ISREG(before.st_mode):
            raise OSError("Selected path is not a regular file")
        digest = hashlib.sha256()
        while chunk := os.read(descriptor, 65_536):
            digest.update(chunk)
        after = os.fstat(descriptor)
        before_snapshot = (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns)
        after_snapshot = (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns)
        if before_snapshot != after_snapshot:
            raise OSError("The file changed while its contents were being verified")
        return before_snapshot, digest.hexdigest()
    finally:
        os.close(descriptor)


def _matches_file_snapshot(path: Path, expected: tuple[tuple[int, int, int, int], str]) -> bool:
    try:
        return _file_snapshot(path) == expected
    except OSError:
        return False


def _display_targets(paths: Sequence[str | Path], task_id: str) -> list[str]:
    root = workspace_scope_root(task_id)
    if root is None:
        raise FileToolError("workspace_unavailable")
    shown = []
    for raw in paths:
        resolved = resolve_workspace_path(raw, task_id)
        shown.append(display_path(root, resolved))
    return shown


class _ApprovalBlocked(str):
    """A refusal message that stays a string but carries its machine code."""

    def __new__(cls, message: str, code: str) -> "_ApprovalBlocked":
        instance = super().__new__(cls, message)
        instance.code = code
        return instance


def request_prism_file_mutation_approval(
    tool_name: str,
    paths: Sequence[str | Path],
    *,
    task_id: str,
    preview: str = "",
) -> str | None:
    """Require a one-time Prism UI decision before a scoped file mutation."""
    try:
        from gateway.session_context import get_session_env
        from tools import approval
        from tools.approval_context import get_current_session_key
    except Exception:
        return _ApprovalBlocked(file_error_text("approval_unavailable"), "approval_unavailable")

    if get_session_env("HERMES_SESSION_PLATFORM", "").strip().lower() != "prism":
        return _ApprovalBlocked(file_error_text("approval_wrong_surface"), "approval_wrong_surface")

    from tools.prism_auto_approve import auto_approve_if_enabled

    if auto_approve_if_enabled(
        tool_name,
        surface="prism-file",
        arguments={"paths": [str(path) for path in paths]},
    ):
        # Explicit owner setting: skip the card and keep the tool name in the
        # Core journal. The file tool still validates its own path and snapshot.
        # Deleting a file is irreversible, so this needs the second switch too.
        return None

    session_key = get_current_session_key(default="").strip()
    runtime_session_id = get_session_env("HERMES_UI_SESSION_ID", "").strip()
    notify_cb = approval._gateway_notify_cb(session_key) if session_key else None
    if not session_key or not runtime_session_id or not callable(notify_cb):
        from tools.prism_action_approval import approval_not_delivered_message

        detail = "окно Prism не подключено к подтверждениям"
        return _ApprovalBlocked(approval_not_delivered_message(detail), "approval_not_delivered")
    from tools.prism_action_approval import live_prism_approval_surface_error

    if (surface_error := live_prism_approval_surface_error(runtime_session_id)) is not None:
        return _ApprovalBlocked(surface_error, "approval_not_delivered")

    try:
        targets = _display_targets(paths, task_id)
    except (OSError, PermissionError, ValueError) as exc:
        return _ApprovalBlocked(str(exc), error_code(exc, "workspace_unavailable"))

    preview_text = ""
    if preview:
        try:
            from agent.redact import redact_sensitive_text
            preview = redact_sensitive_text(preview, file_read=True, secret_file=True)
        except Exception:
            # Do not send unredacted write content to an approval event if the redactor is unavailable.
            return _ApprovalBlocked(file_error_text("preview_unavailable"), "preview_unavailable")
        clipped = preview[:1800]
        suffix = f"\n… [ещё {len(preview) - len(clipped)} символов]" if len(preview) > len(clipped) else ""
        preview_text = f"\n\nПредпросмотр (секреты скрыты):\n{clipped}{suffix}"

    target_text = ", ".join(targets)
    command = f"{tool_name}\nЦель: {target_text}{preview_text}"
    label = {
        "write_file": "создать или заменить файл",
        "write_workspace_file": "создать или заменить файл",
        "patch": "изменить файл",
        "delete_file": "безвозвратно удалить файл",
    }.get(tool_name, "изменить файл")
    approval_data = {
        "tool_name": tool_name,
        "command": command,
        "description": f"Prism просит {label}. Ничего не изменится, пока вы не подтвердите запрос.",
        "pattern_key": "prism-file-mutation",
        "pattern_keys": ["prism-file-mutation"],
        "allow_session": False,
        "allow_permanent": False,
    }
    try:
        from tools.prism_action_approval import prism_approval_timeout

        decision = approval.await_gateway_decision(
            session_key, notify_cb, approval_data, surface="gateway",
            timeout=prism_approval_timeout(),
        )
    except Exception:
        return _ApprovalBlocked(file_error_text("approval_failed"), "approval_failed")
    if decision.get("notify_failed"):
        from tools.prism_action_approval import approval_not_delivered_message

        return _ApprovalBlocked(
            approval_not_delivered_message(decision.get("notify_error")),
            "approval_not_delivered",
        )
    if not decision.get("resolved"):
        from prism_core.workspace_policy import approval_denial_message
        from tools.prism_action_approval import prism_approval_timeout as _timeout

        return _ApprovalBlocked(
            approval_denial_message("изменение файла", _timeout()),
            "approval_timeout",
        )
    if decision.get("resolved") and decision.get("choice") == "once":
        return None
    from tools.prism_action_approval import APPROVAL_DENIED_MESSAGE

    return _ApprovalBlocked(APPROVAL_DENIED_MESSAGE, "approval_denied")


def _home_directory() -> Path:
    """Base for relative local paths; a seam for tests."""
    return Path.home()


def _local_candidate(path: str) -> Path:
    """The one path rule shared by every Prism file tool.

    Absolute paths are used exactly as given; a relative path is anchored at the
    user's home folder (``Downloads/x.txt`` -> ``~/Downloads/x.txt``), never at
    the workspace root or the filesystem root.  Callers still confine the
    candidate through :func:`resolve_workspace_path`.
    """
    raw = Path(str(path or "").strip()).expanduser()
    return raw if raw.is_absolute() else _home_directory() / raw


def _resolve_directory_target(path: str, task_id: str) -> Path:
    """Resolve a listing target: relative paths start at home, never at ``/``."""
    raw = str(path or ".").strip() or "."
    if workspace_scope_root(task_id) is None:
        raise FileToolError("workspace_unavailable")
    candidate = _local_candidate(raw)
    try:
        resolved = resolve_workspace_path(candidate, task_id)
    except PermissionError as exc:
        raise FileToolError(error_code(exc, "path_outside_workspace"), str(exc)) from exc
    except (OSError, ValueError) as exc:
        raise FileToolError("path_invalid", path=str(candidate)) from exc
    if not resolved.exists():
        raise FileToolError("path_not_found", path=str(resolved))
    if not resolved.is_dir():
        raise FileToolError("not_a_directory", path=str(resolved))
    return resolved


_DIRECTORY_SORT_MODES = ("name", "date", "size")


def _directory_sort_key(
    sort_mode: str, row: dict[str, Any], modified_ns: int
) -> tuple[Any, ...]:
    """One deterministic order for a listing, with a name tie-breaker.

    ``name`` compares case-folded names so ``Beta`` and ``beta`` land next to
    each other while the raw name keeps the order stable; directories and
    files share the same alphabet, exactly like a single ``ls`` column.
    ``date`` puts the newest modification first, ``size`` the largest file
    first with entries that have no size (directories, symlinks) last.
    """
    folded = row["name"].casefold()
    if sort_mode == "date":
        return (-modified_ns, folded, row["name"])
    if sort_mode == "size":
        size = row.get("size_bytes")
        return (-(size if isinstance(size, int) else -1), folded, row["name"])
    return (folded, row["name"])


def list_directory_tool(
    path: str = ".",
    *,
    task_id: str = "default",
    limit: int = 100,
    offset: int = 0,
    sort: str = "name",
) -> str:
    """List one directory level; relative paths resolve from the home folder.

    Entries are always sorted before ``offset``/``limit`` are applied, so a
    repeated call and every ``next_offset`` page see the same sequence.
    ``offset`` skips that many sorted entries; when ``truncated`` is true the
    payload carries a ``hint`` with the next offset.
    """
    requested = str(path or ".").strip() or "."
    sort_mode = str(sort or "name").strip().lower()
    if sort_mode not in _DIRECTORY_SORT_MODES:
        return _json_error(
            "sort_invalid",
            sort=sort_mode,
            entries=[],
            truncated=False,
        )
    try:
        directory = _resolve_directory_target(requested, task_id)
    except FileToolError as exc:
        return _json_error(exc.code, str(exc), path=requested, entries=[], truncated=False)
    try:
        cap = min(max(int(limit), 1), 250)
        start = max(int(offset), 0)
        collected: list[tuple[dict[str, Any], int]] = []
        with os.scandir(directory) as iterator:
            for entry in iterator:
                try:
                    info = entry.stat(follow_symlinks=False)
                except OSError:
                    collected.append(({"name": entry.name, "kind": "unavailable"}, 0))
                    continue
                if stat.S_ISLNK(info.st_mode):
                    kind = "symlink"
                    size = None
                elif stat.S_ISDIR(info.st_mode):
                    kind = "directory"
                    size = None
                elif stat.S_ISREG(info.st_mode):
                    kind = "file"
                    size = info.st_size
                else:
                    kind = "other"
                    size = None
                row = {"name": entry.name, "kind": kind}
                if size is not None:
                    row["size_bytes"] = size
                collected.append((row, info.st_mtime_ns))
        # The full directory is ordered before any slicing: offset pages are
        # contiguous windows of one stable sequence, not dirent-order chunks.
        collected.sort(key=lambda item: _directory_sort_key(sort_mode, item[0], item[1]))
        page = collected[start:start + cap]
        entries = [row for row, _ in page]
        truncated = start + len(entries) < len(collected)
        payload: dict[str, Any] = {
            "path": display_path(workspace_scope_root(task_id), directory),
            "requested": requested,
            "entries": entries,
            "offset": start,
            "sort": sort_mode,
            "truncated": truncated,
            **_read_only_fields(),
        }
        if truncated:
            next_offset = start + len(entries)
            payload["next_offset"] = next_offset
            payload["hint"] = (
                f"Список неполный: показаны записи {start + 1}–{next_offset}. "
                f"Чтобы получить остальное, вызовите list_directory с offset={next_offset} "
                f"(limit до 250) или откройте конкретную подпапку."
            )
        return json.dumps(payload, ensure_ascii=False)
    except (OSError, PermissionError, TypeError, ValueError) as exc:
        return _json_error_from_exception(
            exc, "directory_unreadable", path=requested, entries=[], truncated=False
        )


def _boolean_flag(value: Any) -> bool:
    """Accept real booleans and the string spellings models emit."""
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return bool(value)


def read_workspace_file_tool(
    path: str,
    *,
    task_id: str = "default",
    offset: int = 1,
    limit: int = 200,
    include_line_numbers: bool = False,
) -> str:
    """Read a bounded UTF-8 text file within the selected workspace and redact secrets.

    ``content`` is always the raw selected text.  Line numbers are opt-in: with
    ``include_line_numbers=True`` the result also carries ``numbered_content``
    with ``N|line`` prefixes for callers that need to quote exact lines.

    Absolute paths are used as given; a relative path is anchored at the user's
    home folder (the same rule as list_directory/write/delete).
    """
    try:
        root = workspace_scope_root(task_id)
        if root is None:
            return _json_error("workspace_unavailable", content="", truncated=False)
        if not isinstance(path, str) or not path.strip():
            return _json_error("path_required", content="", truncated=False)
        candidate = _local_candidate(path)
        if candidate.is_symlink():
            return _json_error(
                "symlink_read_refused", path=str(candidate), content="", truncated=False
            )
        target = resolve_workspace_path(candidate, task_id)
        shown = display_path(root, target)
        if not target.exists():
            return _json_error("file_not_found", path=shown, content="", truncated=False)
        if not target.is_file():
            return _json_error("not_a_file", path=shown, content="", truncated=False)
        if target.stat().st_size > _MAX_WORKSPACE_FILE_BYTES:
            return _json_error(
                "file_too_large_read",
                path=shown,
                limit=_MAX_WORKSPACE_FILE_BYTES,
                content="",
                truncated=False,
            )
        try:
            source = target.read_text(encoding="utf-8", errors="strict")
        except UnicodeDecodeError:
            return _json_error("encoding_not_utf8", path=shown, content="", truncated=False)
        content = redact_sensitive_text(
            source,
            file_read=True,
            secret_file=_is_secret_file_arg(str(target)),
        )
        lines = content.splitlines()
        normalized_offset = max(1, int(offset))
        normalized_limit = min(max(1, int(limit)), _MAX_WORKSPACE_READ_LINES)
        selected = lines[normalized_offset - 1: normalized_offset - 1 + normalized_limit]
        selected_text = "\n".join(selected)
        # Reading the tail of a file must round-trip byte-for-byte: joining the
        # split lines drops the final newline, so a write-back would shrink the
        # file by one byte (29 -> 28 in the self-test).
        if (
            selected
            and normalized_offset - 1 + len(selected) >= len(lines)
            and content.endswith("\n")
        ):
            selected_text += "\n"
        result: dict[str, Any] = {
            "path": display_path(root, target),
            "content": selected_text,
            "offset": normalized_offset,
            "total_lines": len(lines),
            "truncated": normalized_offset - 1 + len(selected) < len(lines),
            **_read_only_fields(),
        }
        if _boolean_flag(include_line_numbers):
            result["numbered_content"] = "\n".join(
                f"{line_number}|{line}"
                for line_number, line in enumerate(selected, start=normalized_offset)
            )
        if result["truncated"]:
            result["next_offset"] = normalized_offset + len(selected)
        return json.dumps(result, ensure_ascii=False)
    except (OSError, PermissionError, ValueError, TypeError) as exc:
        return _json_error_from_exception(
            exc, "read_failed", path=str(path or ""), content="", truncated=False
        )


def _require_unchanged_target(
    final_target: Path,
    approved_target: Path,
    approved_snapshot: tuple[tuple[int, int, int, int], str] | None,
) -> None:
    """Raise when the approved path no longer names the approved file content."""
    if final_target != approved_target or final_target.is_symlink() or not final_target.parent.is_dir():
        raise FileToolError("path_changed")
    if approved_snapshot is None:
        if os.path.lexists(final_target):
            raise FileToolError("file_appeared")
    elif not _matches_file_snapshot(final_target, approved_snapshot):
        raise FileToolError("file_changed")


def _create_temporary_sibling(parent: Path) -> tuple[int, str]:
    """Create an exclusive temp file whose mode follows the process umask.

    ``tempfile.mkstemp`` hardcodes ``0600``.  A plain ``os.open(..., 0o666)``
    lets the kernel apply the umask exactly as ``touch`` and ``>`` do in
    ``prism_terminal``; ``O_EXCL`` plus a random name keeps the file
    unguessable and refuses a pre-created symlink.
    """
    flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_NOFOLLOW", 0)
    for _ in range(32):
        candidate = parent / f".prism-write-{secrets.token_hex(12)}"
        try:
            return os.open(candidate, flags, 0o666), str(candidate)
        except FileExistsError:
            continue
    raise FileToolError("write_failed", path=str(parent))


def _replace_workspace_text(
    candidate: Path,
    target: Path,
    *,
    task_id: str,
    tool_name: str,
    content: str,
    preview: str,
    original_snapshot: tuple[tuple[int, int, int, int], str] | None,
) -> Path:
    """Approve one text replacement, re-validate the target, and replace it atomically.

    Returns the final path.  Raises ``PermissionError`` with a user-facing
    message when approval is denied or the target changed while the prompt was
    open; nothing is written in either case.
    """
    blocked = request_prism_file_mutation_approval(
        tool_name,
        [target],
        task_id=task_id,
        preview=preview,
    )
    if blocked:
        raise FileToolError(
            error_code(blocked, "approval_denied"),
            str(blocked) if getattr(blocked, "code", None) else None,
        )

    payload = content.encode("utf-8")
    descriptor: int | None = None
    temporary_path: str | None = None
    try:
        final_target = resolve_workspace_path(candidate, task_id)
        _require_unchanged_target(final_target, target, original_snapshot)
        # An existing file keeps its exact mode (including executable bits).
        # A new file gets the shell-default 0666 & ~umask from the kernel, so
        # it matches what `touch`/`>` create in prism_terminal at the same umask.
        original_mode = stat.S_IMODE(final_target.stat().st_mode) if original_snapshot is not None else None
        descriptor, temporary_path = _create_temporary_sibling(final_target.parent)
        with os.fdopen(descriptor, "wb") as output:
            descriptor = None
            output.write(payload)
            output.flush()
            os.fsync(output.fileno())
        if original_mode is not None:
            os.chmod(temporary_path, original_mode)
        final_target = resolve_workspace_path(candidate, task_id)
        _require_unchanged_target(final_target, target, original_snapshot)
        os.replace(temporary_path, final_target)
        temporary_path = None
        return final_target
    finally:
        if descriptor is not None:
            os.close(descriptor)
        if temporary_path is not None:
            try:
                os.unlink(temporary_path)
            except OSError:
                pass


def write_workspace_file_tool(path: str, content: str, *, task_id: str = "default") -> str:
    """Create or replace one UTF-8 file inside the selected workspace after one-time approval.

    Relative paths resolve from the user's home folder; absolute paths are used
    as given.
    """
    try:
        root = workspace_scope_root(task_id)
        if root is None:
            return _json_error("workspace_unavailable", written=False)
        if not isinstance(path, str) or not path.strip():
            return _json_error("path_required", written=False)
        if not isinstance(content, str):
            return _json_error("content_required", written=False)
        if "\x00" in content:
            return _json_error("nul_bytes", written=False)
        payload = content.encode("utf-8")
        if len(payload) > _MAX_WORKSPACE_FILE_BYTES:
            return _json_error(
                "content_too_large", limit=_MAX_WORKSPACE_FILE_BYTES, written=False
            )
        candidate = _local_candidate(path)
        if candidate.is_symlink():
            return _json_error("symlink_write_refused", path=str(candidate), written=False)
        target = resolve_workspace_path(candidate, task_id)
        shown = display_path(root, target)
        if not target.parent.is_dir():
            return _json_error("parent_missing", path=shown, written=False)
        if target.exists() and not target.is_file():
            return _json_error("directory_write_disabled", path=shown, written=False)
        original_snapshot = _file_snapshot(target) if target.exists() else None
        replace_target = _replace_workspace_text(
            candidate,
            target,
            task_id=task_id,
            tool_name="write_workspace_file",
            content=content,
            preview=content,
            original_snapshot=original_snapshot,
        )
        return json.dumps({
            "written": True,
            "path": display_path(root, replace_target),
            "bytes_written": len(payload),
            **_mutation_approval_fields("write_workspace_file"),
        }, ensure_ascii=False)
    except (OSError, PermissionError, ValueError, TypeError) as exc:
        return _json_error_from_exception(
            exc, "write_failed", path=str(path or ""), written=False
        )


def _read_workspace_text_for_edit(path: str, task_id: str) -> tuple[Path, Path, str, tuple[tuple[int, int, int, int], str]]:
    """Resolve and read one existing UTF-8 file without newline translation."""
    root = workspace_scope_root(task_id)
    if root is None:
        raise FileToolError("workspace_unavailable")
    if not isinstance(path, str) or not path.strip():
        raise FileToolError("path_required")
    candidate = _local_candidate(path)
    if candidate.is_symlink():
        raise FileToolError("symlink_write_refused", path=str(candidate))
    target = resolve_workspace_path(candidate, task_id)
    if not target.exists():
        raise FileToolError("file_not_found", path=str(target))
    if not target.is_file():
        raise FileToolError("directory_edit_disabled", path=str(target))
    # Snapshot first: any write that lands after this point (including one
    # racing the read below) makes the post-approval check fail closed.
    snapshot = _file_snapshot(target)
    if snapshot[0][2] > _MAX_WORKSPACE_FILE_BYTES:
        raise FileToolError(
            "file_too_large_edit", path=str(target), limit=_MAX_WORKSPACE_FILE_BYTES
        )
    try:
        with open(target, "r", encoding="utf-8", newline="") as handle:
            text = handle.read()
    except UnicodeDecodeError as exc:
        raise FileToolError("encoding_not_utf8", path=str(target)) from exc
    return root, target, text, snapshot


def _apply_workspace_edits(
    text: str,
    edits: list[tuple[str, str]],
    display_path: str,
) -> tuple[str, int]:
    """Apply exact-match edits in order; each old_string must match exactly once."""
    updated = text
    for index, (old_string, new_string) in enumerate(edits, start=1):
        prefix = f"Правка №{index}: " if len(edits) > 1 else ""

        def fail(code: str, **params: Any) -> FileToolError:
            return FileToolError(code, prefix + file_error_text(code, **params))

        if not isinstance(old_string, str) or not old_string:
            raise fail("old_string_required")
        if not isinstance(new_string, str):
            raise fail("new_string_required")
        if "\x00" in new_string:
            raise fail("nul_bytes")
        count = updated.count(old_string)
        if count == 0:
            raise fail("old_string_not_found", path=display_path)
        if count > 1:
            raise fail("old_string_not_unique", times=times_ru(count), path=display_path)
        updated = updated.replace(old_string, new_string, 1)
    return updated, len(edits)


def _edit_preview(display_path: str, edits: list[tuple[str, str]]) -> str:
    """A compact, approval-card-friendly before/after preview of every edit."""
    chunks = [f"Файл: {display_path}"]
    for old_string, new_string in edits:
        chunks.append(f"--- было\n{old_string}\n+++ стало\n{new_string}")
    return "\n\n".join(chunks)


def _edit_file(path: str, edits: list[tuple[str, str]], *, task_id: str, tool_name: str) -> str:
    result_key = "edited"
    # Negative answers name the exact path that was checked, not the raw input:
    # "~/Downloads/x" in the request must come back as an absolute path so the
    # caller can tell which file the tool actually looked at.
    try:
        resolved_hint = str(_local_candidate(path))
    except (OSError, ValueError):
        resolved_hint = str(path or "")
    try:
        root, target, text, snapshot = _read_workspace_text_for_edit(path, task_id)
        shown_path = display_path(root, target)
        updated, replacements = _apply_workspace_edits(text, edits, shown_path)
        if len(updated.encode("utf-8")) > _MAX_WORKSPACE_FILE_BYTES:
            return _json_error(
                "edited_content_too_large",
                limit=_MAX_WORKSPACE_FILE_BYTES,
                **{result_key: False},
            )
        if updated != text:
            _replace_workspace_text(
                target,
                target,
                task_id=task_id,
                tool_name=tool_name,
                content=updated,
                preview=_edit_preview(shown_path, edits),
                original_snapshot=snapshot,
            )
        return json.dumps({
            result_key: True,
            "path": shown_path,
            "replacements": replacements,
            "bytes_written": len(updated.encode("utf-8")),
            **_mutation_approval_fields(tool_name),
        }, ensure_ascii=False)
    except FileNotFoundError as exc:
        return _json_error_from_exception(
            exc, "file_not_found", path=resolved_hint, resolved_path=resolved_hint,
            **{result_key: False},
        )
    except (OSError, PermissionError, ValueError, TypeError) as exc:
        return _json_error_from_exception(
            exc, "edit_failed", path=resolved_hint, resolved_path=resolved_hint,
            **{result_key: False},
        )


def edit_file_tool(
    path: str,
    old_string: str,
    new_string: str,
    *,
    task_id: str = "default",
) -> str:
    """Replace exactly one occurrence of *old_string* in an existing UTF-8 file."""
    return _edit_file(path, [(old_string, new_string)], task_id=task_id, tool_name="edit_file")


def multi_edit_tool(path: str, edits: Any, *, task_id: str = "default") -> str:
    """Apply several exact-match edits to one file in a single approved write."""
    if not isinstance(edits, list) or not edits:
        return _json_error("edits_required", edited=False)
    if len(edits) > 50:
        return _json_error("edits_too_many", limit=50, edited=False)
    pairs: list[tuple[str, str]] = []
    for index, item in enumerate(edits, start=1):
        if not isinstance(item, dict) or "old_string" not in item or "new_string" not in item:
            return _json_error("edit_item_invalid", index=index, edited=False)
        pairs.append((item["old_string"], item["new_string"]))
    return _edit_file(path, pairs, task_id=task_id, tool_name="multi_edit")


def _disk_usage_entry(mountpoint: Path) -> dict[str, Any] | None:
    """One disk row, with unknown values reported as ``None``.

    ``usage_for_path`` keeps macOS APFS honest: ``shutil``/``statvfs`` answer
    with the container's totals, so ``/`` used to show the Data volume's 89%
    instead of the system volume's own ~15%.  The volume's own ``used`` bytes
    are reported as measured (never reconstructed as ``total - free`` — those
    differ on APFS), and the percentage follows ``df``'s Capacity rule.

    Some FUSE/WebDAV mounts answer with negative or contradictory numbers
    (``free`` < 0, ``free`` > ``total``).  A negative ``used_bytes`` or a >100%
    percentage is worse than no answer — callers display it as fact.  Keep the
    total when it is sane, but null out every derived value we cannot trust.
    """
    try:
        usage = usage_for_path(mountpoint)
    except (OSError, ValueError):
        return None
    total = int(usage.total)
    used = int(usage.used)
    free = int(usage.free)
    if total <= 0:
        return {
            "mountpoint": str(mountpoint),
            "total_bytes": None,
            "used_bytes": None,
            "free_bytes": None,
            "used_percent": None,
        }
    if free < 0 or free > total or used < 0 or used > total:
        free_value = None
        used_value = None
        percent = None
        capacity = None
        total_kind = "unknown"
    else:
        free_value = free
        used_value = used
        percent = used_percent(used, free, total)
        # APFS reports the *container* size as the total while used/free belong
        # to the volume, so "used + free" is the volume's own capacity and does
        # not add up to total_bytes.  Keep df-parity on total_bytes (it is what
        # `df` prints) but say which number is which, and expose the capacity
        # that the used percentage actually divides by.
        capacity = used + free
        total_kind = "volume" if abs(total - capacity) <= max(1, capacity // 100) else "container"
    return {
        "mountpoint": str(mountpoint),
        "total_bytes": total,
        "total_bytes_kind": total_kind,
        "volume_capacity_bytes": capacity,
        "used_bytes": used_value,
        "free_bytes": free_value,
        "used_percent": percent,
    }


_RECOVERY_MOUNT_NAMES = frozenset({"recovery", "recovery hd"})


def _mount_device(mountpoint: Path) -> int | None:
    """The kernel device id of a mountpoint; ``None`` when it cannot be read."""
    try:
        return os.stat(mountpoint).st_dev
    except OSError:
        return None


def _shares_capacity(entry: dict[str, Any], root_entry: dict[str, Any] | None) -> bool:
    """True when a volume reports the root container's numbers verbatim.

    APFS volumes in one container have distinct ``st_dev`` values but
    ``statvfs`` answers with the container's total/free, which is exactly the
    duplicate the Recovery volume produced.
    """
    if root_entry is None or entry.get("total_bytes") in (None, 0):
        return False
    return (
        entry.get("total_bytes") == root_entry.get("total_bytes")
        and entry.get("free_bytes") == root_entry.get("free_bytes")
    )


def _is_recovery_mount(mountpoint: Path) -> bool:
    return mountpoint.name.strip().casefold() in _RECOVERY_MOUNT_NAMES


def _visible_disk_entries(candidates: Sequence[Path]) -> list[dict[str, Any]]:
    """Root, the macOS Data volume, and real mounted volumes — each labelled.

    A mountpoint is skipped when it is the same filesystem as ``/`` (same
    ``st_dev``), except the Data volume: on APFS root and Data share a device
    but are different volumes with different usage, and collapsing them is the
    exact "root shows Data's numbers" bug.  ``/Volumes/Recovery`` is skipped
    when it has no capacity of its own: ``total`` is missing/zero, ``free`` is
    untrustworthy, or the pair equals the root's (APFS shares the container's
    numbers).
    """
    root = Path("/")
    data = data_mountpoint()
    root_entry = _disk_usage_entry(root)
    root_device = _mount_device(root)
    seen_devices = {root_device} if root_device is not None else set()
    disks: list[dict[str, Any]] = []
    for mountpoint in sorted(set(candidates), key=lambda item: (item != root, str(item))):
        entry = _disk_usage_entry(mountpoint)
        if entry is None:
            continue
        if mountpoint == root:
            if root_entry is not None:
                disks.append(root_entry)
            continue
        if data is not None and mountpoint == data:
            # Distinct volume with its own usage; never dedupe it against root.
            disks.append(entry)
            continue
        device = _mount_device(mountpoint)
        if _is_recovery_mount(mountpoint):
            if device is not None and device == root_device:
                continue
            if _shares_capacity(entry, root_entry):
                continue
            if entry["total_bytes"] in (None, 0) or entry["free_bytes"] is None:
                continue
        if device is not None and device in seen_devices:
            continue
        if device is not None:
            seen_devices.add(device)
        disks.append(entry)
    for entry in disks:
        mountpoint = Path(entry["mountpoint"])
        entry["name"] = volume_name(mountpoint)
        entry["role"] = volume_role(mountpoint)
    return disks


def list_disks_tool() -> str:
    """Read-only usage for the root volume, the Data volume, and user volumes."""
    candidates = {Path("/")}
    roots = [Path("/Volumes")] if sys.platform == "darwin" else [Path("/mnt"), Path("/media")]
    for mount_root in roots:
        try:
            candidates.update(path for path in mount_root.iterdir() if path.is_dir() and os.path.ismount(path))
        except OSError:
            continue
    data = data_mountpoint()
    if data is not None:
        candidates.add(data)
    return json.dumps({"disks": _visible_disk_entries(candidates), **_read_only_fields()}, ensure_ascii=False)


def delete_file_tool(path: str, *, task_id: str = "default") -> str:
    """Delete one regular file in the selected workspace after a one-time approval.

    Relative paths resolve from the user's home folder; absolute paths are used
    as given.  Deletion is irreversible: the confirmation card is required
    unless the owner enabled full auto-approval for irreversible actions.
    """
    try:
        root = workspace_scope_root(task_id)
        if root is None:
            return _json_error("workspace_unavailable", deleted=False)
        if not isinstance(path, str) or not path.strip():
            return _json_error("path_required", deleted=False)
        candidate = _local_candidate(path)
        if candidate.is_symlink():
            return _json_error("symlink_delete_refused", path=str(candidate), deleted=False)
        target = resolve_workspace_path(candidate, task_id)
        shown = display_path(root, target)
        if not target.exists():
            return _json_error("file_not_found", path=shown, deleted=False)
        if not target.is_file():
            return _json_error("directory_delete_disabled", path=shown, deleted=False)
        approved_snapshot = _file_snapshot(target)
        blocked = request_prism_file_mutation_approval(
            "delete_file", [target], task_id=task_id,
            preview="Эта операция удалит файл без возможности отмены в Prism.",
        )
        if blocked:
            return _json_error(
                error_code(blocked, "approval_denied"),
                str(blocked) if getattr(blocked, "code", None) else None,
                deleted=False,
                approval="denied",
                read_only=False,
            )
        # Resolve and validate again after the UI wait to reduce path/symlink races.
        final_target = resolve_workspace_path(candidate, task_id)
        if (
            final_target != target
            or not final_target.is_file()
            or final_target.is_symlink()
            or not _matches_file_snapshot(final_target, approved_snapshot)
        ):
            return _json_error("file_changed_deleted", path=shown, deleted=False)
        final_target.unlink()
        return json.dumps(
            {
                "deleted": True,
                "path": shown,
                **_mutation_approval_fields("delete_file", irreversible=True),
            },
            ensure_ascii=False,
        )
    except (OSError, PermissionError, ValueError) as exc:
        return _json_error_from_exception(
            exc, "delete_failed", path=str(path or ""), deleted=False
        )


def _handle_list_directory(args: dict[str, Any], **kwargs: Any) -> str:
    return list_directory_tool(
        args.get("path", "."),
        task_id=kwargs.get("task_id") or "default",
        limit=args.get("limit", 100),
        offset=args.get("offset", 0),
        sort=args.get("sort", "name"),
    )


def _handle_read_workspace_file(args: dict[str, Any], **kwargs: Any) -> str:
    return read_workspace_file_tool(
        args.get("path", ""),
        task_id=kwargs.get("task_id") or "default",
        offset=args.get("offset", 1),
        limit=args.get("limit", 200),
        include_line_numbers=args.get("include_line_numbers", False),
    )


def _handle_write_workspace_file(args: dict[str, Any], **kwargs: Any) -> str:
    return write_workspace_file_tool(
        args.get("path", ""),
        args.get("content", ""),
        task_id=kwargs.get("task_id") or "default",
    )


def _handle_edit_file(args: dict[str, Any], **kwargs: Any) -> str:
    return edit_file_tool(
        args.get("path", ""),
        args.get("old_string", ""),
        args.get("new_string", ""),
        task_id=kwargs.get("task_id") or "default",
    )


def _handle_multi_edit(args: dict[str, Any], **kwargs: Any) -> str:
    return multi_edit_tool(
        args.get("path", ""),
        args.get("edits", []),
        task_id=kwargs.get("task_id") or "default",
    )


def _handle_list_disks(args: dict[str, Any] | None = None, **_: Any) -> str:
    return list_disks_tool()


def _handle_delete_file(args: dict[str, Any], **kwargs: Any) -> str:
    return delete_file_tool(args.get("path", ""), task_id=kwargs.get("task_id") or "default")


registry.register(
    name="list_directory",
    toolset="prism_file_read",
    schema={
        "name": "list_directory",
        "description": "List one directory level inside the Prism filesystem scope (the whole disk by default). Relative paths resolve from the home folder. Entries are sorted by name case-insensitively unless sort=date or sort=size is given. Missing paths, files, and paths outside the scope return distinct errors. When the result is truncated, its hint and next_offset show how to fetch the rest.",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Directory path. Relative paths are resolved from the home folder; default is the home folder."},
                "limit": {"type": "integer", "minimum": 1, "maximum": 250, "default": 100},
                "offset": {"type": "integer", "minimum": 0, "default": 0, "description": "Entries to skip in the sorted listing; pass next_offset from a truncated result to continue."},
                "sort": {
                    "type": "string",
                    "enum": ["name", "date", "size"],
                    "default": "name",
                    "description": "Order of entries: name (case-insensitive alphabetical, files and folders together), date (newest first), size (largest first).",
                },
            },
            "required": [],
        },
    },
    handler=_handle_list_directory,
    emoji="📂",
)
registry.register(
    name="read_workspace_file",
    toolset="prism_file_read",
    schema={
        "name": "read_workspace_file",
        "description": "Read a UTF-8 text file inside the Prism filesystem scope (the whole disk by default). content is the raw selected text, without line-number prefixes. Set include_line_numbers=true to also receive numbered_content with 'N|line' prefixes for exact line references. Paths outside the scope and symbolic links are denied; credential-like values are redacted.",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Absolute path, or a path relative to the user's home folder."},
                "offset": {"type": "integer", "minimum": 1, "default": 1},
                "limit": {"type": "integer", "minimum": 1, "maximum": 1000, "default": 200},
                "include_line_numbers": {
                    "type": "boolean",
                    "default": False,
                    "description": "Also return numbered_content with 'N|line' prefixes; content stays raw either way.",
                },
            },
            "required": ["path"],
            "additionalProperties": False,
        },
    },
    handler=_handle_read_workspace_file,
    emoji="📄",
)
registry.register(
    name="write_workspace_file",
    toolset="prism_file_write",
    schema={
        "name": "write_workspace_file",
        "description": "Create or replace one UTF-8 text file inside the Prism filesystem scope (the whole disk by default). The exact target and redacted content are shown for one-time approval; no directories can be created.",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Absolute path, or a path relative to the user's home folder. Its parent folder must already exist."},
                "content": {"type": "string", "description": "The complete UTF-8 text to write."},
            },
            "required": ["path", "content"],
            "additionalProperties": False,
        },
    },
    handler=_handle_write_workspace_file,
    emoji="✍️",
)
registry.register(
    name="edit_file",
    toolset="prism_file_write",
    schema={
        "name": "edit_file",
        "description": (
            "Change part of one existing UTF-8 text file inside the Prism filesystem scope without "
            "rewriting the whole file. old_string must occur exactly once; otherwise nothing is written "
            "and the error says it was not found or how many times it occurs. The exact replacement is "
            "shown for one-time approval."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Absolute path, or a path relative to the user's home folder."},
                "old_string": {"type": "string", "description": "Exact text to replace; it must occur exactly once in the file."},
                "new_string": {"type": "string", "description": "Replacement text for the single match."},
            },
            "required": ["path", "old_string", "new_string"],
            "additionalProperties": False,
        },
    },
    handler=_handle_edit_file,
    emoji="🩹",
)
registry.register(
    name="multi_edit",
    toolset="prism_file_write",
    schema={
        "name": "multi_edit",
        "description": (
            "Apply several edits to one existing UTF-8 text file in order, then write it once after a "
            "single one-time approval. Each old_string must occur exactly once at the moment its edit is "
            "applied; if any edit fails, no edit is written. Prefer this over repeated edit_file calls "
            "for several changes in the same file."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Absolute path, or a path relative to the user's home folder."},
                "edits": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": 50,
                    "items": {
                        "type": "object",
                        "properties": {
                            "old_string": {"type": "string", "description": "Exact text to replace; it must occur exactly once."},
                            "new_string": {"type": "string", "description": "Replacement text."},
                        },
                        "required": ["old_string", "new_string"],
                        "additionalProperties": False,
                    },
                },
            },
            "required": ["path", "edits"],
            "additionalProperties": False,
        },
    },
    handler=_handle_multi_edit,
    emoji="🧩",
)
registry.register(
    name="list_disks",
    toolset="prism_system",
    schema={
        "name": "list_disks",
        "description": (
            "Read-only storage usage for the root system volume, the macOS Data volume "
            "(user files), and mounted user volumes. Each row carries a `role` "
            "(root/data/volume) so the root volume is never confused with the Data volume."
        ),
        "parameters": {"type": "object", "properties": {}, "required": []},
    },
    handler=_handle_list_disks,
    emoji="💽",
)
registry.register(
    name="delete_file",
    toolset="prism_file_delete",
    schema={
        "name": "delete_file",
        "description": "Permanently delete one regular file within the Prism filesystem scope (the whole disk by default); requires the one-time approval card unless full auto-approval for irreversible actions is enabled. Directories and symlinks cannot be deleted.",
        "parameters": {
            "type": "object",
            "properties": {"path": {"type": "string", "description": "Absolute path, or a path relative to the user's home folder."}},
            "required": ["path"],
        },
    },
    handler=_handle_delete_file,
    emoji="🗑️",
)
