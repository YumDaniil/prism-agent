"""Prism's backup tool: create, list, preview and restore verified folder archives.

Design rules:

* archives are written and read by the standard library (``zipfile``/``tarfile``),
  so no archive binary is spawned and ``shell`` is never involved;
* every archive embeds ``prism-backup-manifest.json`` — relative path, size and
  SHA-256 of every file, plus the directory list.  ``restore`` verifies each
  written file against that manifest and reports mismatches instead of claiming
  success;
* ``restore`` is a two-gate action: ``confirm=true`` plus a live Prism approval
  card, and only into an existing, empty folder unless ``overwrite=true``.  With
  overwrite only files that collide with the archive are replaced; a folder is
  never replaced by a file and nothing is ever deleted;
* ``preview`` runs the same destination gate as ``restore`` and reports
  ``would_write`` plus ``blocking_reason`` and the colliding names, so a caller
  can decide from the preview whether a restore is safe;
* every relative path (source, destination, restore target and archive) is
  anchored at the user's home folder — ``Downloads/x`` means ``~/Downloads/x`` —
  while absolute paths are used exactly as given.  This is the same rule every
  other Prism file tool follows; the workspace grant still confines the result;
* OS roots, the home folder and Prism's own runtime are refused as source or
  destination, the total uncompressed size is bounded before a byte is written,
  and ``--delete``-style flags are rejected outright: this tool has no delete
  mode at all.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import tarfile
import time
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any

from tools import prism_ops_common as ops
from tools.registry import registry

MANIFEST_NAME = "prism-backup-manifest.json"
MANIFEST_FORMAT = "prism-backup-manifest"
MANIFEST_VERSION = 1
DEFAULT_MAX_MB = 1024
HARD_MAX_MB = 8 * 1024
MAX_ENTRIES = 50_000
MAX_ARCHIVE_ENTRIES = 60_000
MAX_MANIFEST_BYTES = 32 * 1024 * 1024
MAX_SAMPLE_PATHS = 30
_MAX_ARCHIVE_NAME = 120
_CHUNK = 1024 * 1024

_MESSAGES: dict[str, str] = {
    "backup_action_invalid": (
        "Неизвестное действие «{action}» для backup_control. Доступны: create, list, preview, restore."
    ),
    "backup_source_required": "Укажите папку-источник (source), которую нужно сохранить",
    "backup_destination_required": "Укажите папку назначения (destination)",
    "backup_destination_missing": "Папка назначения не существует: {path}. Создайте её заранее",
    "backup_destination_not_directory": "Путь назначения не является папкой: {path}",
    "backup_source_not_directory": "Источник должен быть папкой, а не файлом: {path}",
    "backup_archive_required": "Укажите путь к архиву копии (archive)",
    "backup_archive_invalid": "Файл не является корректным архивом {format}: {path}",
    "backup_archive_changed": (
        "Архив изменился во время подтверждения; восстановление отменено, повторите попытку"
    ),
    "backup_format_invalid": "Формат копии должен быть zip или tar.gz, получено: {format}",
    "backup_name_invalid": (
        "Недопустимое имя копии: {name}. Используйте буквы, цифры, точку, дефис и подчёркивание"
    ),
    "backup_exists": "Файл уже существует и не будет перезаписан: {path}",
    "backup_output_inside_source": (
        "Архив нельзя создавать внутри папки-источника: {path}. Выберите другую папку назначения"
    ),
    "backup_system_path_protected": (
        "Системный путь защищён: {path}. Резервное копирование и восстановление здесь запрещены"
    ),
    "backup_runtime_path_protected": (
        "Служебная папка Prism защищена: {path}. Она содержит сеансы и учётные данные и не копируется"
    ),
    "backup_home_path_protected": (
        "Домашняя папка целиком защищена: {path}. Укажите конкретную вложенную папку"
    ),
    "backup_delete_forbidden": (
        "Параметр содержит «{flag}»: backup_control никогда не удаляет файлы и не принимает "
        "флаги удаления"
    ),
    "backup_too_large": (
        "Объём данных {size} байт превышает лимит {limit} байт. Увеличьте max_size_mb "
        "или выберите папку меньше"
    ),
    "backup_too_many_files": "Файлов больше лимита {limit}; выберите папку меньше",
    "backup_scan_failed": "Не удалось прочитать папку-источник: {path} ({detail})",
    "backup_read_failed": "Не удалось прочитать файл: {path} ({detail})",
    "backup_create_failed": "Не удалось создать архив: {detail}",
    "backup_manifest_missing": (
        "В архиве нет манифеста {manifest}: копия создана не Prism или повреждена"
    ),
    "backup_manifest_invalid": "Манифест копии повреждён: {detail}",
    "backup_manifest_mismatch": (
        "Содержимое архива не совпадает с манифестом: файлов в манифесте {expected}, "
        "в архиве {actual}; восстановление отменено"
    ),
    "backup_entry_unsafe": (
        "Небезопасный путь в манифесте: {path}. Абсолютные пути и «..» запрещены"
    ),
    "backup_entry_duplicate": "Путь повторяется в манифесте: {path}",
    "backup_entry_reserved": (
        "Имя {name} зарезервировано под манифест копии; переименуйте этот файл или папку"
    ),
    "backup_entry_size_mismatch": (
        "Размер файла {path} не совпадает с манифестом: ожидалось {expected} байт, "
        "получено {actual}"
    ),
    "backup_destination_not_empty": (
        "Папка восстановления должна быть пустой: {path}. Ничего не изменено"
    ),
    "backup_restore_conflict": (
        "В папке восстановления уже есть файл {path}; перезапись запрещена, ничего не изменено"
    ),
    "backup_restore_directory_conflict": (
        "Нельзя заменить существующую папку файлом: {path}. Восстановление отменено, ничего не изменено"
    ),
    "backup_restore_failed": "Не удалось восстановить копию: {detail}",
    "backup_verify_failed": (
        "Копия восстановлена, но {count} файл(ов) не совпали с SHA-256 из манифеста"
    ),
    "backup_list_failed": "Не удалось прочитать папку с копиями: {path} ({detail})",
}
ops.OPS_MESSAGES.update(_MESSAGES)

#: OS roots a backup must never read from or write into.  /private/var/folders
#: (pytest and per-user temporary items) is deliberately not covered.
_PROTECTED_DIRS = (
    "/System",
    "/Library",
    "/Applications",
    "/usr",
    "/bin",
    "/sbin",
    "/etc",
    "/dev",
    "/Volumes",
    "/cores",
    "/opt",
    "/private/etc",
    "/private/var/db",
    "/private/var/vm",
)
#: Flags that make a copy tool delete data on the far side; this tool refuses them.
_FORBIDDEN_FLAGS = (
    "--delete",
    "--delete-after",
    "--delete-before",
    "--delete-during",
    "--delete-excluded",
    "--remove-source-files",
)
_SHA256_RE = re.compile(r"[0-9a-f]{64}")
_ARCHIVE_NAME_RE = re.compile(r"[^\w .\-]", re.UNICODE)

_SCHEMA = {
    "name": "backup_control",
    "description": (
        "Create and restore verified folder backups. create packs one folder into an archive "
        "(.tar.gz or .zip) with an embedded prism-backup-manifest.json (relative path, size and "
        "SHA-256 of every file) and never overwrites an existing archive. list shows the backups in "
        "a folder. preview shows exactly what a restore would write, without writing anything, "
        "including would_write, blocking_reason and the names of colliding files. restore requires "
        "confirm=true plus a Prism approval card and writes only into an existing EMPTY folder; with "
        "overwrite=true it may replace files that collide with the archive, but never a folder and "
        "never an unrelated file. Every written file is checked against the manifest. Paths: an "
        "absolute path (source, destination, archive) is used exactly as given, while a relative path "
        "is resolved from the user's home folder — Downloads/photos means ~/Downloads/photos, not "
        "<workspace>/Downloads/photos. Nothing is ever deleted, --delete-style flags are refused, OS "
        "roots/home/Prism runtime paths are protected, and the uncompressed size is bounded by "
        "max_size_mb."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["create", "list", "preview", "restore"],
                "description": "Operation to run.",
            },
            "source": {
                "type": "string",
                "description": (
                    "create: folder to back up (must exist). A relative path resolves from the "
                    "home folder (Downloads/x -> ~/Downloads/x); an absolute path is used as given."
                ),
            },
            "destination": {
                "type": "string",
                "description": (
                    "create: existing folder that receives the archive. list: folder with backups "
                    "(default: the home folder). preview/restore: existing folder to restore into. "
                    "A relative path resolves from the home folder; an absolute path is used as given."
                ),
            },
            "archive": {
                "type": "string",
                "description": (
                    "preview/restore: path to a .zip or .tar.gz produced by this tool. A relative "
                    "path resolves from the home folder; an absolute path is used as given."
                ),
            },
            "name": {
                "type": "string",
                "description": (
                    "create: archive base name without extension; default backup-<folder>-<UTC time>. "
                    "An existing file is never overwritten."
                ),
            },
            "format": {
                "type": "string",
                "enum": ["tar.gz", "zip"],
                "default": "tar.gz",
                "description": "create: archive format.",
            },
            "max_size_mb": {
                "type": "integer",
                "minimum": 1,
                "maximum": HARD_MAX_MB,
                "default": DEFAULT_MAX_MB,
                "description": "Upper bound for the total uncompressed size, in MiB.",
            },
            "verify": {
                "type": "boolean",
                "default": False,
                "description": "preview: also re-hash every archive entry against the manifest (read-only, slower).",
            },
            "limit": {
                "type": "integer",
                "minimum": 1,
                "maximum": 200,
                "default": 50,
                "description": "list: maximum rows returned.",
            },
            "confirm": {
                "type": "boolean",
                "default": False,
                "description": "restore: must be true; the Prism approval card is the second gate.",
            },
            "overwrite": {
                "type": "boolean",
                "default": False,
                "description": (
                    "preview/restore: allow replacing files that already exist at archive paths in a "
                    "non-empty destination. Folders and unrelated files are never replaced or deleted. "
                    "preview reports the same decision in would_write/blocking_reason."
                ),
            },
        },
        "required": ["action"],
        "additionalProperties": False,
    },
}


# ---------------------------------------------------------------------------
# paths, limits and guards
# ---------------------------------------------------------------------------


def _iso(timestamp: float) -> str:
    return datetime.fromtimestamp(timestamp, timezone.utc).replace(microsecond=0).isoformat()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(_CHUNK)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _runtime_roots() -> list[Path]:
    """Prism/Hermes runtime folders: sessions, approvals and credentials live there."""
    roots: list[Path] = []
    try:
        from hermes_constants import get_hermes_home

        roots.append(Path(get_hermes_home()))
    except Exception:  # noqa: BLE001 - the guard must work even without the runtime
        pass
    roots.extend([Path.home() / ".hermes", Path.home() / ".prism-agent"])
    return roots


def _assert_writable_target(path: Path) -> None:
    """Refuse OS roots, the whole home folder and Prism's own runtime."""
    resolved = path.resolve(strict=False)
    if resolved == Path("/"):
        raise ops.OpsError("backup_system_path_protected", path=str(resolved))
    for root in _PROTECTED_DIRS:
        base = Path(root)
        if resolved == base or resolved.is_relative_to(base):
            raise ops.OpsError("backup_system_path_protected", path=str(resolved))
    if resolved in {Path("/Users"), Path.home().resolve()}:
        raise ops.OpsError("backup_home_path_protected", path=str(resolved))
    for runtime in _runtime_roots():
        try:
            runtime_resolved = runtime.resolve(strict=False)
        except OSError:
            continue
        if resolved == runtime_resolved or resolved.is_relative_to(runtime_resolved):
            raise ops.OpsError("backup_runtime_path_protected", path=str(resolved))


def _reject_delete_flags(*values: Any) -> None:
    """Refuse ``--delete``-style flags anywhere in the call, before any work."""
    for value in values:
        text = str(value or "")
        lowered = text.casefold()
        for flag in _FORBIDDEN_FLAGS:
            if flag in lowered:
                raise ops.OpsError("backup_delete_forbidden", flag=flag)


def _home_directory() -> Path:
    """Base for relative backup paths, matching the file tools; a test seam."""
    return Path.home()


def _path_candidate(path: str | Path) -> str:
    """Turn a caller's path into what the workspace grant will resolve.

    The file tools anchor a relative path at the user's home folder
    (``Downloads/x`` -> ``~/Downloads/x``), so ``backup_control`` must read it the
    same way instead of looking for ``<workspace>/Downloads/x``.  Absolute paths
    and ``~`` expansions are used exactly as given, and the grant still confines
    the result.  The bare default ``.`` means the home folder, as in every other
    file tool, so ``list`` without ``destination`` shows the home folder.
    """
    raw = str(path or ".").strip() or "."
    candidate = Path(raw).expanduser()
    return str(candidate if candidate.is_absolute() else _home_directory() / candidate)


def _existing_dir(raw: str, task_id: str, *, code: str = "backup_source_not_directory") -> Path:
    candidate = _path_candidate(raw)
    try:
        path = ops.resolve_scope_path(candidate, task_id)
    except ops.OpsError as exc:
        if exc.code == "path_not_found" and code == "backup_destination_not_directory":
            raise ops.OpsError("backup_destination_missing", path=candidate) from exc
        raise
    if not path.is_dir():
        raise ops.OpsError(code, path=str(path))
    return path


def _existing_archive(raw: str, task_id: str) -> tuple[Path, str]:
    if not str(raw or "").strip():
        raise ops.OpsError("backup_archive_required")
    path = ops.resolve_scope_path(_path_candidate(raw), task_id)
    if not path.is_file():
        raise ops.OpsError("backup_archive_invalid", path=str(path), format="архив")
    file_format = _format_for_path(path)
    if file_format is None:
        raise ops.OpsError("backup_format_invalid", format=path.suffix or "без расширения")
    return path, file_format


def _format_for_path(path: Path) -> str | None:
    name = path.name.lower()
    if name.endswith(".zip"):
        return "zip"
    if name.endswith(".tar.gz") or name.endswith(".tgz"):
        return "tar.gz"
    return None


def _validate_format(value: Any) -> str:
    text = str(value or "tar.gz").strip().lower()
    aliases = {"tgz": "tar.gz", "targz": "tar.gz", "tar": "tar.gz", "gz": "tar.gz"}
    text = aliases.get(text, text)
    if text not in {"zip", "tar.gz"}:
        raise ops.OpsError("backup_format_invalid", format=str(value))
    return text


def _archive_name(raw: Any, source: Path, file_format: str) -> str:
    suffix = ".zip" if file_format == "zip" else ".tar.gz"
    base = str(raw or "").strip()
    if not base:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        folder = _ARCHIVE_NAME_RE.sub("-", source.name).strip(" .-") or "folder"
        base = f"backup-{folder[:60]}-{stamp}"
    if base.lower().endswith(suffix):
        base = base[: -len(suffix)]
    if (
        not base
        or len(base) > _MAX_ARCHIVE_NAME
        or base.startswith(".")
        or base.startswith("-")
        or "/" in base
        or "\\" in base
        or _ARCHIVE_NAME_RE.sub("", base) != base
    ):
        raise ops.OpsError("backup_name_invalid", name=str(raw)[:120])
    return f"{base}{suffix}"


def _safe_rel(name: Any) -> bool:
    """True for a relative archive path that cannot escape its destination."""
    if not isinstance(name, str) or not name or name == MANIFEST_NAME:
        return False
    if "\x00" in name or name.startswith("/"):
        return False
    parts = re.split(r"[\\/]", name)
    if any(part in {"", ".", ".."} for part in parts):
        return False
    return not (parts[0].endswith(":") and len(parts[0]) == 2)


# ---------------------------------------------------------------------------
# scanning and manifest
# ---------------------------------------------------------------------------


def _scan_source(root: Path, max_bytes: int) -> dict[str, Any]:
    """Walk ``root`` without following symlinks; bounded by size and entry count.

    Symlinks and special files are reported as skipped, never followed: a link
    to ``/etc`` must not pull the system into a user's backup.
    """
    files: list[dict[str, Any]] = []
    directories: list[str] = []
    symlinks: list[str] = []
    special: list[str] = []
    total = 0
    stack: list[tuple[Path, PurePosixPath]] = [(root, PurePosixPath())]
    while stack:
        current, relative = stack.pop()
        try:
            with os.scandir(current) as handle:
                children = sorted(handle, key=lambda item: item.name)
        except OSError as exc:
            raise ops.OpsError(
                "backup_scan_failed", path=str(current), detail=f"{type(exc).__name__}: {exc}"
            ) from exc
        for child in children:
            child_rel = relative / child.name
            name = child_rel.as_posix()
            try:
                if child.is_symlink():
                    symlinks.append(name)
                    continue
                if child.is_dir(follow_symlinks=False):
                    if child_rel == PurePosixPath(MANIFEST_NAME):
                        raise ops.OpsError("backup_entry_reserved", name=MANIFEST_NAME)
                    directories.append(name)
                    stack.append((Path(child.path), child_rel))
                    continue
                if not child.is_file(follow_symlinks=False):
                    special.append(name)
                    continue
                if child_rel == PurePosixPath(MANIFEST_NAME):
                    raise ops.OpsError("backup_entry_reserved", name=MANIFEST_NAME)
                stat = child.stat(follow_symlinks=False)
                if stat.st_size > max_bytes - total:
                    raise ops.OpsError("backup_too_large", size=total + stat.st_size, limit=max_bytes)
                total += stat.st_size
                files.append(
                    {
                        "path": name,
                        "size": int(stat.st_size),
                        "modified": _iso(stat.st_mtime),
                        "_mtime_ns": stat.st_mtime_ns,
                    }
                )
                if len(files) > MAX_ENTRIES:
                    raise ops.OpsError("backup_too_many_files", limit=MAX_ENTRIES)
            except OSError as exc:
                raise ops.OpsError(
                    "backup_read_failed", path=name, detail=f"{type(exc).__name__}: {exc}"
                ) from exc
    files.sort(key=lambda item: item["path"])
    directories.sort()
    return {
        "files": files,
        "directories": directories,
        "symlinks": sorted(symlinks),
        "special": sorted(special),
        "total_bytes": total,
    }


def _hash_files(root: Path, files: list[dict[str, Any]]) -> None:
    for item in files:
        path = root / item["path"]
        try:
            item["sha256"] = _sha256_file(path)
        except OSError as exc:
            raise ops.OpsError(
                "backup_read_failed",
                path=item["path"],
                detail=f"{type(exc).__name__}: {exc}",
            ) from exc


def _build_manifest(
    source: Path,
    archive_name: str,
    file_format: str,
    scan: dict[str, Any],
) -> dict[str, Any]:
    entries = [
        {
            "path": item["path"],
            "size": item["size"],
            "sha256": item["sha256"],
            "modified": item["modified"],
        }
        for item in scan["files"]
    ]
    return {
        "format": MANIFEST_FORMAT,
        "version": MANIFEST_VERSION,
        "created_at": _iso(time.time()),
        "source": str(source),
        "source_name": source.name,
        "archive_name": archive_name,
        "archive_format": file_format,
        "file_count": len(entries),
        "total_bytes": scan["total_bytes"],
        "directories": list(scan["directories"]),
        "entries": entries,
        "skipped": {
            "symlink_count": len(scan["symlinks"]),
            "special_count": len(scan["special"]),
            "symlinks": scan["symlinks"][:MAX_SAMPLE_PATHS],
            "special": scan["special"][:MAX_SAMPLE_PATHS],
        },
        "tool": "prism backup_control",
    }


def _validate_manifest(payload: Any, archive: Path) -> dict[str, Any]:
    """Validate a decoded manifest; any deviation is a coded Russian error."""
    if not isinstance(payload, dict) or payload.get("format") != MANIFEST_FORMAT:
        raise ops.OpsError("backup_manifest_invalid", detail="поле format не совпадает")
    if payload.get("version") != MANIFEST_VERSION:
        raise ops.OpsError(
            "backup_manifest_invalid", detail=f"версия манифеста {payload.get('version')}"
        )
    raw_entries = payload.get("entries")
    raw_directories = payload.get("directories", [])
    if not isinstance(raw_entries, list) or not isinstance(raw_directories, list):
        raise ops.OpsError("backup_manifest_invalid", detail="entries/directories не списки")
    seen: set[str] = set()
    entries: list[dict[str, Any]] = []
    total = 0
    for item in raw_entries:
        if not isinstance(item, dict):
            raise ops.OpsError("backup_manifest_invalid", detail="запись манифеста не объект")
        relative = item.get("path")
        if not _safe_rel(relative):
            raise ops.OpsError("backup_entry_unsafe", path=str(relative)[:200])
        if relative in seen:
            raise ops.OpsError("backup_entry_duplicate", path=relative)
        seen.add(relative)
        size = item.get("size")
        if isinstance(size, bool) or not isinstance(size, int) or size < 0:
            raise ops.OpsError("backup_manifest_invalid", detail=f"размер {relative}")
        digest = item.get("sha256")
        if not isinstance(digest, str) or not _SHA256_RE.fullmatch(digest.lower()):
            raise ops.OpsError("backup_manifest_invalid", detail=f"sha256 {relative}")
        total += size
        entries.append(
            {"path": relative, "size": size, "sha256": digest.lower(), "modified": item.get("modified")}
        )
    directories: list[str] = []
    for relative in raw_directories:
        if not _safe_rel(relative) or relative in seen:
            raise ops.OpsError("backup_entry_unsafe", path=str(relative)[:200])
        seen.add(relative)
        directories.append(relative)
    if len(entries) > MAX_ARCHIVE_ENTRIES:
        raise ops.OpsError("backup_too_many_files", limit=MAX_ARCHIVE_ENTRIES)
    declared_total = payload.get("total_bytes")
    if declared_total is not None and declared_total != total:
        raise ops.OpsError(
            "backup_manifest_invalid",
            detail=f"total_bytes {declared_total} не равен сумме {total}",
        )
    declared_count = payload.get("file_count")
    if declared_count is not None and declared_count != len(entries):
        raise ops.OpsError(
            "backup_manifest_invalid",
            detail=f"file_count {declared_count} не равен {len(entries)}",
        )
    return {
        "raw": payload,
        "entries": entries,
        "directories": directories,
        "total_bytes": total,
    }


def _read_manifest(archive: Path, file_format: str) -> dict[str, Any]:
    """Read and validate the embedded manifest; the archive is never extracted."""
    try:
        if file_format == "zip":
            with zipfile.ZipFile(archive) as handle:
                try:
                    raw = handle.read(MANIFEST_NAME)
                except KeyError as exc:
                    raise ops.OpsError(
                        "backup_manifest_missing",
                        manifest=MANIFEST_NAME,
                    ) from exc
        else:
            raw = b""
            with tarfile.open(archive, "r:gz") as handle:
                member = next((item for item in handle if item.name == MANIFEST_NAME), None)
                if member is None:
                    raise ops.OpsError("backup_manifest_missing", manifest=MANIFEST_NAME)
                stream = handle.extractfile(member)
                if stream is None:
                    raise ops.OpsError(
                        "backup_manifest_invalid", detail="манифест не читается"
                    )
                raw = stream.read(MAX_MANIFEST_BYTES + 1)
    except ops.OpsError:
        raise
    except (zipfile.BadZipFile, tarfile.TarError, OSError, EOFError) as exc:
        raise ops.OpsError(
            "backup_archive_invalid",
            path=str(archive),
            format=file_format,
            detail=f"{type(exc).__name__}: {exc}",
        ) from exc
    if len(raw) > MAX_MANIFEST_BYTES:
        raise ops.OpsError("backup_manifest_invalid", detail="манифест слишком большой")
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise ops.OpsError(
            "backup_manifest_invalid", detail=f"{type(exc).__name__}: {exc}"
        ) from exc
    return _validate_manifest(payload, archive)


# ---------------------------------------------------------------------------
# archive writing and member index
# ---------------------------------------------------------------------------


def _write_archive(
    target: Path,
    file_format: str,
    source: Path,
    scan: dict[str, Any],
    manifest_bytes: bytes,
) -> None:
    if file_format == "zip":
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, allowZip64=True) as handle:
            directories = scan["directories"]
            for relative in directories:
                info = zipfile.ZipInfo(f"{relative}/")
                info.external_attr = (0o40755 << 16) | 0x10
                info.date_time = time.localtime()[:6]
                handle.writestr(info, b"")
            for item in scan["files"]:
                handle.write(source / item["path"], arcname=item["path"])
            handle.writestr(MANIFEST_NAME, manifest_bytes)
        return
    with tarfile.open(target, "w:gz", format=tarfile.PAX_FORMAT, compresslevel=6) as handle:
        info = tarfile.TarInfo(MANIFEST_NAME)
        info.size = len(manifest_bytes)
        info.mtime = int(time.time())
        info.mode = 0o644
        handle.addfile(info, io.BytesIO(manifest_bytes))
        for relative in scan["directories"]:
            handle.add(source / relative, arcname=relative, recursive=False)
        for item in scan["files"]:
            handle.add(source / item["path"], arcname=item["path"], recursive=False)


def _archive_members(archive: Path, file_format: str) -> dict[str, int]:
    """Map every regular file member (except the manifest) to its stored size."""
    members: dict[str, int] = {}
    try:
        if file_format == "zip":
            with zipfile.ZipFile(archive) as handle:
                for info in handle.infolist():
                    if info.is_dir() or info.filename == MANIFEST_NAME:
                        continue
                    members[info.filename] = int(info.file_size)
        else:
            with tarfile.open(archive, "r:gz") as handle:
                for member in handle.getmembers():
                    if not member.isfile() or member.name == MANIFEST_NAME:
                        continue
                    members[member.name] = int(member.size)
    except (zipfile.BadZipFile, tarfile.TarError, OSError, EOFError) as exc:
        raise ops.OpsError(
            "backup_archive_invalid",
            path=str(archive),
            format=file_format,
            detail=f"{type(exc).__name__}: {exc}",
        ) from exc
    return members


def _preflight_members(archive: Path, file_format: str, data: dict[str, Any]) -> dict[str, int]:
    """Prove the archive matches its manifest before a single byte is written."""
    members = _archive_members(archive, file_format)
    if len(members) > MAX_ARCHIVE_ENTRIES:
        raise ops.OpsError("backup_too_many_files", limit=MAX_ARCHIVE_ENTRIES)
    expected = {item["path"]: item["size"] for item in data["entries"]}
    if set(members) != set(expected):
        raise ops.OpsError(
            "backup_manifest_mismatch",
            expected=len(expected),
            actual=len(members),
        )
    for relative, size in expected.items():
        if members[relative] != size:
            raise ops.OpsError(
                "backup_entry_size_mismatch",
                path=relative,
                expected=size,
                actual=members[relative],
            )
    return members


def _hash_archive_entries(archive: Path, file_format: str, data: dict[str, Any]) -> dict[str, Any]:
    """Read-only integrity pass used by ``preview verify=true``.

    Each member is read only up to its declared size + 1 byte, so a lying
    manifest cannot make the preview decompress an unbounded payload.
    """
    expected = {item["path"]: item for item in data["entries"]}
    mismatches: list[dict[str, Any]] = []
    checked = 0

    def _check(name: str, stream: Any) -> None:
        nonlocal checked
        item = expected[name]
        digest = hashlib.sha256()
        read = 0
        while read <= item["size"]:
            chunk = stream.read(min(_CHUNK, item["size"] + 1 - read))
            if not chunk:
                break
            read += len(chunk)
            digest.update(chunk)
        checked += 1
        if read != item["size"]:
            mismatches.append({"path": name, "reason": "size"})
        elif digest.hexdigest() != item["sha256"]:
            mismatches.append({"path": name, "reason": "sha256"})

    try:
        if file_format == "zip":
            with zipfile.ZipFile(archive) as handle:
                for info in handle.infolist():
                    if info.is_dir() or info.filename not in expected:
                        continue
                    with handle.open(info) as stream:
                        _check(info.filename, stream)
        else:
            with tarfile.open(archive, "r:gz") as handle:
                for member in handle:
                    if not member.isfile() or member.name not in expected:
                        continue
                    stream = handle.extractfile(member)
                    if stream is None:
                        continue
                    _check(member.name, stream)
    except (zipfile.BadZipFile, tarfile.TarError, OSError, EOFError) as exc:
        raise ops.OpsError(
            "backup_archive_invalid",
            path=str(archive),
            format=file_format,
            detail=f"{type(exc).__name__}: {exc}",
        ) from exc
    return {"checked": checked, "mismatches": mismatches[:MAX_SAMPLE_PATHS], "mismatch_count": len(mismatches)}


# ---------------------------------------------------------------------------
# actions
# ---------------------------------------------------------------------------


def _resolve_limit(value: Any) -> int:
    megabytes = ops.as_int(value, field="max_size_mb", minimum=1, maximum=HARD_MAX_MB)
    return megabytes * 1024 * 1024


def _create(
    source: str,
    destination: str,
    *,
    name: Any,
    file_format: Any,
    max_bytes: int,
    task_id: str,
) -> dict[str, Any]:
    if not str(source or "").strip():
        raise ops.OpsError("backup_source_required")
    if not str(destination or "").strip():
        raise ops.OpsError("backup_destination_required")
    source_path = _existing_dir(source, task_id)
    destination_path = _existing_dir(
        destination, task_id, code="backup_destination_not_directory"
    )
    _assert_writable_target(source_path)
    _assert_writable_target(destination_path)

    resolved_format = _validate_format(file_format)
    archive_path = destination_path / _archive_name(name, source_path, resolved_format)
    if archive_path.exists() or archive_path.is_symlink():
        raise ops.OpsError("backup_exists", path=str(archive_path))
    if archive_path.resolve(strict=False).is_relative_to(source_path):
        raise ops.OpsError("backup_output_inside_source", path=str(archive_path))

    scan = _scan_source(source_path, max_bytes)
    _hash_files(source_path, scan["files"])
    manifest = _build_manifest(source_path, archive_path.name, resolved_format, scan)
    manifest_bytes = json.dumps(manifest, ensure_ascii=False, indent=1).encode("utf-8")
    manifest_sha = hashlib.sha256(manifest_bytes).hexdigest()

    temporary = destination_path / f".{archive_path.name}.{uuid.uuid4().hex}.part"
    try:
        _write_archive(temporary, resolved_format, source_path, scan, manifest_bytes)
        embedded = _read_manifest(temporary, resolved_format)
        if embedded["entries"] != [
            {key: item[key] for key in ("path", "size", "sha256", "modified")}
            for item in manifest["entries"]
        ] or embedded["total_bytes"] != manifest["total_bytes"]:
            raise ops.OpsError(
                "backup_create_failed",
                detail="манифест в архиве не совпал с построенным",
            )
        if archive_path.exists():
            raise ops.OpsError("backup_exists", path=str(archive_path))
        temporary.replace(archive_path)
    except ops.OpsError:
        temporary.unlink(missing_ok=True)
        raise
    except (OSError, tarfile.TarError, zipfile.BadZipFile) as exc:
        temporary.unlink(missing_ok=True)
        raise ops.OpsError(
            "backup_create_failed", detail=f"{type(exc).__name__}: {exc}"
        ) from exc

    changed = [
        item["path"]
        for item in scan["files"]
        if _stat_signature(source_path / item["path"]) != (item["size"], item["_mtime_ns"])
    ]
    warnings: list[str] = []
    if changed:
        warnings.append(
            "Файлы изменились во время копирования: "
            + ", ".join(changed[:5])
            + (f" и ещё {len(changed) - 5}" if len(changed) > 5 else "")
            + ". Повторите копирование, чтобы манифест совпал с содержимым."
        )
    return {
        "action": "create",
        "archive": str(archive_path),
        "format": resolved_format,
        "source": str(source_path),
        "file_count": len(scan["files"]),
        "directory_count": len(scan["directories"]),
        "total_bytes": scan["total_bytes"],
        "archive_bytes": archive_path.stat().st_size,
        "manifest_name": MANIFEST_NAME,
        "manifest_sha256": manifest_sha,
        "verified": True,
        "verification": "embedded manifest read back and matched",
        "consistent": not changed,
        "warnings": warnings,
        "skipped": {
            "symlink_count": len(scan["symlinks"]),
            "special_count": len(scan["special"]),
            "symlinks": scan["symlinks"][:MAX_SAMPLE_PATHS],
            "special": scan["special"][:MAX_SAMPLE_PATHS],
        },
    }


def _stat_signature(path: Path) -> tuple[int, int] | None:
    try:
        stat = path.stat(follow_symlinks=False)
    except OSError:
        return None
    return (int(stat.st_size), stat.st_mtime_ns)


def _list(destination: str, limit: int, task_id: str) -> dict[str, Any]:
    folder = _existing_dir(
        destination or ".", task_id, code="backup_destination_not_directory"
    )
    try:
        candidates = [
            path
            for path in folder.iterdir()
            if path.is_file() and _format_for_path(path) is not None
        ]
    except OSError as exc:
        raise ops.OpsError(
            "backup_list_failed", path=str(folder), detail=f"{type(exc).__name__}: {exc}"
        ) from exc
    rows: list[dict[str, Any]] = []
    for path in candidates:
        file_format = _format_for_path(path) or ""
        row: dict[str, Any] = {
            "name": path.name,
            "path": str(path),
            "format": file_format,
            "archive_bytes": path.stat().st_size,
        }
        try:
            data = _read_manifest(path, file_format)
            row.update(
                {
                    "readable": True,
                    "created_at": data["raw"].get("created_at"),
                    "source": data["raw"].get("source"),
                    "file_count": len(data["entries"]),
                    "total_bytes": data["total_bytes"],
                }
            )
        except ops.OpsError as exc:
            row.update({"readable": False, "code": exc.code, "error": str(exc)})
        rows.append(row)
    rows.sort(key=lambda item: (str(item.get("created_at") or ""), item["name"]), reverse=True)
    total = len(rows)
    limited = rows[:limit]
    return {
        "action": "list",
        "folder": str(folder),
        "total": total,
        "returned": len(limited),
        "truncated": total > len(limited),
        "backups": limited,
    }


def _blocked_plan(reason: str | None) -> dict[str, Any]:
    """A preview/restore plan that forbids writing."""
    return {
        "would_write": False,
        "overwrite": False,
        "blocking_reason": reason,
        "conflicts": [],
        "conflicts_truncated": False,
        "blocking_conflicts": [],
    }


def _destination_blockers(path: Path, entries: list[dict[str, Any]]) -> tuple[list[str], list[str]]:
    """Return (unsafe, directory clashes) among manifest entries inside ``path``.

    A symlinked parent that resolves outside the destination is unsafe; an
    existing folder where the archive wants a file can never be replaced.  Both
    stop a restore even when ``overwrite`` is allowed.
    """
    unsafe: list[str] = []
    clashes: list[str] = []
    root = path.resolve(strict=False)
    for item in entries:
        relative = item["path"]
        target = path / relative
        if not target.resolve(strict=False).is_relative_to(root):
            unsafe.append(relative)
            continue
        if target.is_dir():
            clashes.append(relative)
            continue
        probe = path
        for part in PurePosixPath(relative).parts[:-1]:
            probe = probe / part
            if (probe.exists() or probe.is_symlink()) and not probe.is_dir():
                clashes.append(relative)
                break
    return unsafe, clashes


def _restore_gate(
    path: Path, entries: list[dict[str, Any]], *, overwrite: bool
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Decide whether a restore may write into ``path``; preview and restore share this.

    The gate is the single source of truth: ``restore`` refuses exactly what the
    preview reports as ``would_write=false``.  With ``overwrite`` only collisions
    with archive paths may be replaced; unrelated files are never removed.
    """
    try:
        existing = sorted(item.name for item in path.iterdir())
    except OSError as exc:
        info = {
            "checked": True,
            "path": str(path),
            "status": "unavailable",
            "detail": str(exc),
        }
        return info, _blocked_plan("destination_unavailable")
    conflicts = [
        item["path"]
        for item in entries
        if (path / item["path"]).exists() or (path / item["path"]).is_symlink()
    ]
    status = "ready" if not existing else "not_empty"
    info = {
        "checked": True,
        "path": str(path),
        "status": status,
        "existing_count": len(existing),
        "existing_sample": existing[:10],
        "conflict_count": len(conflicts),
        "conflict_sample": conflicts[:10],
    }
    plan = {
        "would_write": True,
        "overwrite": False,
        "blocking_reason": None,
        "conflicts": conflicts[:MAX_SAMPLE_PATHS],
        "conflicts_truncated": len(conflicts) > MAX_SAMPLE_PATHS,
        "blocking_conflicts": [],
    }
    if status == "ready":
        return info, plan
    if not overwrite:
        plan.update(would_write=False, blocking_reason="destination_not_empty")
        return info, plan
    unsafe, clashes = _destination_blockers(path, entries)
    plan["overwrite"] = True
    if unsafe:
        plan.update(
            would_write=False,
            blocking_reason="backup_entry_unsafe",
            blocking_conflicts=unsafe[:MAX_SAMPLE_PATHS],
        )
    elif clashes:
        plan.update(
            would_write=False,
            blocking_reason="backup_restore_directory_conflict",
            blocking_conflicts=clashes[:MAX_SAMPLE_PATHS],
        )
    return info, plan


def _destination_status(
    raw: str, task_id: str, entries: list[dict[str, Any]], *, overwrite: bool
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Describe a restore target and the gate decision without changing it."""
    if not str(raw or "").strip():
        return {"checked": False}, _blocked_plan("destination_required")
    candidate = _path_candidate(raw)
    try:
        path = ops.resolve_scope_path(candidate, task_id)
    except ops.OpsError as exc:
        if exc.code == "path_not_found":
            return {"checked": True, "path": candidate, "status": "missing"}, _blocked_plan(
                "destination_missing"
            )
        return (
            {"checked": True, "path": candidate, "status": "unavailable", "code": exc.code},
            _blocked_plan(exc.code or "destination_unavailable"),
        )
    if not path.exists():
        return {"checked": True, "path": str(path), "status": "missing"}, _blocked_plan(
            "destination_missing"
        )
    if not path.is_dir():
        return {"checked": True, "path": str(path), "status": "not_directory"}, _blocked_plan(
            "destination_not_directory"
        )
    try:
        _assert_writable_target(path)
    except ops.OpsError as exc:
        return (
            {"checked": True, "path": str(path), "status": "protected", "code": exc.code},
            _blocked_plan(exc.code),
        )
    return _restore_gate(path, entries, overwrite=overwrite)


def _preview(
    archive: str,
    destination: str,
    *,
    max_bytes: int,
    verify: bool,
    overwrite: bool,
    task_id: str,
) -> dict[str, Any]:
    archive_path, file_format = _existing_archive(archive, task_id)
    data = _read_manifest(archive_path, file_format)
    if data["total_bytes"] > max_bytes:
        raise ops.OpsError(
            "backup_too_large", size=data["total_bytes"], limit=max_bytes
        )
    destination_info, plan = _destination_status(
        destination, task_id, data["entries"], overwrite=overwrite
    )
    top_level = sorted({PurePosixPath(item["path"]).parts[0] for item in data["entries"]})
    payload: dict[str, Any] = {
        "action": "preview",
        "archive": str(archive_path),
        "format": file_format,
        "created_at": data["raw"].get("created_at"),
        "source": data["raw"].get("source"),
        "file_count": len(data["entries"]),
        "directory_count": len(data["directories"]),
        "total_bytes": data["total_bytes"],
        "top_level": top_level[:MAX_SAMPLE_PATHS],
        "entries_sample": [item["path"] for item in data["entries"][:MAX_SAMPLE_PATHS]],
        "entries_truncated": len(data["entries"]) > MAX_SAMPLE_PATHS,
        "entry_count": len(data["entries"]),
        "destination": destination_info,
        "conflict_count": destination_info.get("conflict_count", 0),
        "conflicts": plan["conflicts"],
        "conflicts_truncated": plan["conflicts_truncated"],
        "overwrite": plan["overwrite"],
        "would_write": plan["would_write"],
        "blocking_reason": plan["blocking_reason"],
        "blocking_conflicts": plan["blocking_conflicts"],
        "nothing_written": True,
        "max_size_bytes": max_bytes,
    }
    if verify:
        payload["verification"] = _hash_archive_entries(archive_path, file_format, data)
    return payload


def _write_member(
    target: Path,
    stream: Any,
    expected_size: int,
    expected_sha: str,
    *,
    path_label: str,
    overwrite: bool = False,
) -> tuple[int, bool]:
    """Write one file atomically and hash exactly what was written.

    The bytes go to a private temporary name in the same folder and are linked
    to the real name only after the SHA-256 matches, so a corrupted archive
    never leaves unverified content under the restored path.
    """
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.parent / f".{target.name}.{uuid.uuid4().hex}.prism-part"
    digest = hashlib.sha256()
    written = 0
    try:
        with open(temporary, "xb") as handle:
            while True:
                chunk = stream.read(_CHUNK)
                if not chunk:
                    break
                written += len(chunk)
                if written > expected_size:
                    raise ops.OpsError(
                        "backup_entry_size_mismatch",
                        path=path_label,
                        expected=expected_size,
                        actual=written,
                    )
                handle.write(chunk)
                digest.update(chunk)
        if written != expected_size:
            raise ops.OpsError(
                "backup_entry_size_mismatch",
                path=path_label,
                expected=expected_size,
                actual=written,
            )
        if digest.hexdigest() != expected_sha:
            temporary.unlink(missing_ok=True)
            return written, False
        if overwrite and (target.exists() or target.is_symlink()):
            if target.is_dir():
                raise ops.OpsError("backup_restore_directory_conflict", path=path_label)
            try:
                temporary.replace(target)
            except OSError as exc:
                raise ops.OpsError(
                    "backup_restore_failed", detail=f"{type(exc).__name__}: {exc}"
                ) from exc
            return written, True
        try:
            os.link(temporary, target)
        except FileExistsError as exc:
            raise ops.OpsError("backup_restore_conflict", path=path_label) from exc
        except OSError:
            if target.exists() or target.is_symlink():
                raise ops.OpsError("backup_restore_conflict", path=path_label)
            temporary.replace(target)
        return written, True
    finally:
        temporary.unlink(missing_ok=True)


def _extract(
    archive_path: Path,
    file_format: str,
    destination: Path,
    data: dict[str, Any],
    max_bytes: int,
    *,
    overwrite: bool = False,
) -> dict[str, Any]:
    """Restore every manifest entry; verify SHA-256 as it writes.

    Overlaps are refused unless ``overwrite`` was approved, and even then a
    folder is never replaced by a file.
    """
    expected = {item["path"]: item for item in data["entries"]}
    written: list[str] = []
    mismatches: list[dict[str, Any]] = []
    total_written = 0
    try:
        for relative in sorted(data["directories"]):
            (destination / relative).mkdir(parents=True, exist_ok=True)
        if file_format == "zip":
            with zipfile.ZipFile(archive_path) as handle:
                for info in handle.infolist():
                    if info.is_dir() or info.filename not in expected:
                        continue
                    item = expected[info.filename]
                    with handle.open(info) as stream:
                        size, matched = _write_member(
                            destination / item["path"],
                            stream,
                            item["size"],
                            item["sha256"],
                            path_label=item["path"],
                            overwrite=overwrite,
                        )
                    total_written += size
                    if matched:
                        written.append(item["path"])
                    else:
                        mismatches.append({"path": item["path"], "reason": "sha256"})
                    if total_written > max_bytes:
                        raise ops.OpsError(
                            "backup_too_large", size=total_written, limit=max_bytes
                        )
        else:
            with tarfile.open(archive_path, "r:gz") as handle:
                for member in handle:
                    if not member.isfile() or member.name not in expected:
                        continue
                    item = expected[member.name]
                    stream = handle.extractfile(member)
                    if stream is None:
                        raise ops.OpsError(
                            "backup_manifest_invalid", detail=f"файл {member.name} не читается"
                        )
                    size, matched = _write_member(
                        destination / item["path"],
                        stream,
                        item["size"],
                        item["sha256"],
                        path_label=item["path"],
                        overwrite=overwrite,
                    )
                    total_written += size
                    if matched:
                        written.append(item["path"])
                    else:
                        mismatches.append({"path": item["path"], "reason": "sha256"})
                    if total_written > max_bytes:
                        raise ops.OpsError(
                            "backup_too_large", size=total_written, limit=max_bytes
                        )
    except ops.OpsError:
        raise
    except (OSError, tarfile.TarError, zipfile.BadZipFile, EOFError) as exc:
        raise ops.OpsError(
            "backup_restore_failed", detail=f"{type(exc).__name__}: {exc}"
        ) from exc
    if mismatches:
        raise ops.OpsError(
            "backup_verify_failed",
            detail="; ".join(item["path"] for item in mismatches[:5]),
            count=len(mismatches),
            restored=len(written),
            mismatches=mismatches[:MAX_SAMPLE_PATHS],
        )
    return {
        "action": "restore",
        "restored_files": written,
        "file_count": len(written),
        "directory_count": len(data["directories"]),
        "total_bytes": total_written,
        "verified": True,
        "verification": "sha256 per file",
    }


def _refuse_blocked_gate(
    gate: dict[str, Any], info: dict[str, Any], path: Path
) -> None:
    """Turn a blocked preview/restore plan into the restore's coded error."""
    reason = gate["blocking_reason"] or "backup_restore_failed"
    if reason in {"backup_entry_unsafe", "backup_restore_directory_conflict"}:
        raise ops.OpsError(reason, path=gate["blocking_conflicts"][0])
    if reason == "destination_unavailable":
        raise ops.OpsError(
            "backup_restore_failed", detail=str(info.get("detail") or "destination")
        )
    if reason == "destination_not_empty":
        reason = "backup_destination_not_empty"
    raise ops.OpsError(reason, path=str(path))


def _restore(
    archive: str,
    destination: str,
    *,
    max_bytes: int,
    confirm: Any,
    overwrite: Any,
    task_id: str,
) -> dict[str, Any] | str:
    if not str(destination or "").strip():
        raise ops.OpsError("backup_destination_required")
    archive_path, file_format = _existing_archive(archive, task_id)
    destination_path = _existing_dir(
        destination, task_id, code="backup_destination_not_directory"
    )
    _assert_writable_target(destination_path)
    data = _read_manifest(archive_path, file_format)
    if data["total_bytes"] > max_bytes:
        raise ops.OpsError("backup_too_large", size=data["total_bytes"], limit=max_bytes)
    allow_overwrite = overwrite is True
    gate_info, gate = _restore_gate(
        destination_path, data["entries"], overwrite=allow_overwrite
    )
    if not gate["would_write"]:
        _refuse_blocked_gate(gate, gate_info, destination_path)
    for item in data["entries"]:
        target = destination_path / item["path"]
        if not target.resolve(strict=False).is_relative_to(destination_path):
            raise ops.OpsError("backup_entry_unsafe", path=item["path"])
        if allow_overwrite:
            if target.is_dir():
                raise ops.OpsError("backup_restore_directory_conflict", path=item["path"])
        elif target.exists() or target.is_symlink():
            raise ops.OpsError("backup_restore_conflict", path=item["path"])
    _preflight_members(archive_path, file_format, data)

    stat_before = archive_path.stat()
    refusal = ops.require_confirmation(
        "backup_control",
        {
            "action": "restore",
            "archive": str(archive_path),
            "destination": str(destination_path),
            "file_count": len(data["entries"]),
            "total_bytes": data["total_bytes"],
            "overwrite": allow_overwrite,
        },
        confirm=confirm,
        subject=f"восстановление копии {archive_path.name}",
        description=(
            f"Будет восстановлено {len(data['entries'])} файл(ов) ({data['total_bytes']} байт) "
            f"в папку {destination_path}. "
            + (
                "Существующие файлы с теми же именами будут перезаписаны; остальные файлы "
                "не затрагиваются, удаление не выполняется."
                if allow_overwrite
                else "Папка должна быть пустой; существующие файлы не перезаписываются, "
                "удаление не выполняется."
            )
        ),
    )
    if refusal is not None:
        return refusal

    # Consent takes time: prove the archive and the target did not change meanwhile.
    after_info, after_gate = _restore_gate(
        destination_path, data["entries"], overwrite=allow_overwrite
    )
    if not after_gate["would_write"]:
        _refuse_blocked_gate(after_gate, after_info, destination_path)
    after = archive_path.stat()
    if (after.st_size, after.st_mtime_ns) != (stat_before.st_size, stat_before.st_mtime_ns):
        raise ops.OpsError("backup_archive_changed")
    return _extract(
        archive_path,
        file_format,
        destination_path,
        data,
        max_bytes,
        overwrite=allow_overwrite,
    )


def backup_control_tool(
    action: str,
    *,
    source: str = "",
    destination: str = "",
    archive: str = "",
    name: Any = "",
    format: Any = "tar.gz",
    max_size_mb: Any = DEFAULT_MAX_MB,
    verify: Any = False,
    limit: Any = 50,
    confirm: Any = False,
    overwrite: Any = False,
    task_id: str = "default",
) -> str:
    """Run one backup action and return the shared ops JSON envelope."""
    try:
        _reject_delete_flags(source, destination, archive, name, format)
        name_of_action = str(action or "").strip().lower()
        max_bytes = _resolve_limit(max_size_mb)
        if name_of_action == "create":
            return ops.ok_result(
                **_create(
                    source,
                    destination,
                    name=name,
                    file_format=format,
                    max_bytes=max_bytes,
                    task_id=task_id,
                )
            )
        if name_of_action == "list":
            count = ops.as_int(limit, field="limit", minimum=1, maximum=200)
            return ops.ok_result(**_list(destination, count, task_id))
        if name_of_action == "preview":
            return ops.ok_result(
                **_preview(
                    archive,
                    destination,
                    max_bytes=max_bytes,
                    verify=bool(verify),
                    overwrite=overwrite is True,
                    task_id=task_id,
                )
            )
        if name_of_action == "restore":
            result = _restore(
                archive,
                destination,
                max_bytes=max_bytes,
                confirm=confirm,
                overwrite=overwrite,
                task_id=task_id,
            )
            if isinstance(result, str):
                return result
            return ops.ok_result(**result)
        raise ops.OpsError("backup_action_invalid", action=str(action), tool="backup_control")
    except ops.OpsError as exc:
        return ops.error_from(exc)
    except Exception as exc:  # noqa: BLE001 - a tool call must always return its JSON envelope
        return ops.error_result("internal_error", detail=f"{type(exc).__name__}: {exc}")


def _handle_backup_control(args: dict[str, Any], **kwargs: Any) -> str:
    return backup_control_tool(
        args.get("action", ""),
        source=args.get("source", ""),
        destination=args.get("destination", ""),
        archive=args.get("archive", ""),
        name=args.get("name", ""),
        format=args.get("format", "tar.gz"),
        max_size_mb=args.get("max_size_mb", DEFAULT_MAX_MB),
        verify=args.get("verify", False),
        limit=args.get("limit", 50),
        confirm=args.get("confirm", False),
        overwrite=args.get("overwrite", False),
        task_id=kwargs.get("task_id") or "default",
    )


registry.register(
    name="backup_control",
    toolset="prism_system",
    schema=_SCHEMA,
    handler=_handle_backup_control,
    description=(
        "Verified folder backups: create zip/tar.gz with a SHA-256 manifest, list, preview a "
        "restore without writing, and restore only into an empty folder with confirmation."
    ),
    emoji="💾",
)
