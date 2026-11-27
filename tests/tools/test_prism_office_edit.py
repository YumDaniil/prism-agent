"""Office review/editing tools: DOCX comments and PPTX slide insertion.

The DOCX fixture is a hand-built OOXML package with two comment threads, a
reply, a resolved thread, one insertion and one deletion — the smallest package
that exercises every branch of the review reader.  PPTX tests always start from
a deck produced by ``pptx_write`` so the edit runs against a real presentation
the reader already understands.
"""

from __future__ import annotations

import hashlib
import json
import uuid
import zipfile
from pathlib import Path

import pytest

import tools.prism_office_edit as office
import tools.prism_pptx_tool as pptx
from tools.registry import registry
from tools.tool_search_catalog import _RU_ALIASES, build_catalog, search_catalog
from toolsets import resolve_toolset

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
RELS = "http://schemas.openxmlformats.org/package/2006/relationships"
CT = "http://schemas.openxmlformats.org/package/2006/content-types"
W14 = "http://schemas.microsoft.com/office/word/2010/wordml"
W15 = "http://schemas.microsoft.com/office/word/2012/wordml"

_DOCUMENT = f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="{W}" xmlns:r="{R}" xmlns:w14="{W14}">
 <w:body>
  <w:p w14:paraId="11111111">
    <w:commentRangeStart w:id="0"/>
    <w:r><w:t>Первый абзац с замечанием.</w:t></w:r>
    <w:commentRangeEnd w:id="0"/>
    <w:r><w:commentReference w:id="0"/></w:r>
  </w:p>
  <w:p>
    <w:r><w:t xml:space="preserve">Второй абзац: </w:t></w:r>
    <w:ins w:id="1" w:author="Анна" w:date="2026-02-02T10:00:00Z"><w:r><w:t>добавленный текст</w:t></w:r></w:ins>
    <w:del w:id="2" w:author="Пётр" w:date="2026-02-03T11:00:00Z"><w:r><w:delText>удалённый текст</w:delText></w:r></w:del>
  </w:p>
  <w:p>
    <w:commentRangeStart w:id="1"/>
    <w:r><w:t>Фрагмент для второго комментария</w:t></w:r>
    <w:commentRangeEnd w:id="1"/>
    <w:r><w:commentReference w:id="1"/></w:r>
  </w:p>
 </w:body>
</w:document>'''

_COMMENTS = f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:comments xmlns:w="{W}" xmlns:w14="{W14}">
 <w:comment w:id="0" w:author="Анна" w:initials="А" w:date="2026-02-01T09:00:00Z">
  <w:p w14:paraId="AAAA1111"><w:r><w:t>Проверить формулировку</w:t></w:r></w:p>
 </w:comment>
 <w:comment w:id="1" w:author="Пётр" w:initials="П" w:date="2026-02-02T12:00:00Z">
  <w:p w14:paraId="BBBB2222"><w:r><w:t>Уточнить цифры</w:t></w:r></w:p>
 </w:comment>
</w:comments>'''

_COMMENTS_EXTENDED = f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w15:commentsEx xmlns:w15="{W15}">
 <w15:commentEx w15:paraId="AAAA1111" w15:done="1"/>
 <w15:commentEx w15:paraId="BBBB2222" w15:done="0" w15:paraIdParent="AAAA1111"/>
</w15:commentsEx>'''

_CONTENT_TYPES = f'''<?xml version="1.0" encoding="UTF-8"?>
<Types xmlns="{CT}">
 <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
 <Default Extension="xml" ContentType="application/xml"/>
 <Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
 <Override PartName="/word/comments.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.comments+xml"/>
 <Override PartName="/word/commentsExtended.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.commentsExtended+xml"/>
</Types>'''

_ROOT_RELS = f'''<?xml version="1.0" encoding="UTF-8"?>
<Relationships xmlns="{RELS}">
 <Relationship Id="rId1" Type="{R}/officeDocument" Target="word/document.xml"/>
</Relationships>'''

_DOCUMENT_RELS = f'''<?xml version="1.0" encoding="UTF-8"?>
<Relationships xmlns="{RELS}">
 <Relationship Id="rId1" Type="{R}/comments" Target="comments.xml"/>
 <Relationship Id="rId2" Type="{R}/commentsExtended" Target="commentsExtended.xml"/>
</Relationships>'''


def _payload(raw: str) -> dict:
    value = json.loads(raw)
    assert isinstance(value, dict)
    return value


def _write_docx(path: Path, *, with_comments: bool = True, document: str | None = None) -> None:
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("[Content_Types].xml", _CONTENT_TYPES if with_comments else f'''<?xml version="1.0" encoding="UTF-8"?>
<Types xmlns="{CT}">
 <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
 <Default Extension="xml" ContentType="application/xml"/>
 <Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
</Types>''')
        zf.writestr("_rels/.rels", _ROOT_RELS)
        zf.writestr("word/document.xml", document or _DOCUMENT)
        if with_comments:
            zf.writestr("word/comments.xml", _COMMENTS)
            zf.writestr("word/commentsExtended.xml", _COMMENTS_EXTENDED)
            zf.writestr("word/_rels/document.xml.rels", _DOCUMENT_RELS)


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


@pytest.fixture
def workspace(tmp_path):
    from tools.prism_workspace import clear_workspace_scope, register_workspace_scope

    task_id = f"office-test-{uuid.uuid4().hex[:10]}"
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


class TestDocxReview:
    def test_reports_comments_anchors_authors_and_changes(self, workspace):
        root, task_id = workspace
        _write_docx(root / "review.docx")

        result = _payload(office.docx_review_tool("review.docx", task_id=task_id))

        assert result["success"] is True
        assert result["path"] == str(root / "review.docx")
        assert result["comment_count"] == 2
        assert result["returned_comment_count"] == 2
        assert result["resolved_comment_count"] == 1
        assert result["change_count"] == 2
        assert result["truncated"] is False

        first, second = result["comments"]
        assert first["id"] == "0"
        assert first["author"] == "Анна"
        assert first["initials"] == "А"
        assert first["date"] == "2026-02-01T09:00:00Z"
        assert first["text"] == "Проверить формулировку"
        assert first["resolved"] is True
        assert first["reply_to"] is None
        assert first["anchor"] == {
            "text": "Первый абзац с замечанием.",
            "paragraph": 1,
            "found": True,
        }

        assert second["author"] == "Пётр"
        assert second["text"] == "Уточнить цифры"
        assert second["resolved"] is False
        assert second["reply_to"] == "0"
        assert second["anchor"]["text"] == "Фрагмент для второго комментария"
        assert second["anchor"]["paragraph"] == 3

        assert result["authors"] == [
            {"name": "Анна", "initials": "А", "comments": 1, "changes": 1},
            {"name": "Пётр", "initials": "П", "comments": 1, "changes": 1},
        ]

        insertion, deletion = result["changes"]
        assert insertion == {
            "id": "1",
            "type": "insertion",
            "author": "Анна",
            "date": "2026-02-02T10:00:00Z",
            "text": "добавленный текст",
            "paragraph": 2,
            "paragraph_mark": False,
        }
        assert deletion["type"] == "deletion"
        assert deletion["author"] == "Пётр"
        assert deletion["text"] == "удалённый текст"
        assert deletion["paragraph"] == 2

    def test_file_is_never_modified(self, workspace):
        root, task_id = workspace
        target = root / "review.docx"
        _write_docx(target)
        before_bytes = target.read_bytes()
        before_stat = target.stat()
        expected_hash = hashlib.sha256(before_bytes).hexdigest()

        result = _payload(office.docx_review_tool("review.docx", task_id=task_id))

        assert target.read_bytes() == before_bytes
        assert target.stat().st_mtime_ns == before_stat.st_mtime_ns
        assert result["sha256"] == expected_hash
        assert result["file_unchanged"] is True

    def test_document_without_comments_reports_empty_lists(self, workspace):
        root, task_id = workspace
        _write_docx(
            root / "plain.docx",
            with_comments=False,
            document=f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="{W}"><w:body><w:p><w:r><w:t>Просто текст</w:t></w:r></w:p></w:body></w:document>''',
        )

        result = _payload(office.docx_review_tool("plain.docx", task_id=task_id))

        assert result["success"] is True
        assert result["comment_count"] == 0
        assert result["comments"] == []
        assert result["change_count"] == 0
        assert result["changes"] == []
        assert result["authors"] == []

    def test_include_changes_false_omits_tracked_changes(self, workspace):
        root, task_id = workspace
        _write_docx(root / "review.docx")

        result = _payload(
            office.docx_review_tool("review.docx", include_changes=False, task_id=task_id)
        )

        assert result["comment_count"] == 2
        assert result["change_count"] == 0
        assert result["changes"] == []
        assert [row["name"] for row in result["authors"]] == ["Анна", "Пётр"]

    def test_character_budget_truncates_long_threads(self, workspace):
        root, task_id = workspace
        long_document = f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="{W}" xmlns:w14="{W14}"><w:body><w:p w14:paraId="CCCC3333">
<w:commentRangeStart w:id="0"/><w:r><w:t>{"Очень длинный текст " * 200}</w:t></w:r>
<w:commentRangeEnd w:id="0"/><w:r><w:commentReference w:id="0"/></w:r></w:p></w:body></w:document>'''
        _write_docx(root / "long.docx", document=long_document)

        result = _payload(
            office.docx_review_tool("long.docx", max_chars=1000, task_id=task_id)
        )

        assert result["truncated"] is True
        used = len(result["comments"][0]["text"]) + len(result["comments"][0]["anchor"]["text"])
        assert used <= 1000

    def test_registry_dispatch_reaches_the_reviewer(self, workspace):
        root, task_id = workspace
        _write_docx(root / "review.docx")
        result = _payload(
            registry.dispatch("docx_review", {"path": "review.docx"}, task_id=task_id)
        )
        assert result["success"] is True
        assert result["comment_count"] == 2


class TestDocxReviewErrors:
    def test_legacy_doc_is_rejected(self, workspace):
        root, task_id = workspace
        (root / "old.doc").write_bytes(b"\xd0\xcf\x11\xe0legacy")
        result = _payload(office.docx_review_tool("old.doc", task_id=task_id))
        assert result["code"] == "docx_format_unsupported"
        assert ".docx" in result["error"]

    def test_non_docx_extension_is_rejected(self, workspace):
        root, task_id = workspace
        (root / "notes.txt").write_text("не документ", encoding="utf-8")
        result = _payload(office.docx_review_tool("notes.txt", task_id=task_id))
        assert result["code"] == "docx_extension_invalid"
        assert "notes.txt" in result["error"]

    def test_non_zip_file_is_reported(self, workspace):
        root, task_id = workspace
        (root / "broken.docx").write_bytes(b"this is not a zip")
        result = _payload(office.docx_review_tool("broken.docx", task_id=task_id))
        assert result["code"] == "docx_zip_invalid"
        assert "ZIP" in result["error"]

    def test_zip_without_document_part_names_the_missing_part(self, workspace):
        root, task_id = workspace
        with zipfile.ZipFile(root / "empty.docx", "w") as zf:
            zf.writestr("readme.txt", "nothing here")
        result = _payload(office.docx_review_tool("empty.docx", task_id=task_id))
        assert result["code"] == "docx_not_a_document"
        assert "word/document.xml" in result["error"]

    def test_missing_file_names_the_path(self, workspace):
        _, task_id = workspace
        result = _payload(office.docx_review_tool("absent.docx", task_id=task_id))
        assert result["code"] == "path_not_found"
        assert "absent.docx" in result["error"]


class TestPptxEdit:
    def test_added_slide_is_read_back_with_three_slides(self, workspace, approve):
        root, task_id = workspace
        pptx.pptx_write_tool("deck.pptx", _two_slides(), task_id=task_id)

        result = _payload(
            office.pptx_edit_tool(
                "deck.pptx",
                title="Третий слайд",
                bullets=["Пункт A", "Пункт B"],
                notes="Заметки третьего слайда",
                task_id=task_id,
            )
        )

        assert result["success"] is True
        assert result["slide_count"] == 3
        assert result["slide_part"] == "ppt/slides/slide3.xml"
        assert result["notes_part"] == "ppt/notesSlides/notesSlide3.xml"
        assert result["added_slide"] == {
            "index": 3,
            "title": "Третий слайд",
            "bullets_count": 2,
            "notes": True,
        }
        assert result["verified"] is True
        assert result["read_verified"] is True

        assert [call["tool"] for call in approve] == ["pptx_write", "pptx_edit"]
        edit_call = approve[-1]
        assert edit_call["paths"] == [str(root / "deck.pptx")]
        assert "3 слайда" in edit_call["preview"]
        assert "Третий слайд" in edit_call["preview"]
        assert "заметки" in edit_call["preview"]

        read = _payload(pptx.pptx_read_tool("deck.pptx", task_id=task_id))
        assert read["slide_count"] == 3
        assert [slide["title"] for slide in read["slides"]] == [
            "Первый слайд",
            "Второй слайд",
            "Третий слайд",
        ]
        assert read["slides"][0]["text"] == "Пункт один\nПункт два"
        assert read["slides"][0]["notes"] == "Заметка к первому слайду"
        assert read["slides"][1]["notes"] == "Заметка ко второму слайду"
        assert read["slides"][2]["text"] == "Пункт A\nПункт B"
        assert read["slides"][2]["notes"] == "Заметки третьего слайда"

    def test_existing_slides_and_relationships_are_preserved(self, workspace, approve):
        root, task_id = workspace
        pptx.pptx_write_tool("deck.pptx", _two_slides(), task_id=task_id)
        target = root / "deck.pptx"

        with zipfile.ZipFile(target) as zf:
            before = {name: zf.read(name) for name in zf.namelist()}

        office.pptx_edit_tool(
            "deck.pptx", title="Новый", bullets=["Один"], task_id=task_id
        )

        with zipfile.ZipFile(target) as zf:
            assert zf.testzip() is None
            after = {name: zf.read(name) for name in zf.namelist()}

        for name in (
            "ppt/slides/slide1.xml",
            "ppt/slides/slide2.xml",
            "ppt/slides/_rels/slide1.xml.rels",
            "ppt/slides/_rels/slide2.xml.rels",
            "ppt/slideMasters/slideMaster1.xml",
            "ppt/notesSlides/notesSlide1.xml",
            "ppt/notesSlides/notesSlide2.xml",
        ):
            assert after[name] == before[name], name

        # Every original presentation relationship is still present.
        from xml.etree import ElementTree as ET

        def rows(data: bytes) -> set[tuple[str, str, str]]:
            root_node = ET.fromstring(data)
            return {
                (node.get("Id"), node.get("Type"), node.get("Target"))
                for node in root_node
            }

        old_rows = rows(before["ppt/_rels/presentation.xml.rels"])
        new_rows = rows(after["ppt/_rels/presentation.xml.rels"])
        assert old_rows <= new_rows
        assert len(new_rows) == len(old_rows) + 1

    def test_notes_master_is_created_when_the_deck_has_none(self, workspace, approve):
        root, task_id = workspace
        pptx.pptx_write_tool(
            "plain.pptx", [{"title": "Один", "bullets": ["a"]}], task_id=task_id
        )
        with zipfile.ZipFile(root / "plain.pptx") as zf:
            assert not any("notesMaster" in name for name in zf.namelist())

        result = _payload(
            office.pptx_edit_tool(
                "plain.pptx", title="Два", bullets=["b"], notes="Заметка", task_id=task_id
            )
        )
        assert result["success"] is True
        assert result["notes_count"] == 1

        with zipfile.ZipFile(root / "plain.pptx") as zf:
            names = set(zf.namelist())
            content_types = zf.read("[Content_Types].xml").decode("utf-8")
            presentation = zf.read("ppt/presentation.xml").decode("utf-8")
            master_rels = zf.read("ppt/notesMasters/_rels/notesMaster1.xml.rels").decode("utf-8")
            assert "ppt/notesMasters/notesMaster1.xml" in names
            assert "/ppt/notesMasters/notesMaster1.xml" in content_types
            assert "notesMasterIdLst" in presentation
            assert "theme1.xml" in master_rels

        read = _payload(pptx.pptx_read_tool("plain.pptx", task_id=task_id))
        assert read["slide_count"] == 2
        assert read["slides"][1]["notes"] == "Заметка"

    def test_position_one_inserts_the_slide_at_the_front(self, workspace, approve):
        root, task_id = workspace
        pptx.pptx_write_tool("deck.pptx", _two_slides(), task_id=task_id)

        result = _payload(
            office.pptx_edit_tool(
                "deck.pptx", title="В начало", bullets=["Первым"], position=1, task_id=task_id
            )
        )
        assert result["added_slide"]["index"] == 1

        read = _payload(pptx.pptx_read_tool("deck.pptx", task_id=task_id))
        assert [slide["title"] for slide in read["slides"]] == [
            "В начало",
            "Первый слайд",
            "Второй слайд",
        ]

    def test_approval_denied_leaves_the_deck_untouched(self, workspace, monkeypatch):
        from tools import prism_documents_common as common

        root, task_id = workspace
        monkeypatch.setattr(common, "request_write_approval", lambda *_a, **_k: None)
        pptx.pptx_write_tool("deck.pptx", _two_slides(), task_id=task_id)
        before = (root / "deck.pptx").read_bytes()

        def deny(*_args, **_kwargs):
            raise common.DocumentToolError("approval_denied")

        monkeypatch.setattr(common, "request_write_approval", deny)
        result = _payload(
            office.pptx_edit_tool("deck.pptx", title="Не добавится", task_id=task_id)
        )

        assert result["code"] == "approval_denied"
        assert (root / "deck.pptx").read_bytes() == before

    def test_empty_slide_is_rejected_before_approval(self, workspace, approve):
        root, task_id = workspace
        pptx.pptx_write_tool("deck.pptx", _two_slides(), task_id=task_id)
        before = (root / "deck.pptx").read_bytes()

        result = _payload(office.pptx_edit_tool("deck.pptx", task_id=task_id))

        assert result["code"] == "pptx_edit_slide_empty"
        assert "title" in result["error"]
        assert [call["tool"] for call in approve] == ["pptx_write"]
        assert (root / "deck.pptx").read_bytes() == before

    def test_position_out_of_range_is_rejected(self, workspace, approve):
        root, task_id = workspace
        pptx.pptx_write_tool("deck.pptx", _two_slides(), task_id=task_id)

        result = _payload(
            office.pptx_edit_tool("deck.pptx", title="Мимо", position=9, task_id=task_id)
        )

        assert result["code"] == "pptx_edit_position_invalid"
        assert "9" in result["error"]
        assert [call["tool"] for call in approve] == ["pptx_write"]

    def test_layout_choice_prefers_title_and_body_placeholders(self):
        p = pptx.NS_P
        a = pptx.NS_A
        title_only = (
            f'<p:sldLayout xmlns:p="{p}" xmlns:a="{a}"><p:cSld><p:spTree>'
            '<p:sp><p:nvSpPr><p:cNvPr id="2" name="Title"/><p:cNvSpPr/>'
            '<p:nvPr><p:ph type="title"/></p:nvPr></p:nvSpPr></p:sp>'
            "</p:spTree></p:cSld></p:sldLayout>"
        ).encode("utf-8")
        title_body = (
            f'<p:sldLayout xmlns:p="{p}" xmlns:a="{a}"><p:cSld><p:spTree>'
            '<p:sp><p:nvSpPr><p:cNvPr id="2" name="Title"/><p:cNvSpPr/>'
            '<p:nvPr><p:ph type="title"/></p:nvPr></p:nvSpPr></p:sp>'
            '<p:sp><p:nvSpPr><p:cNvPr id="3" name="Body"/><p:cNvSpPr/>'
            '<p:nvPr><p:ph idx="1"/></p:nvPr></p:nvSpPr></p:sp>'
            "</p:spTree></p:cSld></p:sldLayout>"
        ).encode("utf-8")
        parts = {
            "ppt/slideLayouts/slideLayout1.xml": title_only,
            "ppt/slideLayouts/slideLayout2.xml": title_body,
            "ppt/slides/slide1.xml": b"<p:sld/>",
            "ppt/slides/_rels/slide1.xml.rels": (
                f'<Relationships xmlns="{RELS}"><Relationship Id="rId1" '
                f'Type="{R}/slideLayout" Target="../slideLayouts/slideLayout1.xml"/>'
                "</Relationships>"
            ).encode("utf-8"),
        }

        assert (
            office._pick_layout(parts, ["ppt/slides/slide1.xml"])
            == "ppt/slideLayouts/slideLayout2.xml"
        )

    def test_registry_dispatch_reaches_the_editor(self, workspace, approve):
        root, task_id = workspace
        pptx.pptx_write_tool("deck.pptx", _two_slides(), task_id=task_id)

        result = _payload(
            registry.dispatch(
                "pptx_edit",
                {"path": "deck.pptx", "title": "Через реестр", "bullets": ["x"]},
                task_id=task_id,
            )
        )
        assert result["success"] is True
        read = _payload(pptx.pptx_read_tool("deck.pptx", task_id=task_id))
        assert read["slides"][-1]["title"] == "Через реестр"


class TestPptxEditErrors:
    def test_legacy_ppt_is_rejected(self, workspace, approve):
        root, task_id = workspace
        (root / "old.ppt").write_bytes(b"\xd0\xcf\x11\xe0legacy")
        result = _payload(office.pptx_edit_tool("old.ppt", title="X", task_id=task_id))
        assert result["code"] == "pptx_format_unsupported"
        assert approve == []

    def test_non_pptx_extension_is_rejected(self, workspace, approve):
        root, task_id = workspace
        (root / "deck.txt").write_text("nope", encoding="utf-8")
        result = _payload(office.pptx_edit_tool("deck.txt", title="X", task_id=task_id))
        assert result["code"] == "pptx_extension_invalid"
        assert "deck.txt" in result["error"]
        assert approve == []

    def test_broken_zip_is_rejected(self, workspace, approve):
        root, task_id = workspace
        (root / "broken.pptx").write_bytes(b"this is not a zip")
        result = _payload(office.pptx_edit_tool("broken.pptx", title="X", task_id=task_id))
        assert result["code"] == "pptx_zip_invalid"
        assert approve == []

    def test_zip_without_presentation_is_rejected(self, workspace, approve):
        root, task_id = workspace
        with zipfile.ZipFile(root / "empty.pptx", "w") as zf:
            zf.writestr("readme.txt", "nothing here")
        result = _payload(office.pptx_edit_tool("empty.pptx", title="X", task_id=task_id))
        assert result["code"] == "pptx_not_a_presentation"
        assert approve == []

    def test_verification_failure_keeps_the_original(self, workspace, approve, monkeypatch):
        root, task_id = workspace
        pptx.pptx_write_tool("deck.pptx", _two_slides(), task_id=task_id)
        before = (root / "deck.pptx").read_bytes()

        def broken(*_args, **_kwargs):
            raise office._error("pptx_edit_verify_failed", detail="подмена проверки")

        monkeypatch.setattr(office, "_verify_edited", broken)
        result = _payload(
            office.pptx_edit_tool("deck.pptx", title="Новый", task_id=task_id)
        )

        assert result["code"] == "pptx_edit_verify_failed"
        assert "подмена проверки" in result["error"]
        assert (root / "deck.pptx").read_bytes() == before


class TestRegistration:
    def test_registry_entries_use_the_document_toolsets(self):
        review = registry.get_entry("docx_review")
        edit = registry.get_entry("pptx_edit")
        assert review is not None and review.toolset == "documents_read"
        assert edit is not None and edit.toolset == "documents_write"
        assert review.schema["name"] == "docx_review"
        assert edit.schema["name"] == "pptx_edit"
        assert review.schema["description"]
        assert edit.schema["description"]

    def test_module_is_auto_discovered(self):
        from tools.registry import discover_builtin_tools

        assert "tools.prism_office_edit" in set(discover_builtin_tools())

    def test_toolsets_resolve_through_prism_document_capabilities(self):
        assert "docx_review" in set(resolve_toolset("documents_read"))
        assert "pptx_edit" in set(resolve_toolset("documents_write"))
        assert "docx_review" in set(resolve_toolset("prism_documents_read"))
        assert "pptx_edit" in set(resolve_toolset("prism_documents_write"))
        assert "docx_review" not in set(resolve_toolset("prism_documents_write"))
        assert "pptx_edit" not in set(resolve_toolset("prism_documents_read"))

    def test_both_tools_are_deferred_not_core(self):
        from tools.tool_search import is_deferrable_tool_name
        from toolsets import _HERMES_CORE_TOOLS

        for name in ("docx_review", "pptx_edit"):
            assert name not in _HERMES_CORE_TOOLS
            assert is_deferrable_tool_name(name) is True

    def test_schemas_are_closed_and_bounded(self):
        review = registry.get_entry("docx_review").schema["parameters"]
        edit = registry.get_entry("pptx_edit").schema["parameters"]
        assert review.get("additionalProperties") is False
        assert review["required"] == ["path"]
        assert edit.get("additionalProperties") is False
        assert edit["required"] == ["path"]
        assert edit["properties"]["bullets"]["maxItems"] == pptx.MAX_BULLETS_PER_SLIDE
        assert edit["properties"]["position"]["minimum"] == 1

    def test_russian_aliases_cover_review_and_editing(self):
        assert _RU_ALIASES["комментарий"] == "comment"
        assert _RU_ALIASES["комментарии"] == "comment"
        assert _RU_ALIASES["правки"] == "tracked"
        assert _RU_ALIASES["рецензирование"] == "review"
        assert _RU_ALIASES["добавить"] == "add"


@pytest.fixture(scope="module")
def catalog():
    from tools.registry import discover_builtin_tools

    discover_builtin_tools()
    names = set(registry.get_all_tool_names())
    names.update({"docx_review", "pptx_edit", "docx_read", "pptx_read", "pptx_write"})
    return build_catalog(registry.get_definitions(names))


class TestToolSearch:
    @pytest.mark.parametrize(
        "query,expected",
        [
            ("комментарии в документе", "docx_review"),
            ("правки в ворде", "docx_review"),
            ("review docx comments", "docx_review"),
            ("добавить слайд в презентацию", "pptx_edit"),
            ("добавить слайд", "pptx_edit"),
            ("powerpoint add slide", "pptx_edit"),
        ],
    )
    def test_queries_reach_the_office_tools(self, catalog, query, expected):
        hits = [entry.name for entry in search_catalog(catalog, query, limit=5)]
        assert hits, f"query {query!r} returned nothing"
        assert hits[0] == expected, hits

    def test_both_tools_are_in_the_catalog(self, catalog):
        names = {entry.name for entry in catalog}
        assert {"docx_review", "pptx_edit"} <= names

    def test_tool_search_bridge_returns_the_office_tools(self):
        from tools.tool_search import dispatch_tool_search

        result = json.loads(
            dispatch_tool_search(
                {"queries": ["комментарии docx", "добавить слайд"], "limit": 3},
                current_tool_defs=registry.get_definitions(
                    {"docx_review", "pptx_edit", "docx_read", "pptx_read"}
                ),
            )
        )

        assert result["results"][0]["matches"][0] == "docx_review"
        assert result["results"][1]["matches"][0] == "pptx_edit"
        assert result["tools"]["docx_review"]["source_name"] == "documents_read"
        assert result["tools"]["pptx_edit"]["source_name"] == "documents_write"
