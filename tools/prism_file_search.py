"""Prism file search: regex content search and file-name search.

The tool is deliberately keyless and read-only.  It walks the filesystem with
the standard library, skips ``.git`` and binary files, and returns absolute
paths so a result can be fed straight back into ``read_workspace_file``.

Three content output modes mirror the familiar grep shapes:

* ``content``    — matching lines with optional before/after context;
* ``files_only`` — one entry per file that has at least one match;
* ``count``      — number of matching lines per file.

``path`` may name a folder or a single file.  A file path searches exactly that
file and every result still carries its absolute path; a path that is neither a
file nor a folder is ``not_a_file_or_directory``.

Errors are ``{"error": <русский текст>, "code": <machine code>}``.  A broken
regex, a missing path, an unreadable folder and a path outside the Prism
workspace each have their own code; a search that hits its result limit says so
with ``truncated``/``has_more`` instead of pretending the list is complete.
"""

from __future__ import annotations

import fnmatch
import json
import os
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator

from tools.prism_workspace import (
    PrismWorkspaceScopeError,
    resolve_workspace_path,
    workspace_scope_root,
)
from tools.registry import registry

DEFAULT_LIMIT = 50
MAX_LIMIT = 500
MAX_OFFSET = 100_000
MAX_PATTERN_CHARS = 2_000
MAX_GLOB_CHARS = 500
MAX_CONTEXT_LINES = 20
MAX_FILE_BYTES = 4 * 1024 * 1024
MAX_FILES_SCANNED = 50_000
_BINARY_SNIFF_BYTES = 8_192

# Extensions whose content is never text even when a particular sample happens
# to contain no NUL byte (small PNGs, empty archives, one-page PDFs).
_BINARY_EXTENSIONS = frozenset({
    ".7z",
    ".a",
    ".avi",
    ".bin",
    ".bmp",
    ".bz2",
    ".class",
    ".dmg",
    ".doc",
    ".docx",
    ".eot",
    ".epub",
    ".exe",
    ".flac",
    ".gif",
    ".gz",
    ".heic",
    ".ico",
    ".iso",
    ".jar",
    ".jpeg",
    ".jpg",
    ".m4a",
    ".m4v",
    ".mkv",
    ".mov",
    ".mp3",
    ".mp4",
    ".mpeg",
    ".mpg",
    ".odp",
    ".ods",
    ".odt",
    ".ogg",
    ".otf",
    ".pdf",
    ".png",
    ".ppt",
    ".pptx",
    ".psd",
    ".pyc",
    ".rar",
    ".so",
    ".sqlite",
    ".sqlite3",
    ".tar",
    ".tiff",
    ".ttf",
    ".wav",
    ".webm",
    ".webp",
    ".woff",
    ".woff2",
    ".xls",
    ".xlsx",
    ".xz",
    ".zip",
})

MESSAGES: dict[str, str] = {
    "pattern_required": "Укажите шаблон поиска",
    "pattern_too_long": "Шаблон длиннее {limit} символов",
    "regex_invalid": "Некорректное регулярное выражение: {detail}",
    "target_invalid": "Неизвестная цель поиска «{target}»; допустимо content или files",
    "output_mode_invalid": "Неизвестный режим вывода «{output_mode}»; допустимо content, files_only или count",
    "path_not_found": "Путь не существует: {path}",
    "path_not_directory": "Ожидалась папка, а не файл: {path}",
    "not_a_file_or_directory": "Путь не является файлом или папкой: {path}",
    "path_outside_workspace": "Путь вне разрешённой области: {path}",
    "workspace_unavailable": "Рабочая папка Prism не выбрана; поиск недоступен",
    "permission_denied": "Нет доступа к пути: {path}",
    "limit_invalid": "Лимит должен быть целым числом от 1 до {maximum}",
    "offset_invalid": "Смещение должно быть целым числом от 0 до {maximum}",
    "context_invalid": "Контекст должен быть целым числом от 0 до {maximum}",
    "glob_too_long": "Маска файлов длиннее {limit} символов",
    "search_failed": "Не удалось выполнить поиск: {detail}",
    "read_failed": "Не удалось прочитать файл: {path}",
}


def _error_text(code: str, **params: Any) -> str:
    template = MESSAGES.get(code, MESSAGES["search_failed"])
    try:
        return template.format(**params)
    except (KeyError, IndexError, ValueError):
        return template


def _json_error(code: str, **params: Any) -> str:
    """One error shape for every outcome: Russian text plus a stable code."""
    payload: dict[str, Any] = {
        "ok": False,
        "error": _error_text(code, **params),
        "code": code,
    }
    for key, value in params.items():
        payload.setdefault(key, value)
    return json.dumps(payload, ensure_ascii=False)


# ── input normalization ─────────────────────────────────────────────────────


def _as_bool(value: Any, default: bool) -> bool:
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in {"1", "true", "yes", "on", "да"}:
        return True
    if text in {"0", "false", "no", "off", "нет"}:
        return False
    return default


def _as_int(value: Any, default: int) -> int:
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        raise ValueError
    return int(value)


def _normalize_target(value: Any) -> str:
    target = str(value or "content").strip().lower()
    aliases = {"grep": "content", "find": "files", "name": "files", "filename": "files"}
    return aliases.get(target, target)


def _normalize_output_mode(value: Any) -> str:
    mode = str(value or "content").strip().lower()
    aliases = {
        "files": "files_only",
        "paths": "files_only",
        "matches": "content",
        "lines": "content",
    }
    return aliases.get(mode, mode)


def _expand_braces(pattern: str) -> list[str]:
    """Expand ``*.{py,js}`` into concrete globs (one level of nesting is enough)."""
    match = re.search(r"\{([^{}]*)\}", pattern)
    if not match:
        return [pattern]
    expanded: list[str] = []
    for choice in match.group(1).split(","):
        expanded.extend(
            _expand_braces(
                pattern[: match.start()] + choice.strip() + pattern[match.end() :]
            )
        )
    return expanded


def _split_globs(value: str) -> list[str]:
    """Split on commas that are not inside ``{...}`` (``*.{py,js},*.md``)."""
    parts: list[str] = []
    current: list[str] = []
    depth = 0
    for character in str(value or ""):
        if character == "{":
            depth += 1
        elif character == "}":
            depth = max(0, depth - 1)
        elif character == "," and depth == 0:
            parts.append("".join(current))
            current = []
            continue
        current.append(character)
    parts.append("".join(current))
    return [part.strip() for part in parts if part.strip()]


def _glob_matches(name: str, relative: str, glob: str) -> bool:
    """Match a basename or a relative path against one or more globs."""
    for raw in _split_globs(glob):
        for pattern in _expand_braces(raw):
            subject = relative if "/" in pattern else name
            if fnmatch.fnmatchcase(subject, pattern):
                return True
    return False


def _home_directory() -> Path:
    try:
        return Path.home()
    except (RuntimeError, OSError):
        return Path("/")


def _local_candidate(raw: str) -> Path:
    """Absolute paths as given; relative paths anchor at the home folder."""
    path = Path(str(raw or "").strip()).expanduser()
    return path if path.is_absolute() else _home_directory() / path


def _resolve_root(path: str | None, task_id: str) -> Path:
    """Resolve the search root and confine it to the Prism workspace, if any."""
    raw = str(path or "").strip()
    root = workspace_scope_root(task_id)
    if not raw:
        # Prism's default scope is the whole disk; scanning "/" is never what a
        # bare "search my files" means, so the default is the home folder there.
        candidate = _home_directory() if root is None or root == Path("/") else root
    else:
        candidate = _local_candidate(raw)
    if root is None:
        return candidate.resolve(strict=False)
    return resolve_workspace_path(candidate, task_id)


def _is_binary(path: Path) -> bool:
    if path.suffix.lower() in _BINARY_EXTENSIONS:
        return True
    try:
        with path.open("rb") as handle:
            chunk = handle.read(_BINARY_SNIFF_BYTES)
    except OSError:
        return False
    return b"\x00" in chunk


def _iter_files(
    root: Path,
    *,
    file_glob: str | None,
    errors: list[str],
) -> Iterator[Path]:
    """Yield regular, non-symlink files under *root*; ``.git`` is always skipped."""
    if root.is_file():
        if file_glob and not _glob_matches(root.name, root.name, file_glob):
            return
        yield root
        return
    for dirpath, dirnames, filenames in os.walk(
        root, topdown=True, followlinks=False, onerror=errors.append
    ):
        current = Path(dirpath)
        # Sorted traversal keeps pagination and limit output deterministic.
        dirnames[:] = sorted(
            name
            for name in dirnames
            if name != ".git" and not (current / name).is_symlink()
        )
        for name in sorted(filenames):
            if name == ".git":
                continue
            path = current / name
            try:
                if path.is_symlink() or not path.is_file():
                    continue
            except OSError:
                continue
            if file_glob and not _glob_matches(
                name, str(path.relative_to(root)), file_glob
            ):
                continue
            yield path


# ── searching ───────────────────────────────────────────────────────────────


def _read_text(path: Path) -> str | None:
    """Read a text file capped at ``MAX_FILE_BYTES``; None for binary/oversized."""
    try:
        if path.stat().st_size > MAX_FILE_BYTES:
            return None
        data = path.read_bytes()
    except OSError:
        return None
    if b"\x00" in data[:_BINARY_SNIFF_BYTES]:
        return None
    if len(data) > MAX_FILE_BYTES:
        return None
    return data.decode("utf-8", errors="replace")


def _search_content(
    root: Path,
    regex: re.Pattern[str],
    *,
    output_mode: str,
    file_glob: str | None,
    limit: int,
    offset: int,
    before: int,
    after: int,
) -> dict[str, Any]:
    matches: list[dict[str, Any]] = []
    files: list[dict[str, Any]] = []
    counts: list[dict[str, Any]] = []
    total_matches = 0
    files_scanned = 0
    visited = 0
    binary_skipped = 0
    large_skipped = 0
    unreadable = 0
    walk_errors: list[str] = []
    # One row past the page tells us whether `next_offset` is real.
    collect_limit = offset + limit + 1
    cap_hit = False

    for path in _iter_files(root, file_glob=file_glob, errors=walk_errors):
        visited += 1
        if visited > MAX_FILES_SCANNED:
            cap_hit = True
            break
        if _is_binary(path):
            binary_skipped += 1
            continue
        text = _read_text(path)
        if text is None:
            # Distinguish an oversized text file from an unreadable one for the
            # model's retry decision; the file itself stays untouched.
            try:
                if path.stat().st_size > MAX_FILE_BYTES:
                    large_skipped += 1
                else:
                    unreadable += 1
            except OSError:
                unreadable += 1
            continue
        files_scanned += 1
        display = str(path.resolve(strict=False))
        file_count = 0
        lines = text.splitlines()
        for index, line in enumerate(lines):
            match = regex.search(line)
            if match is None:
                continue
            file_count += 1
            total_matches += 1
            if output_mode == "files_only":
                break
            if output_mode == "count":
                continue
            if total_matches <= offset:
                continue
            if len(matches) >= collect_limit:
                break
            entry: dict[str, Any] = {
                "path": display,
                "line": index + 1,
                "column": match.start() + 1,
                "text": line,
            }
            if before or after:
                start = max(0, index - before)
                end = min(len(lines), index + after + 1)
                entry["before"] = [
                    {"line": number + 1, "text": lines[number]}
                    for number in range(start, index)
                ]
                entry["after"] = [
                    {"line": number + 1, "text": lines[number]}
                    for number in range(index + 1, end)
                ]
            matches.append(entry)
        if output_mode == "files_only" and file_count:
            files.append({"path": display, "size": _size_of(path)})
        elif output_mode == "count" and file_count:
            counts.append({"path": display, "count": file_count})
        if output_mode == "files_only" and len(files) >= collect_limit:
            break
        if output_mode == "count" and len(counts) >= collect_limit:
            break
        if output_mode == "content" and len(matches) >= collect_limit:
            break

    if output_mode == "count":
        has_more = len(counts) > offset + limit
        selected = counts[offset : offset + limit]
        payload: dict[str, Any] = {
            "counts": selected,
            "count": len(selected),
            "total_matches": total_matches,
            "total_matches_partial": bool(has_more or cap_hit),
        }
    elif output_mode == "files_only":
        has_more = len(files) > offset + limit
        selected = files[offset : offset + limit]
        payload = {"files": selected, "count": len(selected)}
    else:
        has_more = len(matches) > limit
        selected = matches[:limit]
        payload = {"matches": selected, "count": len(selected)}
    if has_more:
        payload["next_offset"] = offset + len(selected)
    payload.update({
        "ok": True,
        "target": "content",
        "output_mode": output_mode,
        "root": str(root.resolve(strict=False)),
        "limit": limit,
        "offset": offset,
        "files_scanned": files_scanned,
        "skipped": {
            "binary": binary_skipped,
            "large": large_skipped,
            "unreadable": unreadable,
        },
        "truncated": bool(has_more or cap_hit),
        "has_more": bool(has_more),
    })
    if walk_errors:
        payload["skipped"]["unreadable_directories"] = len(walk_errors)
    return payload


def _size_of(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def _search_names(
    root: Path,
    pattern: str,
    *,
    file_glob: str | None,
    limit: int,
    offset: int,
    case_sensitive: bool,
) -> dict[str, Any]:
    """Find files whose basename matches a glob or contains a plain substring."""
    has_glob = any(character in pattern for character in "*?[")
    needle = pattern if case_sensitive else pattern.casefold()
    files: list[dict[str, Any]] = []
    seen = 0
    scanned = 0
    errors: list[str] = []
    for path in _iter_files(root, file_glob=file_glob, errors=errors):
        if scanned >= MAX_FILES_SCANNED:
            break
        scanned += 1
        name = path.name if case_sensitive else path.name.casefold()
        relative = str(path.relative_to(root))
        if has_glob:
            matched = _glob_matches(
                name,
                relative if case_sensitive else relative.casefold(),
                pattern if case_sensitive else pattern.casefold(),
            )
        else:
            matched = needle in name
        if not matched:
            continue
        seen += 1
        if seen <= offset:
            continue
        if len(files) >= limit:
            break
        files.append({
            "path": str(path.resolve(strict=False)),
            "size": _size_of(path),
            "modified": _modified_of(path),
        })
    has_more = bool(seen > offset + limit)
    payload: dict[str, Any] = {
        "ok": True,
        "target": "files",
        "pattern": pattern,
        "root": str(root.resolve(strict=False)),
        "files": files,
        "count": len(files),
        "limit": limit,
        "offset": offset,
        "files_scanned": scanned,
        "truncated": bool(has_more or scanned >= MAX_FILES_SCANNED),
        "has_more": has_more,
    }
    if has_more:
        payload["next_offset"] = offset + len(files)
    if errors:
        payload["skipped"] = {"unreadable_directories": len(errors)}
    return payload


def _modified_of(path: Path) -> str:
    try:
        return datetime.fromtimestamp(path.stat().st_mtime).isoformat(
            timespec="seconds"
        )
    except (OSError, ValueError):
        return ""


# ── public tool ─────────────────────────────────────────────────────────────


def search_files_tool(
    pattern: str,
    target: str = "content",
    path: str | None = None,
    file_glob: str | None = None,
    limit: int = DEFAULT_LIMIT,
    offset: int = 0,
    output_mode: str = "content",
    context: int = 0,
    context_before: int | None = None,
    context_after: int | None = None,
    case_sensitive: bool = True,
    task_id: str = "default",
) -> str:
    """Search file contents or file names and return a JSON result string."""
    started = time.monotonic()
    pattern = str(pattern or "")
    if not pattern:
        return _json_error("pattern_required")
    if len(pattern) > MAX_PATTERN_CHARS:
        return _json_error("pattern_too_long", limit=MAX_PATTERN_CHARS)
    if file_glob and len(str(file_glob)) > MAX_GLOB_CHARS:
        return _json_error("glob_too_long", limit=MAX_GLOB_CHARS)
    target = _normalize_target(target)
    if target not in {"content", "files"}:
        return _json_error("target_invalid", target=target)
    output_mode = _normalize_output_mode(output_mode)
    if output_mode not in {"content", "files_only", "count"}:
        return _json_error("output_mode_invalid", output_mode=output_mode)
    try:
        limit = _as_int(limit, DEFAULT_LIMIT)
    except (TypeError, ValueError):
        return _json_error("limit_invalid", maximum=MAX_LIMIT)
    try:
        offset = _as_int(offset, 0)
    except (TypeError, ValueError):
        return _json_error("offset_invalid", maximum=MAX_OFFSET)
    try:
        context = _as_int(context, 0)
        before = (
            _as_int(context_before, context) if context_before is not None else context
        )
        after = (
            _as_int(context_after, context) if context_after is not None else context
        )
    except (TypeError, ValueError):
        return _json_error("context_invalid", maximum=MAX_CONTEXT_LINES)
    if not 1 <= limit <= MAX_LIMIT:
        return _json_error("limit_invalid", maximum=MAX_LIMIT)
    if not 0 <= offset <= MAX_OFFSET:
        return _json_error("offset_invalid", maximum=MAX_OFFSET)
    if not (
        0 <= context <= MAX_CONTEXT_LINES
        and 0 <= before <= MAX_CONTEXT_LINES
        and 0 <= after <= MAX_CONTEXT_LINES
    ):
        return _json_error("context_invalid", maximum=MAX_CONTEXT_LINES)

    if target == "content":
        flags = 0 if _as_bool(case_sensitive, True) else re.IGNORECASE
        try:
            regex = re.compile(pattern, flags)
        except re.error as exc:
            return _json_error("regex_invalid", detail=str(exc))

    try:
        root = _resolve_root(path, task_id)
    except PrismWorkspaceScopeError as exc:
        return _json_error(
            getattr(exc, "code", "") or "workspace_unavailable", path=str(path or "")
        )
    except (OSError, RuntimeError) as exc:
        return _json_error("search_failed", detail=str(exc))

    try:
        if not root.exists():
            return _json_error("path_not_found", path=str(root))
        # A file is a first-class search root: content search reads exactly that
        # file, name search tests its basename.  Anything else (FIFO, socket,
        # device, dangling entry) gets its own code instead of a misleading
        # permission error.
        root_is_file = root.is_file()
        root_is_dir = root.is_dir()
        if not root_is_file and not root_is_dir:
            return _json_error("not_a_file_or_directory", path=str(root))
        if root_is_dir:
            # os.walk silently reports nothing when the root itself is
            # unreadable; probe it once so an empty permission error is not
            # mistaken for a successful zero-result search.
            try:
                with os.scandir(root):
                    pass
            except PermissionError:
                return _json_error("permission_denied", path=str(root))
        # Execute permission is only meaningful for a directory (it is what lets
        # us enter it); requiring X_OK on a regular file rejected every plain
        # text file as "permission denied".
        required = os.R_OK | os.X_OK if root_is_dir else os.R_OK
        if not os.access(root, required):
            return _json_error("permission_denied", path=str(root))
        if target == "content":
            payload = _search_content(
                root,
                regex,
                output_mode=output_mode,
                file_glob=file_glob,
                limit=limit,
                offset=offset,
                before=before,
                after=after,
            )
        else:
            payload = _search_names(
                root,
                pattern,
                file_glob=file_glob,
                limit=limit,
                offset=offset,
                case_sensitive=_as_bool(case_sensitive, True),
            )
    except PermissionError:
        return _json_error("permission_denied", path=str(root))
    except OSError as exc:
        return _json_error("search_failed", detail=str(exc))
    payload["elapsed_ms"] = round((time.monotonic() - started) * 1000, 1)
    return json.dumps(payload, ensure_ascii=False)


_SCHEMA = {
    "name": "search_files",
    "description": (
        "Search text file contents with a regular expression (regex) or find files by name. "
        "Read-only: nothing is created or modified. Content search is grep-like, "
        "line-oriented, skips binary files and the .git directory, and supports "
        "output_mode=content (matching lines with optional context), files_only, or count. File search "
        "accepts a glob (*.py, report-*.{md,txt}) or a plain substring of the name. "
        "Every returned path is absolute. limit caps returned rows; offset pages "
        "through them; truncated/has_more say whether more remain. Errors carry a "
        "Russian message and a stable code."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "pattern": {
                "type": "string",
                "description": "Regular expression for content search, or a glob/substring for file search.",
            },
            "target": {
                "type": "string",
                "enum": ["content", "files"],
                "default": "content",
                "description": "content searches inside files; files searches names.",
            },
            "path": {
                "type": "string",
                "description": "File or folder to search. A file is searched directly (content inside it; its own name for target=files). Relative paths start at the home folder; default is the workspace root (home when the scope is the whole disk).",
            },
            "file_glob": {
                "type": "string",
                "description": "Only search files matching this glob (e.g. *.py, *.md,*.txt).",
            },
            "limit": {
                "type": "integer",
                "minimum": 1,
                "maximum": MAX_LIMIT,
                "default": DEFAULT_LIMIT,
                "description": "Maximum rows to return.",
            },
            "offset": {
                "type": "integer",
                "minimum": 0,
                "default": 0,
                "description": "Rows to skip; pass next_offset from a truncated result.",
            },
            "output_mode": {
                "type": "string",
                "enum": ["content", "files_only", "count"],
                "default": "content",
                "description": "content shows lines; files_only lists files; count counts matching lines per file.",
            },
            "context": {
                "type": "integer",
                "minimum": 0,
                "maximum": MAX_CONTEXT_LINES,
                "default": 0,
                "description": "Lines of context before and after each match.",
            },
            "context_before": {
                "type": "integer",
                "minimum": 0,
                "maximum": MAX_CONTEXT_LINES,
                "description": "Override context for lines before a match.",
            },
            "context_after": {
                "type": "integer",
                "minimum": 0,
                "maximum": MAX_CONTEXT_LINES,
                "description": "Override context for lines after a match.",
            },
            "case_sensitive": {
                "type": "boolean",
                "default": True,
                "description": "Match case exactly; false ignores case.",
            },
        },
        "required": ["pattern"],
        "additionalProperties": False,
    },
}


def _handle_search_files(args: dict[str, Any], **kwargs: Any) -> str:
    return search_files_tool(
        pattern=args.get("pattern", ""),
        target=args.get("target", "content"),
        path=args.get("path"),
        file_glob=args.get("file_glob"),
        limit=args.get("limit", DEFAULT_LIMIT),
        offset=args.get("offset", 0),
        output_mode=args.get("output_mode", "content"),
        context=args.get("context", 0),
        context_before=args.get("context_before"),
        context_after=args.get("context_after"),
        case_sensitive=args.get("case_sensitive", True),
        task_id=str(kwargs.get("task_id") or "default"),
    )


# The generic Hermes ``file`` toolset already registers a ``search_files``.
# Prism's copy is the one its modes expose (``prism_file_read``), and it is a
# superset of the generic contract, so the override is intentional and explicit.
registry.register(
    name="search_files",
    toolset="prism_file_read",
    schema=_SCHEMA,
    handler=_handle_search_files,
    emoji="🔎",
    max_result_size_chars=100_000,
    override=True,
)


__all__ = [
    "MESSAGES",
    "search_files_tool",
    "_SCHEMA",
]
