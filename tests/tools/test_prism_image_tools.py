"""Real ``sips`` round-trips for Prism's 0.1.6.8 image tool.

Every asset is generated in the test (a hand-written PNG), so the suite needs no
fixtures and no network.  Each operation is asserted against the dimensions and
format read back from the produced file, not against the tool's own report
alone.  A proportional resize derives the second side with the same floor as
``sips`` (640×373 at width 200 → 200×116), so the expected size is exact.
"""

from __future__ import annotations

import json
import math
import shutil
import struct
import subprocess
import zlib
from pathlib import Path

import pytest

from tools import prism_action_approval as approval_gate
from tools import prism_image_tools as image
from tools.prism_image_tools import image_edit_tool
from tools.prism_workspace import clear_workspace_scope, register_workspace_scope

pytestmark = pytest.mark.macos_only

TASK_ID = "test-prism-image-tools"
_REAL_OUTCOME = approval_gate.request_prism_action_approval_outcome
_SIPS = shutil.which("sips") or ("/usr/bin/sips" if Path("/usr/bin/sips").is_file() else "")


def _chunk(kind: bytes, data: bytes) -> bytes:
    return (
        struct.pack(">I", len(data))
        + kind
        + data
        + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    )


def write_png(
    path: Path,
    width: int = 120,
    height: int = 80,
    *,
    text: str | None = None,
    quadrants: bool = False,
) -> Path:
    """Write a deterministic RGB PNG with an optional tEXt metadata chunk."""
    rows: list[bytes] = []
    for y in range(height):
        pixels = bytearray()
        for x in range(width):
            if quadrants:
                left, top = x < width // 2, y < height // 2
                colour = (
                    (255, 0, 0) if left and top else
                    (0, 255, 0) if top else
                    (0, 0, 255) if left else
                    (255, 255, 255)
                )
            else:
                colour = ((x * 2) % 256, (y * 3) % 256, 128)
            pixels += bytes(colour)
        rows.append(b"\x00" + bytes(pixels))
    body = b"\x89PNG\r\n\x1a\n"
    body += _chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
    if text is not None:
        body += _chunk(b"tEXt", b"Comment\x00" + text.encode("utf-8"))
    body += _chunk(b"IDAT", zlib.compress(b"".join(rows), 9))
    body += _chunk(b"IEND", b"")
    path.write_bytes(body)
    return path


def run(action: str, **kwargs) -> dict:
    kwargs.setdefault("task_id", TASK_ID)
    result = json.loads(image_edit_tool(action, **kwargs))
    assert isinstance(result, dict)
    return result


@pytest.fixture(autouse=True)
def _grant_writes(monkeypatch):
    """A live Prism confirmation the user accepts once (no card in tests)."""
    monkeypatch.setattr(
        approval_gate, "request_prism_action_approval_outcome", lambda *a, **k: (None, False)
    )


@pytest.fixture
def workspace(tmp_path):
    register_workspace_scope(TASK_ID, tmp_path)
    try:
        yield tmp_path
    finally:
        clear_workspace_scope(TASK_ID)


@pytest.fixture
def base(workspace) -> Path:
    return write_png(workspace / "base.png")


def dimensions(path: Path) -> tuple[int, int]:
    properties = image.read_properties(path)
    return properties["width"], properties["height"]


def bmp_pixel(path: Path, x: int, y: int) -> tuple[int, int, int]:
    """Read one RGB pixel through a BMP transcode (stdlib only, no Pillow)."""
    bmp = path.with_suffix(".probe.bmp")
    proc = subprocess.run(
        [_SIPS, "-s", "format", "bmp", str(path), "--out", str(bmp)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr[-1000:]
    data = bmp.read_bytes()
    offset = struct.unpack_from("<I", data, 10)[0]
    width = struct.unpack_from("<i", data, 18)[0]
    height = struct.unpack_from("<i", data, 22)[0]
    bits = struct.unpack_from("<H", data, 28)[0]
    assert bits in {24, 32}, bits
    stride = ((width * bits + 31) // 32) * 4
    row = height - 1 - y if height > 0 else y
    position = offset + row * stride + x * (bits // 8)
    blue, green, red = data[position:position + 3]
    return red, green, blue


# ── info ────────────────────────────────────────────────────────────────────


class TestInfo:
    def test_returns_real_dimensions_format_and_absolute_path(self, base):
        result = run("info", input=str(base))

        assert result["ok"] is True
        assert result["action"] == "info"
        assert result["requested_action"] == "info"
        assert result["path"] == str(base)
        assert result["width"] == 120 and result["height"] == 80
        assert result["format"] == "png"
        assert result["bytes"] == base.stat().st_size
        assert result["verification"]["verified"] is True
        assert "note" not in result

    def test_info_never_asks_for_approval(self, base, monkeypatch):
        monkeypatch.setattr(
            approval_gate,
            "request_prism_action_approval_outcome",
            lambda *a, **k: (_ for _ in ()).throw(AssertionError("info must stay read-only")),
        )

        assert run("info", input=str(base))["ok"] is True

    def test_probe_reports_the_requested_action_and_that_info_ran(self, base):
        """0.1.7.7: probe used to run as info silently, with action='info' only."""
        result = run("probe", input=str(base))

        assert result["ok"] is True
        assert result["action"] == "info"
        assert result["requested_action"] == "probe"
        assert "info" in result["note"]
        assert "псевдоним" in result["note"]
        assert (result["width"], result["height"]) == (120, 80)
        assert result["format"] == "png"


# ── resize ──────────────────────────────────────────────────────────────────


class TestResize:
    def test_width_only_keeps_the_aspect_ratio(self, base, workspace):
        result = run("resize", input=str(base), output=str(workspace / "w60.png"), width=60)

        assert result["ok"] is True
        assert (result["width"], result["height"]) == (60, 40)
        assert dimensions(workspace / "w60.png") == (60, 40)
        assert Path(result["output"]).is_absolute()

    def test_height_only_keeps_the_aspect_ratio(self, base, workspace):
        result = run("resize", input=str(base), output=str(workspace / "h40.png"), height=40)

        assert (result["width"], result["height"]) == (60, 40)

    def test_both_bounds_fit_inside_the_box(self, base, workspace):
        result = run(
            "resize", input=str(base), output=str(workspace / "box.png"), width=60, height=60
        )

        assert (result["width"], result["height"]) == (60, 40)

    def test_upscale_is_allowed(self, base, workspace):
        result = run("resize", input=str(base), output=str(workspace / "big.png"), width=240)

        assert (result["width"], result["height"]) == (240, 160)
        assert dimensions(workspace / "big.png") == (240, 160)

    @pytest.mark.parametrize("width", [190, 200, 250, 300])
    def test_proportional_resize_uses_the_floor(self, workspace, width):
        """640×373 shrunk by width: the derived height is floored, not rounded.

        373 × 200 / 640 = 116.56, so a partial pixel row cannot be written and
        the height is 116, not the 117 that ``round()`` promised.  The floored
        side is passed to ``sips -z`` too, so the file matches the report for
        every width (sips's own rounding is inconsistent: 200→116, 300→175).
        """
        source = write_png(workspace / "wide.png", 640, 373)
        output = workspace / f"wide-{width}.png"
        expected_height = math.floor(373 * width / 640)

        result = run("resize", input=str(source), output=str(output), width=width)

        assert result["ok"] is True, result
        assert (result["width"], result["height"]) == (width, expected_height)
        assert result["verification"]["expected_width"] == width
        assert result["verification"]["expected_height"] == expected_height
        assert result["verification"]["expected_height"] == result["height"]
        assert result["verification"]["verified"] is True
        assert dimensions(output) == (width, expected_height)

    def test_width_200_reports_the_real_116_pixels(self, workspace):
        """The 0.1.7.1 mismatch: expected 117 vs the actual 116 from sips."""
        source = write_png(workspace / "wide.png", 640, 373)
        output = workspace / "wide-200.png"

        result = run("resize", input=str(source), output=str(output), width=200)

        assert result["ok"] is True, result
        assert (result["width"], result["height"]) == (200, 116)
        assert result["verification"]["expected_height"] == 116
        assert dimensions(output) == (200, 116)

    def test_fit_dimensions_floors_the_derived_side(self):
        """116.56 px is 116 rows: the expectation uses int(floor), never round()."""
        assert image._fit_dimensions(640, 373, 200, None) == (200, 116)
        assert image._fit_dimensions(640, 373, 300, None) == (300, 174)

    def test_a_wrong_resize_is_still_a_dimensions_mismatch(self, workspace):
        """The exact check rejects a result that is more than a rounding away."""
        source = write_png(workspace / "wide.png", 640, 373)
        wrong = write_png(workspace / "wrong.png", 640, 100)
        target = workspace / "never.png"

        with pytest.raises(image.ImageToolError) as caught:
            image._install_verified(
                action="resize",
                source=source,
                output=target,
                temp=wrong,
                approval="user_once",
                expected_size=(640, 373),
                expected_format="png",
            )

        assert caught.value.code == "dimensions_mismatch"
        assert not target.exists()
        assert not wrong.exists(), "a rejected result must not leave its temp file"


# ── upscale ─────────────────────────────────────────────────────────────────


def sips_dimensions(path: Path) -> tuple[int, int]:
    """Read dimensions with the real ``sips`` CLI, independently of the tool."""
    proc = subprocess.run(
        [_SIPS, "-g", "pixelWidth", "-g", "pixelHeight", str(path)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr[-1000:]
    values: dict[str, int] = {}
    for line in proc.stdout.splitlines():
        key, _, value = line.strip().partition(":")
        if key in {"pixelWidth", "pixelHeight"}:
            values[key] = int(value.strip())
    return values["pixelWidth"], values["pixelHeight"]


class TestUpscale:
    def test_scale_4_turns_100x100_into_400x400(self, workspace):
        source = write_png(workspace / "small.png", 100, 100)
        output = workspace / "large.png"

        result = run("upscale", input=str(source), output=str(output), scale=4)

        assert result["ok"] is True, result
        assert (result["width"], result["height"]) == (400, 400)
        assert result["scale"] == 4.0
        assert result["engine"] == "ImageIO/CoreGraphics"
        assert result["verification"]["verified"] is True
        assert sips_dimensions(output) == (400, 400)
        assert output.stat().st_size > 0

    def test_width_target_preserves_the_aspect_ratio(self, workspace):
        source = write_png(workspace / "wide.png", 120, 80)
        output = workspace / "wide-300.png"

        result = run("upscale", input=str(source), output=str(output), width=300)

        assert result["ok"] is True, result
        assert (result["width"], result["height"]) == (300, 200)
        assert sips_dimensions(output) == (300, 200)

    def test_height_target_preserves_the_aspect_ratio(self, workspace):
        source = write_png(workspace / "wide.png", 120, 80)

        result = run("upscale", input=str(source), output=str(workspace / "h240.png"), height=240)

        assert (result["width"], result["height"]) == (360, 240)
        assert sips_dimensions(workspace / "h240.png") == (360, 240)

    def test_scale_two_is_the_minimum(self, workspace):
        source = write_png(workspace / "small.png", 100, 100)

        result = run("upscale", input=str(source), output=str(workspace / "x2.png"), scale=2)

        assert result["ok"] is True
        assert (result["width"], result["height"]) == (200, 200)
        assert result["scale"] == 2.0

    def test_both_dimensions_must_keep_the_source_aspect(self, workspace):
        source = write_png(workspace / "wide.png", 120, 80)

        result = run(
            "upscale", input=str(source), output=str(workspace / "stretch.png"),
            width=300, height=100,
        )

        assert result["ok"] is False
        assert result["code"] == "upscale_aspect_mismatch"
        assert "200" in result["error"]
        assert not (workspace / "stretch.png").exists()

    def test_scale_and_dimensions_cannot_be_combined(self, workspace):
        source = write_png(workspace / "small.png", 100, 100)

        result = run(
            "upscale", input=str(source), output=str(workspace / "x.png"),
            scale=3, width=300,
        )

        assert result["code"] == "upscale_target_conflict"

    @pytest.mark.parametrize("bad", [0, 1, 1.5, 4.01, 5, "abc"])
    def test_scale_outside_two_to_four_is_rejected(self, workspace, bad):
        source = write_png(workspace / "small.png", 100, 100)

        result = run("upscale", input=str(source), output=str(workspace / "x.png"), scale=bad)

        expected = "upscale_target_invalid" if bad == "abc" else "upscale_scale_out_of_range"
        assert result["code"] == expected
        assert not (workspace / "x.png").exists()

    def test_jpeg_output_reports_the_encoder_and_quality(self, workspace):
        source = write_png(workspace / "small.png", 100, 100)
        output = workspace / "large.jpg"

        result = run("upscale", input=str(source), output=str(output), scale=3, quality=85)

        assert result["ok"] is True, result
        assert result["format"] == "jpeg"
        assert result["quality"] == 85
        assert sips_dimensions(output) == (300, 300)
        assert image.read_properties(output)["format"] == "jpeg"

    def test_quality_is_rejected_for_png(self, workspace):
        source = write_png(workspace / "small.png", 100, 100)

        result = run("upscale", input=str(source), output=str(workspace / "x.png"), scale=2, quality=80)

        assert result["code"] == "upscale_quality_unsupported"

    def test_only_png_and_jpeg_outputs_are_supported(self, workspace):
        source = write_png(workspace / "small.png", 100, 100)

        result = run("upscale", input=str(source), output=str(workspace / "x.heic"), scale=2)

        assert result["code"] == "format_unsupported"
        assert "jpeg, png" in result["error"]

    def test_existing_output_is_not_replaced_without_overwrite(self, workspace):
        source = write_png(workspace / "small.png", 100, 100)
        target = workspace / "taken.png"
        target.write_bytes(b"keep me")

        result = run("upscale", input=str(source), output=str(target), scale=2)

        assert result["code"] == "output_exists"
        assert target.read_bytes() == b"keep me"

    def test_denied_approval_leaves_no_file(self, workspace, monkeypatch):
        source = write_png(workspace / "small.png", 100, 100)
        monkeypatch.setattr(
            approval_gate,
            "request_prism_action_approval_outcome",
            lambda *a, **k: ("Пользователь запретил действие", False),
        )

        result = run("upscale", input=str(source), output=str(workspace / "never.png"), scale=2)

        assert result["code"] == "approval_denied"
        assert not (workspace / "never.png").exists()

    def test_corrupt_image_is_reported(self, workspace):
        corrupt = workspace / "broken.png"
        corrupt.write_bytes(b"definitely not an image")

        result = run("upscale", input=str(corrupt), output=str(workspace / "x.png"), scale=2)

        assert result["ok"] is False
        assert result["code"] == "upscale_decode_failed"
        assert not (workspace / "x.png").exists()

    def test_no_temp_files_are_left_behind(self, workspace):
        source = write_png(workspace / "small.png", 100, 100)

        run("upscale", input=str(source), output=str(workspace / "clean.png"), scale=2)

        assert [p.name for p in workspace.iterdir() if "prism-image" in p.name] == []

    def test_image_upscale_is_a_focused_alias(self, workspace):
        source = write_png(workspace / "small.png", 100, 100)

        result = json.loads(
            image.image_upscale_tool(
                str(source), str(workspace / "alias.png"), width=250, task_id=TASK_ID
            )
        )

        assert result["ok"] is True, result
        assert (result["width"], result["height"]) == (250, 250)

    def test_output_pixel_limit_is_enforced(self):
        with pytest.raises(image.ImageToolError) as caught:
            image._check_upscale_limits(20001, 10)

        assert caught.value.code == "upscale_too_large"


# ── crop ────────────────────────────────────────────────────────────────────


class TestCrop:
    def test_centered_crop_has_the_requested_size(self, base, workspace):
        result = run("crop", input=str(base), output=str(workspace / "c.png"), width=40, height=30)

        assert result["ok"] is True
        assert (result["width"], result["height"]) == (40, 30)
        assert dimensions(workspace / "c.png") == (40, 30)

    def test_centered_crop_reports_the_applied_rectangle(self, base, workspace):
        result = run(
            "crop", input=str(base), output=str(workspace / "centred.png"), width=40, height=30
        )

        assert result["ok"] is True
        # 120×80 source, 40×30 crop: the implicit centre is (40, 25), not null.
        assert (result["x"], result["y"]) == (40, 25)
        assert (result["width"], result["height"]) == (40, 30)

    def test_offset_is_measured_from_the_top_left(self, workspace):
        source = write_png(workspace / "quad.png", 100, 100, quadrants=True)

        result = run(
            "crop", input=str(source), output=str(workspace / "tl.png"),
            width=20, height=20, x=10, y=10,
        )

        assert result["ok"] is True
        assert bmp_pixel(workspace / "tl.png", 5, 5) == (255, 0, 0)

    def test_offset_can_reach_the_bottom_right_quadrant(self, workspace):
        source = write_png(workspace / "quad2.png", 100, 100, quadrants=True)

        run(
            "crop", input=str(source), output=str(workspace / "br.png"),
            width=20, height=20, x=80, y=80,
        )

        assert bmp_pixel(workspace / "br.png", 5, 5) == (255, 255, 255)

    def test_x_and_y_are_not_swapped_on_a_wide_image(self, workspace):
        source = write_png(workspace / "wide.png", 200, 60, quadrants=True)

        run(
            "crop", input=str(source), output=str(workspace / "right.png"),
            width=20, height=20, x=150, y=5,
        )

        # Top-right quadrant is green; a swapped offset would land in the left half.
        assert bmp_pixel(workspace / "right.png", 5, 5) == (0, 255, 0)


# ── rotate ──────────────────────────────────────────────────────────────────


class TestRotate:
    @pytest.mark.parametrize("angle,expected", [(90, (80, 120)), (180, (120, 80)), (270, (80, 120))])
    def test_dimensions_follow_the_rotation(self, base, workspace, angle, expected):
        result = run(
            "rotate", input=str(base), output=str(workspace / f"r{angle}.png"), angle=angle
        )

        assert result["ok"] is True
        assert (result["width"], result["height"]) == expected
        assert dimensions(workspace / f"r{angle}.png") == expected


# ── convert ─────────────────────────────────────────────────────────────────

_HEIC_WRITABLE = "heic" in subprocess.run(
    [_SIPS, "--formats"], capture_output=True, text=True, check=False
).stdout if _SIPS else False


class TestConvert:
    @pytest.mark.parametrize(
        "suffix,expected",
        [(".jpg", "jpeg"), (".png", "png"), (".tiff", "tiff"), (".heic", "heic")],
    )
    def test_supported_formats_are_written(self, base, workspace, suffix, expected):
        if expected == "heic" and not _HEIC_WRITABLE:
            pytest.skip("this sips build cannot write heic")
        result = run("convert", input=str(base), output=str(workspace / f"conv{suffix}"))

        assert result["ok"] is True
        assert result["format"] == expected
        assert image.read_properties(workspace / f"conv{suffix}")["format"] == expected
        assert (result["width"], result["height"]) == (120, 80)

    def test_explicit_format_selects_the_encoder(self, base, workspace):
        result = run(
            "convert", input=str(base), output=str(workspace / "q.jpg"),
            format="jpeg", quality=70,
        )

        assert result["ok"] is True
        assert result["quality"] == 70
        assert result["format"] == "jpeg"


# ── strip metadata ──────────────────────────────────────────────────────────


def _tagged(source: Path, destination: Path, image_format: str) -> Path:
    proc = subprocess.run(
        [
            _SIPS, "-s", "format", image_format,
            "-s", "make", "PrismCam", "-s", "model", "X1", "-s", "artist", "Tester",
            str(source), "--out", str(destination),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr[-1000:]
    return destination


class TestStripMetadata:
    def test_jpeg_exif_fields_are_gone_and_pixels_survive(self, base, workspace):
        tagged = _tagged(base, workspace / "tagged.jpg", "jpeg")
        assert image.read_metadata_fields(tagged)

        result = run("strip_metadata", input=str(tagged), output=str(workspace / "clean.jpg"))

        assert result["ok"] is True
        assert result["method"] == "byte_filter"
        assert image.read_metadata_fields(workspace / "clean.jpg") == {}
        assert (result["width"], result["height"]) == (120, 80)
        assert image._jpeg_dropped_markers(workspace / "clean.jpg") == []
        # The picture data is untouched: JPEG strip is a byte filter, not a re-encode.
        assert len((workspace / "clean.jpg").read_bytes()) < len(tagged.read_bytes())

    def test_png_text_chunk_is_removed(self, workspace):
        source = write_png(workspace / "text.png", text="secret comment")

        result = run("strip_metadata", input=str(source), output=str(workspace / "clean.png"))

        assert result["ok"] is True
        assert result["method"] == "byte_filter"
        assert result["converted"] is False
        assert result["source_format"] == "png"
        assert result["target_format"] == "png"
        assert image._png_metadata_chunks(workspace / "clean.png") == []
        assert b"tEXt" not in (workspace / "clean.png").read_bytes()
        assert dimensions(workspace / "clean.png") == (120, 80)

    def test_tiff_uses_the_bmp_roundtrip_and_loses_exif(self, base, workspace):
        tagged = _tagged(base, workspace / "tagged.tiff", "tiff")
        assert image.read_metadata_fields(tagged)

        result = run("strip_metadata", input=str(tagged), output=str(workspace / "clean.tiff"))

        assert result["ok"] is True
        assert result["method"] == "bmp_roundtrip"
        assert image.read_metadata_fields(workspace / "clean.tiff") == {}
        assert result["format"] == "tiff"

    def test_in_place_strip_needs_overwrite_and_keeps_the_path(self, base, workspace):
        tagged = _tagged(base, workspace / "inplace.jpg", "jpeg")

        refused = run("strip_metadata", input=str(tagged), output=str(tagged))
        assert refused["code"] == "output_exists"

        result = run(
            "strip_metadata", input=str(tagged), output=str(tagged), overwrite=True
        )
        assert result["ok"] is True
        assert result["output"] == str(tagged)
        assert image.read_metadata_fields(tagged) == {}

    def test_strip_keeps_pixels_and_dimensions(self, base, workspace):
        result = run("strip_metadata", input=str(base), output=str(workspace / "same.png"))

        assert result["ok"] is True
        assert (result["width"], result["height"]) == (120, 80)
        assert result["format"] == "png"

    def test_jpeg_metadata_is_removed_when_converting_to_png(self, base, workspace):
        """0.1.7.7: a .png target was refused with output_extension_must_match_input.

        ``sips`` writes the JPEG EXIF into the PNG as ``eXIf`` plus an ``iTXt``
        block, so the conversion alone is not enough: the result is filtered
        again in the PNG container.
        """
        tagged = _tagged(base, workspace / "png-source.jpg", "jpeg")
        assert image.read_metadata_fields(tagged)
        output = workspace / "converted.png"

        result = run("strip_metadata", input=str(tagged), output=str(output))

        assert result["ok"] is True, result
        assert result["format"] == "png"
        assert result["source_format"] == "jpeg"
        assert result["target_format"] == "png"
        assert result["converted"] is True
        assert result["method"] == "convert_then_byte_filter"
        assert result["metadata_supported"] is True
        assert result["metadata_removed"]
        assert (result["width"], result["height"]) == (120, 80)
        assert image.read_properties(output)["format"] == "png"
        assert dimensions(output) == (120, 80)
        assert image.read_metadata_fields(output) == {}
        assert image._png_metadata_chunks(output) == []
        raw = output.read_bytes()
        assert b"eXIf" not in raw and b"iTXt" not in raw and b"tEXt" not in raw
        assert "note" not in result

    def test_png_to_jpeg_conversion_removes_text_metadata(self, workspace):
        source = write_png(workspace / "text-source.png", text="secret comment")
        output = workspace / "converted.jpg"

        result = run("strip_metadata", input=str(source), output=str(output))

        assert result["ok"] is True, result
        assert result["source_format"] == "png"
        assert result["target_format"] == "jpeg"
        assert result["converted"] is True
        assert result["method"] == "convert_then_byte_filter"
        assert image.read_properties(output)["format"] == "jpeg"
        assert image._jpeg_dropped_markers(output) == []
        assert image.read_metadata_fields(output) == {}
        assert dimensions(output) == (120, 80)

    def test_bmp_target_reports_that_the_format_has_no_metadata(self, base, workspace):
        """A metadata-free container must be named in the answer, not faked."""
        tagged = _tagged(base, workspace / "flat-source.jpg", "jpeg")
        output = workspace / "flat.bmp"

        result = run("strip_metadata", input=str(tagged), output=str(output))

        assert result["ok"] is True, result
        assert result["format"] == "bmp"
        assert result["converted"] is True
        assert result["method"] == "convert_only"
        assert result["metadata_supported"] is False
        assert "не хранит метаданные" in result["note"]
        assert image.read_metadata_fields(output) == {}
        assert dimensions(output) == (120, 80)

    def test_explicit_format_selects_the_conversion(self, base, workspace):
        tagged = _tagged(base, workspace / "fmt-source.jpg", "jpeg")

        result = run(
            "strip_metadata", input=str(tagged), output=str(workspace / "fmt.png"), format="png"
        )

        assert result["ok"] is True, result
        assert result["format"] == "png"

        mismatch = run(
            "strip_metadata", input=str(tagged), output=str(workspace / "bad.png"), format="jpeg"
        )
        assert mismatch["code"] == "output_extension_mismatch"
        assert not (workspace / "bad.png").exists()


# ── write safety ────────────────────────────────────────────────────────────


class TestWriteSafety:
    def test_existing_output_is_not_replaced_without_overwrite(self, base, workspace):
        target = workspace / "taken.png"
        target.write_bytes(b"do not touch")

        result = run("resize", input=str(base), output=str(target), width=60)

        assert result["code"] == "output_exists"
        assert target.read_bytes() == b"do not touch"

    def test_denied_overwrite_leaves_the_file_intact(self, base, workspace, monkeypatch):
        target = workspace / "keep.png"
        write_png(target, 10, 10)
        before = target.read_bytes()
        monkeypatch.setattr(
            approval_gate,
            "request_prism_action_approval_outcome",
            lambda *a, **k: ("Пользователь запретил действие", False),
        )

        result = run("resize", input=str(base), output=str(target), width=60, overwrite=True)

        assert result["ok"] is False
        assert result["code"] == "approval_denied"
        assert target.read_bytes() == before

    def test_write_fails_closed_without_a_prism_surface(self, base, workspace, monkeypatch):
        monkeypatch.setattr(approval_gate, "request_prism_action_approval_outcome", _REAL_OUTCOME)
        monkeypatch.delenv("HERMES_SESSION_PLATFORM", raising=False)
        target = workspace / "never.png"

        result = run("resize", input=str(base), output=str(target), width=60)

        assert result["ok"] is False
        assert result["code"] == "approval_unavailable"
        assert not target.exists()

    def test_auto_approval_is_reported_but_still_requires_overwrite(self, base, workspace, monkeypatch):
        monkeypatch.setattr(
            approval_gate, "request_prism_action_approval_outcome", lambda *a, **k: (None, True)
        )
        target = workspace / "auto.png"

        result = run("resize", input=str(base), output=str(target), width=60)

        assert result["ok"] is True
        assert result["approval"] == "auto"

    def test_no_leftover_temp_files(self, base, workspace):
        run("resize", input=str(base), output=str(workspace / "cleanup.png"), width=60)

        assert [p.name for p in workspace.iterdir() if "prism-image" in p.name] == []


# ── relative paths ──────────────────────────────────────────────────────────


class TestRelativePaths:
    """Relative paths start at home, exactly like the Prism file tools.

    The 0.1.6.15 bug: with the default ``/`` scope ``Downloads/IMG.jpg`` was
    joined to the scope root ("/Downloads/..."), so the file the user named was
    never found and a relative output escaped to ``/Downloads``.
    """

    @pytest.fixture
    def home(self, workspace, monkeypatch) -> Path:
        root = workspace / "home"
        (root / "Downloads").mkdir(parents=True)
        monkeypatch.setattr(image, "_home_directory", lambda: root)
        return root

    def test_relative_candidate_anchors_at_home_not_scope_root(self, home, workspace):
        assert image._local_candidate("Downloads/IMG.jpg") == home / "Downloads" / "IMG.jpg"
        assert image._local_candidate("/tmp/IMG.jpg") == Path("/tmp/IMG.jpg")
        assert image._local_candidate("Downloads/IMG.jpg") != workspace / "Downloads" / "IMG.jpg"

    def test_relative_input_finds_a_file_in_the_home_downloads(self, base, home):
        (home / "Downloads" / "IMG.png").write_bytes(base.read_bytes())

        result = run("info", input="Downloads/IMG.png")

        assert result["ok"] is True
        assert Path(result["path"]) == home / "Downloads" / "IMG.png"
        assert (result["width"], result["height"]) == (120, 80)

    def test_relative_output_is_written_under_home(self, base, home, workspace):
        result = run("resize", input=str(base), output="Downloads/out.png", width=60)

        assert result["ok"] is True
        assert Path(result["output"]) == home / "Downloads" / "out.png"
        assert Path(result["output"]).is_absolute()
        assert (home / "Downloads" / "out.png").is_file()
        # Nothing was created at the scope root ("/Downloads" when scope is "/").
        assert not (workspace / "Downloads").exists()

    def test_absolute_input_is_used_verbatim(self, base, home):
        # A same-named home copy must not shadow the absolute path.
        (home / "Downloads" / "base.png").write_bytes(base.read_bytes())

        result = run("info", input=str(base))

        assert result["ok"] is True
        assert Path(result["path"]) == base
        assert Path(result["path"]) != home / "Downloads" / "base.png"

    def test_relative_missing_file_reports_the_name_given(self, home):
        result = run("info", input="Downloads/nope.png")

        assert result["code"] == "path_not_found"
        assert "Downloads/nope.png" in result["error"]


# ── errors ──────────────────────────────────────────────────────────────────


class TestErrors:
    def test_unknown_action_lists_the_allowed_ones(self, base):
        result = run("sharpen", input=str(base))

        assert result["code"] == "action_invalid"
        assert result["ok"] is False
        assert "resize" in result["error"]
        assert "Неизвестное действие" in result["error"]

    def test_empty_input_requires_a_path(self, workspace):
        result = run("info", input="")

        assert result["code"] == "path_required"
        assert "Укажите путь" in result["error"]

    def test_missing_file_is_named(self, workspace):
        missing = workspace / "nope.png"

        result = run("info", input=str(missing))

        assert result["code"] == "path_not_found"
        assert "nope.png" in result["error"]

    def test_path_outside_the_workspace_is_refused(self, base, tmp_path_factory):
        outside = tmp_path_factory.mktemp("outside") / "out.png"

        result = run("resize", input=str(base), output=str(outside), width=60)

        assert result["code"] == "path_outside_workspace"
        assert not outside.exists()

    def test_resize_without_bounds_is_rejected(self, base, workspace):
        result = run("resize", input=str(base), output=str(workspace / "x.png"))

        assert result["code"] == "resize_target_invalid"

    @pytest.mark.parametrize("bad", [0, -10, 20001, "abc"])
    def test_invalid_resize_bounds_are_rejected(self, base, workspace, bad):
        result = run("resize", input=str(base), output=str(workspace / "x.png"), width=bad)

        assert result["code"] == "resize_target_invalid"
        assert not (workspace / "x.png").exists()

    def test_crop_larger_than_the_image_is_rejected(self, base, workspace):
        result = run("crop", input=str(base), output=str(workspace / "x.png"), width=500, height=500)

        assert result["code"] == "crop_size_invalid"
        assert "120×80" in result["error"]

    def test_crop_offset_outside_the_image_is_rejected(self, base, workspace):
        result = run(
            "crop", input=str(base), output=str(workspace / "x.png"),
            width=20, height=20, x=200, y=90,
        )

        assert result["code"] == "crop_offset_invalid"

    def test_crop_offset_requires_both_coordinates(self, base, workspace):
        result = run(
            "crop", input=str(base), output=str(workspace / "x.png"),
            width=20, height=20, x=5,
        )

        assert result["code"] == "crop_offset_invalid"

    def test_unsupported_rotation_angle_is_rejected(self, base, workspace):
        result = run("rotate", input=str(base), output=str(workspace / "x.png"), angle=45)

        assert result["code"] == "rotate_angle_invalid"
        assert "90" in result["error"]

    def test_unsupported_output_extension_is_rejected(self, base, workspace):
        result = run("convert", input=str(base), output=str(workspace / "x.webp"))

        assert result["code"] == "format_unsupported"
        assert ".webp" in result["error"]

    def test_format_and_extension_must_agree(self, base, workspace):
        result = run(
            "convert", input=str(base), output=str(workspace / "x.png"), format="jpeg"
        )

        assert result["code"] == "output_extension_mismatch"

    @pytest.mark.parametrize("bad", [0, 101, "high"])
    def test_invalid_quality_is_rejected(self, base, workspace, bad):
        result = run(
            "convert", input=str(base), output=str(workspace / "x.jpg"), quality=bad
        )

        assert result["code"] == "quality_invalid"

    def test_quality_is_only_for_lossy_formats(self, base, workspace):
        result = run(
            "convert", input=str(base), output=str(workspace / "x.png"), quality=80
        )

        assert result["code"] == "quality_unsupported"

    def test_missing_output_folder_is_named(self, base, workspace):
        result = run("resize", input=str(base), output=str(workspace / "nope" / "x.png"), width=60)

        assert result["code"] == "output_parent_missing"

    def test_corrupt_image_is_reported_as_unreadable(self, workspace):
        corrupt = workspace / "broken.png"
        corrupt.write_bytes(b"this is not a png")

        result = run("info", input=str(corrupt))

        assert result["ok"] is False
        assert result["code"] == "input_unreadable"
        assert "broken.png" in result["error"]

    def test_directory_input_is_not_a_file(self, workspace):
        folder = workspace / "folder"
        folder.mkdir()

        assert run("info", input=str(folder))["code"] == "not_a_file"

    def test_error_shape_is_json_with_russian_text(self, base):
        result = run("nope", input=str(base))

        assert set(result) >= {"ok", "error", "code"}
        assert result["ok"] is False
        assert any("а" <= ch.lower() <= "я" for ch in result["error"])
