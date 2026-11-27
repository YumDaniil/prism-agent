"""Prism keyless audio editing on local ffmpeg.

Actions: trim, concat, volume, normalize (EBU R128 loudnorm), fade, denoise,
convert to mp3/wav/aac/flac, extract from video, probe.  ffmpeg/ffprobe always
run as argv lists with ``shell=False``; the finished file is probed before it
replaces the destination.  ``probe`` reports embedded album art as ``cover``
(codec, width, height, bytes) instead of a video stream with a time-base fps.
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any

from tools import prism_media_common as media
from tools.prism_media_common import MediaToolError
from tools.registry import registry

MAX_FADE = 600.0
_TARGETS = {"i": (-70.0, -5.0), "tp": (-9.0, 0.0), "lra": (1.0, 50.0)}


def _require_audio(metadata: dict[str, Any], path: Path) -> dict[str, Any]:
    audio = metadata.get("audio")
    if not audio:
        raise MediaToolError("input_no_audio", path=str(path))
    return audio


def _probe_int(value: Any) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return 0


def _attached_picture(path: Path) -> dict[str, Any] | None:
    """Embedded cover art, or ``None`` when the video stream is real video.

    ffprobe reports an mp3's album art as a video stream (``mjpeg``, one
    frame); its ``r_frame_rate`` is a time base, so the generic summary showed
    "400×400 @ 90000 fps".  ``disposition.attached_pic`` is the honest marker;
    the first packet carries the image size in bytes.
    """
    try:
        proc = media.run_media(
            [
                media.ffprobe_path(),
                "-v", "error",
                "-print_format", "json",
                "-select_streams", "v",
                "-show_streams",
                "-show_packets",
                "-read_intervals", "%+#1",
                str(path),
            ],
            timeout=60.0,
            tool="ffprobe",
        )
    except MediaToolError:
        return None
    if proc.returncode != 0:
        return None
    try:
        data = json.loads(proc.stdout or "{}")
    except json.JSONDecodeError:
        return None
    streams = [item for item in (data.get("streams") or []) if isinstance(item, dict)]
    stream = next((item for item in streams if item.get("codec_type") == "video"), None)
    if stream is None:
        return None
    disposition = stream.get("disposition") if isinstance(stream.get("disposition"), dict) else {}
    if _probe_int(disposition.get("attached_pic")) != 1:
        return None
    size = 0
    for packet in data.get("packets") or []:
        if not isinstance(packet, dict) or packet.get("stream_index") != stream.get("index"):
            continue
        size = _probe_int(packet.get("size"))
        break
    return {
        "codec": str(stream.get("codec_name") or ""),
        "width": _probe_int(stream.get("width")),
        "height": _probe_int(stream.get("height")),
        "bytes": size,
    }


def _probe_metadata(path: Path) -> dict[str, Any]:
    """Probe for audio tools: cover art is ``cover``, never a video stream."""
    metadata = media.probe_media(path)
    if metadata.get("video"):
        cover = _attached_picture(path)
        if cover is not None:
            metadata.pop("video", None)
            metadata["cover"] = cover
    return metadata


def _metadata_summary(metadata: dict[str, Any]) -> dict[str, Any]:
    summary = media.metadata_summary(metadata)
    if metadata.get("cover"):
        summary["cover"] = metadata["cover"]
    return summary


def _run_verified(
    *,
    action: str,
    output: Path,
    temp: Path,
    expected_duration: float | None,
    check_duration: bool = True,
    extra: dict[str, Any] | None = None,
) -> str:
    try:
        metadata, verification = media.verify_result(
            temp,
            expect_video=False,
            expect_audio=True,
            expected_duration=expected_duration,
            check_duration=check_duration,
        )
    except Exception:
        media.discard(temp)
        raise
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


def _probe_only(path_text: str, task_id: str) -> str:
    path = media.resolve_input(path_text, task_id)
    metadata = _probe_metadata(path)
    return media.ok_result(
        action="probe",
        input=str(path),
        metadata=_metadata_summary(metadata),
        verification={"verified": True, "source": "ffprobe"},
    )


# ── trim ────────────────────────────────────────────────────────────────────


def _trim(
    input_text: str,
    output_text: str,
    *,
    start: Any,
    end: Any,
    duration: Any,
    bitrate: Any,
    sample_rate: Any,
    overwrite: bool,
    task_id: str,
) -> str:
    source = media.resolve_input(input_text, task_id)
    output = media.resolve_output(output_text, task_id)
    media.ensure_not_input(output, [source])
    suffix = media.ensure_extension(output, media.AUDIO_FORMATS)
    source_meta = media.probe_media(source)
    _require_audio(source_meta, source)
    start_s, duration_s = media.time_window(
        start=start, end=end, duration=duration, total=float(source_meta["duration_seconds"])
    )
    media.prepare_overwrite(
        output,
        overwrite=overwrite,
        tool_name="audio_edit",
        arguments={"action": "trim", "input": str(source), "output": str(output)},
        subject=f"перезапись {output.name}",
    )
    temp = media.temp_output_for(output)
    argv = [
        media.ffmpeg_path(), "-hide_banner", "-nostdin", "-y",
        "-ss", f"{start_s:.6f}", "-i", str(source), "-t", f"{duration_s:.6f}",
        "-map", "0:a:0", "-vn", "-sn", "-dn",
        *media.audio_codec_args(
            suffix,
            bitrate=media.integer(bitrate, field="bitrate", minimum=32, maximum=512)
            if bitrate is not None else None,
            sample_rate=media.integer(sample_rate, field="sample_rate", minimum=8000, maximum=192000)
            if sample_rate is not None else None,
        ),
        str(temp),
    ]
    media.run_ffmpeg_to(argv, temp)
    return _run_verified(
        action="trim",
        output=output,
        temp=temp,
        expected_duration=duration_s,
        extra={"source": str(source), "start": round(start_s, 3), "duration": round(duration_s, 3)},
    )


# ── concat ──────────────────────────────────────────────────────────────────


def _concat(
    inputs: Any,
    output_text: str,
    *,
    bitrate: Any,
    sample_rate: Any,
    overwrite: bool,
    task_id: str,
) -> str:
    sources = media.input_list(inputs, task_id=task_id)
    output = media.resolve_output(output_text, task_id)
    media.ensure_not_input(output, sources)
    suffix = media.ensure_extension(output, media.AUDIO_FORMATS)
    probed = [media.probe_media(item) for item in sources]
    for metadata, path in zip(probed, sources):
        _require_audio(metadata, path)
    durations = [float(meta["duration_seconds"]) for meta in probed]
    if any(duration <= 0 for duration in durations):
        raise MediaToolError("duration_unknown")
    media.prepare_overwrite(
        output,
        overwrite=overwrite,
        tool_name="audio_edit",
        arguments={"action": "concat", "inputs": [str(item) for item in sources], "output": str(output)},
        subject=f"перезапись {output.name}",
    )

    chains = [
        f"[{index}:a:0]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo[a{index}]"
        for index in range(len(sources))
    ]
    labels = "".join(f"[a{index}]" for index in range(len(sources)))
    chains.append(f"{labels}concat=n={len(sources)}:v=0:a=1[outa]")
    temp = media.temp_output_for(output)
    argv = [media.ffmpeg_path(), "-hide_banner", "-nostdin", "-y"]
    for source in sources:
        argv += ["-i", str(source)]
    argv += [
        "-filter_complex", ";".join(chains),
        "-map", "[outa]", "-vn", "-sn", "-dn",
        *media.audio_codec_args(
            suffix,
            bitrate=media.integer(bitrate, field="bitrate", minimum=32, maximum=512)
            if bitrate is not None else None,
            sample_rate=media.integer(sample_rate, field="sample_rate", minimum=8000, maximum=192000)
            if sample_rate is not None else None,
        ),
        str(temp),
    ]
    media.run_ffmpeg_to(argv, temp)
    return _run_verified(
        action="concat",
        output=output,
        temp=temp,
        expected_duration=sum(durations),
        extra={"inputs": [str(item) for item in sources], "segments": len(sources)},
    )


# ── volume ──────────────────────────────────────────────────────────────────


def _volume(
    input_text: str,
    output_text: str,
    *,
    gain_db: Any,
    factor: Any,
    overwrite: bool,
    task_id: str,
) -> str:
    source = media.resolve_input(input_text, task_id)
    output = media.resolve_output(output_text, task_id)
    media.ensure_not_input(output, [source])
    suffix = media.ensure_extension(output, media.AUDIO_FORMATS)
    source_meta = media.probe_media(source)
    _require_audio(source_meta, source)
    if gain_db is not None and factor is not None:
        raise MediaToolError("gain_conflict")
    if gain_db is not None:
        gain = media.number(gain_db, field="gain_db", minimum=-60.0, maximum=20.0, code="gain_invalid")
        audio_filter = f"volume={gain:.3f}dB"
        applied: dict[str, Any] = {"gain_db": gain}
    elif factor is not None:
        multiplier = media.number(factor, field="factor", minimum=0.0, maximum=10.0, code="factor_invalid")
        audio_filter = f"volume={multiplier:.4f}"
        applied = {"factor": multiplier}
    else:
        raise MediaToolError("gain_required")
    media.prepare_overwrite(
        output,
        overwrite=overwrite,
        tool_name="audio_edit",
        arguments={"action": "volume", "input": str(source), "output": str(output), **applied},
        subject=f"перезапись {output.name}",
    )
    temp = media.temp_output_for(output)
    argv = [
        media.ffmpeg_path(), "-hide_banner", "-nostdin", "-y", "-i", str(source),
        "-af", audio_filter, "-map", "0:a:0", "-vn", "-sn", "-dn",
        *media.audio_codec_args(suffix), str(temp),
    ]
    media.run_ffmpeg_to(argv, temp)
    return _run_verified(
        action="volume",
        output=output,
        temp=temp,
        expected_duration=float(source_meta["duration_seconds"]),
        extra=applied,
    )


# ── loudnorm ────────────────────────────────────────────────────────────────


def _loudnorm_base(target_i: float, target_tp: float, target_lra: float) -> str:
    return f"loudnorm=I={target_i:g}:TP={target_tp:g}:LRA={target_lra:g}"


def _measure_loudness(path: Path, base_filter: str) -> dict[str, float] | None:
    """Run loudnorm's analysis pass and return its measured values."""
    proc = media.run_media(
        [
            media.ffmpeg_path(), "-hide_banner", "-nostats", "-i", str(path),
            "-af", f"{base_filter}:print_format=json", "-f", "null", "-",
        ],
        timeout=media.DEFAULT_TIMEOUT,
        tool="ffmpeg",
    )
    if proc.returncode != 0:
        return None
    blocks = re.findall(r"\{[^{}]*\"input_i\"[^{}]*\}", proc.stderr or "", re.DOTALL)
    if not blocks:
        return None
    try:
        data = json.loads(blocks[-1])
        measured = {
            "input_i": float(data["input_i"]),
            "input_tp": float(data["input_tp"]),
            "input_lra": float(data["input_lra"]),
            "input_thresh": float(data["input_thresh"]),
            "target_offset": float(data.get("target_offset", 0.0)),
        }
    except (KeyError, TypeError, ValueError, json.JSONDecodeError):
        return None
    if any(not math.isfinite(value) for value in measured.values()):
        return None
    return measured


def _normalize(
    input_text: str,
    output_text: str,
    *,
    target_i: Any,
    target_tp: Any,
    target_lra: Any,
    overwrite: bool,
    task_id: str,
) -> str:
    source = media.resolve_input(input_text, task_id)
    output = media.resolve_output(output_text, task_id)
    media.ensure_not_input(output, [source])
    suffix = media.ensure_extension(output, media.AUDIO_FORMATS)
    source_meta = media.probe_media(source)
    _require_audio(source_meta, source)
    loudness_target = media.number(
        target_i, field="target_i", minimum=_TARGETS["i"][0], maximum=_TARGETS["i"][1]
    )
    peak_target = media.number(
        target_tp, field="target_tp", minimum=_TARGETS["tp"][0], maximum=_TARGETS["tp"][1]
    )
    range_target = media.number(
        target_lra, field="target_lra", minimum=_TARGETS["lra"][0], maximum=_TARGETS["lra"][1]
    )
    media.prepare_overwrite(
        output,
        overwrite=overwrite,
        tool_name="audio_edit",
        arguments={"action": "normalize", "input": str(source), "output": str(output)},
        subject=f"перезапись {output.name}",
    )

    base = _loudnorm_base(loudness_target, peak_target, range_target)
    source_rate = int((source_meta.get("audio") or {}).get("sample_rate") or 48000)
    output_rate = source_rate if 8000 <= source_rate <= 192000 else 48000
    measured = _measure_loudness(source, base)
    if measured is not None:
        audio_filter = (
            f"{base}:measured_I={measured['input_i']:.2f}"
            f":measured_TP={measured['input_tp']:.2f}"
            f":measured_LRA={measured['input_lra']:.2f}"
            f":measured_thresh={measured['input_thresh']:.2f}"
            f":offset={measured['target_offset']:.2f}"
            f":linear=true:print_format=summary,aresample={output_rate}"
        )
        mode = "two_pass"
    else:
        audio_filter = f"{base}:print_format=summary,aresample={output_rate}"
        mode = "single_pass"

    temp = media.temp_output_for(output)
    argv = [
        media.ffmpeg_path(), "-hide_banner", "-nostdin", "-y", "-i", str(source),
        "-af", audio_filter, "-map", "0:a:0", "-vn", "-sn", "-dn",
        *media.audio_codec_args(suffix), str(temp),
    ]
    media.run_ffmpeg_to(argv, temp)
    extra: dict[str, Any] = {
        "mode": mode,
        "target": {"integrated_lufs": loudness_target, "true_peak_db": peak_target,
                   "loudness_range": range_target},
    }
    result = _run_verified(
        action="normalize",
        output=output,
        temp=temp,
        expected_duration=float(source_meta["duration_seconds"]),
        extra=extra,
    )
    # Report what the finished file actually measures, not what was requested.
    final_loudness = _measure_loudness(output, base)
    if final_loudness is not None:
        payload = json.loads(result)
        payload["loudness"] = {
            "integrated_lufs": round(final_loudness["input_i"], 2),
            "true_peak_db": round(final_loudness["input_tp"], 2),
        }
        return json.dumps(payload, ensure_ascii=False)
    return result


# ── fade ────────────────────────────────────────────────────────────────────


def _fade(
    input_text: str,
    output_text: str,
    *,
    fade_in: Any,
    fade_out: Any,
    fade_out_start: Any,
    overwrite: bool,
    task_id: str,
) -> str:
    source = media.resolve_input(input_text, task_id)
    output = media.resolve_output(output_text, task_id)
    media.ensure_not_input(output, [source])
    suffix = media.ensure_extension(output, media.AUDIO_FORMATS)
    source_meta = media.probe_media(source)
    _require_audio(source_meta, source)
    total = float(source_meta["duration_seconds"])
    if total <= 0:
        raise MediaToolError("duration_unknown")
    if fade_in is None and fade_out is None:
        raise MediaToolError("fade_required")
    filters: list[str] = []
    applied: dict[str, Any] = {}
    if fade_in is not None:
        fade_in_s = media.number(fade_in, field="fade_in", minimum=0.01, maximum=MAX_FADE)
        if fade_in_s > total + 0.05:
            raise MediaToolError("fade_too_long", fade=fade_in_s, total=round(total, 3))
        filters.append(f"afade=t=in:st=0:d={fade_in_s:.6f}")
        applied["fade_in"] = round(fade_in_s, 3)
    if fade_out is not None:
        fade_out_s = media.number(fade_out, field="fade_out", minimum=0.01, maximum=MAX_FADE)
        if fade_out_s > total + 0.05:
            raise MediaToolError("fade_too_long", fade=fade_out_s, total=round(total, 3))
        if fade_out_start is not None:
            start_s = media.number(fade_out_start, field="fade_out_start", minimum=0.0, maximum=total)
        else:
            start_s = max(0.0, total - fade_out_s)
        if start_s + fade_out_s > total + 0.05:
            raise MediaToolError("fade_too_long", fade=fade_out_s, total=round(total, 3))
        filters.append(f"afade=t=out:st={start_s:.6f}:d={fade_out_s:.6f}")
        applied["fade_out"] = round(fade_out_s, 3)
        applied["fade_out_start"] = round(start_s, 3)
    media.prepare_overwrite(
        output,
        overwrite=overwrite,
        tool_name="audio_edit",
        arguments={"action": "fade", "input": str(source), "output": str(output), **applied},
        subject=f"перезапись {output.name}",
    )
    temp = media.temp_output_for(output)
    argv = [
        media.ffmpeg_path(), "-hide_banner", "-nostdin", "-y", "-i", str(source),
        "-af", ",".join(filters), "-map", "0:a:0", "-vn", "-sn", "-dn",
        *media.audio_codec_args(suffix), str(temp),
    ]
    media.run_ffmpeg_to(argv, temp)
    return _run_verified(
        action="fade",
        output=output,
        temp=temp,
        expected_duration=total,
        extra=applied,
    )


# ── denoise ─────────────────────────────────────────────────────────────────


def _denoise(
    input_text: str,
    output_text: str,
    *,
    noise_reduction: Any,
    noise_floor: Any,
    overwrite: bool,
    task_id: str,
) -> str:
    source = media.resolve_input(input_text, task_id)
    output = media.resolve_output(output_text, task_id)
    media.ensure_not_input(output, [source])
    suffix = media.ensure_extension(output, media.AUDIO_FORMATS)
    source_meta = media.probe_media(source)
    _require_audio(source_meta, source)
    reduction = media.number(
        noise_reduction, field="noise_reduction", minimum=0.01, maximum=97.0, code="noise_invalid"
    )
    floor = media.number(
        noise_floor, field="noise_floor", minimum=-80.0, maximum=-20.0, code="noise_invalid"
    )
    media.prepare_overwrite(
        output,
        overwrite=overwrite,
        tool_name="audio_edit",
        arguments={"action": "denoise", "input": str(source), "output": str(output)},
        subject=f"перезапись {output.name}",
    )
    temp = media.temp_output_for(output)
    argv = [
        media.ffmpeg_path(), "-hide_banner", "-nostdin", "-y", "-i", str(source),
        "-af", f"afftdn=nr={reduction:g}:nf={floor:g}",
        "-map", "0:a:0", "-vn", "-sn", "-dn",
        *media.audio_codec_args(suffix), str(temp),
    ]
    media.run_ffmpeg_to(argv, temp)
    return _run_verified(
        action="denoise",
        output=output,
        temp=temp,
        expected_duration=float(source_meta["duration_seconds"]),
        extra={"noise_reduction": reduction, "noise_floor_db": floor},
    )


# ── convert ─────────────────────────────────────────────────────────────────


def _convert(
    input_text: str,
    output_text: str,
    *,
    bitrate: Any,
    sample_rate: Any,
    overwrite: bool,
    task_id: str,
) -> str:
    source = media.resolve_input(input_text, task_id)
    output = media.resolve_output(output_text, task_id)
    media.ensure_not_input(output, [source])
    suffix = media.ensure_extension(output, media.AUDIO_FORMATS)
    source_meta = media.probe_media(source)
    _require_audio(source_meta, source)
    media.prepare_overwrite(
        output,
        overwrite=overwrite,
        tool_name="audio_edit",
        arguments={"action": "convert", "input": str(source), "output": str(output)},
        subject=f"перезапись {output.name}",
    )
    temp = media.temp_output_for(output)
    argv = [
        media.ffmpeg_path(), "-hide_banner", "-nostdin", "-y", "-i", str(source),
        "-map", "0:a:0", "-vn", "-sn", "-dn",
        *media.audio_codec_args(
            suffix,
            bitrate=media.integer(bitrate, field="bitrate", minimum=32, maximum=512)
            if bitrate is not None else None,
            sample_rate=media.integer(sample_rate, field="sample_rate", minimum=8000, maximum=192000)
            if sample_rate is not None else None,
        ),
        str(temp),
    ]
    media.run_ffmpeg_to(argv, temp)
    return _run_verified(
        action="convert",
        output=output,
        temp=temp,
        expected_duration=float(source_meta["duration_seconds"]),
        extra={"target_format": media.AUDIO_FORMATS[suffix]["label"]},
    )


# ── extract from video ──────────────────────────────────────────────────────


def _extract(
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
        tool_name="audio_edit",
        arguments={"action": "extract", "input": str(source), "output": str(output)},
        subject=f"перезапись {output.name}",
    )
    temp = media.temp_output_for(output)
    argv = [
        media.ffmpeg_path(), "-hide_banner", "-nostdin", "-y", "-i", str(source),
        "-map", "0:a:0", "-vn", "-sn", "-dn",
        *media.audio_codec_args(suffix), str(temp),
    ]
    media.run_ffmpeg_to(argv, temp)
    return _run_verified(
        action="extract",
        output=output,
        temp=temp,
        expected_duration=float(source_meta["duration_seconds"]),
        extra={"source": str(source)},
    )


# ── dispatcher ──────────────────────────────────────────────────────────────


def audio_edit_tool(
    action: str,
    input: str | None = None,
    inputs: Any = None,
    output: str | None = None,
    start: Any = None,
    end: Any = None,
    duration: Any = None,
    gain_db: Any = None,
    factor: Any = None,
    fade_in: Any = None,
    fade_out: Any = None,
    fade_out_start: Any = None,
    noise_reduction: Any = 12,
    noise_floor: Any = -25,
    target_i: Any = -16,
    target_tp: Any = -1.5,
    target_lra: Any = 11,
    bitrate: Any = None,
    sample_rate: Any = None,
    overwrite: bool = False,
    task_id: str = "default",
) -> str:
    """Run one audio edit; returns a JSON result with ffprobe verification."""
    chosen = str(action or "").strip().lower()
    try:
        if chosen == "probe":
            return _probe_only(str(input or ""), task_id)
        if chosen == "trim":
            return _trim(
                str(input or ""), str(output or ""),
                start=start, end=end, duration=duration,
                bitrate=bitrate, sample_rate=sample_rate,
                overwrite=bool(overwrite), task_id=task_id,
            )
        if chosen == "concat":
            return _concat(
                inputs, str(output or ""),
                bitrate=bitrate, sample_rate=sample_rate,
                overwrite=bool(overwrite), task_id=task_id,
            )
        if chosen == "volume":
            return _volume(
                str(input or ""), str(output or ""),
                gain_db=gain_db, factor=factor,
                overwrite=bool(overwrite), task_id=task_id,
            )
        if chosen == "normalize":
            return _normalize(
                str(input or ""), str(output or ""),
                target_i=target_i, target_tp=target_tp, target_lra=target_lra,
                overwrite=bool(overwrite), task_id=task_id,
            )
        if chosen == "fade":
            return _fade(
                str(input or ""), str(output or ""),
                fade_in=fade_in, fade_out=fade_out, fade_out_start=fade_out_start,
                overwrite=bool(overwrite), task_id=task_id,
            )
        if chosen == "denoise":
            return _denoise(
                str(input or ""), str(output or ""),
                noise_reduction=noise_reduction, noise_floor=noise_floor,
                overwrite=bool(overwrite), task_id=task_id,
            )
        if chosen == "convert":
            return _convert(
                str(input or ""), str(output or ""),
                bitrate=bitrate, sample_rate=sample_rate,
                overwrite=bool(overwrite), task_id=task_id,
            )
        if chosen == "extract":
            return _extract(
                str(input or ""), str(output or ""),
                overwrite=bool(overwrite), task_id=task_id,
            )
        raise MediaToolError("action_invalid", action=chosen or "(пусто)", tool="audio_edit")
    except MediaToolError as exc:
        return media.error_from_exception(exc)
    except Exception as exc:  # noqa: BLE001 - one boundary turns every failure into JSON
        return media.error_from_exception(exc)


# ── registration ────────────────────────────────────────────────────────────

_SCHEMA = {
    "name": "audio_edit",
    "description": (
        "Edit local audio with ffmpeg (no API key): trim/cut, concat/merge tracks, change "
        "volume, loudnorm EBU R128 normalization, fade in/out, denoise, convert to "
        "mp3/wav/aac/flac, and extract audio from a video. Read metadata with action=probe; "
        "embedded album art is reported as cover (codec, width, height, bytes), never as a "
        "video stream. The result is probed with ffprobe before it replaces the destination. "
        "Replacing an existing file requires overwrite=true and a one-time Prism confirmation."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": [
                    "trim", "concat", "volume", "normalize", "fade",
                    "denoise", "convert", "extract", "probe",
                ],
            },
            "input": {"type": "string", "description": "Source audio or video path; relative paths start at the home folder."},
            "inputs": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Two or more audio paths for concat.",
            },
            "output": {"type": "string", "description": "Result path; .mp3/.wav/.aac/.flac. Relative paths start at the home folder."},
            "start": {"type": ["number", "string"], "description": "Start in seconds or HH:MM:SS.mmm."},
            "end": {"type": ["number", "string"], "description": "End in seconds; alternative to duration."},
            "duration": {"type": ["number", "string"], "description": "Length in seconds."},
            "gain_db": {"type": "number", "minimum": -60, "maximum": 20, "description": "Volume change in dB."},
            "factor": {"type": "number", "minimum": 0, "maximum": 10, "description": "Volume multiplier."},
            "fade_in": {"type": "number", "minimum": 0.01, "description": "Fade-in length in seconds."},
            "fade_out": {"type": "number", "minimum": 0.01, "description": "Fade-out length in seconds."},
            "fade_out_start": {"type": "number", "minimum": 0, "description": "Fade-out start; defaults to end minus fade_out."},
            "noise_reduction": {"type": "number", "minimum": 0.01, "maximum": 97, "default": 12},
            "noise_floor": {"type": "number", "minimum": -80, "maximum": -20, "default": -25},
            "target_i": {"type": "number", "minimum": -70, "maximum": -5, "default": -16},
            "target_tp": {"type": "number", "minimum": -9, "maximum": 0, "default": -1.5},
            "target_lra": {"type": "number", "minimum": 1, "maximum": 50, "default": 11},
            "bitrate": {"type": "integer", "minimum": 32, "maximum": 512, "description": "kbit/s for mp3/aac."},
            "sample_rate": {"type": "integer", "minimum": 8000, "maximum": 192000},
            "overwrite": {"type": "boolean", "default": False},
        },
        "required": ["action"],
        "additionalProperties": False,
    },
}


def _handle_audio_edit(args: dict[str, Any], **kwargs: Any) -> str:
    return audio_edit_tool(
        args.get("action", ""),
        input=args.get("input"),
        inputs=args.get("inputs"),
        output=args.get("output"),
        start=args.get("start"),
        end=args.get("end"),
        duration=args.get("duration"),
        gain_db=args.get("gain_db"),
        factor=args.get("factor"),
        fade_in=args.get("fade_in"),
        fade_out=args.get("fade_out"),
        fade_out_start=args.get("fade_out_start"),
        noise_reduction=args.get("noise_reduction", 12),
        noise_floor=args.get("noise_floor", -25),
        target_i=args.get("target_i", -16),
        target_tp=args.get("target_tp", -1.5),
        target_lra=args.get("target_lra", 11),
        bitrate=args.get("bitrate"),
        sample_rate=args.get("sample_rate"),
        overwrite=bool(args.get("overwrite", False)),
        task_id=kwargs.get("task_id") or "default",
    )


registry.register(
    name="audio_edit",
    toolset="media",
    schema=_SCHEMA,
    handler=_handle_audio_edit,
    description="Trim, concat, volume, loudnorm, fade, denoise, convert, extract audio.",
    emoji="🎧",
)

__all__ = ["audio_edit_tool", "_SCHEMA"]
