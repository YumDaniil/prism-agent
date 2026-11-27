"""Инструменты документов и данных Prism 0.1.6.1: успех и ошибочные ветки.

Каждый инструмент проверяется на реальном файле; записи идут через
подменённый мост подтверждений, поэтому тесты не зависят от живого окна
Prism и проверяют, что отказ действительно ничего не меняет.
"""

from __future__ import annotations

import json
import sqlite3
import tarfile
import uuid
import zipfile
from pathlib import Path

import pytest


def _payload(raw: str) -> dict:
    return json.loads(raw)


@pytest.fixture(autouse=True)
def _reset_lazy_cache():
    from tools import prism_documents_common as common

    common.clear_ensured_cache()
    yield
    common.clear_ensured_cache()


@pytest.fixture
def workspace(tmp_path):
    from tools.prism_workspace import clear_workspace_scope, register_workspace_scope

    task_id = f"doc-test-{uuid.uuid4().hex[:10]}"
    register_workspace_scope(task_id, tmp_path)
    try:
        yield tmp_path, task_id
    finally:
        clear_workspace_scope(task_id)


@pytest.fixture
def approve(monkeypatch):
    from tools import prism_documents_common as common

    calls: list[dict] = []

    def fake(tool_name, paths, *, task_id, preview=""):
        calls.append({"tool": tool_name, "paths": [str(path) for path in paths], "preview": preview})

    monkeypatch.setattr(common, "request_write_approval", fake)
    return calls


@pytest.fixture
def deny(monkeypatch):
    from tools import prism_documents_common as common

    def fake(*_args, **_kwargs):
        raise common.DocumentToolError("approval_denied")

    monkeypatch.setattr(common, "request_write_approval", fake)


def _require_pdf():
    pytest.importorskip("pypdf")
    pytest.importorskip("pdfplumber")
    pytest.importorskip("reportlab")
    # The agent runtime can put another interpreter's site-packages on PYTHONPATH;
    # a Pillow built for a different ABI then shadows the venv copy.  Reportlab
    # imports PIL at save time, so skip only that broken combination.
    try:
        import PIL  # noqa: F401
    except ImportError:
        return
    try:
        from PIL import _imaging  # noqa: F401
    except Exception:
        pytest.skip("Pillow в PYTHONPATH несовместим с этим интерпретатором")


def _require_docx():
    pytest.importorskip("docx")


def _require_xlsx():
    pytest.importorskip("openpyxl")


# ---------------------------------------------------------------------------
# PDF
# ---------------------------------------------------------------------------


def test_pdf_write_and_read_roundtrip(workspace, approve):
    _require_pdf()
    from tools.prism_documents_office import pdf_read_tool, pdf_write_tool

    root, task_id = workspace
    created = _payload(pdf_write_tool(
        "note.pdf", pages=["Первый абзац", "Второй абзац"], title="Заголовок", task_id=task_id,
    ))
    assert created["success"] is True
    assert created["path"] == str(root / "note.pdf")
    assert created["page_count"] == 2
    assert approve[0]["tool"] == "pdf_write"

    read = _payload(pdf_read_tool("note.pdf", task_id=task_id))
    assert read["success"] is True
    assert read["path"] == str(root / "note.pdf")
    assert read["page_count"] == 2
    assert "Первый" in read["pages"][0]["text"]
    assert "Второй" in read["pages"][1]["text"]
    assert read["metadata"]["title"] == "Заголовок"
    assert "tables" in read["pages"][0]


def test_pdf_read_extracts_tables(workspace):
    _require_pdf()
    reportlab_table = pytest.importorskip("reportlab.platypus")
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from tools.prism_documents_office import pdf_read_tool

    root, task_id = workspace
    document = reportlab_table.SimpleDocTemplate(str(root / "table.pdf"), pagesize=A4)
    table = reportlab_table.Table([["Name", "Qty"], ["apple", "3"]])
    table.setStyle(reportlab_table.TableStyle([("GRID", (0, 0), (-1, -1), 1, colors.black)]))
    document.build([table])
    result = _payload(pdf_read_tool("table.pdf", task_id=task_id))
    assert result["success"] is True
    assert result["pages"][0]["tables"][0] == [["Name", "Qty"], ["apple", "3"]]


def test_pdf_read_page_selection(workspace, approve):
    _require_pdf()
    from tools.prism_documents_office import pdf_read_tool, pdf_write_tool

    _, task_id = workspace
    pdf_write_tool("three.pdf", pages=["one", "two", "three"], task_id=task_id)
    read = _payload(pdf_read_tool("three.pdf", pages="2-3", task_id=task_id))
    assert [page["page"] for page in read["pages"]] == [2, 3]
    assert read["truncated"] is False


def test_pdf_read_rejects_non_pdf_and_missing_file(workspace):
    _require_pdf()
    from tools.prism_documents_office import pdf_read_tool

    root, task_id = workspace
    (root / "note.txt").write_text("text", encoding="utf-8")
    wrong = _payload(pdf_read_tool("note.txt", task_id=task_id))
    missing = _payload(pdf_read_tool("absent.pdf", task_id=task_id))
    assert wrong["code"] == "pdf_source_invalid"
    assert missing["code"] == "path_not_found"


def test_pdf_read_invalid_document_is_russian_error(workspace):
    _require_pdf()
    from tools.prism_documents_office import pdf_read_tool

    root, task_id = workspace
    (root / "broken.pdf").write_bytes(b"%PDF-1.4\nnot really a pdf")
    result = _payload(pdf_read_tool("broken.pdf", task_id=task_id))
    assert result["success"] is False
    assert result["code"] == "pdf_read_failed"
    assert result["error"].startswith("Не удалось прочитать PDF")


def test_pdf_read_encrypted_is_reported(workspace):
    pypdf = pytest.importorskip("pypdf")
    from tools.prism_documents_office import pdf_read_tool

    root, task_id = workspace
    writer = pypdf.PdfWriter()
    writer.add_blank_page(width=100, height=100)
    writer.encrypt("secret")
    with (root / "locked.pdf").open("wb") as handle:
        writer.write(handle)
    result = _payload(pdf_read_tool("locked.pdf", task_id=task_id))
    assert result["code"] == "pdf_encrypted"
    assert "парол" in result["error"].lower()


def test_pdf_write_merge(workspace, approve):
    _require_pdf()
    from tools.prism_documents_office import pdf_read_tool, pdf_write_tool

    _, task_id = workspace
    pdf_write_tool("a.pdf", pages=["A"], task_id=task_id)
    pdf_write_tool("b.pdf", pages=["B1", "B2"], task_id=task_id)
    merged = _payload(pdf_write_tool(
        "merged.pdf", action="merge", sources=["a.pdf", "b.pdf"], task_id=task_id,
    ))
    assert merged["success"] is True
    assert merged["page_count"] == 3
    assert _payload(pdf_read_tool("merged.pdf", task_id=task_id))["page_count"] == 3


def test_pdf_write_split_ranges(workspace, approve):
    _require_pdf()
    from tools.prism_documents_office import pdf_read_tool, pdf_write_tool

    root, task_id = workspace
    pdf_write_tool("all.pdf", pages=["1", "2", "3"], task_id=task_id)
    split = _payload(pdf_write_tool(
        "", action="split", source="all.pdf", output_dir=".", ranges=["1-2", "3"], task_id=task_id,
    ))
    assert split["success"] is True
    assert split["output_count"] == 2
    assert {Path(item["path"]).name for item in split["outputs"]} == {"all-1-2.pdf", "all-3.pdf"}
    assert all(Path(item["path"]).is_absolute() for item in split["outputs"])
    assert _payload(pdf_read_tool("all-1-2.pdf", task_id=task_id))["page_count"] == 2
    assert (root / "all-3.pdf").exists()


def test_pdf_write_requires_pages_and_rejects_bad_range(workspace, approve):
    _require_pdf()
    from tools.prism_documents_office import pdf_write_tool

    _, task_id = workspace
    empty = _payload(pdf_write_tool("x.pdf", pages=[], task_id=task_id))
    assert empty["code"] == "pdf_pages_required"

    created = _payload(pdf_write_tool("x.pdf", pages=["one"], task_id=task_id))
    assert created["success"] is True
    bad = _payload(pdf_write_tool(
        "", action="split", source="x.pdf", ranges=["2-9"], task_id=task_id,
    ))
    assert bad["code"] == "pdf_page_range_invalid"


def test_pdf_write_reports_missing_dependency(workspace, monkeypatch):
    from tools import prism_documents_common as common
    from tools.prism_documents_office import pdf_write_tool

    def fail(*_args, **_kwargs):
        raise common.DocumentToolError(
            "dependency_unavailable", format="PDF", detail="нет доступа к индексу"
        )

    monkeypatch.setattr(common, "ensure_feature", fail)
    _, task_id = workspace
    result = _payload(pdf_write_tool("x.pdf", pages=["x"], task_id=task_id))
    assert result["code"] == "dependency_unavailable"
    assert "PDF" in result["error"]


def test_pdf_write_approval_denied_writes_nothing(workspace, deny):
    _require_pdf()
    from tools.prism_documents_office import pdf_write_tool

    root, task_id = workspace
    result = _payload(pdf_write_tool("denied.pdf", pages=["secret"], task_id=task_id))
    assert result["success"] is False
    assert result["code"] == "approval_denied"
    assert not (root / "denied.pdf").exists()


# ---------------------------------------------------------------------------
# DOCX
# ---------------------------------------------------------------------------


def test_docx_write_and_read_roundtrip(workspace, approve):
    _require_docx()
    from tools.prism_documents_office import docx_read_tool, docx_write_tool

    root, task_id = workspace
    written = _payload(docx_write_tool(
        "report.docx",
        [
            {"type": "heading", "text": "Итоги", "level": 1},
            {"type": "paragraph", "text": "Первый абзац", "bold": True},
            {"type": "bullet", "text": "Пункт"},
            {"type": "table", "rows": [["Показатель", "Значение"], ["Выручка", 42]]},
        ],
        title="Отчёт",
        task_id=task_id,
    ))
    assert written["success"] is True
    assert written["path"] == str(root / "report.docx")
    assert written["paragraph_count"] >= 3

    read = _payload(docx_read_tool("report.docx", task_id=task_id))
    assert read["success"] is True
    texts = [item["text"] for item in read["paragraphs"]]
    assert "Итоги" in texts and "Первый абзац" in texts
    assert read["tables"][0][0] == ["Показатель", "Значение"]
    assert read["metadata"]["title"] == "Отчёт"


def test_docx_read_missing_and_invalid(workspace):
    _require_docx()
    from tools.prism_documents_office import docx_read_tool

    root, task_id = workspace
    missing = _payload(docx_read_tool("absent.docx", task_id=task_id))
    (root / "broken.docx").write_bytes(b"not a zip")
    broken = _payload(docx_read_tool("broken.docx", task_id=task_id))
    assert missing["code"] == "path_not_found"
    assert broken["code"] == "docx_read_failed"


def test_docx_write_rejects_empty_or_invalid_blocks(workspace, approve):
    _require_docx()
    from tools.prism_documents_office import docx_write_tool

    _, task_id = workspace
    empty = _payload(docx_write_tool("x.docx", [], task_id=task_id))
    invalid = _payload(docx_write_tool("x.docx", [{"type": "unknown"}], task_id=task_id))
    assert empty["code"] == "docx_blocks_required"
    assert invalid["code"] == "docx_block_invalid"
    assert "№1" in invalid["error"] or "№1" in invalid.get("error", "")


def test_docx_read_rejects_legacy_doc(workspace):
    _require_docx()
    from tools.prism_documents_office import docx_read_tool

    root, task_id = workspace
    (root / "legacy.doc").write_bytes(b"old")
    result = _payload(docx_read_tool("legacy.doc", task_id=task_id))
    assert result["code"] == "docx_format_unsupported"


def test_docx_write_approval_denied_writes_nothing(workspace, deny):
    _require_docx()
    from tools.prism_documents_office import docx_write_tool

    root, task_id = workspace
    result = _payload(docx_write_tool(
        "denied.docx", [{"type": "paragraph", "text": "x"}], task_id=task_id,
    ))
    assert result["code"] == "approval_denied"
    assert not (root / "denied.docx").exists()


# ---------------------------------------------------------------------------
# XLSX
# ---------------------------------------------------------------------------


def test_xlsx_write_and_read_roundtrip(workspace, approve):
    _require_xlsx()
    from tools.prism_documents_office import xlsx_read_tool, xlsx_write_tool

    root, task_id = workspace
    written = _payload(xlsx_write_tool(
        "book.xlsx",
        [
            {"name": "Данные", "rows": [["name", "qty"], ["яблоко", 3], ["груша", 5]]},
            {"name": "Формулы", "rows": [["sum"], ["=SUM(2,3)"]]},
        ],
        task_id=task_id,
    ))
    assert written["success"] is True
    assert written["sheet_count"] == 2
    assert written["path"] == str(root / "book.xlsx")

    read = _payload(xlsx_read_tool("book.xlsx", task_id=task_id))
    assert read["sheet_names"] == ["Данные", "Формулы"]
    rows = read["sheets"][0]["rows"]
    assert rows[0] == ["name", "qty"]
    assert rows[1] == ["яблоко", 3]
    assert read["sheets"][1]["rows"][1] == ["=SUM(2,3)"]


def test_xlsx_read_one_sheet_and_missing_sheet(workspace, approve):
    _require_xlsx()
    from tools.prism_documents_office import xlsx_read_tool, xlsx_write_tool

    _, task_id = workspace
    xlsx_write_tool(
        "book.xlsx",
        [{"name": "One", "rows": [["a"], [1]]}, {"name": "Two", "rows": [["b"], [2]]}],
        task_id=task_id,
    )
    one = _payload(xlsx_read_tool("book.xlsx", sheet="Two", task_id=task_id))
    missing = _payload(xlsx_read_tool("book.xlsx", sheet="Nope", task_id=task_id))
    assert [sheet["name"] for sheet in one["sheets"]] == ["Two"]
    assert missing["code"] == "xlsx_sheet_not_found"


def test_xlsx_read_invalid_file(workspace):
    _require_xlsx()
    from tools.prism_documents_office import xlsx_read_tool

    root, task_id = workspace
    (root / "broken.xlsx").write_bytes(b"not a workbook")
    result = _payload(xlsx_read_tool("broken.xlsx", task_id=task_id))
    assert result["code"] == "xlsx_read_failed"


def test_xlsx_write_rejects_duplicate_sheets(workspace, approve):
    _require_xlsx()
    from tools.prism_documents_office import xlsx_write_tool

    _, task_id = workspace
    result = _payload(xlsx_write_tool(
        "x.xlsx",
        [{"name": "Same", "rows": [["a"]]}, {"name": "same", "rows": [["b"]]}],
        task_id=task_id,
    ))
    assert result["code"] == "xlsx_sheet_invalid"


def test_xlsx_write_rejects_oversized_cell(workspace, approve):
    _require_xlsx()
    from tools.prism_documents_office import xlsx_write_tool

    _, task_id = workspace
    result = _payload(xlsx_write_tool(
        "big.xlsx", [{"name": "S", "rows": [["x" * 32768]]}], task_id=task_id,
    ))
    assert result["code"] == "xlsx_cell_too_long"


def test_xlsx_write_approval_denied_writes_nothing(workspace, deny):
    _require_xlsx()
    from tools.prism_documents_office import xlsx_write_tool

    root, task_id = workspace
    result = _payload(xlsx_write_tool(
        "denied.xlsx", [{"name": "S", "rows": [["x"]]}], task_id=task_id,
    ))
    assert result["code"] == "approval_denied"
    assert not (root / "denied.xlsx").exists()


# ---------------------------------------------------------------------------
# data_query / data_convert
# ---------------------------------------------------------------------------


def _csv(root: Path, name: str = "data.csv", text: str | None = None) -> Path:
    path = root / name
    path.write_text(
        text or "name,qty,city\napple,3,Moscow\npear,5,Kazan\nplum,2,Moscow\n",
        encoding="utf-8",
    )
    return path


def test_data_query_filters_sort_and_projection(workspace):
    from tools.prism_documents_data import data_query_tool

    root, task_id = workspace
    _csv(root)
    result = _payload(data_query_tool(
        "data.csv",
        filters=[{"column": "city", "operator": "contains", "value": "mos"}],
        sort_by="qty",
        descending=True,
        columns=["name", "qty"],
        limit=1,
        task_id=task_id,
    ))
    assert result["success"] is True
    assert result["format"] == "csv"
    assert result["columns"] == ["name", "qty"]
    assert result["rows"] == [{"name": "apple", "qty": "3"}]
    assert result["matched_rows"] == 2
    assert result["truncated"] is True
    assert Path(result["path"]).is_absolute()


def test_data_query_filter_and_sort_columns_are_case_insensitive(workspace):
    from tools.prism_documents_data import data_query_tool

    root, task_id = workspace
    _csv(root)
    result = _payload(data_query_tool(
        "data.csv",
        filters=[{"column": "CITY", "operator": "eq", "value": "Moscow"}],
        sort_by="QTY",
        task_id=task_id,
    ))
    assert result["success"] is True
    assert [row["name"] for row in result["rows"]] == ["plum", "apple"]


def test_data_query_json_aggregates(workspace):
    from tools.prism_documents_data import data_query_tool

    root, task_id = workspace
    (root / "rows.json").write_text(
        json.dumps([{"a": 1, "b": "x"}, {"a": 2, "b": "x"}, {"a": 3, "b": "y"}]),
        encoding="utf-8",
    )
    result = _payload(data_query_tool(
        "rows.json",
        aggregates=[
            {"column": "a", "func": "sum", "as": "total"},
            {"column": "a", "func": "avg", "as": "mean"},
            {"column": "*", "func": "count", "as": "rows"},
        ],
        task_id=task_id,
    ))
    assert result["success"] is True
    assert {item["as"]: item["value"] for item in result["aggregates"]} == {
        "total": 6.0, "mean": 2.0, "rows": 3,
    }


def test_data_query_xml_and_distinct(workspace):
    from tools.prism_documents_data import data_query_tool

    root, task_id = workspace
    (root / "rows.xml").write_text(
        "<rows><row><name>a</name><kind>x</kind></row>"
        "<row><name>b</name><kind>x</kind></row></rows>",
        encoding="utf-8",
    )
    result = _payload(data_query_tool(
        "rows.xml", columns=["kind"], distinct=True, task_id=task_id,
    ))
    assert result["success"] is True
    assert result["format"] == "xml"
    assert result["rows"] == [{"kind": "x"}]


def test_data_query_invalid_operator_and_column(workspace):
    from tools.prism_documents_data import data_query_tool

    root, task_id = workspace
    _csv(root)
    bad_operator = _payload(data_query_tool(
        "data.csv", filters=[{"column": "qty", "operator": "between", "value": 1}], task_id=task_id,
    ))
    bad_column = _payload(data_query_tool("data.csv", sort_by="missing", task_id=task_id))
    assert bad_operator["code"] == "data_operator_invalid"
    assert bad_column["code"] == "data_column_not_found"


def test_data_query_invalid_json(workspace):
    from tools.prism_documents_data import data_query_tool

    root, task_id = workspace
    (root / "bad.json").write_text("{not json", encoding="utf-8")
    result = _payload(data_query_tool("bad.json", task_id=task_id))
    assert result["code"] == "data_read_failed"


def test_data_query_cp1251_csv(workspace):
    from tools.prism_documents_data import data_query_tool

    root, task_id = workspace
    (root / "win.csv").write_bytes("name,qty\nгруша,4\n".encode("cp1251"))
    result = _payload(data_query_tool("win.csv", task_id=task_id))
    assert result["success"] is True
    assert result["rows"][0]["name"] == "груша"


def test_data_convert_csv_to_json_and_back(workspace, approve):
    from tools.prism_documents_data import data_convert_tool

    root, task_id = workspace
    _csv(root)
    first = _payload(data_convert_tool("data.csv", "data.json", task_id=task_id))
    assert first["success"] is True
    assert first["format"] == "json"
    converted = json.loads((root / "data.json").read_text(encoding="utf-8"))
    assert converted[0] == {"name": "apple", "qty": "3", "city": "Moscow"}
    assert approve[0]["tool"] == "data_convert"

    second = _payload(data_convert_tool("data.json", "back.csv", task_id=task_id))
    assert second["success"] is True
    assert second["rows"] == 3
    assert "name,qty,city" in (root / "back.csv").read_text(encoding="utf-8")


def test_data_convert_denied_and_unsupported(workspace, deny):
    from tools.prism_documents_data import data_convert_tool

    root, task_id = workspace
    _csv(root)
    denied = _payload(data_convert_tool("data.csv", "denied.json", task_id=task_id))
    assert denied["code"] == "approval_denied"
    assert not (root / "denied.json").exists()

    import tools.prism_documents_common as common

    original = common.request_write_approval
    common.request_write_approval = lambda *_a, **_k: None
    try:
        unsupported = _payload(data_convert_tool(
            "data.csv", "data.yaml", output_format="yaml", task_id=task_id,
        ))
    finally:
        common.request_write_approval = original
    assert unsupported["code"] == "data_unsupported_format"


def test_data_convert_rejects_same_path(workspace, approve):
    from tools.prism_documents_data import data_convert_tool

    root, task_id = workspace
    _csv(root)
    result = _payload(data_convert_tool("data.csv", "data.csv", task_id=task_id))
    assert result["code"] == "invalid_argument"
    assert "совпадают" in result["error"]


def test_data_convert_missing_input(workspace, approve):
    from tools.prism_documents_data import data_convert_tool

    _, task_id = workspace
    result = _payload(data_convert_tool("absent.csv", "out.json", task_id=task_id))
    assert result["code"] == "path_not_found"


# ---------------------------------------------------------------------------
# sqlite_query
# ---------------------------------------------------------------------------


def _database(root: Path) -> Path:
    path = root / "test.db"
    connection = sqlite3.connect(path)
    connection.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, name TEXT, qty INTEGER)")
    connection.executemany("INSERT INTO items (name, qty) VALUES (?, ?)", [("a", 1), ("b", 2), ("c", 3)])
    connection.commit()
    connection.close()
    return path


def test_sqlite_query_select_and_limit(workspace):
    from tools.prism_documents_data import sqlite_query_tool

    root, task_id = workspace
    _database(root)
    result = _payload(sqlite_query_tool(
        "test.db", "SELECT name, qty FROM items ORDER BY qty", limit=2, task_id=task_id,
    ))
    assert result["success"] is True
    assert result["columns"] == ["name", "qty"]
    assert result["rows"] == [["a", 1], ["b", 2]]
    assert result["truncated"] is True
    assert Path(result["path"]).is_absolute()


def test_sqlite_write_blocked_without_allow_write(workspace, approve):
    from tools.prism_documents_data import sqlite_query_tool

    root, task_id = workspace
    _database(root)
    result = _payload(sqlite_query_tool(
        "test.db", "INSERT INTO items (name, qty) VALUES ('d', 4)", task_id=task_id,
    ))
    assert result["code"] == "sqlite_write_requires_approval"
    assert approve == []
    connection = sqlite3.connect(root / "test.db")
    assert connection.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 3
    connection.close()


def test_sqlite_write_with_approval(workspace, approve):
    from tools.prism_documents_data import sqlite_query_tool

    root, task_id = workspace
    _database(root)
    result = _payload(sqlite_query_tool(
        "test.db",
        "INSERT INTO items (name, qty) VALUES ('d', 4)",
        allow_write=True,
        task_id=task_id,
    ))
    assert result["success"] is True
    assert result["changed"] is True
    assert approve[0]["tool"] == "sqlite_query"
    connection = sqlite3.connect(root / "test.db")
    assert connection.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 4
    connection.close()


def test_sqlite_write_approval_denied_changes_nothing(workspace, deny):
    from tools.prism_documents_data import sqlite_query_tool

    root, task_id = workspace
    _database(root)
    result = _payload(sqlite_query_tool(
        "test.db", "DELETE FROM items", allow_write=True, task_id=task_id,
    ))
    assert result["code"] == "approval_denied"
    connection = sqlite3.connect(root / "test.db")
    assert connection.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 3
    connection.close()


def test_sqlite_invalid_sql(workspace):
    from tools.prism_documents_data import sqlite_query_tool

    root, task_id = workspace
    _database(root)
    result = _payload(sqlite_query_tool("test.db", "SELECT * FROM missing_table", task_id=task_id))
    assert result["code"] == "sqlite_query_failed"
    assert result["error"].startswith("SQL-запрос не выполнен")


def test_sqlite_missing_database_and_multiple_statements(workspace):
    from tools.prism_documents_data import sqlite_query_tool

    root, task_id = workspace
    _database(root)
    missing = _payload(sqlite_query_tool("absent.db", "SELECT 1", task_id=task_id))
    multiple = _payload(sqlite_query_tool("test.db", "SELECT 1; SELECT 2", task_id=task_id))
    assert missing["code"] == "path_not_found"
    assert multiple["code"] == "sqlite_too_many_statements"


# ---------------------------------------------------------------------------
# Архивы
# ---------------------------------------------------------------------------


def _tree(root: Path) -> Path:
    directory = root / "tree"
    directory.mkdir()
    (directory / "a.txt").write_text("A", encoding="utf-8")
    (directory / "sub").mkdir()
    (directory / "sub" / "b.txt").write_text("B", encoding="utf-8")
    return directory


def test_archive_write_list_and_extract_zip(workspace, approve):
    from tools.prism_documents_data import archive_read_tool, archive_write_tool

    root, task_id = workspace
    _tree(root)
    written = _payload(archive_write_tool("bundle.zip", ["tree"], task_id=task_id))
    assert written["success"] is True
    assert written["path"] == str(root / "bundle.zip")
    assert written["entry_count"] == 2

    listed = _payload(archive_read_tool("bundle.zip", task_id=task_id))
    assert {item["name"] for item in listed["entries"]} == {"tree/a.txt", "tree/sub/b.txt"}

    extracted = _payload(archive_read_tool(
        "bundle.zip", action="extract", destination="out", task_id=task_id,
    ))
    assert extracted["success"] is True
    assert (root / "out" / "tree" / "sub" / "b.txt").read_text(encoding="utf-8") == "B"
    assert all(Path(item).is_absolute() for item in extracted["files"])


def test_archive_tar_gz_roundtrip(workspace, approve):
    from tools.prism_documents_data import archive_read_tool, archive_write_tool

    root, task_id = workspace
    _tree(root)
    written = _payload(archive_write_tool("bundle.tar.gz", ["tree"], task_id=task_id))
    assert written["success"] is True
    assert written["format"] == "tar"
    listed = _payload(archive_read_tool("bundle.tar.gz", task_id=task_id))
    assert listed["format"] == "tar"
    assert {item["name"] for item in listed["entries"]} == {"tree/a.txt", "tree/sub/b.txt"}


def test_archive_7z_roundtrip_when_bsdtar_exists(workspace, approve):
    import shutil

    if not shutil.which("bsdtar"):
        pytest.skip("bsdtar не установлен")
    from tools.prism_documents_data import archive_read_tool, archive_write_tool

    root, task_id = workspace
    _tree(root)
    written = _payload(archive_write_tool("bundle.7z", ["tree"], task_id=task_id))
    assert written["success"] is True
    assert written["format"] == "7z"
    listed = _payload(archive_read_tool("bundle.7z", task_id=task_id))
    assert {item["name"] for item in listed["entries"]} == {"tree/a.txt", "tree/sub/b.txt"}
    extracted = _payload(archive_read_tool(
        "bundle.7z", action="extract", destination="seven", task_id=task_id,
    ))
    assert extracted["success"] is True
    assert (root / "seven" / "tree" / "a.txt").read_text(encoding="utf-8") == "A"


def test_archive_rejects_path_traversal(workspace, approve):
    from tools.prism_documents_data import archive_read_tool

    root, task_id = workspace
    with zipfile.ZipFile(root / "evil.zip", "w") as archive:
        archive.writestr("../evil.txt", "bad")
    result = _payload(archive_read_tool(
        "evil.zip", action="extract", destination="out", task_id=task_id,
    ))
    assert result["code"] == "archive_member_unsafe"
    assert not (root / "evil.txt").exists()


def test_archive_extract_requires_destination(workspace, approve):
    from tools.prism_documents_data import archive_read_tool, archive_write_tool

    root, task_id = workspace
    _tree(root)
    archive_write_tool("bundle.zip", ["tree"], task_id=task_id)
    result = _payload(archive_read_tool("bundle.zip", action="extract", task_id=task_id))
    assert result["code"] == "archive_extract_requires_destination"


def test_archive_7z_reports_missing_bsdtar(workspace, monkeypatch):
    from tools import prism_documents_data as data

    root, task_id = workspace
    (root / "bundle.7z").write_bytes(b"7z")
    monkeypatch.setattr(data.shutil, "which", lambda _name: None)
    result = _payload(data.archive_read_tool("bundle.7z", task_id=task_id))
    assert result["code"] == "archive_7z_unavailable"


def test_archive_missing_and_unsupported(workspace, approve):
    from tools.prism_documents_data import archive_read_tool, archive_write_tool

    root, task_id = workspace
    (root / "x.rar").write_bytes(b"not an archive")
    missing = _payload(archive_read_tool("absent.zip", task_id=task_id))
    unsupported = _payload(archive_write_tool("x.rar", ["x.rar"], task_id=task_id))
    assert missing["code"] == "path_not_found"
    assert unsupported["code"] == "archive_unsupported"


def test_archive_write_denied_writes_nothing(workspace, deny):
    from tools.prism_documents_data import archive_write_tool

    root, task_id = workspace
    _tree(root)
    denied = _payload(archive_write_tool("denied.zip", ["tree"], task_id=task_id))
    assert denied["code"] == "approval_denied"
    assert not (root / "denied.zip").exists()


def test_archive_write_rejects_output_inside_source(workspace, approve):
    from tools.prism_documents_data import archive_write_tool

    root, task_id = workspace
    _tree(root)
    inside = _payload(archive_write_tool("tree/inside.zip", ["tree"], task_id=task_id))
    assert inside["code"] == "archive_output_inside_source"
    assert not (root / "tree" / "inside.zip").exists()


# ---------------------------------------------------------------------------
# file_diff
# ---------------------------------------------------------------------------


def test_file_diff_text_changed_and_equal(workspace):
    from tools.prism_documents_data import file_diff_tool

    root, task_id = workspace
    (root / "a.txt").write_text("one\ntwo\n", encoding="utf-8")
    (root / "b.txt").write_text("one\nTWO\n", encoding="utf-8")
    changed = _payload(file_diff_tool("a.txt", "b.txt", task_id=task_id))
    assert changed["success"] is True
    assert changed["equal"] is False
    assert "-two" in changed["diff"] and "+TWO" in changed["diff"]
    assert changed["path_a"] == str(root / "a.txt")

    (root / "c.txt").write_text("one\ntwo\n", encoding="utf-8")
    equal = _payload(file_diff_tool("a.txt", "c.txt", task_id=task_id))
    assert equal["equal"] is True


def test_file_diff_binary(workspace):
    from tools.prism_documents_data import file_diff_tool

    root, task_id = workspace
    (root / "a.bin").write_bytes(b"\x00abc")
    (root / "b.bin").write_bytes(b"\x00abc")
    (root / "c.bin").write_bytes(b"\x00xyz")
    same = _payload(file_diff_tool("a.bin", "b.bin", task_id=task_id))
    different = _payload(file_diff_tool("a.bin", "c.bin", task_id=task_id))
    assert same["binary"] is True and same["equal"] is True
    assert different["binary"] is True and different["equal"] is False


def test_file_diff_directories(workspace):
    from tools.prism_documents_data import file_diff_tool

    root, task_id = workspace
    left, right = root / "left", root / "right"
    left.mkdir(); right.mkdir()
    (left / "same.txt").write_text("same", encoding="utf-8")
    (right / "same.txt").write_text("same", encoding="utf-8")
    (left / "gone.txt").write_text("gone", encoding="utf-8")
    (right / "new.txt").write_text("new", encoding="utf-8")
    (left / "change.txt").write_text("old", encoding="utf-8")
    (right / "change.txt").write_text("new", encoding="utf-8")
    result = _payload(file_diff_tool("left", "right", task_id=task_id))
    assert result["success"] is True
    assert result["added"] == ["new.txt"]
    assert result["removed"] == ["gone.txt"]
    assert result["added_paths"] == [str(right / "new.txt")]
    assert result["removed_paths"] == [str(left / "gone.txt")]
    assert [item["name"] for item in result["changed"]] == ["change.txt"]
    assert result["changed"][0]["path_a"] == str(left / "change.txt")
    assert result["equal_files"] == 1
    assert result["equal"] is False


def test_file_diff_type_mismatch_and_missing(workspace):
    from tools.prism_documents_data import file_diff_tool

    root, task_id = workspace
    (root / "a.txt").write_text("x", encoding="utf-8")
    (root / "dir").mkdir()
    mismatch = _payload(file_diff_tool("a.txt", "dir", task_id=task_id))
    missing = _payload(file_diff_tool("a.txt", "absent.txt", task_id=task_id))
    assert mismatch["code"] == "diff_type_mismatch"
    assert missing["code"] == "path_not_found"


# ---------------------------------------------------------------------------
# Каталог, наборы и ленивые зависимости
# ---------------------------------------------------------------------------


_TOOL_NAMES = [
    "pdf_read", "pdf_write", "docx_read", "docx_write", "xlsx_read", "xlsx_write",
    "data_query", "data_convert", "sqlite_query", "archive_read", "archive_write",
    "file_diff",
]


def test_all_document_tools_registered_deferrable_and_not_core():
    import tools.prism_documents_office  # noqa: F401 - import registers the tools
    import tools.prism_documents_data  # noqa: F401
    from tools.registry import registry
    from tools.tool_search import is_deferrable_tool_name
    from toolsets import _HERMES_CORE_TOOLS

    for name in _TOOL_NAMES:
        entry = registry.get_entry(name)
        assert entry is not None, name
        assert entry.toolset in {"documents_read", "documents_write"}, name
        assert name not in _HERMES_CORE_TOOLS, name
        assert is_deferrable_tool_name(name) is True, name


def test_prism_document_toolsets_expose_office_and_data_tools():
    from toolsets import resolve_toolset

    read_tools = set(resolve_toolset("prism_documents_read"))
    write_tools = set(resolve_toolset("prism_documents_write"))
    assert {"pdf_read", "docx_read", "xlsx_read", "data_query", "sqlite_query",
            "archive_read", "file_diff"} <= read_tools
    assert {"pdf_write", "docx_write", "xlsx_write", "data_convert", "archive_write"} <= write_tools


def test_tool_search_finds_document_tools_by_user_words():
    import tools.prism_documents_office  # noqa: F401
    import tools.prism_documents_data  # noqa: F401
    from tools.registry import registry
    from tools.tool_search_catalog import build_catalog, search_catalog

    catalog = build_catalog([
        {"type": "function", "function": registry.get_entry(name).schema} for name in _TOOL_NAMES
    ])
    queries = {
        "read pdf text": "pdf_read",
        "excel spreadsheet": "xlsx_read",
        "word document": "docx_read",
        "zip archive": "archive_read",
        "compare files": "file_diff",
        "прочитать pdf": "pdf_read",
        "эксель": "xlsx_read",
        "распаковать архив": "archive_read",
        "сравнить файлы": "file_diff",
    }
    for query, expected in queries.items():
        names = [entry.name for entry in search_catalog(catalog, query, limit=3)]
        assert expected in names, f"{query!r} -> {names}"


def test_ensure_feature_caches_success(monkeypatch):
    from tools import lazy_deps
    from tools import prism_documents_common as common

    calls = []
    monkeypatch.setattr(lazy_deps, "ensure", lambda feature, prompt=True: calls.append(feature))
    common.ensure_feature("documents.pdf")
    common.ensure_feature("documents.pdf")
    assert calls == ["documents.pdf"]


def test_ensure_feature_reports_lazy_install_failure_in_russian(monkeypatch):
    from tools import lazy_deps
    from tools import prism_documents_common as common

    def fail(feature, *_args, **_kwargs):
        raise lazy_deps.FeatureUnavailable(feature, ("pypdf==6.21.4",), "нет доступа к индексу")

    monkeypatch.setattr(lazy_deps, "ensure", fail)
    with pytest.raises(common.DocumentToolError) as exc:
        common.ensure_feature("documents.pdf", refresh=True)
    assert exc.value.code == "dependency_unavailable"
    assert "PDF" in str(exc.value)
    assert "нет доступа к индексу" in str(exc.value)


def test_write_approval_maps_blocked_code(monkeypatch, workspace):
    from tools import prism_documents_common as common
    from tools import prism_local_tools

    class Blocked(str):
        code = "approval_denied"

    monkeypatch.setattr(
        prism_local_tools,
        "request_prism_file_mutation_approval",
        lambda *_args, **_kwargs: Blocked("Пользователь отклонил изменение файла"),
    )
    _, task_id = workspace
    with pytest.raises(common.DocumentToolError) as exc:
        common.request_write_approval("pdf_write", ["x.pdf"], task_id=task_id)
    assert exc.value.code == "approval_denied"
