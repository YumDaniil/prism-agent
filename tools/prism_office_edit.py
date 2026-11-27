"""Office review and slide editing on the Python standard library.

Two tools live here, both built on ``zipfile`` plus
``xml.etree.ElementTree`` — no ``python-docx``, no ``python-pptx`` and no
PowerPoint installation:

``docx_review``
    Reads a DOCX package and reports every comment (author, initials, date,
    text, resolved state, reply target and the exact anchored fragment) and
    every tracked change (insertion, deletion, move) with its author, date,
    paragraph number and text.  The file is opened read-only: nothing is
    written, not even a temporary copy, and the SHA-256 of the file is
    returned so callers can prove it did not change.

``pptx_edit``
    Appends one slide (title, bullets, speaker notes) to an existing PPTX.
    The package is unpacked, ``slideN.xml`` and its relationship part are
    added, ``presentation.xml``, its ``.rels`` and ``[Content_Types].xml``
    are amended in place, and every part that does not need amending
    (existing slides, layouts, masters, media) is copied byte-for-byte.
    A notes master is created only when the deck has none and the new slide
    carries notes.  The result is written to a temporary file in the target
    folder, verified (zip integrity, every part parses, every slide
    relationship resolves) and read back through the PPTX reader before
    ``os.replace`` swaps it in; a failure leaves the original untouched.

Both tools request one-time Prism approval before a write (``pptx_edit``)
and report stable machine codes with Russian text on every error.
"""

from __future__ import annotations

import os
import posixpath
import re
import stat
import tempfile
import zipfile
import zlib
from pathlib import Path
from typing import Any, Iterable
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape

from tools import prism_documents_common as common
from tools import prism_pptx_tool as pptx
from tools.prism_documents_common import DocumentToolError
from tools.registry import registry

# ── namespaces ───────────────────────────────────────────────────────────────

NS_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
NS_W14 = "http://schemas.microsoft.com/office/word/2010/wordml"
NS_W15 = "http://schemas.microsoft.com/office/word/2012/wordml"
NS_CT = "http://schemas.openxmlformats.org/package/2006/content-types"

_NS_P = {"a": pptx.NS_A, "p": pptx.NS_P, "r": pptx.NS_R}

# ── limits ───────────────────────────────────────────────────────────────────

MAX_PART_BYTES = 64 * 1024 * 1024
MAX_PACKAGE_BYTES = 256 * 1024 * 1024
REVIEW_DEFAULT_CHARS = 200_000
REVIEW_MAX_CHARS = 2_000_000
MAX_COMMENTS = 2_000
MAX_CHANGES = 5_000
MAX_COMMENT_TEXT = 20_000
MAX_ANCHOR_TEXT = 4_000
MAX_CHANGE_TEXT = 20_000
EDIT_MAX_SLIDES = 1_000

_SLIDE_CT = "application/vnd.openxmlformats-officedocument.presentationml.slide+xml"
_NOTES_SLIDE_CT = (
    "application/vnd.openxmlformats-officedocument.presentationml.notesSlide+xml"
)
_NOTES_MASTER_CT = (
    "application/vnd.openxmlformats-officedocument.presentationml.notesMaster+xml"
)

_SLIDE_PART_RE = re.compile(r"ppt/slides/slide(\d+)\.xml\Z")
_NOTES_PART_RE = re.compile(r"ppt/notesSlides/notesSlide(\d+)\.xml\Z")
_LAYOUT_PART_RE = re.compile(r"ppt/slideLayouts/slideLayout(\d+)\.xml\Z")
_THEME_PART_RE = re.compile(r"ppt/theme/theme(\d+)\.xml\Z")
_NOTES_MASTER_PART_RE = re.compile(r"ppt/notesMasters/notesMaster(\d+)\.xml\Z")
_SLD_ID_RE = re.compile(r"<p:sldId\b[^>]*?(?:/>|>.*?</p:sldId>)", re.S)

_CHANGE_TAGS = {
    "ins": "insertion",
    "del": "deletion",
    "moveTo": "move_to",
    "moveFrom": "move_from",
}

# ── Russian messages ─────────────────────────────────────────────────────────

_MESSAGES: dict[str, str] = {
    # DOCX review
    "docx_review_failed": "Не удалось прочитать DOCX: {detail}",
    "docx_zip_invalid": "Файл не является ZIP-архивом DOCX: {detail}",
    "docx_not_a_document": "В файле нет документа Word (word/document.xml)",
    "docx_xml_invalid": "Повреждён XML в части «{part}»: {detail}",
    "docx_part_too_large": "Часть «{part}» слишком велика для чтения: {size} байт (предел {limit})",
    "docx_part_missing": "В архиве нет обязательной части «{part}»",
    "docx_format_unsupported": "Старый формат .doc не поддерживается; сохраните файл как .docx",
    "docx_extension_invalid": "Проверить можно только файл с расширением .docx: {path}",
    # PPTX edit — package-level errors shared with the reader
    "pptx_zip_invalid": "Файл не является ZIP-архивом PowerPoint: {detail}",
    "pptx_not_a_presentation": "В файле нет презентации PowerPoint (ppt/presentation.xml)",
    "pptx_xml_invalid": "Повреждён XML в части «{part}»: {detail}",
    "pptx_part_too_large": "Часть «{part}» слишком велика для чтения: {size} байт (предел {limit})",
    "pptx_part_missing": "В архиве нет обязательной части «{part}»",
    "pptx_format_unsupported": "Старый формат .ppt не поддерживается; сохраните файл как .pptx",
    "pptx_extension_invalid": "Презентацию можно изменить только с расширением .pptx: {path}",
    "pptx_slide_invalid": "Слайд недопустим: {detail}",
    # PPTX edit — command errors
    "pptx_edit_failed": "Не удалось изменить PPTX: {detail}",
    "pptx_edit_too_large": "Презентация слишком велика для правки: {size} байт (предел {limit})",
    "pptx_edit_part_invalid": "Часть «{part}» имеет неожиданный формат: {detail}",
    "pptx_edit_layout_missing": "В презентации не найден макет слайда; добавить слайд нельзя",
    "pptx_edit_theme_missing": "Не удалось подготовить мастер заметок: в презентации нет темы оформления",
    "pptx_edit_slide_empty": "Новый слайд пуст: укажите title, bullets или notes",
    "pptx_edit_position_invalid": "Недопустимая позиция слайда: {position} (допустимо от 1 до {limit})",
    "pptx_edit_too_many_slides": "Слишком много слайдов: {count} (предел {limit})",
    "pptx_edit_verify_failed": "PPTX не изменён: проверка архива, связей и чтения не пройдена ({detail})",
}

_ILLEGAL_XML = re.compile(
    "[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]"
)


def _error_text(code: str, **params: Any) -> str:
    template = _MESSAGES.get(code, "Не удалось выполнить операцию с файлом Office")
    try:
        return template.format(**params)
    except (KeyError, IndexError, ValueError):
        return template


def _error(code: str, **params: Any) -> DocumentToolError:
    """Office tool error with a stable machine code and Russian text."""
    return DocumentToolError(code, _error_text(code, **params), **params)


def _bounded_int(value: Any, default: int, minimum: int, maximum: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(minimum, min(maximum, number))


def _clean_text(value: Any) -> str:
    return _ILLEGAL_XML.sub("", str(value))


def _local(tag: Any) -> str:
    return str(tag).rsplit("}", 1)[-1]


def _attr(node: ET.Element, namespace: str, name: str) -> str:
    return node.get(f"{{{namespace}}}{name}") or ""


def _w(name: str) -> str:
    return f"{{{NS_W}}}{name}"


# ── package helpers (shared by both tools) ───────────────────────────────────


def _rels_part(part: str) -> str:
    if not part:
        return "_rels/.rels"
    directory, name = posixpath.split(part)
    return posixpath.join(directory, "_rels", f"{name}.rels")


def _resolve_target(part: str, target: str) -> str:
    if target.startswith("/"):
        return posixpath.normpath(target.lstrip("/"))
    return posixpath.normpath(posixpath.join(posixpath.dirname(part), target))


def _open_zip(path: Path, *, zip_code: str) -> zipfile.ZipFile:
    try:
        return zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as exc:
        raise _error(zip_code, detail=str(exc)) from exc


def _member(
    zf: zipfile.ZipFile,
    name: str,
    *,
    missing_code: str,
    failed_code: str,
    too_large_code: str,
) -> bytes:
    try:
        info = zf.getinfo(name)
    except KeyError:
        raise _error(missing_code, part=name) from None
    if info.file_size > MAX_PART_BYTES:
        raise _error(
            too_large_code, part=name, size=info.file_size, limit=MAX_PART_BYTES
        )
    try:
        return zf.read(name)
    except (zipfile.BadZipFile, OSError, RuntimeError, zlib.error) as exc:
        raise _error(failed_code, detail=str(exc)) from exc


def _parse_xml(data: bytes, part: str, *, code: str) -> ET.Element:
    # OOXML parts never carry a DTD; rejecting one blocks entity-expansion
    # payloads before ElementTree hands them to expat.
    if b"<!DOCTYPE" in data or b"<!ENTITY" in data:
        raise _error(code, part=part, detail="DTD и сущности в OOXML не поддерживаются")
    try:
        return ET.fromstring(data)
    except ET.ParseError as exc:
        raise _error(code, part=part, detail=str(exc)) from exc


def _parse_relationships(data: bytes, owner: str, *, code: str) -> dict[str, tuple[str, str, bool]]:
    """id -> (relationship kind, resolved part, is_external) for one part."""
    rels_name = _rels_part(owner)
    root = _parse_xml(data, rels_name, code=code)
    result: dict[str, tuple[str, str, bool]] = {}
    for node in root:
        if not _local(node.tag).endswith("Relationship"):
            continue
        rel_id = node.get("Id") or ""
        rel_type = node.get("Type") or ""
        target = node.get("Target") or ""
        external = (node.get("TargetMode") or "").lower() == "external"
        if not rel_id or not target:
            continue
        kind = rel_type.rsplit("/", 1)[-1] if rel_type else ""
        resolved = "" if external else _resolve_target(owner, target)
        result[rel_id] = (kind, resolved, external)
    return result


def _relationships(
    zf: zipfile.ZipFile, part: str, *, prefix: str
) -> dict[str, tuple[str, str, bool]]:
    rels_name = _rels_part(part)
    if rels_name not in zf.namelist():
        return {}
    data = _member(
        zf,
        rels_name,
        missing_code=f"{prefix}_part_missing",
        failed_code="docx_review_failed" if prefix == "docx" else "pptx_edit_failed",
        too_large_code=f"{prefix}_part_too_large",
    )
    return _parse_relationships(data, part, code=f"{prefix}_xml_invalid")


def _relationship_target(
    relationships: dict[str, tuple[str, str, bool]], kind: str
) -> str:
    for rel_id in sorted(relationships, key=_rel_sort_key):
        rel_type, target, external = relationships[rel_id]
        if rel_type == kind and not external and target:
            return target
    return ""


def _rel_sort_key(rel_id: str) -> tuple[int, str]:
    suffix = rel_id[3:] if rel_id.startswith("rId") else ""
    return (int(suffix) if suffix.isdigit() else 10**9, rel_id)


# ═══════════════════════════════════════════════════════════════════════════
# DOCX review: comments and tracked changes
# ═══════════════════════════════════════════════════════════════════════════


class _Budget:
    """Shared character budget; clips in output order and records truncation."""

    def __init__(self, limit: int) -> None:
        self.remaining = max(0, int(limit))
        self.truncated = False

    def clip(self, text: str) -> str:
        if len(text) <= self.remaining:
            self.remaining -= len(text)
            return text
        clipped = text[: self.remaining]
        self.remaining = 0
        self.truncated = True
        return clipped

    def clip_item(self, text: str, limit: int) -> str:
        if len(text) > limit:
            self.truncated = True
        return self.clip(text[:limit])


def _document_part(zf: zipfile.ZipFile) -> str:
    root_rels = _relationships(zf, "", prefix="docx")
    main = _relationship_target(root_rels, "officeDocument")
    names = set(zf.namelist())
    if main and main in names:
        return main
    if "word/document.xml" in names:
        return "word/document.xml"
    raise _error("docx_not_a_document")


def _all_text(node: ET.Element) -> str:
    """Text of a WordprocessingML subtree, including deleted runs."""
    pieces: list[str] = []
    for child in node.iter():
        tag = _local(child.tag)
        if tag in ("t", "delText"):
            pieces.append(child.text or "")
        elif tag == "tab":
            pieces.append("\t")
        elif tag in ("br", "cr"):
            pieces.append("\n")
        elif tag == "noBreakHyphen":
            pieces.append("-")
    return "".join(pieces)


def _change_text(node: ET.Element, deleted: bool) -> str:
    if deleted:
        return _all_text(node)
    pieces: list[str] = []
    for child in node.iter():
        tag = _local(child.tag)
        if tag == "t":
            pieces.append(child.text or "")
        elif tag == "tab":
            pieces.append("\t")
        elif tag in ("br", "cr"):
            pieces.append("\n")
    return "".join(pieces)


def _scan_document(
    root: ET.Element, *, max_changes: int
) -> tuple[str, dict[str, dict[str, Any]], list[dict[str, Any]], bool]:
    """Walk the document once building text offsets, comment ranges and changes."""
    buffers: list[str] = []
    position = 0
    paragraph = -1
    seen_paragraph = False
    ranges: dict[str, dict[str, Any]] = {}
    changes: list[dict[str, Any]] = []
    truncated = False

    def append(value: str) -> None:
        nonlocal position
        buffers.append(value)
        position += len(value)

    def walk(node: ET.Element, parent_tag: str = "") -> None:
        nonlocal paragraph, seen_paragraph, truncated
        tag = _local(node.tag)

        if tag == "p":
            if seen_paragraph:
                append("\n")
            seen_paragraph = True
            paragraph += 1

        if tag == "commentRangeStart":
            comment_id = _attr(node, NS_W, "id")
            entry = ranges.setdefault(comment_id, {})
            entry["start"] = position
            entry["paragraph"] = paragraph
            return
        if tag == "commentRangeEnd":
            comment_id = _attr(node, NS_W, "id")
            ranges.setdefault(comment_id, {})["end"] = position
            return
        if tag == "commentReference":
            comment_id = _attr(node, NS_W, "id")
            ranges.setdefault(comment_id, {}).setdefault("paragraph", paragraph)
            return

        if tag in _CHANGE_TAGS:
            if len(changes) >= max_changes:
                truncated = True
            else:
                changes.append(
                    {
                        "id": _attr(node, NS_W, "id"),
                        "type": _CHANGE_TAGS[tag],
                        "author": _attr(node, NS_W, "author"),
                        "date": _attr(node, NS_W, "date"),
                        "text": _change_text(node, tag in ("del", "moveFrom")),
                        "paragraph": paragraph,
                        "paragraph_mark": parent_tag == "rPr",
                    }
                )

        if tag in ("t", "delText"):
            append(node.text or "")
            return
        if tag == "tab":
            append("\t")
            return
        if tag in ("br", "cr"):
            append("\n")
            return

        for child in node:
            walk(child, tag)

    walk(root)
    return "".join(buffers), ranges, changes, truncated


def _comment_paragraph_id(comment: ET.Element) -> str:
    """Last w14:paraId inside a comment anchors its commentsExtended record."""
    result = ""
    for paragraph in comment.iter(_w("p")):
        value = paragraph.get(f"{{{NS_W14}}}paraId") or ""
        if value:
            result = value
    return result


def _comments_extended(zf: zipfile.ZipFile, part: str) -> dict[str, dict[str, Any]]:
    if not part or part not in zf.namelist():
        return {}
    root = _parse_xml(
        _member(
            zf,
            part,
            missing_code="docx_part_missing",
            failed_code="docx_review_failed",
            too_large_code="docx_part_too_large",
        ),
        part,
        code="docx_xml_invalid",
    )
    result: dict[str, dict[str, Any]] = {}
    for node in root:
        if _local(node.tag) != "commentEx":
            continue
        para_id = _attr(node, NS_W15, "paraId")
        if not para_id:
            continue
        result[para_id] = {
            "done": _attr(node, NS_W15, "done").lower() in ("1", "true"),
            "parent": _attr(node, NS_W15, "paraIdParent"),
        }
    return result


def _read_comments(
    zf: zipfile.ZipFile,
    part: str,
    ranges: dict[str, dict[str, Any]],
    body_text: str,
    extended: dict[str, dict[str, Any]],
    budget: _Budget,
) -> tuple[list[dict[str, Any]], int]:
    if not part or part not in zf.namelist():
        return [], 0
    root = _parse_xml(
        _member(
            zf,
            part,
            missing_code="docx_part_missing",
            failed_code="docx_review_failed",
            too_large_code="docx_part_too_large",
        ),
        part,
        code="docx_xml_invalid",
    )

    raw: list[dict[str, Any]] = []
    for node in root:
        if _local(node.tag) != "comment":
            continue
        paragraphs = [
            _all_text(paragraph) for paragraph in node.iter(_w("p"))
        ]
        text = "\n".join(piece for piece in paragraphs if piece).strip()
        if not text:
            text = _all_text(node).strip()
        raw.append(
            {
                "id": _attr(node, NS_W, "id"),
                "author": _attr(node, NS_W, "author"),
                "initials": _attr(node, NS_W, "initials"),
                "date": _attr(node, NS_W, "date"),
                "text": text,
                "para_id": _comment_paragraph_id(node),
            }
        )

    total = len(raw)
    by_para = {item["para_id"]: item["id"] for item in raw if item["para_id"]}
    comments: list[dict[str, Any]] = []
    for item in raw[:MAX_COMMENTS]:
        comment_id = item["id"]
        anchor = ranges.get(comment_id, {})
        start = anchor.get("start")
        end = anchor.get("end")
        found = isinstance(start, int) and isinstance(end, int) and end >= start
        fragment = body_text[start:end] if found else ""
        if len(fragment) > MAX_ANCHOR_TEXT:
            fragment = fragment[:MAX_ANCHOR_TEXT]
        ext = extended.get(item["para_id"], {})
        paragraph = anchor.get("paragraph", -1)
        comments.append(
            {
                "id": comment_id,
                "author": item["author"],
                "initials": item["initials"],
                "date": item["date"],
                "text": budget.clip_item(item["text"], MAX_COMMENT_TEXT),
                "resolved": bool(ext.get("done")),
                "reply_to": by_para.get(ext.get("parent", "")),
                "anchor": {
                    "text": budget.clip(fragment),
                    "paragraph": paragraph + 1 if isinstance(paragraph, int) and paragraph >= 0 else None,
                    "found": found,
                },
            }
        )
    if total > MAX_COMMENTS:
        budget.truncated = True
    return comments, total


def _author_rows(
    comments: Iterable[dict[str, Any]], changes: Iterable[dict[str, Any]]
) -> list[dict[str, Any]]:
    authors: dict[str, dict[str, Any]] = {}

    def row(name: str) -> dict[str, Any]:
        return authors.setdefault(
            name, {"name": name, "initials": "", "comments": 0, "changes": 0}
        )

    for comment in comments:
        item = row(comment["author"])
        item["comments"] += 1
        if comment["initials"] and not item["initials"]:
            item["initials"] = comment["initials"]
    for change in changes:
        row(change["author"])["changes"] += 1
    ordered = sorted(authors.values(), key=lambda item: (not item["name"], item["name"].casefold()))
    return ordered


def _review_document(
    path: Path, *, include_changes: bool, max_chars: int
) -> dict[str, Any]:
    if path.suffix.lower() == ".doc":
        raise _error("docx_format_unsupported")
    if path.suffix.lower() != ".docx":
        raise _error("docx_extension_invalid", path=str(path))

    digest_before = common.file_sha256(path)
    try:
        zf = _open_zip(path, zip_code="docx_zip_invalid")
    except DocumentToolError:
        raise
    except OSError as exc:
        raise _error("docx_review_failed", detail=str(exc)) from exc

    with zf:
        try:
            document_part = _document_part(zf)
            document = _parse_xml(
                _member(
                    zf,
                    document_part,
                    missing_code="docx_not_a_document",
                    failed_code="docx_review_failed",
                    too_large_code="docx_part_too_large",
                ),
                document_part,
                code="docx_xml_invalid",
            )
            body_text, ranges, changes, changes_truncated = _scan_document(
                document, max_changes=MAX_CHANGES
            )
            if not include_changes:
                changes, changes_truncated = [], False

            rels = _relationships(zf, document_part, prefix="docx")
            comments_part = _relationship_target(rels, "comments") or "word/comments.xml"
            extended_part = _relationship_target(rels, "commentsExtended") or "word/commentsExtended.xml"
            extended = _comments_extended(zf, extended_part)

            budget = _Budget(max_chars)
            comments, comment_total = _read_comments(
                zf, comments_part, ranges, body_text, extended, budget
            )

            clipped_changes: list[dict[str, Any]] = []
            for change in changes:
                paragraph = change.get("paragraph")
                clipped_changes.append(
                    {
                        "id": change["id"],
                        "type": change["type"],
                        "author": change["author"],
                        "date": change["date"],
                        "text": budget.clip_item(change["text"], MAX_CHANGE_TEXT),
                        "paragraph": paragraph + 1 if isinstance(paragraph, int) and paragraph >= 0 else None,
                        "paragraph_mark": bool(change["paragraph_mark"]),
                    }
                )
        except (KeyError, RuntimeError, zipfile.BadZipFile, OSError, zlib.error) as exc:
            raise _error("docx_review_failed", detail=str(exc)) from exc

    digest_after = common.file_sha256(path)
    if digest_after != digest_before:  # pragma: no cover - no write path exists
        raise _error("docx_review_failed", detail="файл изменился во время чтения")

    resolved = sum(1 for comment in comments if comment["resolved"])
    return {
        "path": str(path),
        "size_bytes": path.stat().st_size,
        "sha256": digest_before,
        "file_unchanged": True,
        "comment_count": comment_total,
        "returned_comment_count": len(comments),
        "resolved_comment_count": resolved,
        "change_count": len(clipped_changes) if include_changes else 0,
        "authors": _author_rows(comments, clipped_changes),
        "comments": comments,
        "changes": clipped_changes,
        "truncated": bool(budget.truncated or changes_truncated),
    }


@common.document_tool
def docx_review_tool(
    path: str,
    *,
    include_changes: Any = True,
    max_chars: Any = REVIEW_DEFAULT_CHARS,
    task_id: str = "default",
) -> str:
    """Extract comments, tracked changes and authors from a DOCX without editing it."""
    source = common.resolve_input(path, task_id)
    result = _review_document(
        source,
        include_changes=bool(include_changes),
        max_chars=_bounded_int(max_chars, REVIEW_DEFAULT_CHARS, 1_000, REVIEW_MAX_CHARS),
    )
    return common.ok_json(**result)


# ═══════════════════════════════════════════════════════════════════════════
# PPTX edit: append one slide, preserving every other part
# ═══════════════════════════════════════════════════════════════════════════


def _part_relationships(
    parts: dict[str, bytes], part: str
) -> dict[str, tuple[str, str, bool]]:
    data = parts.get(_rels_part(part))
    if data is None:
        return {}
    return _parse_relationships(data, part, code="pptx_xml_invalid")


def _presentation_part(parts: dict[str, bytes]) -> str:
    root_rels = _part_relationships(parts, "")
    main = _relationship_target(root_rels, "officeDocument")
    if main and main in parts:
        return main
    if "ppt/presentation.xml" in parts:
        return "ppt/presentation.xml"
    raise _error("pptx_not_a_presentation")


def _slide_order(parts: dict[str, bytes], presentation_part: str) -> list[str]:
    rels = _part_relationships(parts, presentation_part)
    root = _parse_xml(parts[presentation_part], presentation_part, code="pptx_xml_invalid")
    id_list = root.find("p:sldIdLst", _NS_P)
    order: list[str] = []
    if id_list is None:
        return order
    for node in id_list.findall("p:sldId", _NS_P):
        rel_id = node.get(f"{{{NS_R}}}id") or ""
        rel = rels.get(rel_id)
        if rel is None or rel[2] or not rel[1]:
            raise _error(
                "pptx_edit_part_invalid",
                part=_rels_part(presentation_part),
                detail=f"слайд {rel_id} не имеет цели",
            )
        if rel[1] not in parts:
            raise _error("pptx_part_missing", part=rel[1])
        order.append(rel[1])
    return order


def _next_numbered_part(parts: dict[str, bytes], pattern: re.Pattern[str]) -> int:
    numbers = [int(match.group(1)) for name in parts if (match := pattern.match(name))]
    return max(numbers, default=0) + 1


def _layout_score(parts: dict[str, bytes], name: str) -> int:
    """2 when a layout has both a title and a body placeholder, else lower."""
    root = _parse_xml(parts[name], name, code="pptx_xml_invalid")
    tree = root.find("p:cSld/p:spTree", _NS_P)
    if tree is None:
        return 0
    types = []
    for shape in tree.findall("p:sp", _NS_P):
        placeholder = shape.find("p:nvSpPr/p:nvPr/p:ph", _NS_P)
        if placeholder is not None:
            types.append(placeholder.get("type") or "obj")
    has_title = any(value in ("title", "ctrTitle") for value in types)
    has_body = any(value in ("obj", "body", "subTitle") for value in types)
    return int(has_title) + int(has_body)


def _pick_layout(parts: dict[str, bytes], order: list[str]) -> str:
    """Prefer a title+content layout; keep the last slide's layout when it ties."""
    layouts = sorted(
        (int(match.group(1)), name)
        for name in parts
        if (match := _LAYOUT_PART_RE.match(name))
    )
    if not layouts:
        return ""
    names = [name for _, name in layouts]
    scores = {name: _layout_score(parts, name) for name in names}
    best = max(scores.values())
    last_layout = ""
    if order:
        last_layout = _relationship_target(_part_relationships(parts, order[-1]), "slideLayout")
    if last_layout in scores and scores[last_layout] == best:
        return last_layout
    return next(name for name in names if scores[name] == best)


def _pick_notes_master(parts: dict[str, bytes]) -> str:
    candidates = sorted(
        (int(match.group(1)), name)
        for name in parts
        if (match := _NOTES_MASTER_PART_RE.match(name))
    )
    return candidates[0][1] if candidates else ""


def _pick_theme(parts: dict[str, bytes], presentation_part: str) -> str:
    target = _relationship_target(_part_relationships(parts, presentation_part), "theme")
    if target and target in parts:
        return target
    themes = sorted(
        (int(match.group(1)), name)
        for name in parts
        if (match := _THEME_PART_RE.match(name))
    )
    return themes[0][1] if themes else ""


def _alloc_rel_id(used: set[str]) -> str:
    number = 1
    while f"rId{number}" in used:
        number += 1
    rel_id = f"rId{number}"
    used.add(rel_id)
    return rel_id


def _add_relationship(xml: bytes, rel_id: str, kind: str, target: str) -> bytes:
    text = xml.decode("utf-8")
    if "</Relationships>" not in text:
        raise _error(
            "pptx_edit_part_invalid",
            part="Relationships",
            detail="нет закрывающего тега Relationships",
        )
    line = (
        f'<Relationship Id="{rel_id}" Type="{pptx.NS_R}/{kind}" '
        f'Target="{escape(target)}"/>'
    )
    text = text.replace("</Relationships>", line + "</Relationships>", 1)
    return text.encode("utf-8")


def _add_content_type(xml: bytes, part: str, content_type: str) -> bytes:
    text = xml.decode("utf-8")
    if f'PartName="/{part}"' in text:
        return xml
    if "</Types>" not in text:
        raise _error(
            "pptx_edit_part_invalid",
            part="[Content_Types].xml",
            detail="нет закрывающего тега Types",
        )
    line = f'<Override PartName="/{part}" ContentType="{content_type}"/>'
    return text.replace("</Types>", line + "</Types>", 1).encode("utf-8")


def _next_slide_id(xml: bytes) -> int:
    text = xml.decode("utf-8")
    ids = [int(value) for value in re.findall(r'<p:sldId\b[^>]*\sid="(\d+)"', text)]
    return max(ids, default=255) + 1


def _add_slide_id(
    xml: bytes, *, rel_id: str, slide_id: int, insert_index: int, existing: int
) -> bytes:
    """Insert one p:sldId without re-serialising the rest of presentation.xml."""
    text = xml.decode("utf-8")
    entry = f'<p:sldId id="{slide_id}" r:id="{rel_id}"/>'
    match = re.search(r"<p:sldIdLst\b([^>]*?)(/>|>(.*?)</p:sldIdLst>)", text, re.S)
    if match is None:
        anchor = re.search(r"</p:sldMasterIdLst>", text)
        if anchor is None:
            raise _error(
                "pptx_edit_part_invalid",
                part="ppt/presentation.xml",
                detail="нет p:sldMasterIdLst и p:sldIdLst",
            )
        block = f"<p:sldIdLst>{entry}</p:sldIdLst>"
        return (text[: anchor.end()] + block + text[anchor.end():]).encode("utf-8")
    if match.group(2) == "/>":
        block = f"<p:sldIdLst>{entry}</p:sldIdLst>"
        return (text[: match.start()] + block + text[match.end():]).encode("utf-8")

    inner = match.group(3) or ""
    entries = list(_SLD_ID_RE.finditer(inner))
    if len(entries) != existing:
        raise _error(
            "pptx_edit_part_invalid",
            part="ppt/presentation.xml",
            detail="список слайдов не совпадает с presentation.xml.rels",
        )
    if insert_index >= len(entries):
        offset = match.end(3)
    else:
        offset = match.start(3) + entries[insert_index].start()
    return (text[:offset] + entry + text[offset:]).encode("utf-8")


def _add_notes_master_id(xml: bytes, rel_id: str) -> bytes:
    text = xml.decode("utf-8")
    entry = f'<p:notesMasterId r:id="{rel_id}"/>'
    match = re.search(r"<p:notesMasterIdLst\b([^>]*?)(/>|>(.*?)</p:notesMasterIdLst>)", text, re.S)
    if match is not None:
        if match.group(2) == "/>":
            block = f"<p:notesMasterIdLst>{entry}</p:notesMasterIdLst>"
            return (text[: match.start()] + block + text[match.end():]).encode("utf-8")
        offset = match.end(3)
        return (text[:offset] + entry + text[offset:]).encode("utf-8")
    anchor = re.search(r"</p:sldMasterIdLst>", text)
    if anchor is None:
        raise _error(
            "pptx_edit_part_invalid",
            part="ppt/presentation.xml",
            detail="нет p:sldMasterIdLst",
        )
    block = f"<p:notesMasterIdLst>{entry}</p:notesMasterIdLst>"
    return (text[: anchor.end()] + block + text[anchor.end():]).encode("utf-8")


def _normalize_slide(
    title: Any, bullets: Any, notes: Any, *, position: Any, total: int
) -> dict[str, Any]:
    if title is None:
        title = ""
    if not isinstance(title, str):
        raise _error("pptx_slide_invalid", detail="title должен быть строкой")
    title = _clean_text(title).strip()
    if len(title) > pptx.MAX_TITLE_CHARS:
        raise _error(
            "pptx_slide_invalid",
            detail=f"title длиннее {pptx.MAX_TITLE_CHARS} символов",
        )

    if bullets is None:
        bullets = []
    if not isinstance(bullets, list):
        raise _error("pptx_slide_invalid", detail="bullets должен быть массивом строк")
    if len(bullets) > pptx.MAX_BULLETS_PER_SLIDE:
        raise _error(
            "pptx_slide_invalid",
            detail=f"пунктов больше {pptx.MAX_BULLETS_PER_SLIDE}",
        )
    clean_bullets: list[str] = []
    for index, bullet in enumerate(bullets, start=1):
        if not isinstance(bullet, str):
            raise _error(
                "pptx_slide_invalid",
                detail=f"пункт №{index} должен быть строкой",
            )
        if len(bullet) > pptx.MAX_BULLET_CHARS:
            raise _error(
                "pptx_slide_invalid",
                detail=f"пункт №{index} длиннее {pptx.MAX_BULLET_CHARS} символов",
            )
        clean_bullets.append(_clean_text(bullet))

    if notes is None:
        notes = ""
    if not isinstance(notes, str):
        raise _error("pptx_slide_invalid", detail="notes должен быть строкой")
    notes = _clean_text(notes).strip()
    if len(notes) > pptx.MAX_NOTES_CHARS:
        raise _error(
            "pptx_slide_invalid",
            detail=f"notes длиннее {pptx.MAX_NOTES_CHARS} символов",
        )

    if not title and not clean_bullets and not notes:
        raise _error("pptx_edit_slide_empty")

    if position is None or position == "":
        insert_index = total
    else:
        try:
            number = int(position)
        except (TypeError, ValueError):
            raise _error(
                "pptx_edit_position_invalid", position=position, limit=total + 1
            ) from None
        if number < 1 or number > total + 1:
            raise _error("pptx_edit_position_invalid", position=number, limit=total + 1)
        insert_index = number - 1

    return {
        "title": title,
        "bullets": clean_bullets,
        "notes": notes,
        "insert_index": insert_index,
    }


def _rebuild_relation_target(part: str, target: str) -> str:
    return posixpath.relpath(target, posixpath.dirname(part))


def _prepare_edit(
    parts: dict[str, bytes], slide: dict[str, Any]
) -> dict[str, Any]:
    presentation_part = _presentation_part(parts)
    order = _slide_order(parts, presentation_part)
    total = len(order)
    if total + 1 > EDIT_MAX_SLIDES:
        raise _error("pptx_edit_too_many_slides", count=total + 1, limit=EDIT_MAX_SLIDES)

    layout = _pick_layout(parts, order)
    if not layout:
        raise _error("pptx_edit_layout_missing")

    new_slide_number = _next_numbered_part(parts, _SLIDE_PART_RE)
    slide_part = f"ppt/slides/slide{new_slide_number}.xml"

    notes_part = ""
    if slide["notes"]:
        new_notes_number = _next_numbered_part(parts, _NOTES_PART_RE)
        notes_part = f"ppt/notesSlides/notesSlide{new_notes_number}.xml"

    presentation_rels_part = _rels_part(presentation_part)
    if presentation_rels_part not in parts:
        raise _error("pptx_part_missing", part=presentation_rels_part)
    if "[Content_Types].xml" not in parts:
        raise _error("pptx_part_missing", part="[Content_Types].xml")

    used_rel_ids = set(_part_relationships(parts, presentation_part))
    slide_rel_id = _alloc_rel_id(used_rel_ids)

    notes_master = _pick_notes_master(parts)
    master_rel_id = ""
    created_master = False
    if slide["notes"] and not notes_master:
        theme = _pick_theme(parts, presentation_part)
        if not theme:
            raise _error("pptx_edit_theme_missing")
        master_number = _next_numbered_part(parts, _NOTES_MASTER_PART_RE)
        notes_master = f"ppt/notesMasters/notesMaster{master_number}.xml"
        master_rel_id = _alloc_rel_id(used_rel_ids)
        created_master = True

    changed: set[str] = set()
    new_parts: list[str] = []

    def put(name: str, data: bytes) -> None:
        if name not in parts:
            new_parts.append(name)
        parts[name] = data
        changed.add(name)

    if created_master:
        put(notes_master, pptx._notes_master_xml())
        put(
            _rels_part(notes_master),
            pptx._rels_xml(
                [("rId1", "theme", _rebuild_relation_target(notes_master, theme))]
            ),
        )
        put(
            presentation_rels_part,
            _add_relationship(
                parts[presentation_rels_part],
                master_rel_id,
                "notesMaster",
                _rebuild_relation_target(presentation_part, notes_master),
            ),
        )
        put(
            presentation_part,
            _add_notes_master_id(parts[presentation_part], master_rel_id),
        )
    elif slide["notes"] and notes_master:
        # The master part exists but presentation.xml does not point at it
        # (a deck can carry an orphaned master); wire it up before use.
        master_linked = any(
            kind == "notesMaster" and not external and target in parts
            for kind, target, external in _part_relationships(parts, presentation_part).values()
        )
        if not master_linked:
            master_rel_id = _alloc_rel_id(used_rel_ids)
            put(
                presentation_rels_part,
                _add_relationship(
                    parts[presentation_rels_part],
                    master_rel_id,
                    "notesMaster",
                    _rebuild_relation_target(presentation_part, notes_master),
                ),
            )
            put(
                presentation_part,
                _add_notes_master_id(parts[presentation_part], master_rel_id),
            )

    put(slide_part, pptx._slide_xml(slide["title"], slide["bullets"], new_slide_number))
    slide_rels: list[tuple[str, str, str]] = [
        ("rId1", "slideLayout", _rebuild_relation_target(slide_part, layout))
    ]
    if notes_part:
        slide_rels.append(
            ("rId2", "notesSlide", _rebuild_relation_target(slide_part, notes_part))
        )
    put(_rels_part(slide_part), pptx._rels_xml(slide_rels))

    if notes_part:
        put(notes_part, pptx._notes_slide_xml(slide["notes"]))
        put(
            _rels_part(notes_part),
            pptx._rels_xml(
                [
                    ("rId1", "notesMaster", _rebuild_relation_target(notes_part, notes_master)),
                    ("rId2", "slide", _rebuild_relation_target(notes_part, slide_part)),
                ]
            ),
        )

    put(
        presentation_rels_part,
        _add_relationship(
            parts[presentation_rels_part],
            slide_rel_id,
            "slide",
            _rebuild_relation_target(presentation_part, slide_part),
        ),
    )
    put(
        presentation_part,
        _add_slide_id(
            parts[presentation_part],
            rel_id=slide_rel_id,
            slide_id=_next_slide_id(parts[presentation_part]),
            insert_index=slide["insert_index"],
            existing=total,
        ),
    )

    content_types = parts["[Content_Types].xml"]
    content_types = _add_content_type(content_types, slide_part, _SLIDE_CT)
    if notes_part:
        content_types = _add_content_type(content_types, notes_part, _NOTES_SLIDE_CT)
    if created_master:
        content_types = _add_content_type(content_types, notes_master, _NOTES_MASTER_CT)
    put("[Content_Types].xml", content_types)

    app_part = "docProps/app.xml"
    if app_part in parts:
        notes_total = sum(1 for name in parts if _NOTES_PART_RE.match(name))
        updated = _update_app_props(parts[app_part], total + 1, notes_total)
        if updated != parts[app_part]:
            put(app_part, updated)

    return {
        "presentation_part": presentation_part,
        "slide_part": slide_part,
        "notes_part": notes_part,
        "notes_master": notes_master if slide["notes"] else "",
        "insert_index": slide["insert_index"],
        "slide_count": total + 1,
        "changed": changed,
        "new_parts": new_parts,
    }


def _update_app_props(data: bytes, slides: int, notes: int) -> bytes:
    text = data.decode("utf-8")
    text = re.sub(r"<Slides>\d+</Slides>", f"<Slides>{slides}</Slides>", text, count=1)
    text = re.sub(r"<Notes>\d+</Notes>", f"<Notes>{notes}</Notes>", text, count=1)
    return text.encode("utf-8")


def _read_parts(path: Path) -> tuple[dict[str, bytes], dict[str, zipfile.ZipInfo], int]:
    zf = _open_zip(path, zip_code="pptx_zip_invalid")
    with zf:
        files = [info for info in zf.infolist() if not info.is_dir()]
        total = sum(info.file_size for info in files)
        if total > MAX_PACKAGE_BYTES:
            raise _error("pptx_edit_too_large", size=total, limit=MAX_PACKAGE_BYTES)
        parts: dict[str, bytes] = {}
        infos: dict[str, zipfile.ZipInfo] = {}
        try:
            bad = zf.testzip()
            if bad:
                raise _error("pptx_zip_invalid", detail=f"повреждена часть «{bad}»")
            for info in files:
                if info.file_size > MAX_PART_BYTES:
                    raise _error(
                        "pptx_part_too_large",
                        part=info.filename,
                        size=info.file_size,
                        limit=MAX_PART_BYTES,
                    )
                parts[info.filename] = zf.read(info.filename)
                infos[info.filename] = info
        except (zipfile.BadZipFile, OSError, RuntimeError, zlib.error) as exc:
            raise _error("pptx_zip_invalid", detail=str(exc)) from exc
    return parts, infos, len(parts)


def _fail_verify(detail: str) -> None:
    raise _error("pptx_edit_verify_failed", detail=detail)


def _flatten_bullet(value: str) -> str:
    """Mirror the writer: line breaks inside one bullet become single spaces."""
    lines = value.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    return " ".join(part.strip() for part in lines).strip()


def _title_key(value: str) -> str:
    """Compare titles ignoring empty paragraphs the reader drops."""
    lines = [line.strip() for line in value.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    return "\n".join(line for line in lines if line)


def _verify_edited(
    path: Path,
    *,
    expected_slides: int,
    insert_index: int,
    title: str,
    bullets: list[str],
    notes: str,
) -> None:
    """Zip, XML, relationship and read-back checks on the written package."""
    zf = _open_zip(path, zip_code="pptx_edit_verify_failed")
    with zf:
        bad = zf.testzip()
        if bad:
            _fail_verify(f"повреждена часть «{bad}»")
        names = set(zf.namelist())
        for name in sorted(names):
            if not name.endswith((".xml", ".rels")):
                continue
            data = zf.read(name)
            if b"<!DOCTYPE" in data or b"<!ENTITY" in data:
                _fail_verify(f"DTD в части «{name}»")
            try:
                ET.fromstring(data)
            except ET.ParseError as exc:
                _fail_verify(f"XML части «{name}» не разбирается: {exc}")

        presentation_part = _presentation_part(
            {
                name: zf.read(name)
                for name in names
                if name.endswith((".xml", ".rels"))
            }
        )
        presentation = ET.fromstring(zf.read(presentation_part))
        id_list = presentation.find("p:sldIdLst", _NS_P)
        entries = id_list.findall("p:sldId", _NS_P) if id_list is not None else []
        if len(entries) != expected_slides:
            _fail_verify(
                f"в презентации {len(entries)} слайдов вместо {expected_slides}"
            )
        rels = _parse_relationships(
            zf.read(_rels_part(presentation_part)),
            presentation_part,
            code="pptx_xml_invalid",
        )
        for node in entries:
            rel_id = node.get(f"{{{NS_R}}}id") or ""
            rel = rels.get(rel_id)
            if rel is None or rel[2] or rel[0] != "slide" or rel[1] not in names:
                _fail_verify(f"связь слайда {rel_id} не разрешается")

        for rels_name in sorted(name for name in names if name.endswith(".rels")):
            owner = rels_name
            if rels_name == "_rels/.rels":
                owner = ""
            elif "/_rels/" in rels_name:
                directory, filename = rels_name.split("/_rels/", 1)
                owner = posixpath.join(directory, filename[: -len(".rels")])
            try:
                parsed = _parse_relationships(
                    zf.read(rels_name), owner, code="pptx_xml_invalid"
                )
            except DocumentToolError as exc:
                _fail_verify(str(exc))
            for rel_id, (kind, target, external) in parsed.items():
                if external or not target:
                    continue
                if target not in names:
                    _fail_verify(
                        f"связь {rel_id} ({kind}) в «{rels_name}» ведёт в «{target}»"
                    )

        content_types = ET.fromstring(zf.read("[Content_Types].xml"))
        overrides = {
            node.get("PartName")
            for node in content_types
            if _local(node.tag) == "Override"
        }
        for name in names:
            if (_SLIDE_PART_RE.match(name) or _NOTES_PART_RE.match(name)) and f"/{name}" not in overrides:
                _fail_verify(f"нет типа содержимого для «{name}»")

    read = pptx._read_presentation(
        path,
        max_slides=min(expected_slides, pptx.READ_MAX_SLIDES),
        max_chars=pptx.READ_MAX_CHARS,
    )
    if read["slide_count"] != expected_slides:
        _fail_verify(f"чтение видит {read['slide_count']} слайдов вместо {expected_slides}")
    if insert_index >= len(read["slides"]):
        _fail_verify("добавленный слайд не читается")
    added = read["slides"][insert_index]
    if title and _title_key(added["title"]) != _title_key(title):
        _fail_verify("заголовок добавленного слайда не совпадает")
    expected_bullets = [_flatten_bullet(bullet) for bullet in bullets]
    expected_bullets = [bullet for bullet in expected_bullets if bullet]
    actual_bullets = [item["text"] for item in added["paragraphs"] if item["text"]]
    if expected_bullets and actual_bullets[: len(expected_bullets)] != expected_bullets:
        _fail_verify("текст добавленного слайда не совпадает")
    if notes and added["notes"] != notes:
        _fail_verify("заметки добавленного слайда не совпадают")


def _write_edited(
    target: Path,
    parts: dict[str, bytes],
    infos: dict[str, zipfile.ZipInfo],
    *,
    changed: set[str],
    new_parts: list[str],
    expected_slides: int,
    insert_index: int,
    title: str,
    bullets: list[str],
    notes: str,
) -> int:
    handle = None
    try:
        handle = tempfile.NamedTemporaryFile(
            prefix=".prism-pptx-edit-", suffix=".tmp", dir=target.parent, delete=False
        )
        temp_path = Path(handle.name)
        handle.close()
        with zipfile.ZipFile(temp_path, "w", compression=zipfile.ZIP_DEFLATED) as dst:
            for name, info in infos.items():
                if name in changed:
                    dst.writestr(name, parts[name])
                else:
                    dst.writestr(info, parts[name])
            for name in new_parts:
                dst.writestr(name, parts[name])
        _verify_edited(
            temp_path,
            expected_slides=expected_slides,
            insert_index=insert_index,
            title=title,
            bullets=bullets,
            notes=notes,
        )
        try:
            os.chmod(temp_path, stat.S_IMODE(target.stat().st_mode))
        except OSError:
            pass
        os.replace(temp_path, target)
    except DocumentToolError:
        if handle is not None:
            try:
                Path(handle.name).unlink(missing_ok=True)
            except OSError:
                pass
        raise
    except (OSError, zipfile.BadZipFile, ValueError, RuntimeError, zlib.error) as exc:
        if handle is not None:
            try:
                Path(handle.name).unlink(missing_ok=True)
            except OSError:
                pass
        raise _error("pptx_edit_failed", detail=str(exc)) from exc
    try:
        return target.stat().st_size
    except OSError as exc:
        raise _error("pptx_edit_failed", detail=str(exc)) from exc


def _plural(count: int, one: str, few: str, many: str) -> str:
    number = abs(int(count))
    if number % 10 == 1 and number % 100 != 11:
        return one
    if 2 <= number % 10 <= 4 and not 12 <= number % 100 <= 14:
        return few
    return many


@common.document_tool
def pptx_edit_tool(
    path: str,
    *,
    title: Any = "",
    bullets: Any = None,
    notes: Any = "",
    position: Any = None,
    task_id: str = "default",
) -> str:
    """Add one slide to an existing PPTX after one-time approval."""
    source = common.resolve_input(path, task_id)
    if source.suffix.lower() == ".ppt":
        raise _error("pptx_format_unsupported")
    if source.suffix.lower() != ".pptx":
        raise _error("pptx_extension_invalid", path=str(source))

    parts, infos, _ = _read_parts(source)
    total = len(_slide_order(parts, _presentation_part(parts)))
    slide = _normalize_slide(title, bullets, notes, position=position, total=total)
    prepared = _prepare_edit(parts, slide)

    preview_bullets = len(slide["bullets"])
    common.request_write_approval(
        "pptx_edit",
        [source],
        task_id=task_id,
        preview=(
            f"Добавить слайд в презентацию «{source.name}»: станет "
            f"{prepared['slide_count']} "
            f"{_plural(prepared['slide_count'], 'слайд', 'слайда', 'слайдов')}"
            f" (новый — №{slide['insert_index'] + 1}).\n"
            f"Заголовок: {slide['title'] or 'без заголовка'}; "
            f"{preview_bullets} {_plural(preview_bullets, 'пункт', 'пункта', 'пунктов')}"
            + ("; заметки" if slide["notes"] else "")
        ),
    )

    size_bytes = _write_edited(
        source,
        parts,
        infos,
        changed=prepared["changed"],
        new_parts=prepared["new_parts"],
        expected_slides=prepared["slide_count"],
        insert_index=prepared["insert_index"],
        title=slide["title"],
        bullets=slide["bullets"],
        notes=slide["notes"],
    )
    return common.ok_json(
        path=str(source),
        slide_count=prepared["slide_count"],
        added_slide={
            "index": slide["insert_index"] + 1,
            "title": slide["title"],
            "bullets_count": len(slide["bullets"]),
            "notes": bool(slide["notes"]),
        },
        notes_count=sum(1 for name in parts if _NOTES_PART_RE.match(name)),
        slide_part=prepared["slide_part"],
        notes_part=prepared["notes_part"],
        size_bytes=size_bytes,
        verified=True,
        read_verified=True,
        parts=len(infos) + len(prepared["new_parts"]),
    )


# ── registry ─────────────────────────────────────────────────────────────────


def _handle_docx_review(args: dict[str, Any], **kwargs: Any) -> str:
    return docx_review_tool(
        args.get("path", ""),
        include_changes=bool(args.get("include_changes", True)),
        max_chars=args.get("max_chars", REVIEW_DEFAULT_CHARS),
        task_id=kwargs.get("task_id") or "default",
    )


def _handle_pptx_edit(args: dict[str, Any], **kwargs: Any) -> str:
    return pptx_edit_tool(
        args.get("path", ""),
        title=args.get("title", ""),
        bullets=args.get("bullets"),
        notes=args.get("notes", ""),
        position=args.get("position"),
        task_id=kwargs.get("task_id") or "default",
    )


_DOCX_REVIEW_SCHEMA = {
    "name": "docx_review",
    "description": (
        "Review a DOCX file inside the Prism workspace without changing it: every comment "
        "(author, initials, date, text, resolved state, reply target and the exact anchored "
        "fragment it refers to), every tracked change (insertion, deletion, move with author, "
        "date, paragraph number and text), and the author list with per-author counts. "
        "Standard library only; the file is opened read-only and its SHA-256 is returned. "
        "max_chars bounds very long review threads."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "DOCX path inside the Prism workspace (absolute or workspace-relative).",
            },
            "include_changes": {
                "type": "boolean",
                "default": True,
                "description": "Include tracked insertions, deletions and moves.",
            },
            "max_chars": {
                "type": "integer",
                "minimum": 1000,
                "maximum": REVIEW_MAX_CHARS,
                "default": REVIEW_DEFAULT_CHARS,
                "description": "Shared character budget for comment, anchor and change text.",
            },
        },
        "required": ["path"],
        "additionalProperties": False,
    },
}

_PPTX_EDIT_SCHEMA = {
    "name": "pptx_edit",
    "description": (
        "Insert one slide into an existing PPTX: title, bullets and speaker notes. Appends the "
        "new slide after the last one; every other slide and relationship stays byte-for-byte "
        "identical. A notes master appears only when the deck has none. Atomic replacement after "
        "one-time approval, verified by reading the file back."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "Existing .pptx path inside the Prism workspace.",
            },
            "title": {
                "type": "string",
                "maxLength": pptx.MAX_TITLE_CHARS,
                "description": "Slide title; empty title leaves the title placeholder out.",
            },
            "bullets": {
                "type": "array",
                "maxItems": pptx.MAX_BULLETS_PER_SLIDE,
                "items": {"type": "string", "maxLength": pptx.MAX_BULLET_CHARS},
                "description": "Body bullets in order.",
            },
            "notes": {
                "type": "string",
                "maxLength": pptx.MAX_NOTES_CHARS,
                "description": "Speaker notes for the new slide.",
            },
            "position": {
                "type": "integer",
                "minimum": 1,
                "description": "1-based position for the new slide; omitted means append at the end.",
            },
        },
        "required": ["path"],
        "additionalProperties": False,
    },
}

registry.register(
    name="docx_review",
    toolset="documents_read",
    schema=_DOCX_REVIEW_SCHEMA,
    handler=_handle_docx_review,
    description="Review DOCX comments and tracked changes with authors and anchors, read-only.",
    emoji="📝",
)

registry.register(
    name="pptx_edit",
    toolset="documents_write",
    schema=_PPTX_EDIT_SCHEMA,
    handler=_handle_pptx_edit,
    description="Add a slide with title, bullets and notes to an existing PPTX, preserving the deck.",
    emoji="📽️",
)

__all__ = [
    "docx_review_tool",
    "pptx_edit_tool",
    "_DOCX_REVIEW_SCHEMA",
    "_PPTX_EDIT_SCHEMA",
]
