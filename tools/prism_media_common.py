"""Shared plumbing for Prism's keyless media tools (ffmpeg/ffprobe).

Every tool answers with one JSON shape:

* success: ``{"ok": true, "output": ..., "metadata": {...}, "verification": {...}}``
* failure: ``{"ok": false, "error": "<русский текст>", "code": "<stable code>"}``

Safety rules encoded here:

* ffmpeg and ffprobe are always invoked as an argument list with
  ``shell=False``; a filename can never become a shell word.
* input and output paths go through the Prism workspace grant, so a media
  operation cannot read or write outside the folder the person selected.
* a relative path starts at the user's home folder (``~/Downloads/clip.mp4``),
  not at the process working directory; absolute paths are used as given.  A
  path error names the absolute path Prism actually checked and the base it
  counted from, so ``Downloads/...`` can never fail as a mystery.
* an existing output is never replaced silently: ``overwrite=true`` is the
  explicit intent and the Prism approval card is the person's actual consent.
* the result is probed with ffprobe before it replaces anything; a partial
  ffmpeg output is written to a sibling temp file and removed on failure.
"""

from __future__ import annotations

import functools
import json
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

from tools.prism_workspace import PrismWorkspaceScopeError, resolve_workspace_path, workspace_scope_root

MAX_TIMEOUT = 900.0
DEFAULT_TIMEOUT = 300.0
MAX_INPUTS = 20
MAX_DETAIL_CHARS = 2400

#: code -> русский шаблон.  Placeholders are filled from the result fields.
MEDIA_MESSAGES: dict[str, str] = {
    # Общее
    "internal_error": "Внутренняя ошибка медиа-инструмента; действие не выполнено",
    "workspace_unavailable": "Рабочая папка Prism не выбрана; операции с медиафайлами недоступны",
    "path_required": "Укажите путь к файлу",
    "path_not_found": (
        "Файл не найден: {path}. Проверенный абсолютный путь: {resolved_path} "
        "(отсчёт от {base_label})"
    ),
    "not_a_file": "Путь указывает не на файл: {path}",
    "path_outside_workspace": "Путь вне разрешённой области: {path}",
    "path_resolve_failed": "Не удалось безопасно разобрать путь: {path}",
    "output_parent_missing": (
        "Папка для результата не существует: {parent_path}. Проверенный абсолютный "
        "путь: {resolved_path} (исходный путь: {path}; отсчёт от {base_label})"
    ),
    "output_is_directory": "Путь результата указывает на папку: {path}",
    "output_exists": (
        "Файл уже существует: {path}. Передайте overwrite=true, чтобы перезаписать его "
        "после подтверждения"
    ),
    "output_same_as_input": "Путь результата совпадает с исходным файлом: {path}",
    "symlink_refused": "Запись в символическую ссылку запрещена: {path}",
    "extension_unsupported": (
        "Формат «{extension}» не поддерживается. Допустимые расширения: {allowed}"
    ),
    # Инструменты
    "ffmpeg_missing": "ffmpeg не найден. Установите его (macOS: brew install ffmpeg) и повторите",
    "ffprobe_missing": "ffprobe не найден. Установите ffmpeg (macOS: brew install ffmpeg) и повторите",
    "ffmpeg_failed": "ffmpeg завершился с ошибкой (код {returncode}): {detail}",
    "ffprobe_failed": "ffprobe не смог прочитать файл: {detail}",
    "command_timeout": "Медиа-операция не завершилась за {seconds} с; действие прервано",
    "probe_failed": "Не удалось прочитать метаданные файла: {path}",
    # Вход и параметры
    "input_no_video": "В файле нет видеодорожки: {path}",
    "input_no_audio": "В файле нет аудиодорожки: {path}",
    "action_invalid": "Неизвестное действие «{action}» для инструмента {tool}",
    "field_invalid": "Параметр {field} должен быть целым числом от {minimum} до {maximum}",
    "number_invalid": "Параметр {field} должен быть числом от {minimum} до {maximum}",
    "time_invalid": "Параметр {field} должен быть неотрицательным числом секунд",
    "time_conflict": "Укажите либо end, либо duration — не оба одновременно",
    "time_out_of_range": (
        "Отрезок {start}–{end} с выходит за пределы файла длительностью {total} с"
    ),
    "duration_unknown": "Не удалось определить длительность исходного файла",
    "inputs_too_few": "Для склейки нужно минимум два файла",
    "inputs_too_many": "За один вызов можно склеить не более {limit} файлов",
    "inputs_same_as_output": "Один из исходных файлов совпадает с результатом: {path}",
    # Видео
    "crop_size_invalid": (
        "Размер кадрирования должен быть положительным и чётным; видео {video_width}×{video_height}"
    ),
    "rotate_angle_invalid": "Угол поворота должен быть 90, 180 или 270 градусов",
    "speed_factor_invalid": "Скорость должна быть от 0.25 до 4",
    "text_required": "Укажите текст для наложения",
    "text_too_long": "Текст длиннее {limit} символов",
    "text_too_many_lines": "Текст содержит больше {limit} строк",
    "text_frame_overflow": "Текст не помещается в кадр: уменьшите font_size или сократите текст",
    "text_frame_overflow_min": (
        "Текст не помещается в кадр {width}×{height} даже при минимальном кегле "
        "{font_size}; сократите текст"
    ),
    "position_invalid": "Позиция текста должна быть top, center или bottom: {position}",
    "font_missing": "Не найден файл шрифта для наложения текста; укажите font",
    "color_invalid": "Недопустимый цвет: {color}",
    "text_renderer_missing": (
        "Для наложения текста нужен Pillow: им измеряется подпись и подбирается кегль"
    ),
    "subtitle_required": "Укажите файл субтитров",
    "subtitle_format_unsupported": (
        "Формат субтитров «{extension}» не поддерживается; используйте srt, ass или vtt"
    ),
    "subtitle_burn_unsupported": (
        "Эта сборка ffmpeg не содержит фильтр subtitles (libass); используйте subtitle_mode=embed"
    ),
    "ffmpeg_missing_libass": (
        "Вжигание субтитров недоступно: ни встроенная сборка ffmpeg, ни ffmpeg из PATH "
        "не содержат libass (фильтры subtitles/ass). Установите ffmpeg с libass "
        "(macOS: brew install ffmpeg) или укажите такую сборку в PRISM_FFMPEG"
    ),
    "subtitle_stream_missing": "В результате не появилась дорожка субтитров",
    "subtitle_mode_invalid": "Режим субтитров должен быть embed или burn: {mode}",
    # Аудио
    "gain_required": "Укажите gain_db (например, -6 для тише) или factor",
    "gain_conflict": "Укажите либо gain_db, либо factor — не оба одновременно",
    "gain_invalid": "Усиление должно быть от {minimum} до {maximum} дБ",
    "factor_invalid": "Множитель громкости должен быть от 0 до 10",
    "fade_required": "Укажите fade_in и/или fade_out в секундах",
    "fade_too_long": "Затухание длиннее файла: {fade} с при длительности {total} с",
    "noise_invalid": "Параметр {field} должен быть от {minimum} до {maximum}",
    "bitrate_invalid": "Битрейт должен быть от 32 до 512 кбит/с",
    "sample_rate_invalid": "Частота дискретизации должна быть от 8000 до 192000 Гц",
    # Результат
    "output_empty": "ffmpeg не создал файл результата",
    "write_failed": "Не удалось сохранить результат: {path}",
    "output_missing_stream": "В результате отсутствует дорожка: {stream}",
    "duration_mismatch": (
        "Длительность результата не совпала с ожидаемой: ожидалось {expected} с, "
        "получено {actual} с"
    ),
    "dimensions_mismatch": (
        "Размер результата не совпал: ожидалось {expected_width}×{expected_height}, "
        "получено {actual_width}×{actual_height}"
    ),
    "verification_failed": "Не удалось подтвердить результат по метаданным: {detail}",
    # Подтверждение
    "approval_denied": "Пользователь отклонил перезапись файла; ничего не изменено",
    "approval_timeout": "Пользователь не ответил вовремя; перезапись отменена",
    "approval_not_delivered": "Подтверждение перезаписи не доставлено; ничего не изменено",
    "approval_unavailable": "Перезапись заблокирована: подтверждение Prism недоступно",
    "approval_wrong_surface": (
        "Перезапись заблокирована: она доступна только в сеансе Prism с окном подтверждений"
    ),
}


class MediaToolError(Exception):
    """Media-tool failure with a stable machine code and a Russian message."""

    def __init__(self, code: str, *, detail: str | None = None, **params: Any) -> None:
        self.code = code
        self.params = params
        self.detail = detail
        super().__init__(media_error_text(code, detail=detail, **params))


def media_error_text(code: str, *, detail: str | None = None, **params: Any) -> str:
    template = MEDIA_MESSAGES.get(code, MEDIA_MESSAGES["internal_error"])
    values = dict(params)
    if detail:
        values.setdefault("detail", _bounded_detail(detail))
    values.setdefault("base_label", _base_label(values.get("base"), values.get("base_path")))
    try:
        return template.format(**values)
    except (KeyError, IndexError, ValueError):
        return template


def _base_label(base: Any, base_path: Any) -> str:
    """Human phrase for the folder a relative path was counted from."""
    if str(base or "") == "home":
        home = str(base_path or "").strip()
        return f"домашней папки {home}" if home else "домашней папки"
    return "абсолютного пути"


def _bounded_detail(detail: str) -> str:
    text = str(detail or "").strip()
    if len(text) <= MAX_DETAIL_CHARS:
        return text
    return text[-MAX_DETAIL_CHARS:]


def error_result(code: str, *, detail: str | None = None, **fields: Any) -> str:
    """One error shape for every media tool: Russian text + machine code."""
    bounded = _bounded_detail(detail or "")
    payload: dict[str, Any] = {
        "ok": False,
        "error": media_error_text(code, detail=bounded or None, **fields),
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
    if isinstance(exc, MediaToolError):
        return error_result(exc.code, detail=exc.detail, **exc.params)
    return error_result("internal_error", detail=f"{type(exc).__name__}: {exc}")


# ── binaries and process execution ──────────────────────────────────────────


@dataclass(frozen=True)
class FfmpegBinary:
    """One ffmpeg build chosen for a job, plus the filters it really has."""

    path: str
    filters: frozenset[str]

    @property
    def has_libass(self) -> bool:
        """True when this build renders ASS/text subtitles through libass."""
        return {"subtitles", "ass"} <= self.filters


_VERSION_RE = re.compile(r"(\d+)\.(\d+)(?:\.(\d+))?")
_FILTER_FLAGS_RE = re.compile(r"^[A-Z.|]{2,}$")


def _unique_paths(values: Iterable[str | Path]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        text = str(value)
        if text and text not in seen:
            seen.add(text)
            result.append(text)
    return result


def _is_executable(path: Path) -> bool:
    return path.is_file() and os.access(path, os.X_OK)


def _candidate_in(directory: Path, name: str) -> str | None:
    """``name`` inside *directory* if it is executable (PATHEXT-aware)."""
    found = shutil.which(name, path=str(directory))
    return found if found and _is_executable(Path(found)) else None


def _runtime_binary_dirs() -> list[Path]:
    """Directories next to the running Python/runtime that may ship a tool."""
    executable = Path(sys.executable).resolve()
    roots = (executable.parent, executable.parent.parent, executable.parent.parent.parent)
    return [candidate for root in roots for candidate in (root, root / "bin")]


def _tools_roots() -> list[Path]:
    """Hermes/Prism managed tools trees, nearest first."""
    roots: list[Path] = []
    for env_var in ("PRISM_HOME", "HERMES_HOME"):
        value = str(os.environ.get(env_var) or "").strip()
        if value:
            roots.append(Path(value).expanduser() / "tools")
    executable = Path(sys.executable).resolve()
    roots.append(executable.parent.parent / "tools")
    roots.append(Path.home() / ".hermes" / "tools")
    return [Path(item) for item in _unique_paths(roots)]


def _version_key(entry: Path) -> tuple[int, ...]:
    match = _VERSION_RE.search(entry.name)
    return tuple(int(part or 0) for part in match.groups()) if match else (0, 0, 0)


def _bundled_candidates(
    name: str,
    *,
    roots: Iterable[Path] | None = None,
    runtime_dirs: Iterable[Path] | None = None,
) -> list[str]:
    """Executable builds shipped with Prism/Hermes, closest first.

    Runtime-adjacent locations win over versioned ``tools/<name>-*/`` trees;
    within a tools root the newest version wins.  PATH is never consulted here.
    """
    found: list[str] = []
    for directory in runtime_dirs if runtime_dirs is not None else _runtime_binary_dirs():
        for candidate in (directory / name, directory / "bin" / name):
            match = _candidate_in(candidate.parent, candidate.name)
            if match:
                found.append(match)
    for root in roots if roots is not None else _tools_roots():
        try:
            entries = list(root.iterdir()) if root.is_dir() else []
        except OSError:
            entries = []
        versioned = sorted(
            (entry for entry in entries if entry.is_dir() and entry.name.startswith(f"{name}-")),
            key=_version_key,
            reverse=True,
        )
        for entry in versioned:
            for candidate in (entry / name, entry / "bin" / name):
                match = _candidate_in(candidate.parent, candidate.name)
                if match:
                    found.append(match)
        for candidate in (root / name, root / "bin" / name):
            match = _candidate_in(candidate.parent, candidate.name)
            if match:
                found.append(match)
    return _unique_paths(found)


def _path_candidates(name: str) -> list[str]:
    """Every runnable *name* on PATH, in PATH order."""
    found: list[str] = []
    for part in str(os.environ.get("PATH") or "").split(os.pathsep):
        if not part:
            continue
        candidate = shutil.which(name, path=part)
        if candidate and _is_executable(Path(candidate)):
            found.append(candidate)
    if not found:
        first = shutil.which(name)
        if first:
            found.append(first)
    return _unique_paths(found)


def _explicit_binary(env_var: str, code: str) -> str | None:
    override = str(os.environ.get(env_var) or "").strip()
    if not override:
        return None
    candidate = Path(override).expanduser()
    if candidate.is_file() and os.access(candidate, os.X_OK):
        return str(candidate)
    raise MediaToolError(code)


def _parse_filter_list(output: str) -> frozenset[str]:
    names: set[str] = set()
    for line in output.splitlines():
        parts = line.split()
        if len(parts) >= 3 and _FILTER_FLAGS_RE.match(parts[0]):
            names.add(parts[1])
    return frozenset(names)


@functools.lru_cache(maxsize=32)
def _probe_filters_cached(path: str, stamp: tuple[int, int]) -> frozenset[str] | None:
    """``ffmpeg -filters`` output for one build; None when it cannot run."""
    try:
        proc = subprocess.run(
            [path, "-hide_banner", "-filters"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20.0,
            check=False,
        )
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    if proc.returncode != 0:
        return None
    return _parse_filter_list(proc.stdout or "")


def _filters_for(path: str | Path) -> frozenset[str] | None:
    target = str(path)
    try:
        stat = os.stat(target)
    except OSError:
        return None
    return _probe_filters_cached(target, (stat.st_mtime_ns, stat.st_size))


def ffmpeg_path() -> str:
    """Path to ffmpeg: ``PRISM_FFMPEG`` → bundled Prism/Hermes build → PATH.

    A bundled build wins over PATH even when PATH points at a newer Homebrew
    binary: the managed build is the one Prism can rely on (it ships libass,
    libx264 and libfreetype on macOS).  A bundled file that cannot run is
    skipped instead of poisoning every operation.
    """
    override = _explicit_binary("PRISM_FFMPEG", "ffmpeg_missing")
    if override:
        return override
    for candidate in _bundled_candidates("ffmpeg"):
        if _filters_for(candidate) is not None:
            return candidate
    found = shutil.which("ffmpeg")
    if not found:
        raise MediaToolError("ffmpeg_missing")
    return found


def ffprobe_path() -> str:
    """Path to ffprobe: ``PRISM_FFPROBE`` → bundled build → PATH."""
    return _binary("ffprobe", "PRISM_FFPROBE", "ffprobe_missing")


def _binary(name: str, env_var: str, code: str) -> str:
    override = _explicit_binary(env_var, code)
    if override:
        return override
    bundled = _bundled_candidates(name)
    if bundled:
        return bundled[0]
    found = shutil.which(name)
    if not found:
        raise MediaToolError(code)
    return found


def ffmpeg_binary(path: str | None = None) -> FfmpegBinary:
    """The chosen build and its probed filters, for result reporting."""
    chosen = path or ffmpeg_path()
    return FfmpegBinary(chosen, _filters_for(chosen) or frozenset())


def ffmpeg_with_filters(*required: str, code: str = "ffmpeg_missing_libass") -> FfmpegBinary:
    """Pick a runnable ffmpeg that provides every *required* filter.

    ``PRISM_FFMPEG`` is an explicit pin: when it cannot provide the filters the
    caller gets *code* instead of a silent switch to another build.  Otherwise
    bundled builds are tried first, then every ffmpeg found on PATH.
    """
    wanted = tuple(name for name in dict.fromkeys(str(item) for item in required) if name)
    override = _explicit_binary("PRISM_FFMPEG", "ffmpeg_missing")
    if override:
        candidates = [override]
    else:
        candidates = _unique_paths([*_bundled_candidates("ffmpeg"), *_path_candidates("ffmpeg")])
    runnable: list[FfmpegBinary] = []
    for candidate in candidates:
        filters = _filters_for(candidate)
        if filters is None:
            continue
        binary = FfmpegBinary(candidate, filters)
        runnable.append(binary)
        if all(name in filters for name in wanted):
            return binary
    if not runnable:
        raise MediaToolError("ffmpeg_missing")
    raise MediaToolError(code, ffmpeg_path=runnable[0].path, ffmpeg_has_libass=False)


def ffmpeg_for_subtitles() -> FfmpegBinary:
    """A build able to burn subtitles: both ``subtitles`` and ``ass`` (libass)."""
    return ffmpeg_with_filters("subtitles", "ass")


def run_media(
    argv: Sequence[str],
    *,
    timeout: float = DEFAULT_TIMEOUT,
    tool: str = "ffmpeg",
) -> subprocess.CompletedProcess[str]:
    """Run one argv list without a shell.

    ``shell=False`` is the whole injection boundary: every path, title and
    filter value stays a single argument.  A timeout kills the child instead of
    returning a half-finished operation.  The protocol whitelist keeps a local
    playlist from turning into an HTTP fetch.
    """
    command = list(argv)
    if len(command) > 1 and "-protocol_whitelist" not in command:
        command[1:1] = ["-protocol_whitelist", "file,pipe"]
    try:
        return subprocess.run(
            command,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=max(1.0, min(float(timeout), MAX_TIMEOUT)),
            check=False,
        )
    except FileNotFoundError as exc:
        raise MediaToolError("ffmpeg_missing" if tool == "ffmpeg" else "ffprobe_missing") from exc
    except subprocess.TimeoutExpired as exc:
        raise MediaToolError("command_timeout", seconds=int(timeout)) from exc
    except PermissionError as exc:
        raise MediaToolError(
            "ffmpeg_missing" if tool == "ffmpeg" else "ffprobe_missing", detail=str(exc)
        ) from exc


def _failure_detail(proc: subprocess.CompletedProcess[str]) -> str:
    text = (proc.stderr or proc.stdout or "").strip()
    return _bounded_detail(text) or f"код {proc.returncode}"


def run_ffmpeg(argv: Sequence[str], *, timeout: float = DEFAULT_TIMEOUT) -> None:
    """Run ffmpeg and turn a non-zero exit into a coded Russian error."""
    proc = run_media(argv, timeout=timeout, tool="ffmpeg")
    if proc.returncode != 0:
        raise MediaToolError("ffmpeg_failed", detail=_failure_detail(proc), returncode=proc.returncode)


def run_ffmpeg_to(argv: Sequence[str], temp: str | Path, *, timeout: float = DEFAULT_TIMEOUT) -> None:
    """Run ffmpeg for a staged result and remove its partial file on failure."""
    try:
        run_ffmpeg(argv, timeout=timeout)
    except BaseException:
        discard(Path(temp))
        raise


def _available_filters() -> frozenset[str]:
    filters = _filters_for(ffmpeg_path())
    if filters is None:
        raise MediaToolError("ffmpeg_missing")
    return filters


def has_filter(name: str) -> bool:
    """True when this ffmpeg build provides a filter (drawtext, subtitles, ...)."""
    try:
        return name in _available_filters()
    except MediaToolError:
        return False


def clear_capability_cache() -> None:
    """Forget the cached ffmpeg filter lists (tests and ffmpeg upgrades)."""
    _probe_filters_cached.cache_clear()


# ── probing ─────────────────────────────────────────────────────────────────


def _as_float(value: Any, default: float = 0.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number if number == number and number not in (float("inf"), float("-inf")) else default


def _as_int(value: Any, default: int = 0) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default


def _fraction(value: Any) -> float:
    text = str(value or "").strip()
    if "/" in text:
        numerator, _, denominator = text.partition("/")
        bottom = _as_float(denominator)
        return _as_float(numerator) / bottom if bottom else 0.0
    return _as_float(text)


def _rotation(stream: dict[str, Any]) -> int:
    for item in stream.get("side_data_list") or []:
        if isinstance(item, dict) and "rotation" in item:
            return int(round(_as_float(item.get("rotation"))))
    tags = stream.get("tags") or {}
    return int(round(_as_float(tags.get("rotate"))))


def probe_media(path: str | Path) -> dict[str, Any]:
    """Read real container/stream metadata with ffprobe.

    Raises :class:`MediaToolError` (``probe_failed``) when ffprobe cannot read
    the file — never invents a duration or codec.
    """
    target = str(path)
    proc = run_media(
        [
            ffprobe_path(),
            "-v", "error",
            "-print_format", "json",
            "-show_format",
            "-show_streams",
            target,
        ],
        timeout=60.0,
        tool="ffprobe",
    )
    if proc.returncode != 0:
        raise MediaToolError(
            "probe_failed", path=target, detail=_failure_detail(proc)
        )
    try:
        data = json.loads(proc.stdout or "{}")
    except json.JSONDecodeError as exc:
        raise MediaToolError("probe_failed", path=target, detail=str(exc)) from exc

    streams = [item for item in (data.get("streams") or []) if isinstance(item, dict)]
    fmt = data.get("format") if isinstance(data.get("format"), dict) else {}
    video = next((item for item in streams if item.get("codec_type") == "video"), None)
    audio = next((item for item in streams if item.get("codec_type") == "audio"), None)
    subtitle = next((item for item in streams if item.get("codec_type") == "subtitle"), None)

    duration = _as_float(fmt.get("duration"))
    if duration <= 0:
        durations = [_as_float(item.get("duration")) for item in streams]
        duration = max(durations, default=0.0)

    metadata: dict[str, Any] = {
        "path": target,
        "bytes": _as_int(fmt.get("size"), Path(target).stat().st_size if Path(target).exists() else 0),
        "format": str(fmt.get("format_name") or ""),
        "duration_seconds": round(duration, 3),
        "bit_rate": _as_int(fmt.get("bit_rate")),
        "streams": len(streams),
    }
    if video is not None:
        fps = _fraction(video.get("avg_frame_rate")) or _fraction(video.get("r_frame_rate"))
        metadata["video"] = {
            "codec": str(video.get("codec_name") or ""),
            "width": _as_int(video.get("width")),
            "height": _as_int(video.get("height")),
            "fps": round(fps, 3),
            "pix_fmt": str(video.get("pix_fmt") or ""),
            "rotation": _rotation(video),
        }
    if audio is not None:
        metadata["audio"] = {
            "codec": str(audio.get("codec_name") or ""),
            "sample_rate": _as_int(audio.get("sample_rate")),
            "channels": _as_int(audio.get("channels")),
            "channel_layout": str(audio.get("channel_layout") or ""),
            "bit_rate": _as_int(audio.get("bit_rate")),
        }
    if subtitle is not None:
        tags = subtitle.get("tags") or {}
        metadata["subtitle"] = {
            "codec": str(subtitle.get("codec_name") or ""),
            "language": str(tags.get("language") or ""),
        }
    return metadata


def metadata_summary(metadata: dict[str, Any]) -> dict[str, Any]:
    """The fields a person actually needs after an edit (keeps results compact)."""
    summary: dict[str, Any] = {
        "duration_seconds": metadata.get("duration_seconds", 0.0),
        "size_bytes": metadata.get("bytes", 0),
        "format": metadata.get("format", ""),
    }
    if "video" in metadata:
        summary["video"] = metadata["video"]
    if "audio" in metadata:
        summary["audio"] = metadata["audio"]
    if "subtitle" in metadata:
        summary["subtitle"] = metadata["subtitle"]
    return summary


# ── paths ───────────────────────────────────────────────────────────────────


def _home_directory() -> Path:
    """Base for relative media paths; a test seam, like the image/vision tools."""
    return Path.home()


@dataclass(frozen=True)
class _PathBasis:
    """A path before workspace resolution, plus the folder it was counted from."""

    candidate: Path
    kind: str  # "home" for relative input, "absolute" for a full path
    base_path: str

    @property
    def label(self) -> str:
        return _base_label(self.kind, self.base_path)

    def error_fields(self, resolved: Path) -> dict[str, str]:
        """Structured fields every path error carries: the real path and its base."""
        return {
            "resolved_path": str(resolved),
            "base": self.kind,
            "base_path": self.base_path,
            "base_label": self.label,
        }


def _local_candidate(path: str | Path) -> _PathBasis:
    """``Downloads/clip.mp4`` → ``~/Downloads/clip.mp4``; absolute paths stay as given.

    Counting relative paths from the process working directory (``/`` in the
    Prism runtime) made every ``Downloads/...`` call fail even though the file
    was exactly where the person said it was.  Home is the base the image and
    file tools already use, so media tools follow the same rule.
    """
    raw = Path(str(path or "").strip()).expanduser()
    if raw.is_absolute():
        return _PathBasis(raw, "absolute", "")
    home = _home_directory()
    return _PathBasis(home / raw, "home", str(home))


def resolve_input(path: str | Path, task_id: str) -> Path:
    """Resolve an existing input file inside the Prism workspace grant."""
    if workspace_scope_root(task_id) is None:
        raise MediaToolError("workspace_unavailable")
    raw = str(path or "").strip()
    if not raw:
        raise MediaToolError("path_required")
    basis = _local_candidate(raw)
    try:
        resolved = resolve_workspace_path(basis.candidate, task_id)
    except PrismWorkspaceScopeError as exc:
        raise MediaToolError(
            "path_outside_workspace",
            path=raw,
            detail=str(exc),
            **basis.error_fields(basis.candidate),
        ) from exc
    if not resolved.exists():
        raise MediaToolError(
            "path_not_found", path=raw, **basis.error_fields(resolved)
        )
    if not resolved.is_file():
        raise MediaToolError(
            "not_a_file", path=raw, **basis.error_fields(resolved)
        )
    return resolved


def resolve_output(path: str | Path, task_id: str) -> Path:
    """Resolve a future output path: parent exists, target is not a folder/symlink."""
    if workspace_scope_root(task_id) is None:
        raise MediaToolError("workspace_unavailable")
    raw = str(path or "").strip()
    if not raw:
        raise MediaToolError("path_required")
    basis = _local_candidate(raw)
    if basis.candidate.is_symlink():
        raise MediaToolError("symlink_refused", path=raw)
    try:
        resolved = resolve_workspace_path(basis.candidate, task_id)
    except PrismWorkspaceScopeError as exc:
        raise MediaToolError(
            "path_outside_workspace",
            path=raw,
            detail=str(exc),
            **basis.error_fields(basis.candidate),
        ) from exc
    if not resolved.parent.exists() or not resolved.parent.is_dir():
        raise MediaToolError(
            "output_parent_missing",
            path=raw,
            parent_path=str(resolved.parent),
            **basis.error_fields(resolved),
        )
    if resolved.exists() and resolved.is_dir():
        raise MediaToolError("output_is_directory", path=raw)
    return resolved


def ensure_extension(output: Path, allowed: dict[str, Any]) -> str:
    """Validate the output extension against a format table; returns the suffix."""
    suffix = output.suffix.lower()
    if suffix not in allowed:
        raise MediaToolError(
            "extension_unsupported",
            extension=suffix or "(без расширения)",
            allowed=", ".join(sorted(allowed)),
        )
    return suffix


def ensure_not_input(output: Path, inputs: Iterable[Path]) -> None:
    for item in inputs:
        if output == item:
            raise MediaToolError("output_same_as_input", path=str(output))


# ── output encoding tables ──────────────────────────────────────────────────

AUDIO_FORMATS: dict[str, dict[str, Any]] = {
    ".mp3": {"codec": "libmp3lame", "label": "MP3"},
    ".wav": {"codec": "pcm_s16le", "label": "WAV"},
    ".aac": {"codec": "aac", "label": "AAC"},
    ".flac": {"codec": "flac", "label": "FLAC"},
}

VIDEO_FORMATS: dict[str, dict[str, Any]] = {
    ".mp4": {"label": "MP4"},
    ".mov": {"label": "MOV"},
    ".mkv": {"label": "MKV"},
}


def audio_codec_args(
    suffix: str,
    *,
    bitrate: int | None = None,
    sample_rate: int | None = None,
) -> list[str]:
    """Codec arguments for one supported audio container."""
    if suffix not in AUDIO_FORMATS:
        raise MediaToolError(
            "extension_unsupported",
            extension=suffix or "(без расширения)",
            allowed=", ".join(sorted(AUDIO_FORMATS)),
        )
    codec = AUDIO_FORMATS[suffix]["codec"]
    if codec == "aac":
        args = ["-c:a", "aac", "-b:a", f"{bitrate or 192}k"]
    elif codec == "libmp3lame":
        args = ["-c:a", "libmp3lame", "-b:a", f"{bitrate}k"] if bitrate else [
            "-c:a", "libmp3lame", "-q:a", "2",
        ]
    else:
        args = ["-c:a", codec]
    if sample_rate:
        args += ["-ar", str(sample_rate)]
    return args


def video_codec_args(suffix: str) -> list[str]:
    """H.264/AAC arguments that every supported video container accepts."""
    if suffix not in VIDEO_FORMATS:
        raise MediaToolError(
            "extension_unsupported",
            extension=suffix or "(без расширения)",
            allowed=", ".join(sorted(VIDEO_FORMATS)),
        )
    args = [
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
        "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k",
    ]
    if suffix in {".mp4", ".mov"}:
        args += ["-movflags", "+faststart"]
    return args


# ── confirmation for overwrite ──────────────────────────────────────────────


def approve_overwrite(
    tool_name: str,
    arguments: dict[str, Any],
    *,
    output: Path,
    subject: str,
) -> None:
    """Ask the live Prism window before replacing an existing file (fail closed)."""
    try:
        from tools.prism_action_approval import request_prism_action_approval
    except Exception as exc:  # noqa: BLE001 - a missing approval stack must block, not crash
        raise MediaToolError("approval_unavailable", detail=str(exc)) from exc
    description = (
        f"Перезаписать существующий файл «{output.name}» ({format_bytes(_size(output))}). "
        "Старое содержимое будет потеряно."
    )
    try:
        blocked = request_prism_action_approval(
            tool_name, arguments, description=description, subject=subject
        )
    except Exception as exc:  # noqa: BLE001
        raise MediaToolError("approval_unavailable", detail=str(exc)) from exc
    if blocked:
        raise MediaToolError(_approval_code(blocked), detail=str(blocked))


def _approval_code(raw: str) -> str:
    text = str(raw or "")
    if "requires an active Prism session" in text:
        return "approval_wrong_surface"
    if "не доставлено" in text:
        return "approval_not_delivered"
    if "не ответил" in text:
        return "approval_timeout"
    if "запретил" in text or "denied" in text.lower():
        return "approval_denied"
    return "approval_unavailable"


def prepare_overwrite(
    output: Path,
    *,
    overwrite: bool,
    tool_name: str,
    arguments: dict[str, Any],
    subject: str,
) -> None:
    """Gate replacement of an existing file behind intent + one-time approval."""
    if not output.exists():
        return
    if not overwrite:
        raise MediaToolError("output_exists", path=str(output))
    approve_overwrite(tool_name, arguments, output=output, subject=subject)


def _size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def format_bytes(size: int) -> str:
    value = float(max(0, int(size)))
    for unit in ("Б", "КБ", "МБ", "ГБ"):
        if value < 1024 or unit == "ГБ":
            return f"{value:.0f} {unit}" if unit == "Б" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} ГБ"


# ── result verification ─────────────────────────────────────────────────────


def temp_output_for(output: Path) -> Path:
    """A sibling temp path with the same suffix (atomic replace, same filesystem)."""
    return output.parent / f".{output.stem}.prism-part-{uuid.uuid4().hex[:10]}{output.suffix}"


def discard(path: Path) -> None:
    """Remove our own partial temp file; user files are never passed here."""
    try:
        path.unlink()
    except OSError:
        pass


def verify_result(
    path: Path,
    *,
    expect_video: bool = False,
    expect_audio: bool = False,
    expect_subtitle: bool = False,
    expected_duration: float | None = None,
    expected_dimensions: tuple[int, int] | None = None,
    duration_tolerance: float = 0.3,
    check_duration: bool = True,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Probe a finished temp file and confirm its real streams and duration.

    Returns ``(metadata, verification)`` or raises a coded error.  A wrong
    duration is a failure, not a warning: the user asked for a specific cut and
    must not receive a silently different one.
    """
    if not path.exists() or path.stat().st_size <= 0:
        raise MediaToolError("output_empty")
    metadata = probe_media(path)
    if expect_video and "video" not in metadata:
        raise MediaToolError("output_missing_stream", stream="видео")
    if expect_audio and "audio" not in metadata:
        raise MediaToolError("output_missing_stream", stream="аудио")
    if expect_subtitle and "subtitle" not in metadata:
        raise MediaToolError("subtitle_stream_missing")

    verification: dict[str, Any] = {"verified": True}
    if expected_dimensions is not None:
        video = metadata.get("video") or {}
        actual_size = (int(video.get("width", 0)), int(video.get("height", 0)))
        if actual_size != tuple(expected_dimensions):
            raise MediaToolError(
                "dimensions_mismatch",
                expected_width=expected_dimensions[0],
                expected_height=expected_dimensions[1],
                actual_width=actual_size[0],
                actual_height=actual_size[1],
            )
        verification["width"] = actual_size[0]
        verification["height"] = actual_size[1]
    actual = _as_float(metadata.get("duration_seconds"))
    if check_duration and expected_duration is not None:
        expected = max(0.0, float(expected_duration))
        tolerance = max(float(duration_tolerance), expected * 0.03)
        delta = abs(actual - expected)
        verification.update(
            {
                "expected_duration": round(expected, 3),
                "actual_duration": round(actual, 3),
                "delta": round(delta, 3),
                "tolerance": round(tolerance, 3),
            }
        )
        if delta > tolerance:
            raise MediaToolError(
                "duration_mismatch",
                expected=round(expected, 3),
                actual=round(actual, 3),
            )
    return metadata, verification


def finalize(temp_path: Path, output: Path) -> None:
    """Atomically move a verified temp result over the destination."""
    os.replace(temp_path, output)


# ── misc helpers ────────────────────────────────────────────────────────────


def seconds(value: Any, *, field: str) -> float:
    """Accept a non-negative number of seconds or ``HH:MM:SS.mmm``/``MM:SS``."""
    if isinstance(value, bool) or value is None:
        raise MediaToolError("time_invalid", field=field)
    if isinstance(value, (int, float)):
        number = float(value)
    else:
        text = str(value).strip()
        if not text:
            raise MediaToolError("time_invalid", field=field)
        try:
            if ":" in text:
                parts = text.split(":")
                if len(parts) not in {2, 3}:
                    raise ValueError(text)
                number = 0.0
                for part in parts:
                    number = number * 60 + float(part)
            else:
                number = float(text)
        except ValueError as exc:
            raise MediaToolError("time_invalid", field=field) from exc
    if number < 0 or number != number:
        raise MediaToolError("time_invalid", field=field)
    return number


def number(
    value: Any,
    *,
    field: str,
    minimum: float,
    maximum: float,
    code: str = "number_invalid",
) -> float:
    if isinstance(value, bool) or value is None:
        raise MediaToolError(code, field=field, minimum=minimum, maximum=maximum)
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise MediaToolError(code, field=field, minimum=minimum, maximum=maximum) from exc
    if result != result or not minimum <= result <= maximum:
        raise MediaToolError(code, field=field, minimum=minimum, maximum=maximum)
    return result


def integer(
    value: Any,
    *,
    field: str,
    minimum: int,
    maximum: int,
    code: str = "field_invalid",
) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not minimum <= value <= maximum:
        raise MediaToolError(code, field=field, minimum=minimum, maximum=maximum)
    return value


def time_window(
    *,
    start: Any,
    end: Any,
    duration: Any,
    total: float,
) -> tuple[float, float]:
    """Resolve (start, duration) for a cut inside a file of *total* seconds."""
    start_s = seconds(start, field="start") if start is not None else 0.0
    if end is not None and duration is not None:
        raise MediaToolError("time_conflict")
    if total <= 0:
        raise MediaToolError("duration_unknown")
    if start_s > total + 1e-6:
        raise MediaToolError("time_out_of_range", start=start_s, end=start_s, total=round(total, 3))
    if end is not None:
        end_s = seconds(end, field="end")
        if end_s <= start_s:
            raise MediaToolError("time_out_of_range", start=start_s, end=end_s, total=round(total, 3))
        if end_s > total + 0.05:
            raise MediaToolError("time_out_of_range", start=start_s, end=end_s, total=round(total, 3))
        return start_s, end_s - start_s
    if duration is not None:
        duration_s = seconds(duration, field="duration")
        if duration_s <= 0:
            raise MediaToolError("time_out_of_range", start=start_s, end=start_s + duration_s, total=round(total, 3))
        if start_s + duration_s > total + 0.05:
            raise MediaToolError(
                "time_out_of_range",
                start=start_s,
                end=round(start_s + duration_s, 3),
                total=round(total, 3),
            )
        return start_s, duration_s
    remaining = max(0.0, total - start_s)
    if remaining <= 0:
        raise MediaToolError(
            "time_out_of_range", start=start_s, end=start_s, total=round(total, 3)
        )
    return start_s, remaining


def input_list(inputs: Any, *, task_id: str) -> list[Path]:
    """Resolve and validate a concat input list."""
    if isinstance(inputs, str):
        items: list[Any] = [part.strip() for part in inputs.split(",") if part.strip()]
    elif isinstance(inputs, (list, tuple)):
        items = list(inputs)
    else:
        items = []
    if len(items) < 2:
        raise MediaToolError("inputs_too_few")
    if len(items) > MAX_INPUTS:
        raise MediaToolError("inputs_too_many", limit=MAX_INPUTS)
    return [resolve_input(item, task_id) for item in items]


def make_workdir() -> tempfile.TemporaryDirectory[str]:
    """Short-lived scratch dir for filter lists, rendered text, and copied subs."""
    return tempfile.TemporaryDirectory(prefix="prism-media-")


def escape_filter_path(path: str | Path) -> str:
    """Escape one absolute path for use inside an ffmpeg filter argument."""
    text = str(path).replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")
    for char in ("[", "]", ",", ";"):
        text = text.replace(char, f"\\{char}")
    return f"'{text}'"


def text_preview(value: str, *, limit: int = 120) -> str:
    text = str(value).replace("\n", " ").strip()
    return text if len(text) <= limit else text[: limit - 1] + "…"
