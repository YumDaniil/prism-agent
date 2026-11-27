"""Prism PPTX tools on the Python standard library.

Reads and writes PowerPoint Open XML presentations without ``python-pptx``:
``zipfile`` opens the package and ``xml.etree.ElementTree`` parses the parts.
The writer emits the minimal part graph PowerPoint needs — content types,
package and part relationships, presentation, one slide master, one
"Title and Content" layout, two themes, a notes master and, when notes are
present, one notes slide per slide.

Reads are bounded: slide count and extracted character count are capped, a
single XML part may not exceed 64 MB, and every path stays inside the Prism
workspace.  Writes are atomic (temporary file in the target folder, then
``os.replace``) and are verified before the target is touched: the archive
must pass ``ZipFile.testzip`` and every XML/RELS part must parse.

The writer is deliberately small: 16:9 slides, one "Title and Content"
layout, text and speaker notes only (no images, tables, charts or animations).
Title line breaks become separate title paragraphs, notes keep their line
breaks, and line breaks inside one bullet are flattened to spaces.
"""

from __future__ import annotations

import datetime as _dt
import os
import posixpath
import re
import tempfile
import zipfile
from pathlib import Path
from typing import Any, Iterable
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape

from tools import prism_documents_common as common
from tools.prism_documents_common import DocumentToolError
from tools.registry import registry

# ── namespaces ───────────────────────────────────────────────────────────────

NS_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
NS_P = "http://schemas.openxmlformats.org/presentationml/2006/main"
NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
NS_CT = "http://schemas.openxmlformats.org/package/2006/content-types"
NS_CP = "http://schemas.openxmlformats.org/package/2006/metadata/core-properties"
NS_DC = "http://purl.org/dc/elements/1.1/"
NS_DCTERMS = "http://purl.org/dc/terms/"
NS_DCMITYPE = "http://purl.org/dc/dcmitype/"
NS_XSI = "http://www.w3.org/2001/XMLSchema-instance"
NS_EP = "http://schemas.openxmlformats.org/officeDocument/2006/extended-properties"
NS_VT = "http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes"

_XMLNS_A = f'xmlns:a="{NS_A}"'
_XMLNS_P = f'xmlns:p="{NS_P}"'
_XMLNS_R = f'xmlns:r="{NS_R}"'

_NS = {"a": NS_A, "p": NS_P, "r": NS_R}

# ── limits and constants ─────────────────────────────────────────────────────

READ_DEFAULT_SLIDES = 200
READ_MAX_SLIDES = 1000
READ_DEFAULT_CHARS = 200_000
READ_MAX_CHARS = 2_000_000
WRITE_MAX_SLIDES = 500
MAX_BULLETS_PER_SLIDE = 200
MAX_TITLE_CHARS = 1_000
MAX_BULLET_CHARS = 5_000
MAX_NOTES_CHARS = 50_000
MAX_PART_BYTES = 64 * 1024 * 1024

#: 16:9 widescreen, the writer's default.
SLIDE_WIDTH_EMU = 12_192_000
SLIDE_HEIGHT_EMU = 6_858_000
#: OOXML default when a presentation omits p:sldSz (4:3).
DEFAULT_SLIDE_WIDTH_EMU = 9_144_000
DEFAULT_SLIDE_HEIGHT_EMU = 6_858_000
NOTES_WIDTH_EMU = 6_858_000
NOTES_HEIGHT_EMU = 9_144_000

_SLIDE_MASTER_PART = "ppt/slideMasters/slideMaster1.xml"
_SLIDE_LAYOUT_PART = "ppt/slideLayouts/slideLayout1.xml"
_THEME_PART = "ppt/theme/theme1.xml"
_NOTES_MASTER_PART = "ppt/notesMasters/notesMaster1.xml"

_DECORATIVE_PLACEHOLDERS = frozenset({"sldNum", "dt", "ftr", "hdr", "sldImg"})
_TITLE_PLACEHOLDERS = frozenset({"title", "ctrTitle"})

#: code -> Russian text.  Unknown codes fall back to the shared document text.
_MESSAGES: dict[str, str] = {
    "pptx_read_failed": "Не удалось прочитать PPTX: {detail}",
    "pptx_zip_invalid": "Файл не является ZIP-архивом PowerPoint: {detail}",
    "pptx_not_a_presentation": "В файле нет презентации PowerPoint (ppt/presentation.xml)",
    "pptx_xml_invalid": "Повреждён XML в части «{part}»: {detail}",
    "pptx_part_too_large": "Часть «{part}» слишком велика для чтения: {size} байт (предел {limit})",
    "pptx_format_unsupported": "Старый формат .ppt не поддерживается; сохраните файл как .pptx",
    "pptx_extension_invalid": "Презентацию можно сохранить только с расширением .pptx: {path}",
    "pptx_slides_required": "Для создания презентации нужен непустой массив slides",
    "pptx_too_many_slides": "Слишком много слайдов: {count} (предел {limit})",
    "pptx_slide_invalid": "Слайд №{index} недопустим: {detail}",
    "pptx_write_failed": "Не удалось создать PPTX: {detail}",
    "pptx_verify_failed": "PPTX не сохранён: проверка архива и XML не пройдена ({detail})",
}

_ILLEGAL_XML = re.compile(
    "[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]"
)


def _error_text(code: str, **params: Any) -> str:
    template = _MESSAGES.get(code, "Не удалось выполнить операцию с презентацией")
    try:
        return template.format(**params)
    except (KeyError, IndexError, ValueError):
        return template


def _error(code: str, **params: Any) -> DocumentToolError:
    """PPTX error with a stable machine code and Russian text."""
    return DocumentToolError(code, _error_text(code, **params), **params)


def _bounded_int(value: Any, default: int, minimum: int, maximum: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(minimum, min(maximum, number))


def _clean_text(value: Any) -> str:
    """Drop XML-illegal code points; keep tabs/newlines for the writer to split."""
    return _ILLEGAL_XML.sub("", str(value))


def _escaped(value: Any) -> str:
    return escape(_clean_text(value))


def _lines(value: str) -> list[str]:
    return value.replace("\r\n", "\n").replace("\r", "\n").split("\n")


# ── package/relationship helpers ─────────────────────────────────────────────


def _rels_part(part: str) -> str:
    if not part:
        return "_rels/.rels"
    directory, name = posixpath.split(part)
    return posixpath.join(directory, "_rels", f"{name}.rels")


def _resolve_target(part: str, target: str) -> str:
    """Resolve a relationship target against the part that owns it."""
    if target.startswith("/"):
        return posixpath.normpath(target.lstrip("/"))
    base = posixpath.dirname(part)
    return posixpath.normpath(posixpath.join(base, target))


def _part_info(zf: zipfile.ZipFile, part: str) -> zipfile.ZipInfo:
    try:
        return zf.getinfo(part)
    except KeyError:
        raise _error("pptx_read_failed", detail=f"в архиве нет части «{part}»") from None


def _read_part(zf: zipfile.ZipFile, part: str) -> bytes:
    info = _part_info(zf, part)
    if info.file_size > MAX_PART_BYTES:
        raise _error(
            "pptx_part_too_large",
            part=part,
            size=info.file_size,
            limit=MAX_PART_BYTES,
        )
    try:
        return zf.read(part)
    except (zipfile.BadZipFile, OSError, RuntimeError) as exc:
        raise _error("pptx_read_failed", detail=str(exc)) from exc


def _parse_xml(data: bytes, part: str) -> ET.Element:
    # OOXML parts never carry a DTD.  Rejecting one blocks entity-expansion
    # ("billion laughs") payloads before ElementTree hands them to expat.
    if b"<!DOCTYPE" in data or b"<!ENTITY" in data:
        raise _error(
            "pptx_xml_invalid",
            part=part,
            detail="DTD и сущности в PPTX не поддерживаются",
        )
    try:
        return ET.fromstring(data)
    except ET.ParseError as exc:
        raise _error("pptx_xml_invalid", part=part, detail=str(exc)) from exc


def _relationships(
    zf: zipfile.ZipFile, part: str
) -> dict[str, tuple[str, str, bool]]:
    """id -> (relationship type, resolved part, is_external) for one part."""
    rels_part = _rels_part(part)
    if rels_part not in zf.namelist():
        return {}
    root = _parse_xml(_read_part(zf, rels_part), rels_part)
    result: dict[str, tuple[str, str, bool]] = {}
    for node in root:
        if not str(node.tag).endswith("Relationship"):
            continue
        rel_id = node.get("Id") or ""
        rel_type = node.get("Type") or ""
        target = node.get("Target") or ""
        external = (node.get("TargetMode") or "").lower() == "external"
        if not rel_id or not target:
            continue
        kind = rel_type.rsplit("/", 1)[-1] if rel_type else ""
        resolved = "" if external else _resolve_target(part, target)
        result[rel_id] = (kind, resolved, external)
    return result


def _find_relationship(
    relationships: dict[str, tuple[str, str, bool]], kind: str
) -> str:
    for rel_id in sorted(relationships, key=_rel_sort_key):
        rel_type, target, external = relationships[rel_id]
        if rel_type == kind and not external:
            return target
    return ""


def _rel_sort_key(rel_id: str) -> tuple[int, str]:
    suffix = rel_id[3:] if rel_id.startswith("rId") else ""
    return (int(suffix) if suffix.isdigit() else 10**9, rel_id)


def _presentation_part(zf: zipfile.ZipFile) -> str:
    root_rels = _relationships(zf, "")
    office_document = _find_relationship(root_rels, "officeDocument")
    if office_document and office_document in zf.namelist():
        return office_document
    if "ppt/presentation.xml" in zf.namelist():
        return "ppt/presentation.xml"
    raise _error("pptx_not_a_presentation")


def _placeholder(shape: ET.Element) -> ET.Element | None:
    return shape.find("p:nvSpPr/p:nvPr/p:ph", _NS)


def _paragraph_text(paragraph: ET.Element) -> str:
    pieces: list[str] = []
    for child in paragraph:
        local = child.tag.rsplit("}", 1)[-1]
        if local == "r":
            text = child.find("a:t", _NS)
            if text is not None and text.text:
                pieces.append(text.text)
        elif local == "fld":
            text = child.find("a:t", _NS)
            if text is not None and text.text:
                pieces.append(text.text)
        elif local == "br":
            pieces.append("\n")
    return "".join(pieces)


def _paragraph_entry(paragraph: ET.Element) -> dict[str, Any]:
    text = _paragraph_text(paragraph)
    props = paragraph.find("a:pPr", _NS)
    level = 0
    bullet = False
    if props is not None:
        try:
            level = max(0, int(props.get("lvl") or 0))
        except ValueError:
            level = 0
        bullet = (
            props.find("a:buChar", _NS) is not None
            or props.find("a:buAutoNum", _NS) is not None
        )
    return {"text": text, "level": level, "bullet": bullet}


def _paragraphs(shape: ET.Element) -> list[dict[str, Any]]:
    body = shape.find("p:txBody", _NS)
    if body is None:
        return []
    result: list[dict[str, Any]] = []
    for paragraph in body.findall("a:p", _NS):
        if _paragraph_text(paragraph) or paragraph.find("a:pPr", _NS) is not None:
            result.append(_paragraph_entry(paragraph))
    return result


def _shape_name(shape: ET.Element) -> str:
    node = shape.find("p:nvSpPr/p:cNvPr", _NS)
    return (node.get("name") or "") if node is not None else ""


def _slide_text(shape: ET.Element) -> str:
    return "\n".join(item["text"] for item in _paragraphs(shape))


def _notes_text(sp_tree: ET.Element) -> str:
    body_shapes: list[ET.Element] = []
    for shape in sp_tree.findall("p:sp", _NS):
        ph = _placeholder(shape)
        ph_type = (ph.get("type") or "") if ph is not None else ""
        if ph_type == "body":
            body_shapes.append(shape)
    if not body_shapes:
        for shape in sp_tree.findall("p:sp", _NS):
            ph = _placeholder(shape)
            ph_type = (ph.get("type") or "") if ph is not None else ""
            if ph_type not in _DECORATIVE_PLACEHOLDERS:
                body_shapes.append(shape)
    paragraphs: list[str] = []
    for shape in body_shapes:
        paragraphs.extend(item["text"] for item in _paragraphs(shape))
    return "\n".join(paragraphs).strip()


def _slide_size(presentation: ET.Element) -> dict[str, Any]:
    node = presentation.find("p:sldSz", _NS)
    width = DEFAULT_SLIDE_WIDTH_EMU
    height = DEFAULT_SLIDE_HEIGHT_EMU
    if node is not None:
        try:
            width = int(node.get("cx") or width)
            height = int(node.get("cy") or height)
        except ValueError:
            width, height = DEFAULT_SLIDE_WIDTH_EMU, DEFAULT_SLIDE_HEIGHT_EMU
    width = max(1, width)
    height = max(1, height)
    return {
        "width_emu": width,
        "height_emu": height,
        "width_inches": round(width / 914_400, 3),
        "height_inches": round(height / 914_400, 3),
        "width_cm": round(width / 360_000, 2),
        "height_cm": round(height / 360_000, 2),
        "aspect_ratio": round(width / height, 4),
    }


def _read_slide(
    zf: zipfile.ZipFile, part: str, index: int
) -> dict[str, Any]:
    root = _parse_xml(_read_part(zf, part), part)
    sp_tree = root.find("p:cSld/p:spTree", _NS)
    if sp_tree is None:
        return {
            "index": index,
            "title": "",
            "text": "",
            "paragraphs": [],
            "notes": "",
            "shape_count": 0,
        }

    titles: list[str] = []
    body_paragraphs: list[dict[str, Any]] = []
    for shape in sp_tree.iter(f"{{{NS_P}}}sp"):
        ph = _placeholder(shape)
        ph_type = (ph.get("type") or "") if ph is not None else ""
        if ph_type in _DECORATIVE_PLACEHOLDERS:
            continue
        if ph_type in _TITLE_PLACEHOLDERS:
            text = _slide_text(shape).strip()
            if text:
                titles.append(text)
            continue
        body_paragraphs.extend(_paragraphs(shape))

    # Tables and SmartArt live in p:graphicFrame rather than p:sp; their cell
    # text is still slide text a reader expects to see.
    for frame in sp_tree.iter(f"{{{NS_P}}}graphicFrame"):
        for paragraph in frame.iter(f"{{{NS_A}}}p"):
            if _paragraph_text(paragraph):
                body_paragraphs.append(_paragraph_entry(paragraph))

    notes = ""
    slide_rels = _relationships(zf, part)
    notes_part = _find_relationship(slide_rels, "notesSlide")
    if notes_part and notes_part in zf.namelist():
        notes_root = _parse_xml(_read_part(zf, notes_part), notes_part)
        notes_tree = notes_root.find("p:cSld/p:spTree", _NS)
        if notes_tree is not None:
            notes = _notes_text(notes_tree)

    text = "\n".join(item["text"] for item in body_paragraphs)
    return {
        "index": index,
        "title": "\n".join(titles),
        "text": text,
        "paragraphs": body_paragraphs,
        "notes": notes,
        "shape_count": len(sp_tree.findall("p:sp", _NS)),
    }


def _truncate_slides(
    slides: list[dict[str, Any]], max_chars: int
) -> tuple[list[dict[str, Any]], bool]:
    """Clip titles/paragraphs/notes to a shared character budget, in slide order.

    ``text`` is rebuilt from the surviving paragraphs, so the same content is
    never charged to the budget twice.
    """
    remaining = max(0, max_chars)
    truncated = False
    for slide in slides:
        title = slide.get("title") or ""
        if remaining <= 0:
            if title:
                slide["title"] = ""
                truncated = True
        elif len(title) > remaining:
            slide["title"] = title[:remaining]
            truncated = True
            remaining = 0
        else:
            remaining -= len(title)

        clipped: list[dict[str, Any]] = []
        for paragraph in slide.get("paragraphs") or []:
            value = paragraph.get("text") or ""
            if remaining <= 0:
                if value:
                    truncated = True
                continue
            if len(value) > remaining:
                paragraph = dict(paragraph)
                paragraph["text"] = value[:remaining]
                truncated = True
                remaining = 0
            else:
                remaining -= len(value)
            clipped.append(paragraph)
        slide["paragraphs"] = clipped
        rebuilt = "\n".join(item["text"] for item in clipped)
        if not clipped and slide.get("text"):
            original = slide.get("text") or ""
            rebuilt = original[:remaining]
            if len(original) > remaining:
                truncated = True
            remaining -= len(rebuilt)
        slide["text"] = rebuilt

        notes = slide.get("notes") or ""
        if remaining <= 0:
            if notes:
                slide["notes"] = ""
                truncated = True
        elif len(notes) > remaining:
            slide["notes"] = notes[:remaining]
            truncated = True
            remaining = 0
        else:
            remaining -= len(notes)
    return slides, truncated


# ── reader ───────────────────────────────────────────────────────────────────


def _read_presentation(
    path: Path, *, max_slides: int, max_chars: int
) -> dict[str, Any]:
    if path.suffix.lower() == ".ppt":
        raise _error("pptx_format_unsupported")
    try:
        zf = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as exc:
        raise _error("pptx_zip_invalid", detail=str(exc)) from exc

    with zf:
        presentation_part = _presentation_part(zf)
        presentation_rels = _relationships(zf, presentation_part)
        root = _parse_xml(_read_part(zf, presentation_part), presentation_part)

        slide_parts: list[str] = []
        id_list = root.find("p:sldIdLst", _NS)
        if id_list is not None:
            for node in id_list.findall("p:sldId", _NS):
                rel_id = node.get(f"{{{NS_R}}}id") or ""
                rel = presentation_rels.get(rel_id)
                if rel and not rel[2] and rel[1]:
                    slide_parts.append(rel[1])

        total = len(slide_parts)
        selected = slide_parts[:max_slides]
        slides: list[dict[str, Any]] = []
        for offset, part in enumerate(selected, start=1):
            if part not in zf.namelist():
                raise _error("pptx_read_failed", detail=f"в архиве нет слайда «{part}»")
            slides.append(_read_slide(zf, part, offset))

    slides, char_truncated = _truncate_slides(slides, max_chars)
    return {
        "path": str(path),
        "slide_count": total,
        "returned_slide_count": len(slides),
        "truncated": char_truncated or total > len(slides),
        "slides_truncated": total > len(slides),
        "chars_truncated": char_truncated,
        "size": _slide_size(root),
        "slides": slides,
    }


@common.document_tool
def pptx_read_tool(
    path: str,
    *,
    max_slides: Any = READ_DEFAULT_SLIDES,
    max_chars: Any = READ_DEFAULT_CHARS,
    task_id: str = "default",
) -> str:
    """Read slide titles, body text, notes and dimensions from a PPTX file."""
    source = common.resolve_input(path, task_id)
    slides_limit = _bounded_int(
        max_slides, READ_DEFAULT_SLIDES, 1, READ_MAX_SLIDES
    )
    chars_limit = _bounded_int(max_chars, READ_DEFAULT_CHARS, 1_000, READ_MAX_CHARS)
    result = _read_presentation(
        source, max_slides=slides_limit, max_chars=chars_limit
    )
    return common.ok_json(**result)


# ── writer: XML building blocks ──────────────────────────────────────────────

_GROUP_SHAPE = (
    '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
    '<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/>'
    '<a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>'
)


def _declaration(body: str) -> bytes:
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n' + body
    ).encode("utf-8")


def _level_prs(step: int, size: int) -> str:
    return "".join(
        f'<a:lvl{level}pPr marL="{step * (level - 1)}" algn="l" defTabSz="457200" '
        f'rtl="0" eaLnBrk="1" latinLnBrk="0" hangingPunct="1">'
        f'<a:defRPr sz="{size}" kern="1200"><a:solidFill><a:schemeClr val="tx1"/>'
        f'</a:solidFill><a:latin typeface="+mn-lt"/><a:ea typeface="+mn-ea"/>'
        f'<a:cs typeface="+mn-cs"/></a:defRPr></a:lvl{level}pPr>'
        for level in range(1, 10)
    )


def _run(text: str, size: int, *, bold: bool = False) -> str:
    bold_attr = ' b="1"' if bold else ""
    return (
        f'<a:r><a:rPr lang="ru-RU" sz="{size}"{bold_attr} dirty="0"/>'
        f'<a:t xml:space="preserve">{_escaped(text)}</a:t></a:r>'
    )


def _plain_paragraph(text: str, size: int, *, bold: bool = False) -> str:
    return f"<a:p>{_run(text, size, bold=bold)}</a:p>"


def _title_body(title: str) -> str:
    paragraphs = []
    for line in _lines(title):
        if line:
            paragraphs.append(_plain_paragraph(line, 4000, bold=True))
        else:
            paragraphs.append('<a:p><a:endParaRPr lang="ru-RU" sz="4000"/></a:p>')
    return (
        "<p:txBody><a:bodyPr/><a:lstStyle/>"
        + ("".join(paragraphs) or '<a:p><a:endParaRPr lang="ru-RU" sz="4000"/></a:p>')
        + "</p:txBody>"
    )


def _bullet_body(bullets: list[str]) -> str:
    paragraphs: list[str] = []
    for raw in bullets:
        text = " ".join(part.strip() for part in _lines(raw)).strip()
        if not text:
            paragraphs.append(
                '<a:p><a:pPr marL="342900" indent="-342900" lvl="0"><a:buNone/>'
                '</a:pPr><a:endParaRPr lang="ru-RU" sz="2400"/></a:p>'
            )
            continue
        paragraphs.append(
            '<a:p><a:pPr marL="342900" indent="-342900" lvl="0">'
            '<a:buFont typeface="Arial"/><a:buChar char="•"/></a:pPr>'
            f'{_run(text, 2400)}</a:p>'
        )
    return (
        "<p:txBody><a:bodyPr/><a:lstStyle/>"
        + "".join(paragraphs)
        + "</p:txBody>"
    )


def _notes_body(notes: str) -> str:
    paragraphs = [
        _plain_paragraph(line, 1200) for line in _lines(notes)
    ] or ['<a:p><a:endParaRPr lang="ru-RU" sz="1200"/></a:p>']
    return (
        "<p:txBody><a:bodyPr/><a:lstStyle/>"
        + "".join(paragraphs)
        + "</p:txBody>"
    )


def _slide_xml(title: str, bullets: list[str], index: int) -> bytes:
    shapes: list[str] = []
    if title.strip():
        shapes.append(
            '<p:sp><p:nvSpPr><p:cNvPr id="2" name="Title 1"/>'
            '<p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr>'
            '<p:nvPr><p:ph type="title"/></p:nvPr></p:nvSpPr>'
            '<p:spPr><a:xfrm><a:off x="838200" y="365125"/>'
            '<a:ext cx="10515600" cy="1325563"/></a:xfrm></p:spPr>'
            f"{_title_body(title)}</p:sp>"
        )
    if bullets:
        shapes.append(
            '<p:sp><p:nvSpPr><p:cNvPr id="3" name="Content Placeholder 2"/>'
            '<p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr>'
            '<p:nvPr><p:ph idx="1"/></p:nvPr></p:nvSpPr>'
            '<p:spPr><a:xfrm><a:off x="838200" y="1825625"/>'
            '<a:ext cx="10515600" cy="4351333"/></a:xfrm></p:spPr>'
            f"{_bullet_body(bullets)}</p:sp>"
        )
    body = (
        f'<p:sld {_XMLNS_A} {_XMLNS_R} {_XMLNS_P}>'
        f'<p:cSld name="Слайд {index}"><p:spTree>{_GROUP_SHAPE}{"".join(shapes)}'
        "</p:spTree></p:cSld>"
        "<p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sld>"
    )
    return _declaration(body)


def _notes_slide_xml(notes: str) -> bytes:
    body = (
        f'<p:notes {_XMLNS_A} {_XMLNS_R} {_XMLNS_P}><p:cSld><p:spTree>'
        f"{_GROUP_SHAPE}"
        '<p:sp><p:nvSpPr><p:cNvPr id="2" name="Slide Image Placeholder 1"/>'
        '<p:cNvSpPr><a:spLocks noGrp="1" noRot="1" noChangeAspect="1"/></p:cNvSpPr>'
        '<p:nvPr><p:ph type="sldImg" idx="2"/></p:nvPr></p:nvSpPr>'
        '<p:spPr><a:xfrm><a:off x="1143000" y="685800"/>'
        '<a:ext cx="4572000" cy="3429000"/></a:xfrm></p:spPr></p:sp>'
        '<p:sp><p:nvSpPr><p:cNvPr id="3" name="Notes Placeholder 2"/>'
        '<p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr>'
        '<p:nvPr><p:ph type="body" idx="3"/></p:nvPr></p:nvSpPr>'
        f"<p:spPr/>{_notes_body(notes)}</p:sp></p:spTree></p:cSld>"
        "<p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:notes>"
    )
    return _declaration(body)


def _theme_xml(name: str) -> bytes:
    body = (
        f'<a:theme xmlns:a="{NS_A}" name="{_escaped(name)}"><a:themeElements>'
        '<a:clrScheme name="Prism">'
        '<a:dk1><a:sysClr val="windowText" lastClr="000000"/></a:dk1>'
        '<a:lt1><a:sysClr val="window" lastClr="FFFFFF"/></a:lt1>'
        '<a:dk2><a:srgbClr val="44546A"/></a:dk2>'
        '<a:lt2><a:srgbClr val="E7E6E6"/></a:lt2>'
        '<a:accent1><a:srgbClr val="4472C4"/></a:accent1>'
        '<a:accent2><a:srgbClr val="ED7D31"/></a:accent2>'
        '<a:accent3><a:srgbClr val="A5A5A5"/></a:accent3>'
        '<a:accent4><a:srgbClr val="FFC000"/></a:accent4>'
        '<a:accent5><a:srgbClr val="5B9BD5"/></a:accent5>'
        '<a:accent6><a:srgbClr val="70AD47"/></a:accent6>'
        '<a:hlink><a:srgbClr val="0563C1"/></a:hlink>'
        '<a:folHlink><a:srgbClr val="954F72"/></a:folHlink>'
        "</a:clrScheme>"
        '<a:fontScheme name="Prism">'
        '<a:majorFont><a:latin typeface="Calibri Light"/><a:ea typeface=""/>'
        '<a:cs typeface=""/></a:majorFont>'
        '<a:minorFont><a:latin typeface="Calibri"/><a:ea typeface=""/>'
        '<a:cs typeface=""/></a:minorFont>'
        "</a:fontScheme>"
        '<a:fmtScheme name="Prism">'
        "<a:fillStyleLst>"
        '<a:solidFill><a:schemeClr val="phClr"/></a:solidFill>'
        '<a:solidFill><a:schemeClr val="phClr"><a:tint val="50000"/></a:schemeClr></a:solidFill>'
        '<a:solidFill><a:schemeClr val="phClr"><a:shade val="50000"/></a:schemeClr></a:solidFill>'
        "</a:fillStyleLst>"
        "<a:lnStyleLst>"
        '<a:ln w="6350" cap="flat" cmpd="sng" algn="ctr"><a:solidFill>'
        '<a:schemeClr val="phClr"/></a:solidFill><a:prstDash val="solid"/></a:ln>'
        '<a:ln w="12700" cap="flat" cmpd="sng" algn="ctr"><a:solidFill>'
        '<a:schemeClr val="phClr"/></a:solidFill><a:prstDash val="solid"/></a:ln>'
        '<a:ln w="19050" cap="flat" cmpd="sng" algn="ctr"><a:solidFill>'
        '<a:schemeClr val="phClr"/></a:solidFill><a:prstDash val="solid"/></a:ln>'
        "</a:lnStyleLst>"
        "<a:effectStyleLst>"
        "<a:effectStyle><a:effectLst/></a:effectStyle>"
        "<a:effectStyle><a:effectLst/></a:effectStyle>"
        "<a:effectStyle><a:effectLst/></a:effectStyle>"
        "</a:effectStyleLst>"
        "<a:bgFillStyleLst>"
        '<a:solidFill><a:schemeClr val="phClr"/></a:solidFill>'
        '<a:solidFill><a:schemeClr val="phClr"><a:tint val="95000"/></a:schemeClr></a:solidFill>'
        '<a:solidFill><a:schemeClr val="phClr"><a:shade val="90000"/></a:schemeClr></a:solidFill>'
        "</a:bgFillStyleLst>"
        "</a:fmtScheme></a:themeElements>"
        "<a:objectDefaults/><a:extraClrSchemeLst/></a:theme>"
    )
    return _declaration(body)


def _slide_master_xml() -> bytes:
    body = (
        f'<p:sldMaster {_XMLNS_A} {_XMLNS_R} {_XMLNS_P}><p:cSld>'
        '<p:bg><p:bgRef idx="1001"><a:schemeClr val="bg1"/></p:bgRef></p:bg>'
        f"<p:spTree>{_GROUP_SHAPE}</p:spTree></p:cSld>"
        '<p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" '
        'accent2="accent2" accent3="accent3" accent4="accent4" accent5="accent5" '
        'accent6="accent6" hlink="hlink" folHlink="folHlink"/>'
        '<p:sldLayoutIdLst><p:sldLayoutId id="2147483649" r:id="rId1"/>'
        "</p:sldLayoutIdLst>"
        f"<p:txStyles><p:titleStyle>{_level_prs(0, 4000)}</p:titleStyle>"
        f"<p:bodyStyle>{_level_prs(457200, 2400)}</p:bodyStyle>"
        '<p:otherStyle><a:defPPr><a:defRPr lang="ru-RU"/></a:defPPr>'
        f"{_level_prs(457200, 1800)}</p:otherStyle></p:txStyles></p:sldMaster>"
    )
    return _declaration(body)


def _slide_layout_xml() -> bytes:
    body = (
        f'<p:sldLayout {_XMLNS_A} {_XMLNS_R} {_XMLNS_P} type="obj" preserve="1">'
        '<p:cSld name="Title and Content"><p:spTree>'
        f"{_GROUP_SHAPE}"
        '<p:sp><p:nvSpPr><p:cNvPr id="2" name="Title 1"/>'
        '<p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr>'
        '<p:nvPr><p:ph type="title"/></p:nvPr></p:nvSpPr>'
        '<p:spPr><a:xfrm><a:off x="838200" y="365125"/>'
        '<a:ext cx="10515600" cy="1325563"/></a:xfrm></p:spPr>'
        '<p:txBody><a:bodyPr/><a:lstStyle/><a:p><a:endParaRPr lang="ru-RU" sz="4000"/>'
        "</a:p></p:txBody></p:sp>"
        '<p:sp><p:nvSpPr><p:cNvPr id="3" name="Content Placeholder 2"/>'
        '<p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr>'
        '<p:nvPr><p:ph idx="1"/></p:nvPr></p:nvSpPr>'
        '<p:spPr><a:xfrm><a:off x="838200" y="1825625"/>'
        '<a:ext cx="10515600" cy="4351333"/></a:xfrm></p:spPr>'
        '<p:txBody><a:bodyPr/><a:lstStyle/><a:p><a:endParaRPr lang="ru-RU" sz="2400"/>'
        "</a:p></p:txBody></p:sp>"
        "</p:spTree></p:cSld>"
        "<p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sldLayout>"
    )
    return _declaration(body)


def _notes_master_xml() -> bytes:
    body = (
        f'<p:notesMaster {_XMLNS_A} {_XMLNS_R} {_XMLNS_P}><p:cSld>'
        '<p:bg><p:bgRef idx="1001"><a:schemeClr val="bg1"/></p:bgRef></p:bg>'
        f"<p:spTree>{_GROUP_SHAPE}"
        '<p:sp><p:nvSpPr><p:cNvPr id="2" name="Header Placeholder 1"/>'
        '<p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr>'
        '<p:nvPr><p:ph type="hdr" sz="quarter"/></p:nvPr></p:nvSpPr>'
        '<p:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="2971800" cy="457200"/>'
        '</a:xfrm></p:spPr><p:txBody><a:bodyPr/><a:lstStyle/>'
        '<a:p><a:endParaRPr lang="ru-RU" sz="1200"/></a:p></p:txBody></p:sp>'
        '<p:sp><p:nvSpPr><p:cNvPr id="3" name="Slide Image Placeholder 2"/>'
        '<p:cNvSpPr><a:spLocks noGrp="1" noRot="1" noChangeAspect="1"/></p:cNvSpPr>'
        '<p:nvPr><p:ph type="sldImg" idx="2"/></p:nvPr></p:nvSpPr>'
        '<p:spPr><a:xfrm><a:off x="1143000" y="685800"/>'
        '<a:ext cx="4572000" cy="3429000"/></a:xfrm><a:prstGeom prst="rect">'
        '<a:avLst/></a:prstGeom><a:noFill/><a:ln w="12700"><a:solidFill>'
        '<a:prstClr val="black"/></a:solidFill></a:ln></p:spPr>'
        '<p:txBody><a:bodyPr anchor="ctr"/><a:lstStyle/>'
        '<a:p><a:endParaRPr lang="ru-RU"/></a:p></p:txBody></p:sp>'
        '<p:sp><p:nvSpPr><p:cNvPr id="4" name="Notes Placeholder 3"/>'
        '<p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr>'
        '<p:nvPr><p:ph type="body" sz="quarter" idx="3"/></p:nvPr></p:nvSpPr>'
        '<p:spPr><a:xfrm><a:off x="685800" y="4343400"/>'
        '<a:ext cx="5486400" cy="4114800"/></a:xfrm></p:spPr>'
        '<p:txBody><a:bodyPr/><a:lstStyle/>'
        '<a:p><a:endParaRPr lang="ru-RU" sz="1200"/></a:p></p:txBody></p:sp>'
        "</p:spTree></p:cSld>"
        '<p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" '
        'accent2="accent2" accent3="accent3" accent4="accent4" accent5="accent5" '
        'accent6="accent6" hlink="hlink" folHlink="folHlink"/>'
        f"<p:notesStyle>{_level_prs(457200, 1200)}</p:notesStyle></p:notesMaster>"
    )
    return _declaration(body)


def _presentation_xml(
    *, notes: bool, slide_rel_ids: list[str]
) -> bytes:
    slides = "".join(
        f'<p:sldId id="{256 + index}" r:id="{rel_id}"/>'
        for index, rel_id in enumerate(slide_rel_ids)
    )
    notes_master = (
        '<p:notesMasterIdLst><p:notesMasterId r:id="rId6"/>'
        "</p:notesMasterIdLst>"
        if notes
        else ""
    )
    body = (
        f'<p:presentation {_XMLNS_A} {_XMLNS_R} {_XMLNS_P} saveSubsetFonts="1" '
        'autoCompressPictures="0">'
        '<p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rId1"/>'
        "</p:sldMasterIdLst>"
        f"{notes_master}<p:sldIdLst>{slides}</p:sldIdLst>"
        f'<p:sldSz cx="{SLIDE_WIDTH_EMU}" cy="{SLIDE_HEIGHT_EMU}"/>'
        f'<p:notesSz cx="{NOTES_WIDTH_EMU}" cy="{NOTES_HEIGHT_EMU}"/>'
        '<p:defaultTextStyle><a:defPPr><a:defRPr lang="ru-RU"/></a:defPPr>'
        f"{_level_prs(457200, 1800)}</p:defaultTextStyle></p:presentation>"
    )
    return _declaration(body)


def _relationship_type(kind: str) -> str:
    """Relationship type URI: package metadata uses the package namespace."""
    base = NS_REL if kind.startswith("metadata/") else NS_R
    return f"{base}/{kind}"


def _rels_xml(rows: Iterable[tuple[str, str, str]]) -> bytes:
    body = f'<Relationships xmlns="{NS_REL}">' + "".join(
        f'<Relationship Id="{rel_id}" Type="{_relationship_type(kind)}" '
        f'Target="{_escaped(target)}"/>'
        for rel_id, kind, target in rows
    ) + "</Relationships>"
    return _declaration(body)


def _content_types_xml(slide_count: int, notes_count: int) -> bytes:
    overrides = [
        ("/docProps/app.xml", "application/vnd.openxmlformats-officedocument.extended-properties+xml"),
        ("/docProps/core.xml", "application/vnd.openxmlformats-package.core-properties+xml"),
        ("/ppt/presentation.xml", "application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"),
        ("/ppt/presProps.xml", "application/vnd.openxmlformats-officedocument.presentationml.presProps+xml"),
        ("/ppt/viewProps.xml", "application/vnd.openxmlformats-officedocument.presentationml.viewProps+xml"),
        ("/ppt/tableStyles.xml", "application/vnd.openxmlformats-officedocument.presentationml.tableStyles+xml"),
        ("/ppt/slideMasters/slideMaster1.xml", "application/vnd.openxmlformats-officedocument.presentationml.slideMaster+xml"),
        ("/ppt/slideLayouts/slideLayout1.xml", "application/vnd.openxmlformats-officedocument.presentationml.slideLayout+xml"),
        ("/ppt/theme/theme1.xml", "application/vnd.openxmlformats-officedocument.theme+xml"),
        ("/ppt/theme/theme2.xml", "application/vnd.openxmlformats-officedocument.theme+xml"),
    ]
    overrides.extend(
        (
            f"/ppt/slides/slide{index}.xml",
            "application/vnd.openxmlformats-officedocument.presentationml.slide+xml",
        )
        for index in range(1, slide_count + 1)
    )
    if notes_count:
        overrides.append(
            (
                "/ppt/notesMasters/notesMaster1.xml",
                "application/vnd.openxmlformats-officedocument.presentationml.notesMaster+xml",
            )
        )
        overrides.extend(
            (
                f"/ppt/notesSlides/notesSlide{index}.xml",
                "application/vnd.openxmlformats-officedocument.presentationml.notesSlide+xml",
            )
            for index in range(1, notes_count + 1)
        )
    body = (
        f'<Types xmlns="{NS_CT}">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        + "".join(
            f'<Override PartName="{part}" ContentType="{content_type}"/>'
            for part, content_type in overrides
        )
        + "</Types>"
    )
    return _declaration(body)


def _document_properties(title: str, slide_count: int, notes_count: int) -> tuple[bytes, bytes]:
    now = _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    core = (
        f'<cp:coreProperties xmlns:cp="{NS_CP}" xmlns:dc="{NS_DC}" '
        f'xmlns:dcterms="{NS_DCTERMS}" xmlns:dcmitype="{NS_DCMITYPE}" '
        f'xmlns:xsi="{NS_XSI}">'
        f"<dc:title>{_escaped(title)}</dc:title>"
        "<dc:creator>Prism</dc:creator><cp:lastModifiedBy>Prism</cp:lastModifiedBy>"
        f'<dcterms:created xsi:type="dcterms:W3CDTF">{now}</dcterms:created>'
        f'<dcterms:modified xsi:type="dcterms:W3CDTF">{now}</dcterms:modified>'
        "</cp:coreProperties>"
    )
    app = (
        f'<Properties xmlns="{NS_EP}" xmlns:vt="{NS_VT}">'
        "<Application>Prism</Application><PresentationFormat>Widescreen</PresentationFormat>"
        f"<Slides>{slide_count}</Slides><Notes>{notes_count}</Notes>"
        "<Company></Company></Properties>"
    )
    return _declaration(core), _declaration(app)


_PRES_PROPS = (
    f'<p:presentationPr {_XMLNS_A} {_XMLNS_R} {_XMLNS_P}/>'
)
_VIEW_PROPS = (
    f'<p:viewPr {_XMLNS_A} {_XMLNS_R} {_XMLNS_P}><p:normalViewPr>'
    '<p:restoredLeft sz="15620"/><p:restoredTop sz="94660"/></p:normalViewPr>'
    '<p:slideViewPr><p:cSldViewPr><p:cViewPr varScale="1"><p:scale>'
    '<a:sx n="100" d="100"/><a:sy n="100" d="100"/></p:scale>'
    '<p:origin x="0" y="0"/></p:cViewPr><p:guideLst/></p:cSldViewPr>'
    '</p:slideViewPr><p:gridSpacing cx="72008" cy="72008"/></p:viewPr>'
)
_TABLE_STYLES = (
    f'<a:tblStyleLst xmlns:a="{NS_A}" def="{{5C22544A-7EE6-4342-B048-85BDC9FD1C3A}}"/>'
)


# ── writer: validation and package assembly ─────────────────────────────────


def _normalize_slides(slides: Any) -> list[dict[str, Any]]:
    if not isinstance(slides, list) or not slides:
        raise _error("pptx_slides_required")
    if len(slides) > WRITE_MAX_SLIDES:
        raise _error(
            "pptx_too_many_slides", count=len(slides), limit=WRITE_MAX_SLIDES
        )
    normalized: list[dict[str, Any]] = []
    for index, item in enumerate(slides, start=1):
        if not isinstance(item, dict):
            raise _error(
                "pptx_slide_invalid", index=index, detail="ожидался объект"
            )
        title = item.get("title", "")
        if title is None:
            title = ""
        if not isinstance(title, str):
            raise _error(
                "pptx_slide_invalid", index=index, detail="title должен быть строкой"
            )
        title = title.strip()
        if len(title) > MAX_TITLE_CHARS:
            raise _error(
                "pptx_slide_invalid",
                index=index,
                detail=f"title длиннее {MAX_TITLE_CHARS} символов",
            )

        bullets = item.get("bullets", [])
        if bullets is None:
            bullets = []
        if not isinstance(bullets, list):
            raise _error(
                "pptx_slide_invalid",
                index=index,
                detail="bullets должен быть массивом строк",
            )
        if len(bullets) > MAX_BULLETS_PER_SLIDE:
            raise _error(
                "pptx_slide_invalid",
                index=index,
                detail=f"пунктов больше {MAX_BULLETS_PER_SLIDE}",
            )
        clean_bullets: list[str] = []
        for bullet_index, bullet in enumerate(bullets, start=1):
            if not isinstance(bullet, str):
                raise _error(
                    "pptx_slide_invalid",
                    index=index,
                    detail=f"пункт №{bullet_index} должен быть строкой",
                )
            if len(bullet) > MAX_BULLET_CHARS:
                raise _error(
                    "pptx_slide_invalid",
                    index=index,
                    detail=f"пункт №{bullet_index} длиннее {MAX_BULLET_CHARS} символов",
                )
            clean_bullets.append(bullet)

        notes = item.get("notes", "")
        if notes is None:
            notes = ""
        if not isinstance(notes, str):
            raise _error(
                "pptx_slide_invalid", index=index, detail="notes должен быть строкой"
            )
        notes = notes.strip()
        if len(notes) > MAX_NOTES_CHARS:
            raise _error(
                "pptx_slide_invalid",
                index=index,
                detail=f"notes длиннее {MAX_NOTES_CHARS} символов",
            )
        normalized.append({"title": title, "bullets": clean_bullets, "notes": notes})
    return normalized


def _plural(count: int, one: str, few: str, many: str) -> str:
    """Russian plural form for a count (1 слайд, 2 слайда, 5 слайдов)."""
    number = abs(int(count))
    if number % 10 == 1 and number % 100 != 11:
        return one
    if 2 <= number % 10 <= 4 and not 12 <= number % 100 <= 14:
        return few
    return many


def _build_parts(slides: list[dict[str, Any]]) -> dict[str, bytes]:
    """Assemble every package part; return name -> bytes."""
    notes_count = sum(1 for slide in slides if slide["notes"])
    slide_count = len(slides)

    parts: dict[str, bytes] = {}
    parts["[Content_Types].xml"] = _content_types_xml(slide_count, notes_count)
    parts["_rels/.rels"] = _rels_xml(
        [
            ("rId1", "officeDocument", "ppt/presentation.xml"),
            ("rId2", "metadata/core-properties", "docProps/core.xml"),
            ("rId3", "extended-properties", "docProps/app.xml"),
        ]
    )

    first_title = next((slide["title"] for slide in slides if slide["title"]), "")
    core, app = _document_properties(first_title, slide_count, notes_count)
    parts["docProps/core.xml"] = core
    parts["docProps/app.xml"] = app

    slide_rel_ids: list[str] = []
    presentation_rels: list[tuple[str, str, str]] = [
        ("rId1", "slideMaster", "slideMasters/slideMaster1.xml"),
        ("rId2", "theme", "theme/theme1.xml"),
        ("rId3", "presProps", "presProps.xml"),
        ("rId4", "viewProps", "viewProps.xml"),
        ("rId5", "tableStyles", "tableStyles.xml"),
    ]
    next_rel = 7 if notes_count else 6
    if notes_count:
        presentation_rels.append(
            ("rId6", "notesMaster", "notesMasters/notesMaster1.xml")
        )

    notes_index = 0
    for slide_index, slide in enumerate(slides, start=1):
        rel_id = f"rId{next_rel}"
        next_rel += 1
        slide_rel_ids.append(rel_id)
        presentation_rels.append(
            (rel_id, "slide", f"slides/slide{slide_index}.xml")
        )
        parts[f"ppt/slides/slide{slide_index}.xml"] = _slide_xml(
            slide["title"], slide["bullets"], slide_index
        )
        slide_rels: list[tuple[str, str, str]] = [
            ("rId1", "slideLayout", "../slideLayouts/slideLayout1.xml")
        ]
        if slide["notes"]:
            notes_index += 1
            slide_rels.append(
                ("rId2", "notesSlide", f"../notesSlides/notesSlide{notes_index}.xml")
            )
            parts[f"ppt/notesSlides/notesSlide{notes_index}.xml"] = _notes_slide_xml(
                slide["notes"]
            )
            parts[f"ppt/notesSlides/_rels/notesSlide{notes_index}.xml.rels"] = _rels_xml(
                [
                    ("rId1", "notesMaster", "../notesMasters/notesMaster1.xml"),
                    ("rId2", "slide", f"../slides/slide{slide_index}.xml"),
                ]
            )
        parts[f"ppt/slides/_rels/slide{slide_index}.xml.rels"] = _rels_xml(slide_rels)

    parts["ppt/presentation.xml"] = _presentation_xml(
        notes=bool(notes_count), slide_rel_ids=slide_rel_ids
    )
    parts["ppt/_rels/presentation.xml.rels"] = _rels_xml(presentation_rels)
    parts["ppt/presProps.xml"] = _declaration(_PRES_PROPS)
    parts["ppt/viewProps.xml"] = _declaration(_VIEW_PROPS)
    parts["ppt/tableStyles.xml"] = _declaration(_TABLE_STYLES)
    parts[_THEME_PART] = _theme_xml("Prism")
    parts["ppt/theme/theme2.xml"] = _theme_xml("Prism Notes")
    parts[_SLIDE_MASTER_PART] = _slide_master_xml()
    parts["ppt/slideMasters/_rels/slideMaster1.xml.rels"] = _rels_xml(
        [
            ("rId1", "slideLayout", "../slideLayouts/slideLayout1.xml"),
            ("rId2", "theme", "../theme/theme1.xml"),
        ]
    )
    parts[_SLIDE_LAYOUT_PART] = _slide_layout_xml()
    parts["ppt/slideLayouts/_rels/slideLayout1.xml.rels"] = _rels_xml(
        [("rId1", "slideMaster", "../slideMasters/slideMaster1.xml")]
    )
    if notes_count:
        parts[_NOTES_MASTER_PART] = _notes_master_xml()
        parts["ppt/notesMasters/_rels/notesMaster1.xml.rels"] = _rels_xml(
            [("rId1", "theme", "../theme/theme2.xml")]
        )
    return parts


def _verify_package(
    path: Path, *, expected_slides: int, expected_notes: int
) -> int:
    """Check zip integrity and XML well-formedness of every part.

    Returns the number of package parts.  Raises ``pptx_verify_failed`` with a
    concrete part name instead of handing back a file PowerPoint may reject.
    """
    required = {
        "[Content_Types].xml",
        "_rels/.rels",
        "ppt/presentation.xml",
        "ppt/_rels/presentation.xml.rels",
        _SLIDE_MASTER_PART,
        _SLIDE_LAYOUT_PART,
        _THEME_PART,
        *{f"ppt/slides/slide{i}.xml" for i in range(1, expected_slides + 1)},
    }
    if expected_notes:
        required.add(_NOTES_MASTER_PART)
        required.update(
            f"ppt/notesSlides/notesSlide{i}.xml" for i in range(1, expected_notes + 1)
        )
    try:
        with zipfile.ZipFile(path) as zf:
            bad = zf.testzip()
            if bad:
                raise _error("pptx_verify_failed", detail=f"повреждена часть «{bad}»")
            names = set(zf.namelist())
            missing = sorted(required - names)
            if missing:
                raise _error(
                    "pptx_verify_failed",
                    detail="в архиве нет частей: " + ", ".join(missing[:5]),
                )
            for name in sorted(names):
                if not name.endswith((".xml", ".rels")):
                    continue
                info = zf.getinfo(name)
                if info.file_size > MAX_PART_BYTES:
                    raise _error(
                        "pptx_verify_failed",
                        detail=f"часть «{name}» больше {MAX_PART_BYTES} байт",
                    )
                try:
                    ET.fromstring(zf.read(name))
                except ET.ParseError as exc:
                    raise _error(
                        "pptx_verify_failed",
                        detail=f"XML части «{name}» не разбирается: {exc}",
                    ) from exc
            return len(names)
    except zipfile.BadZipFile as exc:
        raise _error("pptx_verify_failed", detail=f"архив не читается: {exc}") from exc
    except (OSError, RuntimeError) as exc:
        raise _error("pptx_verify_failed", detail=str(exc)) from exc


def _write_package(
    target: Path, slides: list[dict[str, Any]]
) -> tuple[int, int]:
    """Write parts atomically, verify, and replace the target.

    Returns ``(size_bytes, part_count)``.
    """
    parts = _build_parts(slides)
    notes_count = sum(1 for slide in slides if slide["notes"])
    handle = None
    try:
        handle = tempfile.NamedTemporaryFile(
            prefix=".prism-pptx-", suffix=".tmp", dir=target.parent, delete=False
        )
        temp_path = Path(handle.name)
        handle.close()
        with zipfile.ZipFile(temp_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for name, data in parts.items():
                zf.writestr(name, data)
        part_count = _verify_package(
            temp_path, expected_slides=len(slides), expected_notes=notes_count
        )
        os.replace(temp_path, target)
    except DocumentToolError:
        if handle is not None:
            try:
                Path(handle.name).unlink(missing_ok=True)
            except OSError:
                pass
        raise
    except (OSError, zipfile.BadZipFile, ValueError, RuntimeError) as exc:
        if handle is not None:
            try:
                Path(handle.name).unlink(missing_ok=True)
            except OSError:
                pass
        raise _error("pptx_write_failed", detail=str(exc)) from exc
    try:
        size_bytes = target.stat().st_size
    except OSError as exc:
        raise _error("pptx_write_failed", detail=str(exc)) from exc
    return size_bytes, part_count


@common.document_tool
def pptx_write_tool(
    output_path: str,
    slides: list[dict[str, Any]] | None,
    *,
    overwrite: bool = True,
    task_id: str = "default",
) -> str:
    """Create a PPTX presentation from slides after one-time confirmation."""
    normalized = _normalize_slides(slides)
    target = common.resolve_output(output_path, task_id)
    if target.suffix.lower() != ".pptx":
        raise _error("pptx_extension_invalid", path=str(target))
    if target.exists() and not overwrite:
        raise _error("output_exists", path=str(target))

    preview = [
        f"{index}. {slide['title'] or 'Без заголовка'} — "
        f"{len(slide['bullets'])} {_plural(len(slide['bullets']), 'пункт', 'пункта', 'пунктов')}"
        + (", заметки" if slide["notes"] else "")
        for index, slide in enumerate(normalized, start=1)
    ]
    common.request_write_approval(
        "pptx_write",
        [target],
        task_id=task_id,
        preview=(
            f"Создать презентацию PPTX: {len(normalized)} "
            f"{_plural(len(normalized), 'слайд', 'слайда', 'слайдов')}, 16:9:\n"
            + common.preview_lines(preview)
        ),
    )

    size_bytes, part_count = _write_package(target, normalized)
    return common.ok_json(
        path=str(target),
        slide_count=len(normalized),
        notes_count=sum(1 for slide in normalized if slide["notes"]),
        size_bytes=size_bytes,
        verified=True,
        parts=part_count,
    )


# ── registry ─────────────────────────────────────────────────────────────────


def _handle_read(args: dict[str, Any], **kwargs: Any) -> str:
    return pptx_read_tool(
        args.get("path", ""),
        max_slides=args.get("max_slides", READ_DEFAULT_SLIDES),
        max_chars=args.get("max_chars", READ_DEFAULT_CHARS),
        task_id=kwargs.get("task_id") or "default",
    )


def _handle_write(args: dict[str, Any], **kwargs: Any) -> str:
    return pptx_write_tool(
        args.get("output_path", ""),
        args.get("slides"),
        overwrite=bool(args.get("overwrite", True)),
        task_id=kwargs.get("task_id") or "default",
    )


_PPTX_READ_SCHEMA = {
    "name": "pptx_read",
    "description": (
        "Read a PowerPoint PPTX presentation inside the Prism workspace: the ordered slide "
        "list with each slide's title, body text and bullet paragraphs, speaker notes, and the "
        "slide size in EMU, inches and centimetres. The reader uses the standard library only "
        "(no PowerPoint or python-pptx required); max_slides and max_chars bound huge decks and "
        "set the truncated flag. Legacy .ppt files are rejected with pptx_format_unsupported."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "PPTX path inside the Prism workspace (absolute or workspace-relative).",
            },
            "max_slides": {
                "type": "integer",
                "minimum": 1,
                "maximum": READ_MAX_SLIDES,
                "default": READ_DEFAULT_SLIDES,
                "description": "Maximum slides to return.",
            },
            "max_chars": {
                "type": "integer",
                "minimum": 1000,
                "maximum": READ_MAX_CHARS,
                "default": READ_DEFAULT_CHARS,
                "description": "Shared character budget for titles, text and notes.",
            },
        },
        "required": ["path"],
        "additionalProperties": False,
    },
}

_PPTX_WRITE_SCHEMA = {
    "name": "pptx_write",
    "description": (
        "Create a PowerPoint PPTX presentation from a non-empty slides array after one-time "
        "Prism approval. Each slide has an optional title, bullets (array of strings) and "
        "speaker remarks. The writer emits minimal OOXML (presentation, slide master, layout, "
        "themes, remark master and remark slides) with the standard library only, saves to an "
        "absolute .pptx path atomically, and verifies the result: the zip must pass an "
        "integrity check and every XML part must parse before the file is reported as created."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "output_path": {
                "type": "string",
                "description": "Target .pptx path (absolute or workspace-relative); the result is absolute.",
            },
            "slides": {
                "type": "array",
                "minItems": 1,
                "maxItems": WRITE_MAX_SLIDES,
                "items": {
                    "type": "object",
                    "properties": {
                        "title": {"type": "string", "maxLength": MAX_TITLE_CHARS},
                        "bullets": {
                            "type": "array",
                            "maxItems": MAX_BULLETS_PER_SLIDE,
                            "items": {"type": "string", "maxLength": MAX_BULLET_CHARS},
                        },
                        "notes": {"type": "string", "maxLength": MAX_NOTES_CHARS},
                    },
                    "additionalProperties": False,
                },
                "description": "Slides in presentation order; at least one slide is required.",
            },
            "overwrite": {"type": "boolean", "default": True},
        },
        "required": ["output_path", "slides"],
        "additionalProperties": False,
    },
}

registry.register(
    name="pptx_read",
    toolset="documents_read",
    schema=_PPTX_READ_SCHEMA,
    handler=_handle_read,
    description="Read PPTX slide titles, body text, speaker notes and slide dimensions.",
    emoji="📽️",
)

registry.register(
    name="pptx_write",
    toolset="documents_write",
    schema=_PPTX_WRITE_SCHEMA,
    handler=_handle_write,
    description="Create a PPTX presentation from slides with titles, bullets and notes.",
    emoji="📽️",
)

__all__ = [
    "pptx_read_tool",
    "pptx_write_tool",
    "_PPTX_READ_SCHEMA",
    "_PPTX_WRITE_SCHEMA",
]
