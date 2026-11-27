"""Prism keyless image editing on macOS ``sips`` and ImageIO.

One tool, one action per call: ``info``, ``resize``, ``upscale``, ``crop``,
``rotate``, ``convert`` and ``strip_metadata``.  ``probe`` is kept as an
explicit alias of ``info``: the answer reports ``action: info`` together with
``requested_action: probe`` and a note, so a caller never sees a silently
renamed operation.  ``strip_metadata`` writes any supported format: when the
target extension differs it converts with ``sips`` and then removes the
metadata of the result, and it states in the answer when a container carries
no metadata at all.  ``sips`` ships with macOS, so
no new dependency is required.  ``upscale`` uses ImageIO/CoreGraphics through
``ctypes`` (both are system frameworks) for a high-quality, non-AI Lanczos
resample.

Safety rules encoded here:

* every ``sips`` call is an argv list with ``shell=False`` and an ``--out``
  target — a filename can never become a shell word and the input is never
  edited in place by the subprocess;
* input and output paths go through the Prism workspace grant; a relative path
  starts at the user's home folder, exactly like the Prism file tools;
* the output is written to a sibling temp file, read back with ``sips -g`` and
  only then atomically replaces the destination;
* every write asks for a one-time Prism confirmation (``overwrite=true`` is
  still required to replace an existing file);
* errors are ``{"error": <русский текст>, "code": <machine code>}``.
"""

from __future__ import annotations

import ctypes
import json
import math
import os
import re
import shutil
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any

from tools.prism_workspace import (
    PrismWorkspaceScopeError,
    resolve_workspace_path,
    workspace_scope_root,
)
from tools.registry import registry

MAX_DETAIL_CHARS = 2000
DEFAULT_SIPS_TIMEOUT = 120.0

#: Output formats this tool may write.  ``sips`` also reads many more.
FORMAT_EXTENSIONS: dict[str, set[str]] = {
    "jpeg": {".jpg", ".jpeg"},
    "png": {".png"},
    "heic": {".heic", ".heif"},
    "tiff": {".tif", ".tiff"},
}
EXTENSION_FORMAT: dict[str, str] = {
    extension: name for name, extensions in FORMAT_EXTENSIONS.items() for extension in extensions
}

#: Output formats ``strip_metadata`` may write.  Every image format above can
#: carry metadata; ``bmp`` is accepted only by this action as an explicit
#: metadata-free container ("flatten and convert"): there is nothing to strip,
#: which the answer states instead of pretending a removal happened.
STRIP_FORMAT_EXTENSIONS: dict[str, set[str]] = {
    **FORMAT_EXTENSIONS,
    "bmp": {".bmp"},
}
STRIP_EXTENSION_FORMAT: dict[str, str] = {
    extension: name
    for name, extensions in STRIP_FORMAT_EXTENSIONS.items()
    for extension in extensions
}
METADATA_CAPABLE_FORMATS = frozenset({"jpeg", "png", "heic", "tiff"})

MESSAGES: dict[str, str] = {
    # Общее
    "internal_error": "Внутренняя ошибка инструмента изображений; действие не выполнено",
    "action_invalid": "Неизвестное действие «{action}»; допустимо: {allowed}",
    "workspace_unavailable": "Рабочая папка Prism не выбрана; операции с изображениями недоступны",
    "path_required": "Укажите путь к изображению",
    "path_not_found": "Файл не найден: {path}",
    "not_a_file": "Путь указывает не на файл: {path}",
    "path_outside_workspace": "Путь вне разрешённой области: {path}",
    "path_resolve_failed": "Не удалось безопасно разобрать путь: {path}",
    "output_required": "Укажите путь для сохранения результата (output)",
    "output_parent_missing": "Папка для результата не существует: {path}",
    "output_is_directory": "Путь результата указывает на папку: {path}",
    "output_exists": (
        "Файл уже существует: {path}. Передайте overwrite=true, чтобы перезаписать его "
        "после подтверждения"
    ),
    "probe_alias": (
        "action={action} — псевдоним info: выполнено info, изображение не изменялось"
    ),
    "symlink_refused": "Запись в символическую ссылку запрещена: {path}",
    # sips
    "sips_missing": (
        "Системный инструмент sips не найден. Редактирование изображений доступно только в macOS"
    ),
    "sips_failed": "sips завершился с ошибкой (код {returncode}): {detail}",
    "sips_timeout": "Операция с изображением не завершилась за {seconds} с; действие прервано",
    "input_unreadable": "Не удалось прочитать изображение: {path}. Файл повреждён или формат не поддерживается",
    "output_unreadable": "Результат не читается как изображение; файл не записан",
    # Параметры
    "resize_target_invalid": "Укажите width и/или height — положительные целые числа до {maximum}",
    "upscale_target_invalid": (
        "Укажите коэффициент scale (от 2 до 4) или width/height — положительные целые числа"
    ),
    "upscale_target_conflict": (
        "Нельзя одновременно задавать scale и width/height: выберите один способ увеличения"
    ),
    "upscale_scale_out_of_range": (
        "Коэффициент увеличения {scale} вне допустимого диапазона 2–4×; "
        "для уменьшения используйте action=resize"
    ),
    "upscale_aspect_mismatch": (
        "Размеры {width}×{height} не сохраняют пропорции исходника: "
        "при ширине {width} высота должна быть {expected_height}"
    ),
    "upscale_too_large": (
        "Результат {width}×{height} превышает предел {max_width}×{max_height} "
        "или {max_megapixels} Мп; увеличьте меньшим коэффициентом"
    ),
    "upscale_quality_unsupported": "Параметр quality применим только к JPEG при увеличении",
    "upscale_engine_unavailable": (
        "Не удалось загрузить ImageIO/CoreGraphics: {detail}. "
        "Качественное увеличение доступно только в macOS"
    ),
    "upscale_decode_failed": (
        "ImageIO не смог декодировать изображение: {path}. Файл повреждён или формат не поддерживается"
    ),
    "upscale_encode_failed": "ImageIO не смог записать результат: {detail}",
    "crop_size_invalid": (
        "Размер кадрирования должен быть положительным и не больше исходного: изображение {image_width}×{image_height}"
    ),
    "crop_offset_invalid": (
        "Смещение кадрирования вне изображения: x={x}, y={y} при размере {width}×{height}"
    ),
    "rotate_angle_invalid": "Угол поворота должен быть 90, 180 или 270 градусов",
    "format_unsupported": "Формат «{format}» не поддерживается. Допустимо: {allowed}",
    "output_extension_mismatch": (
        "Расширение результата «{extension}» не соответствует формату «{format}». Допустимо: {allowed}"
    ),
    "quality_invalid": "Качество должно быть целым числом от 1 до 100",
    "quality_unsupported": "Параметр quality применим только к jpeg и heic",
    # Проверка результата
    "dimensions_mismatch": (
        "Размер результата не совпал: ожидалось {expected_width}×{expected_height}, "
        "получено {actual_width}×{actual_height}"
    ),
    "format_mismatch": "Формат результата не совпал: ожидался {expected}, получен {actual}",
    "output_empty": "sips не создал файл результата",
    "write_failed": "Не удалось сохранить результат: {path}",
    "metadata_removal_failed": "Не удалось удалить метаданные: в результате остались {fields}",
    "metadata_not_supported": (
        "Формат «{format}» не хранит метаданные: в результате их нет — изображение только конвертировано"
    ),
    "metadata_verification_limited": (
        "Для формата «{format}» метаданные проверены по текстовым полям, которые показывает sips; "
        "побайтовая проверка сегментов контейнера для него недоступна"
    ),
    # Подтверждение
    "approval_denied": "Пользователь запретил запись файла; ничего не изменено",
    "approval_timeout": "Пользователь не ответил вовремя; запись отменена",
    "approval_not_delivered": "Подтверждение записи не доставлено; ничего не изменено",
    "approval_unavailable": "Запись заблокирована: подтверждение Prism недоступно",
}

WRITE_ACTIONS = ("resize", "upscale", "crop", "rotate", "convert", "strip_metadata")
ALL_ACTIONS = ("info", "probe") + WRITE_ACTIONS

#: ``upscale`` is deliberately bounded: it is a quality enlargement, not a
#: replacement for ``resize`` (which still handles downscaling).
UPSCALE_MIN_FACTOR = 2.0
UPSCALE_MAX_FACTOR = 4.0
UPSCALE_MAX_DIMENSION = 20_000
UPSCALE_MAX_PIXELS = 64_000_000
UPSCALE_DEFAULT_JPEG_QUALITY = 92

_PROPERTY_RE = re.compile(r"^\s*([A-Za-z][A-Za-z0-9]*):\s*(.*?)\s*$")

# Metadata segments in a JPEG.  Everything here is removable without touching
# the compressed image data: APP1 (EXIF/XMP), APP2 (ICC), APP12 (Ducky),
# APP13 (IPTC) and COM.  APP0 (JFIF) and APP14 (Adobe colour transform) stay:
# dropping APP14 would change how a CMYK JPEG is decoded.
_JPEG_DROP_MARKERS = frozenset({0xE1, 0xE2, 0xEC, 0xED, 0xFE})

# PNG chunks that carry metadata (text, EXIF, ICC, physical size, timestamp).
_PNG_DROP_CHUNKS = frozenset({
    b"tEXt", b"zTXt", b"iTXt", b"eXIf", b"iCCP", b"pHYs", b"tIME", b"sCAL", b"oFFs",
})


class ImageToolError(Exception):
    """Image-tool failure with a stable machine code and a Russian message."""

    def __init__(self, code: str, *, detail: str | None = None, **params: Any) -> None:
        self.code = code
        self.params = params
        self.detail = detail
        super().__init__(image_error_text(code, detail=detail, **params))


def image_error_text(code: str, *, detail: str | None = None, **params: Any) -> str:
    template = MESSAGES.get(code, MESSAGES["internal_error"])
    values = dict(params)
    if detail:
        values.setdefault("detail", _bounded(detail))
    try:
        return template.format(**values)
    except (KeyError, IndexError, ValueError):
        return template


def _bounded(text: str, limit: int = MAX_DETAIL_CHARS) -> str:
    value = str(text or "").strip()
    return value if len(value) <= limit else value[-limit:]


def error_result(code: str, *, detail: str | None = None, **fields: Any) -> str:
    bounded = _bounded(detail or "")
    payload: dict[str, Any] = {
        "ok": False,
        "error": image_error_text(code, detail=bounded or None, **fields),
        "code": code,
    }
    if bounded:
        payload["detail"] = bounded
    for key, value in fields.items():
        payload.setdefault(key, value)
    return json.dumps(payload, ensure_ascii=False)


def ok_result(**payload: Any) -> str:
    return json.dumps({"ok": True, **payload}, ensure_ascii=False)


# ── binaries ────────────────────────────────────────────────────────────────


def sips_path() -> str:
    """Path to ``sips`` (``PRISM_SIPS`` overrides, otherwise PATH/system)."""
    override = str(os.environ.get("PRISM_SIPS") or "").strip()
    if override:
        candidate = Path(override).expanduser()
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
        raise ImageToolError("sips_missing")
    found = shutil.which("sips")
    if not found and Path("/usr/bin/sips").is_file():
        found = "/usr/bin/sips"
    if not found:
        raise ImageToolError("sips_missing")
    return found


def run_sips(arguments: list[str], *, timeout: float = DEFAULT_SIPS_TIMEOUT) -> str:
    """Run one ``sips`` argv list without a shell and return stdout."""
    command = [sips_path(), *arguments]
    try:
        proc = subprocess.run(
            command,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=max(1.0, min(float(timeout), 600.0)),
            check=False,
        )
    except FileNotFoundError as exc:
        raise ImageToolError("sips_missing") from exc
    except subprocess.TimeoutExpired as exc:
        raise ImageToolError("sips_timeout", seconds=int(timeout)) from exc
    except PermissionError as exc:
        raise ImageToolError("sips_missing", detail=str(exc)) from exc
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip() or f"код {proc.returncode}"
        raise ImageToolError("sips_failed", detail=_bounded(detail), returncode=proc.returncode)
    return proc.stdout or ""


# ── properties ──────────────────────────────────────────────────────────────


def _sips_values(path: str | Path, keys: tuple[str, ...]) -> dict[str, str]:
    """Run ``sips -g`` for *keys* and return the ``key: value`` pairs."""
    command: list[str] = []
    for key in keys:
        command += ["-g", key]
    stdout = run_sips([*command, str(path)])
    values: dict[str, str] = {}
    for line in stdout.splitlines():
        match = _PROPERTY_RE.match(line)
        if match:
            values[match.group(1)] = match.group(2)
    return values


def read_properties(path: str | Path, *, missing_code: str = "input_unreadable") -> dict[str, Any]:
    """Read width/height/format/hasAlpha/DPI with ``sips -g``.

    Raises ``input_unreadable`` (or ``output_unreadable`` for a result) when the
    file is not a readable image; never invents dimensions.
    """
    target = str(path)
    keys = ("pixelWidth", "pixelHeight", "format", "hasAlpha", "dpiWidth", "dpiHeight", "space")
    try:
        values = _sips_values(target, keys)
    except ImageToolError as exc:
        if exc.code in {"sips_failed", "sips_timeout"}:
            raise ImageToolError(missing_code, path=target, detail=exc.detail) from exc
        raise
    try:
        width = int(float(values.get("pixelWidth", "")))
        height = int(float(values.get("pixelHeight", "")))
    except (TypeError, ValueError) as exc:
        raise ImageToolError(missing_code, path=target) from exc
    if width <= 0 or height <= 0:
        raise ImageToolError(missing_code, path=target)
    properties: dict[str, Any] = {
        "width": width,
        "height": height,
        "format": (values.get("format") or "").strip().lower(),
        "has_alpha": (values.get("hasAlpha") or "").strip().lower() == "yes",
        "color_space": (values.get("space") or "").strip(),
    }
    dpi: dict[str, float] = {}
    for key in ("dpiWidth", "dpiHeight"):
        try:
            dpi[key] = round(float(values.get(key, "")), 2)
        except (TypeError, ValueError):
            continue
    if dpi:
        properties["dpi"] = dpi
    return properties


def image_info_tool(input: str, task_id: str = "default", *, requested_action: str = "info") -> str:
    """Return dimensions, format, alpha and size without modifying anything.

    ``probe`` is an accepted alias of ``info``.  The executed action is always
    reported as ``info``; when the caller asked for ``probe`` the answer also
    carries ``requested_action: "probe"`` and an explicit note instead of
    silently renaming the operation.
    """
    source = _resolve_input(input, task_id)
    properties = read_properties(source)
    requested = str(requested_action or "info").strip().lower()
    payload: dict[str, Any] = {
        "action": "info",
        "requested_action": requested,
        "path": str(source),
        "input": str(source),
        "width": properties["width"],
        "height": properties["height"],
        "format": properties["format"],
        "bytes": _size(source),
        "has_alpha": properties["has_alpha"],
        "color_space": properties["color_space"],
        "verification": {"verified": True, "source": "sips"},
    }
    if requested != "info":
        payload["note"] = image_error_text("probe_alias", action=requested)
    if "dpi" in properties:
        payload["dpi"] = properties["dpi"]
    return ok_result(**payload)


# ── paths ───────────────────────────────────────────────────────────────────


def _home_directory() -> Path:
    """Base for relative image paths; a seam for tests, like the file tools."""
    return Path.home()


def _local_candidate(path: str | Path) -> Path:
    """One path rule shared with the Prism file tools.

    Absolute paths are used exactly as given; a relative path is anchored at
    the user's home folder (``Downloads/IMG.jpg`` -> ``~/Downloads/IMG.jpg``),
    never at the workspace root or the filesystem root.  Callers still confine
    the candidate through :func:`resolve_workspace_path`.
    """
    raw = Path(str(path or "").strip()).expanduser()
    return raw if raw.is_absolute() else _home_directory() / raw


def _resolve_input(path: str | Path, task_id: str) -> Path:
    if workspace_scope_root(task_id) is None:
        raise ImageToolError("workspace_unavailable")
    raw = str(path or "").strip()
    if not raw:
        raise ImageToolError("path_required")
    try:
        resolved = resolve_workspace_path(_local_candidate(raw), task_id)
    except PrismWorkspaceScopeError as exc:
        raise ImageToolError("path_outside_workspace", path=raw, detail=str(exc)) from exc
    if not resolved.exists():
        raise ImageToolError("path_not_found", path=raw)
    if not resolved.is_file():
        raise ImageToolError("not_a_file", path=raw)
    return resolved


def _resolve_output(path: str | Path, task_id: str) -> Path:
    if workspace_scope_root(task_id) is None:
        raise ImageToolError("workspace_unavailable")
    raw = str(path or "").strip()
    if not raw:
        raise ImageToolError("output_required")
    candidate = _local_candidate(raw)
    if candidate.is_symlink():
        raise ImageToolError("symlink_refused", path=raw)
    try:
        resolved = resolve_workspace_path(candidate, task_id)
    except PrismWorkspaceScopeError as exc:
        raise ImageToolError("path_outside_workspace", path=raw, detail=str(exc)) from exc
    if not resolved.parent.exists() or not resolved.parent.is_dir():
        raise ImageToolError("output_parent_missing", path=str(resolved.parent))
    if resolved.exists() and resolved.is_dir():
        raise ImageToolError("output_is_directory", path=raw)
    return resolved


def _size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def _temp_output(output: Path) -> Path:
    return output.parent / f".{output.stem}.prism-image-{uuid.uuid4().hex[:10]}{output.suffix}"


def _discard(path: Path) -> None:
    try:
        path.unlink()
    except OSError:
        pass


# ── confirmation ────────────────────────────────────────────────────────────


def _approve_write(
    tool_name: str,
    arguments: dict[str, Any],
    *,
    output: Path,
    description: str,
) -> str:
    """Ask the live Prism window before writing; returns the approval source.

    Fails closed: no live confirmation surface means no write.
    """
    try:
        from tools.prism_action_approval import request_prism_action_approval_outcome
    except Exception as exc:  # noqa: BLE001 - a missing approval stack must block
        raise ImageToolError("approval_unavailable", detail=str(exc)) from exc
    try:
        blocked, auto_approved = request_prism_action_approval_outcome(
            tool_name, arguments, description=description, subject=f"запись {output.name}"
        )
    except Exception as exc:  # noqa: BLE001
        raise ImageToolError("approval_unavailable", detail=str(exc)) from exc
    if blocked:
        raise ImageToolError(_approval_code(blocked), detail=str(blocked))
    return "auto" if auto_approved else "user_once"


def _approval_code(raw: Any) -> str:
    text = str(raw or "")
    if "requires an active Prism session" in text:
        return "approval_unavailable"
    if "не доставлено" in text:
        return "approval_not_delivered"
    if "не ответил" in text:
        return "approval_timeout"
    if "запретил" in text or "denied" in text.lower():
        return "approval_denied"
    return "approval_unavailable"


# ── shared write pipeline ───────────────────────────────────────────────────


def _prepare_write(
    *,
    action: str,
    source: Path,
    output: Path,
    overwrite: bool,
    summary: str,
) -> str:
    """Validate the destination, require overwrite intent, ask for approval."""
    exists = output.exists() or output == source
    if exists and not overwrite:
        raise ImageToolError("output_exists", path=str(output))
    arguments = {
        "action": action,
        "input": str(source),
        "output": str(output),
        "overwrite": bool(overwrite),
    }
    return _approve_write(
        "image_edit",
        arguments,
        output=output,
        description=f"Изменить изображение «{source.name}»: {summary}. Результат: {output.name}.",
    )


def _install_verified(
    *,
    action: str,
    source: Path,
    output: Path,
    temp: Path,
    approval: str,
    expected_size: tuple[int, int] | None = None,
    expected_format: str | None = None,
    extra: dict[str, Any] | None = None,
) -> str:
    """Read the result back, confirm it, then atomically replace the destination.

    ``expected_size`` is exact: every action passes ``sips`` the requested size
    or computes the derived side with the same floor ``sips`` uses, so a
    one-pixel difference is a real defect rather than a rounding allowance.
    """
    try:
        if not temp.exists() or _size(temp) <= 0:
            raise ImageToolError("output_empty")
        properties = read_properties(temp, missing_code="output_unreadable")
        width, height = properties["width"], properties["height"]
        if expected_size is not None and (width, height) != expected_size:
            raise ImageToolError(
                "dimensions_mismatch",
                expected_width=expected_size[0],
                expected_height=expected_size[1],
                actual_width=width,
                actual_height=height,
            )
        if expected_format is not None and properties["format"] != expected_format:
            raise ImageToolError(
                "format_mismatch", expected=expected_format, actual=properties["format"]
            )
        try:
            os.replace(temp, output)
        except OSError as exc:
            raise ImageToolError("write_failed", path=str(output), detail=str(exc)) from exc
    finally:
        if temp.exists():
            _discard(temp)

    verification: dict[str, Any] = {
        "verified": True,
        "source": "sips",
        "width": width,
        "height": height,
        "format": properties["format"],
    }
    if expected_size is not None:
        verification["expected_width"] = expected_size[0]
        verification["expected_height"] = expected_size[1]
    payload: dict[str, Any] = {
        "action": action,
        "path": str(output),
        "output": str(output),
        "input": str(source),
        "width": width,
        "height": height,
        "format": properties["format"],
        "bytes": _size(output),
        "approval": approval,
        "verification": verification,
    }
    if extra:
        payload.update(extra)
    return ok_result(**payload)


def _validate_output_format(
    output: Path,
    *,
    requested: str | None,
    formats: dict[str, set[str]] = FORMAT_EXTENSIONS,
    extensions: dict[str, str] = EXTENSION_FORMAT,
) -> str:
    """Resolve the target format from ``format`` or the output extension."""
    suffix = output.suffix.lower()
    by_extension = extensions.get(suffix)
    if requested:
        name = str(requested).strip().lower()
        if name == "jpg":
            name = "jpeg"
        if name not in formats:
            raise ImageToolError(
                "format_unsupported", format=name or "(пусто)", allowed=", ".join(sorted(formats))
            )
        if suffix not in formats[name]:
            raise ImageToolError(
                "output_extension_mismatch",
                extension=suffix or "(нет)",
                format=name,
                allowed=", ".join(sorted(formats[name])),
            )
        return name
    if by_extension is None:
        raise ImageToolError(
            "format_unsupported",
            format=suffix or "(нет)",
            allowed=", ".join(sorted(extensions)),
        )
    return by_extension


def _positive_int(value: Any, *, code: str, maximum: int, **params: Any) -> int:
    if isinstance(value, bool) or value is None:
        raise ImageToolError(code, maximum=maximum, **params)
    try:
        number = int(value)
    except (TypeError, ValueError) as exc:
        raise ImageToolError(code, maximum=maximum, **params) from exc
    if number < 1 or number > maximum:
        raise ImageToolError(code, maximum=maximum, **params)
    return number


def _optional_int(value: Any, *, code: str, **params: Any) -> int | None:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if isinstance(value, bool):
        raise ImageToolError(code, **params)
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise ImageToolError(code, **params) from exc


# ── resize ──────────────────────────────────────────────────────────────────


def _fit_dimensions(
    width: int, height: int, target_width: int | None, target_height: int | None
) -> tuple[int, int]:
    """Target size preserving the aspect ratio.

    Only one bound: that bound is exact.  Both bounds: the image is fitted
    inside the box (scale never exceeds the smaller ratio) and both sides are
    at least one pixel.

    A derived side is **floored**, not rounded: 640×373 at width 200 gives
    373 × 200 / 640 = 116.56, and a partial pixel row cannot be written.  The
    floored value is then passed to ``sips -z`` together with the requested
    side, so the file is exactly this size instead of depending on ``sips``'s
    own, inconsistent rounding (it writes 116 here but 175 for width 300).
    """
    if target_width is not None and target_height is not None:
        scale = min(target_width / width, target_height / height)
        return max(1, math.floor(width * scale)), max(1, math.floor(height * scale))
    if target_width is not None:
        return target_width, max(1, math.floor(height * target_width / width))
    assert target_height is not None
    return max(1, math.floor(width * target_height / height)), target_height


def _resize(
    input_text: str,
    output_text: str,
    *,
    width: Any,
    height: Any,
    overwrite: bool,
    task_id: str,
) -> str:
    source = _resolve_input(input_text, task_id)
    output = _resolve_output(output_text, task_id)
    target_width = _optional_int(width, code="resize_target_invalid", maximum=20000)
    target_height = _optional_int(height, code="resize_target_invalid", maximum=20000)
    if target_width is None and target_height is None:
        raise ImageToolError("resize_target_invalid", maximum=20000)
    for value in (target_width, target_height):
        if value is not None and not 1 <= value <= 20000:
            raise ImageToolError("resize_target_invalid", maximum=20000)
    target_format = _validate_output_format(output, requested=None)
    source_props = read_properties(source)
    expected = _fit_dimensions(
        source_props["width"], source_props["height"], target_width, target_height
    )
    approval = _prepare_write(
        action="resize",
        source=source,
        output=output,
        overwrite=overwrite,
        summary=f"изменить размер до {expected[0]}×{expected[1]}",
    )
    temp = _temp_output(output)
    try:
        # Both sides are passed explicitly: the derived side is floored in
        # Python, so sips cannot pick its own rounding and make the verified
        # expectation disagree with the file.
        arguments = [
            "-s", "format", target_format,
            "-z", str(expected[1]), str(expected[0]),
        ]
        run_sips([*arguments, str(source), "--out", str(temp)])
    except BaseException:
        _discard(temp)
        raise
    return _install_verified(
        action="resize",
        source=source,
        output=output,
        temp=temp,
        approval=approval,
        expected_size=expected,
        expected_format=target_format,
        extra={"source_size": f"{source_props['width']}×{source_props['height']}"},
    )


# ── upscale (ImageIO / CoreGraphics) ────────────────────────────────────────
#
# ``sips -z`` has no interpolation switch, so a real quality enlargement needs
# CoreGraphics.  Both CoreGraphics and ImageIO are macOS system frameworks;
# ``ctypes`` calls them directly, which keeps the tool dependency-free.  The
# image is drawn once into a bitmap context with
# ``kCGInterpolationHigh`` (a windowed-sinc/Lanczos-class filter), then encoded
# by ImageIO.  Nothing here invents pixels with a model.

_CG_FRAMEWORK_PATHS = {
    "cf": "/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation",
    "cg": "/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics",
    "io": "/System/Library/Frameworks/ImageIO.framework/ImageIO",
}
_CG_LIBRARIES: dict[str, ctypes.CDLL] | None = None


class _CGPoint(ctypes.Structure):
    _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double)]


class _CGSize(ctypes.Structure):
    _fields_ = [("width", ctypes.c_double), ("height", ctypes.c_double)]


class _CGRect(ctypes.Structure):
    _fields_ = [("origin", _CGPoint), ("size", _CGSize)]


def _declare_cg_signatures(libs: dict[str, ctypes.CDLL]) -> None:
    """Pin every ctypes signature once; a wrong restype here can truncate a pointer."""
    cf, cg, io = libs["cf"], libs["cg"], libs["io"]
    void_p = ctypes.c_void_p
    size_t = ctypes.c_size_t
    c_int = ctypes.c_int
    c_bool = ctypes.c_bool
    c_double = ctypes.c_double

    cf.CFStringCreateWithCString.restype = void_p
    cf.CFStringCreateWithCString.argtypes = [void_p, ctypes.c_char_p, ctypes.c_uint32]
    cf.CFURLCreateWithFileSystemPath.restype = void_p
    cf.CFURLCreateWithFileSystemPath.argtypes = [void_p, void_p, c_int, c_bool]
    cf.CFRelease.restype = None
    cf.CFRelease.argtypes = [void_p]
    cf.CFDictionaryCreate.restype = void_p
    cf.CFDictionaryCreate.argtypes = [
        void_p, ctypes.POINTER(void_p), ctypes.POINTER(void_p), ctypes.c_long, void_p, void_p
    ]
    cf.CFDictionaryGetValue.restype = void_p
    cf.CFDictionaryGetValue.argtypes = [void_p, void_p]
    cf.CFNumberCreate.restype = void_p
    cf.CFNumberCreate.argtypes = [void_p, c_int, void_p]
    cf.CFNumberGetValue.restype = c_bool
    cf.CFNumberGetValue.argtypes = [void_p, c_int, void_p]

    io.CGImageSourceCreateWithURL.restype = void_p
    io.CGImageSourceCreateWithURL.argtypes = [void_p, void_p]
    io.CGImageSourceCreateImageAtIndex.restype = void_p
    io.CGImageSourceCreateImageAtIndex.argtypes = [void_p, size_t, void_p]
    io.CGImageSourceCopyPropertiesAtIndex.restype = void_p
    io.CGImageSourceCopyPropertiesAtIndex.argtypes = [void_p, size_t, void_p]
    io.CGImageSourceCreateThumbnailAtIndex.restype = void_p
    io.CGImageSourceCreateThumbnailAtIndex.argtypes = [void_p, size_t, void_p]
    io.CGImageDestinationCreateWithURL.restype = void_p
    io.CGImageDestinationCreateWithURL.argtypes = [void_p, void_p, size_t, void_p]
    io.CGImageDestinationAddImage.restype = None
    io.CGImageDestinationAddImage.argtypes = [void_p, void_p, void_p]
    io.CGImageDestinationFinalize.restype = c_bool
    io.CGImageDestinationFinalize.argtypes = [void_p]

    cg.CGImageGetWidth.restype = size_t
    cg.CGImageGetWidth.argtypes = [void_p]
    cg.CGImageGetHeight.restype = size_t
    cg.CGImageGetHeight.argtypes = [void_p]
    cg.CGImageRelease.restype = None
    cg.CGImageRelease.argtypes = [void_p]
    cg.CGColorSpaceCreateDeviceRGB.restype = void_p
    cg.CGColorSpaceCreateWithName.restype = void_p
    cg.CGColorSpaceCreateWithName.argtypes = [void_p]
    cg.CGColorSpaceRelease.restype = None
    cg.CGColorSpaceRelease.argtypes = [void_p]
    cg.CGBitmapContextCreate.restype = void_p
    cg.CGBitmapContextCreate.argtypes = [
        void_p, size_t, size_t, size_t, size_t, void_p, ctypes.c_uint32
    ]
    cg.CGBitmapContextCreateImage.restype = void_p
    cg.CGBitmapContextCreateImage.argtypes = [void_p]
    cg.CGContextRelease.restype = None
    cg.CGContextRelease.argtypes = [void_p]
    cg.CGContextSetInterpolationQuality.restype = None
    cg.CGContextSetInterpolationQuality.argtypes = [void_p, c_int]
    cg.CGContextSetShouldAntialias.restype = None
    cg.CGContextSetShouldAntialias.argtypes = [void_p, c_bool]
    cg.CGContextSetAllowsAntialiasing.restype = None
    cg.CGContextSetAllowsAntialiasing.argtypes = [void_p, c_bool]
    cg.CGContextDrawImage.restype = None
    cg.CGContextDrawImage.argtypes = [void_p, _CGRect, void_p]
    cg.CGContextSetRGBFillColor.restype = None
    cg.CGContextSetRGBFillColor.argtypes = [void_p, c_double, c_double, c_double, c_double]
    cg.CGContextFillRect.restype = None
    cg.CGContextFillRect.argtypes = [void_p, _CGRect]


def _cg_libraries() -> dict[str, ctypes.CDLL]:
    """Load the three system frameworks once; fail with a Russian, coded error."""
    global _CG_LIBRARIES
    if _CG_LIBRARIES is not None:
        return _CG_LIBRARIES
    if sys.platform != "darwin":
        raise ImageToolError("upscale_engine_unavailable", detail="требуется macOS")
    loaded: dict[str, ctypes.CDLL] = {}
    try:
        for key, path in _CG_FRAMEWORK_PATHS.items():
            # The framework binary is a dangling-looking symlink on modern
            # macOS (the code lives in the dyld shared cache), so a stat check
            # would reject a library that loads perfectly well.
            loaded[key] = ctypes.CDLL(path)
    except OSError as exc:
        raise ImageToolError("upscale_engine_unavailable", detail=str(exc)) from exc
    _declare_cg_signatures(loaded)
    _CG_LIBRARIES = loaded
    return loaded


def _cf_string(libs: dict[str, ctypes.CDLL], text: str) -> int:
    value = libs["cf"].CFStringCreateWithCString(None, str(text).encode("utf-8"), 0x08000100)
    if not value:
        raise ImageToolError("upscale_engine_unavailable", detail="CFStringCreateWithCString")
    return value


def _cf_url(libs: dict[str, ctypes.CDLL], path: Path) -> int:
    cf = libs["cf"]
    string = _cf_string(libs, str(path))
    try:
        url = cf.CFURLCreateWithFileSystemPath(None, string, 0, False)
    finally:
        cf.CFRelease(string)
    if not url:
        raise ImageToolError("upscale_engine_unavailable", detail="CFURLCreateWithFileSystemPath")
    return url


def _cf_release(libs: dict[str, ctypes.CDLL], pointer: int | None) -> None:
    if pointer:
        libs["cf"].CFRelease(pointer)


def _cg_source(libs: dict[str, ctypes.CDLL], path: Path) -> int:
    url = _cf_url(libs, path)
    try:
        source = libs["io"].CGImageSourceCreateWithURL(url, None)
    finally:
        _cf_release(libs, url)
    if not source:
        raise ImageToolError("upscale_decode_failed", path=str(path))
    return source


def _cg_orientation(libs: dict[str, ctypes.CDLL], source: int) -> int:
    """EXIF orientation 1–8 from ImageIO; 1 when absent or unreadable."""
    cf = libs["cf"]
    props = libs["io"].CGImageSourceCopyPropertiesAtIndex(source, 0, None)
    if not props:
        return 1
    key = _cf_string(libs, "Orientation")
    try:
        raw = cf.CFDictionaryGetValue(props, key)
        if not raw:
            return 1
        number = ctypes.c_int32(0)
        if not cf.CFNumberGetValue(raw, 9, ctypes.byref(number)):  # kCFNumberIntType
            return 1
        value = int(number.value)
        return value if 1 <= value <= 8 else 1
    finally:
        cf.CFRelease(key)
        cf.CFRelease(props)


def _cg_image(libs: dict[str, ctypes.CDLL], source: int) -> int:
    """Decode the first frame; caller owns the returned CGImage."""
    image = libs["io"].CGImageSourceCreateImageAtIndex(source, 0, None)
    if not image:
        raise ImageToolError("upscale_decode_failed", path="")
    return image


def _cg_display_image(
    libs: dict[str, ctypes.CDLL], source: int, orientation: int, width: int, height: int
) -> int:
    """Image with the EXIF orientation baked in.

    ImageIO's thumbnail API is the only public way to apply all eight EXIF
    orientations without duplicating transform matrices; asking for the source's
    own max side keeps the resolution unchanged.  Orientation 1 skips the pass.
    """
    if orientation == 1:
        return _cg_image(libs, source)
    cf = libs["cf"]
    key_names = (
        "kCGImageSourceCreateThumbnailFromImageAlways",
        "kCGImageSourceCreateThumbnailWithTransform",
        "kCGImageSourceThumbnailMaxPixelSize",
    )
    keys = [_cf_string(libs, name) for name in key_names]
    maximum = ctypes.c_int32(max(width, height))
    number = cf.CFNumberCreate(None, 3, ctypes.byref(maximum))  # kCFNumberSInt32Type
    if not number:
        for pointer in keys:
            cf.CFRelease(pointer)
        raise ImageToolError("upscale_engine_unavailable", detail="CFNumberCreate")
    values = [ctypes.c_void_p.in_dll(cf, "kCFBooleanTrue"), ctypes.c_void_p.in_dll(cf, "kCFBooleanTrue"), number]
    key_array = (ctypes.c_void_p * 3)(*keys)
    value_array = (ctypes.c_void_p * 3)(*values)
    options = None
    try:
        options = cf.CFDictionaryCreate(None, key_array, value_array, 3, None, None)
        image = libs["io"].CGImageSourceCreateThumbnailAtIndex(source, 0, options)
    finally:
        for pointer in keys:
            cf.CFRelease(pointer)
        if number:
            cf.CFRelease(number)
        if options:
            cf.CFRelease(options)
    if not image:
        raise ImageToolError("upscale_decode_failed", path="не удалось применить ориентацию EXIF")
    return image


def _cg_probe(path: Path) -> tuple[int, int, int, int, int]:
    """Return ``(display_width, display_height, orientation, raw_width, raw_height)``."""
    libs = _cg_libraries()
    source = _cg_source(libs, path)
    try:
        image = _cg_image(libs, source)
        raw_width = int(libs["cg"].CGImageGetWidth(image))
        raw_height = int(libs["cg"].CGImageGetHeight(image))
        libs["cg"].CGImageRelease(image)
        orientation = _cg_orientation(libs, source)
    finally:
        _cf_release(libs, source)
    if raw_width <= 0 or raw_height <= 0:
        raise ImageToolError("upscale_decode_failed", path=str(path))
    if orientation in {5, 6, 7, 8}:
        return raw_height, raw_width, orientation, raw_width, raw_height
    return raw_width, raw_height, orientation, raw_width, raw_height


def _cg_jpeg_properties(libs: dict[str, ctypes.CDLL], quality: int) -> tuple[int | None, list[int]]:
    """CFDictionary with the lossy quality key; returns the dict and refs to release."""
    cf = libs["cf"]
    key = _cf_string(libs, "kCGImageDestinationLossyCompressionQuality")
    number_value = ctypes.c_double(max(1, min(100, int(quality))) / 100.0)
    number = cf.CFNumberCreate(None, 13, ctypes.byref(number_value))  # kCFNumberDoubleType
    if not number:
        cf.CFRelease(key)
        return None, []
    keys = (ctypes.c_void_p * 1)(key)
    values = (ctypes.c_void_p * 1)(number)
    props = cf.CFDictionaryCreate(None, keys, values, 1, None, None)
    return props, [key, number]


def _cg_render(
    source_path: Path,
    output: Path,
    width: int,
    height: int,
    target_format: str,
    quality: int | None,
    raw_width: int,
    raw_height: int,
) -> None:
    """Draw the source at exactly *width*×*height* and encode it with ImageIO."""
    libs = _cg_libraries()
    cf, cg = libs["cf"], libs["cg"]
    source = _cg_source(libs, source_path)
    image = context = color_space = rendered = destination = properties = None
    extra_refs: list[int] = []
    try:
        orientation = _cg_orientation(libs, source)
        image = _cg_display_image(libs, source, orientation, raw_width, raw_height)

        name = _cf_string(libs, "sRGB")
        try:
            color_space = cg.CGColorSpaceCreateWithName(name)
        finally:
            cf.CFRelease(name)
        if not color_space:
            color_space = cg.CGColorSpaceCreateDeviceRGB()
        if not color_space:
            raise ImageToolError("upscale_engine_unavailable", detail="CGColorSpaceCreateDeviceRGB")

        # kCGImageAlphaPremultipliedLast (1) | kCGBitmapByteOrder32Big (4 << 12).
        context = cg.CGBitmapContextCreate(None, width, height, 8, width * 4, color_space, 0x4001)
        if not context:
            raise ImageToolError("upscale_engine_unavailable", detail="CGBitmapContextCreate")

        cg.CGContextSetInterpolationQuality(context, 4)  # kCGInterpolationHigh
        cg.CGContextSetShouldAntialias(context, True)
        cg.CGContextSetAllowsAntialiasing(context, True)
        rect = _CGRect(_CGPoint(0.0, 0.0), _CGSize(float(width), float(height)))
        if target_format == "jpeg":
            # JPEG has no alpha: composite over white instead of black.
            cg.CGContextSetRGBFillColor(context, 1.0, 1.0, 1.0, 1.0)
            cg.CGContextFillRect(context, rect)
        cg.CGContextDrawImage(context, rect, image)
        rendered = cg.CGBitmapContextCreateImage(context)
        if not rendered:
            raise ImageToolError("upscale_encode_failed", detail="CGBitmapContextCreateImage")

        url = _cf_url(libs, output)
        uti = _cf_string(libs, "public.png" if target_format == "png" else "public.jpeg")
        try:
            destination = libs["io"].CGImageDestinationCreateWithURL(url, uti, 1, None)
        finally:
            cf.CFRelease(url)
            cf.CFRelease(uti)
        if not destination:
            raise ImageToolError("upscale_encode_failed", detail="CGImageDestinationCreateWithURL")
        if target_format == "jpeg" and quality is not None:
            properties, extra_refs = _cg_jpeg_properties(libs, quality)
        libs["io"].CGImageDestinationAddImage(destination, rendered, properties)
        if not libs["io"].CGImageDestinationFinalize(destination):
            raise ImageToolError("upscale_encode_failed", detail="CGImageDestinationFinalize")
    finally:
        if properties:
            cf.CFRelease(properties)
        for pointer in extra_refs:
            _cf_release(libs, pointer)
        if destination:
            cf.CFRelease(destination)
        if rendered:
            cg.CGImageRelease(rendered)
        if context:
            cg.CGContextRelease(context)
        if color_space:
            cg.CGColorSpaceRelease(color_space)
        if image:
            cg.CGImageRelease(image)
        _cf_release(libs, source)


def _upscale_dimensions(
    source_width: int,
    source_height: int,
    *,
    scale: Any,
    target_width: Any,
    target_height: Any,
) -> tuple[int, int, float]:
    """Resolve scale/width/height into exact output dimensions and the factor.

    Exactly one addressing mode is allowed: ``scale`` alone, or ``width`` and/or
    ``height``.  Proportions are never changed; a supplied width and height must
    therefore describe the source aspect (within a pixel) or the call is
    rejected instead of silently stretching the picture.
    """
    has_scale = scale is not None and not (isinstance(scale, str) and not scale.strip())
    has_width = target_width is not None and not (
        isinstance(target_width, str) and not target_width.strip()
    )
    has_height = target_height is not None and not (
        isinstance(target_height, str) and not target_height.strip()
    )
    if has_scale and (has_width or has_height):
        raise ImageToolError("upscale_target_conflict")
    if not (has_scale or has_width or has_height):
        raise ImageToolError("upscale_target_invalid")

    def _positive(value: Any, name: str) -> int:
        if isinstance(value, bool):
            raise ImageToolError("upscale_target_invalid", detail=name)
        try:
            number = int(value)
        except (TypeError, ValueError) as exc:
            raise ImageToolError("upscale_target_invalid", detail=name) from exc
        if number < 1 or number > UPSCALE_MAX_DIMENSION:
            raise ImageToolError("upscale_target_invalid", detail=name)
        return number

    if has_scale:
        if isinstance(scale, bool):
            raise ImageToolError("upscale_target_invalid", detail="scale")
        try:
            factor = float(scale)
        except (TypeError, ValueError) as exc:
            raise ImageToolError("upscale_target_invalid", detail="scale") from exc
        if not math.isfinite(factor) or factor < UPSCALE_MIN_FACTOR or factor > UPSCALE_MAX_FACTOR:
            raise ImageToolError("upscale_scale_out_of_range", scale=f"{factor:g}")
        width = max(1, round(source_width * factor))
        height = max(1, round(source_height * factor))
        effective = width / source_width
    elif has_width:
        width = _positive(target_width, "width")
        factor = width / source_width
        if factor < UPSCALE_MIN_FACTOR or factor > UPSCALE_MAX_FACTOR:
            raise ImageToolError("upscale_scale_out_of_range", scale=f"{factor:.3g}")
        if has_height:
            requested_height = _positive(target_height, "height")
            expected_height = round(source_height * factor)
            if abs(requested_height - expected_height) > max(1, round(expected_height * 0.01)):
                raise ImageToolError(
                    "upscale_aspect_mismatch",
                    width=width,
                    height=requested_height,
                    expected_height=expected_height,
                )
        height = max(1, round(source_height * factor))
        effective = factor
    else:
        height = _positive(target_height, "height")
        factor = height / source_height
        if factor < UPSCALE_MIN_FACTOR or factor > UPSCALE_MAX_FACTOR:
            raise ImageToolError("upscale_scale_out_of_range", scale=f"{factor:.3g}")
        width = max(1, round(source_width * factor))
        effective = factor
    return width, height, effective


def _check_upscale_limits(width: int, height: int) -> None:
    if (
        width > UPSCALE_MAX_DIMENSION
        or height > UPSCALE_MAX_DIMENSION
        or width * height > UPSCALE_MAX_PIXELS
    ):
        raise ImageToolError(
            "upscale_too_large",
            width=width,
            height=height,
            max_width=UPSCALE_MAX_DIMENSION,
            max_height=UPSCALE_MAX_DIMENSION,
            max_megapixels=UPSCALE_MAX_PIXELS // 1_000_000,
        )


def _upscale_quality(value: Any, target_format: str) -> int | None:
    if value is None or (isinstance(value, str) and not value.strip()):
        return UPSCALE_DEFAULT_JPEG_QUALITY if target_format == "jpeg" else None
    if isinstance(value, bool):
        raise ImageToolError("quality_invalid")
    try:
        quality = int(value)
    except (TypeError, ValueError) as exc:
        raise ImageToolError("quality_invalid") from exc
    if not 1 <= quality <= 100:
        raise ImageToolError("quality_invalid")
    if target_format != "jpeg":
        raise ImageToolError("upscale_quality_unsupported")
    return quality


def _upscale(
    input_text: str,
    output_text: str,
    *,
    scale: Any,
    width: Any,
    height: Any,
    target_format: Any,
    quality: Any,
    overwrite: bool,
    task_id: str,
) -> str:
    source = _resolve_input(input_text, task_id)
    output = _resolve_output(output_text, task_id)
    resolved_format = _validate_output_format(output, requested=target_format)
    if resolved_format not in {"png", "jpeg"}:
        raise ImageToolError(
            "format_unsupported",
            format=resolved_format,
            allowed="jpeg, png",
        )
    quality_value = _upscale_quality(quality, resolved_format)
    display_width, display_height, orientation, raw_width, raw_height = _cg_probe(source)
    target_width, target_height, factor = _upscale_dimensions(
        display_width,
        display_height,
        scale=scale,
        target_width=width,
        target_height=height,
    )
    _check_upscale_limits(target_width, target_height)
    approval = _prepare_write(
        action="upscale",
        source=source,
        output=output,
        overwrite=overwrite,
        summary=(
            f"увеличить в {factor:.2f}× до {target_width}×{target_height} "
            "с фильтром Lanczos (ImageIO/CoreGraphics)"
        ),
    )
    temp = _temp_output(output)
    try:
        _cg_render(
            source,
            temp,
            target_width,
            target_height,
            resolved_format,
            quality_value,
            raw_width,
            raw_height,
        )
        if not temp.exists() or _size(temp) <= 0:
            raise ImageToolError("output_empty")
    except BaseException:
        _discard(temp)
        raise
    extra: dict[str, Any] = {
        "scale": round(factor, 4),
        "engine": "ImageIO/CoreGraphics",
        "interpolation": "high (Lanczos-class)",
        "source_size": f"{display_width}×{display_height}",
        "source_orientation": orientation,
    }
    if quality_value is not None:
        extra["quality"] = quality_value
    return _install_verified(
        action="upscale",
        source=source,
        output=output,
        temp=temp,
        approval=approval,
        expected_size=(target_width, target_height),
        expected_format=resolved_format,
        extra=extra,
    )


# ── crop ────────────────────────────────────────────────────────────────────


def _crop(
    input_text: str,
    output_text: str,
    *,
    width: Any,
    height: Any,
    x: Any,
    y: Any,
    overwrite: bool,
    task_id: str,
) -> str:
    source = _resolve_input(input_text, task_id)
    output = _resolve_output(output_text, task_id)
    target_format = _validate_output_format(output, requested=None)
    source_props = read_properties(source)
    crop_width = _positive_int(width, code="crop_size_invalid", maximum=20000,
                               image_width=source_props["width"], image_height=source_props["height"])
    crop_height = _positive_int(height, code="crop_size_invalid", maximum=20000,
                                image_width=source_props["width"], image_height=source_props["height"])
    if crop_width > source_props["width"] or crop_height > source_props["height"]:
        raise ImageToolError(
            "crop_size_invalid",
            image_width=source_props["width"],
            image_height=source_props["height"],
        )
    offset_x = _optional_int(
        x, code="crop_offset_invalid", width=crop_width, height=crop_height, x=x, y=y
    )
    offset_y = _optional_int(
        y, code="crop_offset_invalid", width=crop_width, height=crop_height, x=x, y=y
    )
    if (offset_x is None) != (offset_y is None):
        raise ImageToolError(
            "crop_offset_invalid", x=offset_x, y=offset_y, width=crop_width, height=crop_height
        )
    max_x = source_props["width"] - crop_width
    max_y = source_props["height"] - crop_height
    if offset_x is not None and not 0 <= offset_x <= max_x:
        raise ImageToolError(
            "crop_offset_invalid", x=offset_x, y=offset_y, width=crop_width, height=crop_height
        )
    if offset_y is not None and not 0 <= offset_y <= max_y:
        raise ImageToolError(
            "crop_offset_invalid", x=offset_x, y=offset_y, width=crop_width, height=crop_height
        )
    if offset_x is None and offset_y is None:
        # Name the implicit centre instead of reporting null: sips centres the
        # crop by itself, and the caller must see the rectangle it received.
        offset_x = max_x // 2
        offset_y = max_y // 2
    approval = _prepare_write(
        action="crop",
        source=source,
        output=output,
        overwrite=overwrite,
        summary=f"кадрировать до {crop_width}×{crop_height}",
    )
    temp = _temp_output(output)
    try:
        arguments = ["-s", "format", target_format, "-c", str(crop_height), str(crop_width)]
        # sips order is offsetY offsetX; the tool exposes x/y (top-left).
        arguments += ["--cropOffset", str(offset_y), str(offset_x)]
        run_sips([*arguments, str(source), "--out", str(temp)])
    except BaseException:
        _discard(temp)
        raise
    return _install_verified(
        action="crop",
        source=source,
        output=output,
        temp=temp,
        approval=approval,
        expected_size=(crop_width, crop_height),
        expected_format=target_format,
        extra={"x": offset_x, "y": offset_y, "width": crop_width, "height": crop_height},
    )


# ── rotate ──────────────────────────────────────────────────────────────────


def _rotate(
    input_text: str,
    output_text: str,
    *,
    angle: Any,
    overwrite: bool,
    task_id: str,
) -> str:
    source = _resolve_input(input_text, task_id)
    output = _resolve_output(output_text, task_id)
    target_format = _validate_output_format(output, requested=None)
    try:
        degrees = int(angle)
    except (TypeError, ValueError) as exc:
        raise ImageToolError("rotate_angle_invalid") from exc
    if degrees not in {90, 180, 270}:
        raise ImageToolError("rotate_angle_invalid")
    source_props = read_properties(source)
    width, height = source_props["width"], source_props["height"]
    expected = (height, width) if degrees in {90, 270} else (width, height)
    approval = _prepare_write(
        action="rotate",
        source=source,
        output=output,
        overwrite=overwrite,
        summary=f"повернуть на {degrees}°",
    )
    temp = _temp_output(output)
    try:
        run_sips(["-s", "format", target_format, "-r", str(degrees), str(source), "--out", str(temp)])
    except BaseException:
        _discard(temp)
        raise
    return _install_verified(
        action="rotate",
        source=source,
        output=output,
        temp=temp,
        approval=approval,
        expected_size=expected,
        expected_format=target_format,
        extra={"angle": degrees},
    )


# ── convert ─────────────────────────────────────────────────────────────────


def _convert(
    input_text: str,
    output_text: str,
    *,
    target_format: Any,
    quality: Any,
    overwrite: bool,
    task_id: str,
) -> str:
    source = _resolve_input(input_text, task_id)
    output = _resolve_output(output_text, task_id)
    requested = str(target_format or "").strip().lower() or None
    if requested is None:
        requested = EXTENSION_FORMAT.get(output.suffix.lower())
        if requested is None:
            raise ImageToolError(
                "format_unsupported",
                format=output.suffix.lower() or "(нет)",
                allowed=", ".join(sorted(EXTENSION_FORMAT)),
            )
        target = requested
        # Reuse the extension check without a second "format" parameter.
        if output.suffix.lower() not in FORMAT_EXTENSIONS[target]:
            raise ImageToolError(
                "output_extension_mismatch",
                extension=output.suffix.lower() or "(нет)",
                format=target,
                allowed=", ".join(sorted(FORMAT_EXTENSIONS[target])),
            )
    else:
        target = _validate_output_format(output, requested=requested)
    quality_value: int | None = None
    if quality is not None and not (isinstance(quality, str) and not quality.strip()):
        if isinstance(quality, bool):
            raise ImageToolError("quality_invalid")
        try:
            quality_value = int(quality)
        except (TypeError, ValueError) as exc:
            raise ImageToolError("quality_invalid") from exc
        if not 1 <= quality_value <= 100:
            raise ImageToolError("quality_invalid")
        if target not in {"jpeg", "heic"}:
            raise ImageToolError("quality_unsupported")
    source_props = read_properties(source)
    approval = _prepare_write(
        action="convert",
        source=source,
        output=output,
        overwrite=overwrite,
        summary=f"конвертировать в {target}",
    )
    temp = _temp_output(output)
    try:
        arguments = ["-s", "format", target]
        if quality_value is not None:
            arguments += ["-s", "formatOptions", str(quality_value)]
        run_sips([*arguments, str(source), "--out", str(temp)])
    except BaseException:
        _discard(temp)
        raise
    extra: dict[str, Any] = {"source_format": source_props["format"]}
    if quality_value is not None:
        extra["quality"] = quality_value
    return _install_verified(
        action="convert",
        source=source,
        output=output,
        temp=temp,
        approval=approval,
        expected_size=(source_props["width"], source_props["height"]),
        expected_format=target,
        extra=extra,
    )


# ── strip metadata ──────────────────────────────────────────────────────────


def _strip_jpeg_bytes(data: bytes, *, path: str = "") -> bytes:
    """Drop EXIF/XMP/IPTC/ICC/COM segments without recompressing the picture."""
    if len(data) < 4 or data[:2] != b"\xff\xd8":
        raise ImageToolError("input_unreadable", path=path)
    output = bytearray(b"\xff\xd8")
    index = 2
    length = len(data)
    while index < length:
        if data[index] != 0xFF:
            raise ImageToolError("input_unreadable", path=path)
        while index < length and data[index] == 0xFF:
            index += 1
        if index >= length:
            break
        marker = data[index]
        index += 1
        if marker in {0xD8, 0x01} or 0xD0 <= marker <= 0xD7:
            output += b"\xff" + bytes([marker])
            continue
        if marker == 0xDA:  # start of scan: the rest is compressed data
            output += b"\xff" + bytes([marker]) + data[index:]
            return bytes(output)
        if index + 2 > length:
            break
        segment_length = int.from_bytes(data[index:index + 2], "big")
        if segment_length < 2 or index + segment_length > length:
            raise ImageToolError("input_unreadable", path=path)
        if marker not in _JPEG_DROP_MARKERS:
            output += b"\xff" + bytes([marker]) + data[index:index + segment_length]
        index += segment_length
    raise ImageToolError("input_unreadable", path=path)


def _strip_png_bytes(data: bytes, *, path: str = "") -> bytes:
    """Keep only image-critical PNG chunks; all text/EXIF/ICC/time chunks go."""
    signature = b"\x89PNG\r\n\x1a\n"
    if len(data) < 8 or data[:8] != signature:
        raise ImageToolError("input_unreadable", path=path)
    output = bytearray(signature)
    index = 8
    seen_ihdr = False
    while index + 8 <= len(data):
        chunk_length = int.from_bytes(data[index:index + 4], "big")
        chunk_type = data[index + 4:index + 8]
        end = index + 12 + chunk_length
        if end > len(data):
            raise ImageToolError("input_unreadable", path=path)
        if chunk_type == b"IHDR":
            seen_ihdr = True
        if chunk_type not in _PNG_DROP_CHUNKS:
            output += data[index:end]
        index = end
        if chunk_type == b"IEND":
            return bytes(output)
    if not seen_ihdr:
        raise ImageToolError("input_unreadable", path=path)
    raise ImageToolError("input_unreadable", path=path)


def read_metadata_fields(path: str | Path) -> dict[str, str]:
    """Text metadata fields sips exposes (make/model/artist/copyright/description)."""
    keys = ("make", "model", "artist", "copyright", "description")
    try:
        values = _sips_values(path, keys)
    except ImageToolError:
        return {}
    return {
        key: values[key]
        for key in keys
        if values.get(key, "").strip() and values.get(key, "").strip().lower() != "<nil>"
    }


def _jpeg_dropped_markers(path: Path) -> list[str]:
    """Names of removable JPEG segments still present (APP1/APP2/APP13/APP14/COM)."""
    data = path.read_bytes()
    names: list[str] = []
    if data[:2] != b"\xff\xd8":
        return ["not-jpeg"]
    index = 2
    while index + 4 <= len(data):
        if data[index] != 0xFF:
            break
        marker = data[index + 1]
        index += 2
        if marker == 0xDA:
            break
        if marker in {0xD8, 0x01} or 0xD0 <= marker <= 0xD7:
            continue
        segment_length = int.from_bytes(data[index:index + 2], "big")
        if segment_length < 2:
            break
        if marker in _JPEG_DROP_MARKERS:
            names.append(f"0xFF{marker:02X}")
        index += segment_length
    return names


def _png_metadata_chunks(path: Path) -> list[str]:
    """Metadata chunk names still present in a PNG."""
    data = path.read_bytes()
    names: list[str] = []
    index = 8
    while index + 8 <= len(data):
        chunk_length = int.from_bytes(data[index:index + 4], "big")
        chunk_type = data[index + 4:index + 8]
        names.extend(
            chunk_type.decode("ascii", "replace") for _ in [0] if chunk_type in _PNG_DROP_CHUNKS
        )
        index += 12 + chunk_length
        if chunk_type == b"IEND":
            break
    return names


def _metadata_segments(path: Path, image_format: str) -> list[str]:
    """Metadata still present, using the strongest check the format allows."""
    if image_format == "jpeg":
        return _jpeg_dropped_markers(path)
    if image_format == "png":
        return _png_metadata_chunks(path)
    return list(read_metadata_fields(path))


def _bmp_roundtrip(source: Path, temp: Path, image_format: str) -> None:
    """Transcode through BMP: pixels only, no metadata block survives."""
    scratch = temp.with_suffix(".bmp")
    try:
        run_sips(["-s", "format", "bmp", str(source), "--out", str(scratch)])
        run_sips(["-s", "format", image_format, str(scratch), "--out", str(temp)])
    finally:
        _discard(scratch)


def _strip_metadata(
    input_text: str,
    output_text: str,
    *,
    target_format: Any = None,
    overwrite: bool,
    task_id: str,
) -> str:
    """Remove metadata; convert when the output extension names another format.

    Same-format JPEG/PNG stripping stays a byte filter (no re-encode).  A
    different target is produced by ``sips`` and then sanitised in the target
    container, because ``sips`` copies EXIF/XMP across formats (a JPEG made
    from a clean PNG even gets its own APP1 segment).
    """
    source = _resolve_input(input_text, task_id)
    output = _resolve_output(output_text, task_id)
    source_props = read_properties(source)
    image_format = source_props["format"]
    if image_format not in FORMAT_EXTENSIONS:
        raise ImageToolError(
            "format_unsupported",
            format=image_format or "(неизвестен)",
            allowed=", ".join(sorted(FORMAT_EXTENSIONS)),
        )
    strip_format = _validate_output_format(
        output,
        requested=target_format,
        formats=STRIP_FORMAT_EXTENSIONS,
        extensions=STRIP_EXTENSION_FORMAT,
    )
    converted = strip_format != image_format
    removed = _metadata_segments(source, image_format)
    approval = _prepare_write(
        action="strip_metadata",
        source=source,
        output=output,
        overwrite=overwrite,
        summary=(
            f"удалить метаданные и конвертировать в {strip_format}"
            if converted
            else "удалить метаданные"
        ),
    )
    temp = _temp_output(output)
    try:
        if not converted:
            if image_format == "jpeg":
                method = "byte_filter"
                temp.write_bytes(_strip_jpeg_bytes(source.read_bytes(), path=str(source)))
            elif image_format == "png":
                method = "byte_filter"
                temp.write_bytes(_strip_png_bytes(source.read_bytes(), path=str(source)))
            else:
                method = "bmp_roundtrip"
                _bmp_roundtrip(source, temp, image_format)
        elif strip_format == "bmp":
            # BMP has no metadata blocks at all: the conversion is the strip.
            method = "convert_only"
            run_sips(["-s", "format", "bmp", str(source), "--out", str(temp)])
        elif strip_format in {"jpeg", "png"}:
            method = "convert_then_byte_filter"
            run_sips(["-s", "format", strip_format, str(source), "--out", str(temp)])
            if strip_format == "jpeg":
                temp.write_bytes(_strip_jpeg_bytes(temp.read_bytes(), path=str(source)))
            else:
                temp.write_bytes(_strip_png_bytes(temp.read_bytes(), path=str(source)))
        else:
            method = "bmp_roundtrip"
            _bmp_roundtrip(source, temp, strip_format)
        if not temp.exists() or _size(temp) <= 0:
            raise ImageToolError("output_empty")
        remaining = _metadata_segments(temp, strip_format)
        if remaining:
            raise ImageToolError("metadata_removal_failed", fields=", ".join(remaining))
    except BaseException:
        _discard(temp)
        raise
    metadata_supported = strip_format in METADATA_CAPABLE_FORMATS
    extra: dict[str, Any] = {
        "source_format": image_format,
        "target_format": strip_format,
        "converted": converted,
        "method": method,
        "metadata_supported": metadata_supported,
        "metadata_removed": removed,
    }
    if not metadata_supported:
        extra["note"] = image_error_text("metadata_not_supported", format=strip_format)
    elif strip_format in {"tiff", "heic"}:
        # sips exposes these containers only through text fields; say so rather
        # than implying the same byte-level proof as JPEG/PNG.
        extra["note"] = image_error_text("metadata_verification_limited", format=strip_format)
    return _install_verified(
        action="strip_metadata",
        source=source,
        output=output,
        temp=temp,
        approval=approval,
        expected_size=(source_props["width"], source_props["height"]),
        expected_format=strip_format,
        extra=extra,
    )


# ── dispatcher ──────────────────────────────────────────────────────────────


def image_edit_tool(
    action: str,
    input: str | None = None,
    output: str | None = None,
    width: Any = None,
    height: Any = None,
    scale: Any = None,
    x: Any = None,
    y: Any = None,
    angle: Any = None,
    format: Any = None,
    quality: Any = None,
    overwrite: bool = False,
    task_id: str = "default",
) -> str:
    """Run one image operation; returns JSON with the absolute path and dimensions."""
    chosen = str(action or "").strip().lower()
    try:
        if chosen in {"info", "probe"}:
            return image_info_tool(str(input or ""), task_id, requested_action=chosen)
        if chosen == "resize":
            return _resize(
                str(input or ""),
                str(output or ""),
                width=width,
                height=height,
                overwrite=bool(overwrite),
                task_id=task_id,
            )
        if chosen == "upscale":
            return _upscale(
                str(input or ""),
                str(output or ""),
                scale=scale,
                width=width,
                height=height,
                target_format=format,
                quality=quality,
                overwrite=bool(overwrite),
                task_id=task_id,
            )
        if chosen == "crop":
            return _crop(
                str(input or ""),
                str(output or ""),
                width=width,
                height=height,
                x=x,
                y=y,
                overwrite=bool(overwrite),
                task_id=task_id,
            )
        if chosen == "rotate":
            return _rotate(
                str(input or ""),
                str(output or ""),
                angle=angle,
                overwrite=bool(overwrite),
                task_id=task_id,
            )
        if chosen == "convert":
            return _convert(
                str(input or ""),
                str(output or ""),
                target_format=format,
                quality=quality,
                overwrite=bool(overwrite),
                task_id=task_id,
            )
        if chosen == "strip_metadata":
            return _strip_metadata(
                str(input or ""),
                str(output or ""),
                target_format=format,
                overwrite=bool(overwrite),
                task_id=task_id,
            )
        raise ImageToolError("action_invalid", action=chosen or "(пусто)", allowed=", ".join(ALL_ACTIONS))
    except ImageToolError as exc:
        return error_result(exc.code, detail=exc.detail, **exc.params)
    except Exception as exc:  # noqa: BLE001 - one boundary turns every failure into JSON
        return error_result("internal_error", detail=f"{type(exc).__name__}: {exc}")


# ── registration ────────────────────────────────────────────────────────────

_SCHEMA = {
    "name": "image_edit",
    "description": (
        "Edit a local image with macOS system tools (no API key, no extra "
        "dependency): resize width/height preserving the aspect ratio, upscale "
        "2–4× with a high-quality non-AI Lanczos-class filter via ImageIO/"
        "CoreGraphics, crop with an optional top-left offset, rotate 90/180/270, "
        "convert between jpeg/png/heic/tiff, strip EXIF/XMP/IPTC/ICC metadata "
        "(optionally converting to the output format at the same time), "
        "and read dimensions with action=info (probe is an alias and the answer "
        "says that info ran). The absolute output path and the "
        "real dimensions are returned. Every write requires a one-time Prism "
        "confirmation; replacing an existing file also needs overwrite=true."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": list(ALL_ACTIONS),
                "description": (
                    "Operation to run. info only reads metadata; probe is an "
                    "explicit alias: the answer reports action=info, "
                    "requested_action=probe and a note."
                ),
            },
            "input": {
                "type": "string",
                "description": (
                    "Source image path. A relative path is resolved from the user's "
                    "home folder (Downloads/IMG.jpg); an absolute path is used as is."
                ),
            },
            "output": {
                "type": "string",
                "description": (
                    "Result path (required for write actions). Relative paths are "
                    "resolved from the user's home folder; absolute paths are used "
                    "as is. The extension selects the format; strip_metadata may "
                    "change the format and also accepts .bmp (a container without "
                    "metadata, reported as such)."
                ),
            },
            "width": {"type": "integer", "minimum": 1, "maximum": 20000,
                      "description": "Target width for resize/upscale, or crop width."},
            "height": {"type": "integer", "minimum": 1, "maximum": 20000,
                       "description": "Target height for resize/upscale, or crop height."},
            "scale": {"type": "number", "minimum": 2, "maximum": 4,
                      "description": "Upscale factor (2–4×). Use alone or with width/height, not both."},
            "x": {"type": "integer", "description": "Crop left offset in pixels; centred when omitted."},
            "y": {"type": "integer", "description": "Crop top offset in pixels; centred when omitted."},
            "angle": {"type": "integer", "enum": [90, 180, 270], "description": "Clockwise rotation."},
            "format": {"type": "string", "enum": ["jpeg", "png", "heic", "tiff"],
                       "description": ("Target format for convert/upscale/strip_metadata; "
                                       "defaults to the output extension.")},
            "quality": {"type": "integer", "minimum": 1, "maximum": 100,
                        "description": "JPEG/HEIC encoding quality (upscale: JPEG only, default 92)."},
            "overwrite": {"type": "boolean", "default": False,
                          "description": "Allow replacing an existing file (still confirmation-gated)."},
        },
        "required": ["action"],
        "additionalProperties": False,
    },
}


def _handle_image_edit(args: dict[str, Any], **kwargs: Any) -> str:
    return image_edit_tool(
        args.get("action", ""),
        input=args.get("input"),
        output=args.get("output"),
        width=args.get("width"),
        height=args.get("height"),
        scale=args.get("scale"),
        x=args.get("x"),
        y=args.get("y"),
        angle=args.get("angle"),
        format=args.get("format"),
        quality=args.get("quality"),
        overwrite=bool(args.get("overwrite", False)),
        task_id=kwargs.get("task_id") or "default",
    )


registry.register(
    name="image_edit",
    toolset="prism_image_tools",
    schema=_SCHEMA,
    handler=_handle_image_edit,
    description="Resize, upscale (Lanczos), crop, rotate, convert and strip metadata from local images.",
    emoji="🖼️",
)


#: Focused entry point for the same engine: clients that only need a quality
#: enlargement can call ``image_upscale`` without learning the action switch.
_UPSCALE_SCHEMA = {
    "name": "image_upscale",
    "description": (
        "Enlarge a local PNG or JPEG 2–4× with a high-quality, non-AI "
        "Lanczos-class filter (ImageIO/CoreGraphics). Address the size with "
        "scale, or with width and/or height while preserving the aspect ratio. "
        "The absolute output path and the dimensions read back from the written "
        "file are returned. Every write requires a one-time Prism confirmation; "
        "an existing file also needs overwrite=true."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "input": {
                "type": "string",
                "description": "Source image path; a relative path starts at the user's home folder.",
            },
            "output": {
                "type": "string",
                "description": "Result path (.png or .jpg/.jpeg); a relative path starts at the user's home folder.",
            },
            "scale": {"type": "number", "minimum": 2, "maximum": 4,
                      "description": "Enlargement factor, 2–4×. Do not combine with width/height."},
            "width": {"type": "integer", "minimum": 1, "maximum": 20000,
                      "description": "Target width; the height follows the source aspect ratio."},
            "height": {"type": "integer", "minimum": 1, "maximum": 20000,
                       "description": "Target height; the width follows the source aspect ratio."},
            "format": {"type": "string", "enum": ["jpeg", "png"],
                       "description": "Output format; defaults to the output extension."},
            "quality": {"type": "integer", "minimum": 1, "maximum": 100,
                        "description": "JPEG quality, default 92; PNG ignores it."},
            "overwrite": {"type": "boolean", "default": False,
                          "description": "Allow replacing an existing file (still confirmation-gated)."},
        },
        "required": ["input", "output"],
        "additionalProperties": False,
    },
}


def image_upscale_tool(
    input: str,
    output: str,
    *,
    scale: Any = None,
    width: Any = None,
    height: Any = None,
    format: Any = None,
    quality: Any = None,
    overwrite: bool = False,
    task_id: str = "default",
) -> str:
    """Enlarge one image with the shared ImageIO/CoreGraphics engine."""
    return image_edit_tool(
        "upscale",
        input=input,
        output=output,
        scale=scale,
        width=width,
        height=height,
        format=format,
        quality=quality,
        overwrite=overwrite,
        task_id=task_id,
    )


def _handle_image_upscale(args: dict[str, Any], **kwargs: Any) -> str:
    return image_upscale_tool(
        str(args.get("input") or ""),
        str(args.get("output") or ""),
        scale=args.get("scale"),
        width=args.get("width"),
        height=args.get("height"),
        format=args.get("format"),
        quality=args.get("quality"),
        overwrite=bool(args.get("overwrite", False)),
        task_id=kwargs.get("task_id") or "default",
    )


registry.register(
    name="image_upscale",
    toolset="prism_image_tools",
    schema=_UPSCALE_SCHEMA,
    handler=_handle_image_upscale,
    description="Enlarge PNG/JPEG 2–4× with a high-quality non-AI Lanczos-class filter.",
    emoji="🔍",
)

__all__ = [
    "ALL_ACTIONS",
    "ImageToolError",
    "FORMAT_EXTENSIONS",
    "image_edit_tool",
    "image_info_tool",
    "image_upscale_tool",
    "read_properties",
    "run_sips",
    "sips_path",
    "_SCHEMA",
]
