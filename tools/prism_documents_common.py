"""Общие примитивы инструментов документов и данных Prism.

Модуль держит три вещи в одном месте, чтобы двенадцать инструментов не
расходились по языку и поведению:

* каталог русских сообщений и стабильных машинных кодов;
* разрешение путей внутри рабочей папки Prism (абсолютные пути на выходе);
* ленивую установку необязательных библиотек через ``tools.lazy_deps``
  (там же живёт кэш неудачных попыток) и единый запрос подтверждения
  на запись через существующий механизм ``request_prism_file_mutation_approval``.
"""

from __future__ import annotations

import functools
import importlib
import json
import logging
import threading
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

from prism_core.file_tool_errors import error_code
from tools.prism_workspace import (
    PrismWorkspaceScopeError,
    resolve_workspace_path,
    workspace_scope_root,
)

logger = logging.getLogger(__name__)

#: code -> русский шаблон.  Плейсхолдеры заполняются из полей ошибки.
DOCUMENT_TOOL_MESSAGES: dict[str, str] = {
    # Общие
    "document_tool_failed": "Не удалось выполнить операцию с документом",
    "document_internal_error": "Внутренняя ошибка инструмента документов",
    "invalid_argument": "Недопустимое значение параметра {name}: {detail}",
    "dependency_unavailable": "Не удалось подготовить библиотеки для {format}: {detail}",
    "dependency_import_failed": "Библиотека для {format} установлена, но не загрузилась: {detail}",
    # Пути и рабочая папка
    "workspace_unavailable": "Рабочая папка Prism не выбрана; операция с документом недоступна",
    "path_required": "Укажите путь к файлу",
    "path_invalid": "Не удалось разобрать путь: {path}",
    "path_outside_workspace": "Путь вне разрешённой области: {path}",
    "path_not_found": "Путь не существует: {path}",
    "file_not_found": "Файл не найден: {path}",
    "not_a_file": "Это не обычный файл: {path}",
    "not_a_directory": "Это не папка: {path}",
    "symlink_refused": "Символические ссылки не поддерживаются инструментами документов: {path}",
    "output_parent_missing": "Родительская папка не существует: {path}",
    "output_is_directory": "Нельзя записать файл поверх папки: {path}",
    "output_exists": "Файл уже существует, а перезапись запрещена: {path}",
    "write_failed": "Не удалось записать файл: {path}",
    "read_failed": "Не удалось прочитать файл: {path}",
    # Подтверждение
    "approval_denied": "Пользователь отклонил изменение файла; ничего не изменено",
    "approval_unavailable": "Запись заблокирована: механизм подтверждений Prism недоступен",
    "approval_wrong_surface": "Запись заблокирована: инструменты документов работают только в сеансе Prism",
    "approval_not_delivered": "Подтверждение не доставлено; файл не изменён",
    "approval_failed": "Запись заблокирована: не удалось завершить подтверждение",
    "approval_timeout": "Пользователь не ответил вовремя; действие отменено, изменений нет",
    # PDF
    "pdf_read_failed": "Не удалось прочитать PDF: {detail}",
    "pdf_encrypted": "PDF защищён паролем; чтение без пароля невозможно",
    "pdf_no_pages": "В PDF нет страниц",
    "pdf_page_range_invalid": "Недопустимый диапазон страниц: {pages}",
    "pdf_pages_required": "Для создания PDF нужен непустой список pages",
    "pdf_sources_required": "Для склейки PDF нужен непустой список sources",
    "pdf_write_failed": "Не удалось создать PDF: {detail}",
    "pdf_verify_failed": "PDF записан, но не открывается повторно",
    "pdf_font_unavailable": "Не найден шрифт с поддержкой кириллицы; PDF с таким текстом создать нельзя",
    "pdf_split_too_many": "Разбивка даст слишком много файлов: {count} (предел {limit})",
    "pdf_source_invalid": "Источник не является PDF: {path}",
    # DOCX
    "docx_read_failed": "Не удалось прочитать DOCX: {detail}",
    "docx_write_failed": "Не удалось создать DOCX: {detail}",
    "docx_blocks_required": "Для создания DOCX нужен непустой список blocks",
    "docx_block_invalid": "Блок №{index} недопустим: {detail}",
    "docx_format_unsupported": "Старый формат .doc не поддерживается; сохраните файл как .docx",
    "docx_verify_failed": "DOCX записан, но не открывается повторно",
    # XLSX
    "xlsx_read_failed": "Не удалось прочитать XLSX: {detail}",
    "xlsx_write_failed": "Не удалось создать XLSX: {detail}",
    "xlsx_sheets_required": "Для создания XLSX нужен непустой список sheets",
    "xlsx_sheet_invalid": "Лист №{index} недопустим: {detail}",
    "xlsx_sheet_not_found": "Лист не найден: {name}",
    "xlsx_cell_too_long": "Ячейка {cell} длиннее предела 32767 символов",
    "xlsx_verify_failed": "XLSX записан, но не открывается повторно",
    # Табличные данные
    "data_unsupported_format": "Формат данных не поддерживается: {format}; допустимы csv, tsv, json, xml",
    "data_read_failed": "Не удалось прочитать данные: {detail}",
    "data_encoding_unsupported": "Не удалось определить кодировку файла; нужен UTF-8 или Windows-1251",
    "data_rows_invalid": "Данные должны быть таблицей строк",
    "data_filter_invalid": "Фильтр №{index} недопустим: {detail}",
    "data_operator_invalid": "Неизвестная операция фильтра: {operator}",
    "data_column_not_found": "Столбец не найден: {column}",
    "data_aggregate_invalid": "Агрегат №{index} недопустим: {detail}",
    "data_aggregate_func_invalid": "Неизвестная агрегатная функция: {func}",
    "data_convert_failed": "Не удалось конвертировать данные: {detail}",
    "data_convert_verify_failed": "Файл записан, но не читается повторно",
    # SQLite
    "sqlite_db_not_found": "База SQLite не найдена: {path}",
    "sqlite_query_required": "Укажите непустой SQL-запрос",
    "sqlite_query_failed": "SQL-запрос не выполнен: {detail}",
    "sqlite_write_requires_approval": "Запрос изменяет базу; нужен allow_write=true и подтверждение",
    "sqlite_params_invalid": "Параметр params должен быть списком или объектом",
    "sqlite_too_many_statements": "За один вызов разрешён только один SQL-запрос",
    # Архивы
    "archive_not_found": "Архив не найден: {path}",
    "archive_unsupported": "Формат архива не поддерживается: {format}",
    "archive_read_failed": "Не удалось прочитать архив: {detail}",
    "archive_member_unsafe": "Архив содержит небезопасный путь: {name}",
    "archive_extract_requires_destination": "Для распаковки укажите папку destination",
    "archive_extract_failed": "Не удалось распаковать архив: {detail}",
    "archive_extract_unsupported": "Распаковка этого формата не поддерживается; доступен только просмотр",
    "archive_write_failed": "Не удалось создать архив: {detail}",
    "archive_sources_required": "Укажите непустой список sources",
    "archive_source_missing": "Источник не найден: {path}",
    "archive_output_inside_source": "Архив нельзя сохранить внутрь папки, которую он архивирует",
    "archive_verify_failed": "Архив записан, но не открывается повторно",
    "archive_7z_unavailable": "Для 7z нужен bsdtar, но он не найден в системе",
    # Сравнение
    "diff_paths_required": "Укажите оба пути: path_a и path_b",
    "diff_type_mismatch": "Нельзя сравнивать файл с папкой: {path_a} и {path_b}",
    "diff_failed": "Не удалось сравнить файлы: {detail}",
}

_MAX_PREVIEW_CHARS = 1800

#: feature -> человеческое имя формата для сообщений.
FEATURE_FORMATS: dict[str, str] = {
    "documents.pdf": "PDF",
    "documents.docx": "DOCX",
    "documents.xlsx": "XLSX",
}


class DocumentToolError(Exception):
    """Ошибка инструмента документов с русским текстом и машинным кодом."""

    def __init__(self, code: str, message: str | None = None, **params: Any) -> None:
        self.code = code
        self.params = dict(params)
        super().__init__(message or document_error_text(code, **params))


def document_error_text(code: str, **params: Any) -> str:
    """Отрисовать русское сообщение; неизвестный код деградирует без английского."""
    template = DOCUMENT_TOOL_MESSAGES.get(code, DOCUMENT_TOOL_MESSAGES["document_tool_failed"])
    try:
        return template.format(**params)
    except (KeyError, IndexError, ValueError):
        return template


def error_json(code: str, message: str | None = None, **extra: Any) -> str:
    """Единый JSON ошибки: русский ``error`` плюс стабильный ``code``."""
    payload: dict[str, Any] = {
        "success": False,
        "code": code,
        "error": message or document_error_text(code, **extra),
    }
    if extra.get("detail"):
        payload["detail"] = str(extra["detail"])
    return json.dumps(payload, ensure_ascii=False)


def ok_json(**payload: Any) -> str:
    """Единый JSON успеха; все пути в payload уже абсолютные."""
    return json.dumps({"success": True, **payload}, ensure_ascii=False, default=_json_default)


def _json_default(value: Any) -> Any:
    if hasattr(value, "isoformat"):
        try:
            return value.isoformat()
        except Exception:  # noqa: BLE001 - exotic date-like objects fall through
            return str(value)
    return str(value)


def document_tool(fn: Callable[..., str]) -> Callable[..., str]:
    """Обернуть обработчик: любое исключение становится JSON-ошибкой, не падением хода."""

    @functools.wraps(fn)
    def wrapper(*args: Any, **kwargs: Any) -> str:
        try:
            return fn(*args, **kwargs)
        except DocumentToolError as exc:
            return error_json(exc.code, str(exc), **exc.params)
        except PrismWorkspaceScopeError as exc:
            return error_json(getattr(exc, "code", "workspace_unavailable"), str(exc))
        except (OSError, ValueError) as exc:
            return error_json("document_tool_failed", detail=str(exc))
        except Exception as exc:  # noqa: BLE001 - a tool must never crash the turn
            logger.warning("Document tool %s failed (%s)", fn.__name__, type(exc).__name__)
            return error_json("document_internal_error", detail=type(exc).__name__)

    return wrapper


# ---------------------------------------------------------------------------
# Ленивые зависимости
# ---------------------------------------------------------------------------

_ensured_features: set[str] = set()
_ensured_lock = threading.Lock()


def ensure_feature(feature: str, *, refresh: bool = False) -> None:
    """Установить и импортировать зависимости формата один раз на процесс.

    ``tools.lazy_deps`` — единственная точка установки: он соблюдает
    ``security.allow_lazy_installs``, ставит пакеты в активное окружение и
    помнит недавние неудачи, чтобы повторный вызов не запускал pip заново.
    """
    if not refresh:
        with _ensured_lock:
            if feature in _ensured_features:
                return
    try:
        from tools import lazy_deps
    except Exception as exc:  # noqa: BLE001
        raise DocumentToolError(
            "dependency_unavailable",
            format=FEATURE_FORMATS.get(feature, feature),
            detail=str(exc),
        ) from exc
    try:
        lazy_deps.ensure(feature, prompt=False)
    except lazy_deps.FeatureUnavailable as exc:
        raise DocumentToolError(
            "dependency_unavailable",
            format=FEATURE_FORMATS.get(feature, feature),
            detail=exc.reason,
        ) from exc
    except Exception as exc:  # noqa: BLE001
        raise DocumentToolError(
            "dependency_unavailable",
            format=FEATURE_FORMATS.get(feature, feature),
            detail=str(exc),
        ) from exc
    with _ensured_lock:
        _ensured_features.add(feature)


def require_module(feature: str, module: str) -> Any:
    """Гарантировать зависимости и импортировать модуль; ошибка — по-русски."""
    ensure_feature(feature)
    try:
        return importlib.import_module(module)
    except ImportError as exc:
        raise DocumentToolError(
            "dependency_import_failed",
            format=FEATURE_FORMATS.get(feature, feature),
            detail=str(exc),
        ) from exc


def clear_ensured_cache() -> None:
    """Сбросить кэш успешных проверок (для тестов и переустановки)."""
    with _ensured_lock:
        _ensured_features.clear()


# ---------------------------------------------------------------------------
# Пути
# ---------------------------------------------------------------------------


def _candidate(path: str | Path, task_id: str) -> Path:
    raw = Path(str(path or "").strip()).expanduser()
    root = workspace_scope_root(task_id)
    if root is None:
        raise DocumentToolError("workspace_unavailable")
    return raw if raw.is_absolute() else root / raw


def resolve_input(path: str | Path, task_id: str) -> Path:
    """Разрешить существующий обычный файл внутри рабочей папки; вернуть абсолютный путь."""
    resolved = resolve_existing(path, task_id)
    if not resolved.is_file():
        raise DocumentToolError("not_a_file", path=str(resolved))
    return resolved


def resolve_existing(path: str | Path, task_id: str) -> Path:
    """Разрешить существующий путь (файл или папку) внутри рабочей папки."""
    raw_text = str(path or "").strip()
    if not raw_text:
        raise DocumentToolError("path_required")
    candidate = _candidate(raw_text, task_id)
    if candidate.is_symlink():
        raise DocumentToolError("symlink_refused", path=str(candidate))
    try:
        resolved = resolve_workspace_path(candidate, task_id)
    except PrismWorkspaceScopeError as exc:
        raise DocumentToolError(error_code(exc, "path_invalid"), str(exc)) from exc
    if not resolved.exists():
        raise DocumentToolError("path_not_found", path=str(resolved))
    return resolved


def resolve_new_directory(path: str | Path, task_id: str) -> Path:
    """Разрешить папку для распаковки: существующая папка или ещё не созданный путь."""
    raw_text = str(path or "").strip()
    if not raw_text:
        raise DocumentToolError("path_required")
    candidate = _candidate(raw_text, task_id)
    if candidate.is_symlink():
        raise DocumentToolError("symlink_refused", path=str(candidate))
    try:
        resolved = resolve_workspace_path(candidate, task_id)
    except PrismWorkspaceScopeError as exc:
        raise DocumentToolError(error_code(exc, "path_invalid"), str(exc)) from exc
    if resolved.exists():
        if not resolved.is_dir():
            raise DocumentToolError("not_a_directory", path=str(resolved))
        return resolved
    if not resolved.parent.exists():
        raise DocumentToolError("output_parent_missing", path=str(resolved.parent))
    if not resolved.parent.is_dir():
        raise DocumentToolError("not_a_directory", path=str(resolved.parent))
    return resolved


def resolve_input_directory(path: str | Path, task_id: str) -> Path:
    """Разрешить существующую папку внутри рабочей папки; вернуть абсолютный путь."""
    raw_text = str(path or "").strip()
    if not raw_text:
        raise DocumentToolError("path_required")
    candidate = _candidate(raw_text, task_id)
    if candidate.is_symlink():
        raise DocumentToolError("symlink_refused", path=str(candidate))
    try:
        resolved = resolve_workspace_path(candidate, task_id)
    except PrismWorkspaceScopeError as exc:
        raise DocumentToolError(error_code(exc, "path_invalid"), str(exc)) from exc
    if not resolved.exists():
        raise DocumentToolError("path_not_found", path=str(resolved))
    if not resolved.is_dir():
        raise DocumentToolError("not_a_directory", path=str(resolved))
    return resolved


def resolve_output(path: str | Path, task_id: str) -> Path:
    """Разрешить путь будущей записи: родитель существует, цель не папка, не symlink."""
    raw_text = str(path or "").strip()
    if not raw_text:
        raise DocumentToolError("path_required")
    candidate = _candidate(raw_text, task_id)
    if candidate.is_symlink():
        raise DocumentToolError("symlink_refused", path=str(candidate))
    try:
        resolved = resolve_workspace_path(candidate, task_id)
    except PrismWorkspaceScopeError as exc:
        raise DocumentToolError(error_code(exc, "path_invalid"), str(exc)) from exc
    if not resolved.parent.exists():
        raise DocumentToolError("output_parent_missing", path=str(resolved.parent))
    if not resolved.parent.is_dir():
        raise DocumentToolError("not_a_directory", path=str(resolved.parent))
    if resolved.exists() and resolved.is_dir():
        raise DocumentToolError("output_is_directory", path=str(resolved))
    return resolved


def parse_page_range(spec: str | None, total: int) -> list[int]:
    """Разобрать ``"1-3,7"``/``"4-"`` в 1-based номера страниц без повторов.

    Пустой ``spec`` означает все страницы. Номера за пределами документа,
    нулевая страница и обратный диапазон — ошибка ``pdf_page_range_invalid``.
    """
    if total <= 0:
        raise DocumentToolError("pdf_no_pages")
    if spec is None or not str(spec).strip():
        return list(range(1, total + 1))
    pages: list[int] = []
    for chunk in str(spec).split(","):
        part = chunk.strip()
        if not part:
            continue
        try:
            if "-" in part:
                start_text, end_text = part.split("-", 1)
                start = int(start_text) if start_text.strip() else 1
                end = int(end_text) if end_text.strip() else total
            else:
                start = end = int(part)
        except ValueError as exc:
            raise DocumentToolError("pdf_page_range_invalid", pages=part) from exc
        if start < 1 or end < start or end > total:
            raise DocumentToolError("pdf_page_range_invalid", pages=part)
        pages.extend(number for number in range(start, end + 1) if number not in pages)
    if not pages:
        raise DocumentToolError("pdf_page_range_invalid", pages=str(spec))
    return pages


# ---------------------------------------------------------------------------
# Подтверждение записи
# ---------------------------------------------------------------------------


def request_write_approval(
    tool_name: str,
    paths: Sequence[str | Path],
    *,
    task_id: str,
    preview: str = "",
) -> None:
    """Запросить одноразовое подтверждение через существующий Prism-механизм.

    Возвращает ``None`` только когда пользователь подтвердил.  Любой отказ
    превращается в :class:`DocumentToolError` с кодом из моста подтверждений.
    """
    try:
        from tools.prism_local_tools import request_prism_file_mutation_approval
    except Exception as exc:  # noqa: BLE001
        raise DocumentToolError("approval_unavailable", detail=str(exc)) from exc
    preview_text = (preview or "")[:_MAX_PREVIEW_CHARS]
    blocked = request_prism_file_mutation_approval(
        tool_name,
        [str(Path(item)) for item in paths],
        task_id=task_id,
        preview=preview_text,
    )
    if blocked:
        raise DocumentToolError(getattr(blocked, "code", "approval_denied"), str(blocked))


def preview_lines(lines: Iterable[str], *, limit: int = 12) -> str:
    """Короткий предпросмотр для карточки подтверждения."""
    collected = [line for line in lines if line]
    head = collected[:limit]
    suffix = f"\n… ещё {len(collected) - len(head)} строк" if len(collected) > len(head) else ""
    return "\n".join(head) + suffix


def human_size(size: int) -> str:
    """Размер по-человечески для предпросмотра."""
    value = float(max(0, int(size)))
    for unit in ("Б", "КБ", "МБ", "ГБ"):
        if value < 1024 or unit == "ГБ":
            return f"{value:.0f} {unit}" if unit == "Б" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} ГБ"


def json_safe(value: Any) -> Any:
    """Привести значение ячейки к JSON-совместимому виду."""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return _json_default(value)


def file_sha256(path: Path) -> str:
    """SHA-256 файла; используется для честного сообщения об ошибке после записи."""
    import hashlib

    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(65536):
            digest.update(chunk)
    return digest.hexdigest()
