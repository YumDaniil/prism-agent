"""Prism speech tools: helper contract, error mapping, and subtitle authoring.

The Swift helper is replaced by a Python stand-in and ffmpeg/ffprobe are
stubbed, so every branch is exercised hermetically.  The real on-device engine
is covered by ``test_prism_speech_smoke.py``.
"""

from __future__ import annotations

import json
import os
import uuid
import wave
from pathlib import Path

import pytest

from tools import prism_action_approval as approval_gate
import tools.prism_speech_tools as speech
from tools.prism_speech_tools import speech_transcribe_tool, subtitles_make_tool
from tools.prism_workspace import clear_workspace_scope, register_workspace_scope

pytestmark = pytest.mark.macos_only

FAKE_HELPER = r'''#!{python}
import json
import os
import sys
import time
from pathlib import Path

args = sys.argv[1:]


def value(name):
    if name in args:
        index = args.index(name)
        if index + 1 < len(args):
            return args[index + 1]
    return None


record = os.environ.get("FAKE_SPEECH_ARGV")
if record:
    Path(record).write_text(json.dumps(args), encoding="utf-8")

mode = os.environ.get("FAKE_SPEECH_MODE", "ok")
if mode == "sleep":
    time.sleep(10)
    sys.exit(0)
if mode == "error":
    print(json.dumps({{
        "ok": False,
        "code": os.environ.get("FAKE_SPEECH_CODE", "speech_failed"),
        "error": os.environ.get("FAKE_SPEECH_ERROR", "boom"),
        "locale": value("--locale"),
    }}))
    sys.exit(int(os.environ.get("FAKE_SPEECH_EXIT", "5")))
if mode == "garbage":
    print("SpeechAnalyzer: warning without JSON")
    sys.exit(0)
if mode == "empty":
    sys.exit(0)
if mode == "no-speech":
    print(json.dumps({{
        "ok": False,
        "code": "speech_no_speech",
        "error": "No speech was recognised in the audio",
        "locale": value("--locale"),
    }}))
    sys.exit(8)
if mode == "no-segments":
    print(json.dumps({{
        "ok": True,
        "engine": "SpeechAnalyzer/SpeechTranscriber",
        "locale": value("--locale"),
        "on_device": True,
        "duration": 3.2,
        "text": "",
        "segments": [],
        "word_count": 0,
    }}))
    sys.exit(0)

if mode == "anomalies":
    print(json.dumps({{
        "ok": True,
        "command": "transcribe",
        "engine": "SpeechAnalyzer/SpeechTranscriber",
        "locale": value("--locale") or "ru-RU",
        "on_device": True,
        "duration": 40.0,
        "text": "Привет это на как проверка речи конец точка",
        "segments": [
            {{"text": "Привет", "start": 0.0, "end": 0.4}},
            {{"text": "это", "start": 0.4, "end": 0.8}},
            {{"text": "на", "start": 0.8, "end": 8.5}},
            {{"text": "как", "start": 8.5, "end": 20.2}},
            {{"text": "проверка", "start": 20.2, "end": 20.6}},
            {{"text": "речи", "start": 20.6, "end": 21.0}},
            {{"text": "конец", "start": 30.0, "end": 30.0}},
            {{"text": "точка", "start": 30.0, "end": 30.4}},
        ],
        "words": [
            {{"text": "Привет", "start": 0.0, "end": 0.4, "confidence": 0.91}},
            {{"text": "это", "start": 0.4, "end": 0.8, "confidence": 0.92}},
            {{"text": "на", "start": 0.8, "end": 8.5, "confidence": 0.71}},
            {{"text": "как", "start": 8.5, "end": 20.2, "confidence": 0.64}},
            {{"text": "проверка", "start": 20.2, "end": 20.6, "confidence": 0.88}},
            {{"text": "речи", "start": 20.6, "end": 21.0, "confidence": 0.87}},
            {{"text": "конец", "start": 30.0, "end": 30.0, "confidence": 0.55}},
            {{"text": "точка", "start": 30.0, "end": 30.4, "confidence": 0.79}},
        ],
        "word_count": 8,
    }}, ensure_ascii=False))
    sys.exit(0)

locale = value("--locale") or "ru-RU"
text = "Привет, это проверка распознавания речи."
print(json.dumps({{
    "ok": True,
    "command": "transcribe",
    "engine": "SpeechAnalyzer/DictationTranscriber",
    "locale": locale,
    "on_device": True,
    "duration": 3.2,
    "text": text,
    "segments": [
        {{"text": "Привет, это проверка", "start": 0.0, "end": 1.6}},
        {{"text": "распознавания речи.", "start": 1.6, "end": 3.1}},
    ],
    "words": [
        {{"text": "Привет,", "start": 0.0, "end": 0.5, "confidence": 0.91}},
        {{"text": "это", "start": 0.5, "end": 0.8, "confidence": 0.93}},
        {{"text": "проверка", "start": 0.8, "end": 1.6, "confidence": 0.89}},
        {{"text": "распознавания", "start": 1.6, "end": 2.5, "confidence": 0.95}},
        {{"text": "речи.", "start": 2.5, "end": 3.1, "confidence": 0.96}},
    ],
    "word_count": 5,
}}, ensure_ascii=False))
'''


def _payload(raw: str) -> dict:
    value = json.loads(raw)
    assert isinstance(value, dict)
    return value


def _write_wav(path: Path, seconds: float = 3.2) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(16000)
        handle.writeframes(b"\x00\x00" * int(16000 * seconds))
    return path


@pytest.fixture
def workspace(tmp_path):
    task_id = f"prism-speech-test-{uuid.uuid4().hex[:10]}"
    register_workspace_scope(task_id, tmp_path)
    try:
        yield tmp_path, task_id
    finally:
        clear_workspace_scope(task_id)


@pytest.fixture
def helper(tmp_path):
    """Executable Python stand-in; ``/usr/bin/env`` survives spaces in the repo path."""
    script = tmp_path / "fake-speech-helper"
    script.write_text(FAKE_HELPER.format(python="/usr/bin/env python3"), encoding="utf-8")
    script.chmod(0o755)
    return script


@pytest.fixture(autouse=True)
def _clear_override(monkeypatch):
    for name in (
        "PRISM_SPEECH_HELPER",
        "FAKE_SPEECH_MODE",
        "FAKE_SPEECH_CODE",
        "FAKE_SPEECH_EXIT",
        "FAKE_SPEECH_ERROR",
        "FAKE_SPEECH_ARGV",
    ):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture(autouse=True)
def _stub_media(monkeypatch):
    """No ffmpeg/ffprobe in unit tests; the smoke test uses the real binaries."""

    def fake_probe(path):
        return {
            "path": str(path),
            "bytes": Path(path).stat().st_size,
            "format": "wav",
            "duration_seconds": 3.2,
            "streams": 1,
            "audio": {
                "codec": "pcm_s16le",
                "sample_rate": 16000,
                "channels": 1,
                "channel_layout": "mono",
                "bit_rate": 256000,
            },
        }

    def fake_extract(source, target, *, duration):
        _write_wav(target, seconds=min(3.2, max(0.1, duration)))

    monkeypatch.setattr(speech.media, "probe_media", fake_probe)
    monkeypatch.setattr(speech, "_extract_wav", fake_extract)


@pytest.fixture
def accept(monkeypatch):
    calls: list[tuple] = []

    def approve(tool_name, arguments, **kwargs):
        calls.append((tool_name, arguments, kwargs))
        return None

    monkeypatch.setattr(approval_gate, "request_prism_action_approval", approve)
    return calls


@pytest.fixture
def deny(monkeypatch):
    monkeypatch.setattr(
        approval_gate,
        "request_prism_action_approval",
        lambda *args, **kwargs: "Пользователь запретил запись файла",
    )


def _audio(root: Path, name: str = "clip.wav") -> Path:
    target = root / name
    target.write_bytes(b"RIFF....WAVEfmt ")
    return target


class TestHelperDiscovery:
    def test_env_override_is_honoured(self, helper, monkeypatch):
        monkeypatch.setenv("PRISM_SPEECH_HELPER", str(helper))
        assert speech.speech_helper_path() == str(helper)

    def test_env_override_to_missing_file_is_named(self, tmp_path, monkeypatch):
        monkeypatch.setenv("PRISM_SPEECH_HELPER", str(tmp_path / "gone"))
        with pytest.raises(speech.SpeechToolError) as caught:
            speech.speech_helper_path()
        assert caught.value.code == "speech_helper_missing"
        assert "PRISM_SPEECH_HELPER" in caught.value.detail

    def test_bundle_resources_are_found_next_to_interpreter(self, tmp_path, monkeypatch):
        resources = tmp_path / "Prism Agent.app" / "Contents" / "Resources"
        interpreter = resources / "PrismRuntime" / "Python" / "bin" / "python3.11"
        interpreter.parent.mkdir(parents=True)
        interpreter.write_text("", encoding="utf-8")
        binary = resources / "PrismSpeech"
        binary.write_text("#!/bin/sh\n", encoding="utf-8")
        binary.chmod(0o755)
        monkeypatch.setattr(speech, "_sys_executable", lambda: str(interpreter))
        assert speech.speech_helper_path() == str(binary)

    def test_missing_helper_names_the_rebuild(self, monkeypatch):
        monkeypatch.setattr(speech, "_helper_candidates", lambda: [])
        monkeypatch.setattr(speech.shutil, "which", lambda _name: None)
        with pytest.raises(speech.SpeechToolError) as caught:
            speech.speech_helper_path()
        assert caught.value.code == "speech_helper_missing"
        assert "Пересоберите" in speech.error_text("speech_helper_missing")


class TestSpeechTranscribe:
    def test_success_returns_text_segments_and_engine(self, workspace, helper, monkeypatch):
        root, task_id = workspace
        record = root / "argv.json"
        monkeypatch.setenv("PRISM_SPEECH_HELPER", str(helper))
        monkeypatch.setenv("FAKE_SPEECH_ARGV", str(record))

        result = _payload(speech_transcribe_tool(str(_audio(root)), task_id=task_id))
        assert result["ok"] is True, result
        assert result["language"] == "ru-RU"
        assert result["engine"] == "SpeechAnalyzer/DictationTranscriber"
        assert result["on_device"] is True
        assert result["text"].startswith("Привет")
        assert len(result["segments"]) == 2
        assert result["segments"][0]["start"] == 0.0
        assert result["segments"][1]["end"] > result["segments"][1]["start"]
        assert "words" not in result
        assert result["quality"] == {"suspicious_segments": 0, "degraded": False}
        assert result["verification"]["source"] == "PrismSpeech"

        argv = json.loads(record.read_text(encoding="utf-8"))
        assert argv[0] == "transcribe"
        assert argv[argv.index("--locale") + 1] == "ru-RU"
        assert argv[argv.index("--engine") + 1] == "auto"
        assert argv[argv.index("--timeout") + 1] == "120"
        assert "--words" not in argv
        # The helper receives a normalised temp WAV, not the original container.
        assert argv[argv.index("--input") + 1].endswith("audio.wav")

    def test_absurd_engine_timings_are_repaired_and_reported(
        self, workspace, helper, monkeypatch
    ):
        """A 7.7 s / 11.7 s one-word segment must not become a subtitle cue."""
        root, task_id = workspace
        monkeypatch.setenv("PRISM_SPEECH_HELPER", str(helper))
        monkeypatch.setenv("FAKE_SPEECH_MODE", "anomalies")
        # The synthetic payload says 40 s; the shared fixture's 3.2 s probe
        # would clamp every segment and hide the repair.
        monkeypatch.setattr(
            speech.media,
            "probe_media",
            lambda _path: {
                "duration_seconds": 40.0,
                "streams": 1,
                "audio": {"codec": "pcm_s16le", "sample_rate": 16000, "channels": 1},
            },
        )

        result = _payload(speech_transcribe_tool(str(_audio(root)), task_id=task_id))

        assert result["ok"] is True, result
        assert result["quality"] == {"suspicious_segments": 3, "degraded": True, "timing_rebuilt": True}
        # The full wording survives, exactly as the engine returned it.
        assert result["text"] == "Привет это на как проверка речи конец точка"
        assert " ".join(s["text"] for s in result["segments"]) == result["text"]

        previous_end = 0.0
        for segment in result["segments"]:
            assert segment["end"] > segment["start"]
            assert segment["start"] >= previous_end - 0.001
            previous_end = segment["end"]
            words = max(1, len(segment["text"].split()))
            # Rebuilt timelines cap every word at 1.5 s, so a 7.7 s or 11.7 s
            # one-word range cannot reach subtitles_make.
            assert segment["end"] - segment["start"] <= 1.5 * words + 1e-6

        # A zero-length word is glued forward instead of being dropped.
        assert result["segments"][-1]["text"] == "конец точка"
        # And the repaired segments are what subtitles_make receives.
        assert all(
            segment["text"] and segment["start"] < segment["end"]
            for segment in result["segments"]
        )

    def test_include_words_requests_and_keeps_timings(self, workspace, helper, monkeypatch):
        root, task_id = workspace
        record = root / "argv-words.json"
        monkeypatch.setenv("PRISM_SPEECH_HELPER", str(helper))
        monkeypatch.setenv("FAKE_SPEECH_ARGV", str(record))

        result = _payload(
            speech_transcribe_tool(str(_audio(root)), include_words=True, task_id=task_id)
        )
        assert result["ok"] is True, result
        assert "--words" in json.loads(record.read_text(encoding="utf-8"))
        assert len(result["words"]) == 5
        assert result["words"][0]["text"] == "Привет,"
        assert 0.0 <= result["words"][0]["confidence"] <= 1.0

    def test_include_words_follows_a_rebuilt_timeline(self, workspace, helper, monkeypatch):
        root, task_id = workspace
        monkeypatch.setenv("PRISM_SPEECH_HELPER", str(helper))
        monkeypatch.setenv("FAKE_SPEECH_MODE", "anomalies")
        monkeypatch.setattr(
            speech.media,
            "probe_media",
            lambda _path: {
                "duration_seconds": 40.0,
                "streams": 1,
                "audio": {"codec": "pcm_s16le", "sample_rate": 16000, "channels": 1},
            },
        )

        result = _payload(
            speech_transcribe_tool(str(_audio(root)), include_words=True, task_id=task_id)
        )

        assert result["ok"] is True, result
        assert result["quality"]["timing_rebuilt"] is True
        words = result["words"]
        assert [word["text"] for word in words] == result["text"].split()
        assert words[0]["start"] == result["segments"][0]["start"]
        assert words[-1]["end"] == result["segments"][-1]["end"]
        assert words[0]["confidence"] == pytest.approx(0.91)
        previous_end = 0.0
        for word in words:
            assert word["end"] > word["start"] >= previous_end - 0.001
            assert word["end"] - word["start"] <= speech.REBUILD_MAX_WORD_SECONDS + 1e-6
            previous_end = word["end"]
        # Every rebuilt cue starts on a word boundary.
        starts = {word["start"] for word in words}
        assert all(segment["start"] in starts for segment in result["segments"])

    def test_language_is_normalised_and_validated(self, workspace, helper, monkeypatch):
        root, task_id = workspace
        monkeypatch.setenv("PRISM_SPEECH_HELPER", str(helper))
        result = _payload(
            speech_transcribe_tool(str(_audio(root)), language="en_US", task_id=task_id)
        )
        assert result["ok"] is True, result
        assert result["language"] == "en-US"

        bad = _payload(speech_transcribe_tool(str(_audio(root)), language="xx-!", task_id=task_id))
        assert bad["ok"] is False
        assert bad["code"] == "language_invalid"

    def test_unsupported_extension_is_rejected_before_the_helper(self, workspace):
        root, task_id = workspace
        target = root / "notes.txt"
        target.write_text("nope", encoding="utf-8")
        result = _payload(speech_transcribe_tool(str(target), task_id=task_id))
        assert result["code"] == "unsupported_input"
        assert ".txt" in result["error"]

    def test_file_outside_workspace_is_rejected(self, workspace, helper, monkeypatch, tmp_path_factory):
        _root, task_id = workspace
        monkeypatch.setenv("PRISM_SPEECH_HELPER", str(helper))
        outside_root = tmp_path_factory.mktemp("speech-outside")
        outside = _audio(outside_root, "outside.wav")
        result = _payload(speech_transcribe_tool(str(outside), task_id=task_id))
        assert result["code"] == "path_outside_workspace"

    @pytest.mark.parametrize(
        ("code", "exit_code", "message"),
        [
            ("speech_permission_denied", 6, "Speech recognition is not authorised"),
            ("speech_model_missing", 7, "No on-device speech model is installed"),
            ("unsupported_locale", 4, "Locale is not supported by the on-device engine"),
            ("speech_failed", 5, "Speech analysis failed"),
        ],
    )
    def test_helper_error_codes_are_preserved(
        self, workspace, helper, monkeypatch, code, exit_code, message
    ):
        root, task_id = workspace
        monkeypatch.setenv("PRISM_SPEECH_HELPER", str(helper))
        monkeypatch.setenv("FAKE_SPEECH_MODE", "error")
        monkeypatch.setenv("FAKE_SPEECH_CODE", code)
        monkeypatch.setenv("FAKE_SPEECH_EXIT", str(exit_code))
        monkeypatch.setenv("FAKE_SPEECH_ERROR", message)

        result = _payload(speech_transcribe_tool(str(_audio(root)), language="de-DE", task_id=task_id))
        assert result["ok"] is False
        assert result["code"] == code
        assert result["detail"] == message
        if code == "speech_model_missing":
            assert "de-DE" in result["error"] or "de-DE" in result["detail"]

    def test_no_speech_is_a_named_error(self, workspace, helper, monkeypatch):
        root, task_id = workspace
        monkeypatch.setenv("PRISM_SPEECH_HELPER", str(helper))
        monkeypatch.setenv("FAKE_SPEECH_MODE", "no-speech")
        result = _payload(speech_transcribe_tool(str(_audio(root)), task_id=task_id))
        assert result["ok"] is False
        assert result["code"] == "speech_no_speech"
        assert "речь" in result["error"]

    @pytest.mark.parametrize(
        "code",
        [
            "speech_no_speech",
            "speech_model_missing",
            "speech_permission_denied",
            "unsupported_locale",
            "speech_failed",
        ],
    )
    def test_tool_call_bridge_preserves_the_typed_code(self, monkeypatch, code):
        """A batched tool_call must not flatten a speech code to TOOL_ERROR.

        The bridge turns ``{"error": "<text>"}`` into ``{code, message}``; before
        0.1.7.6 it used the literal ``TOOL_ERROR`` and dropped ``code``, so the
        model could not tell "no speech" from a missing model or a refusal.
        """
        import model_tools
        from tools.tool_search import dispatch_local_batch

        def fake_handle(function_name, arguments, **_kwargs):
            if function_name == "speech_transcribe":
                return json.dumps(
                    {"ok": False, "error": "В аудио не распознана речь", "code": code},
                    ensure_ascii=False,
                )
            return json.dumps({"ok": True, "action": "probe"})

        monkeypatch.setattr(model_tools, "handle_function_call", fake_handle)
        raw = dispatch_local_batch(
            [
                {"name": "speech_transcribe", "arguments": {"input": "tone.wav"}},
                {"name": "video_edit", "arguments": {"action": "probe"}},
            ],
            {"task_id": "t", "session_id": "t", "tool_call_id": "call-1"},
            user_task=None,
            enabled_tools=None,
            middleware_trace=[],
            enabled_toolsets=None,
            disabled_toolsets=None,
        )
        entry = json.loads(raw)["results"][0]
        assert entry["error"]["code"] == code
        assert entry["error"]["message"] == "В аудио не распознана речь"

    def test_empty_segments_are_no_speech(self, workspace, helper, monkeypatch):
        root, task_id = workspace
        monkeypatch.setenv("PRISM_SPEECH_HELPER", str(helper))
        monkeypatch.setenv("FAKE_SPEECH_MODE", "no-segments")
        result = _payload(speech_transcribe_tool(str(_audio(root)), task_id=task_id))
        assert result["code"] == "speech_no_speech"

    def test_garbage_helper_output_is_named(self, workspace, helper, monkeypatch):
        root, task_id = workspace
        monkeypatch.setenv("PRISM_SPEECH_HELPER", str(helper))
        monkeypatch.setenv("FAKE_SPEECH_MODE", "garbage")
        result = _payload(speech_transcribe_tool(str(_audio(root)), task_id=task_id))
        assert result["code"] == "speech_helper_failed"

    def test_helper_timeout_is_named(self, helper, monkeypatch):
        monkeypatch.setenv("PRISM_SPEECH_HELPER", str(helper))
        monkeypatch.setenv("FAKE_SPEECH_MODE", "sleep")
        with pytest.raises(speech.SpeechToolError) as caught:
            speech.run_speech_helper(["transcribe"], timeout=1.0)
        assert caught.value.code == "speech_timeout"

    def test_missing_audio_stream_is_rejected(self, workspace, helper, monkeypatch):
        root, task_id = workspace
        monkeypatch.setenv("PRISM_SPEECH_HELPER", str(helper))
        monkeypatch.setattr(
            speech.media,
            "probe_media",
            lambda _path: {"duration_seconds": 1.0, "streams": 1, "video": {"codec": "h264"}},
        )
        result = _payload(speech_transcribe_tool(str(_audio(root)), task_id=task_id))
        assert result["code"] == "input_no_audio"

    def test_transcript_json_is_written_and_verifiable(self, workspace, helper, monkeypatch, accept):
        root, task_id = workspace
        monkeypatch.setenv("PRISM_SPEECH_HELPER", str(helper))
        destination = root / "transcript.json"

        result = _payload(
            speech_transcribe_tool(
                str(_audio(root)), include_words=True, output=str(destination), task_id=task_id
            )
        )
        assert result["ok"] is True, result
        assert result["transcript_path"] == str(destination)
        document = json.loads(destination.read_text(encoding="utf-8"))
        assert document["tool"] == "speech_transcribe"
        assert document["language"] == "ru-RU"
        assert len(document["segments"]) == 2
        assert len(document["words"]) == 5
        assert document["quality"] == {"suspicious_segments": 0, "degraded": False}
        assert accept == []

    def test_transcript_overwrite_needs_intent_and_approval(
        self, workspace, helper, monkeypatch, accept, deny
    ):
        root, task_id = workspace
        monkeypatch.setenv("PRISM_SPEECH_HELPER", str(helper))
        destination = root / "transcript.json"
        destination.write_text("old", encoding="utf-8")

        blocked = _payload(
            speech_transcribe_tool(str(_audio(root)), output=str(destination), task_id=task_id)
        )
        assert blocked["code"] == "output_exists"

        # overwrite=true but the user refuses: nothing may be replaced.
        root_deny = root
        monkeypatch.setattr(
            approval_gate,
            "request_prism_action_approval",
            lambda *args, **kwargs: "Пользователь запретил запись файла",
        )
        denied = _payload(
            speech_transcribe_tool(
                str(_audio(root_deny)), output=str(destination), overwrite=True, task_id=task_id
            )
        )
        assert denied["code"] == "approval_denied"
        assert destination.read_text(encoding="utf-8") == "old"

    def test_transcript_output_extension_is_json_only(self, workspace, helper, monkeypatch):
        root, task_id = workspace
        monkeypatch.setenv("PRISM_SPEECH_HELPER", str(helper))
        result = _payload(
            speech_transcribe_tool(
                str(_audio(root)), output=str(root / "transcript.txt"), task_id=task_id
            )
        )
        assert result["code"] == "output_extension_unsupported"


class TestSubtitlesMake:
    SEGMENTS = [
        {"text": "Привет, это Prism.", "start": 0.0, "end": 2.0},
        {"text": "Распознавание речи работает без интернета.", "start": 2.0, "end": 6.0},
    ]

    def test_srt_has_numbered_cues_and_comma_timestamps(self, workspace):
        root, task_id = workspace
        destination = root / "subtitles.srt"
        result = _payload(
            subtitles_make_tool(str(destination), segments=self.SEGMENTS, task_id=task_id)
        )
        assert result["ok"] is True, result
        assert result["format"] == "srt"
        assert result["cue_count"] == 2
        raw = destination.read_text(encoding="utf-8")
        assert raw.startswith("1\n00:00:00,000 --> ")
        assert "\n2\n" in raw
        assert "Привет, это Prism." in raw
        assert result["verification"]["verified"] is True
        assert result["verification"]["monotonic"] is True

    def test_vtt_has_header_and_dot_timestamps(self, workspace):
        root, task_id = workspace
        destination = root / "subtitles.vtt"
        result = _payload(subtitles_make_tool(str(destination), segments=self.SEGMENTS, task_id=task_id))
        assert result["ok"] is True, result
        raw = destination.read_text(encoding="utf-8")
        assert raw.startswith("WEBVTT\n\n")
        assert "00:00:00.000 --> 00:00:02.000" in raw
        assert "," not in raw.split("\n")[2]

    def test_long_phrases_split_into_short_cues(self, workspace):
        root, task_id = workspace
        destination = root / "long.srt"
        long_text = (
            "Привет, это Prism. Распознавание речи работает без интернета. "
            "Сейчас мы сделаем субтитры для длинного видео, чтобы каждая реплика "
            "была короткой и читаемой."
        )
        result = _payload(
            subtitles_make_tool(
                str(destination),
                segments=[{"text": long_text, "start": 0.0, "end": 20.0}],
                format="srt",
                max_line_length=32,
                max_lines=2,
                max_duration=5.0,
                task_id=task_id,
            )
        )
        assert result["ok"] is True, result
        assert result["cue_count"] >= 4
        assert result["longest_line"] <= 32
        raw = destination.read_text(encoding="utf-8")
        assert raw.count(" --> ") == result["cue_count"]

    def test_line_limit_is_respected(self, workspace):
        root, task_id = workspace
        destination = root / "wrapped.srt"
        result = _payload(
            subtitles_make_tool(
                str(destination),
                segments=[{"text": "one two three four five six seven eight nine ten", "start": 0, "end": 4}],
                max_line_length=15,
                max_lines=2,
                task_id=task_id,
            )
        )
        assert result["ok"] is True, result
        for line in destination.read_text(encoding="utf-8").splitlines():
            if "-->" in line or line.isdigit() or not line:
                continue
            assert len(line) <= 15

    def test_line_limit_splits_unbreakable_tokens(self, workspace):
        root, task_id = workspace
        destination = root / "url.srt"
        long_word = "https://example.com/" + "a" * 60
        result = _payload(
            subtitles_make_tool(
                str(destination),
                segments=[{"text": f"link {long_word} done", "start": 0, "end": 4}],
                max_line_length=20,
                max_lines=2,
                task_id=task_id,
            )
        )
        assert result["ok"] is True, result
        assert result["longest_line"] <= 20
        for line in destination.read_text(encoding="utf-8").splitlines():
            if "-->" in line or line.isdigit() or not line:
                continue
            assert len(line) <= 20

    def test_cue_duration_limit_is_enforced(self, workspace):
        root, task_id = workspace
        destination = root / "duration.srt"
        result = _payload(
            subtitles_make_tool(
                str(destination),
                segments=[{"text": "one two three four five six seven eight nine ten", "start": 0, "end": 30}],
                max_duration=4.0,
                max_line_length=40,
                max_lines=2,
                task_id=task_id,
            )
        )
        assert result["ok"] is True, result
        raw = destination.read_text(encoding="utf-8")
        times = [
            line.split(" --> ")
            for line in raw.splitlines()
            if " --> " in line
        ]
        assert times
        for left, right in times:
            start = speech._parse_timestamp(left)
            end = speech._parse_timestamp(right)
            assert end - start <= 4.0 + 0.001

    def test_output_without_extension_is_rejected(self, workspace):
        root, task_id = workspace
        result = _payload(
            subtitles_make_tool(
                str(root / "subtitles"), segments=self.SEGMENTS, format="srt", task_id=task_id
            )
        )
        assert result["code"] == "output_extension_unsupported"

    def test_transcript_json_path_is_accepted(self, workspace):
        root, task_id = workspace
        transcript = root / "speech.json"
        transcript.write_text(
            json.dumps(
                {
                    "language": "en-US",
                    "duration_seconds": 6.0,
                    "segments": [
                        {"text": "Hello, this is Prism.", "start": 0.0, "end": 3.0},
                        {"text": "Subtitles are ready.", "start": 3.0, "end": 6.0},
                    ],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        destination = root / "from-json.srt"
        result = _payload(
            subtitles_make_tool(str(destination), input=str(transcript), task_id=task_id)
        )
        assert result["ok"] is True, result
        assert result["language"] == "en-US"
        assert result["cue_count"] == 2
        assert "Subtitles are ready." in destination.read_text(encoding="utf-8")

    def test_segments_are_required_and_conflict_is_rejected(self, workspace):
        root, task_id = workspace
        missing = _payload(subtitles_make_tool(str(root / "x.srt"), task_id=task_id))
        assert missing["code"] == "segments_required"

        conflict = _payload(
            subtitles_make_tool(
                str(root / "x.srt"), segments=self.SEGMENTS, input=str(root / "t.json"), task_id=task_id
            )
        )
        assert conflict["code"] == "segments_conflict"

    def test_invalid_segments_are_rejected(self, workspace):
        root, task_id = workspace
        result = _payload(
            subtitles_make_tool(
                str(root / "bad.srt"),
                segments=[{"text": "bad", "start": 5.0, "end": 1.0}],
                task_id=task_id,
            )
        )
        assert result["code"] == "segments_invalid"
        assert "end" in result["detail"]

    def test_empty_segments_are_rejected(self, workspace):
        root, task_id = workspace
        result = _payload(subtitles_make_tool(str(root / "empty.srt"), segments=[], task_id=task_id))
        assert result["code"] == "cue_empty"

    def test_format_mismatch_is_rejected(self, workspace):
        root, task_id = workspace
        result = _payload(
            subtitles_make_tool(
                str(root / "subtitles.srt"), segments=self.SEGMENTS, format="vtt", task_id=task_id
            )
        )
        assert result["code"] == "format_mismatch"

    def test_unknown_format_is_rejected(self, workspace):
        root, task_id = workspace
        result = _payload(
            subtitles_make_tool(
                str(root / "subtitles.ass"), segments=self.SEGMENTS, format="ass", task_id=task_id
            )
        )
        assert result["code"] == "format_unsupported"

    def test_existing_subtitles_need_overwrite_and_approval(self, workspace, deny):
        root, task_id = workspace
        destination = root / "existing.srt"
        destination.write_text("old", encoding="utf-8")

        blocked = _payload(
            subtitles_make_tool(str(destination), segments=self.SEGMENTS, task_id=task_id)
        )
        assert blocked["code"] == "output_exists"

        denied = _payload(
            subtitles_make_tool(
                str(destination), segments=self.SEGMENTS, overwrite=True, task_id=task_id
            )
        )
        assert denied["code"] == "approval_denied"
        assert destination.read_text(encoding="utf-8") == "old"

    def test_overwrite_with_acceptance_replaces_the_file(self, workspace, accept):
        root, task_id = workspace
        destination = root / "replace.srt"
        destination.write_text("old", encoding="utf-8")
        result = _payload(
            subtitles_make_tool(
                str(destination), segments=self.SEGMENTS, overwrite=True, task_id=task_id
            )
        )
        assert result["ok"] is True, result
        assert "Привет" in destination.read_text(encoding="utf-8")
        assert accept and accept[0][0] == "subtitles_make"

    def test_output_outside_workspace_is_rejected(self, workspace, tmp_path_factory):
        _root, task_id = workspace
        outside_root = tmp_path_factory.mktemp("subtitle-outside")
        result = _payload(
            subtitles_make_tool(str(outside_root / "outside.srt"), segments=self.SEGMENTS, task_id=task_id)
        )
        assert result["code"] == "path_outside_workspace"

    def test_verification_rejects_overlapping_file(self, tmp_path):
        broken = tmp_path / "broken.srt"
        broken.write_text(
            "1\n00:00:05,000 --> 00:00:06,000\nlater\n\n"
            "2\n00:00:01,000 --> 00:00:02,000\nearlier\n",
            encoding="utf-8",
        )
        with pytest.raises(speech.SpeechToolError) as caught:
            speech._verify_subtitles(broken, "srt")
        assert caught.value.code == "verification_failed"


class TestSegmentQualityRepair:
    """Synthetic segment tables for the engine-timing repair (0.1.7.11)."""

    def test_clean_segments_are_not_touched_or_flagged(self):
        segments = [
            {"text": "один", "start": 0.0, "end": 0.4},
            {"text": "два", "start": 0.4, "end": 0.8},
            {"text": "три", "start": 0.8, "end": 1.2},
        ]

        repaired, quality = speech._repair_segment_timings(segments, duration=5.0)

        assert quality == {"suspicious_segments": 0, "degraded": False}
        assert repaired == segments

    def test_an_overlong_word_is_shortened_to_the_median_ceiling(self):
        segments = [
            {"text": "один", "start": 0.0, "end": 0.4},
            {"text": "два", "start": 0.4, "end": 0.8},
            {"text": "на", "start": 0.8, "end": 8.5},  # 7.7 s for one word
            {"text": "три", "start": 8.5, "end": 8.9},
        ]

        repaired, quality = speech._repair_segment_timings(segments, duration=20.0)

        assert quality == {"suspicious_segments": 1, "degraded": True}
        assert [s["text"] for s in repaired] == ["один", "два", "на", "три"]
        assert repaired[2]["end"] - repaired[2]["start"] == pytest.approx(2.5)
        assert repaired[2]["start"] == pytest.approx(0.8)
        # The words after the repaired cue are not clipped or reordered.
        assert repaired[3]["start"] >= repaired[2]["end"]

    def test_a_zero_length_segment_is_glued_forward(self):
        segments = [
            {"text": "один", "start": 0.0, "end": 0.4},
            {"text": " broken ", "start": 1.0, "end": 1.0},
            {"text": "два", "start": 1.2, "end": 1.6},
        ]

        repaired, quality = speech._repair_segment_timings(segments, duration=5.0)

        assert quality == {"suspicious_segments": 1, "degraded": True}
        assert [s["text"] for s in repaired] == ["один", "broken два"]
        assert " ".join(s["text"] for s in repaired) == "один broken два"
        assert all(s["end"] > s["start"] for s in repaired)

    def test_a_negative_span_is_glued_forward_too(self):
        segments = [
            {"text": "начало", "start": 0.0, "end": 0.5},
            {"text": "сбой", "start": 2.0, "end": 1.5},
            {"text": "конец", "start": 2.0, "end": 2.5},
        ]

        repaired, quality = speech._repair_segment_timings(segments, duration=5.0)

        assert quality["suspicious_segments"] == 1
        assert [s["text"] for s in repaired] == ["начало", "сбой конец"]
        assert repaired[1]["start"] == pytest.approx(2.0)

    def test_a_trailing_broken_segment_is_glued_backwards(self):
        segments = [
            {"text": "фраза", "start": 0.0, "end": 0.5},
            {"text": "хвост", "start": 1.0, "end": 1.0},
        ]

        repaired, quality = speech._repair_segment_timings(segments, duration=5.0)

        assert quality["suspicious_segments"] == 1
        assert [s["text"] for s in repaired] == ["фраза хвост"]
        assert repaired[0]["end"] > repaired[0]["start"]

    def test_a_single_broken_segment_still_gets_a_usable_span(self):
        repaired, quality = speech._repair_segment_timings(
            [{"text": "одно", "start": 3.0, "end": 3.0}], duration=5.0
        )

        assert quality == {"suspicious_segments": 1, "degraded": True}
        assert repaired[0]["start"] == 3.0
        assert repaired[0]["end"] > repaired[0]["start"]

    def test_repairs_keep_every_word_of_a_messy_transcript(self):
        segments = [
            {"text": "Привет", "start": 0.0, "end": 0.4},
            {"text": "это", "start": 0.4, "end": 0.8},
            {"text": "на", "start": 0.8, "end": 8.5},
            {"text": "как", "start": 8.5, "end": 20.2},
            {"text": "проверка", "start": 20.2, "end": 20.6},
            {"text": "речи", "start": 20.6, "end": 21.0},
            {"text": "пустой", "start": 25.0, "end": 25.0},
            {"text": "финал", "start": 25.0, "end": 25.4},
        ]
        original = " ".join(s["text"] for s in segments)

        repaired, quality = speech._repair_segment_timings(segments, duration=40.0)

        assert quality == {"suspicious_segments": 3, "degraded": True}
        assert " ".join(s["text"] for s in repaired) == original
        previous_end = 0.0
        for segment in repaired:
            assert segment["end"] > segment["start"]
            assert segment["start"] >= previous_end
            previous_end = segment["end"]


class TestTimingRebuild:
    """Uniform re-timing for engine timelines that cannot be patched (0.1.7.14)."""

    SEGMENTS = [
        {"text": "Мне так лень готовиться к завтрашнему дню", "start": 0.0, "end": 4.0},
        {"text": "как", "start": 22.68, "end": 26.035},       # 3.36 s for one word
        {"text": "на", "start": 26.16, "end": 29.515},        # 3.36 s for one word
        {"text": "тренировку купить кнопки", "start": 33.84, "end": 37.53},
        {"text": "пойдём гулять пора спать", "start": 60.6, "end": 64.0},  # 23 s hole
        {"text": "догонять", "start": 86.55, "end": 89.905},
    ]

    def test_a_degraded_timeline_is_rebuilt_evenly_without_rewording(self):
        original = " ".join(segment["text"] for segment in self.SEGMENTS)
        repaired, _quality = speech._repair_segment_timings(self.SEGMENTS, duration=90.0)
        report = speech._timing_report(repaired, duration=90.0)
        assert report["bad_segments"] >= 2
        assert report["largest_hole"] >= 23.0
        assert speech._should_rebuild_timings(report, duration=90.0) is True

        rebuilt, details = speech._rebuild_uniform_timings(repaired, duration=90.0)

        assert " ".join(segment["text"] for segment in rebuilt) == original
        assert [segment["text"] for segment in rebuilt] == [segment["text"] for segment in repaired]
        assert details["seconds_per_word"] <= speech.REBUILD_MAX_WORD_SECONDS
        previous_end = 0.0
        for segment in rebuilt:
            assert segment["end"] > segment["start"]
            assert segment["start"] == pytest.approx(previous_end, abs=0.001)
            words = len(segment["text"].split())
            assert segment["end"] - segment["start"] <= speech.REBUILD_MAX_WORD_SECONDS * words + 1e-6
            previous_end = segment["end"]
        assert rebuilt[0]["start"] == pytest.approx(repaired[0]["start"])
        assert rebuilt[-1]["end"] <= 90.0

    def test_one_slow_word_does_not_trigger_a_whole_transcript_rebuild(self):
        segments = [
            {"text": "один", "start": 0.0, "end": 0.4},
            {"text": "два", "start": 0.4, "end": 0.8},
            {"text": "на", "start": 0.8, "end": 8.5},
            {"text": "три", "start": 8.5, "end": 8.9},
        ]
        repaired, _quality = speech._repair_segment_timings(segments, duration=20.0)
        report = speech._timing_report(repaired, duration=20.0)

        assert report["bad_segments"] == 1
        assert speech._should_rebuild_timings(report, duration=20.0) is False

    def test_a_clean_transcript_is_never_rebuilt(self):
        segments = [
            {"text": "один два", "start": 0.0, "end": 0.8},
            {"text": "три четыре", "start": 0.8, "end": 1.6},
        ]
        report = speech._timing_report(segments, duration=2.0)
        assert speech._should_rebuild_timings(report, duration=2.0) is False

    def test_rebuilt_words_follow_the_segments_and_keep_confidence(self):
        words = [
            {"text": "один", "start": 0.0, "end": 0.4, "confidence": 0.91},
            {"text": "два", "start": 0.4, "end": 0.8, "confidence": 0.82},
            {"text": "три", "start": 0.8, "end": 1.2, "confidence": 0.73},
        ]
        segments = [
            {"text": "один два", "start": 1.0, "end": 2.0},
            {"text": "три", "start": 2.0, "end": 2.5},
        ]

        rebuilt = speech._rebuild_words(words, segments)

        assert [word["text"] for word in rebuilt] == ["один", "два", "три"]
        assert [word["confidence"] for word in rebuilt] == [0.91, 0.82, 0.73]
        assert rebuilt[0]["start"] == 1.0
        assert rebuilt[0]["end"] == pytest.approx(1.5)
        assert rebuilt[1]["start"] == pytest.approx(1.5)
        assert rebuilt[1]["end"] == 2.0
        assert rebuilt[2]["start"] == 2.0
        assert rebuilt[2]["end"] == 2.5
        previous_end = 0.0
        for word in rebuilt:
            assert word["end"] > word["start"] >= previous_end
            previous_end = word["end"]

    def test_words_are_derived_when_the_engine_list_does_not_line_up(self):
        segments = [
            {"text": "один два", "start": 10.0, "end": 11.0},
            {"text": "три", "start": 11.0, "end": 11.5},
        ]

        rebuilt = speech._rebuild_words(
            [{"text": "чужое", "start": 0.0, "end": 0.1, "confidence": 0.5}], segments
        )

        assert [word["text"] for word in rebuilt] == ["один", "два", "три"]
        assert all("confidence" not in word for word in rebuilt)
        assert rebuilt[0]["start"] == 10.0
        assert rebuilt[-1]["end"] == 11.5

