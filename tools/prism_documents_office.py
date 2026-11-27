"""PDF, DOCX и XLSX: чтение, создание и правка через ленивые библиотеки.

Инструменты регистрируются в НЕ-prism наборах ``documents_read`` и
``documents_write``: ``tool_search`` видит их как отложенные (deferrable), а
``toolsets.py`` подключает эти наборы к возможностям Prism через
``prism_documents_read`` / ``prism_documents_write``.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from tools import prism_documents_common as common
from tools.prism_documents_common import (
    DocumentToolError,
    document_tool,
    ok_json,
    parse_page_range,
    preview_lines,
    require_module,
    resolve_input,
    resolve_input_directory,
    resolve_output,
)
from tools.registry import registry

logger = logging.getLogger(__name__)

_MAX_PDF_PAGES_DEFAULT = 200
_MAX_TABLE_ROWS = 5000


# ---------------------------------------------------------------------------
# PDF — чтение
# ---------------------------------------------------------------------------


def _pdf_metadata(reader: Any) -> dict[str, Any]:
    raw = getattr(reader, "metadata", None)
    if not raw:
        return {}
    fields = ("title", "author", "subject", "creator", "producer", "creation_date", "modification_date")
    result: dict[str, Any] = {}
    for field in fields:
        value = getattr(raw, field, None)
        if value not in (None, ""):
            result[field] = common.json_safe(value)
    return result


def _extract_page_tables(pdf: Any, page_index: int) -> list[list[list[str | None]]]:
    """Таблицы одной страницы; пустые/битые таблицы не валят чтение текста."""
    page = pdf.pages[page_index]
    tables = page.extract_tables() or []
    cleaned: list[list[list[str | None]]] = []
    for table in tables[:20]:
        rows = [[("" if cell is None else str(cell)) for cell in row] for row in table[:500]]
        if rows:
            cleaned.append(rows)
    return cleaned


@document_tool
def pdf_read_tool(
    path: str,
    *,
    pages: str | None = None,
    include_tables: bool = True,
    max_pages: int = _MAX_PDF_PAGES_DEFAULT,
    max_chars: int = 200_000,
    task_id: str = "default",
) -> str:
    """Прочитать текст, метаданные и таблицы PDF внутри рабочей папки Prism."""
    source = resolve_input(path, task_id)
    if source.suffix.lower() != ".pdf":
        raise DocumentToolError("pdf_source_invalid", path=str(source))
    pypdf = require_module("documents.pdf", "pypdf")
    try:
        reader = pypdf.PdfReader(str(source))
    except Exception as exc:  # noqa: BLE001 - pypdf raises many parser types
        raise DocumentToolError("pdf_read_failed", detail=str(exc)) from exc
    if getattr(reader, "is_encrypted", False):
        try:
            unlocked = reader.decrypt("")
        except Exception:  # noqa: BLE001
            unlocked = 0
        if not unlocked:
            raise DocumentToolError("pdf_encrypted")
    total = len(reader.pages)
    if total == 0:
        raise DocumentToolError("pdf_no_pages")

    selected = parse_page_range(pages, total) if pages else list(range(1, total + 1))
    truncated_by_pages = len(selected) > max(1, int(max_pages))
    if truncated_by_pages:
        selected = selected[: max(1, int(max_pages))]

    pdfplumber_doc = None
    table_warnings: list[str] = []
    if include_tables:
        try:
            pdfplumber = require_module("documents.pdf", "pdfplumber")
            pdfplumber_doc = pdfplumber.open(str(source))
        except DocumentToolError:
            raise
        except Exception as exc:  # noqa: BLE001
            table_warnings.append(f"Таблицы недоступны: {type(exc).__name__}")

    pages_out: list[dict[str, Any]] = []
    used_chars = 0
    truncated_by_chars = False
    try:
        for page_number in selected:
            index = page_number - 1
            try:
                text = reader.pages[index].extract_text() or ""
            except Exception as exc:  # noqa: BLE001
                raise DocumentToolError("pdf_read_failed", detail=str(exc)) from exc
            remaining = max(0, int(max_chars) - used_chars)
            if len(text) > remaining:
                text = text[:remaining]
                truncated_by_chars = True
            used_chars += len(text)
            entry: dict[str, Any] = {"page": page_number, "text": text}
            if include_tables:
                try:
                    entry["tables"] = _extract_page_tables(pdfplumber_doc, index) if pdfplumber_doc else []
                except Exception as exc:  # noqa: BLE001 - tables are best-effort
                    entry["tables"] = []
                    table_warnings.append(f"Страница {page_number}: таблицы не извлечены ({type(exc).__name__})")
            pages_out.append(entry)
    finally:
        if pdfplumber_doc is not None:
            try:
                pdfplumber_doc.close()
            except Exception:  # noqa: BLE001
                pass

    payload: dict[str, Any] = {
        "path": str(source),
        "page_count": total,
        "pages": pages_out,
        "metadata": _pdf_metadata(reader),
        "truncated": truncated_by_pages or truncated_by_chars,
    }
    if truncated_by_pages:
        payload["returned_pages"] = len(selected)
    if table_warnings:
        payload["warnings"] = table_warnings[:10]
    return ok_json(**payload)


# ---------------------------------------------------------------------------
# PDF — запись
# ---------------------------------------------------------------------------

_FONT_CANDIDATES: tuple[str, ...] = (
    "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/Library/Fonts/Arial Unicode.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "C:/Windows/Fonts/arial.ttf",
    "C:/Windows/Fonts/Arial.ttf",
)

_pdf_font_cache: tuple[str, str] | None | bool = False


def _pdf_unicode_font(pdfmetrics: Any, ttfont: Any) -> str | None:
    """Зарегистрировать TTF с кириллицей; None — подходящего шрифта нет."""
    global _pdf_font_cache
    if _pdf_font_cache is not False:
        return _pdf_font_cache[0] if _pdf_font_cache else None
    for candidate in _FONT_CANDIDATES:
        path = Path(candidate)
        if not path.is_file():
            continue
        try:
            pdfmetrics.registerFont(ttfont("PrismSans", str(path)))
            _pdf_font_cache = ("PrismSans", str(path))
            return "PrismSans"
        except Exception as exc:  # noqa: BLE001 - try the next candidate
            logger.debug("PDF font %s rejected: %s", path, exc)
    _pdf_font_cache = None
    return None


def _wrap_pdf_line(text: str, font_name: str, size: float, width: float, pdfmetrics: Any) -> list[str]:
    """Разбить строку по ширине страницы, не теряя длинные слова."""
    if not text:
        return [""]
    words = text.split(" ")
    lines: list[str] = []
    current = ""
    for word in words:
        candidate = f"{current} {word}".strip()
        if pdfmetrics.stringWidth(candidate, font_name, size) <= width:
            current = candidate
            continue
        if current:
            lines.append(current)
        current = ""
        while word and pdfmetrics.stringWidth(word, font_name, size) > width:
            cut = len(word)
            while cut > 1 and pdfmetrics.stringWidth(word[:cut], font_name, size) > width:
                cut -= 1
            lines.append(word[:cut])
            word = word[cut:]
        current = word
    lines.append(current)
    return lines


def _draw_pdf_page(canvas: Any, text: str, font_name: str, pdfmetrics: Any) -> None:
    from reportlab.lib.pagesizes import A4

    page_width, page_height = A4
    margin = 56
    font_size = 11
    leading = 15
    y = page_height - margin
    for paragraph in str(text).split("\n"):
        for line in _wrap_pdf_line(paragraph, font_name, font_size, page_width - 2 * margin, pdfmetrics):
            if y < margin:
                canvas.showPage()
                y = page_height - margin
            canvas.setFont(font_name, font_size)
            canvas.drawString(margin, y, line)
            y -= leading


def _create_pdf(output: Path, pages: list[str], title: str, author: str) -> None:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.pdfgen import canvas as pdf_canvas

    font_name = _pdf_unicode_font(pdfmetrics, TTFont)
    if font_name is None:
        joined = "\n".join(pages)
        try:
            joined.encode("latin-1")
        except UnicodeEncodeError as exc:
            raise DocumentToolError("pdf_font_unavailable") from exc
        font_name = "Helvetica"

    pdf = pdf_canvas.Canvas(str(output), pagesize=A4)
    if title:
        pdf.setTitle(title)
    if author:
        pdf.setAuthor(author)
    for page_text in pages:
        _draw_pdf_page(pdf, page_text, font_name, pdfmetrics)
        pdf.showPage()
    pdf.save()


def _verify_pdf(path: Path, expected_pages: int | None = None) -> int:
    pypdf = require_module("documents.pdf", "pypdf")
    try:
        reader = pypdf.PdfReader(str(path))
        count = len(reader.pages)
    except Exception as exc:  # noqa: BLE001
        raise DocumentToolError("pdf_verify_failed", detail=str(exc)) from exc
    if expected_pages is not None and count != expected_pages:
        raise DocumentToolError("pdf_verify_failed", detail=f"страниц {count}, ожидалось {expected_pages}")
    return count


def _split_outputs(source: Path, output_dir: Path, ranges: list[str] | None) -> list[tuple[Path, list[int]]]:
    pypdf = require_module("documents.pdf", "pypdf")
    try:
        total = len(pypdf.PdfReader(str(source)).pages)
    except Exception as exc:  # noqa: BLE001
        raise DocumentToolError("pdf_read_failed", detail=str(exc)) from exc
    if total == 0:
        raise DocumentToolError("pdf_no_pages")
    plans: list[tuple[Path, list[int]]] = []
    if ranges:
        if len(ranges) > 200:
            raise DocumentToolError("pdf_split_too_many", count=len(ranges), limit=200)
        for spec in ranges:
            numbers = parse_page_range(spec, total)
            label = spec.strip().replace(",", "_").replace("-", "-")
            plans.append((output_dir / f"{source.stem}-{label}.pdf", [n - 1 for n in numbers]))
    else:
        if total > 200:
            raise DocumentToolError("pdf_split_too_many", count=total, limit=200)
        width = max(3, len(str(total)))
        plans = [
            (output_dir / f"{source.stem}-{index + 1:0{width}d}.pdf", [index])
            for index in range(total)
        ]
    return plans


@document_tool
def pdf_write_tool(
    output_path: str,
    *,
    action: str = "create",
    pages: list[str] | None = None,
    sources: list[str] | None = None,
    source: str | None = None,
    output_dir: str | None = None,
    ranges: list[str] | None = None,
    title: str = "",
    author: str = "",
    task_id: str = "default",
) -> str:
    """Создать, склеить или разбить PDF; запись только после подтверждения."""
    common.ensure_feature("documents.pdf")
    normalized = str(action or "create").strip().lower()
    if normalized == "create":
        if not isinstance(pages, list) or not pages:
            raise DocumentToolError("pdf_pages_required")
        page_texts = ["" if item is None else str(item) for item in pages]
        target = resolve_output(output_path, task_id)
        common.request_write_approval(
            "pdf_write",
            [target],
            task_id=task_id,
            preview=f"Создать PDF: {len(page_texts)} стр.\n\n" + preview_lines(page_texts),
        )
        try:
            _create_pdf(target, page_texts, title, author)
        except DocumentToolError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise DocumentToolError("pdf_write_failed", detail=str(exc)) from exc
        count = _verify_pdf(target, len(page_texts))
        return ok_json(path=str(target), action="create", page_count=count, size_bytes=target.stat().st_size)

    if normalized == "merge":
        if not isinstance(sources, list) or not sources:
            raise DocumentToolError("pdf_sources_required")
        input_paths = [resolve_input(item, task_id) for item in sources]
        for item in input_paths:
            if item.suffix.lower() != ".pdf":
                raise DocumentToolError("pdf_source_invalid", path=str(item))
        target = resolve_output(output_path, task_id)
        common.request_write_approval(
            "pdf_write",
            [target],
            task_id=task_id,
            preview="Склеить PDF:\n" + preview_lines(str(item) for item in input_paths),
        )
        pypdf = require_module("documents.pdf", "pypdf")
        try:
            writer = pypdf.PdfWriter()
            for item in input_paths:
                writer.append(str(item))
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("wb") as handle:
                writer.write(handle)
        except Exception as exc:  # noqa: BLE001
            raise DocumentToolError("pdf_write_failed", detail=str(exc)) from exc
        count = _verify_pdf(target)
        return ok_json(
            path=str(target), action="merge", page_count=count,
            sources=[str(item) for item in input_paths], size_bytes=target.stat().st_size,
        )

    if normalized == "split":
        if not source:
            raise DocumentToolError("path_required")
        source_path = resolve_input(source, task_id)
        if source_path.suffix.lower() != ".pdf":
            raise DocumentToolError("pdf_source_invalid", path=str(source_path))
        destination = resolve_input_directory(output_dir, task_id) if output_dir else source_path.parent
        plans = _split_outputs(source_path, destination, ranges)
        common.request_write_approval(
            "pdf_write",
            [path for path, _ in plans],
            task_id=task_id,
            preview=f"Разбить PDF на {len(plans)} файл(ов):\n"
            + preview_lines(str(path) for path, _ in plans),
        )
        pypdf = require_module("documents.pdf", "pypdf")
        try:
            reader = pypdf.PdfReader(str(source_path))
            written: list[dict[str, Any]] = []
            for target, indices in plans:
                writer = pypdf.PdfWriter()
                for index in indices:
                    writer.add_page(reader.pages[index])
                with target.open("wb") as handle:
                    writer.write(handle)
                written.append({"path": str(target), "page_count": len(indices)})
        except Exception as exc:  # noqa: BLE001
            raise DocumentToolError("pdf_write_failed", detail=str(exc)) from exc
        for item in written:
            _verify_pdf(Path(item["path"]), item["page_count"])
        return ok_json(
            action="split", source=str(source_path),
            outputs=written, output_count=len(written),
        )

    raise DocumentToolError(
        "invalid_argument", name="action", detail="допустимы create, merge, split"
    )


# ---------------------------------------------------------------------------
# DOCX
# ---------------------------------------------------------------------------


@document_tool
def docx_read_tool(
    path: str,
    *,
    include_tables: bool = True,
    include_empty: bool = False,
    max_paragraphs: int = 2000,
    max_chars: int = 200_000,
    task_id: str = "default",
) -> str:
    """Прочитать абзацы, таблицы и свойства DOCX."""
    source = resolve_input(path, task_id)
    if source.suffix.lower() == ".doc":
        raise DocumentToolError("docx_format_unsupported")
    docx = require_module("documents.docx", "docx")
    try:
        document = docx.Document(str(source))
    except Exception as exc:  # noqa: BLE001
        raise DocumentToolError("docx_read_failed", detail=str(exc)) from exc

    paragraphs: list[dict[str, Any]] = []
    used_chars = 0
    truncated = False
    for index, paragraph in enumerate(document.paragraphs):
        if len(paragraphs) >= max(0, int(max_paragraphs)):
            truncated = True
            break
        text = paragraph.text or ""
        if not text.strip() and not include_empty:
            continue
        if used_chars + len(text) > max(0, int(max_chars)):
            text = text[: max(0, int(max_chars) - used_chars)]
            truncated = True
        used_chars += len(text)
        try:
            style = paragraph.style.name if paragraph.style is not None else ""
        except Exception:  # noqa: BLE001
            style = ""
        paragraphs.append({"index": index, "style": style, "text": text})
        if truncated:
            break

    tables: list[list[list[str]]] = []
    if include_tables:
        for table in document.tables[:50]:
            rows: list[list[str]] = []
            for row in table.rows[:500]:
                rows.append([cell.text or "" for cell in row.cells])
            if rows:
                tables.append(rows)

    props = document.core_properties
    metadata = {
        key: common.json_safe(getattr(props, key, None))
        for key in ("title", "author", "subject", "created", "modified", "last_modified_by", "revision")
        if getattr(props, key, None) not in (None, "")
    }
    return ok_json(
        path=str(source),
        paragraphs=paragraphs,
        paragraph_count=len(document.paragraphs),
        tables=tables,
        table_count=len(document.tables),
        metadata=metadata,
        truncated=truncated,
    )


def _validate_docx_blocks(blocks: Any) -> list[dict[str, Any]]:
    if not isinstance(blocks, list) or not blocks:
        raise DocumentToolError("docx_blocks_required")
    normalized: list[dict[str, Any]] = []
    allowed = {"heading", "paragraph", "bullet", "numbered", "table", "page_break"}
    for index, block in enumerate(blocks, start=1):
        if not isinstance(block, dict):
            raise DocumentToolError("docx_block_invalid", index=index, detail="ожидался объект")
        kind = str(block.get("type") or "paragraph").strip().lower()
        if kind not in allowed:
            raise DocumentToolError(
                "docx_block_invalid", index=index,
                detail=f"неизвестный тип {kind}; допустимы {', '.join(sorted(allowed))}",
            )
        item = dict(block)
        item["type"] = kind
        if kind in {"heading", "paragraph", "bullet", "numbered"}:
            if not isinstance(item.get("text"), str):
                raise DocumentToolError("docx_block_invalid", index=index, detail="нужен текст")
        if kind == "heading":
            level = item.get("level", 1)
            if not isinstance(level, int) or not 1 <= level <= 9:
                raise DocumentToolError("docx_block_invalid", index=index, detail="level должен быть 1–9")
        if kind == "table":
            rows = item.get("rows")
            if not isinstance(rows, list) or not rows or not all(isinstance(row, list) for row in rows):
                raise DocumentToolError("docx_block_invalid", index=index, detail="rows должен быть непустым списком строк")
            if any(not row for row in rows):
                raise DocumentToolError("docx_block_invalid", index=index, detail="строка таблицы не может быть пустой")
        normalized.append(item)
    return normalized


@document_tool
def docx_write_tool(
    output_path: str,
    blocks: list[dict[str, Any]] | None,
    *,
    title: str = "",
    author: str = "",
    overwrite: bool = True,
    task_id: str = "default",
) -> str:
    """Создать DOCX из блоков (заголовки, абзацы, списки, таблицы) после подтверждения."""
    normalized = _validate_docx_blocks(blocks)
    target = resolve_output(output_path, task_id)
    if target.exists() and not overwrite:
        raise DocumentToolError("output_exists", path=str(target))
    preview = [f"{item['type']}: {item.get('text', '')}" for item in normalized]
    common.request_write_approval(
        "docx_write",
        [target],
        task_id=task_id,
        preview=f"Создать DOCX ({len(normalized)} блоков):\n" + preview_lines(preview),
    )
    docx = require_module("documents.docx", "docx")
    try:
        document = docx.Document()
        if title:
            document.core_properties.title = title
        if author:
            document.core_properties.author = author
        for item in normalized:
            kind = item["type"]
            if kind == "heading":
                document.add_heading(item["text"], level=int(item.get("level", 1)))
            elif kind == "bullet":
                document.add_paragraph(item["text"], style="List Bullet")
            elif kind == "numbered":
                document.add_paragraph(item["text"], style="List Number")
            elif kind == "table":
                rows = item["rows"]
                columns = max(len(row) for row in rows)
                table = document.add_table(rows=len(rows), cols=columns)
                table.style = item.get("style") or "Table Grid"
                for row_index, row in enumerate(rows):
                    for column_index, value in enumerate(row):
                        table.cell(row_index, column_index).text = "" if value is None else str(value)
            elif kind == "page_break":
                document.add_page_break()
            else:
                paragraph = document.add_paragraph(item["text"])
                if item.get("bold"):
                    for run in paragraph.runs:
                        run.bold = True
                if item.get("italic"):
                    for run in paragraph.runs:
                        run.italic = True
        document.save(str(target))
    except DocumentToolError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise DocumentToolError("docx_write_failed", detail=str(exc)) from exc
    try:
        reopened = docx.Document(str(target))
        paragraph_count = len(reopened.paragraphs)
    except Exception as exc:  # noqa: BLE001
        raise DocumentToolError("docx_verify_failed", detail=str(exc)) from exc
    return ok_json(
        path=str(target), paragraph_count=paragraph_count,
        block_count=len(normalized), size_bytes=target.stat().st_size,
    )


# ---------------------------------------------------------------------------
# XLSX
# ---------------------------------------------------------------------------


def _xlsx_value(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return common.json_safe(value)


@document_tool
def xlsx_read_tool(
    path: str,
    *,
    sheet: str | None = None,
    max_rows: int = 200,
    max_cols: int = 60,
    data_only: bool = False,
    task_id: str = "default",
) -> str:
    """Прочитать листы XLSX (значения или формулы) с ограничением размера."""
    source = resolve_input(path, task_id)
    openpyxl = require_module("documents.xlsx", "openpyxl")
    try:
        workbook = openpyxl.load_workbook(str(source), read_only=True, data_only=bool(data_only))
    except Exception as exc:  # noqa: BLE001
        raise DocumentToolError("xlsx_read_failed", detail=str(exc)) from exc

    try:
        names = list(workbook.sheetnames)
        if sheet:
            if sheet not in names:
                raise DocumentToolError("xlsx_sheet_not_found", name=sheet)
            selected = [sheet]
        else:
            selected = names[:20]

        sheets_out: list[dict[str, Any]] = []
        for name in selected:
            worksheet = workbook[name]
            rows: list[list[Any]] = []
            row_limit = max(1, int(max_rows))
            col_limit = max(1, int(max_cols))
            for row in worksheet.iter_rows(max_row=row_limit, max_col=col_limit, values_only=True):
                values = list(row)
                while values and values[-1] is None:
                    values.pop()
                rows.append([_xlsx_value(value) for value in values])
            while rows and not rows[-1]:
                rows.pop()
            sheet_max_row = int(getattr(worksheet, "max_row", 0) or 0)
            sheet_max_column = int(getattr(worksheet, "max_column", 0) or 0)
            sheets_out.append({
                "name": name,
                "max_row": sheet_max_row or len(rows),
                "max_column": sheet_max_column or max((len(row) for row in rows), default=0),
                "rows": rows,
                "truncated": bool(
                    (sheet_max_row and sheet_max_row > row_limit)
                    or (sheet_max_column and sheet_max_column > col_limit)
                ),
            })
        payload: dict[str, Any] = {
            "path": str(source),
            "sheet_names": names,
            "sheets": sheets_out,
            "truncated": len(names) > len(selected),
        }
        if len(names) > len(selected):
            payload["omitted_sheets"] = names[len(selected):]
        return ok_json(**payload)
    finally:
        try:
            workbook.close()
        except Exception:  # noqa: BLE001
            pass


_INVALID_SHEET_CHARS = set('[]:*?/\\')


def _validate_xlsx_sheets(sheets: Any) -> list[dict[str, Any]]:
    if not isinstance(sheets, list) or not sheets:
        raise DocumentToolError("xlsx_sheets_required")
    normalized: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, sheet in enumerate(sheets, start=1):
        if not isinstance(sheet, dict):
            raise DocumentToolError("xlsx_sheet_invalid", index=index, detail="ожидался объект")
        name = str(sheet.get("name") or f"Sheet{index}").strip()
        if not name or len(name) > 31 or any(char in _INVALID_SHEET_CHARS for char in name):
            raise DocumentToolError(
                "xlsx_sheet_invalid", index=index,
                detail="имя листа должно быть 1–31 символов без []:*?/\\",
            )
        if name.lower() in seen:
            raise DocumentToolError("xlsx_sheet_invalid", index=index, detail="имена листов повторяются")
        seen.add(name.lower())
        rows = sheet.get("rows")
        if not isinstance(rows, list) or not all(isinstance(row, list) for row in rows):
            raise DocumentToolError("xlsx_sheet_invalid", index=index, detail="rows должен быть списком строк")
        normalized.append({"name": name, "rows": rows, "freeze_header": bool(sheet.get("freeze_header"))})
    return normalized


@document_tool
def xlsx_write_tool(
    output_path: str,
    sheets: list[dict[str, Any]] | None,
    *,
    task_id: str = "default",
) -> str:
    """Создать XLSX из листов со строками после подтверждения."""
    normalized = _validate_xlsx_sheets(sheets)
    target = resolve_output(output_path, task_id)
    common.request_write_approval(
        "xlsx_write",
        [target],
        task_id=task_id,
        preview=f"Создать XLSX ({len(normalized)} листов):\n"
        + preview_lines(f"{item['name']}: {len(item['rows'])} строк" for item in normalized),
    )
    openpyxl = require_module("documents.xlsx", "openpyxl")
    try:
        workbook = openpyxl.Workbook()
        default = workbook.active
        for index, sheet in enumerate(normalized):
            worksheet = default if index == 0 else workbook.create_sheet()
            worksheet.title = sheet["name"]
            for row_index, row in enumerate(sheet["rows"], start=1):
                for column_index, value in enumerate(row, start=1):
                    if isinstance(value, (list, dict)):
                        value = json.dumps(value, ensure_ascii=False)
                    if isinstance(value, str) and len(value) > 32767:
                        raise DocumentToolError(
                            "xlsx_cell_too_long",
                            cell=worksheet.cell(row=row_index, column=column_index).coordinate,
                        )
                    worksheet.cell(row=row_index, column=column_index, value=value)
            if sheet["freeze_header"] and sheet["rows"]:
                worksheet.freeze_panes = "A2"
        workbook.save(str(target))
    except DocumentToolError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise DocumentToolError("xlsx_write_failed", detail=str(exc)) from exc
    try:
        reopened = openpyxl.load_workbook(str(target), read_only=True)
        names = list(reopened.sheetnames)
        reopened.close()
    except Exception as exc:  # noqa: BLE001
        raise DocumentToolError("xlsx_verify_failed", detail=str(exc)) from exc
    return ok_json(
        path=str(target), sheet_count=len(names), sheet_names=names,
        size_bytes=target.stat().st_size,
    )


# ---------------------------------------------------------------------------
# Регистрация
# ---------------------------------------------------------------------------

registry.register(
    name="pdf_read",
    toolset="documents_read",
    schema={
        "name": "pdf_read",
        "description": (
            "Read a PDF inside the Prism workspace: page text, metadata, and tables. "
            "Use pages to select a range (for example \"1-3,7\"), include_tables=false "
            "to skip table extraction, and max_chars to bound the result."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "PDF path, absolute or relative to the workspace."},
                "pages": {"type": "string", "description": "1-based page range such as \"1-3,7\" or \"4-\"."},
                "include_tables": {"type": "boolean", "default": True},
                "max_pages": {"type": "integer", "minimum": 1, "maximum": 1000, "default": 200},
                "max_chars": {"type": "integer", "minimum": 1000, "maximum": 2000000, "default": 200000},
            },
            "required": ["path"],
        },
    },
    handler=lambda args, **kwargs: pdf_read_tool(
        args.get("path", ""),
        pages=args.get("pages"),
        include_tables=bool(args.get("include_tables", True)),
        max_pages=int(args.get("max_pages", 200)),
        max_chars=int(args.get("max_chars", 200000)),
        task_id=kwargs.get("task_id") or "default",
    ),
    emoji="📕",
)

registry.register(
    name="pdf_write",
    toolset="documents_write",
    schema={
        "name": "pdf_write",
        "description": (
            "Create, merge, or split PDF files inside the Prism workspace. Every write "
            "requires one-time Prism approval. action=create needs pages (each string is "
            "one page); action=merge needs sources; action=split needs source and "
            "optionally output_dir/ranges (each range becomes one file)."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "output_path": {"type": "string", "description": "Output PDF path (create/merge)."},
                "action": {"type": "string", "enum": ["create", "merge", "split"], "default": "create"},
                "pages": {"type": "array", "items": {"type": "string"}, "description": "Page texts for action=create."},
                "sources": {"type": "array", "items": {"type": "string"}, "description": "PDF paths for action=merge."},
                "source": {"type": "string", "description": "PDF path for action=split."},
                "output_dir": {"type": "string", "description": "Directory for split outputs; defaults to the source folder."},
                "ranges": {"type": "array", "items": {"type": "string"}, "description": "Split ranges such as [\"1-3\", \"4-\"]."},
                "title": {"type": "string"},
                "author": {"type": "string"},
            },
            "required": [],
        },
    },
    handler=lambda args, **kwargs: pdf_write_tool(
        args.get("output_path", ""),
        action=args.get("action", "create"),
        pages=args.get("pages"),
        sources=args.get("sources"),
        source=args.get("source"),
        output_dir=args.get("output_dir"),
        ranges=args.get("ranges"),
        title=args.get("title", ""),
        author=args.get("author", ""),
        task_id=kwargs.get("task_id") or "default",
    ),
    emoji="📄",
)

registry.register(
    name="docx_read",
    toolset="documents_read",
    schema={
        "name": "docx_read",
        "description": (
            "Read a DOCX file inside the Prism workspace: paragraphs with styles, tables, "
            "and document properties. Limits bound huge documents and mark truncation."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "include_tables": {"type": "boolean", "default": True},
                "include_empty": {"type": "boolean", "default": False},
                "max_paragraphs": {"type": "integer", "minimum": 1, "maximum": 10000, "default": 2000},
                "max_chars": {"type": "integer", "minimum": 1000, "maximum": 2000000, "default": 200000},
            },
            "required": ["path"],
        },
    },
    handler=lambda args, **kwargs: docx_read_tool(
        args.get("path", ""),
        include_tables=bool(args.get("include_tables", True)),
        include_empty=bool(args.get("include_empty", False)),
        max_paragraphs=int(args.get("max_paragraphs", 2000)),
        max_chars=int(args.get("max_chars", 200000)),
        task_id=kwargs.get("task_id") or "default",
    ),
    emoji="📘",
)

registry.register(
    name="docx_write",
    toolset="documents_write",
    schema={
        "name": "docx_write",
        "description": (
            "Create a DOCX file from structured blocks after one-time Prism approval. "
            "Block types: heading (text, level), paragraph (text, bold, italic), bullet, "
            "numbered, table (rows: array of arrays), page_break."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "output_path": {"type": "string"},
                "blocks": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "type": {"type": "string", "enum": ["heading", "paragraph", "bullet", "numbered", "table", "page_break"]},
                            "text": {"type": "string"},
                            "level": {"type": "integer", "minimum": 1, "maximum": 9},
                            "bold": {"type": "boolean"},
                            "italic": {"type": "boolean"},
                            "rows": {"type": "array", "items": {"type": "array", "items": {"type": ["string", "number", "boolean", "null"]}}},
                            "style": {"type": "string"},
                        },
                        "required": ["type"],
                    },
                },
                "title": {"type": "string"},
                "author": {"type": "string"},
                "overwrite": {"type": "boolean", "default": True},
            },
            "required": ["output_path", "blocks"],
        },
    },
    handler=lambda args, **kwargs: docx_write_tool(
        args.get("output_path", ""),
        args.get("blocks"),
        title=args.get("title", ""),
        author=args.get("author", ""),
        overwrite=bool(args.get("overwrite", True)),
        task_id=kwargs.get("task_id") or "default",
    ),
    emoji="📝",
)

registry.register(
    name="xlsx_read",
    toolset="documents_read",
    schema={
        "name": "xlsx_read",
        "description": (
            "Read XLSX sheets inside the Prism workspace. Returns cell values (formulas "
            "when data_only=false), sheet names, dimensions, and truncation flags. Use "
            "sheet to read one named sheet."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "sheet": {"type": "string"},
                "max_rows": {"type": "integer", "minimum": 1, "maximum": 5000, "default": 200},
                "max_cols": {"type": "integer", "minimum": 1, "maximum": 500, "default": 60},
                "data_only": {"type": "boolean", "default": False},
            },
            "required": ["path"],
        },
    },
    handler=lambda args, **kwargs: xlsx_read_tool(
        args.get("path", ""),
        sheet=args.get("sheet"),
        max_rows=int(args.get("max_rows", 200)),
        max_cols=int(args.get("max_cols", 60)),
        data_only=bool(args.get("data_only", False)),
        task_id=kwargs.get("task_id") or "default",
    ),
    emoji="📗",
)

registry.register(
    name="xlsx_write",
    toolset="documents_write",
    schema={
        "name": "xlsx_write",
        "description": (
            "Create an XLSX workbook from named sheets of rows after one-time Prism "
            "approval. Each sheet is {name, rows: array of arrays, freeze_header}. "
            "Strings starting with = are written as formulas."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "output_path": {"type": "string"},
                "sheets": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "name": {"type": "string"},
                            "rows": {"type": "array", "items": {"type": "array", "items": {}}},
                            "freeze_header": {"type": "boolean"},
                        },
                        "required": ["name", "rows"],
                    },
                },
            },
            "required": ["output_path", "sheets"],
        },
    },
    handler=lambda args, **kwargs: xlsx_write_tool(
        args.get("output_path", ""),
        args.get("sheets"),
        task_id=kwargs.get("task_id") or "default",
    ),
    emoji="📊",
)

__all__ = [
    "docx_read_tool",
    "docx_write_tool",
    "pdf_read_tool",
    "pdf_write_tool",
    "xlsx_read_tool",
    "xlsx_write_tool",
]
