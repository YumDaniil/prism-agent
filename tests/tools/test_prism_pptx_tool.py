"""PPTX tools: stdlib roundtrip, Russian errors, registry and tool_search.

Every write goes through a stubbed Prism approval bridge, so a refusal can be
proven to leave no file.  Reads run against the real files the writer produced
(and against hand-built broken archives for the failure branches).
"""

from __future__ import annotations

import json
import uuid
import zipfile
from pathlib import Path

import pytest

import tools.prism_pptx_tool as pptx
from tools.registry import registry
from tools.tool_search_catalog import _RU_ALIASES, build_catalog, search_catalog
from toolsets import resolve_toolset


def _payload(raw: str) -> dict:
    value = json.loads(raw)
    assert isinstance(value, dict)
    return value


@pytest.fixture
def workspace(tmp_path):
    from tools.prism_workspace import clear_workspace_scope, register_workspace_scope

    task_id = f"pptx-test-{uuid.uuid4().hex[:10]}"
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
        calls.append(
            {
                "tool": tool_name,
                "paths": [str(path) for path in paths],
                "preview": preview,
                "task_id": task_id,
            }
        )

    monkeypatch.setattr(common, "request_write_approval", fake)
    return calls


@pytest.fixture
def deny(monkeypatch):
    from tools import prism_documents_common as common

    def fake(*_args, **_kwargs):
        raise common.DocumentToolError("approval_denied")

    monkeypatch.setattr(common, "request_write_approval", fake)


def _two_slides() -> list[dict]:
    return [
        {
            "title": "Первый слайд",
            "bullets": ["Пункт один", "Пункт два"],
            "notes": "Заметка к первому слайду",
        },
        {
            "title": "Второй слайд",
            "bullets": ["Текст второго слайда"],
            "notes": "Заметка ко второму слайду",
        },
    ]


class TestWriteThenRead:
    def test_two_slides_roundtrip_titles_text_notes_and_size(self, workspace, approve):
        root, task_id = workspace

        written = _payload(
            pptx.pptx_write_tool("deck.pptx", _two_slides(), task_id=task_id)
        )

        assert written["success"] is True
        assert Path(written["path"]).is_absolute()
        assert Path(written["path"]) == root / "deck.pptx"
        assert written["slide_count"] == 2
        assert written["notes_count"] == 2
        assert written["verified"] is True
        assert written["size_bytes"] > 0
        assert written["parts"] > 10

        assert len(approve) == 1
        assert approve[0]["tool"] == "pptx_write"
        assert approve[0]["paths"] == [str(root / "deck.pptx")]
        assert Path(approve[0]["paths"][0]).is_absolute()
        assert "2 слайда" in approve[0]["preview"]
        assert "Первый слайд" in approve[0]["preview"]
        assert "заметки" in approve[0]["preview"]

        read = _payload(pptx.pptx_read_tool("deck.pptx", task_id=task_id))

        assert read["success"] is True
        assert read["slide_count"] == 2
        assert read["returned_slide_count"] == 2
        assert read["truncated"] is False
        assert read["slides"][0]["title"] == "Первый слайд"
        assert read["slides"][1]["title"] == "Второй слайд"
        assert read["slides"][0]["text"] == "Пункт один\nПункт два"
        assert read["slides"][1]["text"] == "Текст второго слайда"
        assert [item["text"] for item in read["slides"][0]["paragraphs"]] == [
            "Пункт один",
            "Пункт два",
        ]
        assert all(item["bullet"] for item in read["slides"][0]["paragraphs"])
        assert read["slides"][0]["notes"] == "Заметка к первому слайду"
        assert read["slides"][1]["notes"] == "Заметка ко второму слайду"
        assert read["size"] == {
            "width_emu": 12_192_000,
            "height_emu": 6_858_000,
            "width_inches": 13.333,
            "height_inches": 7.5,
            "width_cm": 33.87,
            "height_cm": 19.05,
            "aspect_ratio": 1.7778,
        }

    def test_read_caps_slide_count_and_characters(self, workspace, approve):
        _, task_id = workspace
        slides = [
            {
                "title": f"Слайд {index}",
                "bullets": [("Длинный текст " * 80).strip()],
                "notes": "Заметка " * 40,
            }
            for index in range(1, 4)
        ]
        pptx.pptx_write_tool("long.pptx", slides, task_id=task_id)

        by_slides = _payload(
            pptx.pptx_read_tool("long.pptx", max_slides=1, task_id=task_id)
        )
        assert by_slides["slide_count"] == 3
        assert by_slides["returned_slide_count"] == 1
        assert by_slides["slides_truncated"] is True
        assert by_slides["truncated"] is True

        by_chars = _payload(
            pptx.pptx_read_tool("long.pptx", max_chars=1000, task_id=task_id)
        )
        assert by_chars["chars_truncated"] is True
        used = sum(
            len(slide["title"]) + len(slide["text"]) + len(slide["notes"])
            for slide in by_chars["slides"]
        )
        assert used <= 1000

    def test_written_archive_is_zip_and_every_xml_part_parses(self, workspace, approve):
        from xml.etree import ElementTree as ET

        root, task_id = workspace
        pptx.pptx_write_tool("deck.pptx", _two_slides(), task_id=task_id)
        target = root / "deck.pptx"

        with zipfile.ZipFile(target) as zf:
            assert zf.testzip() is None
            names = set(zf.namelist())
            assert "[Content_Types].xml" in names
            assert "ppt/presentation.xml" in names
            assert "ppt/slideMasters/slideMaster1.xml" in names
            assert "ppt/slideLayouts/slideLayout1.xml" in names
            assert "ppt/theme/theme1.xml" in names
            assert "ppt/theme/theme2.xml" in names
            assert "ppt/notesMasters/notesMaster1.xml" in names
            assert "ppt/notesSlides/notesSlide1.xml" in names
            assert "ppt/notesSlides/notesSlide2.xml" in names
            for name in names:
                if name.endswith((".xml", ".rels")):
                    ET.fromstring(zf.read(name))

    def test_slide_without_notes_has_no_notes_parts(self, workspace, approve):
        root, task_id = workspace
        written = _payload(
            pptx.pptx_write_tool(
                "plain.pptx",
                [{"title": "Только заголовок", "bullets": ["Один пункт"]}],
                task_id=task_id,
            )
        )
        assert written["notes_count"] == 0
        with zipfile.ZipFile(root / "plain.pptx") as zf:
            names = set(zf.namelist())
        assert not any(name.startswith("ppt/notesSlides/") for name in names)
        assert "ppt/notesMasters/notesMaster1.xml" not in names
        read = _payload(pptx.pptx_read_tool("plain.pptx", task_id=task_id))
        assert read["slides"][0]["notes"] == ""

    def test_xml_metacharacters_and_cyrillic_survive_roundtrip(self, workspace, approve):
        root, task_id = workspace
        title = 'Отчёт "A & B" <2026>'
        bullet = "5 > 3 & 2 < 4 — это <важно>"
        pptx.pptx_write_tool(
            "escaped.pptx",
            [{"title": title, "bullets": [bullet], "notes": 'Заметка & <детали>'}],
            task_id=task_id,
        )
        read = _payload(pptx.pptx_read_tool("escaped.pptx", task_id=task_id))
        assert read["slides"][0]["title"] == title
        assert read["slides"][0]["text"] == bullet
        assert read["slides"][0]["notes"] == "Заметка & <детали>"

    def test_registry_dispatch_reaches_both_handlers(self, workspace, approve):
        root, task_id = workspace

        written = registry.dispatch(
            "pptx_write",
            {"output_path": "dispatch.pptx", "slides": _two_slides()},
            task_id=task_id,
        )
        assert _payload(written)["success"] is True

        read = registry.dispatch(
            "pptx_read", {"path": "dispatch.pptx"}, task_id=task_id
        )
        payload = _payload(read)
        assert payload["success"] is True
        assert [slide["title"] for slide in payload["slides"]] == [
            "Первый слайд",
            "Второй слайд",
        ]


class TestWriteErrors:
    def test_empty_slides_array_is_a_russian_error_and_writes_nothing(
        self, workspace, approve
    ):
        root, task_id = workspace
        result = _payload(pptx.pptx_write_tool("empty.pptx", [], task_id=task_id))

        assert result["success"] is False
        assert result["code"] == "pptx_slides_required"
        assert "непустой массив slides" in result["error"]
        assert not (root / "empty.pptx").exists()
        assert approve == []

    def test_missing_slides_argument_is_the_same_error(self, workspace, approve):
        root, task_id = workspace
        result = _payload(pptx.pptx_write_tool("none.pptx", None, task_id=task_id))
        assert result["code"] == "pptx_slides_required"
        assert not (root / "none.pptx").exists()

    @pytest.mark.parametrize(
        "slides,detail",
        [
            (["не объект"], "ожидался объект"),
            ([{"bullets": "строка"}], "bullets должен быть массивом строк"),
            ([{"bullets": [42]}], "должен быть строкой"),
            ([{"notes": 5}], "notes должен быть строкой"),
        ],
    )
    def test_invalid_slide_reports_index_and_detail(
        self, workspace, approve, slides, detail
    ):
        root, task_id = workspace
        result = _payload(pptx.pptx_write_tool("bad.pptx", slides, task_id=task_id))
        assert result["code"] == "pptx_slide_invalid"
        assert "Слайд №1" in result["error"]
        assert detail in result["error"]
        assert not (root / "bad.pptx").exists()
        assert approve == []

    def test_approval_denied_leaves_no_file(self, workspace, deny):
        root, task_id = workspace
        result = _payload(
            pptx.pptx_write_tool("denied.pptx", _two_slides(), task_id=task_id)
        )
        assert result["code"] == "approval_denied"
        assert not (root / "denied.pptx").exists()

    def test_overwrite_false_protects_the_existing_file(self, workspace, approve):
        root, task_id = workspace
        pptx.pptx_write_tool("deck.pptx", _two_slides(), task_id=task_id)
        before = (root / "deck.pptx").read_bytes()

        result = _payload(
            pptx.pptx_write_tool(
                "deck.pptx",
                [{"title": "Новый"}],
                overwrite=False,
                task_id=task_id,
            )
        )

        assert result["code"] == "output_exists"
        assert (root / "deck.pptx").read_bytes() == before

    def test_non_pptx_extension_is_rejected_before_approval(self, workspace, approve):
        root, task_id = workspace
        result = _payload(
            pptx.pptx_write_tool("slides.ppt", _two_slides(), task_id=task_id)
        )
        assert result["code"] == "pptx_extension_invalid"
        assert ".pptx" in result["error"]
        assert approve == []
        assert not (root / "slides.ppt").exists()

    def test_verification_failure_keeps_the_previous_file(self, workspace, approve, monkeypatch):
        root, task_id = workspace
        pptx.pptx_write_tool("deck.pptx", [{"title": "Старый"}], task_id=task_id)
        before = (root / "deck.pptx").read_bytes()

        original = pptx._build_parts

        def broken(slides):
            parts = original(slides)
            parts["ppt/slides/slide1.xml"] = b"<p:sld"
            return parts

        monkeypatch.setattr(pptx, "_build_parts", broken)
        result = _payload(
            pptx.pptx_write_tool(
                "deck.pptx", [{"title": "Новый"}], task_id=task_id
            )
        )

        assert result["code"] == "pptx_verify_failed"
        assert "ppt/slides/slide1.xml" in result["error"]
        assert (root / "deck.pptx").read_bytes() == before

    def test_too_many_slides_is_bounded(self, workspace, approve):
        root, task_id = workspace
        slides = [{"title": f"Слайд {i}"} for i in range(pptx.WRITE_MAX_SLIDES + 1)]
        result = _payload(pptx.pptx_write_tool("many.pptx", slides, task_id=task_id))
        assert result["code"] == "pptx_too_many_slides"
        assert str(pptx.WRITE_MAX_SLIDES) in result["error"]
        assert approve == []


class TestReadErrors:
    def test_non_zip_file_is_reported_as_zip_invalid(self, workspace):
        root, task_id = workspace
        (root / "broken.pptx").write_bytes(b"this is not a zip")
        result = _payload(pptx.pptx_read_tool("broken.pptx", task_id=task_id))
        assert result["code"] == "pptx_zip_invalid"
        assert "ZIP" in result["error"]

    def test_zip_without_presentation_is_reported(self, workspace):
        root, task_id = workspace
        with zipfile.ZipFile(root / "empty.pptx", "w") as zf:
            zf.writestr("readme.txt", "nothing here")
        result = _payload(pptx.pptx_read_tool("empty.pptx", task_id=task_id))
        assert result["code"] == "pptx_not_a_presentation"
        assert "презентации PowerPoint" in result["error"]

    def test_legacy_ppt_is_rejected(self, workspace):
        root, task_id = workspace
        (root / "old.ppt").write_bytes(b"\xd0\xcf\x11\xe0legacy")
        result = _payload(pptx.pptx_read_tool("old.ppt", task_id=task_id))
        assert result["code"] == "pptx_format_unsupported"
        assert ".pptx" in result["error"]

    def test_missing_file_names_the_path(self, workspace):
        _, task_id = workspace
        result = _payload(pptx.pptx_read_tool("absent.pptx", task_id=task_id))
        assert result["success"] is False
        assert result["code"] == "path_not_found"
        assert "absent.pptx" in result["error"]

    def test_malformed_slide_xml_names_the_part(self, workspace):
        root, task_id = workspace
        target = root / "malformed.pptx"
        with zipfile.ZipFile(target, "w") as zf:
            zf.writestr(
                "ppt/presentation.xml",
                '<p:presentation xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
                'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                '<p:sldIdLst><p:sldId id="256" r:id="rId1"/></p:sldIdLst></p:presentation>',
            )
            zf.writestr(
                "ppt/_rels/presentation.xml.rels",
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" '
                'Target="slides/slide1.xml"/></Relationships>',
            )
            zf.writestr("ppt/slides/slide1.xml", "<p:sld")
        result = _payload(pptx.pptx_read_tool("malformed.pptx", task_id=task_id))
        assert result["code"] == "pptx_xml_invalid"
        assert "ppt/slides/slide1.xml" in result["error"]


class TestRegistration:
    def test_registry_entries_use_the_document_toolsets(self):
        read = registry.get_entry("pptx_read")
        write = registry.get_entry("pptx_write")
        assert read is not None and read.toolset == "documents_read"
        assert write is not None and write.toolset == "documents_write"
        assert read.schema["name"] == "pptx_read"
        assert write.schema["name"] == "pptx_write"
        assert read.schema["description"]
        assert write.schema["description"]

    def test_module_is_auto_discovered(self):
        from tools.registry import discover_builtin_tools

        assert "tools.prism_pptx_tool" in set(discover_builtin_tools())

    def test_toolsets_resolve_through_prism_document_capabilities(self):
        assert "pptx_read" in set(resolve_toolset("documents_read"))
        assert "pptx_write" in set(resolve_toolset("documents_write"))
        assert "pptx_read" in set(resolve_toolset("prism_documents_read"))
        assert "pptx_write" in set(resolve_toolset("prism_documents_write"))

    def test_schemas_are_closed_and_require_a_non_empty_slides_array(self):
        read = registry.get_entry("pptx_read").schema["parameters"]
        write = registry.get_entry("pptx_write").schema["parameters"]
        assert read.get("additionalProperties") is False
        assert read["required"] == ["path"]
        assert write.get("additionalProperties") is False
        assert write["required"] == ["output_path", "slides"]
        assert write["properties"]["slides"]["minItems"] == 1
        assert write["properties"]["slides"]["maxItems"] == pptx.WRITE_MAX_SLIDES

    def test_russian_aliases_cover_presentations(self):
        assert _RU_ALIASES["презентация"] == "presentation"
        assert _RU_ALIASES["презентацию"] == "presentation"
        assert _RU_ALIASES["слайд"] == "slide"
        assert _RU_ALIASES["слайды"] == "slide"
        assert _RU_ALIASES["пауэрпоинт"] == "powerpoint"
        assert _RU_ALIASES["пптх"] == "pptx"


@pytest.fixture(scope="module")
def catalog():
    from tools.registry import discover_builtin_tools

    discover_builtin_tools()
    names = set(registry.get_all_tool_names())
    names.update(
        {
            "pptx_read",
            "pptx_write",
            "docx_read",
            "docx_write",
            "notes",
            "read_file",
            "write_file",
        }
    )
    return build_catalog(registry.get_definitions(names))


class TestToolSearch:
    @pytest.mark.parametrize(
        "query,expected",
        [
            ("прочитать презентацию", "pptx_read"),
            ("создать презентацию", "pptx_write"),
            ("powerpoint slides", "pptx_read"),
            ("pptx", "pptx_read"),
            ("слайд", "pptx_read"),
        ],
    )
    def test_queries_reach_the_pptx_tools(self, catalog, query, expected):
        hits = [entry.name for entry in search_catalog(catalog, query, limit=5)]
        assert hits, f"query {query!r} returned nothing"
        assert hits[0] == expected, hits

    def test_both_tools_are_in_the_catalog_and_searchable(self, catalog):
        names = {entry.name for entry in catalog}
        assert {"pptx_read", "pptx_write"} <= names
        hits = [entry.name for entry in search_catalog(catalog, "слайды", limit=5)]
        assert {"pptx_read", "pptx_write"} & set(hits)

    def test_tool_search_bridge_returns_the_pptx_tools(self):
        from tools.tool_search import dispatch_tool_search

        result = json.loads(
            dispatch_tool_search(
                {"queries": ["презентация", "создать презентацию"], "limit": 3},
                current_tool_defs=registry.get_definitions(
                    {"pptx_read", "pptx_write", "docx_read", "docx_write"}
                ),
            )
        )

        assert result["results"][0]["matches"][:2] == ["pptx_read", "pptx_write"]
        assert result["results"][1]["matches"][0] == "pptx_write"
        assert result["tools"]["pptx_read"]["source_name"] == "documents_read"
        assert result["tools"]["pptx_write"]["source_name"] == "documents_write"
