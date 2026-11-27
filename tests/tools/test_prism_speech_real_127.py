"""Real-artefact checks for the 0.1.7.14 speech and audio-probe fixes.

The 127 s mp3 is a local artefact, not a repository file.  It is the recording
that exposed both defects: cues with a 23 s hole and 3.36 s spans for single
words, and album art reported as a 400×400 video track at 90000 fps.  Tests
that need the audio skip when the file is absent, so CI stays hermetic; the
committed fixture holds the raw engine segments measured from that file.
"""

from __future__ import annotations

import json
import uuid
from pathlib import Path

import pytest

from tools import prism_speech_tools as speech
from tools.prism_media_audio import audio_edit_tool
from tools.prism_workspace import clear_workspace_scope, register_workspace_scope

REPO_ROOT = Path(__file__).resolve().parents[2]
REAL_FILE = Path.home() / "Downloads" / "Vau_Veronika_Maryana_Lokel_GDZ_Polnaya_versiya.mp3"
SEGMENTS_FIXTURE = Path(__file__).with_name("fixtures") / "prism_speech_127s_segments.json"
UNAVAILABLE_CODES = {"speech_model_missing", "speech_permission_denied", "unsupported_os"}

pytestmark = pytest.mark.macos_only


def _payload(raw: str) -> dict:
    value = json.loads(raw)
    assert isinstance(value, dict)
    return value


def _latest_helper() -> Path | None:
    """Newest compiled PrismSpeech in the local build trees, if any."""
    candidates: list[Path] = []
    for base, pattern in (
        (REPO_ROOT / "apps" / "macos" / "build", "*.app/Contents/Resources/PrismSpeech"),
        (REPO_ROOT / "apps" / "macos" / "build-licensed", "*/*.app/Contents/Resources/PrismSpeech"),
    ):
        if not base.is_dir():
            continue
        candidates.extend(path for path in base.glob(pattern) if path.is_file())
    return max(candidates, key=lambda path: path.stat().st_mtime) if candidates else None


@pytest.fixture
def workspace():
    task_id = f"prism-real-127-{uuid.uuid4().hex[:10]}"
    register_workspace_scope(task_id, Path.home() / "Downloads")
    try:
        yield task_id
    finally:
        clear_workspace_scope(task_id)


@pytest.mark.skipif(not REAL_FILE.is_file(), reason="the 127 s mp3 artefact is not on this host")
def test_real_127s_mp3_probe_reports_cover_art_not_a_video_track(workspace):
    data = _payload(audio_edit_tool("probe", input=str(REAL_FILE), task_id=workspace))

    assert data["ok"] is True, data
    assert data["metadata"]["duration_seconds"] == pytest.approx(127.464, abs=0.05)
    assert "video" not in data["metadata"]
    cover = data["metadata"]["cover"]
    assert cover["codec"] == "mjpeg"
    assert (cover["width"], cover["height"]) == (400, 400)
    assert cover["bytes"] > 10_000
    assert "fps" not in cover
    assert data["metadata"]["audio"]["codec"] == "mp3"


def test_real_127s_engine_segments_are_rebuilt_without_rewording():
    document = json.loads(SEGMENTS_FIXTURE.read_text(encoding="utf-8"))
    duration = float(document["duration_seconds"])
    original = " ".join(segment["text"] for segment in document["segments"])

    repaired, _quality = speech._repair_segment_timings(document["segments"], duration=duration)
    report = speech._timing_report(repaired, duration=duration)

    # The exact defects measured on the recording.
    assert report["largest_hole"] == pytest.approx(23.07, abs=0.01)
    assert report["bad_segments"] >= 2
    assert speech._should_rebuild_timings(report, duration=duration) is True

    rebuilt, details = speech._rebuild_uniform_timings(repaired, duration=duration)

    assert details["seconds_per_word"] == pytest.approx(1.127, abs=0.002)
    assert " ".join(segment["text"] for segment in rebuilt) == original
    assert [segment["text"] for segment in rebuilt] == [segment["text"] for segment in repaired]
    previous_end = rebuilt[0]["start"]
    for segment in rebuilt:
        assert segment["start"] == pytest.approx(previous_end, abs=0.001)
        assert segment["end"] > segment["start"]
        words = len(segment["text"].split())
        assert segment["end"] - segment["start"] <= speech.REBUILD_MAX_WORD_SECONDS * words + 1e-6
        previous_end = segment["end"]
    # 3.36 s for "как"/"на" and the 23 s hole are gone; the file still ends
    # where the engine heard the last word.
    assert max(
        segment["end"] - segment["start"]
        for segment in rebuilt
        if len(segment["text"].split()) == 1
    ) <= speech.REBUILD_MAX_WORD_SECONDS + 1e-6
    assert rebuilt[-1]["end"] == pytest.approx(119.22, abs=0.01)


@pytest.mark.skipif(not REAL_FILE.is_file(), reason="the 127 s mp3 artefact is not on this host")
def test_real_127s_transcription_returns_a_rebuilt_timeline(workspace, monkeypatch):
    helper = _latest_helper()
    if helper is None:
        pytest.skip("no compiled PrismSpeech helper in apps/macos/build")
    monkeypatch.setenv("PRISM_SPEECH_HELPER", str(helper))

    result = _payload(
        speech.speech_transcribe_tool(
            str(REAL_FILE), language="ru-RU", include_words=True, timeout=300, task_id=workspace
        )
    )
    if not result.get("ok"):
        if result.get("code") in UNAVAILABLE_CODES:
            pytest.skip(f"native speech unavailable: {result.get('code')}: {result.get('error')}")
        pytest.fail(f"speech_transcribe failed on the 127 s artefact: {result}")

    assert result["quality"]["timing_rebuilt"] is True
    assert result["quality"]["degraded"] is True
    assert result["segments"], "no segments"
    assert " ".join(segment["text"] for segment in result["segments"]) == " ".join(
        result["text"].split()
    )

    previous_end = result["segments"][0]["start"]
    for segment in result["segments"]:
        assert segment["start"] == pytest.approx(previous_end, abs=0.001)
        assert segment["end"] > segment["start"]
        words = len(segment["text"].split())
        assert segment["end"] - segment["start"] <= speech.REBUILD_MAX_WORD_SECONDS * words + 1e-6
        previous_end = segment["end"]

    assert result["words"], "include_words requested but no words returned"
    previous_word_end = 0.0
    for word in result["words"]:
        assert word["end"] > word["start"] >= previous_word_end - 0.001
        assert word["end"] - word["start"] <= speech.REBUILD_MAX_WORD_SECONDS + 1e-6
        previous_word_end = word["end"]
    assert result["duration_seconds"] == pytest.approx(127.464, abs=0.1)
