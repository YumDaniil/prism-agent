"""Prism Vision tools: helper discovery, argv contract, errors and writes.

The Swift helper is replaced by a Python stand-in, so every branch (missing
binary, non-zero exit, malformed JSON, timeout, no subject, PNG without alpha)
is exercised without running Vision.  The real binary is covered by
``test_prism_vision_smoke.py``.
"""

from __future__ import annotations

import json
import os
import struct
import uuid
import zlib
from pathlib import Path

import pytest

from tools import prism_action_approval as approval_gate
import tools.prism_vision_tools as vision
from tools.prism_vision_tools import image_remove_background_tool, pdf_ocr_tool
from tools.prism_workspace import clear_workspace_scope, register_workspace_scope

pytestmark = pytest.mark.macos_only

TASK_ID_PREFIX = "prism-vision-test"


def _payload(raw: str) -> dict:
    value = json.loads(raw)
    assert isinstance(value, dict)
    return value


def _png(path: Path, *, width: int = 8, height: int = 6, alpha: bool = True) -> Path:
    """Deterministic PNG; ``alpha=False`` produces RGB (no alpha channel)."""
    colour_type = 6 if alpha else 2
    channels = 4 if alpha else 3
    rows = []
    for y in range(height):
        pixels = bytearray()
        for x in range(width):
            pixels += bytes((x * 30 % 256, y * 40 % 256, 128, 255 if alpha else 0)[:channels])
        rows.append(b"\x00" + bytes(pixels))
    def chunk(kind: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + kind
            + data
            + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
        )
    body = b"\x89PNG\r\n\x1a\n"
    body += chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, colour_type, 0, 0, 0))
    body += chunk(b"IDAT", zlib.compress(b"".join(rows), 9))
    body += chunk(b"IEND", b"")
    path.write_bytes(body)
    return path


FAKE_HELPER = r'''#!{python}
import json
import os
import struct
import sys
import time
import zlib
from pathlib import Path

args = sys.argv[1:]


def value(name):
    if name in args:
        index = args.index(name)
        if index + 1 < len(args):
            return args[index + 1]
    return None


record = os.environ.get("FAKE_VISION_ARGV")
if record:
    Path(record).write_text(json.dumps(args), encoding="utf-8")

mode = os.environ.get("FAKE_VISION_MODE", "ok")
if mode == "sleep":
    time.sleep(10)
    sys.exit(0)
if mode == "error":
    print(json.dumps({{
        "ok": False,
        "code": os.environ.get("FAKE_VISION_CODE", "vision_failed"),
        "error": os.environ.get("FAKE_VISION_ERROR", "boom"),
    }}))
    sys.exit(int(os.environ.get("FAKE_VISION_EXIT", "5")))
if mode == "garbage":
    print("warning: not json")
    sys.exit(0)
if mode == "empty":
    sys.exit(0)
if mode == "silent-success":
    print(json.dumps({{"ok": True, "command": "cutout"}}))
    sys.exit(0)


def write_png(path, width=8, height=6, alpha=True):
    channels = 4 if alpha else 3
    colour_type = 6 if alpha else 2
    rows = []
    for y in range(height):
        pixels = bytearray()
        for x in range(width):
            pixels += bytes((x * 30 % 256, y * 40 % 256, 128, 255 if alpha else 0)[:channels])
        rows.append(b"\x00" + bytes(pixels))

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    body = b"\x89PNG\r\n\x1a\n"
    body += chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, colour_type, 0, 0, 0))
    body += chunk(b"IDAT", zlib.compress(b"".join(rows), 9))
    body += chunk(b"IEND", b"")
    Path(path).write_bytes(body)


if args and args[0] == "cutout":
    output = value("--output")
    if output:
        write_png(output, alpha=os.environ.get("FAKE_VISION_ALPHA", "1") != "0")
    print(json.dumps({{
        "ok": True,
        "command": "cutout",
        "output": output,
        "width": 8,
        "height": 6,
        "bytes": 128,
        "instances": 1,
        "subject_coverage": 0.5,
    }}))
    sys.exit(0)

print(json.dumps({{
    "ok": True,
    "command": "ocr",
    "input": value("--input"),
    "kind": "pdf",
    "page_count": 3,
    "pages_processed": 1,
    "dpi": 200,
    "languages": (value("--languages") or "").split(","),
    "pages": [{{
        "page": 2,
        "width": 1000,
        "height": 1400,
        "text": "Привет мир",
        "lines": [{{
            "text": "Привет мир",
            "confidence": 0.99,
            "box": {{"x": 10, "y": 20, "width": 300, "height": 40}},
        }}],
    }}],
    "text": "Привет мир",
}}))
'''


@pytest.fixture
def workspace(tmp_path):
    task_id = f"{TASK_ID_PREFIX}-{uuid.uuid4().hex[:10]}"
    register_workspace_scope(task_id, tmp_path)
    try:
        yield tmp_path, task_id
    finally:
        clear_workspace_scope(task_id)


@pytest.fixture
def helper(tmp_path):
    """An executable Python stand-in for the Swift helper.

    ``/usr/bin/env python3`` (not ``sys.executable``): the checkout path contains
    a space, and the kernel splits a shebang on spaces, which turns the
    interpreter into ``.../Проект`` and fails with EACCES.
    """
    script = tmp_path / "fake-vision-helper"
    script.write_text(FAKE_HELPER.format(python="/usr/bin/env python3"), encoding="utf-8")
    script.chmod(0o755)
    return script


@pytest.fixture(autouse=True)
def _clear_override(monkeypatch):
    monkeypatch.delenv("PRISM_VISION_HELPER", raising=False)
    monkeypatch.delenv("FAKE_VISION_MODE", raising=False)
    monkeypatch.delenv("FAKE_VISION_CODE", raising=False)
    monkeypatch.delenv("FAKE_VISION_EXIT", raising=False)
    monkeypatch.delenv("FAKE_VISION_ALPHA", raising=False)
    monkeypatch.delenv("FAKE_VISION_ARGV", raising=False)


@pytest.fixture
def accept(monkeypatch):
    """A live Prism confirmation the user accepts once; records the calls."""
    calls: list[dict] = []

    def fake(tool_name, arguments, **kwargs):
        calls.append({"tool": tool_name, "arguments": arguments, **kwargs})
        return None, False

    monkeypatch.setattr(approval_gate, "request_prism_action_approval_outcome", fake)
    return calls


class TestHelperDiscovery:
    def test_env_override_wins(self, helper, monkeypatch, tmp_path):
        monkeypatch.setenv("PRISM_VISION_HELPER", str(helper))
        assert vision.vision_helper_path() == str(helper)

    def test_env_override_to_missing_file_is_a_named_error(self, tmp_path, monkeypatch):
        monkeypatch.setenv("PRISM_VISION_HELPER", str(tmp_path / "gone"))
        with pytest.raises(vision.VisionToolError) as caught:
            vision.vision_helper_path()
        assert caught.value.code == "vision_helper_missing"
        assert "PRISM_VISION_HELPER" in caught.value.detail

    def test_bundle_resources_are_found_next_to_the_interpreter(self, tmp_path, monkeypatch):
        resources = tmp_path / "Prism Agent.app" / "Contents" / "Resources"
        interpreter = resources / "PrismRuntime" / "Python" / "bin" / "python3.11"
        interpreter.parent.mkdir(parents=True)
        interpreter.write_text("", encoding="utf-8")
        binary = resources / "PrismVision"
        binary.write_text("#!/bin/sh\n", encoding="utf-8")
        binary.chmod(0o755)
        monkeypatch.setattr(vision, "sys_executable", lambda: str(interpreter))
        assert vision.vision_helper_path() == str(binary)

    def test_nothing_anywhere_names_the_rebuild(self, monkeypatch):
        monkeypatch.setattr(vision, "_helper_candidates", lambda: [])
        monkeypatch.setattr(vision.shutil, "which", lambda _name: None)
        with pytest.raises(vision.VisionToolError) as caught:
            vision.vision_helper_path()
        assert caught.value.code == "vision_helper_missing"
        assert "Пересоберите" in vision.error_text("vision_helper_missing")


class TestOcr:
    def test_argv_is_a_list_and_never_a_shell_word(self, workspace, helper, monkeypatch):
        root, task_id = workspace
        target = root / "scan ; with space.pdf"
        target.write_bytes(b"%PDF-1.4 fake")
        record = root / "argv.json"
        monkeypatch.setenv("PRISM_VISION_HELPER", str(helper))
        monkeypatch.setenv("FAKE_VISION_ARGV", str(record))

        result = _payload(
            pdf_ocr_tool(
                str(target),
                pages="2-4",
                boxes=[[10, 20, 300, 40], {"x": 1, "y": 2, "width": 3, "height": 4}],
                languages=["ru-RU", "en-US"],
                dpi=300,
                max_pages=8,
                task_id=task_id,
            )
        )
        assert result["ok"] is True
        argv = json.loads(record.read_text(encoding="utf-8"))
        assert argv[0] == "ocr"
        assert argv[argv.index("--input") + 1] == str(target)
        assert argv[argv.index("--pages") + 1] == "2-4"
        assert argv[argv.index("--languages") + 1] == "ru-RU,en-US"
        assert argv[argv.index("--dpi") + 1] == "300"
        assert argv[argv.index("--max-pages") + 1] == "8"
        assert [argv[i + 1] for i, item in enumerate(argv) if item == "--box"] == [
            "10,20,300,40",
            "1,2,3,4",
        ]

    def test_result_passes_pages_lines_and_text_through(self, workspace, helper, monkeypatch):
        root, task_id = workspace
        target = root / "page.pdf"
        target.write_bytes(b"%PDF-1.4 fake")
        monkeypatch.setenv("PRISM_VISION_HELPER", str(helper))

        result = _payload(pdf_ocr_tool(str(target), task_id=task_id))
        assert result["ok"] is True
        assert result["text"] == "Привет мир"
        assert result["pages"][0]["lines"][0]["box"] == {"x": 10, "y": 20, "width": 300, "height": 40}
        assert result["verification"]["source"] == "vision"
        assert "VNRecognizeTextRequest" in result["engine"]

    def test_helper_error_code_is_preserved(self, workspace, helper, monkeypatch):
        root, task_id = workspace
        target = root / "page.png"
        _png(target)
        monkeypatch.setenv("PRISM_VISION_HELPER", str(helper))
        monkeypatch.setenv("FAKE_VISION_MODE", "error")
        monkeypatch.setenv("FAKE_VISION_CODE", "unsupported_language")
        monkeypatch.setenv("FAKE_VISION_EXIT", "4")
        monkeypatch.setenv("FAKE_VISION_ERROR", "Unsupported languages: xx-XX")

        result = _payload(pdf_ocr_tool(str(target), task_id=task_id))
        assert result["ok"] is False
        assert result["code"] == "unsupported_language"
        assert "xx-XX" in result["detail"]

    def test_garbage_output_is_a_helper_failure(self, workspace, helper, monkeypatch):
        root, task_id = workspace
        target = root / "page.png"
        _png(target)
        monkeypatch.setenv("PRISM_VISION_HELPER", str(helper))
        monkeypatch.setenv("FAKE_VISION_MODE", "garbage")
        result = _payload(pdf_ocr_tool(str(target), task_id=task_id))
        assert result["code"] == "vision_helper_failed"

    def test_empty_output_is_a_helper_failure(self, workspace, helper, monkeypatch):
        root, task_id = workspace
        target = root / "page.png"
        _png(target)
        monkeypatch.setenv("PRISM_VISION_HELPER", str(helper))
        monkeypatch.setenv("FAKE_VISION_MODE", "empty")
        result = _payload(pdf_ocr_tool(str(target), task_id=task_id))
        assert result["code"] == "vision_helper_failed"

    def test_timeout_stops_the_helper(self, workspace, helper, monkeypatch):
        root, task_id = workspace
        target = root / "page.png"
        _png(target)
        monkeypatch.setenv("PRISM_VISION_HELPER", str(helper))
        monkeypatch.setenv("FAKE_VISION_MODE", "sleep")
        monkeypatch.setattr(vision, "DEFAULT_TIMEOUT", 0.3)
        result = _payload(pdf_ocr_tool(str(target), task_id=task_id))
        assert result["code"] == "vision_timeout"

    def test_unsupported_extension_is_rejected_before_the_helper(self, workspace, helper, monkeypatch):
        root, task_id = workspace
        target = root / "notes.txt"
        target.write_text("plain", encoding="utf-8")
        monkeypatch.setenv("PRISM_VISION_HELPER", str(helper))
        result = _payload(pdf_ocr_tool(str(target), task_id=task_id))
        assert result["code"] == "unsupported_input"
        assert ".txt" in result["error"]

    def test_no_workspace_is_a_stable_error(self, tmp_path):
        target = tmp_path / "page.png"
        _png(target)
        result = _payload(pdf_ocr_tool(str(target), task_id="no-such-scope"))
        assert result["code"] == "workspace_unavailable"

    def test_bad_language_tag_is_rejected(self, workspace, helper, monkeypatch):
        root, task_id = workspace
        target = root / "page.png"
        _png(target)
        monkeypatch.setenv("PRISM_VISION_HELPER", str(helper))
        result = _payload(pdf_ocr_tool(str(target), languages=["not a tag"], task_id=task_id))
        assert result["code"] == "invalid_arguments"

    def test_bad_box_shape_is_rejected(self, workspace, helper, monkeypatch):
        root, task_id = workspace
        target = root / "page.png"
        _png(target)
        monkeypatch.setenv("PRISM_VISION_HELPER", str(helper))
        result = _payload(pdf_ocr_tool(str(target), boxes=[[1, 2, 3]], task_id=task_id))
        assert result["code"] == "box_invalid"


class TestRemoveBackground:
    def test_success_installs_a_verified_png(self, workspace, helper, accept, monkeypatch):
        root, task_id = workspace
        source = root / "photo.png"
        _png(source, width=40, height=30)
        destination = root / "cutout.png"
        monkeypatch.setenv("PRISM_VISION_HELPER", str(helper))

        result = _payload(
            image_remove_background_tool(str(source), str(destination), task_id=task_id)
        )
        assert result["ok"] is True
        assert result["approval"] == "user_once"
        assert result["verification"]["has_alpha"] is True
        assert result["width"] == 8 and result["height"] == 6
        assert destination.is_file()
        assert [call["tool"] for call in accept] == ["image_remove_background"]
        assert not list(root.glob(".cutout.prism-vision-*"))

    def test_existing_output_needs_overwrite_before_approval(self, workspace, helper, accept, monkeypatch):
        root, task_id = workspace
        source = root / "photo.png"
        _png(source)
        destination = root / "cutout.png"
        destination.write_bytes(b"old")
        monkeypatch.setenv("PRISM_VISION_HELPER", str(helper))

        result = _payload(
            image_remove_background_tool(str(source), str(destination), task_id=task_id)
        )
        assert result["code"] == "output_exists"
        assert accept == []
        assert destination.read_bytes() == b"old"

    def test_denied_approval_leaves_no_file(self, workspace, helper, monkeypatch):
        root, task_id = workspace
        source = root / "photo.png"
        _png(source)
        destination = root / "cutout.png"
        monkeypatch.setenv("PRISM_VISION_HELPER", str(helper))
        monkeypatch.setattr(
            approval_gate,
            "request_prism_action_approval_outcome",
            lambda *a, **k: ("BLOCKED: пользователь запретил запись", False),
        )

        result = _payload(
            image_remove_background_tool(str(source), str(destination), task_id=task_id)
        )
        assert result["code"] == "approval_denied"
        assert not destination.exists()

    def test_output_must_be_png(self, workspace, helper, accept, monkeypatch):
        root, task_id = workspace
        source = root / "photo.png"
        _png(source)
        monkeypatch.setenv("PRISM_VISION_HELPER", str(helper))
        result = _payload(
            image_remove_background_tool(str(source), str(root / "cutout.jpg"), task_id=task_id)
        )
        assert result["code"] == "output_extension_unsupported"
        assert accept == []

    def test_pdf_cannot_be_cut_out(self, workspace, helper, accept, monkeypatch):
        root, task_id = workspace
        source = root / "doc.pdf"
        source.write_bytes(b"%PDF-1.4")
        monkeypatch.setenv("PRISM_VISION_HELPER", str(helper))
        result = _payload(
            image_remove_background_tool(str(source), str(root / "cutout.png"), task_id=task_id)
        )
        assert result["code"] == "unsupported_input"
        assert accept == []

    def test_no_foreground_does_not_create_the_destination(self, workspace, helper, accept, monkeypatch):
        root, task_id = workspace
        source = root / "photo.png"
        _png(source)
        destination = root / "cutout.png"
        monkeypatch.setenv("PRISM_VISION_HELPER", str(helper))
        monkeypatch.setenv("FAKE_VISION_MODE", "error")
        monkeypatch.setenv("FAKE_VISION_CODE", "no_foreground")
        monkeypatch.setenv("FAKE_VISION_EXIT", "7")
        monkeypatch.setenv("FAKE_VISION_ERROR", "No foreground subject")

        result = _payload(
            image_remove_background_tool(str(source), str(destination), task_id=task_id)
        )
        assert result["code"] == "no_foreground"
        assert not destination.exists()

    def test_png_without_alpha_is_refused(self, workspace, helper, accept, monkeypatch):
        root, task_id = workspace
        source = root / "photo.png"
        _png(source)
        destination = root / "cutout.png"
        monkeypatch.setenv("PRISM_VISION_HELPER", str(helper))
        monkeypatch.setenv("FAKE_VISION_ALPHA", "0")

        result = _payload(
            image_remove_background_tool(str(source), str(destination), task_id=task_id)
        )
        assert result["code"] == "output_without_alpha"
        assert not destination.exists()

    def test_helper_that_writes_nothing_is_an_empty_output(self, workspace, helper, accept, monkeypatch):
        root, task_id = workspace
        source = root / "photo.png"
        _png(source)
        destination = root / "cutout.png"
        monkeypatch.setenv("PRISM_VISION_HELPER", str(helper))
        monkeypatch.setenv("FAKE_VISION_MODE", "silent-success")

        result = _payload(
            image_remove_background_tool(str(source), str(destination), task_id=task_id)
        )
        assert result["code"] == "output_empty"
        assert not destination.exists()


class TestRegistration:
    def test_toolsets_and_prism_capabilities(self):
        from tools.registry import registry
        from toolsets import resolve_toolset

        assert registry.get_entry("pdf_ocr").toolset == "documents_read"
        assert registry.get_entry("image_remove_background").toolset == "prism_image_tools"
        assert "pdf_ocr" in set(resolve_toolset("documents_read"))
        assert "pdf_ocr" in set(resolve_toolset("prism_documents_read"))
        assert "image_remove_background" in set(resolve_toolset("prism_image_tools"))
        assert "image_remove_background" in set(resolve_toolset("prism_media"))

    def test_module_is_auto_discovered(self):
        from tools.registry import discover_builtin_tools

        assert "tools.prism_vision_tools" in set(discover_builtin_tools())

    def test_schemas_are_closed(self):
        from tools.registry import registry

        ocr = registry.get_entry("pdf_ocr").schema["parameters"]
        cutout = registry.get_entry("image_remove_background").schema["parameters"]
        assert ocr["additionalProperties"] is False
        assert ocr["required"] == ["input"]
        assert cutout["additionalProperties"] is False
        assert cutout["required"] == ["input", "output"]

    def test_russian_aliases_cover_ocr_and_cutout(self):
        from tools.tool_search_catalog import _RU_ALIASES

        assert _RU_ALIASES["распознать"] == "ocr"
        assert _RU_ALIASES["распознавание"] == "ocr"
        assert _RU_ALIASES["скан"] == "ocr"
        assert _RU_ALIASES["фон"] == "background"
        assert _RU_ALIASES["прозрачность"] == "transparency"
        assert _RU_ALIASES["вырезать"] == "cutout"

    def test_search_finds_both_tools(self):
        from tools.registry import registry
        from tools.tool_search_catalog import build_catalog, search_catalog

        catalog = build_catalog(
            registry.get_definitions(
                set(registry.get_tool_names_for_toolset("documents_read"))
                | set(registry.get_tool_names_for_toolset("prism_image_tools"))
            )
        )
        ocr_hits = [entry.name for entry in search_catalog(catalog, "распознать текст", limit=5)]
        cutout_hits = [entry.name for entry in search_catalog(catalog, "убрать фон", limit=5)]
        assert "pdf_ocr" in ocr_hits
        assert "image_remove_background" in cutout_hits
