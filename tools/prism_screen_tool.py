"""Prism screen capture through the macOS ``screencapture`` helper.

The tool captures the whole screen (optionally one display) or a single window
by CGWindowID, writes PNG/JPEG into the Prism workspace, and returns the
absolute path plus the real pixel dimensions read back from the file.

Two boundaries are deliberate:

* **No capture without confirmation.**  A screenshot writes a file and may
  expose everything currently on screen, so the Prism approval card is shown
  before ``screencapture`` starts.  A denied, timed-out or undeliverable
  confirmation returns a Russian error and leaves no file behind.
* **Fail closed on macOS privacy.**  When Screen Recording permission is
  missing, ``screencapture`` silently writes the desktop wallpaper instead of
  the screen.  ``CGPreflightScreenCaptureAccess`` is checked first; on a refusal
  the tool raises the real system prompt (``CGRequestScreenCaptureAccess``),
  opens the Screen Recording pane of System Settings, and returns
  ``screen_permission_denied`` telling the user to restart the app.  No
  misleading image is ever handed back.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import json
import os
import secrets
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from tools.prism_workspace import (
    PrismWorkspaceScopeError,
    resolve_workspace_path,
    workspace_scope_root,
)
from tools.registry import registry

SCREENCAPTURE_BIN = "/usr/sbin/screencapture"
SCREEN_SETTINGS_URL = (
    "x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture"
)
DEFAULT_TIMEOUT = 120.0
MAX_DISPLAY = 32
_FORMATS = {"png": ("png", ".png"), "jpeg": ("jpg", ".jpg"), "jpg": ("jpg", ".jpg")}
_SOF_MARKERS = frozenset({
    0xC0,
    0xC1,
    0xC2,
    0xC3,
    0xC5,
    0xC6,
    0xC7,
    0xC9,
    0xCA,
    0xCB,
    0xCD,
    0xCE,
    0xCF,
})

MESSAGES: dict[str, str] = {
    "mode_invalid": "Неизвестный режим снимка «{mode}»; допустимо screen или window",
    "format_invalid": "Неизвестный формат «{format}»; допустимо png или jpeg",
    "display_invalid": "Номер экрана должен быть целым числом от 1 до {maximum}",
    "window_id_invalid": "Идентификатор окна должен быть положительным целым числом",
    "path_outside_workspace": "Путь вне разрешённой области: {path}",
    "workspace_unavailable": "Рабочая папка Prism не выбрана; снимок недоступен",
    "parent_missing": "Родительская папка не существует: {path}",
    "output_exists": "Файл уже существует: {path}. Передайте overwrite=true, чтобы заменить его",
    "format_mismatch": "Расширение файла не совпадает с форматом {format}: {path}",
    "path_invalid": "Не удалось разобрать путь: {path}",
    "platform_unsupported": "Снимок экрана через screencapture доступен только в macOS",
    "screencapture_unavailable": (
        "Системная утилита screencapture не найдена; снимок экрана недоступен"
    ),
    "screen_permission_denied": (
        "Нет разрешения на запись экрана. Системный запрос показан, а раздел "
        "«Системные настройки» → «Конфиденциальность и безопасность» → «Запись экрана» "
        "открыт: включите Prism (или терминал, из которого он запущен) и перезапустите "
        "приложение, затем повторите снимок. Снимок не сделан."
    ),
    "screen_permission_denied_manual": (
        "Нет разрешения на запись экрана. Откройте «Системные настройки» → "
        "«Конфиденциальность и безопасность» → «Запись экрана», включите Prism "
        "(или терминал, из которого он запущен) и перезапустите приложение. "
        "Снимок не сделан."
    ),
    "approval_denied": "Пользователь запретил снимок экрана; файл не создан",
    "approval_timeout": "Пользователь не ответил вовремя; снимок отменён, файл не создан",
    "approval_not_delivered": "Подтверждение не доставлено; снимок не сделан",
    "approval_wrong_surface": "Снимок экрана доступен только в сеансе Prism",
    "approval_unavailable": "Снимок заблокирован: инфраструктура подтверждений Prism недоступна",
    "capture_failed": "Не удалось сделать снимок: {detail}",
    "capture_timeout": "Снимок не завершён за {timeout} секунд",
    "capture_cancelled": "Снимок отменён: окно не выбрано",
    "capture_empty": "Снимок не создан: система вернула пустой файл",
    "capture_corrupt": "Снимок создан, но не читается как изображение {format}",
    "write_failed": "Не удалось сохранить снимок: {path}",
}


def _error_text(code: str, **params: Any) -> str:
    template = MESSAGES.get(code, MESSAGES["capture_failed"])
    try:
        return template.format(**params)
    except (KeyError, IndexError, ValueError):
        return template


def _json_error(code: str, *, message_code: str | None = None, **params: Any) -> str:
    payload: dict[str, Any] = {
        "ok": False,
        "error": _error_text(message_code or code, **params),
        "code": code,
    }
    for key, value in params.items():
        payload.setdefault(key, value)
    return json.dumps(payload, ensure_ascii=False)


# ── permissions ─────────────────────────────────────────────────────────────


def _core_graphics() -> Any:
    """Load CoreGraphics; raises when the framework or symbol is missing."""
    path = ctypes.util.find_library("CoreGraphics") or (
        "/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics"
    )
    return ctypes.CDLL(path)


def screen_recording_allowed() -> bool | None:
    """``True``/``False`` from macOS TCC, ``None`` when the probe is unavailable.

    ``None`` is not permission: the capture proceeds and its own failure decides,
    so a future macOS build without the symbol still gets a usable error.
    """
    if sys.platform != "darwin":
        return None
    try:
        probe = _core_graphics().CGPreflightScreenCaptureAccess
        probe.restype = ctypes.c_bool
        probe.argtypes = []
        return bool(probe())
    except Exception:
        return None


def request_screen_recording_access() -> bool | None:
    """Raise macOS' own Screen Recording prompt; ``None`` when unavailable.

    ``CGRequestScreenCaptureAccess`` adds this process to the Screen Recording
    list and shows the system dialog on the first call.  It returns ``True`` only
    when access is already granted, so a first denial still needs the Settings
    pane and an app restart before ``screencapture`` sees the screen.
    """
    if sys.platform != "darwin":
        return None
    try:
        request = _core_graphics().CGRequestScreenCaptureAccess
        request.restype = ctypes.c_bool
        request.argtypes = []
        return bool(request())
    except Exception:
        return None


def open_screen_recording_settings() -> bool:
    """Open System Settings → Privacy & Security → Screen Recording."""
    if sys.platform != "darwin":
        return False
    try:
        completed = subprocess.run(
            ["open", SCREEN_SETTINGS_URL],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
            stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return completed.returncode == 0


def _screen_permission_error() -> str:
    """Prompt, point at Settings, and explain the restart requirement."""
    # The denial answer must always reach the model: a broken CoreGraphics
    # bridge or a missing `open` binary degrades the extra fields, never the
    # error itself.
    try:
        requested = request_screen_recording_access()
    except Exception:
        requested = None
    try:
        settings_opened = open_screen_recording_settings()
    except Exception:
        settings_opened = False
    return _json_error(
        "screen_permission_denied",
        permission_requested=requested is not None,
        permission_granted=bool(requested),
        settings_opened=settings_opened,
        restart_required=True,
    )


# ── image dimensions ────────────────────────────────────────────────────────


def png_dimensions(data: bytes) -> tuple[int, int] | None:
    """Width/height from a PNG IHDR chunk."""
    if len(data) < 24 or data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
        return None
    width = int.from_bytes(data[16:20], "big")
    height = int.from_bytes(data[20:24], "big")
    return (width, height) if width and height else None


def jpeg_dimensions(data: bytes) -> tuple[int, int] | None:
    """Width/height from the first JPEG start-of-frame marker."""
    if len(data) < 4 or data[:2] != b"\xff\xd8":
        return None
    index = 2
    while index + 3 < len(data):
        if data[index] != 0xFF:
            index += 1
            continue
        marker = data[index + 1]
        if marker == 0xFF:
            index += 1
            continue
        if marker in (0xD8, 0xD9) or 0xD0 <= marker <= 0xD7:
            index += 2
            continue
        length = int.from_bytes(data[index + 2 : index + 4], "big")
        if length < 2:
            return None
        if marker in _SOF_MARKERS and index + 9 <= len(data):
            height = int.from_bytes(data[index + 5 : index + 7], "big")
            width = int.from_bytes(data[index + 7 : index + 9], "big")
            return (width, height) if width and height else None
        index += 2 + length
    return None


def image_dimensions(path: Path, image_format: str) -> tuple[int, int] | None:
    """Read dimensions with the stdlib parsers, then fall back to ``sips``."""
    try:
        data = path.read_bytes()
    except OSError:
        return None
    size = png_dimensions(data) if image_format == "png" else jpeg_dimensions(data)
    if size:
        return size
    sips = shutil.which("sips")
    if not sips:
        return None
    try:
        completed = subprocess.run(
            [sips, "-g", "pixelWidth", "-g", "pixelHeight", str(path)],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    width = height = None
    for line in (completed.stdout or "").splitlines():
        key, _, value = line.partition(":")
        if key.strip() == "pixelWidth":
            width = int(value.strip()) if value.strip().isdigit() else None
        elif key.strip() == "pixelHeight":
            height = int(value.strip()) if value.strip().isdigit() else None
    return (width, height) if width and height else None


# ── paths ───────────────────────────────────────────────────────────────────


def _home_directory() -> Path:
    try:
        return Path.home()
    except (RuntimeError, OSError):
        return Path("/")


def _local_candidate(raw: str) -> Path:
    path = Path(str(raw).strip()).expanduser()
    return path if path.is_absolute() else _home_directory() / path


def _default_directory(task_id: str) -> Path:
    """Workspace root when it is a real writable folder, else Desktop/Downloads."""
    root = workspace_scope_root(task_id)
    if root is not None and root != Path("/"):
        try:
            if root.is_dir() and os.access(root, os.W_OK):
                return root
        except OSError:
            pass
    for name in ("Desktop", "Downloads"):
        candidate = _home_directory() / name
        if candidate.is_dir() and os.access(candidate, os.W_OK):
            return candidate
    return _home_directory()


def _default_name(image_format: str) -> str:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    return f"screenshot-{stamp}-{secrets.token_hex(3)}.{_FORMATS[image_format][1].lstrip('.')}"


def _resolve_target(
    raw_path: str | None,
    *,
    image_format: str,
    task_id: str,
    filename: str,
) -> Path:
    """Resolve the destination and confine it to the Prism workspace."""
    if raw_path:
        candidate = _local_candidate(raw_path)
        looks_like_directory = str(raw_path).endswith(("/", os.sep))
        try:
            looks_like_directory = looks_like_directory or candidate.is_dir()
        except OSError:
            pass
        if looks_like_directory:
            candidate = candidate / filename
        if not candidate.suffix:
            candidate = candidate.with_suffix(_FORMATS[image_format][1])
        root = workspace_scope_root(task_id)
        if root is not None:
            candidate = resolve_workspace_path(candidate, task_id)
        else:
            candidate = candidate.resolve(strict=False)
            home = _home_directory().resolve(strict=False)
            if not candidate.is_relative_to(home):
                raise PrismWorkspaceScopeError(
                    f"Путь вне разрешённой области: {candidate}",
                    "path_outside_workspace",
                )
    else:
        candidate = _default_directory(task_id) / filename
        root = workspace_scope_root(task_id)
        if root is not None:
            candidate = resolve_workspace_path(candidate, task_id)
        else:
            candidate = candidate.resolve(strict=False)
    return candidate


# ── approval ────────────────────────────────────────────────────────────────


def _request_approval(arguments: dict[str, Any], description: str) -> str | None:
    """Show the one-time Prism card; return its refusal text or None."""
    try:
        from tools.prism_action_approval import request_prism_action_approval
    except Exception:
        return "approval_unavailable"
    try:
        return request_prism_action_approval(
            "screenshot_capture", arguments, description=description
        )
    except Exception:
        return "approval_unavailable"


def _approval_error(blocked: str) -> str:
    text = str(blocked or "")
    lowered = text.lower()
    if "запретил" in text or "denied" in lowered:
        return _json_error("approval_denied")
    if "не ответил" in text or "timed out" in lowered:
        return _json_error("approval_timeout")
    if "не доставлено" in text:
        return _json_error("approval_not_delivered")
    if "active prism session" in lowered:
        return _json_error("approval_wrong_surface")
    return _json_error("approval_unavailable")


# ── capture ─────────────────────────────────────────────────────────────────


def _capture_binary() -> str | None:
    if sys.platform != "darwin":
        return None
    if os.path.isfile(SCREENCAPTURE_BIN) and os.access(SCREENCAPTURE_BIN, os.X_OK):
        return SCREENCAPTURE_BIN
    return shutil.which("screencapture")


def _looks_like_permission_failure(stderr: str) -> bool:
    lowered = (stderr or "").lower()
    return any(
        marker in lowered
        for marker in (
            "not authorized",
            "not permitted",
            "permission",
            "screen recording",
            "could not create image",
            "cannot capture",
        )
    )


def _run_capture(arguments: list[str], timeout: float) -> subprocess.CompletedProcess:
    return subprocess.run(
        arguments,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
        stdin=subprocess.DEVNULL,
    )


def _capture_arguments(
    binary: str,
    *,
    mode: str,
    image_format: str,
    window_id: int | None,
    display: int | None,
    shadow: bool,
    temporary: Path,
) -> list[str]:
    args = [binary, "-x", "-t", _FORMATS[image_format][0]]
    if mode == "window":
        if window_id is not None:
            args.append(f"-l{window_id}")
            if not shadow:
                args.append("-o")
        else:
            # Interactive window selection: the user clicks the window; Escape
            # cancels and leaves no file.
            args.append("-w")
    elif display is not None:
        args.append(f"-D{display}")
    args.append(str(temporary))
    return args


def screenshot_capture_tool(
    mode: str = "screen",
    path: str | None = None,
    format: str = "png",  # noqa: A002 - model-facing parameter name
    window_id: int | str | None = None,
    display: int | str | None = None,
    overwrite: bool = False,
    shadow: bool = True,
    timeout: float = DEFAULT_TIMEOUT,
    task_id: str = "default",
) -> str:
    """Take one screenshot and return its absolute path, size and dimensions."""
    started = time.monotonic()
    mode = str(mode or "screen").strip().lower()
    if mode not in {"screen", "window"}:
        return _json_error("mode_invalid", mode=mode)
    image_format = str(format or "png").strip().lower()
    if image_format == "jpg":
        image_format = "jpeg"
    if image_format not in {"png", "jpeg"}:
        return _json_error("format_invalid", format=format)

    normalized_window: int | None = None
    if window_id not in (None, ""):
        try:
            normalized_window = int(str(window_id).strip())
        except (TypeError, ValueError):
            return _json_error("window_id_invalid", window_id=window_id)
        if normalized_window <= 0:
            return _json_error("window_id_invalid", window_id=window_id)
    normalized_display: int | None = None
    if display not in (None, ""):
        try:
            normalized_display = int(str(display).strip())
        except (TypeError, ValueError):
            return _json_error("display_invalid", maximum=MAX_DISPLAY)
        if not 1 <= normalized_display <= MAX_DISPLAY:
            return _json_error("display_invalid", maximum=MAX_DISPLAY)
    if mode == "window" and normalized_display is not None:
        return _json_error("display_invalid", maximum=MAX_DISPLAY)

    try:
        timeout = float(timeout)
    except (TypeError, ValueError):
        timeout = DEFAULT_TIMEOUT
    timeout = min(max(timeout, 1.0), 600.0)

    try:
        target = _resolve_target(
            path,
            image_format=image_format,
            task_id=task_id,
            filename=_default_name(image_format),
        )
    except PrismWorkspaceScopeError as exc:
        return _json_error(
            getattr(exc, "code", "") or "path_outside_workspace", path=str(path or "")
        )
    except (OSError, RuntimeError) as exc:
        return _json_error("path_invalid", path=str(path or ""), detail=str(exc))
    if target.suffix.lower() not in (
        {".png"} if image_format == "png" else {".jpg", ".jpeg"}
    ):
        return _json_error("format_mismatch", path=str(target), format=image_format)
    try:
        parent_is_dir = target.parent.is_dir()
        target_exists = target.exists()
    except OSError as exc:
        return _json_error("path_invalid", path=str(target), detail=str(exc))
    if not parent_is_dir:
        return _json_error("parent_missing", path=str(target.parent))
    if target_exists and not overwrite:
        return _json_error("output_exists", path=str(target))

    binary = _capture_binary()
    if binary is None:
        if sys.platform != "darwin":
            return _json_error("platform_unsupported")
        return _json_error("screencapture_unavailable")

    allowed = screen_recording_allowed()
    if allowed is False:
        # Ask macOS for access (raises the real TCC dialog), point the user at
        # the exact Settings pane, and say that a restart is required: TCC only
        # applies a newly granted Screen Recording permission to a fresh process.
        return _screen_permission_error()

    blocked = _request_approval(
        {
            "mode": mode,
            "path": str(target),
            "format": image_format,
            "window_id": normalized_window,
            "display": normalized_display,
            "overwrite": bool(overwrite),
        },
        (
            f"Сделать снимок {'окна' if mode == 'window' else 'экрана'} и сохранить файл "
            f"{target}. Снимок может содержать всё, что видно на экране."
        ),
    )
    if blocked:
        return _approval_error(blocked)

    # ``screencapture`` refuses to write a dot-file ("cannot write file to
    # intended destination"), so the atomic temp name must stay visible.  The
    # token makes collisions impossible and _cleanup removes it on every error.
    temporary = target.with_name(
        f"{target.stem}.prism-tmp-{os.getpid()}-{secrets.token_hex(4)}{target.suffix}"
    )
    try:
        completed = _run_capture(
            _capture_arguments(
                binary,
                mode=mode,
                image_format=image_format,
                window_id=normalized_window,
                display=normalized_display,
                shadow=bool(shadow),
                temporary=temporary,
            ),
            timeout,
        )
    except subprocess.TimeoutExpired:
        _cleanup(temporary)
        return _json_error("capture_timeout", timeout=int(timeout))
    except OSError as exc:
        _cleanup(temporary)
        return _json_error("capture_failed", detail=str(exc))

    stderr = (completed.stderr or "").strip()
    if completed.returncode != 0:
        _cleanup(temporary)
        if _looks_like_permission_failure(stderr):
            # The preflight either said "allowed" or could not tell; do not pop
            # a second system dialog here, just repeat the manual instruction.
            return _json_error(
                "screen_permission_denied",
                message_code="screen_permission_denied_manual",
                restart_required=True,
            )
        return _json_error(
            "capture_failed", detail=stderr or f"код {completed.returncode}"
        )
    if not temporary.exists():
        # Interactive `screencapture -w` exits 0 when the user presses Escape.
        if mode == "window" and normalized_window is None:
            return _json_error("capture_cancelled")
        if _looks_like_permission_failure(stderr):
            return _json_error(
                "screen_permission_denied",
                message_code="screen_permission_denied_manual",
                restart_required=True,
            )
        return _json_error("capture_empty")
    try:
        byte_count = temporary.stat().st_size
    except OSError as exc:
        _cleanup(temporary)
        return _json_error("write_failed", path=str(target), detail=str(exc))
    if byte_count <= 0:
        _cleanup(temporary)
        return _json_error("capture_empty")
    dimensions = image_dimensions(temporary, image_format)
    if dimensions is None:
        _cleanup(temporary)
        return _json_error("capture_corrupt", format=image_format)
    width, height = dimensions
    try:
        os.replace(temporary, target)
    except OSError as exc:
        _cleanup(temporary)
        return _json_error("write_failed", path=str(target), detail=str(exc))

    payload = {
        "ok": True,
        "captured": True,
        "mode": mode,
        "path": str(target.resolve(strict=False)),
        "format": image_format,
        "width": width,
        "height": height,
        "bytes": byte_count,
        "elapsed_ms": round((time.monotonic() - started) * 1000, 1),
    }
    if normalized_window is not None:
        payload["window_id"] = normalized_window
    if normalized_display is not None:
        payload["display"] = normalized_display
    return json.dumps(payload, ensure_ascii=False)


def _cleanup(path: Path) -> None:
    try:
        path.unlink()
    except OSError:
        pass


_SCHEMA = {
    "name": "screenshot_capture",
    "description": (
        "Take a screenshot (snapshot) with the macOS system screencapture tool: the whole "
        "screen (optionally one display) or a single window by CGWindowID. Creates a "
        "PNG or JPEG file in the Prism workspace and returns the absolute path plus "
        "the real pixel width and height. Every capture requires one-time "
        "confirmation because it writes a file and may show anything on screen; "
        "when Screen Recording permission is missing it raises the system prompt, "
        "opens Settings → Privacy & Security → Screen Recording, and returns code "
        "screen_permission_denied with a restart instruction. "
        "Existing files are not overwritten unless overwrite=true."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "mode": {
                "type": "string",
                "enum": ["screen", "window"],
                "default": "screen",
                "description": "screen captures the display(s); window captures one window.",
            },
            "path": {
                "type": "string",
                "description": "Destination file or folder. Relative paths start at the home folder; default is the workspace root (Desktop when the scope is the whole disk).",
            },
            "format": {
                "type": "string",
                "enum": ["png", "jpeg"],
                "default": "png",
                "description": "Image format; png is lossless, jpeg is smaller.",
            },
            "window_id": {
                "type": "integer",
                "minimum": 1,
                "description": "CGWindowID for mode=window. Omit to pick a window interactively.",
            },
            "display": {
                "type": "integer",
                "minimum": 1,
                "maximum": MAX_DISPLAY,
                "description": "Display number for mode=screen (1 is the main display); omit for all displays.",
            },
            "overwrite": {
                "type": "boolean",
                "default": False,
                "description": "Replace an existing destination file.",
            },
            "shadow": {
                "type": "boolean",
                "default": True,
                "description": "Include the window shadow in mode=window.",
            },
        },
        "required": [],
        "additionalProperties": False,
    },
}


def _handle_screenshot_capture(args: dict[str, Any], **kwargs: Any) -> str:
    return screenshot_capture_tool(
        mode=args.get("mode", "screen"),
        path=args.get("path"),
        format=args.get("format", "png"),
        window_id=args.get("window_id"),
        display=args.get("display"),
        overwrite=args.get("overwrite", False),
        shadow=args.get("shadow", True),
        task_id=str(kwargs.get("task_id") or "default"),
    )


registry.register(
    name="screenshot_capture",
    toolset="prism_screen",
    schema=_SCHEMA,
    handler=_handle_screenshot_capture,
    emoji="📸",
    max_result_size_chars=100_000,
)


__all__ = [
    "MESSAGES",
    "SCREEN_SETTINGS_URL",
    "image_dimensions",
    "jpeg_dimensions",
    "open_screen_recording_settings",
    "png_dimensions",
    "request_screen_recording_access",
    "screen_recording_allowed",
    "screenshot_capture_tool",
    "_SCHEMA",
]
