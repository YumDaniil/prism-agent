"""Smoke test for the real PrismVision helper on real macOS-generated files.

The helper is compiled with ``swiftc`` (the same command ``build_bundle.py``
uses), then exercised end to end:

* a PDF produced by ``cupsfilter`` from plain text, OCRed directly (the helper
  rasterises pages itself at 200 DPI);
* a PNG produced by ``qlmanage`` from that PDF, OCRed as an image;
* a 512×512 photo-like clip produced by ``ffmpeg`` (a red square on white),
  cut out and verified through ``sips`` for alpha and size.

Skipped when the toolchain or the system renderers are unavailable, never faked.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

from tools import prism_action_approval as approval_gate
from tools.prism_vision_tools import image_remove_background_tool, pdf_ocr_tool
from tools.prism_workspace import clear_workspace_scope, register_workspace_scope

SWIFTC = shutil.which("swiftc")
CUPSFILTER = shutil.which("cupsfilter") or "/usr/sbin/cupsfilter"
QLMANAGE = shutil.which("qlmanage") or "/usr/bin/qlmanage"
FFMPEG = shutil.which("ffmpeg")
SIPS = shutil.which("sips") or "/usr/bin/sips"

pytestmark = [
    pytest.mark.macos_only,
    pytest.mark.skipif(not SWIFTC, reason="swiftc is required to build PrismVision"),
    pytest.mark.skipif(
        not (FFMPEG and Path(CUPSFILTER).is_file() and Path(QLMANAGE).is_file() and Path(SIPS).is_file()),
        reason="ffmpeg, cupsfilter, qlmanage and sips are required for the smoke fixtures",
    ),
]

HELPER_SOURCE = (
    Path(__file__).resolve().parents[2] / "apps" / "macos" / "Sources" / "PrismVision" / "main.swift"
)
TEXT = "PRISM OCR TEST 12345"
RUSSIAN = "ПРИВЕТ МИР"


def _payload(raw: str) -> dict:
    value = json.loads(raw)
    assert isinstance(value, dict)
    return value


def _first_pdf(directory: Path) -> Path:
    """One-page PDF with the shared OCR text, produced where the test needs it."""
    text = directory / "first.txt"
    text.write_text(f"{TEXT}\n", encoding="utf-8")
    target = directory / "first.pdf"
    with target.open("wb") as handle:
        proc = subprocess.run(
            [CUPSFILTER, str(text)], stdout=handle, stderr=subprocess.PIPE, timeout=120
        )
    assert proc.returncode == 0, proc.stderr.decode("utf-8", "replace")[-2000:]
    return target


@pytest.fixture(scope="module")
def helper(tmp_path_factory) -> Path:
    build = tmp_path_factory.mktemp("prism-vision-helper")
    binary = build / "PrismVision"
    proc = subprocess.run(
        [SWIFTC, "-O", "-o", str(binary), str(HELPER_SOURCE)],
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert proc.returncode == 0, proc.stderr[-4000:]
    assert binary.is_file() and binary.stat().st_size > 0
    return binary


@pytest.fixture(scope="module")
def fixtures(tmp_path_factory, helper) -> dict[str, Path]:
    root = tmp_path_factory.mktemp("prism-vision-fixtures")
    text = root / "ocr.txt"
    text.write_text(f"{TEXT}\n{RUSSIAN} 12345\nHello world\n", encoding="utf-8")

    with (root / "ocr.pdf").open("wb") as handle:
        proc = subprocess.run([CUPSFILTER, str(text)], stdout=handle, stderr=subprocess.PIPE, timeout=120)
    pdf = root / "ocr.pdf"
    assert proc.returncode == 0, proc.stderr.decode("utf-8", "replace")[-2000:]
    assert pdf.read_bytes()[:5] == b"%PDF-"

    preview_dir = root / "preview"
    preview_dir.mkdir()
    subprocess.run(
        [QLMANAGE, "-t", "-s", "1600", "-o", str(preview_dir), str(pdf)],
        capture_output=True,
        timeout=120,
        check=False,
    )
    previews = list(preview_dir.glob("*.png"))
    assert previews, "qlmanage did not render the PDF preview"

    subject = root / "subject.png"
    proc = subprocess.run(
        [
            FFMPEG, "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
            "-f", "lavfi", "-i", "color=c=white:s=512x512",
            "-vf", "drawbox=x=128:y=128:w=256:h=256:color=red@1:t=fill",
            "-frames:v", "1", str(subject),
        ],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr[-2000:]
    assert subject.is_file() and subject.stat().st_size > 0

    return {"pdf": pdf, "png": previews[0], "subject": subject}


@pytest.fixture(scope="module", autouse=True)
def _use_real_helper(helper, fixtures):
    previous = os.environ.get("PRISM_VISION_HELPER")
    os.environ["PRISM_VISION_HELPER"] = str(helper)
    try:
        yield
    finally:
        if previous is None:
            os.environ.pop("PRISM_VISION_HELPER", None)
        else:
            os.environ["PRISM_VISION_HELPER"] = previous


@pytest.fixture(scope="module")
def workspace(tmp_path_factory, fixtures):
    root = tmp_path_factory.mktemp("prism-vision-workspace")
    shutil.copy2(fixtures["pdf"], root / "ocr.pdf")
    shutil.copy2(fixtures["png"], root / "preview.png")
    shutil.copy2(fixtures["subject"], root / "subject.png")
    task_id = f"prism-vision-smoke-{uuid.uuid4().hex[:10]}"
    register_workspace_scope(task_id, root)
    try:
        yield root, task_id
    finally:
        clear_workspace_scope(task_id)


@pytest.fixture
def accept(monkeypatch):
    monkeypatch.setattr(
        approval_gate, "request_prism_action_approval_outcome", lambda *a, **k: (None, False)
    )


class TestOcrSmoke:
    def test_pdf_pages_are_rendered_and_read(self, workspace):
        root, task_id = workspace
        result = _payload(pdf_ocr_tool(str(root / "ocr.pdf"), task_id=task_id))
        assert result["ok"] is True, result
        assert result["kind"] == "pdf"
        assert result["pages_processed"] == 1
        page = result["pages"][0]
        assert page["width"] > 1000, "200 DPI rasterisation expected, not 72 DPI"
        assert TEXT.split()[0] in page["text"]
        assert "12345" in page["text"]
        assert RUSSIAN in page["text"].upper()
        assert page["lines"], "Vision returned no line boxes"
        first = page["lines"][0]
        assert 0 <= first["box"]["x"] < page["width"]
        assert 0 <= first["box"]["y"] < page["height"]
        assert first["box"]["width"] > 0 and first["box"]["height"] > 0
        assert 0.0 <= first["confidence"] <= 1.0

    def test_png_is_read_as_a_single_page_image(self, workspace):
        root, task_id = workspace
        result = _payload(pdf_ocr_tool(str(root / "preview.png"), task_id=task_id))
        assert result["ok"] is True, result
        assert result["kind"] == "image"
        assert result["pages"][0]["page"] == 1
        assert "PRISM" in result["text"].upper()

    def test_box_limits_recognition_to_the_region(self, workspace):
        root, task_id = workspace
        full = _payload(pdf_ocr_tool(str(root / "ocr.pdf"), task_id=task_id))
        line = next(
            item for item in full["pages"][0]["lines"] if "PRISM" in item["text"].upper()
        )["box"]
        box = [max(0, line["x"] - 10), max(0, line["y"] - 10), line["width"] + 20, line["height"] + 20]

        result = _payload(
            pdf_ocr_tool(str(root / "ocr.pdf"), pages=1, boxes=[box], task_id=task_id)
        )
        assert result["ok"] is True, result
        page = result["pages"][0]
        assert page["regions"], "a box call must report the recognised region"
        assert "PRISM" in page["regions"][0]["text"].upper()
        assert len(page["lines"]) == len(page["regions"][0]["lines"])

    def test_page_selection_reads_only_the_requested_page(self, tmp_path):
        pypdf = pytest.importorskip("pypdf", reason="pypdf builds the two-page fixture")
        second_text = tmp_path / "second.txt"
        second_text.write_text("SECOND PAGE 67890\n", encoding="utf-8")
        second_pdf = tmp_path / "second.pdf"
        with second_pdf.open("wb") as handle:
            proc = subprocess.run(
                [CUPSFILTER, str(second_text)], stdout=handle, stderr=subprocess.PIPE, timeout=120
            )
        assert proc.returncode == 0, proc.stderr.decode("utf-8", "replace")[-2000:]

        writer = pypdf.PdfWriter()
        writer.append(str(_first_pdf(tmp_path)))
        writer.append(str(second_pdf))
        merged = tmp_path / "two-pages.pdf"
        with merged.open("wb") as handle:
            writer.write(handle)

        task_id = f"prism-vision-pages-{uuid.uuid4().hex[:10]}"
        register_workspace_scope(task_id, tmp_path)
        try:
            result = _payload(pdf_ocr_tool(str(merged), pages=2, task_id=task_id))
        finally:
            clear_workspace_scope(task_id)

        assert result["ok"] is True, result
        assert result["page_count"] == 2
        assert result["pages_processed"] == 1
        assert result["pages"][0]["page"] == 2
        assert "67890" in result["text"]
        assert TEXT.split()[0] not in result["text"]

    def test_unsupported_language_is_reported_by_the_helper(self, workspace):
        root, task_id = workspace
        result = _payload(
            pdf_ocr_tool(str(root / "ocr.pdf"), languages=["xx-XX"], task_id=task_id)
        )
        assert result["code"] == "unsupported_language"
        assert "xx-XX" in result["error"] or "xx-XX" in result.get("detail", "")


class TestCutoutSmoke:
    def test_synthetic_subject_becomes_a_transparent_png(self, workspace, accept):
        root, task_id = workspace
        destination = root / "subject-cutout.png"
        result = _payload(
            image_remove_background_tool(
                str(root / "subject.png"), str(destination), task_id=task_id
            )
        )
        assert result["ok"] is True, result
        assert destination.is_file()
        assert result["verification"]["has_alpha"] is True
        assert result["width"] == 512 and result["height"] == 512
        assert result["instances"] >= 1
        # The red square covers 25% of the canvas; the mask must be a real region,
        # not a full-frame or empty cutout.
        assert 0.1 <= float(result["subject_coverage"]) <= 0.9

        probe = subprocess.run(
            [SIPS, "-g", "hasAlpha", "-g", "pixelWidth", "-g", "pixelHeight", str(destination)],
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert "hasAlpha: yes" in probe.stdout
        assert "pixelWidth: 512" in probe.stdout
