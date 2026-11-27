"""Prism on-device speech recognition and subtitle authoring.

``speech_transcribe`` runs a tiny Swift helper (``PrismSpeech``) that ships
inside the app bundle at ``Contents/Resources/PrismSpeech``.  The helper uses
only system frameworks:

* ``SpeechAnalyzer`` + ``SpeechTranscriber`` on macOS 26+ (punctuated);
* ``SpeechAnalyzer`` + ``DictationTranscriber`` for locales such as ``ru-RU``
  that the transcriber module does not provide;
* ``SFSpeechRecognizer`` with ``requiresOnDeviceRecognition = true`` on older
  macOS, or as a last resort.

No model is bundled and nothing is downloaded.  If a language has no installed
on-device model the helper returns ``speech_model_missing``; if speech
recognition permission is refused it returns ``speech_permission_denied``; a
file with no recognisable speech returns ``speech_no_speech``.  The tool never
substitutes placeholder text.

Audio and video are normalised with ffmpeg first (16 kHz mono PCM WAV), so the
same code path handles m4a, mp3, wav, aiff, caf, mp4, mov, mkv and friends.

``subtitles_make`` turns the returned segments (or a saved transcript JSON)
into SRT/VTT: sentences become cues, cues are wrapped to ``max_line_length``
and ``max_lines``, and long cues are split at ``max_duration``.  Every write is
staged to a sibling temp file, verified by re-reading it, then atomically
renamed; replacing an existing file needs ``overwrite=true`` and a one-time
Prism confirmation.

Engine segments are repaired before they reach either tool: a span with
``start >= end`` is glued to a neighbour, and a per-word span above
``max(2.5 s, 6 × median word span)`` is shortened.  When whole stretches carry
seconds per word or a hole between cues, the timeline is rebuilt evenly over
the words between the first and last usable anchors and reported with
``quality.timing_rebuilt = true``.  The transcript text is never truncated or
reworded; the result reports
``quality: {suspicious_segments, degraded}`` — plus ``timing_rebuilt: true``
when the whole timeline was recalculated — so a caller knows the timings were
adjusted.

Errors are ``{"ok": false, "error": "<русский текст>", "code": "<machine code>"}``.
"""

from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Sequence

from tools import prism_media_common as media
from tools.prism_media_common import MediaToolError
from tools.registry import registry

HELPER_NAME = "PrismSpeech"
DEFAULT_LANGUAGE = "ru-RU"
DEFAULT_TIMEOUT = 300.0
MIN_TIMEOUT = 30.0
MAX_TIMEOUT = 900.0
MAX_DETAIL_CHARS = 2400
MAX_SEGMENTS = 5000
MAX_SEGMENT_CHARS = 10_000
MAX_TRANSCRIPT_BYTES = 32 * 1024 * 1024
MAX_CUE_SECONDS = 30.0
MAX_LINE_LENGTH = 120
MAX_LINES = 4
MIN_CUE_SECONDS = 0.05
#: A segment whose per-word span exceeds this many seconds is suspect even when
#: the rest of the transcript is fast speech.
SEGMENT_MAX_WORD_SECONDS = 2.5
#: ...or when it is six times the median word span of the same transcript.
SEGMENT_OUTLIER_FACTOR = 6.0
#: A per-word span above this means the engine range swallowed silence; enough
#: of them (or a matching hole) trigger a full uniform rebuild.
REBUILD_TRIGGER_WORD_SECONDS = 2.0
#: A gap longer than this between segments is a timing hole, not a pause.
REBUILD_GAP_SECONDS = 4.0
#: Rebuilt timelines never give one word more than this much time.
REBUILD_MAX_WORD_SECONDS = 1.5

SUPPORTED_INPUT_EXTENSIONS = frozenset({
    # audio
    ".wav", ".mp3", ".m4a", ".m4b", ".aac", ".flac", ".aiff", ".aif", ".caf",
    ".ogg", ".oga", ".opus", ".wma", ".amr", ".au",
    # video
    ".mp4", ".m4v", ".mov", ".mkv", ".webm", ".avi", ".mpg", ".mpeg", ".ts",
    ".mts", ".m2ts", ".3gp", ".3g2", ".wmv", ".flv",
})
SUPPORTED_SUBTITLE_FORMATS = frozenset({"srt", "vtt"})

#: BCP-47-ish tags: ``ru-RU``, ``en-US``, ``zh-Hans``, ``sr-Latn-RS``.
_LANGUAGE_RE = re.compile(r"^[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*$")

MESSAGES: dict[str, str] = {
    # Общее
    "internal_error": "Внутренняя ошибка инструмента распознавания речи; действие не выполнено",
    "invalid_arguments": "Некорректный параметр: {detail}",
    "workspace_unavailable": "Рабочая папка Prism не выбрана; распознавание речи недоступно",
    "path_required": "Укажите путь к файлу",
    "path_not_found": (
        "Файл не найден: {path}. Проверенный абсолютный путь: {resolved_path} "
        "(отсчёт от {base_label})"
    ),
    "not_a_file": "Путь указывает не на файл: {path}",
    "path_outside_workspace": "Путь вне разрешённой области: {path}",
    "unsupported_input": "Формат «{extension}» не поддерживается. Допустимо: {allowed}",
    "input_unreadable": "Не удалось прочитать файл: {path}",
    "input_no_audio": "В файле нет аудиодорожки: {path}",
    "duration_unknown": "Не удалось определить длительность файла: {path}",
    "language_invalid": "Некорректный код языка: {language}. Примеры: ru-RU, en-US",
    "unsupported_locale": "Язык не поддерживается нативным распознаванием: {detail}",
    "unsupported_os": "Нативное распознавание речи недоступно в этой версии macOS",
    # Помощник
    "speech_helper_missing": (
        "Системный помощник Prism Speech не найден. Пересоберите приложение Prism "
        "(helper PrismSpeech собирается в Contents/Resources) или задайте "
        "переменную PRISM_SPEECH_HELPER"
    ),
    "speech_helper_failed": "Помощник Prism Speech вернул некорректный ответ: {detail}",
    "speech_timeout": "Распознавание речи не завершилось за {seconds} с; действие прервано",
    "speech_permission_denied": (
        "Нет разрешения на распознавание речи. Разрешите Prism Agent в «Системные "
        "настройки → Конфиденциальность и безопасность → Распознавание речи» и повторите"
    ),
    "speech_model_missing": (
        "Для языка «{language}» не установлена локальная модель распознавания. "
        "Добавьте язык в «Системные настройки → Клавиатура → Языки диктовки» и повторите"
    ),
    "speech_no_speech": "В аудио не распознана речь",
    "speech_failed": "Распознавание речи завершилось ошибкой: {detail}",
    # Запись результата
    "output_parent_missing": (
        "Папка для результата не существует: {parent_path}. Проверенный абсолютный "
        "путь: {resolved_path} (исходный путь: {path}; отсчёт от {base_label})"
    ),
    "output_is_directory": "Путь результата указывает на папку: {path}",
    "output_exists": (
        "Файл уже существует: {path}. Передайте overwrite=true, чтобы перезаписать его "
        "после подтверждения"
    ),
    "output_extension_unsupported": (
        "Формат результата «{extension}» не поддерживается; используйте {allowed}"
    ),
    "symlink_refused": "Запись в символическую ссылку запрещена: {path}",
    "write_failed": "Не удалось сохранить результат: {path}",
    "output_empty": "Инструмент не создал файл результата",
    # Субтитры
    "segments_required": "Передайте segments из speech_transcribe или путь к JSON-транскрипту в input",
    "segments_conflict": "Укажите либо segments, либо input — не оба одновременно",
    "segments_invalid": "Некорректные сегменты субтитров: {detail}",
    "transcript_invalid": "Файл транскрипта не содержит корректных сегментов: {detail}",
    "transcript_too_large": "Файл транскрипта больше {limit} МБ",
    "format_unsupported": "Формат субтитров «{format}» не поддерживается; используйте srt или vtt",
    "format_mismatch": "Формат «{format}» не соответствует расширению файла «{extension}»",
    "cue_empty": "Из сегментов не получилось ни одной непустой реплики",
    "cue_too_long": "Реплика не помещается в лимит строк: {detail}",
    "duration_too_long": "Субтитры длиннее 99 часов; файл не записан",
    "verification_failed": "Файл субтитров не прошёл проверку после записи: {detail}",
}

#: Helper exit code -> tool error code.
_HELPER_CODE_MAP = {
    "usage": "invalid_arguments",
    "input_not_found": "path_not_found",
    "input_unreadable": "input_unreadable",
    "unsupported_locale": "unsupported_locale",
    "unsupported_os": "unsupported_os",
    "speech_permission_denied": "speech_permission_denied",
    "speech_model_missing": "speech_model_missing",
    "speech_no_speech": "speech_no_speech",
    "speech_failed": "speech_failed",
    "internal_error": "internal_error",
}


class SpeechToolError(Exception):
    """A stable code plus Russian text and the fields it interpolates."""

    def __init__(self, code: str, *, detail: str | None = None, **params: Any) -> None:
        self.code = code
        self.detail = detail or ""
        self.params = params
        super().__init__(self.detail or code)


def _bounded(text: str, limit: int = MAX_DETAIL_CHARS) -> str:
    value = str(text or "").strip()
    return value if len(value) <= limit else value[-limit:]


def error_text(code: str, *, detail: str | None = None, **fields: Any) -> str:
    template = MESSAGES.get(code) or media.MEDIA_MESSAGES.get(code) or MESSAGES["internal_error"]
    values = {key: value for key, value in fields.items() if value is not None}
    if detail:
        values.setdefault("detail", detail)
    try:
        return template.format(**values)
    except (KeyError, IndexError):
        return template


def error_result(code: str, *, detail: str | None = None, **fields: Any) -> str:
    bounded = _bounded(detail or "")
    payload: dict[str, Any] = {
        "ok": False,
        "error": error_text(code, detail=bounded or None, **fields),
        "code": code,
    }
    if bounded:
        payload["detail"] = bounded
    for key, value in fields.items():
        payload.setdefault(key, value)
    return json.dumps(payload, ensure_ascii=False)


def ok_result(**payload: Any) -> str:
    return json.dumps({"ok": True, **payload}, ensure_ascii=False)


def error_from_exception(exc: BaseException) -> str:
    if isinstance(exc, SpeechToolError):
        return error_result(exc.code, detail=exc.detail, **exc.params)
    if isinstance(exc, MediaToolError):
        return error_result(exc.code, detail=exc.detail, **exc.params)
    return error_result("internal_error", detail=f"{type(exc).__name__}: {exc}")


# ── helper discovery ────────────────────────────────────────────────────────


def _helper_candidates() -> Iterable[Path]:
    """Places the helper may live, bundle first (same shape as PrismVision)."""
    executable = Path(_sys_executable()).resolve()
    for parent in list(executable.parents)[:5]:
        yield parent / HELPER_NAME
    module = Path(__file__).resolve()
    for parent in list(module.parents)[:4]:
        yield parent / HELPER_NAME
    yield Path(_sys_prefix()).resolve().parent / HELPER_NAME
    repository = module.parents[1]
    yield repository / "apps" / "macos" / "build" / HELPER_NAME


def _sys_executable() -> str:
    """Seam for tests; the helper sits next to the bundled interpreter's Resources."""
    return sys.executable


def _sys_prefix() -> str:
    """Seam for tests; a bundle's ``sys.prefix`` is ``.../PrismRuntime/Python``."""
    return sys.prefix


def speech_helper_path() -> str:
    """Absolute path to ``PrismSpeech``; raises ``speech_helper_missing``."""
    override = str(os.environ.get("PRISM_SPEECH_HELPER") or "").strip()
    if override:
        candidate = Path(override).expanduser()
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
        raise SpeechToolError(
            "speech_helper_missing",
            detail=f"PRISM_SPEECH_HELPER указывает на недоступный файл: {candidate}",
        )
    for candidate in _helper_candidates():
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    found = shutil.which(HELPER_NAME)
    if found:
        return found
    raise SpeechToolError("speech_helper_missing")


# ── helper execution ────────────────────────────────────────────────────────


def _parse_helper_json(stdout: str) -> dict[str, Any] | None:
    text = str(stdout or "").strip()
    if not text:
        return None
    try:
        value = json.loads(text)
    except ValueError:
        start = text.rfind("{")
        if start < 0:
            return None
        try:
            value = json.loads(text[start:])
        except ValueError:
            return None
    return value if isinstance(value, dict) else None


def run_speech_helper(arguments: Sequence[str], *, timeout: float = DEFAULT_TIMEOUT) -> dict[str, Any]:
    """Run one helper argv list and return its single JSON object.

    ``shell=False`` is explicit: filenames may contain spaces or quotes.  The
    helper prints one JSON object on stdout for every outcome, including errors.
    """
    helper = speech_helper_path()
    seconds = max(1.0, min(float(timeout), MAX_TIMEOUT + 120.0))
    try:
        proc = subprocess.run(
            [helper, *arguments],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=seconds,
            check=False,
        )
    except FileNotFoundError as exc:
        raise SpeechToolError("speech_helper_missing", detail=str(exc)) from exc
    except PermissionError as exc:
        raise SpeechToolError("speech_helper_missing", detail=str(exc)) from exc
    except subprocess.TimeoutExpired as exc:
        raise SpeechToolError("speech_timeout", seconds=int(seconds)) from exc

    payload = _parse_helper_json(proc.stdout)
    arguments_locale = ""
    if "--locale" in list(arguments):
        index = list(arguments).index("--locale")
        if index + 1 < len(arguments):
            arguments_locale = str(arguments[index + 1])
    if proc.returncode != 0:
        helper_code = str((payload or {}).get("code") or "").strip()
        detail = str((payload or {}).get("error") or proc.stderr or "").strip()
        code = _HELPER_CODE_MAP.get(helper_code, "speech_failed")
        params: dict[str, Any] = {"helper_code": helper_code}
        locale = str((payload or {}).get("locale") or arguments_locale).strip()
        if locale:
            params["language"] = locale
        raise SpeechToolError(code, detail=_bounded(detail) or helper_code, **params)
    if payload is None:
        detail = (proc.stderr or proc.stdout or "").strip()[-MAX_DETAIL_CHARS:]
        raise SpeechToolError("speech_helper_failed", detail=detail or "пустой ответ")
    if payload.get("ok") is False:
        helper_code = str(payload.get("code") or "").strip()
        code = _HELPER_CODE_MAP.get(helper_code, "speech_failed")
        params = {"helper_code": helper_code}
        locale = str(payload.get("locale") or arguments_locale).strip()
        if locale:
            params["language"] = locale
        raise SpeechToolError(
            code,
            detail=_bounded(str(payload.get("error") or "")),
            **params,
        )
    return payload


# ── arguments and paths ─────────────────────────────────────────────────────


def _normalise_language(value: Any) -> str:
    if value is None or value == "":
        return DEFAULT_LANGUAGE
    if not isinstance(value, str):
        raise SpeechToolError("language_invalid", language=repr(value))
    language = value.strip().replace("_", "-")
    if not language:
        return DEFAULT_LANGUAGE
    if not _LANGUAGE_RE.match(language):
        raise SpeechToolError("language_invalid", language=language)
    return language


def _require_supported_input(path: Path) -> None:
    extension = path.suffix.lower()
    if extension not in SUPPORTED_INPUT_EXTENSIONS:
        raise SpeechToolError(
            "unsupported_input",
            extension=extension or "(без расширения)",
            allowed=", ".join(sorted(SUPPORTED_INPUT_EXTENSIONS)),
        )


def _bounded_number(
    value: Any,
    *,
    field: str,
    minimum: float,
    maximum: float,
    default: float,
    integer: bool = False,
) -> float:
    if value is None or value == "":
        return float(default)
    if isinstance(value, bool):
        raise SpeechToolError("invalid_arguments", detail=f"{field} должен быть числом")
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise SpeechToolError("invalid_arguments", detail=f"{field} должен быть числом") from None
    if not math.isfinite(number) or number < minimum or number > maximum:
        raise SpeechToolError(
            "invalid_arguments",
            detail=f"{field} должен быть от {minimum:g} до {maximum:g}",
        )
    return float(round(number)) if integer else number


def _resolve_output(path: str | Path, task_id: str) -> Path:
    try:
        return media.resolve_output(str(path or ""), task_id)
    except MediaToolError as exc:
        raise SpeechToolError(exc.code, detail=exc.detail, **exc.params) from exc


def _write_bytes(
    destination: Path,
    data: bytes,
    *,
    tool_name: str,
    arguments: dict[str, Any],
    subject: str,
    overwrite: bool,
) -> None:
    """Stage, fsync and atomically replace a text result (approval on overwrite)."""
    try:
        media.prepare_overwrite(
            destination,
            overwrite=overwrite,
            tool_name=tool_name,
            arguments=arguments,
            subject=subject,
        )
    except MediaToolError as exc:
        raise SpeechToolError(exc.code, detail=exc.detail, **exc.params) from exc
    temp = media.temp_output_for(destination)
    try:
        with temp.open("wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        media.finalize(temp, destination)
    except OSError as exc:
        media.discard(temp)
        raise SpeechToolError("write_failed", path=str(destination), detail=str(exc)) from exc
    finally:
        media.discard(temp)


# ── transcription ───────────────────────────────────────────────────────────


def _metadata_for(path: Path) -> dict[str, Any]:
    try:
        metadata = media.probe_media(path)
    except MediaToolError as exc:
        raise SpeechToolError(exc.code, detail=exc.detail, **exc.params) from exc
    if not metadata.get("audio"):
        raise SpeechToolError("input_no_audio", path=str(path))
    return metadata


def _extract_wav(source: Path, target: Path, *, duration: float) -> None:
    """Normalise any audio/video container to 16 kHz mono PCM WAV."""
    timeout = max(60.0, min(MAX_TIMEOUT, duration * 0.5 + 60.0))
    argv = [
        media.ffmpeg_path(),
        "-hide_banner",
        "-loglevel", "error",
        "-nostdin",
        "-y",
        "-i", str(source),
        "-map", "0:a:0",
        "-vn",
        "-ac", "1",
        "-ar", "16000",
        "-c:a", "pcm_s16le",
        str(target),
    ]
    try:
        media.run_ffmpeg(argv, timeout=timeout)
    except MediaToolError as exc:
        raise SpeechToolError(exc.code, detail=exc.detail, **exc.params) from exc
    if not target.is_file() or target.stat().st_size <= 0:
        raise SpeechToolError("output_empty")


def _coerce_seconds(value: Any, *, field: str, limit: float | None = None) -> float:
    if isinstance(value, bool):
        raise SpeechToolError("segments_invalid", detail=f"{field} должен быть числом")
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise SpeechToolError("segments_invalid", detail=f"{field} должен быть числом") from None
    if not math.isfinite(number) or number < 0:
        raise SpeechToolError("segments_invalid", detail=f"{field} должен быть неотрицательным")
    if limit is not None and number > limit + 0.75:
        number = limit
    return number


def _normalise_segments(
    raw: Any,
    *,
    duration: float,
    limit: int = MAX_SEGMENTS,
    repair: bool = False,
) -> list[dict[str, Any]]:
    """Validate and order raw segments.

    ``repair=True`` is used for the speech engine's own output: a zero or
    negative span is kept for :func:`_repair_segment_timings` to glue to a
    neighbour instead of aborting the whole transcription.  Callers that pass
    their own segments (subtitles_make) keep the strict behaviour and get
    ``segments_invalid`` for a broken span.
    """
    if not isinstance(raw, list):
        raise SpeechToolError("segments_invalid", detail="ожидался массив сегментов")
    if len(raw) > limit:
        raise SpeechToolError("segments_invalid", detail=f"сегментов больше {limit}")
    segments: list[dict[str, Any]] = []
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            raise SpeechToolError("segments_invalid", detail=f"сегмент #{index + 1} — не объект")
        text = str(item.get("text") or "").strip()
        if not text:
            continue
        if len(text) > MAX_SEGMENT_CHARS:
            raise SpeechToolError(
                "segments_invalid", detail=f"сегмент #{index + 1} длиннее {MAX_SEGMENT_CHARS} символов"
            )
        start_raw = item.get("start", item.get("start_time", item.get("timestamp")))
        end_raw = item.get("end", item.get("end_time"))
        if start_raw is None:
            raise SpeechToolError("segments_invalid", detail=f"у сегмента #{index + 1} нет start")
        start = _coerce_seconds(start_raw, field=f"start сегмента #{index + 1}", limit=duration)
        if end_raw is None:
            seconds = item.get("duration")
            if seconds is None:
                raise SpeechToolError(
                    "segments_invalid", detail=f"у сегмента #{index + 1} нет end или duration"
                )
            end = start + _coerce_seconds(seconds, field=f"duration сегмента #{index + 1}")
        else:
            end = _coerce_seconds(end_raw, field=f"end сегмента #{index + 1}", limit=duration)
        if end <= start:
            if not repair:
                raise SpeechToolError(
                    "segments_invalid", detail=f"сегмент #{index + 1}: end должен быть больше start"
                )
            # Keep it; the repair pass will glue the words to a neighbour or
            # give the span a minimal duration.  Only the engine's own output
            # reaches this branch.
        segments.append({"text": re.sub(r"\s+", " ", text), "start": start, "end": end})

    segments.sort(key=lambda entry: (entry["start"], entry["end"]))
    if repair:
        # _repair_segment_timings owns ordering/monotonicity for engine output:
        # clamping here would hide a broken span before it can be counted.
        return segments
    previous_end = 0.0
    for segment in segments:
        if segment["start"] < previous_end:
            segment["start"] = previous_end
        if segment["end"] <= segment["start"]:
            segment["start"] = max(0.0, min(segment["start"], max(0.0, duration - MIN_CUE_SECONDS)))
            segment["end"] = min(duration, segment["start"] + 0.25)
            if segment["end"] <= segment["start"]:
                segment["end"] = segment["start"] + MIN_CUE_SECONDS
        previous_end = segment["end"]
    return segments


def _normalise_words(raw: Any, *, duration: float) -> list[dict[str, Any]]:
    if not isinstance(raw, list):
        return []
    words: list[dict[str, Any]] = []
    for item in raw[:50_000]:
        if not isinstance(item, dict):
            continue
        text = str(item.get("text") or "").strip()
        if not text:
            continue
        try:
            start = _coerce_seconds(item.get("start"), field="start слова", limit=duration)
            end = _coerce_seconds(item.get("end"), field="end слова", limit=duration)
        except SpeechToolError:
            continue
        if end <= start:
            end = start + 0.01
        word: dict[str, Any] = {"text": text, "start": round(start, 3), "end": round(end, 3)}
        confidence = item.get("confidence")
        if isinstance(confidence, (int, float)) and not isinstance(confidence, bool):
            word["confidence"] = round(float(confidence), 4)
        words.append(word)
    return words


def _median(values: Sequence[float]) -> float:
    ordered = sorted(values)
    if not ordered:
        return 0.0
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle]
    return (ordered[middle - 1] + ordered[middle]) / 2.0


def _segment_word_count(segment: dict[str, Any]) -> int:
    return max(1, len(str(segment.get("text") or "").split()))


def _word_second_ceiling(segments: Sequence[dict[str, Any]]) -> float:
    """Allowed seconds per word, from this transcript's own median word span.

    Every word of a segment contributes one sample, so one absurdly long
    segment cannot inflate the baseline the way a median of whole segments
    would.  The floor is 2.5 s: slow but real speech still passes.
    """
    samples: list[float] = []
    for segment in segments:
        start = float(segment["start"])
        end = float(segment["end"])
        if end <= start:
            continue
        words = _segment_word_count(segment)
        samples.extend([(end - start) / words] * words)
    median = _median(samples)
    return max(SEGMENT_MAX_WORD_SECONDS, SEGMENT_OUTLIER_FACTOR * median)


def _repair_segment_timings(
    segments: Sequence[dict[str, Any]],
    *,
    duration: float,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Make engine segments usable for subtitles without losing any words.

    Engine defect (observed on a 127 s mp3): single words were reported with
    absurd spans (``на`` 7.7 s, ``как`` 11.7 s) or with ``start >= end``.  Such
    timings are not speech; passed through they become 7-11 second subtitle
    cues for one word.

    Two repairs, chosen so the transcript text is never truncated:

    * ``start >= end`` — the span carries no timing, so its words are glued to
      the following segment (or the previous one when it is last);
    * per-word span above ``max(2.5 s, 6 × median word span)`` — the end is
      shortened to the ceiling and later spans are shifted, never clipped.

    Returns ``(segments, quality)`` where ``quality`` is
    ``{"suspicious_segments": N, "degraded": bool}``.  A full rebuild, when
    needed, is done by :func:`_rebuild_uniform_timings` and adds
    ``timing_rebuilt: true`` to the quality object.
    """
    suspicious = 0
    working: list[dict[str, Any]] = [
        {
            "text": str(segment.get("text") or "").strip(),
            "start": float(segment["start"]),
            "end": float(segment["end"]),
        }
        for segment in segments
        if str(segment.get("text") or "").strip()
    ]

    # Broken spans cannot anchor a cue.  Glue their words forward so their
    # position stays as close as possible to the reported start; the very last
    # one goes backwards because there is no next segment to carry it.
    glued: list[dict[str, Any]] = []
    for index, segment in enumerate(working):
        if segment["end"] > segment["start"]:
            glued.append(segment)
            continue
        suspicious += 1
        if index + 1 < len(working):
            following = working[index + 1]
            following["text"] = f"{segment['text']} {following['text']}".strip()
        elif glued:
            previous = glued[-1]
            previous["text"] = f"{previous['text']} {segment['text']}".strip()
        else:
            segment["end"] = segment["start"] + MIN_CUE_SECONDS
            glued.append(segment)

    ceiling = _word_second_ceiling(glued)
    repaired: list[dict[str, Any]] = []
    previous_end = 0.0
    for segment in glued:
        text = segment["text"]
        words = _segment_word_count(segment)
        start = max(0.0, float(segment["start"]))
        end = float(segment["end"])
        allowed = max(MIN_CUE_SECONDS, ceiling * words)

        anomalous = end - start > allowed
        if anomalous:
            # Shorten an over-long word/phrase to the transcript's own ceiling.
            end = start + allowed
            suspicious += 1

        if start < previous_end:
            # An earlier broken span pushed this one backwards; move the whole
            # cue, preserving its duration instead of clipping its text.
            shift = previous_end - start
            start += shift
            end += shift
        if end > duration:
            end = duration
            if end - start < MIN_CUE_SECONDS:
                start = max(previous_end, end - MIN_CUE_SECONDS)
        if end <= start:
            # No room left at the end of the media: glue the words backwards.
            if repaired:
                previous = repaired[-1]
                previous["text"] = f"{previous['text']} {text}".strip()
                continue
            start = max(0.0, min(start, max(0.0, duration - MIN_CUE_SECONDS)))
            end = start + MIN_CUE_SECONDS
        repaired.append(
            {"text": text, "start": round(start, 3), "end": round(end, 3)}
        )
        previous_end = repaired[-1]["end"]

    quality = {
        "suspicious_segments": suspicious,
        "degraded": suspicious > 0,
    }
    return repaired, quality


def _timing_report(segments: Sequence[dict[str, Any]], *, duration: float) -> dict[str, Any]:
    """Measure how unusable a repaired timeline still is.

    Counts unusable segments (zero span, outside the media, or more than
    :data:`REBUILD_TRIGGER_WORD_SECONDS` per word — the engine's range
    swallowed silence), holes longer than :data:`REBUILD_GAP_SECONDS`, and how
    much of the media the cues cover.
    """
    bad_segments = 0
    holes = 0
    largest_hole = 0.0
    covered = 0.0
    total_words = 0
    previous_end = 0.0
    for index, segment in enumerate(segments):
        start = float(segment["start"])
        end = float(segment["end"])
        words = _segment_word_count(segment)
        total_words += words
        span = max(0.0, end - start)
        covered += span
        if (
            span <= 0
            or start < -0.05
            or end > duration + 0.05
            or span / words > REBUILD_TRIGGER_WORD_SECONDS
        ):
            bad_segments += 1
        if index:
            gap = start - previous_end
            if gap > REBUILD_GAP_SECONDS:
                holes += 1
                largest_hole = max(largest_hole, gap)
        previous_end = max(previous_end, end)
    return {
        "segments": len(segments),
        "total_words": total_words,
        "bad_segments": bad_segments,
        "holes": holes,
        "largest_hole": round(largest_hole, 3),
        "coverage": round(covered / duration, 3) if duration > 0 else 1.0,
    }


def _should_rebuild_timings(report: dict[str, Any], *, duration: float) -> bool:
    """True when repairing ends cannot make the engine timeline honest.

    One slow word is left to :func:`_repair_segment_timings`: shortening it is
    enough.  A third of the segments (and at least two) being unusable, or a
    large hole over a mostly empty timeline, means the anchors themselves are
    wrong and only a uniform rebuild helps.
    """
    count = int(report.get("segments") or 0)
    if count <= 0 or int(report.get("total_words") or 0) <= 0:
        return False
    if int(report.get("bad_segments") or 0) >= 2 and report["bad_segments"] / count >= 0.30:
        return True
    if (
        int(report.get("holes") or 0) > 0
        and float(report.get("coverage") or 0.0) < 0.8
        and float(report.get("largest_hole") or 0.0) >= max(8.0, duration * 0.1)
    ):
        return True
    return False


def _rebuild_uniform_timings(
    segments: Sequence[dict[str, Any]],
    *,
    duration: float,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Re-time every segment evenly across the words, never changing the text.

    The first segment's start and the last segment's end are the only trusted
    anchors (a long transcript's middle is exactly where the engine ranges went
    wrong).  All words between them get the same share, so a one-word cue can
    no longer hold three seconds and no cue is separated from the next by a
    hole.  The per-word share is capped at :data:`REBUILD_MAX_WORD_SECONDS`; a
    very sparse transcript therefore leaves trailing silence rather than
    inventing long words.

    Returns ``(segments, details)``; the wording and segment order are the same
    objects the repair pass produced.
    """
    prepared = [
        {
            "text": str(segment.get("text") or "").strip(),
            "start": float(segment["start"]),
            "end": float(segment["end"]),
        }
        for segment in segments
        if str(segment.get("text") or "").strip()
    ]
    total_words = sum(_segment_word_count(segment) for segment in prepared)
    if not prepared or total_words <= 0:
        return list(segments), {}

    window_start = max(0.0, min(float(prepared[0]["start"]), duration))
    window_end = min(duration, max(float(prepared[-1]["end"]), window_start + MIN_CUE_SECONDS))
    if window_end <= window_start:
        window_start = max(0.0, min(window_start, max(0.0, duration - MIN_CUE_SECONDS)))
        window_end = max(window_start + MIN_CUE_SECONDS, duration)
    per_word = (window_end - window_start) / total_words
    per_word = max(0.01, min(per_word, REBUILD_MAX_WORD_SECONDS))

    rebuilt: list[dict[str, Any]] = []
    cursor = window_start
    for segment in prepared:
        words = _segment_word_count(segment)
        end = min(duration, cursor + words * per_word)
        if end <= cursor:
            end = min(duration, cursor + MIN_CUE_SECONDS)
        if end <= cursor:
            # The media is shorter than the requested minimum cue; keep a
            # positive span so subtitles_make can still render every word.
            end = cursor + 0.001
        rebuilt.append({"text": segment["text"], "start": round(cursor, 3), "end": round(end, 3)})
        cursor = end

    previous_end = 0.0
    for segment in rebuilt:
        if segment["start"] < previous_end:
            segment["start"] = previous_end
        if segment["end"] <= segment["start"]:
            segment["end"] = round(segment["start"] + MIN_CUE_SECONDS, 3)
        previous_end = segment["end"]
    details = {
        "seconds_per_word": round(per_word, 3),
        "window_start": round(window_start, 3),
        "window_end": round(window_end, 3),
    }
    return rebuilt, details


def _rebuild_words(
    words: Sequence[dict[str, Any]],
    segments: Sequence[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Give include_words timings that agree with the rebuilt segments.

    Engine word text (and confidence) is kept whenever the tokens line up with
    the segment text; otherwise the words are derived from the segment text so
    the returned transcript never contradicts itself.
    """
    groups = [str(segment.get("text") or "").split() for segment in segments]
    tokens = [token for group in groups for token in group]
    if not tokens:
        return []

    def canonical(value: str) -> str:
        return re.sub(r"[\W_]+", "", str(value).lower())

    matched = len(words) == len(tokens) and all(
        canonical(word.get("text") or "") == canonical(token)
        for word, token in zip(words, tokens)
    )

    rebuilt: list[dict[str, Any]] = []
    index = 0
    for segment, group in zip(segments, groups):
        if not group:
            continue
        start = float(segment["start"])
        end = float(segment["end"])
        share = (end - start) / len(group)
        for position, token in enumerate(group):
            word_start = round(start + position * share, 3)
            word_end = round(end if position == len(group) - 1 else start + (position + 1) * share, 3)
            if matched:
                word = dict(words[index])
                word["text"] = str(word.get("text") or token)
            else:
                word = {"text": token}
            word["start"] = word_start
            word["end"] = max(word_end, round(word_start + 0.01, 3))
            rebuilt.append(word)
            index += 1
    return rebuilt


def _transcript_document(
    *,
    source: Path,
    language: str,
    duration: float,
    payload: dict[str, Any],
    text: str,
    segments: list[dict[str, Any]],
    words: list[dict[str, Any]],
    quality: dict[str, Any],
) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "tool": "speech_transcribe",
        "input": str(source),
        "language": language,
        "engine": payload.get("engine") or "",
        "on_device": bool(payload.get("on_device", True)),
        "duration_seconds": round(duration, 3),
        "text": text,
        "segments": segments,
        "words": words,
        "quality": quality,
    }


def speech_transcribe_tool(
    input: str,
    language: Any = None,
    include_words: bool = False,
    output: Any = None,
    overwrite: bool = False,
    timeout: Any = None,
    task_id: str = "default",
) -> str:
    """Transcribe an audio or video file with Apple's on-device speech models."""
    try:
        source = media.resolve_input(str(input or ""), task_id)
        _require_supported_input(source)
        tag = _normalise_language(language)
        metadata = _metadata_for(source)
        duration = float(metadata.get("duration_seconds") or 0.0)
        if duration <= 0:
            raise SpeechToolError("duration_unknown", path=str(source))

        if timeout is None or timeout == "":
            helper_timeout = max(120.0, min(MAX_TIMEOUT, duration * 0.6 + 60.0))
        else:
            helper_timeout = _bounded_number(
                timeout, field="timeout", minimum=MIN_TIMEOUT, maximum=MAX_TIMEOUT,
                default=DEFAULT_TIMEOUT,
            )

        with tempfile.TemporaryDirectory(prefix="prism-speech-") as temporary:
            wav = Path(temporary) / "audio.wav"
            _extract_wav(source, wav, duration=duration)
            arguments = [
                "transcribe",
                "--input", str(wav),
                "--locale", tag,
                "--engine", "auto",
                "--timeout", str(int(helper_timeout)),
            ]
            if include_words:
                arguments.append("--words")
            payload = run_speech_helper(arguments, timeout=helper_timeout + 30.0)

        helper_duration = payload.get("duration")
        if isinstance(helper_duration, (int, float)) and not isinstance(helper_duration, bool):
            measured = float(helper_duration)
            if 0 < measured <= duration + 1.0:
                duration = measured

        segments = _normalise_segments(payload.get("segments"), duration=duration, repair=True)
        if not segments:
            raise SpeechToolError("speech_no_speech")
        segments, quality = _repair_segment_timings(segments, duration=duration)
        if not segments:
            raise SpeechToolError("speech_no_speech")
        report = _timing_report(segments, duration=duration)
        if _should_rebuild_timings(report, duration=duration):
            # The engine's anchors are wrong across whole stretches.  Re-time
            # every word evenly; the wording and order stay exactly as heard.
            segments, _ = _rebuild_uniform_timings(segments, duration=duration)
            quality["timing_rebuilt"] = True
            quality["degraded"] = True
        words = (
            _normalise_words(payload.get("words"), duration=duration) if include_words else []
        )
        if quality.get("timing_rebuilt") and words:
            words = _rebuild_words(words, segments)
        # The engine's own full text is authoritative: repairs change timing
        # and glue words, never the transcript wording.
        text = str(payload.get("text") or "").strip()
        if not text:
            text = " ".join(segment["text"] for segment in segments)

        transcript_path = ""
        transcript_bytes = 0
        if output is not None and str(output).strip():
            destination = _resolve_output(output, task_id)
            if destination.suffix.lower() != ".json":
                raise SpeechToolError(
                    "output_extension_unsupported",
                    extension=destination.suffix.lower() or "(без расширения)",
                    allowed=".json",
                )
            document = _transcript_document(
                source=source,
                language=tag,
                duration=duration,
                payload=payload,
                text=text,
                segments=segments,
                words=words,
                quality=quality,
            )
            data = (json.dumps(document, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
            _write_bytes(
                destination,
                data,
                tool_name="speech_transcribe",
                arguments={
                    "input": str(source),
                    "language": tag,
                    "output": str(destination),
                    "overwrite": bool(overwrite),
                },
                subject=f"запись транскрипта {destination.name}",
                overwrite=bool(overwrite),
            )
            transcript_path = str(destination)
            transcript_bytes = len(data)

        result: dict[str, Any] = {
            "action": "transcribe",
            "input": str(source),
            "language": tag,
            "duration_seconds": round(duration, 3),
            "engine": str(payload.get("engine") or ""),
            "on_device": bool(payload.get("on_device", True)),
            "text": text,
            "segments": segments,
            "segment_count": len(segments),
            "word_count": int(payload.get("word_count") or len(words)),
            "quality": quality,
        }
        if include_words:
            result["words"] = words
        if transcript_path:
            result["transcript_path"] = transcript_path
            result["transcript_bytes"] = transcript_bytes
        result["verification"] = {
            "verified": True,
            "source": "PrismSpeech",
            "segments": len(segments),
            "duration_seconds": round(duration, 3),
            "on_device": bool(payload.get("on_device", True)),
        }
        return ok_result(**result)
    except SpeechToolError as exc:
        return error_result(exc.code, detail=exc.detail, **exc.params)
    except MediaToolError as exc:
        return error_result(exc.code, detail=exc.detail, **exc.params)
    except Exception as exc:  # noqa: BLE001 - one boundary turns every failure into JSON
        return error_result("internal_error", detail=f"{type(exc).__name__}: {exc}")


# ── subtitle authoring ──────────────────────────────────────────────────────


@dataclass
class Cue:
    text: str
    start: float
    end: float

    @property
    def visible_chars(self) -> int:
        return max(1, len(self.text.replace("\n", " ")))


_SENTENCE_SPLIT = re.compile(r"(?<=[.!?…。！？])\s+")


def _wrap_words(words: Sequence[str], max_line_length: int) -> list[str]:
    lines: list[str] = []
    current = ""
    for word in words:
        if not current:
            if len(word) > max_line_length:
                # A URL or an unbreakable token: keep the line limit honest.
                for start in range(0, len(word), max_line_length):
                    lines.append(word[start:start + max_line_length])
                continue
            current = word
        elif len(current) + 1 + len(word) <= max_line_length:
            current = f"{current} {word}"
        else:
            lines.append(current)
            if len(word) > max_line_length:
                for start in range(0, len(word), max_line_length):
                    lines.append(word[start:start + max_line_length])
                current = ""
            else:
                current = word
    if current:
        lines.append(current)
    return lines


def _paginate(text: str, max_line_length: int, max_lines: int) -> list[str]:
    """Wrap one phrase into pages of at most ``max_lines`` lines."""
    words = text.split()
    if not words:
        return []
    lines = _wrap_words(words, max_line_length)
    if len(lines) <= max_lines:
        return ["\n".join(lines)]
    pages: list[str] = []
    for start in range(0, len(lines), max_lines):
        pages.append("\n".join(lines[start:start + max_lines]))
    return pages


def _split_long_phrase(text: str, max_line_length: int, max_lines: int) -> list[str]:
    """Split a sentence at punctuation before falling back to a word split."""
    budget = max_line_length * max_lines
    if len(text) <= budget:
        return [text]
    pieces = [part.strip() for part in re.split(r"(?<=[,;:—–])\s+", text) if part.strip()]
    chunks: list[str] = []
    current = ""
    for piece in pieces:
        candidate = piece if not current else f"{current} {piece}"
        if len(candidate) <= budget:
            current = candidate
            continue
        if current:
            chunks.append(current)
            current = ""
        if len(piece) <= budget:
            current = piece
        else:
            chunks.extend(_paginate(piece, max_line_length, max_lines))
    if current:
        chunks.append(current)
    return chunks


def _allocate(span_start: float, span_end: float, texts: Sequence[str]) -> list[Cue]:
    if not texts:
        return []
    weights = [max(1, len(text.replace("\n", " "))) for text in texts]
    total = float(sum(weights))
    span = max(0.05, span_end - span_start)
    cues: list[Cue] = []
    cursor = span_start
    for index, (text, weight) in enumerate(zip(texts, weights)):
        if index == len(texts) - 1:
            end = span_end
        else:
            end = cursor + span * weight / total
        end = max(end, cursor + MIN_CUE_SECONDS)
        cues.append(Cue(text=text, start=cursor, end=end))
        cursor = end
    return cues


def _split_cue_by_duration(cue: Cue, max_duration: float, max_line_length: int, max_lines: int) -> list[Cue]:
    duration = cue.end - cue.start
    if duration <= max_duration + 0.05:
        return [cue]
    words = cue.text.replace("\n", " ").split()
    if len(words) <= 1:
        return [cue]
    count = max(2, math.ceil(duration / max_duration))
    count = min(count, len(words))
    target = max(1, len(words) // count)
    groups: list[str] = []
    for index in range(0, len(words), target):
        chunk = " ".join(words[index:index + target])
        groups.extend(_paginate(chunk, max_line_length, max_lines))
    if len(groups) <= 1:
        return [cue]
    return _allocate(cue.start, cue.end, groups)


def _build_cues(
    segments: Sequence[dict[str, Any]],
    *,
    max_line_length: int,
    max_lines: int,
    max_duration: float,
) -> list[Cue]:
    cues: list[Cue] = []
    for segment in segments:
        pieces: list[str] = []
        for sentence in _SENTENCE_SPLIT.split(segment["text"]):
            sentence = sentence.strip()
            if not sentence:
                continue
            for chunk in _split_long_phrase(sentence, max_line_length, max_lines):
                pieces.extend(_paginate(chunk, max_line_length, max_lines))
        if not pieces:
            continue
        for cue in _allocate(segment["start"], segment["end"], pieces):
            cues.extend(_split_cue_by_duration(cue, max_duration, max_line_length, max_lines))
    cues.sort(key=lambda cue: (cue.start, cue.end))
    # Allocate within each segment can leave a tiny overlap after duration
    # splitting; clamp so every file is strictly monotonic.
    previous_end = 0.0
    for cue in cues:
        if cue.start < previous_end:
            cue.start = previous_end
        if cue.end <= cue.start:
            cue.end = cue.start + MIN_CUE_SECONDS
        previous_end = cue.end
    return [cue for cue in cues if cue.text.strip()]


def _timestamp_ms(milliseconds: int, *, separator: str) -> str:
    milliseconds = max(0, int(milliseconds))
    hours, remainder = divmod(milliseconds, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    whole_seconds, millis = divmod(remainder, 1000)
    return f"{hours:02d}:{minutes:02d}:{whole_seconds:02d}{separator}{millis:03d}"


def _sanitise_cue_text(text: str) -> str:
    lines = []
    for line in text.splitlines():
        cleaned = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", line).strip()
        cleaned = cleaned.replace("-->", "→")
        if cleaned:
            lines.append(cleaned)
    return "\n".join(lines)


def _render(cues: Sequence[Cue], subtitle_format: str) -> str:
    blocks: list[str] = []
    cursor_ms = 0
    if subtitle_format == "vtt":
        blocks.extend(["WEBVTT", ""])
    number = 0
    for cue in cues:
        text = _sanitise_cue_text(cue.text)
        if not text:
            continue
        start_ms = max(int(round(max(0.0, cue.start) * 1000)), cursor_ms)
        end_ms = max(int(round(max(cue.start, cue.end) * 1000)), start_ms + 1)
        cursor_ms = end_ms
        if subtitle_format == "vtt":
            blocks.append(
                f"{_timestamp_ms(start_ms, separator='.')} --> {_timestamp_ms(end_ms, separator='.')}"
            )
        else:
            number += 1
            blocks.append(str(number))
            blocks.append(
                f"{_timestamp_ms(start_ms, separator=',')} --> {_timestamp_ms(end_ms, separator=',')}"
            )
        blocks.append(text)
        blocks.append("")
    return "\n".join(blocks).rstrip() + "\n"


def _parse_timestamp(text: str) -> float:
    match = re.match(r"^(\d{2}):(\d{2}):(\d{2})[,.](\d{3})$", text.strip())
    if not match:
        raise ValueError(f"timestamp: {text!r}")
    hours, minutes, seconds, millis = (int(part) for part in match.groups())
    return hours * 3600 + minutes * 60 + seconds + millis / 1000.0


def _verify_subtitles(path: Path, subtitle_format: str) -> dict[str, Any]:
    raw = path.read_text(encoding="utf-8")
    if subtitle_format == "vtt":
        if not raw.startswith("WEBVTT"):
            raise SpeechToolError("verification_failed", detail="нет заголовка WEBVTT")
    elif not re.match(r"^\d+\n\d{2}:\d{2}:\d{2},\d{3} --> ", raw):
        raise SpeechToolError("verification_failed", detail="нет первой SRT-реплики")

    timestamps: list[tuple[float, float]] = []
    line_lengths: list[int] = []
    in_text = False
    for line in raw.splitlines():
        if " --> " in line:
            left, _, right = line.partition(" --> ")
            try:
                timestamps.append((_parse_timestamp(left), _parse_timestamp(right)))
            except ValueError as exc:
                raise SpeechToolError("verification_failed", detail=str(exc)) from exc
            in_text = True
            continue
        if not line.strip():
            in_text = False
            continue
        if in_text:
            line_lengths.append(len(line))
    if not timestamps:
        raise SpeechToolError("verification_failed", detail="реплики не найдены")
    previous_end = -1.0
    for start, end in timestamps:
        if end <= start:
            raise SpeechToolError("verification_failed", detail="end не больше start")
        if start + 0.001 < previous_end:
            raise SpeechToolError("verification_failed", detail="реплики пересекаются")
        previous_end = end
    return {
        "verified": True,
        "source": "reread",
        "cues": len(timestamps),
        "monotonic": True,
        "longest_line": max(line_lengths, default=0),
        "bytes": path.stat().st_size,
    }


def _load_transcript(path: Path, task_id: str) -> tuple[list[dict[str, Any]], float | None, dict[str, Any]]:
    try:
        size = path.stat().st_size
    except OSError as exc:
        raise SpeechToolError("input_unreadable", path=str(path), detail=str(exc)) from exc
    if size > MAX_TRANSCRIPT_BYTES:
        raise SpeechToolError("transcript_too_large", limit=MAX_TRANSCRIPT_BYTES // (1024 * 1024))
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SpeechToolError("transcript_invalid", detail=str(exc)) from exc
    if isinstance(document, list):
        return document, None, {}
    if not isinstance(document, dict):
        raise SpeechToolError("transcript_invalid", detail="ожидался объект или массив")
    segments = document.get("segments")
    if not isinstance(segments, list):
        raise SpeechToolError("transcript_invalid", detail="нет поля segments")
    duration = document.get("duration_seconds", document.get("duration"))
    try:
        duration_value = float(duration) if duration is not None else None
    except (TypeError, ValueError):
        duration_value = None
    if duration_value is not None and (not math.isfinite(duration_value) or duration_value <= 0):
        duration_value = None
    return segments, duration_value, document


def subtitles_make_tool(
    output: str,
    segments: Any = None,
    input: Any = None,
    format: Any = None,
    max_line_length: Any = None,
    max_lines: Any = None,
    max_duration: Any = None,
    overwrite: bool = False,
    task_id: str = "default",
) -> str:
    """Write SRT/VTT subtitles from speech_transcribe segments."""
    try:
        if segments is not None and input is not None and str(input).strip():
            raise SpeechToolError("segments_conflict")
        if segments is None and (input is None or not str(input).strip()):
            raise SpeechToolError("segments_required")

        destination = _resolve_output(output, task_id)
        extension = destination.suffix.lower().lstrip(".")
        requested_format = str(format or "").strip().lower() or extension
        if requested_format not in SUPPORTED_SUBTITLE_FORMATS:
            raise SpeechToolError("format_unsupported", format=requested_format or "(пусто)")
        if not extension:
            raise SpeechToolError(
                "output_extension_unsupported",
                extension="(без расширения)",
                allowed=".srt, .vtt",
            )
        if extension != requested_format:
            raise SpeechToolError(
                "format_mismatch", format=requested_format, extension=f".{extension}"
            )

        line_length = int(_bounded_number(
            max_line_length, field="max_line_length", minimum=10, maximum=MAX_LINE_LENGTH,
            default=42, integer=True,
        ))
        line_count = int(_bounded_number(
            max_lines, field="max_lines", minimum=1, maximum=MAX_LINES, default=2, integer=True,
        ))
        cue_seconds = _bounded_number(
            max_duration, field="max_duration", minimum=0.5, maximum=MAX_CUE_SECONDS,
            default=6.0,
        )

        duration: float | None = None
        document: dict[str, Any] = {}
        if segments is None:
            source = media.resolve_input(str(input or ""), task_id)
            raw_segments, duration, document = _load_transcript(source, task_id)
        else:
            raw_segments = segments

        if duration is None or duration <= 0:
            ends: list[float] = []
            for item in raw_segments:
                if not isinstance(item, dict):
                    continue
                try:
                    start = float(item.get("start", item.get("start_time", item.get("timestamp", 0))) or 0)
                    end_value = item.get("end", item.get("end_time"))
                    if end_value is None and item.get("duration") is not None:
                        end = start + float(item["duration"])
                    else:
                        end = float(end_value or 0)
                except (TypeError, ValueError):
                    continue
                if math.isfinite(end) and end > 0:
                    ends.append(end)
            duration = max(ends, default=0.0) or 1.0
        if duration > 99 * 3600:
            raise SpeechToolError("duration_too_long")

        normalised = _normalise_segments(raw_segments, duration=duration)
        if not normalised:
            raise SpeechToolError("cue_empty")
        cues = _build_cues(
            normalised,
            max_line_length=line_length,
            max_lines=line_count,
            max_duration=cue_seconds,
        )
        if not cues:
            raise SpeechToolError("cue_empty")
        if cues[-1].end > 99 * 3600:
            raise SpeechToolError("duration_too_long")

        content = _render(cues, requested_format).encode("utf-8")
        _write_bytes(
            destination,
            content,
            tool_name="subtitles_make",
            arguments={
                "output": str(destination),
                "format": requested_format,
                "max_line_length": line_length,
                "max_lines": line_count,
                "max_duration": cue_seconds,
                "overwrite": bool(overwrite),
            },
            subject=f"запись субтитров {destination.name}",
            overwrite=bool(overwrite),
        )
        verification = _verify_subtitles(destination, requested_format)
        longest = int(verification["longest_line"])
        first = cues[0]
        last = cues[-1]
        result: dict[str, Any] = {
            "action": "subtitles",
            "output": str(destination),
            "format": requested_format,
            "cue_count": len(cues),
            "bytes": destination.stat().st_size,
            "max_line_length": line_length,
            "max_lines": line_count,
            "max_duration": cue_seconds,
            "longest_line": longest,
            "first_cue": {
                "start": round(first.start, 3),
                "end": round(first.end, 3),
                "text": first.text,
            },
            "last_cue": {
                "start": round(last.start, 3),
                "end": round(last.end, 3),
                "text": last.text,
            },
            "source": (
                str(media.resolve_input(str(input), task_id)) if input is not None and str(input).strip() else "segments"
            ),
            "verification": verification,
        }
        if document.get("language"):
            result["language"] = document["language"]
        return ok_result(**result)
    except SpeechToolError as exc:
        return error_result(exc.code, detail=exc.detail, **exc.params)
    except MediaToolError as exc:
        return error_result(exc.code, detail=exc.detail, **exc.params)
    except Exception as exc:  # noqa: BLE001 - one boundary turns every failure into JSON
        return error_result("internal_error", detail=f"{type(exc).__name__}: {exc}")


# ── registration ────────────────────────────────────────────────────────────

SPEECH_TRANSCRIBE_SCHEMA = {
    "name": "speech_transcribe",
    "description": (
        "Transcribe a local audio or video file with Apple's on-device speech "
        "models (no API key, no network, no bundled models). Russian and English "
        "are supported by default (ru-RU, en-US). Returns the full text plus "
        "phrase segments with start/end times in seconds, ready for "
        "subtitles_make; include_words adds per-word timings. The engine picks "
        "SpeechAnalyzer (macOS 26+) or SFSpeechRecognizer with on-device "
        "recognition, and reports speech_permission_denied, "
        "speech_model_missing or speech_no_speech honestly instead of inventing "
        "text. Absurd engine timings are repaired before they reach subtitles "
        "(zero/negative spans are glued to a neighbour, per-word spans above "
        "max(2.5 s, 6× the median) are shortened); when whole stretches carry "
        "seconds per word or a hole between cues, the timeline is rebuilt evenly "
        "by words and reported as quality.timing_rebuilt=true. quality also "
        "carries suspicious_segments and degraded; the full text is never "
        "truncated or reworded. "
        "Optionally saves the transcript as JSON with output."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "input": {
                "type": "string",
                "description": (
                    "Audio or video path. Relative paths start at the user's home "
                    "folder (Downloads/clip.mp3); absolute paths are used as is."
                ),
            },
            "language": {
                "type": "string",
                "default": DEFAULT_LANGUAGE,
                "description": "Recognition language as a BCP-47 tag: ru-RU or en-US.",
            },
            "include_words": {
                "type": "boolean",
                "default": False,
                "description": "Include per-word start/end timings in the result.",
            },
            "output": {
                "type": "string",
                "description": (
                    "Optional .json path for the full transcript (segments and, "
                    "with include_words, words). The parent folder must exist. "
                    "Relative paths start at the home folder."
                ),
            },
            "overwrite": {
                "type": "boolean",
                "default": False,
                "description": "Allow replacing an existing transcript JSON after confirmation.",
            },
            "timeout": {
                "type": "integer",
                "minimum": int(MIN_TIMEOUT),
                "maximum": int(MAX_TIMEOUT),
                "description": "Recognition timeout in seconds; derived from duration by default.",
            },
        },
        "required": ["input"],
        "additionalProperties": False,
    },
}

SUBTITLES_MAKE_SCHEMA = {
    "name": "subtitles_make",
    "description": (
        "Create SRT or VTT subtitles from speech_transcribe segments (pass the "
        "returned segments array) or from a saved transcript JSON (input). "
        "Sentences become cues, text is wrapped to max_line_length and "
        "max_lines, and cues longer than max_duration are split at word "
        "boundaries. Writes a UTF-8 file atomically, verifies timestamps by "
        "re-reading it, and requires overwrite=true plus confirmation to "
        "replace an existing file."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "segments": {
                "type": "array",
                "description": (
                    "Segments from speech_transcribe: objects with text and "
                    "start/end seconds (timestamp/duration are also accepted)."
                ),
                "items": {"type": "object", "additionalProperties": True},
            },
            "input": {
                "type": "string",
                "description": (
                    "Path to a transcript JSON produced by speech_transcribe. "
                    "Use instead of segments."
                ),
            },
            "output": {
                "type": "string",
                "description": "Destination .srt or .vtt path; relative paths start at the home folder.",
            },
            "format": {
                "type": "string",
                "enum": ["srt", "vtt"],
                "description": "Subtitle format; inferred from the output extension when omitted.",
            },
            "max_line_length": {
                "type": "integer",
                "minimum": 10,
                "maximum": MAX_LINE_LENGTH,
                "default": 42,
                "description": "Maximum characters per subtitle line.",
            },
            "max_lines": {
                "type": "integer",
                "minimum": 1,
                "maximum": MAX_LINES,
                "default": 2,
                "description": "Maximum lines in one cue.",
            },
            "max_duration": {
                "type": "number",
                "minimum": 0.5,
                "maximum": MAX_CUE_SECONDS,
                "default": 6.0,
                "description": "Maximum seconds per cue; longer phrases are split.",
            },
            "overwrite": {
                "type": "boolean",
                "default": False,
                "description": "Allow replacing an existing subtitle file after confirmation.",
            },
        },
        "required": ["output"],
        "additionalProperties": False,
    },
}


def _handle_speech_transcribe(args: dict[str, Any], **kwargs: Any) -> str:
    return speech_transcribe_tool(
        str(args.get("input") or ""),
        language=args.get("language"),
        include_words=bool(args.get("include_words", False)),
        output=args.get("output"),
        overwrite=bool(args.get("overwrite", False)),
        timeout=args.get("timeout"),
        task_id=kwargs.get("task_id") or "default",
    )


def _handle_subtitles_make(args: dict[str, Any], **kwargs: Any) -> str:
    return subtitles_make_tool(
        str(args.get("output") or ""),
        segments=args.get("segments"),
        input=args.get("input"),
        format=args.get("format"),
        max_line_length=args.get("max_line_length"),
        max_lines=args.get("max_lines"),
        max_duration=args.get("max_duration"),
        overwrite=bool(args.get("overwrite", False)),
        task_id=kwargs.get("task_id") or "default",
    )


registry.register(
    name="speech_transcribe",
    toolset="media",
    schema=SPEECH_TRANSCRIBE_SCHEMA,
    handler=_handle_speech_transcribe,
    description="Transcribe audio/video on-device with Apple Speech and timestamps.",
    emoji="🎙️",
    max_result_size_chars=200_000,
)

registry.register(
    name="subtitles_make",
    toolset="media",
    schema=SUBTITLES_MAKE_SCHEMA,
    handler=_handle_subtitles_make,
    description="Write SRT/VTT subtitles from speech_transcribe segments.",
    emoji="💬",
    max_result_size_chars=100_000,
)

__all__ = [
    "DEFAULT_LANGUAGE",
    "SUPPORTED_INPUT_EXTENSIONS",
    "SUPPORTED_SUBTITLE_FORMATS",
    "SpeechToolError",
    "run_speech_helper",
    "speech_helper_path",
    "speech_transcribe_tool",
    "subtitles_make_tool",
]
