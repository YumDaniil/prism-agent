"""Relative media paths start at the person's home folder (0.1.7.9).

The reported bug: ``audio_edit`` / ``video_edit`` with
``input="Downloads/Vau_....mp3"`` answered ``path_not_found``.  Relative paths
went through the Prism workspace root, which is ``/`` in the shipped runtime,
so ``Downloads/...`` was looked up at ``/Downloads/...`` while the file sat in
``~/Downloads``.  These tests pin the fix:

* relative paths resolve from ``Path.home()`` (the image/file tools' rule),
* absolute paths are used exactly as given,
* ``path_not_found`` / ``output_parent_missing`` carry the absolute
  ``resolved_path`` and name the base they counted from.

The fake home is deliberately *not* the workspace root, so the old behaviour
(workspace-root-relative) fails every round-trip test below.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from tools import prism_media_common as common
from tools.prism_media_audio import audio_edit_tool
from tools.prism_media_video import video_edit_tool
from tools.prism_speech_tools import speech_transcribe_tool, subtitles_make_tool
from tools.prism_workspace import clear_workspace_scope, register_workspace_scope

FFMPEG = shutil.which("ffmpeg")
requires_ffmpeg = pytest.mark.skipif(
    not FFMPEG, reason="ffmpeg is required for a real media round-trip"
)

TASK_ID = "test-prism-media-home"


def payload(result: str) -> dict:
    value = json.loads(result)
    assert isinstance(value, dict)
    assert "ok" in value, value
    return value


def _ffmpeg(*args: str) -> None:
    proc = subprocess.run(
        [FFMPEG, "-hide_banner", "-loglevel", "error", "-nostdin", "-y", *args],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr[-2000:]


@pytest.fixture
def fake_home(tmp_path, monkeypatch):
    """A home folder under a *different* workspace root, like the real ``/`` scope."""
    home_dir = tmp_path / "Users" / "tester"
    downloads = home_dir / "Downloads"
    downloads.mkdir(parents=True)
    monkeypatch.setattr(common, "_home_directory", lambda: home_dir)
    # The workspace root stays the parent of home: exactly the shipped "/" scope
    # shape, where old code resolved "Downloads/x" to "/Downloads/x".
    register_workspace_scope(TASK_ID, tmp_path)
    try:
        yield home_dir
    finally:
        clear_workspace_scope(TASK_ID)


# ── real round-trips through Drives/Downloads/... ───────────────────────────


@requires_ffmpeg
def test_audio_edit_reads_relative_downloads_input_from_home(fake_home, tmp_path):
    source = fake_home / "Downloads" / "Vau 2026-11-17.mp3"
    _ffmpeg(
        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=0.8",
        "-ac", "2", str(source),
    )
    # A decoy at the workspace root proves the cwd/root is not the base.
    decoy = tmp_path / "Downloads" / "Vau 2026-11-17.mp3"
    decoy.parent.mkdir()
    decoy.write_bytes(b"not audio")

    data = payload(audio_edit_tool(
        "trim",
        input="Downloads/Vau 2026-11-17.mp3",
        output="Downloads/Vau 2026-11-17 cut.mp3",
        start=0.1,
        duration=0.4,
        task_id=TASK_ID,
    ))
    assert data["ok"] is True, data
    assert Path(data["source"]) == source.resolve()
    output = fake_home / "Downloads" / "Vau 2026-11-17 cut.mp3"
    assert Path(data["output"]) == output.resolve()
    assert output.is_file() and output.stat().st_size > 0
    assert data["verification"]["actual_duration"] == pytest.approx(0.4, abs=0.08)


@requires_ffmpeg
def test_video_edit_reads_and_writes_relative_downloads_paths(fake_home):
    source = fake_home / "Downloads" / "Clip 2026-11-17.mp4"
    _ffmpeg(
        "-f", "lavfi", "-i", "testsrc2=size=160x120:rate=25:duration=0.8",
        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=0.8",
        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-shortest", str(source),
    )

    data = payload(video_edit_tool(
        "trim",
        input="Downloads/Clip 2026-11-17.mp4",
        output="Downloads/Clip 2026-11-17 cut.mp4",
        start=0.0,
        duration=0.4,
        task_id=TASK_ID,
    ))
    assert data["ok"] is True, data
    output = fake_home / "Downloads" / "Clip 2026-11-17 cut.mp4"
    assert Path(data["output"]) == output.resolve()
    assert output.is_file() and output.stat().st_size > 0
    assert data["metadata"]["video"]["width"] == 160
    assert data["verification"]["verified"] is True


@requires_ffmpeg
def test_video_gif_writes_relative_output_under_home(fake_home):
    source = fake_home / "Downloads" / "gif-source.mp4"
    _ffmpeg(
        "-f", "lavfi", "-i", "testsrc2=size=160x120:rate=25:duration=0.6",
        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-an",
        str(source),
    )
    data = payload(video_edit_tool(
        "gif",
        input="Downloads/gif-source.mp4",
        output="Downloads/animation.gif",
        start=0.1,
        duration=0.3,
        fps=8,
        task_id=TASK_ID,
    ))
    assert data["ok"] is True, data
    output = fake_home / "Downloads" / "animation.gif"
    assert Path(data["output"]) == output.resolve()
    assert output.is_file()
    assert data["metadata"]["format"] == "gif"


# ── error messages name the absolute path and the base ──────────────────────


@pytest.mark.parametrize("tool", [audio_edit_tool, video_edit_tool], ids=["audio", "video"])
def test_missing_relative_input_reports_resolved_path_and_home_base(fake_home, tool):
    missing = fake_home / "Downloads" / "Vau_missing.mp3"
    data = payload(tool("probe", input="Downloads/Vau_missing.mp3", task_id=TASK_ID))

    assert data["code"] == "path_not_found"
    assert data["resolved_path"] == str(missing.resolve())
    assert str(missing.resolve()) in data["error"]
    assert data["base"] == "home"
    assert data["base_path"] == str(fake_home)
    assert "домашней папки" in data["error"]
    assert str(fake_home) in data["error"]


def test_missing_absolute_input_is_reported_as_absolute(fake_home):
    absolute = fake_home / "Downloads" / "nowhere.mp4"
    data = payload(video_edit_tool("probe", input=str(absolute), task_id=TASK_ID))

    assert data["code"] == "path_not_found"
    assert data["resolved_path"] == str(absolute.resolve())
    assert data["base"] == "absolute"
    assert "абсолютного пути" in data["error"]


@pytest.mark.parametrize("tool,name", [(audio_edit_tool, "dummy.mp3"), (video_edit_tool, "dummy.mp4")])
def test_missing_output_parent_reports_resolved_path_and_base(fake_home, tool, name):
    dummy = fake_home / "Downloads" / name
    dummy.write_bytes(b"placeholder")
    target = fake_home / "Downloads" / "Нет папки" / f"out{Path(name).suffix}"

    data = payload(tool(
        "trim", input=f"Downloads/{name}", output=f"Downloads/Нет папки/out{Path(name).suffix}",
        duration=0.3, task_id=TASK_ID,
    ))

    assert data["code"] == "output_parent_missing"
    assert data["resolved_path"] == str(target.resolve())
    assert data["parent_path"] == str(target.resolve().parent)
    assert str(target.resolve()) in data["error"]
    assert str(target.resolve().parent) in data["error"]
    assert "Downloads/Нет папки" in data["error"]
    assert data["base"] == "home"
    assert "домашней папки" in data["error"]


def test_relative_paths_ignore_the_process_working_directory(fake_home, tmp_path, monkeypatch):
    """A ``Downloads`` folder in cwd must not shadow the one in the home folder."""
    cwd = tmp_path / "cwd"
    (cwd / "Downloads").mkdir(parents=True)
    (cwd / "Downloads" / "tone.mp3").write_bytes(b"cwd decoy")
    monkeypatch.chdir(cwd)

    data = payload(audio_edit_tool("probe", input="Downloads/tone.mp3", task_id=TASK_ID))

    assert data["code"] == "path_not_found"
    assert data["resolved_path"] == str((fake_home / "Downloads" / "tone.mp3").resolve())
    assert str(cwd) not in data["resolved_path"]


# ── speech_transcribe / subtitles_make share the same resolver ──────────────


def test_speech_transcribe_missing_relative_input_names_home_path(fake_home):
    missing = fake_home / "Downloads" / "Vau_missing.m4a"
    data = payload(speech_transcribe_tool(
        input="Downloads/Vau_missing.m4a", task_id=TASK_ID,
    ))

    assert data["code"] == "path_not_found"
    assert data["resolved_path"] == str(missing.resolve())
    assert str(missing.resolve()) in data["error"]
    assert "домашней папки" in data["error"]


def test_subtitles_make_reads_and_writes_relative_downloads_paths(fake_home):
    transcript = fake_home / "Downloads" / "transcript.json"
    transcript.write_text(
        json.dumps(
            {
                "duration_seconds": 2.0,
                "segments": [
                    {"start": 0.0, "end": 1.0, "text": "Привет"},
                    {"start": 1.2, "end": 1.9, "text": "Prism"},
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    data = payload(subtitles_make_tool(
        output="Downloads/transcript.srt",
        input="Downloads/transcript.json",
        task_id=TASK_ID,
    ))

    assert data["ok"] is True, data
    output = fake_home / "Downloads" / "transcript.srt"
    assert Path(data["output"]) == output.resolve()
    assert Path(data["source"]) == transcript.resolve()
    assert output.is_file()
    body = output.read_text(encoding="utf-8")
    assert "Привет" in body and "Prism" in body


def test_subtitles_make_missing_output_parent_names_home_path(fake_home):
    data = payload(subtitles_make_tool(
        output="Downloads/Нет папки/transcript.srt",
        segments=[{"start": 0.0, "end": 1.0, "text": "Привет"}],
        task_id=TASK_ID,
    ))

    assert data["code"] == "output_parent_missing"
    expected = fake_home / "Downloads" / "Нет папки" / "transcript.srt"
    assert data["resolved_path"] == str(expected.resolve())
    assert data["parent_path"] == str(expected.resolve().parent)
    assert str(expected.resolve()) in data["error"]
    assert "домашней папки" in data["error"]
