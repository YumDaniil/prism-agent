"""Prism on-device translation through Apple's Translation framework.

The tool runs a tiny Swift helper (``PrismTranslate``) that ships inside the app
bundle at ``Contents/Resources/PrismTranslate``.  There is no pip dependency and
no network client: ``TranslationSession`` translates locally with the language
packs macOS already installed.

Why a helper instead of a Python bridge: Apple exposes ``TranslationSession``
only to Swift.  On macOS 26+ it has a public
``init(installedSource:target:)`` that works from a command-line process, so a
headless helper can translate when both packs are installed.  That initializer
is *not* a download UI: ``canRequestDownloads`` is ``false`` for a CLI session,
and ``translate`` throws ``TranslationError.notInstalled`` when a pack is
missing.  The tool therefore returns ``language_pack_missing`` with the exact
System Settings path instead of pretending to have translated.

Errors are ``{"ok": false, "error": <русский текст>, "code": <machine code>}``.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Iterable

from tools.registry import registry

HELPER_NAME = "PrismTranslate"
DEFAULT_SOURCE = "ru"
DEFAULT_TARGET = "en"
DEFAULT_TIMEOUT = 120.0
MAX_TIMEOUT = 300.0
MAX_TEXT_CHARS = 20_000
CHUNK_CHARS = 3_500
MAX_DETAIL_CHARS = 2_000

#: BCP-47-ish language tags: ``ru``, ``en-US``, ``zh-Hans``, ``pt-BR``.
_LANGUAGE_RE = re.compile(r"^[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*$")

MESSAGES: dict[str, str] = {
    "internal_error": "Внутренняя ошибка инструмента перевода; действие не выполнено",
    "invalid_arguments": "Некорректный параметр: {detail}",
    "invalid_language": "Некорректный код языка «{value}» в параметре {field}",
    "same_language": "Исходный и целевой языки совпадают: {language}",
    "empty_text": "Нечего переводить: текст пустой",
    "text_too_long": "Текст длиннее {limit} символов; сократите его и повторите запрос",
    "helper_missing": (
        "Системный помощник Prism Translate не найден. Пересоберите приложение "
        "Prism (helper PrismTranslate собирается в Contents/Resources) или задайте "
        "переменную PRISM_TRANSLATE_HELPER"
    ),
    "helper_failed": "Помощник Prism Translate вернул некорректный ответ: {detail}",
    "timeout": "Перевод не завершился за {seconds} с; действие прервано",
    "unsupported_os": (
        "Перевод из командной строки доступен только в macOS 26 или новее. "
        "В macOS 15–25 Apple Translation работает лишь внутри SwiftUI-окна"
    ),
    "unsupported_language": "Apple Translation не поддерживает язык: {detail}",
    "language_pack_missing": (
        "Языковой пакет Apple для перевода {source}→{target} не установлен. "
        "Откройте «Системные настройки» → «Основные» → «Язык и регион» → "
        "«Языки перевода», загрузите оба языка и повторите запрос. "
        "Из командной строки Apple не разрешает запускать загрузку пакетов."
    ),
    "translation_failed": "Apple Translation не смог перевести текст: {detail}",
}

#: Helper exit code -> tool error code.  A missing pack stays distinct from a
#: genuine engine failure so the caller can tell the user what to install.
_HELPER_CODE_MAP = {
    "usage": "invalid_arguments",
    "input_error": "invalid_arguments",
    "unsupported_language": "unsupported_language",
    "language_pack_missing": "language_pack_missing",
    "translation_failed": "translation_failed",
    "unsupported_os": "unsupported_os",
    "internal_error": "translation_failed",
}


class TranslateToolError(Exception):
    """A stable code plus the fields interpolated into its Russian message."""

    def __init__(self, code: str, *, detail: str | None = None, **params: Any) -> None:
        self.code = code
        self.detail = detail or ""
        self.params = params
        super().__init__(self.detail or code)


def _bounded(text: str, limit: int = MAX_DETAIL_CHARS) -> str:
    value = str(text or "").strip()
    return value if len(value) <= limit else value[-limit:]


def error_text(code: str, *, detail: str | None = None, **fields: Any) -> str:
    template = MESSAGES.get(code) or MESSAGES["internal_error"]
    values = {key: value for key, value in fields.items() if value is not None}
    values.setdefault("detail", detail or "")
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


# ── helper discovery ────────────────────────────────────────────────────────


def _helper_candidates() -> Iterable[Path]:
    """Places the helper may live, bundle first.

    In a Prism bundle the interpreter is ``Contents/Resources/PrismRuntime/
    Python/bin/python3.11`` and this module is ``Contents/Resources/Source/
    tools/prism_translate_tool.py``; both resolve ``Contents/Resources`` within
    four parents.  The source checkout keeps a development copy under
    ``apps/macos/build`` for manual runs.
    """
    executable = Path(sys_executable()).resolve()
    for parent in list(executable.parents)[:5]:
        yield parent / HELPER_NAME
    module = Path(__file__).resolve()
    for parent in list(module.parents)[:4]:
        yield parent / HELPER_NAME
    yield Path(sys_prefix()).resolve().parent / HELPER_NAME
    yield module.parents[1] / "apps" / "macos" / "build" / HELPER_NAME


def sys_executable() -> str:
    """Seam for tests; the helper sits next to the bundled interpreter's Resources."""
    return sys.executable


def sys_prefix() -> str:
    """Seam for tests; a bundle's ``sys.prefix`` is ``.../PrismRuntime/Python``."""
    return sys.prefix


def translate_helper_path() -> str:
    """Absolute path to ``PrismTranslate``; raises ``helper_missing``."""
    override = str(os.environ.get("PRISM_TRANSLATE_HELPER") or "").strip()
    if override:
        candidate = Path(override).expanduser()
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
        raise TranslateToolError(
            "helper_missing",
            detail=f"PRISM_TRANSLATE_HELPER указывает на недоступный файл: {candidate}",
        )
    for candidate in _helper_candidates():
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    found = shutil.which(HELPER_NAME)
    if found:
        return found
    raise TranslateToolError("helper_missing")


# ── helper execution ────────────────────────────────────────────────────────


def _parse_helper_json(stdout: str) -> dict[str, Any] | None:
    text = str(stdout or "").strip()
    if not text:
        return None
    try:
        value = json.loads(text)
    except ValueError:
        # A crash report or a stray warning before the JSON: keep the last object.
        start = text.rfind("{")
        if start < 0:
            return None
        try:
            value = json.loads(text[start:])
        except ValueError:
            return None
    return value if isinstance(value, dict) else None


def run_translate_helper(
    arguments: list[str],
    *,
    text: str | None = None,
    timeout: float = DEFAULT_TIMEOUT,
) -> dict[str, Any]:
    """Run one helper argv list and return its JSON object.

    ``shell=False`` is explicit: text may contain quotes, newlines or ``;``.
    """
    helper = translate_helper_path()
    seconds = max(1.0, min(float(timeout), MAX_TIMEOUT))
    try:
        proc = subprocess.run(
            [helper, *arguments],
            input=text,
            stdin=subprocess.DEVNULL if text is None else None,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=seconds,
            check=False,
        )
    except FileNotFoundError as exc:
        raise TranslateToolError("helper_missing", detail=str(exc)) from exc
    except PermissionError as exc:
        raise TranslateToolError("helper_missing", detail=str(exc)) from exc
    except subprocess.TimeoutExpired as exc:
        raise TranslateToolError("timeout", seconds=int(seconds)) from exc

    payload = _parse_helper_json(proc.stdout)
    if proc.returncode != 0:
        helper_code = str((payload or {}).get("code") or "").strip()
        detail = str((payload or {}).get("error") or proc.stderr or "").strip()
        code = _HELPER_CODE_MAP.get(helper_code, "translation_failed")
        raise TranslateToolError(code, detail=_bounded(detail) or helper_code)
    if payload is None:
        detail = (proc.stderr or proc.stdout or "").strip()[-MAX_DETAIL_CHARS:]
        raise TranslateToolError("helper_failed", detail=detail or "пустой ответ")
    if payload.get("ok") is False:
        helper_code = str(payload.get("code") or "").strip()
        code = _HELPER_CODE_MAP.get(helper_code, "translation_failed")
        raise TranslateToolError(code, detail=_bounded(str(payload.get("error") or "")))
    return payload


# ── argument normalisation ──────────────────────────────────────────────────


def _normalise_language(value: Any, field: str) -> str:
    raw = str(value or "").strip().replace("_", "-")
    if not raw:
        raise TranslateToolError("invalid_language", value="(пусто)", field=field)
    if not _LANGUAGE_RE.fullmatch(raw):
        raise TranslateToolError("invalid_language", value=raw, field=field)
    return raw


def _primary_subtag(language: str) -> str:
    return language.split("-", 1)[0].lower()


def _split_long_line(line: str, limit: int) -> list[str]:
    """Break one oversized line at sentence, then word, then hard boundaries."""
    pieces: list[str] = []
    rest = line
    while len(rest) > limit:
        window = rest[:limit]
        cut = -1
        for separator in (". ", "! ", "? ", "; ", ", "):
            index = window.rfind(separator)
            if index > cut:
                cut = index + len(separator)
        if cut < limit // 3:
            index = window.rfind(" ")
            if index > cut:
                cut = index + 1
        if cut <= 0:
            cut = limit
        piece = rest[:cut].strip()
        if piece:
            pieces.append(piece)
        rest = rest[cut:].lstrip()
    if rest.strip():
        pieces.append(rest.strip())
    return pieces


def _split_for_translation(text: str, limit: int = CHUNK_CHARS) -> list[str]:
    """Split text into <= *limit* chunks without cutting a normal line.

    Apple translates a paragraph better than isolated sentences, so lines are
    packed together until the limit.  Only an individual line longer than the
    limit is split, and then at sentence/word boundaries.
    """
    if len(text) <= limit:
        return [text]
    chunks: list[str] = []
    current: list[str] = []
    size = 0
    for line in text.split("\n"):
        if len(line) > limit:
            if current:
                chunks.append("\n".join(current))
                current = []
                size = 0
            chunks.extend(_split_long_line(line, limit))
            continue
        addition = len(line) + (1 if current else 0)
        if current and size + addition > limit:
            chunks.append("\n".join(current))
            current = []
            size = 0
            addition = len(line)
        current.append(line)
        size += addition
    if current:
        chunks.append("\n".join(current))
    return [chunk for chunk in chunks if chunk.strip()]


# ── translate_text ──────────────────────────────────────────────────────────


def translate_text_tool(
    text: str,
    source: str = DEFAULT_SOURCE,
    target: str | None = None,
    task_id: str = "default",
) -> str:
    """Translate text on-device with Apple Translation; returns JSON."""
    del task_id  # no file access, kept for the shared Prism handler signature
    try:
        raw_text = str(text or "")
        if not raw_text.strip():
            raise TranslateToolError("empty_text")
        if len(raw_text) > MAX_TEXT_CHARS:
            raise TranslateToolError("text_too_long", limit=MAX_TEXT_CHARS)

        source_language = _normalise_language(source, "source")
        if target is None or not str(target).strip():
            # ru↔en is the product default: English input goes back to Russian.
            target_language = "ru" if _primary_subtag(source_language) == "en" else DEFAULT_TARGET
        else:
            target_language = _normalise_language(target, "target")
        if _primary_subtag(source_language) == _primary_subtag(target_language):
            raise TranslateToolError(
                "same_language",
                language=f"{source_language}→{target_language}",
            )

        chunks = _split_for_translation(raw_text)
        started = time.monotonic()
        translated_chunks: list[str] = []
        for chunk in chunks:
            payload = run_translate_helper(
                [
                    "translate",
                    "--source", source_language,
                    "--target", target_language,
                    "--stdin",
                ],
                text=chunk,
                timeout=DEFAULT_TIMEOUT,
            )
            translated = str(payload.get("target_text") or "")
            if not translated.strip():
                raise TranslateToolError(
                    "translation_failed",
                    detail="помощник вернул пустой перевод",
                )
            translated_chunks.append(translated.strip())

        translated_text = "\n".join(translated_chunks)
        elapsed_ms = int((time.monotonic() - started) * 1000)
        return ok_result(
            source_language=source_language,
            target_language=target_language,
            translated_text=translated_text,
            source_characters=len(raw_text),
            translated_characters=len(translated_text),
            chunks=len(chunks),
            elapsed_ms=elapsed_ms,
            engine="Apple Translation (on-device)",
            verification={
                "verified": True,
                "engine": "apple_translation",
                "on_device": True,
                "chunks": len(chunks),
            },
        )
    except TranslateToolError as exc:
        return error_result(
            exc.code,
            detail=exc.detail,
            source=str(source or ""),
            target=str(target or ""),
            **exc.params,
        )
    except Exception as exc:  # noqa: BLE001 - one boundary turns every failure into JSON
        return error_result("internal_error", detail=f"{type(exc).__name__}: {exc}")


TRANSLATE_TEXT_SCHEMA = {
    "name": "translate_text",
    "description": (
        "Translate text fully on-device with Apple Translation (ru↔en by "
        "default). Requires macOS 26+ and the Apple language packs installed; "
        "returns language_pack_missing with setup instructions when absent."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "text": {
                "type": "string",
                "description": "Text to translate (up to 20000 characters).",
            },
            "source": {
                "type": "string",
                "default": DEFAULT_SOURCE,
                "description": "Source language identifier, e.g. ru or en-US.",
            },
            "target": {
                "type": "string",
                "description": (
                    "Target language identifier, e.g. en or ru-RU. Defaults to "
                    "en, or ru when source is English."
                ),
            },
        },
        "required": ["text"],
        "additionalProperties": False,
    },
}


def _handle_translate_text(args: dict[str, Any], **kwargs: Any) -> str:
    return translate_text_tool(
        str(args.get("text") or ""),
        source=str(args.get("source") or DEFAULT_SOURCE),
        target=args.get("target"),
        task_id=kwargs.get("task_id") or "default",
    )


registry.register(
    name="translate_text",
    toolset="prism_translation",
    schema=TRANSLATE_TEXT_SCHEMA,
    handler=_handle_translate_text,
    description="Translate text on-device with Apple Translation (ru↔en).",
    emoji="🌐",
    max_result_size_chars=200_000,
)

__all__ = [
    "CHUNK_CHARS",
    "DEFAULT_SOURCE",
    "DEFAULT_TARGET",
    "HELPER_NAME",
    "MAX_TEXT_CHARS",
    "TranslateToolError",
    "run_translate_helper",
    "translate_helper_path",
    "translate_text_tool",
]
