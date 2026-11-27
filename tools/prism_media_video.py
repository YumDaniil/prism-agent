"""Prism keyless video editing on local ffmpeg.

One tool, one action per call: trim, concat, speed, crop, rotate, extract_audio,
gif, text, subtitles, probe.  Every ffmpeg call is an argv list (``shell=False``)
and every result is probed with ffprobe before it replaces the destination.

Text overlay uses ffmpeg's native ``drawtext`` when the build has it.  Homebrew's
ffmpeg on macOS ships without libfreetype, so the fallback renders the caption
with Pillow and composites it with the ``overlay`` filter — same visible result,
no external service and no API key.

Captions are measured before rendering: text that overflows at the requested
``font_size`` (default 48) is word-wrapped and the size is reduced automatically
until it fits, down to 12 pt.  Pillow (a core dependency) does the measuring for
both renderers.  The response reports the applied ``font_size`` and
``auto_fitted``; only a caption that cannot fit at 12 pt fails, with
``text_frame_overflow_min``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tools import prism_media_common as media
from tools.prism_media_common import MediaToolError
from tools.registry import registry

MAX_TEXT = 500
MAX_TEXT_LINES = 6
MIN_AUTO_FONT_SIZE = 12
_TEXT_LINE_HEIGHT = 1.28

_FONT_CANDIDATES = (
    "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/System/Library/Fonts/Supplemental/Helvetica.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
    "/Library/Fonts/Arial Unicode.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
)

_COLOR_RE = re.compile(r"^[#A-Za-z0-9@._ -]+$")


# ── shared helpers ──────────────────────────────────────────────────────────


def _require_video(metadata: dict[str, Any], path: Path) -> dict[str, Any]:
    video = metadata.get("video")
    if not video:
        raise MediaToolError("input_no_video", path=str(path))
    return video


def _display_name(path: Path) -> str:
    return path.name


def _display_size(video: dict[str, Any]) -> tuple[int, int]:
    """Decoded frame size: ffmpeg autorotates, so 90/270 swaps coded dimensions."""
    width = int(video.get("width") or 0)
    height = int(video.get("height") or 0)
    if abs(int(video.get("rotation") or 0)) % 180 == 90:
        return height, width
    return width, height


def _fps_for_filter(value: float) -> str:
    rounded = round(float(value or 25.0))
    return str(int(rounded)) if rounded >= 1 else "25"


def _video_tail(suffix: str) -> list[str]:
    return media.video_codec_args(suffix)


def _probe_only(path_text: str, task_id: str) -> str:
    path = media.resolve_input(path_text, task_id)
    metadata = media.probe_media(path)
    return media.ok_result(
        action="probe",
        input=str(path),
        metadata=media.metadata_summary(metadata),
        verification={"verified": True, "source": "ffprobe"},
    )


def _run_verified(
    *,
    action: str,
    output: Path,
    temp: Path,
    expected_duration: float | None,
    expect_video: bool = True,
    expect_audio: bool = False,
    expect_subtitle: bool = False,
    expected_dimensions: tuple[int, int] | None = None,
    duration_tolerance: float = 0.3,
    check_duration: bool = True,
    fps_applied: float | None = None,
    fps_note: str | None = None,
    extra: dict[str, Any] | None = None,
) -> str:
    """Probe the temp result, confirm it, then atomically install it."""
    try:
        metadata, verification = media.verify_result(
            temp,
            expect_video=expect_video,
            expect_audio=expect_audio,
            expect_subtitle=expect_subtitle,
            expected_duration=expected_duration,
            expected_dimensions=expected_dimensions,
            duration_tolerance=duration_tolerance,
            check_duration=check_duration,
        )
    except Exception:
        media.discard(temp)
        raise
    if fps_applied is not None:
        # GIF delays are stored in 1/100 s, so ffprobe's avg_frame_rate
        # heuristic can read 12.5 for a genuinely 12 fps animation.  The
        # nominal rate is what the filter and palette ran at; keep the raw
        # probe value next to it instead of hiding the difference.
        video_meta = metadata.get("video") or {}
        measured = video_meta.get("fps")
        if video_meta:
            video_meta["fps"] = round(float(fps_applied), 3)
        verification["fps"] = {
            "applied": round(float(fps_applied), 3),
            "probe_avg_frame_rate": measured,
        }
        if fps_note:
            verification["fps"]["note"] = fps_note
    try:
        media.finalize(temp, output)
    except OSError as exc:
        raise MediaToolError("write_failed", path=str(output), detail=str(exc)) from exc

    payload: dict[str, Any] = {
        "action": action,
        "output": str(output),
        "metadata": media.metadata_summary(metadata),
        "verification": verification,
    }
    if extra:
        payload.update(extra)
    return media.ok_result(**payload)


# ── trim ────────────────────────────────────────────────────────────────────


def _trim(
    input_text: str,
    output_text: str,
    *,
    start: Any,
    end: Any,
    duration: Any,
    overwrite: bool,
    task_id: str,
) -> str:
    source = media.resolve_input(input_text, task_id)
    output = media.resolve_output(output_text, task_id)
    media.ensure_not_input(output, [source])
    suffix = media.ensure_extension(output, media.VIDEO_FORMATS)
    media.prepare_overwrite(
        output,
        overwrite=overwrite,
        tool_name="video_edit",
        arguments={"action": "trim", "input": str(source), "output": str(output)},
        subject=f"перезапись {_display_name(output)}",
    )
    source_meta = media.probe_media(source)
    _require_video(source_meta, source)
    start_s, duration_s = media.time_window(
        start=start, end=end, duration=duration, total=float(source_meta["duration_seconds"])
    )
    temp = media.temp_output_for(output)
    argv = [
        media.ffmpeg_path(), "-hide_banner", "-nostdin", "-y",
        "-ss", f"{start_s:.6f}", "-i", str(source),
        "-t", f"{duration_s:.6f}",
        "-map", "0:v:0", "-map", "0:a:0?",
        "-sn", "-dn",
        *_video_tail(suffix),
        str(temp),
    ]
    media.run_ffmpeg_to(argv, temp)
    return _run_verified(
        action="trim",
        output=output,
        temp=temp,
        expected_duration=duration_s,
        expect_audio="audio" in source_meta,
        extra={"source": str(source), "start": round(start_s, 3), "duration": round(duration_s, 3)},
    )


# ── concat ──────────────────────────────────────────────────────────────────


def _concat(
    inputs: Any,
    output_text: str,
    *,
    overwrite: bool,
    task_id: str,
) -> str:
    sources = media.input_list(inputs, task_id=task_id)
    output = media.resolve_output(output_text, task_id)
    media.ensure_not_input(output, sources)
    suffix = media.ensure_extension(output, media.VIDEO_FORMATS)
    media.prepare_overwrite(
        output,
        overwrite=overwrite,
        tool_name="video_edit",
        arguments={"action": "concat", "inputs": [str(item) for item in sources], "output": str(output)},
        subject=f"перезапись {_display_name(output)}",
    )

    probed = [media.probe_media(item) for item in sources]
    videos = [_require_video(meta, path) for meta, path in zip(probed, sources)]
    durations = [float(meta["duration_seconds"]) for meta in probed]
    if any(duration <= 0 for duration in durations):
        raise MediaToolError("duration_unknown")

    width, height = _display_size(videos[0])
    width = width - width % 2
    height = height - height % 2
    if width <= 0 or height <= 0:
        raise MediaToolError("crop_size_invalid", video_width=videos[0]["width"], video_height=videos[0]["height"])
    fps = _fps_for_filter(float(videos[0].get("fps") or 25.0))

    has_audio = ["audio" in meta for meta in probed]
    any_audio = any(has_audio)
    all_audio = all(has_audio)

    temp = media.temp_output_for(output)
    workdir = media.make_workdir()
    try:
        argv = [media.ffmpeg_path(), "-hide_banner", "-nostdin", "-y"]
        for source in sources:
            argv += ["-i", str(source)]
        silence_indices: dict[int, int] = {}
        if any_audio and not all_audio:
            for index, present in enumerate(has_audio):
                if present:
                    continue
                silence_indices[index] = len(sources) + len(silence_indices)
                argv += [
                    "-f", "lavfi", "-t", f"{durations[index]:.6f}",
                    "-i", "anullsrc=r=48000:cl=stereo",
                ]

        chains: list[str] = []
        labels: list[str] = []
        for index in range(len(sources)):
            chains.append(
                f"[{index}:v:0]scale={width}:{height}:force_original_aspect_ratio=decrease,"
                f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={fps},format=yuv420p[v{index}]"
            )
            labels.append(f"[v{index}]")
            if any_audio:
                audio_index = index if has_audio[index] else silence_indices[index]
                chains.append(
                    f"[{audio_index}:a:0]aresample=48000,"
                    f"aformat=sample_fmts=fltp:channel_layouts=stereo[a{index}]"
                )
                labels.append(f"[a{index}]")
        concat_inputs = "".join(labels)
        if any_audio:
            chains.append(f"{concat_inputs}concat=n={len(sources)}:v=1:a=1[outv][outa]")
            maps = ["-map", "[outv]", "-map", "[outa]"]
        else:
            chains.append(f"{concat_inputs}concat=n={len(sources)}:v=1:a=0[outv]")
            maps = ["-map", "[outv]", "-an"]

        argv += [
            "-filter_complex", ";".join(chains),
            *maps,
            *_video_tail(suffix),
            str(temp),
        ]
        media.run_ffmpeg_to(argv, temp, timeout=media.DEFAULT_TIMEOUT)
    finally:
        workdir.cleanup()

    return _run_verified(
        action="concat",
        output=output,
        temp=temp,
        expected_duration=sum(durations),
        expect_audio=any_audio,
        extra={"inputs": [str(item) for item in sources], "segments": len(sources)},
    )


# ── speed ───────────────────────────────────────────────────────────────────


def _atempo_chain(factor: float) -> str:
    """Cover the whole 0.25–4 range with atempo's 0.5–100 per-instance limit."""
    remaining = factor
    parts: list[str] = []
    while remaining < 0.5:
        parts.append("atempo=0.5")
        remaining /= 0.5
    while remaining > 100.0:
        parts.append("atempo=100")
        remaining /= 100.0
    parts.append(f"atempo={remaining:.6f}")
    return ",".join(parts)


def _speed(
    input_text: str,
    output_text: str,
    *,
    factor: Any,
    overwrite: bool,
    task_id: str,
) -> str:
    source = media.resolve_input(input_text, task_id)
    output = media.resolve_output(output_text, task_id)
    media.ensure_not_input(output, [source])
    suffix = media.ensure_extension(output, media.VIDEO_FORMATS)
    speed = media.number(factor, field="factor", minimum=0.25, maximum=4.0, code="speed_factor_invalid")
    media.prepare_overwrite(
        output,
        overwrite=overwrite,
        tool_name="video_edit",
        arguments={"action": "speed", "input": str(source), "output": str(output), "factor": speed},
        subject=f"перезапись {_display_name(output)}",
    )
    source_meta = media.probe_media(source)
    _require_video(source_meta, source)
    total = float(source_meta["duration_seconds"])
    if total <= 0:
        raise MediaToolError("duration_unknown")

    temp = media.temp_output_for(output)
    has_audio = "audio" in source_meta
    if has_audio:
        filter_complex = (
            f"[0:v:0]setpts=PTS/{speed:.6f}[v];"
            f"[0:a:0]{_atempo_chain(speed)}[a]"
        )
        argv = [
            media.ffmpeg_path(), "-hide_banner", "-nostdin", "-y", "-i", str(source),
            "-filter_complex", filter_complex,
            "-map", "[v]", "-map", "[a]",
            *_video_tail(suffix), str(temp),
        ]
    else:
        argv = [
            media.ffmpeg_path(), "-hide_banner", "-nostdin", "-y", "-i", str(source),
            "-vf", f"setpts=PTS/{speed:.6f}",
            "-map", "0:v:0", "-an",
            *_video_tail(suffix), str(temp),
        ]
    media.run_ffmpeg_to(argv, temp)
    return _run_verified(
        action="speed",
        output=output,
        temp=temp,
        expected_duration=total / speed,
        expect_audio=has_audio,
        extra={"factor": speed},
    )


# ── crop ────────────────────────────────────────────────────────────────────


def _crop(
    input_text: str,
    output_text: str,
    *,
    width: Any,
    height: Any,
    x: Any,
    y: Any,
    overwrite: bool,
    task_id: str,
) -> str:
    source = media.resolve_input(input_text, task_id)
    output = media.resolve_output(output_text, task_id)
    media.ensure_not_input(output, [source])
    suffix = media.ensure_extension(output, media.VIDEO_FORMATS)
    source_meta = media.probe_media(source)
    video = _require_video(source_meta, source)
    video_width, video_height = _display_size(video)
    crop_w = media.integer(width, field="width", minimum=2, maximum=7680)
    crop_h = media.integer(height, field="height", minimum=2, maximum=4320)
    if crop_w % 2 or crop_h % 2 or crop_w > video_width or crop_h > video_height:
        raise MediaToolError(
            "crop_size_invalid",
            video_width=video_width,
            video_height=video_height,
        )
    x_value = str(int(x)) if x is not None else f"(in_w-{crop_w})/2"
    y_value = str(int(y)) if y is not None else f"(in_h-{crop_h})/2"
    if x is not None and not 0 <= int(x) <= video_width - crop_w:
        raise MediaToolError("crop_size_invalid", video_width=video_width, video_height=video_height)
    if y is not None and not 0 <= int(y) <= video_height - crop_h:
        raise MediaToolError("crop_size_invalid", video_width=video_width, video_height=video_height)

    media.prepare_overwrite(
        output,
        overwrite=overwrite,
        tool_name="video_edit",
        arguments={"action": "crop", "input": str(source), "output": str(output),
                   "width": crop_w, "height": crop_h},
        subject=f"перезапись {_display_name(output)}",
    )
    temp = media.temp_output_for(output)
    argv = [
        media.ffmpeg_path(), "-hide_banner", "-nostdin", "-y", "-i", str(source),
        "-vf", f"crop={crop_w}:{crop_h}:{x_value}:{y_value}",
        "-map", "0:v:0", "-map", "0:a:0?", "-sn", "-dn",
        *_video_tail(suffix), str(temp),
    ]
    media.run_ffmpeg_to(argv, temp)
    return _run_verified(
        action="crop",
        output=output,
        temp=temp,
        expected_duration=float(source_meta["duration_seconds"]),
        expect_audio="audio" in source_meta,
        expected_dimensions=(crop_w, crop_h),
        extra={"width": crop_w, "height": crop_h},
    )


# ── rotate ──────────────────────────────────────────────────────────────────


def _rotate(
    input_text: str,
    output_text: str,
    *,
    angle: Any,
    overwrite: bool,
    task_id: str,
) -> str:
    source = media.resolve_input(input_text, task_id)
    output = media.resolve_output(output_text, task_id)
    media.ensure_not_input(output, [source])
    suffix = media.ensure_extension(output, media.VIDEO_FORMATS)
    try:
        degrees = int(angle)
    except (TypeError, ValueError) as exc:
        raise MediaToolError("rotate_angle_invalid") from exc
    if degrees not in {90, 180, 270}:
        raise MediaToolError("rotate_angle_invalid")
    source_meta = media.probe_media(source)
    video = _require_video(source_meta, source)
    media.prepare_overwrite(
        output,
        overwrite=overwrite,
        tool_name="video_edit",
        arguments={"action": "rotate", "input": str(source), "output": str(output), "angle": degrees},
        subject=f"перезапись {_display_name(output)}",
    )
    filters = {90: "transpose=1", 180: "hflip,vflip", 270: "transpose=2"}[degrees]

    temp = media.temp_output_for(output)
    argv = [
        media.ffmpeg_path(), "-hide_banner", "-nostdin", "-y", "-i", str(source),
        "-vf", filters,
        "-map", "0:v:0", "-map", "0:a:0?", "-sn", "-dn",
        *_video_tail(suffix), str(temp),
    ]
    media.run_ffmpeg_to(argv, temp)
    width, height = _display_size(video)
    expected_size = (height, width) if degrees in {90, 270} else (width, height)
    return _run_verified(
        action="rotate",
        output=output,
        temp=temp,
        expected_duration=float(source_meta["duration_seconds"]),
        expect_audio="audio" in source_meta,
        expected_dimensions=expected_size,
        extra={"angle": degrees},
    )


# ── extract audio ───────────────────────────────────────────────────────────


def _extract_audio(
    input_text: str,
    output_text: str,
    *,
    overwrite: bool,
    task_id: str,
) -> str:
    source = media.resolve_input(input_text, task_id)
    output = media.resolve_output(output_text, task_id)
    media.ensure_not_input(output, [source])
    suffix = media.ensure_extension(output, media.AUDIO_FORMATS)
    source_meta = media.probe_media(source)
    if "audio" not in source_meta:
        raise MediaToolError("input_no_audio", path=str(source))
    media.prepare_overwrite(
        output,
        overwrite=overwrite,
        tool_name="video_edit",
        arguments={"action": "extract_audio", "input": str(source), "output": str(output)},
        subject=f"перезапись {_display_name(output)}",
    )
    temp = media.temp_output_for(output)
    argv = [
        media.ffmpeg_path(), "-hide_banner", "-nostdin", "-y", "-i", str(source),
        "-map", "0:a:0", "-vn", "-sn", "-dn",
        *media.audio_codec_args(suffix),
        str(temp),
    ]
    media.run_ffmpeg_to(argv, temp)
    return _run_verified(
        action="extract_audio",
        output=output,
        temp=temp,
        expected_duration=float(source_meta["duration_seconds"]),
        expect_video=False,
        expect_audio=True,
        extra={"source": str(source)},
    )


# ── gif ─────────────────────────────────────────────────────────────────────


def _gif(
    input_text: str,
    output_text: str,
    *,
    start: Any,
    end: Any,
    duration: Any,
    fps: Any,
    width: Any,
    height: Any,
    overwrite: bool,
    task_id: str,
) -> str:
    source = media.resolve_input(input_text, task_id)
    output = media.resolve_output(output_text, task_id)
    media.ensure_not_input(output, [source])
    media.ensure_extension(output, {".gif": {"label": "GIF"}})
    source_meta = media.probe_media(source)
    video = _require_video(source_meta, source)
    total = float(source_meta["duration_seconds"])
    start_s, duration_s = media.time_window(start=start, end=end, duration=duration, total=total)
    rate = media.integer(fps, field="fps", minimum=1, maximum=50)

    # The source frame size is the default: a GIF made from a 320×240 clip is
    # 320×240, never an upscaled 480×360.  An explicit width/height still wins,
    # and asking for only one side derives the other from the source ratio.
    source_width, source_height = _display_size(video)
    if source_width <= 0 or source_height <= 0:
        raise MediaToolError("input_no_video", path=str(source))
    if width is None and height is None:
        target_width, target_height = source_width, source_height
        sizing_rule = (
            f"width/height omitted: the GIF keeps the source frame size "
            f"({source_width}x{source_height}) and is never upscaled."
        )
    elif height is None:
        target_width = media.integer(width, field="width", minimum=32, maximum=7680)
        target_height = max(2, round(source_height * target_width / source_width))
        sizing_rule = (
            f"width={target_width} only: height follows the source ratio "
            f"({source_width}x{source_height} -> {target_width}x{target_height})."
        )
    elif width is None:
        target_height = media.integer(height, field="height", minimum=32, maximum=4320)
        target_width = max(2, round(source_width * target_height / source_height))
        sizing_rule = (
            f"height={target_height} only: width follows the source ratio "
            f"({source_width}x{source_height} -> {target_width}x{target_height})."
        )
    else:
        target_width = media.integer(width, field="width", minimum=32, maximum=7680)
        target_height = media.integer(height, field="height", minimum=32, maximum=4320)
        sizing_rule = (
            f"width and height given: the GIF is scaled to exactly "
            f"{target_width}x{target_height} (aspect ratio not preserved)."
        )
    scaled = (target_width, target_height) != (source_width, source_height)

    media.prepare_overwrite(
        output,
        overwrite=overwrite,
        tool_name="video_edit",
        arguments={"action": "gif", "input": str(source), "output": str(output),
                   "start": start_s, "duration": duration_s},
        subject=f"перезапись {_display_name(output)}",
    )

    temp = media.temp_output_for(output)
    # One fps filter feeds both branches, so the palette is built from exactly
    # the frames that are encoded; -r repeats the rate on the output side and
    # keeps the stream CFR.
    graph = (
        f"[0:v]fps={rate},scale={target_width}:{target_height}:flags=lanczos,"
        "split[s0][s1];"
        "[s0]palettegen=max_colors=256:stats_mode=diff[p];"
        "[s1][p]paletteuse=dither=bayer:bayer_scale=3"
    )
    argv = [
        media.ffmpeg_path(), "-hide_banner", "-nostdin", "-y",
        "-ss", f"{start_s:.6f}", "-t", f"{duration_s:.6f}", "-i", str(source),
        "-filter_complex", graph, "-an", "-r", str(rate), "-loop", "0",
        str(temp),
    ]
    media.run_ffmpeg_to(argv, temp)
    return _run_verified(
        action="gif",
        output=output,
        temp=temp,
        expected_duration=duration_s,
        expected_dimensions=(target_width, target_height),
        duration_tolerance=0.5,
        fps_applied=rate,
        fps_note=(
            f"GIF stores frame delays in 1/100 s; ffprobe's avg_frame_rate "
            f"heuristic can round the average for a {rate} fps GIF, while the "
            "fps filter and palette both run at the requested rate."
        ),
        extra={
            "start": round(start_s, 3),
            "source_width": source_width,
            "source_height": source_height,
            "width": target_width,
            "height": target_height,
            "scaled": scaled,
            "fps": rate,
            "applied_fps": rate,
            "sizing_rule": sizing_rule,
        },
    )


# ── text overlay ────────────────────────────────────────────────────────────


def _font_path(explicit: Any) -> Path:
    if explicit:
        candidate = Path(str(explicit)).expanduser()
        if candidate.is_file():
            return candidate
        raise MediaToolError("font_missing")
    import os

    env_font = str(os.environ.get("PRISM_MEDIA_FONT") or "").strip()
    if env_font:
        candidate = Path(env_font).expanduser()
        if candidate.is_file():
            return candidate
    for candidate in _FONT_CANDIDATES:
        path = Path(candidate)
        if path.is_file():
            return path
    raise MediaToolError("font_missing")


def _parse_color(value: Any, *, default: str) -> tuple[int, int, int, int]:
    """Parse a Pillow colour with optional ``@alpha`` (``black@0.55``)."""
    if value is None or str(value).strip() == "":
        value = default
    text = str(value).strip()
    alpha = 255
    if "@" in text:
        name, _, alpha_text = text.rpartition("@")
        try:
            alpha = int(round(float(alpha_text) * 255))
        except ValueError as exc:
            raise MediaToolError("color_invalid", color=text) from exc
        text = name.strip()
    try:
        from PIL import ImageColor
    except ImportError as exc:
        raise MediaToolError("text_renderer_missing") from exc
    try:
        rgb = ImageColor.getrgb(text)
    except ValueError as exc:
        raise MediaToolError("color_invalid", color=value) from exc
    if len(rgb) == 4:
        alpha = rgb[3]
        rgb = rgb[:3]
    return int(rgb[0]), int(rgb[1]), int(rgb[2]), max(0, min(255, alpha))


@dataclass(frozen=True)
class _FittedCaption:
    """Caption after word-wrapping and, when needed, shrinking to fit."""

    font_size: int
    requested_font_size: int
    lines: tuple[str, ...]
    line_height: int
    pad_x: int
    pad_y: int

    @property
    def auto_fitted(self) -> bool:
        return self.font_size != self.requested_font_size


def _caption_margins(width: int, height: int) -> tuple[int, int]:
    """Keep every caption off the frame edges at any resolution."""
    return max(16, width // 32), max(20, height // 24)


def _wrap_caption(draw: Any, font: Any, text: str, max_width: int) -> list[str]:
    """Greedy word wrap; a token wider than the frame is split by characters."""
    def measure(value: str) -> float:
        return float(draw.textbbox((0, 0), value or " ", font=font)[2])

    lines: list[str] = []
    for paragraph in str(text).splitlines():
        words = paragraph.split()
        if not words:
            lines.append("")
            continue
        current = ""
        for word in words:
            candidate = f"{current} {word}" if current else word
            if measure(candidate) <= max_width:
                current = candidate
                continue
            if current:
                lines.append(current)
                current = ""
            if measure(word) <= max_width:
                current = word
                continue
            piece = ""
            for character in word:
                trial = piece + character
                if piece and measure(trial) > max_width:
                    lines.append(piece)
                    piece = character
                else:
                    piece = trial
            current = piece
        if current:
            lines.append(current)
    return lines or [""]


def _fit_caption(
    *,
    text: str,
    width: int,
    height: int,
    font_path: Path,
    requested: int,
) -> _FittedCaption:
    """Largest size in ``[12, requested]`` whose wrapped lines fit the frame.

    A caption that overflows at the requested size used to fail with
    ``text_frame_overflow`` and force the caller to retry by hand.  The frame is
    measured with Pillow (the same font file ffmpeg's drawtext uses), words are
    wrapped, and the size drops one point at a time until it fits.  Only when
    even 12 pt cannot fit does the call fail.
    """
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError as exc:
        raise MediaToolError("text_renderer_missing") from exc
    floor = MIN_AUTO_FONT_SIZE if requested >= MIN_AUTO_FONT_SIZE else requested
    probe = Image.new("RGBA", (8, 8), (0, 0, 0, 0))
    draw = ImageDraw.Draw(probe)
    margin_x, margin_y = _caption_margins(width, height)
    available_height = height - 2 * margin_y
    for size in range(requested, floor - 1, -1):
        try:
            font = ImageFont.truetype(str(font_path), size)
        except OSError as exc:
            raise MediaToolError("font_missing", detail=str(exc)) from exc
        pad_x = max(14, size // 2)
        pad_y = max(8, size // 3)
        max_text_width = width - 2 * (margin_x + pad_x)
        if max_text_width <= 0:
            continue
        lines = _wrap_caption(draw, font, text, max_text_width)
        line_height = int(round(size * _TEXT_LINE_HEIGHT))
        if line_height * len(lines) + 2 * pad_y > available_height:
            continue
        widest = max(
            (draw.textbbox((0, 0), line or " ", font=font)[2] for line in lines),
            default=0,
        )
        if widest > max_text_width:
            continue
        return _FittedCaption(
            font_size=size,
            requested_font_size=requested,
            lines=tuple(lines),
            line_height=line_height,
            pad_x=pad_x,
            pad_y=pad_y,
        )
    raise MediaToolError(
        "text_frame_overflow_min",
        width=width,
        height=height,
        font_size=floor,
    )


def _render_text_png(
    *,
    lines: tuple[str, ...],
    width: int,
    font_path: Path,
    font_size: int,
    color: tuple[int, int, int, int],
    box: bool,
    box_color: tuple[int, int, int, int],
    destination: Path,
) -> int:
    """Render a centred caption strip and return its pixel height."""
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError as exc:
        raise MediaToolError("text_renderer_missing") from exc
    try:
        font = ImageFont.truetype(str(font_path), font_size)
    except OSError as exc:
        raise MediaToolError("font_missing", detail=str(exc)) from exc

    probe = Image.new("RGBA", (8, 8), (0, 0, 0, 0))
    draw = ImageDraw.Draw(probe)
    widths = [draw.textbbox((0, 0), line or " ", font=font)[2] for line in lines]
    text_width = max(widths, default=0)
    line_height = int(round(font_size * _TEXT_LINE_HEIGHT))
    pad_x = max(14, font_size // 2)
    pad_y = max(8, font_size // 3)
    if text_width + pad_x * 2 > width:
        raise MediaToolError("text_frame_overflow")
    box_width = min(width, int(text_width + pad_x * 2))
    box_height = int(line_height * len(lines) + pad_y * 2)
    if box_height > 4096 or box_width <= 0:
        raise MediaToolError("text_frame_overflow")

    image = Image.new("RGBA", (width, box_height), (0, 0, 0, 0))
    canvas = ImageDraw.Draw(image)
    left = max(0, (width - box_width) // 2)
    if box:
        radius = max(6, font_size // 3)
        canvas.rounded_rectangle(
            [left, 0, left + box_width - 1, box_height - 1],
            radius=radius,
            fill=box_color,
        )
    for index, line in enumerate(lines):
        line_width = widths[index]
        x = max(0, (width - line_width) // 2)
        y = pad_y + index * line_height
        canvas.text((x, y), line, font=font, fill=color)
    image.save(destination, "PNG")
    return box_height


def _text(
    input_text: str,
    output_text: str,
    *,
    text: Any,
    font_size: Any,
    font_color: Any,
    position: Any,
    box: Any,
    font: Any,
    overwrite: bool,
    task_id: str,
) -> str:
    source = media.resolve_input(input_text, task_id)
    output = media.resolve_output(output_text, task_id)
    media.ensure_not_input(output, [source])
    suffix = media.ensure_extension(output, media.VIDEO_FORMATS)
    content = str(text or "").strip()
    if not content:
        raise MediaToolError("text_required")
    if len(content) > MAX_TEXT:
        raise MediaToolError("text_too_long", limit=MAX_TEXT)
    if len(content.splitlines()) > MAX_TEXT_LINES:
        raise MediaToolError("text_too_many_lines", limit=MAX_TEXT_LINES)
    size = media.integer(font_size, field="font_size", minimum=8, maximum=240)
    place = str(position or "bottom").strip().lower()
    if place not in {"top", "center", "bottom"}:
        raise MediaToolError("position_invalid", position=place)
    if not _COLOR_RE.match(str(font_color or "white")):
        raise MediaToolError("color_invalid", color=font_color)
    source_meta = media.probe_media(source)
    video = _require_video(source_meta, source)
    width, height = _display_size(video)
    chosen_font = _font_path(font)
    fitted = _fit_caption(
        text=content,
        width=width,
        height=height,
        font_path=chosen_font,
        requested=size,
    )
    margin = _caption_margins(width, height)[1]
    media.prepare_overwrite(
        output,
        overwrite=overwrite,
        tool_name="video_edit",
        arguments={"action": "text", "input": str(source), "output": str(output),
                   "text": media.text_preview(content)},
        subject=f"перезапись {_display_name(output)}",
    )

    temp = media.temp_output_for(output)
    use_drawtext = media.has_filter("drawtext")
    if use_drawtext:
        workdir = media.make_workdir()
        try:
            text_file = Path(workdir.name) / "caption.txt"
            text_file.write_text("\n".join(fitted.lines), encoding="utf-8")
            y_expr = {
                "top": str(margin),
                "center": "(h-text_h)/2",
                "bottom": f"h-th-{margin}",
            }[place]
            drawtext = (
                f"drawtext=textfile={media.escape_filter_path(text_file)}:"
                f"fontfile={media.escape_filter_path(chosen_font)}:"
                f"fontcolor={font_color}:fontsize={fitted.font_size}:"
                f"box={1 if box is not False else 0}:boxcolor=black@0.5:"
                f"boxborderw={max(8, fitted.font_size // 4)}:"
                f"x=(w-text_w)/2:y={y_expr}"
            )
            argv = [
                media.ffmpeg_path(), "-hide_banner", "-nostdin", "-y", "-i", str(source),
                "-vf", drawtext,
                "-map", "0:v:0", "-map", "0:a:0?", "-sn", "-dn",
                *_video_tail(suffix), str(temp),
            ]
            media.run_ffmpeg_to(argv, temp)
        finally:
            workdir.cleanup()
    else:
        workdir = media.make_workdir()
        try:
            png = Path(workdir.name) / "caption.png"
            colour = _parse_color(font_color, default="white")
            box_colour = _parse_color("black@0.55", default="black@0.55") if box is not False else (0, 0, 0, 0)
            strip_height = _render_text_png(
                lines=fitted.lines,
                width=width,
                font_path=chosen_font,
                font_size=fitted.font_size,
                color=colour,
                box=box is not False,
                box_color=box_colour,
                destination=png,
            )
            if place == "top":
                y = margin
            elif place == "center":
                y = (height - strip_height) // 2
            else:
                y = height - strip_height - margin
            if y < 0 or y + strip_height > height:
                raise MediaToolError("text_frame_overflow")
            argv = [
                media.ffmpeg_path(), "-hide_banner", "-nostdin", "-y",
                "-i", str(source), "-i", str(png),
                "-filter_complex", f"[0:v][1:v]overlay=0:{y}:format=auto[v]",
                "-map", "[v]", "-map", "0:a:0?", "-sn", "-dn",
                *_video_tail(suffix), str(temp),
            ]
            media.run_ffmpeg_to(argv, temp)
        finally:
            workdir.cleanup()

    return _run_verified(
        action="text",
        output=output,
        temp=temp,
        expected_duration=float(source_meta["duration_seconds"]),
        expect_audio="audio" in source_meta,
        extra={
            "text": media.text_preview(content),
            "position": place,
            "renderer": "drawtext" if use_drawtext else "pillow_overlay",
            "font_size": fitted.font_size,
            "requested_font_size": fitted.requested_font_size,
            "auto_fitted": fitted.auto_fitted,
            "line_count": len(fitted.lines),
        },
    )


# ── subtitles ───────────────────────────────────────────────────────────────


def _subtitles(
    input_text: str,
    output_text: str,
    *,
    subtitle_path: Any,
    mode: Any,
    language: Any,
    overwrite: bool,
    task_id: str,
) -> str:
    source = media.resolve_input(input_text, task_id)
    output = media.resolve_output(output_text, task_id)
    media.ensure_not_input(output, [source])
    subtitle = media.resolve_input(str(subtitle_path or ""), task_id)
    subtitle_suffix = subtitle.suffix.lower()
    if subtitle_suffix not in {".srt", ".ass", ".ssa", ".vtt"}:
        raise MediaToolError("subtitle_format_unsupported", extension=subtitle_suffix or "(нет)")
    mode_value = str(mode or "embed").strip().lower()
    if mode_value not in {"embed", "burn"}:
        raise MediaToolError("subtitle_mode_invalid", mode=mode_value)
    source_meta = media.probe_media(source)
    _require_video(source_meta, source)
    total = float(source_meta["duration_seconds"])
    suffix = output.suffix.lower()
    code = str(language or "rus").strip().lower()
    if not re.fullmatch(r"[a-z]{3}", code):
        code = "rus"

    temp = media.temp_output_for(output)
    if mode_value == "embed":
        if suffix not in media.VIDEO_FORMATS:
            raise MediaToolError(
                "extension_unsupported",
                extension=suffix or "(без расширения)",
                allowed=", ".join(sorted(media.VIDEO_FORMATS)),
            )
        media.prepare_overwrite(
            output,
            overwrite=overwrite,
            tool_name="video_edit",
            arguments={"action": "subtitles", "input": str(source), "output": str(output),
                       "subtitle_path": str(subtitle), "mode": "embed"},
            subject=f"перезапись {_display_name(output)}",
        )
        binary = media.ffmpeg_binary()
        argv = [
            binary.path, "-hide_banner", "-nostdin", "-y",
            "-i", str(source), "-i", str(subtitle),
            "-map", "0:v:0", "-map", "0:a:0?", "-map", "1:0",
            "-c", "copy",
        ]
        if suffix in {".mp4", ".mov"}:
            argv += ["-c:s", "mov_text"]
        argv += ["-metadata:s:s:0", f"language={code}", str(temp)]
        media.run_ffmpeg_to(argv, temp)
        return _run_verified(
            action="subtitles",
            output=output,
            temp=temp,
            expected_duration=total,
            expect_audio="audio" in source_meta,
            expect_subtitle=True,
            extra={
                "mode": "embed",
                "subtitle_path": str(subtitle),
                "language": code,
                "ffmpeg_path": binary.path,
                "ffmpeg_has_libass": binary.has_libass,
            },
        )

    binary = media.ffmpeg_for_subtitles()
    if suffix not in media.VIDEO_FORMATS:
        raise MediaToolError(
            "extension_unsupported",
            extension=suffix or "(без расширения)",
            allowed=", ".join(sorted(media.VIDEO_FORMATS)),
        )
    media.prepare_overwrite(
        output,
        overwrite=overwrite,
        tool_name="video_edit",
        arguments={"action": "subtitles", "input": str(source), "output": str(output),
                   "subtitle_path": str(subtitle), "mode": "burn"},
        subject=f"перезапись {_display_name(output)}",
    )
    workdir = media.make_workdir()
    try:
        safe_subtitle = Path(workdir.name) / f"subtitles{subtitle_suffix}"
        safe_subtitle.write_bytes(subtitle.read_bytes())
        argv = [
            binary.path, "-hide_banner", "-nostdin", "-y", "-i", str(source),
            "-vf", f"subtitles={media.escape_filter_path(safe_subtitle)}",
            "-map", "0:v:0", "-map", "0:a:0?", "-sn", "-dn",
            *_video_tail(suffix), str(temp),
        ]
        media.run_ffmpeg_to(argv, temp)
    finally:
        workdir.cleanup()
    return _run_verified(
        action="subtitles",
        output=output,
        temp=temp,
        expected_duration=total,
        expect_audio="audio" in source_meta,
        extra={
            "mode": "burn",
            "subtitle_path": str(subtitle),
            "ffmpeg_path": binary.path,
            "ffmpeg_has_libass": binary.has_libass,
        },
    )


# ── dispatcher ──────────────────────────────────────────────────────────────


def video_edit_tool(
    action: str,
    input: str | None = None,
    inputs: Any = None,
    output: str | None = None,
    start: Any = None,
    end: Any = None,
    duration: Any = None,
    factor: Any = None,
    width: Any = None,
    height: Any = None,
    x: Any = None,
    y: Any = None,
    angle: Any = None,
    text: Any = None,
    font_size: Any = 48,
    font_color: Any = "white",
    position: Any = "bottom",
    box: Any = True,
    font: Any = None,
    fps: Any = 12,
    subtitle_path: Any = None,
    subtitle_mode: Any = "embed",
    language: Any = "rus",
    overwrite: bool = False,
    task_id: str = "default",
) -> str:
    """Run one video edit; returns a JSON result with ffprobe verification."""
    chosen = str(action or "").strip().lower()
    try:
        if chosen == "probe":
            return _probe_only(str(input or ""), task_id)
        if chosen == "trim":
            return _trim(
                str(input or ""), str(output or ""),
                start=start, end=end, duration=duration,
                overwrite=bool(overwrite), task_id=task_id,
            )
        if chosen == "concat":
            return _concat(inputs, str(output or ""), overwrite=bool(overwrite), task_id=task_id)
        if chosen == "speed":
            return _speed(
                str(input or ""), str(output or ""),
                factor=factor, overwrite=bool(overwrite), task_id=task_id,
            )
        if chosen == "crop":
            return _crop(
                str(input or ""), str(output or ""),
                width=width, height=height, x=x, y=y,
                overwrite=bool(overwrite), task_id=task_id,
            )
        if chosen == "rotate":
            return _rotate(
                str(input or ""), str(output or ""),
                angle=angle, overwrite=bool(overwrite), task_id=task_id,
            )
        if chosen == "extract_audio":
            return _extract_audio(
                str(input or ""), str(output or ""),
                overwrite=bool(overwrite), task_id=task_id,
            )
        if chosen == "gif":
            return _gif(
                str(input or ""), str(output or ""),
                start=start, end=end, duration=duration,
                fps=fps, width=width, height=height,
                overwrite=bool(overwrite), task_id=task_id,
            )
        if chosen == "text":
            return _text(
                str(input or ""), str(output or ""),
                text=text, font_size=font_size, font_color=font_color,
                position=position, box=box, font=font,
                overwrite=bool(overwrite), task_id=task_id,
            )
        if chosen == "subtitles":
            return _subtitles(
                str(input or ""), str(output or ""),
                subtitle_path=subtitle_path, mode=subtitle_mode, language=language,
                overwrite=bool(overwrite), task_id=task_id,
            )
        raise MediaToolError("action_invalid", action=chosen or "(пусто)", tool="video_edit")
    except MediaToolError as exc:
        return media.error_from_exception(exc)
    except Exception as exc:  # noqa: BLE001 - one boundary turns every failure into JSON
        return media.error_from_exception(exc)


# ── registration ────────────────────────────────────────────────────────────

_SCHEMA = {
    "name": "video_edit",
    "description": (
        "Edit local video with ffmpeg (no API key): trim/cut, concat/merge clips, change "
        "speed, crop, rotate, extract audio, make a GIF (source frame size kept unless "
        "width/height are given), draw a text caption/overlay, and "
        "embed or burn subtitles. Read metadata with action=probe. The result is probed "
        "with ffprobe before it replaces the destination. Replacing an existing file "
        "requires overwrite=true and a one-time Prism confirmation."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": [
                    "trim", "concat", "speed", "crop", "rotate",
                    "extract_audio", "gif", "text", "subtitles", "probe",
                ],
            },
            "input": {"type": "string", "description": "Source video path (all actions except concat); relative paths start at the home folder."},
            "inputs": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Two or more video paths for concat.",
            },
            "output": {"type": "string", "description": "Result path; the extension selects the container. Relative paths start at the home folder."},
            "start": {
                "type": ["number", "string"],
                "description": "Cut start in seconds or HH:MM:SS.mmm (trim, gif).",
            },
            "end": {
                "type": ["number", "string"],
                "description": "Cut end in seconds or HH:MM:SS.mmm; alternative to duration.",
            },
            "duration": {
                "type": ["number", "string"],
                "description": "Cut length in seconds or HH:MM:SS.mmm.",
            },
            "factor": {"type": "number", "minimum": 0.25, "maximum": 4, "description": "Speed multiplier."},
            "width": {
                "type": "integer", "minimum": 2, "maximum": 7680,
                "description": (
                    "Crop width, or GIF width. For GIF, omit both width and height to keep "
                    "the source frame size; with only width set the height follows the "
                    "source ratio; with both set the GIF is scaled to exactly that size."
                ),
            },
            "height": {
                "type": "integer", "minimum": 2, "maximum": 4320,
                "description": (
                    "Crop height, or GIF height. For GIF, omit both width and height to keep "
                    "the source frame size; with only height set the width follows the "
                    "source ratio; with both set the GIF is scaled to exactly that size."
                ),
            },
            "x": {"type": "integer", "description": "Crop left offset; centred when omitted."},
            "y": {"type": "integer", "description": "Crop top offset; centred when omitted."},
            "angle": {"type": "integer", "enum": [90, 180, 270], "description": "Clockwise rotation."},
            "text": {"type": "string", "maxLength": 500, "description": "Caption text; \\n starts a new line."},
            "font_size": {
                "type": "integer", "minimum": 8, "maximum": 240, "default": 48,
                "description": (
                    "Starting caption size. When the text does not fit, it is word-wrapped "
                    "and the size is reduced automatically down to 12; the applied size is "
                    "returned as font_size with auto_fitted=true."
                ),
            },
            "font_color": {"type": "string", "default": "white"},
            "position": {"type": "string", "enum": ["top", "center", "bottom"], "default": "bottom"},
            "box": {"type": "boolean", "default": True, "description": "Draw a translucent caption box."},
            "font": {"type": "string", "description": "Optional font file path."},
            "fps": {
                "type": "integer", "minimum": 1, "maximum": 50, "default": 12,
                "description": (
                    "GIF frame rate; the fps filter and palette use this exact value "
                    "(GIF itself quantises frame delays to 1/100 s)."
                ),
            },
            "subtitle_path": {"type": "string", "description": "SRT/ASS/VTT file for subtitles; relative paths start at the home folder."},
            "subtitle_mode": {"type": "string", "enum": ["embed", "burn"], "default": "embed"},
            "language": {"type": "string", "default": "rus", "description": "3-letter subtitle language tag."},
            "overwrite": {"type": "boolean", "default": False},
        },
        "required": ["action"],
        "additionalProperties": False,
    },
}


def _handle_video_edit(args: dict[str, Any], **kwargs: Any) -> str:
    return video_edit_tool(
        args.get("action", ""),
        input=args.get("input"),
        inputs=args.get("inputs"),
        output=args.get("output"),
        start=args.get("start"),
        end=args.get("end"),
        duration=args.get("duration"),
        factor=args.get("factor"),
        width=args.get("width"),
        height=args.get("height"),
        x=args.get("x"),
        y=args.get("y"),
        angle=args.get("angle"),
        text=args.get("text"),
        font_size=args.get("font_size", 48),
        font_color=args.get("font_color", "white"),
        position=args.get("position", "bottom"),
        box=args.get("box", True),
        font=args.get("font"),
        fps=args.get("fps", 12),
        subtitle_path=args.get("subtitle_path"),
        subtitle_mode=args.get("subtitle_mode", "embed"),
        language=args.get("language", "rus"),
        overwrite=bool(args.get("overwrite", False)),
        task_id=kwargs.get("task_id") or "default",
    )


registry.register(
    name="video_edit",
    toolset="media",
    schema=_SCHEMA,
    handler=_handle_video_edit,
    description="Trim, concat, speed, crop, rotate, extract audio, GIF, text overlay, subtitles.",
    emoji="🎬",
)

__all__ = ["video_edit_tool", "_SCHEMA"]
