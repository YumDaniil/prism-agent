"""Табличные данные, SQLite, архивы и сравнение файлов для Prism.

Только стандартная библиотека: CSV/TSV/JSON/XML, sqlite3, zipfile/tarfile,
difflib.  7z читается и создаётся через системный ``bsdtar``.  Все записи
проходят через общий запрос подтверждения Prism, все пути на выходе —
абсолютные.
"""

from __future__ import annotations

import base64
import csv
import difflib
import hashlib
import io
import json
import logging
import os
import re
import shutil
import stat
import subprocess
import tarfile
import zipfile
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import quote
from xml.etree import ElementTree

from tools import prism_documents_common as common
from tools.prism_documents_common import (
    DocumentToolError,
    document_tool,
    ok_json,
    preview_lines,
    resolve_existing,
    resolve_input,
    resolve_new_directory,
    resolve_output,
)
from tools.registry import registry

logger = logging.getLogger(__name__)

_TABULAR_FORMATS = {"csv", "tsv", "json", "xml"}
_MAX_DATA_ROWS = 100_000
_MAX_DIFF_LINES = 500
_MAX_ARCHIVE_ENTRIES = 5000


# ---------------------------------------------------------------------------
# Чтение табличных данных
# ---------------------------------------------------------------------------


def _read_text(path: Path) -> str:
    """UTF-8 (с BOM) или Windows-1251; иначе честная ошибка про кодировку."""
    for encoding in ("utf-8-sig", "cp1251"):
        try:
            return path.read_text(encoding=encoding)
        except UnicodeDecodeError:
            continue
        except OSError as exc:
            raise DocumentToolError("read_failed", path=str(path), detail=str(exc)) from exc
    raise DocumentToolError("data_encoding_unsupported")


def _format_of(path: Path, explicit: str | None = None) -> str:
    value = (explicit or path.suffix.lstrip(".")).strip().lower()
    if value == "txt":
        value = "csv"
    if value not in _TABULAR_FORMATS:
        raise DocumentToolError("data_unsupported_format", format=value or "без расширения")
    return value


def _unique_columns(raw: Iterable[Any]) -> list[str]:
    columns: list[str] = []
    seen: set[str] = set()
    for index, value in enumerate(raw, start=1):
        name = str(value).strip() if value is not None else ""
        if not name:
            name = f"column_{index}"
        base = name
        suffix = 2
        while name.casefold() in seen:
            name = f"{base}_{suffix}"
            suffix += 1
        seen.add(name.casefold())
        columns.append(name)
    return columns


def _csv_rows(text: str, *, delimiter: str | None = None, header: bool = True) -> tuple[list[str], list[dict[str, Any]]]:
    if delimiter:
        dialect: Any = csv.excel
        dialect.delimiter = delimiter
    else:
        try:
            dialect = csv.Sniffer().sniff(text[:8192], delimiters=",;\t|")
        except csv.Error:
            dialect = csv.excel
    reader = csv.reader(io.StringIO(text), dialect)
    raw_rows = [row for row in reader]
    if not raw_rows:
        return [], []
    if header:
        columns = _unique_columns(raw_rows[0])
        body = raw_rows[1:]
    else:
        width = max(len(row) for row in raw_rows)
        columns = [f"column_{index}" for index in range(1, width + 1)]
        body = raw_rows
    rows: list[dict[str, Any]] = []
    for raw in body:
        if not any(str(cell).strip() for cell in raw):
            continue
        rows.append({columns[index]: (raw[index] if index < len(raw) else "") for index in range(len(columns))})
        if len(rows) >= _MAX_DATA_ROWS:
            break
    return columns, rows


def _json_rows(text: str) -> tuple[list[str], list[dict[str, Any]]]:
    try:
        payload = json.loads(text)
    except ValueError as exc:
        raise DocumentToolError("data_read_failed", detail=f"некорректный JSON: {exc}") from exc
    if isinstance(payload, dict):
        for key in ("rows", "data", "items", "records"):
            if isinstance(payload.get(key), list):
                payload = payload[key]
                break
        else:
            payload = [payload]
    if not isinstance(payload, list):
        raise DocumentToolError("data_rows_invalid")
    rows: list[dict[str, Any]] = []
    columns: list[str] = []
    seen: set[str] = set()
    for item in payload[:_MAX_DATA_ROWS]:
        if not isinstance(item, dict):
            item = {"value": item}
        for key in item:
            if str(key) not in seen:
                seen.add(str(key))
                columns.append(str(key))
        rows.append({str(key): value for key, value in item.items()})
    return columns, rows


def _xml_value(element: ElementTree.Element) -> Any:
    children = list(element)
    if not children:
        return element.text or ""
    return {child.tag: _xml_value(child) for child in children}


def _xml_rows(text: str) -> tuple[list[str], list[dict[str, Any]]]:
    try:
        root = ElementTree.fromstring(text)
    except ElementTree.ParseError as exc:
        raise DocumentToolError("data_read_failed", detail=f"некорректный XML: {exc}") from exc
    children = list(root)
    if not children:
        candidates = [root]
    else:
        counts: dict[str, int] = {}
        for child in children:
            counts[child.tag] = counts.get(child.tag, 0) + 1
        tag = max(counts, key=counts.get)
        candidates = [child for child in children if child.tag == tag] or children
    rows: list[dict[str, Any]] = []
    columns: list[str] = []
    seen: set[str] = set()
    for element in candidates[:_MAX_DATA_ROWS]:
        row: dict[str, Any] = {}
        for key, value in element.attrib.items():
            row[f"@{key}"] = value
            if f"@{key}" not in seen:
                seen.add(f"@{key}")
                columns.append(f"@{key}")
        for child in list(element):
            row[child.tag] = _xml_value(child)
            if child.tag not in seen:
                seen.add(child.tag)
                columns.append(child.tag)
        if not list(element) and element.text:
            row["value"] = element.text
            if "value" not in seen:
                seen.add("value")
                columns.append("value")
        rows.append(row)
    return columns, rows


def load_tabular(
    path: Path,
    *,
    explicit_format: str | None = None,
    delimiter: str | None = None,
    header: bool = True,
) -> tuple[list[str], list[dict[str, Any]], str]:
    """Прочитать CSV/TSV/JSON/XML в (columns, rows, format)."""
    file_format = _format_of(path, explicit_format)
    text = _read_text(path)
    if file_format in {"csv", "tsv"}:
        chosen = delimiter or ("\t" if file_format == "tsv" else None)
        columns, rows = _csv_rows(text, delimiter=chosen, header=header)
    elif file_format == "json":
        columns, rows = _json_rows(text)
    else:
        columns, rows = _xml_rows(text)
    return columns, rows, file_format


# ---------------------------------------------------------------------------
# data_query
# ---------------------------------------------------------------------------


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().replace(",", ".")
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _text(value: Any) -> str:
    return "" if value is None else str(value)


def _compare(left: Any, operator: str, right: Any) -> bool:
    if operator == "isnull":
        return left is None or (isinstance(left, str) and not left.strip())
    if operator == "notnull":
        return not (left is None or (isinstance(left, str) and not left.strip()))
    if operator in {"in", "not_in"}:
        if not isinstance(right, list):
            raise DocumentToolError("data_filter_invalid", index=0, detail="для in нужен список value")
        matched = any(_compare(left, "eq", item) for item in right)
        return matched if operator == "in" else not matched
    if operator in {"contains", "not_contains", "startswith", "endswith"}:
        haystack, needle = _text(left).casefold(), _text(right).casefold()
        if operator == "contains":
            return needle in haystack
        if operator == "not_contains":
            return needle not in haystack
        if operator == "startswith":
            return haystack.startswith(needle)
        return haystack.endswith(needle)
    left_number, right_number = _number(left), _number(right)
    if left_number is not None and right_number is not None:
        left_value, right_value = left_number, right_number
    else:
        left_value, right_value = _text(left).casefold(), _text(right).casefold()
    if operator == "eq":
        return left_value == right_value
    if operator == "ne":
        return left_value != right_value
    if operator == "gt":
        return left_value > right_value
    if operator == "gte":
        return left_value >= right_value
    if operator == "lt":
        return left_value < right_value
    if operator == "lte":
        return left_value <= right_value
    raise DocumentToolError("data_operator_invalid", operator=operator)


_ALLOWED_OPERATORS = {
    "eq", "ne", "gt", "gte", "lt", "lte", "contains", "not_contains",
    "startswith", "endswith", "in", "not_in", "isnull", "notnull",
}


def _validate_filters(filters: Any, columns: list[str]) -> list[dict[str, Any]]:
    if filters is None:
        return []
    if not isinstance(filters, list):
        raise DocumentToolError("data_filter_invalid", index=0, detail="filters должен быть списком")
    by_name = {column.casefold(): column for column in columns}
    normalized: list[dict[str, Any]] = []
    for index, item in enumerate(filters, start=1):
        if not isinstance(item, dict):
            raise DocumentToolError("data_filter_invalid", index=index, detail="ожидался объект")
        column = str(item.get("column") or "").strip()
        if not column:
            raise DocumentToolError("data_filter_invalid", index=index, detail="нужен column")
        if column != "*":
            if column.casefold() not in by_name:
                raise DocumentToolError("data_column_not_found", column=column)
            column = by_name[column.casefold()]
        operator = str(item.get("operator") or "eq").strip().lower()
        if operator not in _ALLOWED_OPERATORS:
            raise DocumentToolError("data_operator_invalid", operator=operator)
        if operator in {"in", "not_in"} and not isinstance(item.get("value"), list):
            raise DocumentToolError("data_filter_invalid", index=index, detail="для in нужен список value")
        normalized.append({"column": column, "operator": operator, "value": item.get("value")})
    return normalized


def _matches(row: dict[str, Any], filters: list[dict[str, Any]]) -> bool:
    for item in filters:
        column = item["column"]
        if column == "*":
            values = list(row.values())
            if not any(_compare(value, item["operator"], item["value"]) for value in values):
                return False
        elif not _compare(row.get(column), item["operator"], item["value"]):
            return False
    return True


def _sort_rows(rows: list[dict[str, Any]], column: str, descending: bool) -> list[dict[str, Any]]:
    def key(row: dict[str, Any]) -> tuple[int, Any]:
        value = row.get(column)
        number = _number(value)
        if number is not None:
            return (0, number)
        if value is None or (isinstance(value, str) and not value.strip()):
            return (2, "")
        return (1, _text(value).casefold())

    return sorted(rows, key=key, reverse=bool(descending))


def _aggregate(rows: list[dict[str, Any]], spec: Any, index: int, columns: list[str]) -> dict[str, Any]:
    if not isinstance(spec, dict):
        raise DocumentToolError("data_aggregate_invalid", index=index, detail="ожидался объект")
    function = str(spec.get("func") or "").strip().lower()
    if function not in {"count", "sum", "avg", "min", "max"}:
        raise DocumentToolError("data_aggregate_func_invalid", func=function)
    by_name = {column.casefold(): column for column in columns}
    column = str(spec.get("column") or "*").strip() or "*"
    if column != "*":
        if column.casefold() not in by_name:
            raise DocumentToolError("data_column_not_found", column=column)
        column = by_name[column.casefold()]
    alias = str(spec.get("as") or f"{function}_{column}").strip()
    if column == "*" and function != "count":
        raise DocumentToolError("data_aggregate_invalid", index=index, detail="column=* допустим только для count")
    values = [row.get(column) for row in rows] if column != "*" else []
    non_empty = [value for value in values if value is not None and not (isinstance(value, str) and not value.strip())]
    if function == "count":
        result: Any = len(rows) if column == "*" else len(non_empty)
    elif function in {"sum", "avg"}:
        numbers = [number for number in (_number(value) for value in non_empty) if number is not None]
        if function == "sum":
            result = sum(numbers)
        else:
            result = (sum(numbers) / len(numbers)) if numbers else None
    else:
        numbers = [number for number in (_number(value) for value in non_empty) if number is not None]
        if numbers:
            result = min(numbers) if function == "min" else max(numbers)
        else:
            strings = sorted(_text(value).casefold() for value in non_empty)
            result = (strings[0] if function == "min" else strings[-1]) if strings else None
    return {"as": alias, "func": function, "column": column, "value": result}


@document_tool
def data_query_tool(
    path: str,
    *,
    filters: list[dict[str, Any]] | None = None,
    sort_by: str | None = None,
    descending: bool = False,
    columns: list[str] | None = None,
    aggregates: list[dict[str, Any]] | None = None,
    limit: int = 100,
    offset: int = 0,
    distinct: bool = False,
    header: bool = True,
    delimiter: str | None = None,
    data_format: str | None = None,
    task_id: str = "default",
) -> str:
    """Отфильтровать, отсортировать и агрегировать CSV/TSV/JSON/XML внутри рабочей папки."""
    source = resolve_input(path, task_id)
    all_columns, rows, file_format = load_tabular(
        source, explicit_format=data_format, delimiter=delimiter, header=header
    )
    active_filters = _validate_filters(filters, all_columns)
    matched = [row for row in rows if _matches(row, active_filters)]

    if sort_by:
        by_name = {column.casefold(): column for column in all_columns}
        if sort_by.casefold() not in by_name:
            raise DocumentToolError("data_column_not_found", column=sort_by)
        matched = _sort_rows(matched, by_name[sort_by.casefold()], descending)

    projection = all_columns
    if columns:
        if not isinstance(columns, list):
            raise DocumentToolError("invalid_argument", name="columns", detail="ожидался список")
        unknown = [column for column in columns if column.casefold() not in {item.casefold() for item in all_columns}]
        if unknown:
            raise DocumentToolError("data_column_not_found", column=str(unknown[0]))
        projection = [next(item for item in all_columns if item.casefold() == column.casefold()) for column in columns]

    if distinct:
        seen: set[str] = set()
        unique_rows: list[dict[str, Any]] = []
        for row in matched:
            key = json.dumps({column: row.get(column) for column in projection}, ensure_ascii=False, sort_keys=True, default=str)
            if key not in seen:
                seen.add(key)
                unique_rows.append(row)
        matched = unique_rows

    aggregate_results: list[dict[str, Any]] = []
    if aggregates:
        if not isinstance(aggregates, list):
            raise DocumentToolError("data_aggregate_invalid", index=0, detail="aggregates должен быть списком")
        aggregate_results = [_aggregate(matched, spec, index, all_columns) for index, spec in enumerate(aggregates, start=1)]

    safe_offset = max(0, int(offset))
    safe_limit = max(1, min(10_000, int(limit)))
    window = matched[safe_offset: safe_offset + safe_limit]
    projected = [{column: row.get(column) for column in projection} for row in window]
    payload: dict[str, Any] = {
        "path": str(source),
        "format": file_format,
        "columns": projection,
        "rows": projected,
        "total_rows": len(rows),
        "matched_rows": len(matched),
        "returned_rows": len(projected),
        "truncated": safe_offset + len(projected) < len(matched),
    }
    if aggregate_results:
        payload["aggregates"] = aggregate_results
    return ok_json(**payload)


# ---------------------------------------------------------------------------
# data_convert
# ---------------------------------------------------------------------------


def _flatten(value: Any) -> Any:
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    return value


def _xml_tag(name: str) -> str:
    tag = re.sub(r"[^0-9A-Za-z_.-]", "_", str(name))
    if not tag or not (tag[0].isalpha() or tag[0] == "_"):
        tag = f"field_{tag}"
    return tag


def _write_tabular(
    target: Path,
    columns: list[str],
    rows: list[dict[str, Any]],
    file_format: str,
    *,
    delimiter: str | None = None,
) -> None:
    if file_format in {"csv", "tsv"}:
        chosen = delimiter or ("\t" if file_format == "tsv" else ",")
        with target.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=columns, delimiter=chosen, extrasaction="ignore")
            writer.writeheader()
            for row in rows:
                writer.writerow({column: _flatten(row.get(column)) for column in columns})
        return
    if file_format == "json":
        target.write_text(
            json.dumps([{column: row.get(column) for column in columns} for row in rows], ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return
    root = ElementTree.Element("rows")
    for row in rows:
        element = ElementTree.SubElement(root, "row")
        for column in columns:
            child = ElementTree.SubElement(element, _xml_tag(column))
            value = row.get(column)
            if isinstance(value, (dict, list)):
                value = json.dumps(value, ensure_ascii=False)
            child.text = "" if value is None else str(value)
    ElementTree.ElementTree(root).write(target, encoding="utf-8", xml_declaration=True)


@document_tool
def data_convert_tool(
    input_path: str,
    output_path: str,
    *,
    output_format: str | None = None,
    delimiter: str | None = None,
    header: bool = True,
    task_id: str = "default",
) -> str:
    """Конвертировать CSV/TSV/JSON/XML в другой табличный формат после подтверждения."""
    source = resolve_input(input_path, task_id)
    columns, rows, source_format = load_tabular(source, header=header)
    target = resolve_output(output_path, task_id)
    if source == target:
        raise DocumentToolError(
            "invalid_argument", name="output_path", detail="источник и приёмник совпадают"
        )
    destination_format = _format_of(target, output_format)
    common.request_write_approval(
        "data_convert",
        [target],
        task_id=task_id,
        preview=(
            f"Конвертировать {source_format.upper()} → {destination_format.upper()}: "
            f"{len(rows)} строк, {len(columns)} столбцов\n"
            + preview_lines(
                ", ".join(f"{column}={row.get(column)}" for column in columns[:5]) for row in rows[:5]
            )
        ),
    )
    try:
        _write_tabular(target, columns, rows, destination_format, delimiter=delimiter)
    except DocumentToolError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise DocumentToolError("data_convert_failed", detail=str(exc)) from exc
    try:
        verify_columns, verify_rows, _ = load_tabular(target, explicit_format=destination_format, header=header)
    except DocumentToolError as exc:
        raise DocumentToolError("data_convert_verify_failed", detail=str(exc)) from exc
    if len(verify_rows) != len(rows):
        raise DocumentToolError(
            "data_convert_verify_failed", detail=f"строк {len(verify_rows)}, ожидалось {len(rows)}"
        )
    return ok_json(
        path=str(target), source=str(source), source_format=source_format,
        format=destination_format, rows=len(verify_rows), columns=verify_columns,
        size_bytes=target.stat().st_size,
    )


# ---------------------------------------------------------------------------
# sqlite_query
# ---------------------------------------------------------------------------


def _has_multiple_statements(sql: str) -> bool:
    """Найти вторую инструкцию, не считая точку с запятой в кавычках/комментарии."""
    text = sql.strip()
    in_single = in_double = in_bracket = False
    index = 0
    while index < len(text):
        char = text[index]
        if in_single:
            if char == "'" and text[index:index + 2] == "''":
                index += 2
                continue
            if char == "'":
                in_single = False
        elif in_double:
            if char == '"':
                in_double = False
        elif in_bracket:
            if char == "]":
                in_bracket = False
        elif char == "'":
            in_single = True
        elif char == '"':
            in_double = True
        elif char == "[":
            in_bracket = True
        elif char == "-" and text[index:index + 2] == "--":
            newline = text.find("\n", index)
            index = len(text) if newline == -1 else newline
        elif char == "/" and text[index:index + 2] == "/*":
            end = text.find("*/", index + 2)
            index = len(text) if end == -1 else end + 2
            continue
        elif char == ";":
            rest = text[index + 1:]
            rest = re.sub(r"--[^\n]*", "", rest)
            rest = re.sub(r"/\*.*?\*/", "", rest, flags=re.DOTALL)
            if rest.strip():
                return True
        index += 1
    return False


_SQLITE_WRITE_ACTION_NAMES = (
    "SQLITE_INSERT", "SQLITE_UPDATE", "SQLITE_DELETE", "SQLITE_CREATE_INDEX",
    "SQLITE_CREATE_TABLE", "SQLITE_CREATE_TEMP_INDEX", "SQLITE_CREATE_TEMP_TABLE",
    "SQLITE_CREATE_TEMP_TRIGGER", "SQLITE_CREATE_TEMP_VIEW", "SQLITE_CREATE_TRIGGER",
    "SQLITE_CREATE_VIEW", "SQLITE_DROP_INDEX", "SQLITE_DROP_TABLE",
    "SQLITE_DROP_TEMP_INDEX", "SQLITE_DROP_TEMP_TABLE", "SQLITE_DROP_TEMP_TRIGGER",
    "SQLITE_DROP_TEMP_VIEW", "SQLITE_DROP_TRIGGER", "SQLITE_DROP_VIEW",
    "SQLITE_ALTER_TABLE", "SQLITE_REINDEX", "SQLITE_ANALYZE", "SQLITE_ATTACH",
    "SQLITE_DETACH",
)


def _sqlite_action_set(names: tuple[str, ...]) -> set[int]:
    import sqlite3

    return {getattr(sqlite3, name) for name in names if hasattr(sqlite3, name)}


_SQLITE_WRITE_ACTIONS = _sqlite_action_set(_SQLITE_WRITE_ACTION_NAMES)
_SQLITE_ATTACH_ACTIONS = _sqlite_action_set(("SQLITE_ATTACH", "SQLITE_DETACH"))


def _sqlite_value(value: Any) -> Any:
    if isinstance(value, bytes):
        return {"encoding": "base64", "data": base64.b64encode(value).decode("ascii")}
    return common.json_safe(value)


@document_tool
def sqlite_query_tool(
    db_path: str,
    sql: str,
    *,
    params: list[Any] | dict[str, Any] | None = None,
    limit: int = 100,
    allow_write: bool = False,
    task_id: str = "default",
) -> str:
    """Выполнить один SQL-запрос к SQLite; изменения только с allow_write и подтверждением."""
    import sqlite3

    database = resolve_input(db_path, task_id)
    statement = str(sql or "").strip()
    if not statement:
        raise DocumentToolError("sqlite_query_required")
    if _has_multiple_statements(statement):
        raise DocumentToolError("sqlite_too_many_statements")
    if params is not None and not isinstance(params, (list, tuple, dict)):
        raise DocumentToolError("sqlite_params_invalid")
    if allow_write:
        common.request_write_approval(
            "sqlite_query",
            [database],
            task_id=task_id,
            preview=f"Изменить базу SQLite:\n{statement[:1500]}",
        )
    write_attempted = False

    def authorizer(action: int, *_args: Any) -> int:
        nonlocal write_attempted
        if action in _SQLITE_ATTACH_ACTIONS:
            return sqlite3.SQLITE_DENY
        if action in _SQLITE_WRITE_ACTIONS:
            if not allow_write:
                write_attempted = True
                return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    try:
        if allow_write:
            connection = sqlite3.connect(str(database))
        else:
            connection = sqlite3.connect(f"file:{quote(str(database), safe='/')}?mode=ro", uri=True)
        connection.row_factory = sqlite3.Row
        connection.set_authorizer(authorizer)
        cursor = connection.execute(statement, params or ())
        columns = [item[0] for item in cursor.description] if cursor.description else []
        rows: list[list[Any]] = []
        truncated = False
        if columns:
            fetched = cursor.fetchmany(max(1, min(10_000, int(limit))) + 1)
            truncated = len(fetched) > max(1, min(10_000, int(limit)))
            rows = [[_sqlite_value(value) for value in row] for row in fetched[: max(1, min(10_000, int(limit)))]]
        rowcount = cursor.rowcount
        lastrowid = cursor.lastrowid if allow_write else None
        if allow_write:
            connection.commit()
        connection.close()
    except sqlite3.DatabaseError as exc:
        if write_attempted and not allow_write:
            raise DocumentToolError("sqlite_write_requires_approval") from exc
        raise DocumentToolError("sqlite_query_failed", detail=str(exc)) from exc
    except DocumentToolError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise DocumentToolError("sqlite_query_failed", detail=str(exc)) from exc

    return ok_json(
        path=str(database),
        columns=columns,
        rows=rows,
        row_count=len(rows),
        matched_rows=len(rows) if truncated else (rowcount if not columns else len(rows)),
        truncated=truncated,
        changed=bool(allow_write and not columns),
        last_row_id=lastrowid,
        sql=statement,
    )


# ---------------------------------------------------------------------------
# Архивы
# ---------------------------------------------------------------------------


def _archive_format(path: Path) -> str:
    name = path.name.lower()
    if name.endswith(".7z"):
        return "7z"
    if zipfile.is_zipfile(path):
        return "zip"
    if tarfile.is_tarfile(path):
        return "tar"
    if name.endswith(".zip"):
        return "zip"
    if name.endswith((".tar", ".tar.gz", ".tgz", ".tar.bz2", ".tbz2", ".tar.xz", ".txz")):
        return "tar"
    raise DocumentToolError("archive_unsupported", format=path.suffix.lstrip(".") or "без расширения")


def _unsafe_member(name: str) -> bool:
    pure = Path(name.replace("\\", "/"))
    return pure.is_absolute() or ".." in pure.parts or name.startswith("/")


def _bsdtar() -> str:
    binary = shutil.which("bsdtar")
    if not binary:
        raise DocumentToolError("archive_7z_unavailable")
    return binary


def _bsdtar_list(path: Path) -> list[dict[str, Any]]:
    result = subprocess.run(
        [_bsdtar(), "-tf", str(path)],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
    )
    if result.returncode != 0:
        raise DocumentToolError("archive_read_failed", detail=(result.stderr or "").strip()[:500])
    entries: list[dict[str, Any]] = []
    for name in result.stdout.splitlines():
        if not name:
            continue
        entries.append({
            "name": name,
            "size": None,
            "compressed_size": None,
            "is_dir": name.endswith("/"),
            "unsafe": _unsafe_member(name),
        })
    return entries


def _zip_entries(archive: zipfile.ZipFile) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    for info in archive.infolist():
        mode = (info.external_attr >> 16) & 0xFFFF
        entries.append({
            "name": info.filename,
            "size": info.file_size,
            "compressed_size": info.compress_size,
            "is_dir": info.is_dir(),
            "modified": "%04d-%02d-%02dT%02d:%02d:%02d" % info.date_time,
            "mode": oct(mode) if mode else None,
            "is_symlink": stat.S_ISLNK(mode),
            "unsafe": _unsafe_member(info.filename),
        })
    return entries


def _tar_entries(archive: tarfile.TarFile) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    for member in archive.getmembers():
        entries.append({
            "name": member.name,
            "size": member.size,
            "compressed_size": None,
            "is_dir": member.isdir(),
            "modified": common.json_safe(member.mtime),
            "mode": oct(member.mode),
            "is_symlink": member.issym() or member.islnk(),
            "unsafe": _unsafe_member(member.name),
        })
    return entries


def _list_archive(path: Path, file_format: str) -> list[dict[str, Any]]:
    if file_format == "zip":
        try:
            with zipfile.ZipFile(path) as archive:
                return _zip_entries(archive)
        except Exception as exc:  # noqa: BLE001
            raise DocumentToolError("archive_read_failed", detail=str(exc)) from exc
    if file_format == "tar":
        try:
            with tarfile.open(path) as archive:
                return _tar_entries(archive)
        except Exception as exc:  # noqa: BLE001
            raise DocumentToolError("archive_read_failed", detail=str(exc)) from exc
    return _bsdtar_list(path)


def _safe_target(destination: Path, name: str) -> Path:
    if _unsafe_member(name):
        raise DocumentToolError("archive_member_unsafe", name=name)
    target = (destination / name).resolve(strict=False)
    if not target.is_relative_to(destination.resolve()):
        raise DocumentToolError("archive_member_unsafe", name=name)
    return target


def _extract_zip(path: Path, destination: Path, members: set[str] | None) -> list[str]:
    written: list[str] = []
    with zipfile.ZipFile(path) as archive:
        for info in archive.infolist():
            if members is not None and info.filename not in members:
                continue
            mode = (info.external_attr >> 16) & 0xFFFF
            if stat.S_ISLNK(mode):
                raise DocumentToolError("archive_member_unsafe", name=info.filename)
            target = _safe_target(destination, info.filename)
            if info.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(info) as source, target.open("wb") as sink:
                shutil.copyfileobj(source, sink)
            written.append(str(target))
    return written


def _extract_tar(path: Path, destination: Path, members: set[str] | None) -> list[str]:
    written: list[str] = []
    with tarfile.open(path) as archive:
        for member in archive.getmembers():
            if members is not None and member.name not in members:
                continue
            if member.issym() or member.islnk() or not (member.isfile() or member.isdir()):
                raise DocumentToolError("archive_member_unsafe", name=member.name)
            target = _safe_target(destination, member.name)
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            source = archive.extractfile(member)
            if source is None:
                continue
            with source, target.open("wb") as sink:
                shutil.copyfileobj(source, sink)
            written.append(str(target))
    return written


def _bsdtar_has_links(path: Path) -> str | None:
    """Имя первой symlink/hardlink записи в 7z, либо None."""
    result = subprocess.run(
        [_bsdtar(), "-tvf", str(path)],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
    )
    if result.returncode != 0:
        raise DocumentToolError("archive_read_failed", detail=(result.stderr or "").strip()[:500])
    for line in result.stdout.splitlines():
        if line[:1] in {"l", "h"}:
            return line.split()[-1]
    return None


def _extract_7z(path: Path, destination: Path, members: set[str] | None) -> list[str]:
    entries = _bsdtar_list(path)
    if any(entry.get("unsafe") for entry in entries):
        bad = next(entry["name"] for entry in entries if entry.get("unsafe"))
        raise DocumentToolError("archive_member_unsafe", name=bad)
    if (linked := _bsdtar_has_links(path)) is not None:
        raise DocumentToolError("archive_member_unsafe", name=linked)
    command = [_bsdtar(), "-xf", str(path), "-C", str(destination)]
    selected = [entry["name"] for entry in entries if members is None or entry["name"] in members]
    if members is not None:
        if not selected:
            return []
        command.extend(["--", *selected])
    result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
    if result.returncode != 0:
        raise DocumentToolError("archive_extract_failed", detail=(result.stderr or "").strip()[:500])
    written: list[str] = []
    for name in selected:
        target = destination / name
        if target.is_file():
            written.append(str(target))
    return written


@document_tool
def archive_read_tool(
    path: str,
    *,
    action: str = "list",
    destination: str | None = None,
    members: list[str] | None = None,
    limit: int = 500,
    task_id: str = "default",
) -> str:
    """Просмотреть архив или распаковать его после подтверждения (zip/tar/7z)."""
    source = resolve_input(path, task_id)
    file_format = _archive_format(source)
    normalized = str(action or "list").strip().lower()
    all_entries = _list_archive(source, file_format)
    entries = all_entries[:_MAX_ARCHIVE_ENTRIES]

    if normalized == "list":
        safe_limit = max(1, min(5000, int(limit)))
        return ok_json(
            path=str(source), format=file_format, entries=entries[:safe_limit],
            entry_count=len(all_entries),
            truncated=len(all_entries) > safe_limit or len(all_entries) > _MAX_ARCHIVE_ENTRIES,
        )
    if normalized != "extract":
        raise DocumentToolError("invalid_argument", name="action", detail="допустимы list и extract")
    if not destination:
        raise DocumentToolError("archive_extract_requires_destination")
    target_dir = resolve_new_directory(destination, task_id)
    requested = None
    if members is not None:
        if not isinstance(members, list) or not all(isinstance(item, str) for item in members):
            raise DocumentToolError("invalid_argument", name="members", detail="ожидался список строк")
        requested = set(members)
    common.request_write_approval(
        "archive_read",
        [target_dir],
        task_id=task_id,
        preview=f"Распаковать {file_format.upper()} ({len(entries)} записей) в {target_dir}:\n"
        + preview_lines(entry["name"] for entry in entries[:200]),
    )
    target_dir.mkdir(parents=True, exist_ok=True)
    try:
        if file_format == "zip":
            written = _extract_zip(source, target_dir, requested)
        elif file_format == "tar":
            written = _extract_tar(source, target_dir, requested)
        else:
            written = _extract_7z(source, target_dir, requested)
    except DocumentToolError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise DocumentToolError("archive_extract_failed", detail=str(exc)) from exc
    return ok_json(
        path=str(source), format=file_format, destination=str(target_dir),
        files=written, extracted_count=len(written),
    )


def _collect_archive_sources(sources: list[str], base_dir: Path | None, task_id: str) -> list[tuple[Path, str]]:
    collected: list[tuple[Path, str]] = []
    seen: set[str] = set()
    for raw in sources:
        source = resolve_existing(raw, task_id)
        if source.is_dir():
            for path in sorted(source.rglob("*")):
                if path.is_symlink() or not path.is_file():
                    continue
                relative = path.relative_to(source)
                arcname = str(Path(source.name) / relative).replace(os.sep, "/")
                if base_dir is not None:
                    try:
                        arcname = str(path.relative_to(base_dir)).replace(os.sep, "/")
                    except ValueError:
                        pass
                if arcname in seen:
                    continue
                seen.add(arcname)
                collected.append((path, arcname))
        else:
            arcname = source.name
            if base_dir is not None:
                try:
                    arcname = str(source.relative_to(base_dir)).replace(os.sep, "/")
                except ValueError:
                    arcname = source.name
            if arcname in seen:
                raise DocumentToolError(
                    "invalid_argument", name="sources", detail=f"повторяющееся имя {arcname}"
                )
            seen.add(arcname)
            collected.append((source, arcname))
    return collected


def _archive_output_format(path: Path) -> str:
    name = path.name.lower()
    if name.endswith(".zip"):
        return "zip"
    if name.endswith(".7z"):
        return "7z"
    if name.endswith((".tar", ".tar.gz", ".tgz", ".tar.bz2", ".tbz2", ".tar.xz", ".txz")):
        return "tar"
    raise DocumentToolError("archive_unsupported", format=path.suffix.lstrip(".") or "без расширения")


def _write_archive(target: Path, entries: list[tuple[Path, str]], file_format: str) -> None:
    if file_format == "zip":
        with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED, allowZip64=True) as archive:
            for path, arcname in entries:
                archive.write(path, arcname)
        return
    if file_format == "tar":
        mode = "w"
        name = target.name.lower()
        if name.endswith((".tar.gz", ".tgz")):
            mode = "w:gz"
        elif name.endswith((".tar.bz2", ".tbz2")):
            mode = "w:bz2"
        elif name.endswith((".tar.xz", ".txz")):
            mode = "w:xz"
        with tarfile.open(target, mode) as archive:
            for path, arcname in entries:
                archive.add(path, arcname=arcname, recursive=False)
        return
    # 7z: bsdtar принимает повторяющиеся -C, поэтому группируем по родителю.
    groups: dict[Path, list[str]] = {}
    for path, arcname in entries:
        parts = arcname.split("/")
        base = path.parents[len(parts) - 1] if len(parts) > 1 else path.parent
        groups.setdefault(base, []).append(arcname)
    command = [_bsdtar(), "-a", "-cf", str(target), "--format", "7zip"]
    for base, names in groups.items():
        command.extend(["-C", str(base), *names])
    result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
    if result.returncode != 0:
        raise DocumentToolError("archive_write_failed", detail=(result.stderr or "").strip()[:500])


@document_tool
def archive_write_tool(
    output_path: str,
    sources: list[str] | None,
    *,
    base_dir: str | None = None,
    task_id: str = "default",
) -> str:
    """Создать zip/tar/7z из файлов и папок после подтверждения."""
    if not isinstance(sources, list) or not sources:
        raise DocumentToolError("archive_sources_required")
    target = resolve_output(output_path, task_id)
    file_format = _archive_output_format(target)
    base_path = resolve_existing(base_dir, task_id) if base_dir else None
    for raw in sources:
        source_candidate = resolve_existing(raw, task_id)
        if target == source_candidate or (
            source_candidate.is_dir() and target.is_relative_to(source_candidate)
        ):
            raise DocumentToolError("archive_output_inside_source")
    entries = _collect_archive_sources(sources, base_path, task_id)
    if not entries:
        raise DocumentToolError("archive_sources_required")
    common.request_write_approval(
        "archive_write",
        [target],
        task_id=task_id,
        preview=f"Создать {file_format.upper()}: {len(entries)} файл(ов)\n"
        + preview_lines(arcname for _path, arcname in entries),
    )
    existed = target.exists()
    try:
        _write_archive(target, entries, file_format)
    except DocumentToolError:
        if not existed and target.exists():
            target.unlink(missing_ok=True)
        raise
    except Exception as exc:  # noqa: BLE001
        if not existed and target.exists():
            target.unlink(missing_ok=True)
        raise DocumentToolError("archive_write_failed", detail=str(exc)) from exc
    listed = _list_archive(target, file_format)
    return ok_json(
        path=str(target), format=file_format, entry_count=len(listed),
        size_bytes=target.stat().st_size,
    )


# ---------------------------------------------------------------------------
# file_diff
# ---------------------------------------------------------------------------


def _looks_binary(path: Path) -> bool:
    try:
        with path.open("rb") as handle:
            chunk = handle.read(8192)
    except OSError as exc:
        raise DocumentToolError("read_failed", path=str(path), detail=str(exc)) from exc
    return b"\x00" in chunk


def _file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(65536):
            digest.update(chunk)
    return digest.hexdigest()


def _text_lines(path: Path) -> list[str]:
    return _read_text(path).splitlines()


def _unified_diff(
    left: Path,
    right: Path,
    *,
    context: int,
    ignore_whitespace: bool,
    max_lines: int,
) -> tuple[str, bool]:
    left_lines = _text_lines(left)
    right_lines = _text_lines(right)
    if ignore_whitespace:
        left_lines = [" ".join(line.split()) for line in left_lines]
        right_lines = [" ".join(line.split()) for line in right_lines]
    produced: list[str] = []
    truncated = False
    for line in difflib.unified_diff(
        left_lines, right_lines, fromfile=str(left), tofile=str(right), n=max(0, int(context)), lineterm=""
    ):
        if len(produced) >= max(1, int(max_lines)):
            truncated = True
            break
        produced.append(line)
    return "\n".join(produced), truncated


def _diff_files(
    left: Path, right: Path, *, context: int, ignore_whitespace: bool, max_lines: int
) -> dict[str, Any]:
    if _looks_binary(left) or _looks_binary(right):
        left_hash, right_hash = _file_hash(left), _file_hash(right)
        return {
            "equal": left_hash == right_hash,
            "binary": True,
            "differing": left_hash != right_hash,
            "path_a": str(left),
            "path_b": str(right),
            "size_a": left.stat().st_size,
            "size_b": right.stat().st_size,
            "sha256_a": left_hash,
            "sha256_b": right_hash,
            "diff": "",
            "truncated": False,
        }
    diff_text, truncated = _unified_diff(
        left, right, context=context, ignore_whitespace=ignore_whitespace, max_lines=max_lines
    )
    return {
        "equal": not diff_text,
        "binary": False,
        "differing": bool(diff_text),
        "path_a": str(left),
        "path_b": str(right),
        "diff": diff_text,
        "truncated": truncated,
    }


def _relative_files(root: Path) -> dict[str, Path]:
    files: dict[str, Path] = {}
    if root.is_file():
        return {root.name: root}
    for path in sorted(root.rglob("*")):
        if path.is_symlink() or not path.is_file():
            continue
        files[str(path.relative_to(root)).replace(os.sep, "/")] = path
        if len(files) >= _MAX_ARCHIVE_ENTRIES:
            break
    return files


@document_tool
def file_diff_tool(
    path_a: str,
    path_b: str,
    *,
    context: int = 3,
    ignore_whitespace: bool = False,
    max_lines: int = _MAX_DIFF_LINES,
    task_id: str = "default",
) -> str:
    """Сравнить два файла или две папки; вернуть unified diff и списки различий."""
    if not str(path_a or "").strip() or not str(path_b or "").strip():
        raise DocumentToolError("diff_paths_required")
    left = resolve_existing(path_a, task_id)
    right = resolve_existing(path_b, task_id)
    if left.is_file() != right.is_file():
        raise DocumentToolError("diff_type_mismatch", path_a=str(left), path_b=str(right))
    if left.is_file():
        result = _diff_files(
            left, right, context=context, ignore_whitespace=ignore_whitespace, max_lines=max_lines
        )
        return ok_json(**result)

    left_files, right_files = _relative_files(left), _relative_files(right)
    added = sorted(set(right_files) - set(left_files))
    removed = sorted(set(left_files) - set(right_files))
    changed: list[dict[str, Any]] = []
    equal_count = 0
    remaining_lines = max(1, int(max_lines))
    for name in sorted(set(left_files) & set(right_files)):
        left_path, right_path = left_files[name], right_files[name]
        if _looks_binary(left_path) or _looks_binary(right_path):
            if _file_hash(left_path) == _file_hash(right_path):
                equal_count += 1
            else:
                changed.append({
                    "name": name,
                    "path_a": str(left_path),
                    "path_b": str(right_path),
                    "binary": True,
                    "diff": "",
                    "truncated": False,
                })
            continue
        diff_text, truncated = _unified_diff(
            left_path, right_path, context=context, ignore_whitespace=ignore_whitespace,
            max_lines=remaining_lines,
        )
        if diff_text:
            changed.append({
                "name": name,
                "path_a": str(left_path),
                "path_b": str(right_path),
                "binary": False,
                "diff": diff_text,
                "truncated": truncated,
            })
            remaining_lines = max(1, remaining_lines - len(diff_text.splitlines()))
        else:
            equal_count += 1

    return ok_json(
        path_a=str(left), path_b=str(right), directory=True,
        added=added, removed=removed, changed=changed,
        added_paths=[str(right / name) for name in added],
        removed_paths=[str(left / name) for name in removed],
        equal_files=equal_count,
        equal=not added and not removed and not changed,
    )


# ---------------------------------------------------------------------------
# Регистрация
# ---------------------------------------------------------------------------

registry.register(
    name="data_query",
    toolset="documents_read",
    schema={
        "name": "data_query",
        "description": (
            "Query CSV, TSV, JSON, or XML inside the Prism workspace with filters, "
            "sorting, column projection, distinct, and aggregates (count, sum, avg, "
            "min, max). Returns rows plus total/matched counts; large results are "
            "bounded by limit and marked truncated."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "filters": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "column": {"type": "string"},
                            "operator": {
                                "type": "string",
                                "enum": ["eq", "ne", "gt", "gte", "lt", "lte", "contains",
                                         "not_contains", "startswith", "endswith", "in",
                                         "not_in", "isnull", "notnull"],
                            },
                            "value": {},
                        },
                        "required": ["column"],
                    },
                },
                "sort_by": {"type": "string"},
                "descending": {"type": "boolean", "default": False},
                "columns": {"type": "array", "items": {"type": "string"}},
                "aggregates": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "column": {"type": "string"},
                            "func": {"type": "string", "enum": ["count", "sum", "avg", "min", "max"]},
                            "as": {"type": "string"},
                        },
                        "required": ["func"],
                    },
                },
                "limit": {"type": "integer", "minimum": 1, "maximum": 10000, "default": 100},
                "offset": {"type": "integer", "minimum": 0, "default": 0},
                "distinct": {"type": "boolean", "default": False},
                "header": {"type": "boolean", "default": True},
                "delimiter": {"type": "string"},
                "data_format": {"type": "string", "enum": ["csv", "tsv", "json", "xml"]},
            },
            "required": ["path"],
        },
    },
    handler=lambda args, **kwargs: data_query_tool(
        args.get("path", ""),
        filters=args.get("filters"),
        sort_by=args.get("sort_by"),
        descending=bool(args.get("descending", False)),
        columns=args.get("columns"),
        aggregates=args.get("aggregates"),
        limit=int(args.get("limit", 100)),
        offset=int(args.get("offset", 0)),
        distinct=bool(args.get("distinct", False)),
        header=bool(args.get("header", True)),
        delimiter=args.get("delimiter"),
        data_format=args.get("data_format"),
        task_id=kwargs.get("task_id") or "default",
    ),
    emoji="🔎",
)

registry.register(
    name="data_convert",
    toolset="documents_write",
    schema={
        "name": "data_convert",
        "description": (
            "Convert CSV/TSV/JSON/XML to another tabular format inside the Prism "
            "workspace. Requires one-time Prism approval, then re-reads the output "
            "and compares row counts."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "input_path": {"type": "string"},
                "output_path": {"type": "string"},
                "output_format": {"type": "string", "enum": ["csv", "tsv", "json", "xml"]},
                "delimiter": {"type": "string"},
                "header": {"type": "boolean", "default": True},
            },
            "required": ["input_path", "output_path"],
        },
    },
    handler=lambda args, **kwargs: data_convert_tool(
        args.get("input_path", ""),
        args.get("output_path", ""),
        output_format=args.get("output_format"),
        delimiter=args.get("delimiter"),
        header=bool(args.get("header", True)),
        task_id=kwargs.get("task_id") or "default",
    ),
    emoji="🔁",
)

registry.register(
    name="sqlite_query",
    toolset="documents_read",
    schema={
        "name": "sqlite_query",
        "description": (
            "Run one SQL statement against a SQLite database inside the Prism "
            "workspace. Read-only by default (opened mode=ro and a write authorizer); "
            "writes need allow_write=true and one-time Prism approval. Returns columns, "
            "rows, row count, and truncation."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "db_path": {"type": "string"},
                "sql": {"type": "string"},
                "params": {"type": ["array", "object"]},
                "limit": {"type": "integer", "minimum": 1, "maximum": 10000, "default": 100},
                "allow_write": {"type": "boolean", "default": False},
            },
            "required": ["db_path", "sql"],
        },
    },
    handler=lambda args, **kwargs: sqlite_query_tool(
        args.get("db_path", ""),
        args.get("sql", ""),
        params=args.get("params"),
        limit=int(args.get("limit", 100)),
        allow_write=bool(args.get("allow_write", False)),
        task_id=kwargs.get("task_id") or "default",
    ),
    emoji="🗄️",
)

registry.register(
    name="archive_read",
    toolset="documents_read",
    schema={
        "name": "archive_read",
        "description": (
            "List or extract a zip/tar/7z archive inside the Prism workspace. "
            "action=list is read-only; action=extract needs destination and one-time "
            "Prism approval. Unsafe paths, symlinks, and traversal are rejected."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "action": {"type": "string", "enum": ["list", "extract"], "default": "list"},
                "destination": {"type": "string"},
                "members": {"type": "array", "items": {"type": "string"}},
                "limit": {"type": "integer", "minimum": 1, "maximum": 5000, "default": 500},
            },
            "required": ["path"],
        },
    },
    handler=lambda args, **kwargs: archive_read_tool(
        args.get("path", ""),
        action=args.get("action", "list"),
        destination=args.get("destination"),
        members=args.get("members"),
        limit=int(args.get("limit", 500)),
        task_id=kwargs.get("task_id") or "default",
    ),
    emoji="🗜️",
)

registry.register(
    name="archive_write",
    toolset="documents_write",
    schema={
        "name": "archive_write",
        "description": (
            "Create a zip, tar (optionally .gz/.bz2/.xz), or 7z archive from files "
            "and folders inside the Prism workspace. Requires one-time approval; "
            "symlinks are skipped and the archive is reopened to verify it."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "output_path": {"type": "string"},
                "sources": {"type": "array", "items": {"type": "string"}},
                "base_dir": {"type": "string", "description": "Optional root for stored relative paths."},
            },
            "required": ["output_path", "sources"],
        },
    },
    handler=lambda args, **kwargs: archive_write_tool(
        args.get("output_path", ""),
        args.get("sources"),
        base_dir=args.get("base_dir"),
        task_id=kwargs.get("task_id") or "default",
    ),
    emoji="📦",
)

registry.register(
    name="file_diff",
    toolset="documents_read",
    schema={
        "name": "file_diff",
        "description": (
            "Compare two files or two directories inside the Prism workspace. Text "
            "files get a unified diff; binary files are compared by SHA-256; directory "
            "comparison reports added, removed, and changed relative paths."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "path_a": {"type": "string"},
                "path_b": {"type": "string"},
                "context": {"type": "integer", "minimum": 0, "maximum": 50, "default": 3},
                "ignore_whitespace": {"type": "boolean", "default": False},
                "max_lines": {"type": "integer", "minimum": 20, "maximum": 5000, "default": 500},
            },
            "required": ["path_a", "path_b"],
        },
    },
    handler=lambda args, **kwargs: file_diff_tool(
        args.get("path_a", ""),
        args.get("path_b", ""),
        context=int(args.get("context", 3)),
        ignore_whitespace=bool(args.get("ignore_whitespace", False)),
        max_lines=int(args.get("max_lines", 500)),
        task_id=kwargs.get("task_id") or "default",
    ),
    emoji="🧾",
)

__all__ = [
    "archive_read_tool",
    "archive_write_tool",
    "data_convert_tool",
    "data_query_tool",
    "file_diff_tool",
    "sqlite_query_tool",
]
