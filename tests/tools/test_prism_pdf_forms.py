"""Real AcroForm reads and fills against a hand-built PDF fixture.

The fixture is assembled byte by byte in this file (no reportlab, no network):
one page, a text field, a checkbox with two appearance states, a choice field
and a read-only text field.  That keeps the test suite independent of optional
document libraries except the one production dependency under test, pypdf.

Every fill is checked twice: once through the tool's own verification block and
once by opening the produced file with a fresh ``PdfReader`` in the test.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from pathlib import Path

import pytest

pytest.importorskip("pypdf")

from tools import prism_documents_common as common
from tools import prism_pdf_forms as forms


def build_form_pdf(
    path: Path,
    *,
    with_form: bool = True,
    agree_checked: bool = False,
    with_choice: bool = True,
) -> Path:
    """Write a one-page PDF with a deterministic AcroForm.

    Object layout is fixed so the cross-reference table is trivial to build;
    every offset is measured while writing, so the file is a valid PDF rather
    than a parser-specific mock.
    """
    content = b"BT /F1 12 Tf 72 700 Td (Prism PDF form) Tj ET"
    annotations = [7, 8, 12]
    fields = [7, 8, 12]
    if with_choice:
        annotations.insert(2, 9)
        fields.insert(2, 9)

    catalog = b"<< /Type /Catalog /Pages 2 0 R"
    if with_form:
        catalog += b" /AcroForm 5 0 R"
    catalog += b" >>"

    agree_value = b"/Yes" if agree_checked else b"/Off"

    objects: list[bytes] = [
        catalog,
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 6 0 R >> >> /Contents 4 0 R "
        b"/Annots [" + b" ".join(b"%d 0 R" % number for number in annotations) + b"] >>",
        b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream",
        b"<< /Fields [" + b" ".join(b"%d 0 R" % number for number in fields) + b"] "
        b"/DA (/Helv 0 Tf 0 g) /DR << /Font << /Helv 6 0 R >> >> >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Type /Annot /Subtype /Widget /FT /Tx /T (full_name) /V (Ivan Petrov) "
        b"/Rect [72 600 400 620] /P 3 0 R /F 4 /DA (/Helv 12 Tf 0 g) >>",
        b"<< /Type /Annot /Subtype /Widget /FT /Btn /T (agree) /V " + agree_value +
        b" /Rect [72 560 90 578] /P 3 0 R /F 4 /AS " + agree_value +
        b" /AP << /N << /Yes 10 0 R /Off 11 0 R >> >> >>",
        b"<< /Type /Annot /Subtype /Widget /FT /Ch /T (country) /V (RU) "
        b"/Opt [[(RU) (Russia)] [(US) (USA)]] /Rect [72 520 250 540] /P 3 0 R /F 4 "
        b"/DA (/Helv 12 Tf 0 g) >>",
        b"<< /Type /XObject /Subtype /Form /BBox [0 0 18 18] /Length 0 >>\nstream\n\nendstream",
        b"<< /Type /XObject /Subtype /Form /BBox [0 0 18 18] /Length 0 >>\nstream\n\nendstream",
        b"<< /Type /Annot /Subtype /Widget /FT /Tx /T (locked) /V (sealed) "
        b"/Ff 1 /Rect [72 480 400 500] /P 3 0 R /F 4 /DA (/Helv 12 Tf 0 g) >>",
    ]

    output = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for index, body in enumerate(objects, 1):
        offsets.append(len(output))
        output += b"%d 0 obj\n" % index + body + b"\nendobj\n"
    xref = len(output)
    output += b"xref\n0 %d\n" % (len(objects) + 1)
    output += b"0000000000 65535 f \n"
    for offset in offsets[1:]:
        output += b"%010d 00000 n \n" % offset
    output += (
        b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n"
        % (len(objects) + 1, xref)
    )
    path.write_bytes(bytes(output))
    return path


def payload(raw: str) -> dict:
    result = json.loads(raw)
    assert isinstance(result, dict)
    return result


@pytest.fixture(autouse=True)
def _reset_lazy_cache():
    common.clear_ensured_cache()
    yield
    common.clear_ensured_cache()


@pytest.fixture
def workspace(tmp_path):
    task_id = f"pdf-forms-{uuid.uuid4().hex[:10]}"
    from tools.prism_workspace import clear_workspace_scope, register_workspace_scope

    register_workspace_scope(task_id, tmp_path)
    try:
        yield tmp_path, task_id
    finally:
        clear_workspace_scope(task_id)


@pytest.fixture
def approve(monkeypatch):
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
    def fake(*_args, **_kwargs):
        raise common.DocumentToolError("approval_denied")

    monkeypatch.setattr(common, "request_write_approval", fake)


@pytest.fixture
def form(workspace):
    root, task_id = workspace
    return build_form_pdf(root / "form.pdf"), task_id


# ── read ────────────────────────────────────────────────────────────────────


class TestRead:
    def test_lists_names_types_and_current_values(self, form):
        path, task_id = form

        result = payload(forms.pdf_forms_action("read", str(path), task_id=task_id))

        assert result["success"] is True
        assert result["action"] == "read"
        assert result["path"] == str(path)
        assert result["page_count"] == 1
        assert result["field_count"] == 4
        names = [field["name"] for field in result["fields"]]
        assert names == sorted(names) == ["agree", "country", "full_name", "locked"]

        by_name = {field["name"]: field for field in result["fields"]}
        assert by_name["full_name"]["type"] == "text"
        assert by_name["full_name"]["pdf_type"] == "/Tx"
        assert by_name["full_name"]["value"] == "Ivan Petrov"
        assert by_name["agree"]["type"] == "checkbox"
        assert by_name["agree"]["value"] == "Off"
        assert by_name["agree"]["checked"] is False
        assert by_name["agree"]["states"] == ["Yes", "Off"]
        assert by_name["country"]["type"] == "choice"
        assert by_name["country"]["value"] == "RU"
        assert by_name["country"]["options"] == [
            {"value": "RU", "label": "Russia"},
            {"value": "US", "label": "USA"},
        ]
        assert by_name["locked"]["read_only"] is True

    def test_read_never_asks_for_approval(self, form, monkeypatch):
        path, task_id = form
        monkeypatch.setattr(
            common,
            "request_write_approval",
            lambda *a, **k: pytest.fail("read must not ask for write approval"),
        )

        assert payload(forms.pdf_forms_action("read", str(path), task_id=task_id))["success"] is True

    def test_pdf_without_a_form_is_reported(self, workspace):
        root, task_id = workspace
        path = build_form_pdf(root / "plain.pdf", with_form=False)

        result = payload(forms.pdf_forms_action("read", str(path), task_id=task_id))

        assert result["success"] is False
        assert result["code"] == "pdf_forms_missing"
        assert "AcroForm" in result["error"]

    def test_encrypted_pdf_is_not_bypassed(self, form, workspace):
        path, task_id = form
        from pypdf import PdfWriter

        root, _ = workspace
        encrypted = root / "encrypted.pdf"
        writer = PdfWriter(clone_from=str(path))
        writer.encrypt("secret")
        with encrypted.open("wb") as handle:
            writer.write(handle)

        result = payload(forms.pdf_forms_action("read", str(encrypted), task_id=task_id))

        assert result["code"] == "pdf_encrypted"
        assert "парол" in result["error"]

    def test_non_pdf_extension_is_rejected(self, workspace):
        root, task_id = workspace
        fake = root / "notes.txt"
        fake.write_text("not a pdf", encoding="utf-8")

        assert payload(forms.pdf_forms_action("read", str(fake), task_id=task_id))["code"] == "pdf_source_invalid"


# ── fill ────────────────────────────────────────────────────────────────────


class TestFill:
    def test_text_and_checkbox_are_written_and_re_read(self, form, approve):
        path, task_id = form
        root = path.parent
        target = root / "filled.pdf"
        before = hashlib.sha256(path.read_bytes()).hexdigest()

        result = payload(
            forms.pdf_forms_action(
                "fill",
                str(path),
                output=str(target),
                fields={"full_name": "Maria Ivanova", "agree": True},
                task_id=task_id,
            )
        )

        assert result["success"] is True, result
        assert result["path"] == str(target)
        assert result["input"] == str(path)
        assert result["filled_count"] == 2
        assert result["verification"] == {
            "verified": True,
            "source": "pypdf_re-read",
            "page_count": 1,
            "field_count": 2,
        }
        assert target.is_file()
        assert hashlib.sha256(path.read_bytes()).hexdigest() == before, "source must stay untouched"

        from pypdf import PdfReader

        reader = PdfReader(str(target))
        fields = reader.get_fields()
        assert fields["full_name"].get("/V") == "Maria Ivanova"
        assert str(fields["agree"].get("/V")) == "/Yes"
        widgets = {
            str(annotation.get_object().get("/T")): annotation.get_object()
            for annotation in reader.pages[0]["/Annots"]
        }
        assert str(widgets["agree"].get("/AS")) == "/Yes", "the checkbox must render as checked"
        assert bool(reader.trailer["/Root"]["/AcroForm"].get("/NeedAppearances")) is True
        assert len(reader.pages) == 1
        assert "Prism PDF form" in (reader.pages[0].extract_text() or "")
        assert [call["tool"] for call in approve] == ["pdf_forms"]
        assert "full_name" in approve[0]["preview"]
        assert "Maria Ivanova" in approve[0]["preview"]

    def test_checkbox_can_be_cleared(self, workspace, approve):
        root, task_id = workspace
        source = build_form_pdf(root / "checked.pdf", agree_checked=True)
        target = root / "unchecked.pdf"

        result = payload(
            forms.pdf_forms_action(
                "fill", str(source), output=str(target), fields={"agree": False}, task_id=task_id
            )
        )

        assert result["success"] is True, result
        from pypdf import PdfReader

        assert str(PdfReader(str(target)).get_fields()["agree"].get("/V")) == "/Off"

    def test_checkbox_accepts_an_explicit_state(self, form, approve):
        path, task_id = form
        target = path.parent / "state.pdf"

        result = payload(
            forms.pdf_forms_action(
                "fill", str(path), output=str(target), fields={"agree": "/Yes"}, task_id=task_id
            )
        )

        assert result["success"] is True, result
        assert result["fields"] == [{"name": "agree", "type": "checkbox", "value": "Yes"}]

    def test_leaf_name_is_resolved_for_a_nested_field(self):
        class FakeField(dict):
            pass

        fields = {"person.name": FakeField({"/T": "name", "/FT": "/Tx", "/V": "old"})}
        assert forms._resolve_field_name("person.name", fields) == "person.name"
        assert forms._resolve_field_name("name", fields) == "person.name"

    def test_cyrillic_text_is_preserved_in_the_field_value(self, form, approve):
        path, task_id = form
        target = path.parent / "cyrillic.pdf"

        result = payload(
            forms.pdf_forms_action(
                "fill",
                str(path),
                output=str(target),
                fields={"full_name": "Мария Иванова"},
                task_id=task_id,
            )
        )

        assert result["success"] is True, result
        from pypdf import PdfReader

        assert PdfReader(str(target)).get_fields()["full_name"].get("/V") == "Мария Иванова"

    def test_existing_output_requires_overwrite(self, form, approve):
        path, task_id = form
        target = path.parent / "exists.pdf"
        target.write_bytes(b"keep me")

        refused = payload(
            forms.pdf_forms_action(
                "fill", str(path), output=str(target), fields={"full_name": "X"}, task_id=task_id
            )
        )

        assert refused["code"] == "pdf_output_exists"
        assert target.read_bytes() == b"keep me"

        replaced = payload(
            forms.pdf_forms_action(
                "fill",
                str(path),
                output=str(target),
                fields={"full_name": "X"},
                overwrite=True,
                task_id=task_id,
            )
        )
        assert replaced["success"] is True, replaced
        assert target.read_bytes() != b"keep me"

    def test_output_must_differ_from_input(self, form, approve):
        path, task_id = form

        result = payload(
            forms.pdf_forms_action(
                "fill", str(path), output=str(path), fields={"full_name": "X"}, task_id=task_id
            )
        )

        assert result["code"] == "pdf_output_same_as_input"
        assert approve == []

    def test_denied_approval_writes_nothing(self, form, deny):
        path, task_id = form
        target = path.parent / "never.pdf"

        result = payload(
            forms.pdf_forms_action(
                "fill", str(path), output=str(target), fields={"full_name": "X"}, task_id=task_id
            )
        )

        assert result["code"] == "approval_denied"
        assert not target.exists()


# ── validation ──────────────────────────────────────────────────────────────


class TestErrors:
    def test_unknown_field_is_named(self, form, approve):
        path, task_id = form

        result = payload(
            forms.pdf_forms_action(
                "fill", str(path), output=str(path.parent / "x.pdf"), fields={"nope": "1"}, task_id=task_id
            )
        )

        assert result["code"] == "pdf_field_not_found"
        assert "nope" in result["error"]
        assert approve == []

    def test_read_only_field_is_refused(self, form, approve):
        path, task_id = form

        result = payload(
            forms.pdf_forms_action(
                "fill",
                str(path),
                output=str(path.parent / "x.pdf"),
                fields={"locked": "new"},
                task_id=task_id,
            )
        )

        assert result["code"] == "pdf_field_read_only"
        assert "locked" in result["error"]

    def test_choice_field_is_not_silently_ignored(self, form, approve):
        path, task_id = form

        result = payload(
            forms.pdf_forms_action(
                "fill",
                str(path),
                output=str(path.parent / "x.pdf"),
                fields={"country": "US"},
                task_id=task_id,
            )
        )

        assert result["code"] == "pdf_field_not_fillable"
        assert "choice" in result["error"]

    def test_unknown_checkbox_state_lists_the_allowed_ones(self, form, approve):
        path, task_id = form

        result = payload(
            forms.pdf_forms_action(
                "fill",
                str(path),
                output=str(path.parent / "x.pdf"),
                fields={"agree": "Maybe"},
                task_id=task_id,
            )
        )

        assert result["code"] == "pdf_checkbox_state_unknown"
        assert "Yes" in result["error"] and "Off" in result["error"]

    def test_empty_fields_object_is_rejected(self, form, approve):
        path, task_id = form

        result = payload(
            forms.pdf_forms_action(
                "fill", str(path), output=str(path.parent / "x.pdf"), fields={}, task_id=task_id
            )
        )

        assert result["code"] == "pdf_fields_required"

    def test_missing_output_is_rejected(self, form, approve):
        path, task_id = form

        result = payload(
            forms.pdf_forms_action("fill", str(path), fields={"full_name": "X"}, task_id=task_id)
        )

        assert result["code"] == "pdf_output_required"

    def test_unknown_action_lists_read_and_fill(self, form):
        path, task_id = form

        result = payload(forms.pdf_forms_action("erase", str(path), task_id=task_id))

        assert result["code"] == "pdf_forms_action_invalid"
        assert "read" in result["error"] and "fill" in result["error"]

    def test_verification_rejects_a_wrong_value(self, form, monkeypatch):
        path, task_id = form
        target = path.parent / "verified.pdf"
        monkeypatch.setattr(common, "request_write_approval", lambda *a, **k: None)

        result = payload(
            forms.pdf_forms_action(
                "fill", str(path), output=str(target), fields={"full_name": "Correct"}, task_id=task_id
            )
        )
        assert result["success"] is True, result

        with pytest.raises(forms.PdfFormsError) as caught:
            forms._verify_filled(
                target,
                [{"name": "full_name", "type": "text", "value": "Different"}],
                1,
            )

        assert caught.value.code == "pdf_verify_failed"
        assert "full_name" in str(caught.value)

    def test_errors_are_json_with_russian_text(self, form):
        path, task_id = form

        result = payload(forms.pdf_forms_action("read", str(path.parent / "nope.pdf"), task_id=task_id))

        assert result["success"] is False
        assert result["code"] == "path_not_found"
        assert any("а" <= ch.lower() <= "я" for ch in result["error"])
