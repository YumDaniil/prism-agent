"""Prism keyless OCR and background removal through Apple's Vision framework.

Both tools run a tiny Swift helper (``PrismVision``) that ships inside the app
bundle at ``Contents/Resources/PrismVision``.  There is no pip dependency and no
network call: ``VNRecognizeTextRequest`` reads PDF/PNG/JPEG pages and
``VNGenerateForegroundInstanceMaskRequest`` cuts a subject out of a photo.

Shared rules:

* the helper is always executed as an argv list with ``shell=False`` — a
  filename can never become a shell word;
* the helper prints exactly one JSON object on stdout, success or failure, and
  its process exit code names the failure class (see ``main.swift``);
* input and output paths go through the Prism workspace grant, exactly like the
  image and media tools;
* ``image_remove_background`` writes to a sibling temp file, verifies the PNG's
  alpha channel with ``sips`` and only then atomically replaces the destination;
  every write asks for a one-time Prism confirmation;
* errors are ``{"ok": false, "error": <русский текст>, "code": <machine code>}``.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any, Iterable

from tools.prism_workspace import (
    PrismWorkspaceScopeError,
    resolve_workspace_path,
    workspace_scope_root,
)
from tools.registry import registry

HELPER_NAME = "PrismVision"
DEFAULT_TIMEOUT = 300.0
MAX_TIMEOUT = 600.0
MAX_PAGES = 50
MAX_TEXT_CHARS = 2_000_000
MAX_DETAIL_CHARS = 2000
DEFAULT_LANGUAGES = ("ru-RU", "en-US")

SUPPORTED_INPUT_EXTENSIONS = frozenset({
    ".pdf", ".png", ".jpg", ".jpeg", ".heic", ".heif", ".tif", ".tiff", ".bmp", ".webp",
})
SUPPORTED_OUTPUT_EXTENSIONS = frozenset({".png"})

#: macOS language tags: ``ru-RU``, ``en-US``, ``zh-Hans``, ``ars-SA``.
_LANGUAGE_RE = re.compile(r"^[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})?$")

MESSAGES: dict[str, str] = {
    # Общее
    "internal_error": "Внутренняя ошибка Vision-инструмента; действие не выполнено",
    "workspace_unavailable": "Рабочая папка Prism не выбрана; Vision-инструменты недоступны",
    "path_required": "Укажите путь к файлу",
    "path_not_found": "Файл не найден: {path}",
    "not_a_file": "Путь указывает не на файл: {path}",
    "path_outside_workspace": "Путь вне разрешённой области: {path}",
    "path_resolve_failed": "Не удалось безопасно разобрать путь: {path}",
    "unsupported_input": (
        "Формат «{extension}» не поддерживается. Допустимо: {allowed}"
    ),
    "input_unreadable": "Не удалось прочитать файл: {path}",
    "invalid_arguments": "Некорректный параметр: {detail}",
    "page_invalid": "Некорректный номер страницы: {detail}",
    "box_invalid": "Некорректный бокс: {detail}",
    "unsupported_language": "Язык распознавания не поддерживается: {detail}",
    # Помощник Vision
    "vision_helper_missing": (
        "Системный помощник Prism Vision не найден. Пересоберите приложение Prism "
        "(helper PrismVision собирается в Contents/Resources) или задайте "
        "переменную PRISM_VISION_HELPER"
    ),
    "vision_helper_failed": "Помощник Prism Vision вернул некорректный ответ: {detail}",
    "vision_timeout": "Vision-операция не завершилась за {seconds} с; действие прервано",
    "vision_failed": "Vision не смог обработать файл: {detail}",
    "unsupported_os": "Функция доступна только в macOS 14 или новее",
    "no_foreground": "Vision не нашёл объект переднего плана на изображении",
    # Запись результата
    "output_required": "Укажите путь для сохранения результата (output)",
    "output_parent_missing": "Папка для результата не существует: {path}",
    "output_is_directory": "Путь результата указывает на папку: {path}",
    "output_exists": (
        "Файл уже существует: {path}. Передайте overwrite=true, чтобы перезаписать его "
        "после подтверждения"
    ),
    "output_extension_unsupported": (
        "Формат результата «{extension}» не поддерживается; используйте .png"
    ),
    "symlink_refused": "Запись в символическую ссылку запрещена: {path}",
    "output_empty": "Помощник не создал файл результата",
    "output_unreadable": "Результат не читается как PNG; файл не записан",
    "output_without_alpha": "В результате нет альфа-канала; файл не записан",
    "write_failed": "Не удалось сохранить результат: {path}",
    "sips_missing": "Системный инструмент sips не найден; проверить PNG невозможно",
    # Подтверждение
    "approval_denied": "Пользователь запретил запись файла; ничего не изменено",
    "approval_timeout": "Пользователь не ответил вовремя; запись отменена",
    "approval_not_delivered": "Подтверждение записи не доставлено; ничего не изменено",
    "approval_unavailable": "Запись заблокирована: подтверждение Prism недоступно",
}

#: Helper exit code -> tool error code.  ``write_failed``/``output_*`` stay
#: distinct so the caller can tell "no subject" from "disk is read-only".
_HELPER_CODE_MAP = {
    "usage": "invalid_arguments",
    "input_not_found": "path_not_found",
    "input_unreadable": "input_unreadable",
    "unsupported_input": "unsupported_input",
    "unsupported_language": "unsupported_language",
    "page_invalid": "page_invalid",
    "box_invalid": "box_invalid",
    "vision_failed": "vision_failed",
    "no_foreground": "no_foreground",
    "output_exists": "output_exists",
    "output_parent_missing": "output_parent_missing",
    "write_failed": "write_failed",
    "unsupported_os": "unsupported_os",
    "internal_error": "internal_error",
}


class VisionToolError(Exception):
    """A stable code plus Russian text and the fields it interpolates."""

    def __init__(self, code: str, *, detail: str | None = None, **params: Any) -> None:
        self.code = code
        self.detail = detail or ""
        self.params = params
        super().__init__(self.detail or code)


def _bounded(text: str, limit: int = MAX_DETAIL_CHARS) -> str:
    value = str(text or "").strip()
    return value if len(value) <= limit else value[-limit:]


def error_text(code: str, *, detail: str | None = None, **fields: Any) -> str:
    template = MESSAGES.get(code) or MESSAGES["internal_error"]
    values = {key: value for key, value in fields.items() if value is not None}
    if detail:
        values.setdefault("detail", detail)
    try:
        return template.format(**values)
    except (KeyError, IndexError):
        return template


def error_result(code: str, *, detail: str | None = None, **fields: Any) -> str:
    bounded = _bounded(detail or "")
    payload: dict[str, Any] = {
        "ok": False,
        "error": error_text(code, detail=bounded or None, **fields),
        "code": code,
    }
    if bounded:
        payload["detail"] = bounded
    for key, value in fields.items():
        payload.setdefault(key, value)
    return json.dumps(payload, ensure_ascii=False)


def ok_result(**payload: Any) -> str:
    return json.dumps({"ok": True, **payload}, ensure_ascii=False)


# ── helper discovery ────────────────────────────────────────────────────────


def _helper_candidates() -> Iterable[Path]:
    """Places the helper may live, bundle first.

    In a Prism bundle the interpreter is ``Contents/Resources/PrismRuntime/
    Python/bin/python3.11`` and this module is ``Contents/Resources/Source/
    tools/prism_vision_tools.py``; both resolve ``Contents/Resources`` within
    four parents.  The source checkout keeps a development copy under
    ``apps/macos/build`` for manual runs.
    """
    executable = Path(sys_executable()).resolve()
    for parent in list(executable.parents)[:5]:
        yield parent / HELPER_NAME
    module = Path(__file__).resolve()
    for parent in list(module.parents)[:4]:
        yield parent / HELPER_NAME
    yield Path(sys_prefix()).resolve().parent / HELPER_NAME
    repository = module.parents[1]
    yield repository / "apps" / "macos" / "build" / HELPER_NAME


def sys_executable() -> str:
    """Seam for tests; the helper sits next to the bundled interpreter's Resources."""
    return sys.executable


def sys_prefix() -> str:
    """Seam for tests; a bundle's ``sys.prefix`` is ``.../PrismRuntime/Python``."""
    return sys.prefix


def vision_helper_path() -> str:
    """Absolute path to ``PrismVision``; raises ``vision_helper_missing``."""
    override = str(os.environ.get("PRISM_VISION_HELPER") or "").strip()
    if override:
        candidate = Path(override).expanduser()
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
        raise VisionToolError(
            "vision_helper_missing",
            detail=f"PRISM_VISION_HELPER указывает на недоступный файл: {candidate}",
        )
    for candidate in _helper_candidates():
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    found = shutil.which(HELPER_NAME)
    if found:
        return found
    raise VisionToolError("vision_helper_missing")


# ── helper execution ────────────────────────────────────────────────────────


def _parse_helper_json(stdout: str) -> dict[str, Any] | None:
    text = str(stdout or "").strip()
    if not text:
        return None
    try:
        value = json.loads(text)
    except ValueError:
        # A crash report or a stray warning before the JSON: keep the last object.
        start = text.rfind("{")
        if start < 0:
            return None
        try:
            value = json.loads(text[start:])
        except ValueError:
            return None
    return value if isinstance(value, dict) else None


def run_vision_helper(arguments: list[str], *, timeout: float = DEFAULT_TIMEOUT) -> dict[str, Any]:
    """Run one helper argv list and return its JSON object.

    ``shell=False`` is explicit: filenames may contain spaces, quotes or ``;``.
    """
    helper = vision_helper_path()
    seconds = max(1.0, min(float(timeout), MAX_TIMEOUT))
    try:
        proc = subprocess.run(
            [helper, *arguments],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=seconds,
            check=False,
        )
    except FileNotFoundError as exc:
        raise VisionToolError("vision_helper_missing", detail=str(exc)) from exc
    except PermissionError as exc:
        raise VisionToolError("vision_helper_missing", detail=str(exc)) from exc
    except subprocess.TimeoutExpired as exc:
        raise VisionToolError("vision_timeout", seconds=int(seconds)) from exc

    payload = _parse_helper_json(proc.stdout)
    if proc.returncode != 0:
        helper_code = str((payload or {}).get("code") or "").strip()
        detail = str((payload or {}).get("error") or proc.stderr or "").strip()
        code = _HELPER_CODE_MAP.get(helper_code, "vision_failed")
        raise VisionToolError(code, detail=_bounded(detail) or helper_code, helper_code=helper_code)
    if payload is None:
        detail = (proc.stderr or proc.stdout or "").strip()[-MAX_DETAIL_CHARS:]
        raise VisionToolError("vision_helper_failed", detail=detail or "пустой ответ")
    if payload.get("ok") is False:
        helper_code = str(payload.get("code") or "").strip()
        code = _HELPER_CODE_MAP.get(helper_code, "vision_failed")
        raise VisionToolError(
            code,
            detail=_bounded(str(payload.get("error") or "")),
            helper_code=helper_code,
        )
    return payload


# ── paths ───────────────────────────────────────────────────────────────────


def _home_directory() -> Path:
    """Base for relative paths; a test seam, like the image and media tools."""
    return Path.home()


def _local_candidate(path: str | Path) -> Path:
    raw = Path(str(path or "").strip()).expanduser()
    return raw if raw.is_absolute() else _home_directory() / raw


def _resolve_input(path: str | Path, task_id: str) -> Path:
    if workspace_scope_root(task_id) is None:
        raise VisionToolError("workspace_unavailable")
    raw = str(path or "").strip()
    if not raw:
        raise VisionToolError("path_required")
    try:
        resolved = resolve_workspace_path(_local_candidate(raw), task_id)
    except PrismWorkspaceScopeError as exc:
        raise VisionToolError("path_outside_workspace", path=raw, detail=str(exc)) from exc
    if not resolved.exists():
        raise VisionToolError("path_not_found", path=raw)
    if not resolved.is_file():
        raise VisionToolError("not_a_file", path=raw)
    return resolved


def _resolve_output(path: str | Path, task_id: str) -> Path:
    if workspace_scope_root(task_id) is None:
        raise VisionToolError("workspace_unavailable")
    raw = str(path or "").strip()
    if not raw:
        raise VisionToolError("output_required")
    candidate = _local_candidate(raw)
    if candidate.is_symlink():
        raise VisionToolError("symlink_refused", path=raw)
    try:
        resolved = resolve_workspace_path(candidate, task_id)
    except PrismWorkspaceScopeError as exc:
        raise VisionToolError("path_outside_workspace", path=raw, detail=str(exc)) from exc
    if not resolved.parent.exists() or not resolved.parent.is_dir():
        raise VisionToolError("output_parent_missing", path=str(resolved.parent))
    if resolved.exists() and resolved.is_dir():
        raise VisionToolError("output_is_directory", path=raw)
    return resolved


def _require_supported_input(path: Path) -> None:
    extension = path.suffix.lower()
    if extension not in SUPPORTED_INPUT_EXTENSIONS:
        raise VisionToolError(
            "unsupported_input",
            extension=extension or "(без расширения)",
            allowed=", ".join(sorted(SUPPORTED_INPUT_EXTENSIONS)),
        )


# ── argument normalisation ──────────────────────────────────────────────────


def _normalise_pages(value: Any) -> str | None:
    """Accept ``2``, ``"1-3,5"`` or ``[1, 2, 3]`` and return the helper's spec."""
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise VisionToolError("page_invalid", detail="страница должна быть числом")
    if isinstance(value, int):
        if value < 1:
            raise VisionToolError("page_invalid", detail=str(value))
        return str(value)
    if isinstance(value, str):
        text = value.strip()
        if not text or text.lower() == "all":
            return None
        return text
    if isinstance(value, (list, tuple)):
        items: list[str] = []
        for item in value:
            items.append(_normalise_pages(item) or "")
        return ",".join(item for item in items if item) or None
    raise VisionToolError("page_invalid", detail=repr(value))


def _normalise_boxes(value: Any) -> list[tuple[int, int, int, int]]:
    """Accept ``[x, y, w, h]`` or ``{"x":..,"y":..,"width":..,"height":..}``."""
    if value is None or value == []:
        return []
    if not isinstance(value, (list, tuple)):
        raise VisionToolError("box_invalid", detail="ожидался массив боксов")
    boxes: list[tuple[int, int, int, int]] = []
    for entry in value:
        try:
            if isinstance(entry, dict):
                numbers = (entry["x"], entry["y"], entry["width"], entry["height"])
            elif isinstance(entry, (list, tuple)) and len(entry) == 4:
                numbers = tuple(entry)
            else:
                raise KeyError("shape")
            x, y, width, height = (int(number) for number in numbers)
        except (KeyError, TypeError, ValueError):
            raise VisionToolError(
                "box_invalid",
                detail="бокс должен быть [x, y, width, height] или объектом с этими полями",
            ) from None
        if x < 0 or y < 0 or width <= 0 or height <= 0:
            raise VisionToolError(
                "box_invalid",
                detail=f"x={x}, y={y}, width={width}, height={height}",
            )
        boxes.append((x, y, width, height))
    return boxes


def _normalise_languages(value: Any) -> list[str]:
    if value is None or value == "":
        return list(DEFAULT_LANGUAGES)
    if isinstance(value, str):
        items = [part.strip() for part in value.split(",")]
    elif isinstance(value, (list, tuple)):
        items = [str(part).strip() for part in value]
    else:
        raise VisionToolError("invalid_arguments", detail="languages должен быть списком")
    languages = [item for item in items if item]
    if not languages:
        return list(DEFAULT_LANGUAGES)
    for language in languages:
        if not _LANGUAGE_RE.match(language):
            raise VisionToolError("invalid_arguments", detail=f"язык «{language}»")
    return languages


def _bounded_int(value: Any, *, field: str, minimum: int, maximum: int, default: int) -> int:
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        raise VisionToolError("invalid_arguments", detail=f"{field} должен быть целым числом")
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise VisionToolError("invalid_arguments", detail=f"{field} должен быть целым числом") from None
    if number < minimum or number > maximum:
        raise VisionToolError(
            "invalid_arguments",
            detail=f"{field} должен быть от {minimum} до {maximum}",
        )
    return number


# ── pdf_ocr ─────────────────────────────────────────────────────────────────


def pdf_ocr_tool(
    input: str,
    pages: Any = None,
    boxes: Any = None,
    languages: Any = None,
    fast: bool = False,
    dpi: Any = None,
    max_pages: Any = None,
    task_id: str = "default",
) -> str:
    """Recognise text in a PDF or image; returns page text, lines and boxes."""
    try:
        source = _resolve_input(input, task_id)
        _require_supported_input(source)
        page_spec = _normalise_pages(pages)
        box_list = _normalise_boxes(boxes)
        language_list = _normalise_languages(languages)
        dpi_value = _bounded_int(dpi, field="dpi", minimum=72, maximum=400, default=200)
        page_limit = _bounded_int(max_pages, field="max_pages", minimum=1, maximum=MAX_PAGES, default=MAX_PAGES)

        arguments = [
            "ocr",
            "--input", str(source),
            "--languages", ",".join(language_list),
            "--dpi", str(dpi_value),
            "--max-pages", str(page_limit),
        ]
        if page_spec:
            arguments += ["--pages", page_spec]
        for x, y, width, height in box_list:
            arguments += ["--box", f"{x},{y},{width},{height}"]
        if fast:
            arguments.append("--fast")

        payload = run_vision_helper(arguments, timeout=DEFAULT_TIMEOUT)
        text = str(payload.get("text") or "")
        if len(text) > MAX_TEXT_CHARS:
            text = text[:MAX_TEXT_CHARS]
            payload["text_truncated"] = True
        payload["text"] = text
        payload["ok"] = True
        payload["engine"] = "Apple Vision (VNRecognizeTextRequest)"
        payload["verification"] = {
            "verified": True,
            "source": "vision",
            "pages_processed": int(payload.get("pages_processed") or 0),
        }
        return json.dumps(payload, ensure_ascii=False)
    except VisionToolError as exc:
        return error_result(exc.code, detail=exc.detail, **exc.params)
    except Exception as exc:  # noqa: BLE001 - one boundary turns every failure into JSON
        return error_result("internal_error", detail=f"{type(exc).__name__}: {exc}")


# ── image_remove_background ─────────────────────────────────────────────────


def _approve_write(tool_name: str, arguments: dict[str, Any], *, output: Path, description: str) -> str:
    """Ask the live Prism window before writing; fails closed."""
    try:
        from tools.prism_action_approval import request_prism_action_approval_outcome
    except Exception as exc:  # noqa: BLE001 - a missing approval stack must block
        raise VisionToolError("approval_unavailable", detail=str(exc)) from exc
    try:
        blocked, auto_approved = request_prism_action_approval_outcome(
            tool_name, arguments, description=description, subject=f"запись {output.name}"
        )
    except Exception as exc:  # noqa: BLE001
        raise VisionToolError("approval_unavailable", detail=str(exc)) from exc
    if blocked:
        raise VisionToolError(_approval_code(blocked), detail=str(blocked))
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


def _discard(path: Path) -> None:
    try:
        path.unlink()
    except OSError:
        pass


def _sips_path() -> str:
    override = str(os.environ.get("PRISM_SIPS") or "").strip()
    if override:
        candidate = Path(override).expanduser()
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
        raise VisionToolError("sips_missing")
    found = shutil.which("sips") or ("/usr/bin/sips" if Path("/usr/bin/sips").is_file() else "")
    if not found:
        raise VisionToolError("sips_missing")
    return found


def _probe_png(path: Path) -> dict[str, Any]:
    """Read pixel size and alpha presence back from the produced file."""
    try:
        proc = subprocess.run(
            [_sips_path(), "-g", "pixelWidth", "-g", "pixelHeight", "-g", "hasAlpha", "-g", "format", str(path)],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise VisionToolError("output_unreadable", detail=str(exc)) from exc
    values: dict[str, str] = {}
    for line in (proc.stdout or "").splitlines():
        if ":" in line:
            key, _, value = line.partition(":")
            values[key.strip()] = value.strip()
    try:
        width = int(float(values.get("pixelWidth", "")))
        height = int(float(values.get("pixelHeight", "")))
    except (TypeError, ValueError):
        raise VisionToolError("output_unreadable", detail=(proc.stderr or "").strip()) from None
    if proc.returncode != 0 or width <= 0 or height <= 0:
        raise VisionToolError("output_unreadable", detail=(proc.stderr or "").strip())
    image_format = (values.get("format") or "").strip().lower()
    if image_format != "png":
        raise VisionToolError("output_unreadable", detail=f"формат результата: {image_format or 'неизвестен'}")
    return {
        "width": width,
        "height": height,
        "format": image_format,
        "has_alpha": (values.get("hasAlpha") or "").strip().lower() == "yes",
    }


def image_remove_background_tool(
    input: str,
    output: str,
    overwrite: bool = False,
    task_id: str = "default",
) -> str:
    """Cut the foreground subject out of an image and write a transparent PNG."""
    try:
        source = _resolve_input(input, task_id)
        _require_supported_input(source)
        extension = source.suffix.lower()
        if extension == ".pdf":
            raise VisionToolError(
                "unsupported_input",
                extension=".pdf",
                allowed=", ".join(sorted(SUPPORTED_INPUT_EXTENSIONS - {".pdf"})),
            )
        destination = _resolve_output(output, task_id)
        if destination.suffix.lower() not in SUPPORTED_OUTPUT_EXTENSIONS:
            raise VisionToolError(
                "output_extension_unsupported",
                extension=destination.suffix.lower() or "(без расширения)",
            )
        if (destination.exists() or destination == source) and not overwrite:
            raise VisionToolError("output_exists", path=str(destination))

        approval = _approve_write(
            "image_remove_background",
            {
                "input": str(source),
                "output": str(destination),
                "overwrite": bool(overwrite),
            },
            output=destination,
            description=(
                f"Удалить фон у изображения «{source.name}» и сохранить PNG с прозрачностью: "
                f"{destination.name}."
            ),
        )

        temp = destination.parent / (
            f".{destination.stem}.prism-vision-{uuid.uuid4().hex[:10]}{destination.suffix}"
        )
        try:
            payload = run_vision_helper(
                ["cutout", "--input", str(source), "--output", str(temp)],
                timeout=DEFAULT_TIMEOUT,
            )
            if not temp.exists() or temp.stat().st_size <= 0:
                raise VisionToolError("output_empty")
            properties = _probe_png(temp)
            if not properties["has_alpha"]:
                raise VisionToolError("output_without_alpha")
            try:
                os.replace(temp, destination)
            except OSError as exc:
                raise VisionToolError("write_failed", path=str(destination), detail=str(exc)) from exc
        finally:
            if temp.exists():
                _discard(temp)

        return ok_result(
            action="remove_background",
            path=str(destination),
            output=str(destination),
            input=str(source),
            width=properties["width"],
            height=properties["height"],
            format="png",
            bytes=destination.stat().st_size,
            instances=int(payload.get("instances") or 0),
            subject_coverage=payload.get("subject_coverage"),
            approval=approval,
            engine="Apple Vision (VNGenerateForegroundInstanceMaskRequest)",
            verification={
                "verified": True,
                "source": "sips",
                "has_alpha": True,
                "width": properties["width"],
                "height": properties["height"],
            },
        )
    except VisionToolError as exc:
        return error_result(exc.code, detail=exc.detail, **exc.params)
    except Exception as exc:  # noqa: BLE001 - one boundary turns every failure into JSON
        return error_result("internal_error", detail=f"{type(exc).__name__}: {exc}")


# ── registration ────────────────────────────────────────────────────────────

PDF_OCR_SCHEMA = {
    "name": "pdf_ocr",
    "description": (
        "Extract text from a local PDF, PNG or JPEG with Apple's Vision OCR "
        "(no API key, no pip dependency; ru-RU and en-US by default, accurate "
        "recognition). Returns the text of each page plus every recognised line "
        "with a confidence and a pixel bounding box in the rendered page's "
        "coordinates (the reported width/height). PDFs are rasterised at 200 "
        "DPI by default (72-400); without pages the first 50 are read and "
        "pages_truncated=true says more remain. Use pages to read a subset "
        "(\"1-3,5\") and boxes with [x, y, width, height] pixel rectangles to OCR "
        "only part of a page — for example a scanned table cell or a screenshot "
        "region."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "input": {
                "type": "string",
                "description": (
                    "PDF or image path. A relative path starts at the user's home "
                    "folder; an absolute path is used as is."
                ),
            },
            "pages": {
                "description": (
                    "PDF pages to read: a 1-based number, a range string like "
                    "\"1-3,5\", or an array of numbers. Omit for every page."
                ),
                "anyOf": [
                    {"type": "integer", "minimum": 1},
                    {"type": "string"},
                    {"type": "array", "items": {"type": "integer", "minimum": 1}},
                ],
            },
            "boxes": {
                "type": "array",
                "description": (
                    "Pixel rectangles to restrict recognition to, top-left origin, "
                    "as [x, y, width, height] or {x, y, width, height}. Applies to "
                    "every selected page. The crop is padded slightly for context, "
                    "then only lines centred in the box are returned; boxes outside "
                    "the page are rejected."
                ),
                "items": {
                    "oneOf": [
                        {
                            "type": "array",
                            "items": {"type": "integer"},
                            "minItems": 4,
                            "maxItems": 4,
                        },
                        {
                            "type": "object",
                            "properties": {
                                "x": {"type": "integer"},
                                "y": {"type": "integer"},
                                "width": {"type": "integer"},
                                "height": {"type": "integer"},
                            },
                            "required": ["x", "y", "width", "height"],
                        },
                    ]
                },
            },
            "languages": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Recognition languages, default [\"ru-RU\", \"en-US\"].",
            },
            "fast": {
                "type": "boolean",
                "default": False,
                "description": "Use the fast recognition level (lower accuracy).",
            },
            "dpi": {
                "type": "integer",
                "minimum": 72,
                "maximum": 400,
                "default": 200,
                "description": "PDF rasterisation DPI; higher is slower and sharper.",
            },
            "max_pages": {
                "type": "integer",
                "minimum": 1,
                "maximum": MAX_PAGES,
                "default": MAX_PAGES,
                "description": "Hard cap on pages processed in one call.",
            },
        },
        "required": ["input"],
        "additionalProperties": False,
    },
}

REMOVE_BACKGROUND_SCHEMA = {
    "name": "image_remove_background",
    "description": (
        "Remove the background from a local photo with Apple's Vision foreground "
        "mask (no API key, no pip dependency) and write a PNG with real alpha "
        "transparency. The full image size is preserved, the detected subject "
        "stays sharp, and the result is verified with sips before it replaces the "
        "destination. An image without a clear subject returns no_foreground "
        "instead of a blank PNG. Every write requires a one-time Prism "
        "confirmation; replacing an existing file also needs overwrite=true."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "input": {
                "type": "string",
                "description": (
                    "Source photo path. A relative path starts at the user's home "
                    "folder; an absolute path is used as is. PDF is not accepted."
                ),
            },
            "output": {
                "type": "string",
                "description": (
                    "Destination .png path. Relative paths start at the user's home "
                    "folder; the parent folder must already exist."
                ),
            },
            "overwrite": {
                "type": "boolean",
                "default": False,
                "description": "Allow replacing an existing file (still confirmation-gated).",
            },
        },
        "required": ["input", "output"],
        "additionalProperties": False,
    },
}


def _handle_pdf_ocr(args: dict[str, Any], **kwargs: Any) -> str:
    return pdf_ocr_tool(
        str(args.get("input") or ""),
        pages=args.get("pages"),
        boxes=args.get("boxes"),
        languages=args.get("languages"),
        fast=bool(args.get("fast", False)),
        dpi=args.get("dpi"),
        max_pages=args.get("max_pages"),
        task_id=kwargs.get("task_id") or "default",
    )


def _handle_remove_background(args: dict[str, Any], **kwargs: Any) -> str:
    return image_remove_background_tool(
        str(args.get("input") or ""),
        str(args.get("output") or ""),
        overwrite=bool(args.get("overwrite", False)),
        task_id=kwargs.get("task_id") or "default",
    )


registry.register(
    name="pdf_ocr",
    toolset="documents_read",
    schema=PDF_OCR_SCHEMA,
    handler=_handle_pdf_ocr,
    description="Extract text and line boxes from PDF/PNG/JPEG with Apple Vision OCR.",
    emoji="🔎",
    max_result_size_chars=200_000,
)

registry.register(
    name="image_remove_background",
    toolset="prism_image_tools",
    schema=REMOVE_BACKGROUND_SCHEMA,
    handler=_handle_remove_background,
    description="Cut a photo's subject out with Apple Vision and save a transparent PNG.",
    emoji="✂️",
)

__all__ = [
    "DEFAULT_LANGUAGES",
    "MAX_PAGES",
    "SUPPORTED_INPUT_EXTENSIONS",
    "VisionToolError",
    "image_remove_background_tool",
    "pdf_ocr_tool",
    "run_vision_helper",
    "vision_helper_path",
]
