"""Prism web monitor: page snapshots and change reports, strictly on demand.

There is no scheduler, thread or daemon in this module.  A snapshot is taken
only when the tool is called; the next call compares the page against the stored
snapshot and reports added, removed and changed text lines.

Each stored record is ``{url, final_url, title, hash, text, checked_at, status,
content_type, truncated}`` in one local JSON file
(``~/.hermes/web_monitor/snapshots.json``, override with
``PRISM_WEB_MONITOR_STORE``).  ``hash`` is SHA-256 of the normalized visible
text.  The store keeps at most ``PRISM_WEB_MONITOR_MAX_URLS`` entries (default
100, hard maximum 500); the least recently checked URL is evicted first.

Fetches are SSRF-checked before every redirect hop, capped at 2 MB and follow at
most five redirects.  Binary responses (images, PDF, archives) are refused
rather than stored as mojibake.  A local DNS or TLS failure retries once through
the server-side ``web_extract`` path (the same policy as ``web_check_status``)
and reports ``source="server_fetch"`` plus ``local_error {code, message}``.
Errors are
``{"ok": false, "error": <русский текст>, "code": <code>, "hint": ...}``; a
``dns_error`` also carries ``possible_causes`` with the local-filter and
VPN/proxy/antivirus explanations.
"""

from __future__ import annotations

import difflib
import hashlib
import json
import os
import re
import time
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Sequence
from urllib.parse import urljoin, urlsplit

import httpx

from hermes_constants import get_hermes_home
from tools.prism_web_common import (
    VPN_DNS_INTERCEPTION_CAUSE,
    WebToolError,
    dns_possible_causes,
    ensure_safe_url,
    normalize_url,
    server_fetch,
)
from tools.registry import registry

DEFAULT_TIMEOUT = 20.0
MAX_TIMEOUT = 60.0
DEFAULT_MAX_URLS = 100
MAX_MAX_URLS = 500
MAX_BYTES = 2 * 1024 * 1024
MAX_STORED_CHARS = 200_000
MAX_LINES = 4_000
MAX_SAMPLES = 10
MAX_REDIRECTS = 5
STORE_VERSION = 1
REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})
#: Local transport failures that the server-side path may recover from.  The
#: same policy as ``web_check_status``: a filtering resolver or a local trust
#: store must not hide a public page.
MONITOR_FALLBACK_CODES = frozenset({"dns_error", "tls_error"})
SERVER_FALLBACK_TIMEOUT = 45.0
_TEXT_CONTENT_TYPES = (
    "text/",
    "application/xhtml+xml",
    "application/xml",
    "application/json",
    "application/rss+xml",
    "application/atom+xml",
)
_BINARY_CONTENT_TYPES = (
    "image/",
    "audio/",
    "video/",
    "application/pdf",
    "application/zip",
    "application/gzip",
    "application/octet-stream",
    "application/msword",
    "application/vnd.",
)
_HTML_SKIP_TAGS = frozenset({"script", "style", "noscript", "template", "svg", "head"})
_HTML_BLOCK_TAGS = frozenset({
    "address", "article", "aside", "blockquote", "br", "dd", "div", "dl", "dt",
    "fieldset", "figcaption", "figure", "footer", "form", "h1", "h2", "h3", "h4",
    "h5", "h6", "header", "hr", "li", "main", "nav", "ol", "p", "pre", "section",
    "table", "tbody", "td", "tfoot", "th", "thead", "tr", "ul",
})

MESSAGES: dict[str, str] = {
    "action_invalid": "Неизвестное действие «{action}». Доступны: check, list, forget.",
    "url_required": "Укажите URL страницы для наблюдения.",
    "url_invalid": "Некорректный URL.",
    "url_scheme": "Поддерживаются только адреса http:// и https://.",
    "url_credentials": "URL содержит логин или пароль; такие адреса не сохраняются.",
    "url_private": "Запрос к локальному или внутреннему адресу запрещён: {host}.",
    "url_metadata": "Запрос к адресу метаданных облака запрещён.",
    "url_blocked": "URL не прошёл проверку безопасности: {reason}.",
    "dns_error": (
        "Не удалось разрешить имя хоста: {host}. Возможная причина: "
        + VPN_DNS_INTERCEPTION_CAUSE
        + "."
    ),
    "tls_error": "Не удалось установить защищённое соединение с {host}: {detail}.",
    "timeout_invalid": "Параметр timeout должен быть числом от 1 до {maximum} секунд.",
    "timeout": "Страница не ответила за {seconds} с.",
    "fetch_failed": "Не удалось загрузить страницу: {detail}.",
    "http_error": "Сервер вернул статус {status} для {url}.",
    "redirect_loop": "Слишком много перенаправлений (больше {limit}).",
    "unsupported_content": (
        "Ответ имеет тип «{content_type}»: это не текстовая страница, снимок не сохранён."
    ),
    "empty_page": "На странице не найдено видимого текста; снимок не сохранён.",
    "store_corrupted": (
        "Файл снимков повреждён: {path}. Исправьте или удалите его, затем повторите вызов."
    ),
    "store_unwritable": "Не удалось сохранить снимок в {path}: {detail}.",
    "forget_not_found": "Снимок для {url} не найден.",
    "internal_error": "Внутренняя ошибка монитора страниц; операция не выполнена.",
}

HINTS: dict[str, str] = {
    "url_private": (
        "Монитор работает только с публичными http(s)-адресами. Локальные, "
        "loopback и metadata-адреса заблокированы намеренно."
    ),
    "timeout": "Увеличьте timeout (до 60 с) или проверьте доступность сайта.",
    "tls_error": (
        "Локальное окружение не приняло сертификат сайта; страница запрошена "
        "через серверный путь. Если ошибка повторяется, проверьте системное время "
        "и хранилище корневых сертификатов."
    ),
    "fetch_failed": "Проверьте URL и сеть; сайт мог временно закрыть соединение.",
    "http_error": (
        "Страница ответила ошибкой; снимок не перезаписан, чтобы не потерять "
        "предыдущее состояние. Повторите позже."
    ),
    "unsupported_content": "Монитор сохраняет только текстовые страницы (HTML, текст, JSON, XML).",
    "store_corrupted": (
        "Файл снимков — обычный JSON. Удалите его (или восстановите из резервной "
        "копии), и следующий вызов создаст новый baseline."
    ),
}


def monitor_error_text(code: str, **params: Any) -> str:
    template = MESSAGES.get(code, MESSAGES["internal_error"])
    try:
        return template.format(**params)
    except (KeyError, IndexError, ValueError):
        return template


class MonitorError(Exception):
    """Web-monitor failure with a stable code, Russian text and optional hint."""

    def __init__(self, code: str, *, hint: str | None = None, **params: Any) -> None:
        self.code = code
        self.params = params
        self.hint = hint
        super().__init__(monitor_error_text(code, **params))


def error_result(code: str, *, hint: str | None = None, **fields: Any) -> str:
    payload: dict[str, Any] = {
        "ok": False,
        "error": monitor_error_text(code, **fields),
        "code": code,
    }
    advice = hint or HINTS.get(code)
    if advice:
        payload["hint"] = advice
    for key, value in fields.items():
        payload.setdefault(key, value)
    if code == "dns_error":
        payload.setdefault("possible_causes", dns_possible_causes())
    return json.dumps(payload, ensure_ascii=False)


# ── storage ─────────────────────────────────────────────────────────────────


def store_path() -> Path:
    override = str(os.environ.get("PRISM_WEB_MONITOR_STORE", "")).strip()
    if override:
        return Path(override).expanduser()
    return get_hermes_home() / "web_monitor" / "snapshots.json"


def max_urls() -> int:
    raw = str(os.environ.get("PRISM_WEB_MONITOR_MAX_URLS", "")).strip()
    if not raw:
        return DEFAULT_MAX_URLS
    try:
        number = int(raw)
    except ValueError:
        return DEFAULT_MAX_URLS
    return max(1, min(MAX_MAX_URLS, number))


def load_store(path: Path | None = None) -> dict[str, Any]:
    target = path or store_path()
    if not target.exists():
        return {"version": STORE_VERSION, "urls": {}}
    try:
        payload = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise MonitorError("store_corrupted", path=str(target)) from exc
    if not isinstance(payload, dict) or not isinstance(payload.get("urls"), dict):
        raise MonitorError("store_corrupted", path=str(target))
    urls = payload["urls"]
    if any(not isinstance(record, dict) for record in urls.values()):
        raise MonitorError("store_corrupted", path=str(target))
    payload.setdefault("version", STORE_VERSION)
    return payload


def save_store(store: dict[str, Any], path: Path | None = None) -> None:
    target = path or store_path()
    store["updated_at"] = _now()
    try:
        from utils import atomic_write_text

        atomic_write_text(
            target,
            json.dumps(store, ensure_ascii=False, indent=2),
            create_mode=0o600,
            fsync_dir=True,
        )
    except OSError as exc:
        raise MonitorError(
            "store_unwritable", path=str(target), detail=str(exc)
        ) from exc


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


# ── page extraction ─────────────────────────────────────────────────────────


class _HTMLTextExtractor(HTMLParser):
    """Visible text, one block per line, with the document title."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.title = ""
        self._skip_depth = 0
        self._in_title = False
        self._h1_parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        lowered = tag.casefold()
        if lowered in _HTML_SKIP_TAGS:
            self._skip_depth += 1
            return
        if lowered == "title":
            self._in_title = True
            return
        if lowered == "h1":
            self._in_h1 = True
        if lowered in _HTML_BLOCK_TAGS:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        lowered = tag.casefold()
        if lowered in _HTML_SKIP_TAGS:
            self._skip_depth = max(0, self._skip_depth - 1)
            return
        if lowered == "title":
            self._in_title = False
            return
        if lowered == "h1":
            self._in_h1 = False
        if lowered in _HTML_BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title += data
        if getattr(self, "_in_h1", False):
            self._h1_parts.append(data)
        if not self._skip_depth:
            self.parts.append(data)


def normalize_lines(text: str) -> list[str]:
    """Collapse whitespace, drop empty lines and adjacent duplicates."""
    lines: list[str] = []
    for raw in str(text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = re.sub(r"[ \t\u00a0]+", " ", raw).strip()
        if not line:
            continue
        if lines and lines[-1] == line:
            continue
        lines.append(line)
    return lines


def html_to_text(html: str) -> tuple[str, str]:
    parser = _HTMLTextExtractor()
    try:
        parser.feed(str(html or ""))
        parser.close()
    except Exception:
        pass
    title = " ".join(normalize_lines(parser.title))
    if not title and getattr(parser, "_h1_parts", None):
        # Same rule as web_extract/web_crawl: a page without <title> is named by
        # its first heading instead of returning an empty string.
        title = " ".join(normalize_lines(" ".join(parser._h1_parts)))
    body = "\n".join(normalize_lines("".join(parser.parts)))
    return title, body


def extract_page(body: str, content_type: str) -> tuple[str, list[str], bool]:
    """Return ``(title, lines, lines_truncated)`` for HTML, plain text, JSON or XML."""
    lowered = (content_type or "").casefold()
    looks_html = "html" in lowered or "xml" in lowered
    if not looks_html:
        head = body.lstrip()[:200].casefold()
        looks_html = head.startswith("<!doctype html") or head.startswith("<html")
    if looks_html:
        title, text = html_to_text(body)
    else:
        title, text = "", body
    title = title.strip()[:500]
    lines = normalize_lines(text)
    return title, lines[:MAX_LINES], len(lines) > MAX_LINES


def text_hash(lines: Sequence[str]) -> str:
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()


def compare_lines(old_lines: Sequence[str], new_lines: Sequence[str]) -> dict[str, list[Any]]:
    """Return ``{"added": [...], "removed": [...], "changed": [{before, after}]}``.

    ``replace`` blocks are paired line by line; unpaired leftovers become removed
    or added lines, so every changed line is accounted for exactly once.
    """
    added: list[str] = []
    removed: list[str] = []
    changed: list[dict[str, str]] = []
    matcher = difflib.SequenceMatcher(None, list(old_lines), list(new_lines), autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "insert":
            added.extend(new_lines[j1:j2])
        elif tag == "delete":
            removed.extend(old_lines[i1:i2])
        elif tag == "replace":
            old_block = list(old_lines[i1:i2])
            new_block = list(new_lines[j1:j2])
            paired = min(len(old_block), len(new_block))
            for index in range(paired):
                changed.append({"before": old_block[index], "after": new_block[index]})
            removed.extend(old_block[paired:])
            added.extend(new_block[paired:])
    return {
        "added": added[:MAX_SAMPLES],
        "removed": removed[:MAX_SAMPLES],
        "changed": changed[:MAX_SAMPLES],
        "_counts": {
            "added": len(added),
            "removed": len(removed),
            "changed": len(changed),
        },
    }


# ── fetching ────────────────────────────────────────────────────────────────


def _client(timeout: float) -> Any:
    """One short-lived httpx client; tests monkeypatch this module's ``httpx``."""
    return httpx.Client(
        timeout=timeout,
        follow_redirects=False,
        headers={
            "User-Agent": "PrismAgent web_monitor (+https://prism.app)",
            "Accept": "text/html,application/xhtml+xml,text/plain;q=0.9,*/*;q=0.5",
        },
    )


def _is_text_content_type(content_type: str) -> bool:
    lowered = (content_type or "").casefold().split(";")[0].strip()
    if not lowered:
        return True
    if any(lowered.startswith(item) for item in _BINARY_CONTENT_TYPES):
        return False
    return any(lowered.startswith(item) for item in _TEXT_CONTENT_TYPES)


def _matching_exception(exc: BaseException, name: str) -> bool:
    candidate = getattr(httpx, name, None)
    return isinstance(candidate, type) and isinstance(exc, candidate)


_TLS_MARKERS = ("ssl", "tls", "certificate", "handshake")


def _looks_like_tls_failure(exc: BaseException) -> bool:
    """True for certificate/handshake failures hidden inside a generic ConnectError.

    httpx wraps OpenSSL errors in ``ConnectError`` (all subclasses of
    ``RequestError``), so the class alone cannot tell a TLS refusal from a
    refused TCP connection.  Walk the cause chain and inspect both names and
    messages; a TLS failure is the one a server-side fetch can recover from.
    """
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        name = type(current).__name__.casefold()
        if "ssl" in name or "certificate" in name:
            return True
        text = str(current).casefold()
        if any(marker in text for marker in _TLS_MARKERS):
            return True
        current = current.__cause__ or current.__context__
    return False


def _host_of(url: str) -> str:
    try:
        return urlsplit(url).hostname or ""
    except ValueError:
        return ""


def _map_web_error(exc: WebToolError) -> MonitorError:
    """Reuse the shared web-tool code/message (URL policy is identical)."""
    code = exc.code
    params = dict(exc.params)
    if code in {"url_invalid", "url_scheme", "url_required", "url_credentials"}:
        return MonitorError(code)
    return MonitorError(code, **params)


def fetch_page(url: str, *, timeout: float) -> dict[str, Any]:
    """Fetch one public page, re-validating every redirect hop."""
    try:
        target = normalize_url(url)
    except WebToolError as exc:
        raise _map_web_error(exc) from exc

    current = target
    redirects: list[str] = []
    for _hop in range(MAX_REDIRECTS + 1):
        try:
            ensure_safe_url(current)
        except WebToolError as exc:
            raise _map_web_error(exc) from exc
        try:
            with _client(timeout) as client:
                response = client.get(current)
        except Exception as exc:  # noqa: BLE001 - classified below
            if _matching_exception(exc, "TimeoutException"):
                raise MonitorError("timeout", seconds=f"{timeout:g}") from exc
            if _matching_exception(exc, "InvalidURL"):
                raise MonitorError("url_invalid") from exc
            if _looks_like_tls_failure(exc):
                raise MonitorError(
                    "tls_error", host=_host_of(current), detail=exc.__class__.__name__
                ) from exc
            if _matching_exception(exc, "RequestError"):
                raise MonitorError(
                    "fetch_failed", detail=exc.__class__.__name__
                ) from exc
            raise MonitorError("fetch_failed", detail=exc.__class__.__name__) from exc

        status = int(getattr(response, "status_code", 0) or 0)
        headers = getattr(response, "headers", {}) or {}
        location = headers.get("location") if hasattr(headers, "get") else None
        if status in REDIRECT_STATUSES and location:
            try:
                following = normalize_url(urljoin(current, str(location)))
            except WebToolError as exc:
                raise _map_web_error(exc) from exc
            redirects.append(following)
            current = following
            continue

        if status >= 400:
            raise MonitorError("http_error", status=status, url=current)

        content_type = str(headers.get("content-type", "") if hasattr(headers, "get") else "")
        if not _is_text_content_type(content_type):
            raise MonitorError("unsupported_content", content_type=content_type or "unknown")

        raw = getattr(response, "content", b"") or b""
        truncated = len(raw) > MAX_BYTES
        if truncated:
            raw = raw[:MAX_BYTES]
            text = bytes(raw).decode("utf-8", "replace")
        else:
            try:
                text = response.text
            except Exception:
                text = bytes(raw).decode("utf-8", "replace")
        if not isinstance(text, str):
            text = bytes(raw).decode("utf-8", "replace")
        final_url = str(getattr(response, "url", current) or current)
        return {
            "url": target,
            "final_url": final_url,
            "status": status,
            "content_type": content_type,
            "body": text,
            "truncated": truncated,
            "redirects": redirects,
        }
    raise MonitorError("redirect_loop", limit=MAX_REDIRECTS)


def fetch_page_with_fallback(url: str, *, timeout: float) -> dict[str, Any]:
    """Fetch one page; retry locally blocked DNS/TLS through the server path.

    ``web_check_status`` has used this policy since 0.1.6.x: a filtering
    resolver or a local trust store must not hide a public page.  The local
    failure is preserved as ``local_error {code, message}`` next to
    ``source="server_fetch"`` so the caller can tell a real page from a page
    that only the server could reach.
    """
    try:
        return fetch_page(url, timeout=timeout)
    except MonitorError as exc:
        if exc.code not in MONITOR_FALLBACK_CODES:
            raise
        local_error = {"code": exc.code, "message": str(exc)}
        remote = server_fetch(
            url,
            timeout=min(MAX_TIMEOUT, max(float(timeout), SERVER_FALLBACK_TIMEOUT)),
            max_bytes=MAX_BYTES,
            format="html",
            local_error=local_error,
        )
        if remote is None:
            raise
        try:
            target = normalize_url(url)
        except WebToolError as web_exc:
            raise _map_web_error(web_exc) from web_exc
        return {
            "url": target,
            "final_url": remote.final_url,
            "status": remote.status,
            "content_type": remote.content_type,
            "body": remote.text(),
            "truncated": remote.truncated,
            "redirects": list(remote.redirects),
            "source": "server_fetch",
            "local_error": local_error,
            "server_title": remote.title,
        }


def coerce_timeout(value: Any) -> float:
    if value is None or value == "":
        return DEFAULT_TIMEOUT
    if isinstance(value, bool):
        raise MonitorError("timeout_invalid", maximum=int(MAX_TIMEOUT))
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise MonitorError("timeout_invalid", maximum=int(MAX_TIMEOUT)) from exc
    if not 1 <= number <= MAX_TIMEOUT:
        raise MonitorError("timeout_invalid", maximum=int(MAX_TIMEOUT))
    return number


# ── actions ─────────────────────────────────────────────────────────────────


def _require_url(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        raise MonitorError("url_required")
    return text


def _record_text(lines: Sequence[str]) -> str:
    return "\n".join(lines)[:MAX_STORED_CHARS]


def _evict(store: dict[str, Any], limit: int) -> list[str]:
    urls: dict[str, Any] = store["urls"]
    evicted: list[str] = []
    if len(urls) <= limit:
        return evicted
    ordered = sorted(urls.items(), key=lambda item: str(item[1].get("checked_at", "")))
    for key, _value in ordered:
        if len(urls) <= limit:
            break
        urls.pop(key, None)
        evicted.append(key)
    return evicted


def action_check(args: dict[str, Any]) -> str:
    url = _require_url(args.get("url"))
    timeout = coerce_timeout(args.get("timeout"))
    store = load_store()
    fetched = fetch_page_with_fallback(url, timeout=timeout)
    title, lines, lines_truncated = extract_page(fetched["body"], fetched["content_type"])
    if not title and fetched.get("server_title"):
        # The server path may return markdown/plain text: keep the provider's
        # title instead of storing an empty one.
        title = str(fetched["server_title"]).strip()[:500]
    if not lines:
        raise MonitorError("empty_page")
    joined = "\n".join(lines)
    text = _record_text(lines)
    text_truncated = len(joined) > MAX_STORED_CHARS
    stored_lines = text.split("\n") if text else []
    digest = text_hash(stored_lines)
    checked_at = _now()

    previous = store["urls"].get(fetched["url"])
    previous_text = str((previous or {}).get("text") or "")
    previous_lines = previous_text.split("\n") if previous_text else []

    payload: dict[str, Any] = {
        "ok": True,
        "action": "check",
        "url": fetched["url"],
        "final_url": fetched["final_url"],
        "status": fetched["status"],
        "source": fetched.get("source", "local"),
        "title": title,
        "hash": digest,
        "checked_at": checked_at,
        "truncated": fetched["truncated"],
        "lines_truncated": lines_truncated,
        "text_truncated": text_truncated,
    }
    if fetched.get("local_error"):
        payload["local_error"] = fetched["local_error"]
    if previous is None:
        payload["baseline"] = True
        payload["changed"] = False
        payload["title_changed"] = False
        payload["previous_checked_at"] = None
        payload["changes"] = {"added": [], "removed": [], "changed": []}
        payload["added"] = []
        payload["removed"] = []
        payload["changed_lines"] = []
        payload["counts"] = {"added": 0, "removed": 0, "changed": 0}
    else:
        difference = compare_lines(previous_lines, stored_lines)
        counts = difference.pop("_counts")
        hash_changed = digest != str(previous.get("hash") or "")
        title_changed = title != str(previous.get("title") or "")
        payload.update(
            {
                "baseline": False,
                "changed": bool(hash_changed or title_changed),
                "hash_changed": hash_changed,
                "title_changed": title_changed,
                "previous_hash": str(previous.get("hash") or ""),
                "previous_checked_at": previous.get("checked_at"),
                "changes": difference,
                "added": difference["added"],
                "removed": difference["removed"],
                "changed_lines": difference["changed"],
                "counts": counts,
            }
        )
        if title_changed and not any(counts.values()):
            payload["note"] = "Изменился только заголовок страницы."

    store["urls"][fetched["url"]] = {
        "url": fetched["url"],
        "final_url": fetched["final_url"],
        "title": title,
        "hash": digest,
        "text": text,
        "checked_at": checked_at,
        "status": fetched["status"],
        "content_type": fetched["content_type"],
        "truncated": fetched["truncated"],
        "lines_truncated": lines_truncated,
        "text_truncated": text_truncated,
    }
    limit = max_urls()
    evicted = _evict(store, limit)
    save_store(store)
    payload.update(
        {
            "stored_urls": len(store["urls"]),
            "max_urls": limit,
            "evicted": evicted,
            "redirects": fetched["redirects"],
        }
    )
    return json.dumps(payload, ensure_ascii=False)


def action_list(args: dict[str, Any]) -> str:
    store = load_store()
    records = sorted(
        store["urls"].values(),
        key=lambda item: str(item.get("checked_at", "")),
        reverse=True,
    )
    items = [
        {
            "url": item.get("url", ""),
            "title": item.get("title", ""),
            "hash": item.get("hash", ""),
            "checked_at": item.get("checked_at", ""),
            "status": item.get("status"),
            "lines": len(
                [line for line in str(item.get("text") or "").split("\n") if line]
            ),
            "truncated": bool(item.get("truncated")),
            "lines_truncated": bool(item.get("lines_truncated")),
            "text_truncated": bool(item.get("text_truncated")),
        }
        for item in records
    ]
    return json.dumps(
        {
            "ok": True,
            "action": "list",
            "count": len(items),
            "max_urls": max_urls(),
            "urls": items,
        },
        ensure_ascii=False,
    )


def action_forget(args: dict[str, Any]) -> str:
    raw = _require_url(args.get("url"))
    try:
        target = normalize_url(raw)
    except WebToolError as exc:
        raise _map_web_error(exc) from exc
    store = load_store()
    removed = store["urls"].pop(target, None)
    if removed is None:
        raise MonitorError("forget_not_found", url=target)
    save_store(store)
    return json.dumps(
        {
            "ok": True,
            "action": "forget",
            "url": target,
            "removed": True,
            "stored_urls": len(store["urls"]),
            "max_urls": max_urls(),
        },
        ensure_ascii=False,
    )


ACTIONS = {"check": action_check, "list": action_list, "forget": action_forget}


def web_monitor_tool(action: Any = "check", **kwargs: Any) -> str:
    """Run one monitor action.  Never raises: failures are coded JSON results."""
    try:
        name = str(action or "check").strip().lower()
        handler = ACTIONS.get(name)
        if handler is None:
            raise MonitorError("action_invalid", action=str(action))
        return handler(kwargs)
    except MonitorError as exc:
        return error_result(exc.code, hint=exc.hint, **exc.params)
    except Exception as exc:  # noqa: BLE001
        return error_result("internal_error", detail=exc.__class__.__name__)


def _handle_web_monitor(args: dict[str, Any], **_: Any) -> str:
    return web_monitor_tool(
        action=args.get("action", "check"),
        url=args.get("url"),
        timeout=args.get("timeout"),
    )


_SCHEMA = {
    "name": "web_monitor",
    "description": (
        "Monitor a website page for changes, watch a site page over time and save "
        "a snapshot of a public web page (site URL, title and SHA-256 of its "
        "normalized visible text) to a local JSON store; on the next call compare "
        "the page with that snapshot. The result reports added, removed and "
        "changed text lines under changes (mirrored as added, removed and "
        "changed_lines), with full counts and up to ten "
        "samples per category; changed is true when the text hash or the title "
        "differs. There is no background daemon, scheduler or thread: the page is "
        "fetched only when check is called. Actions: check (fetch and compare), "
        "list (stored URLs) and forget (drop one URL). At most "
        "PRISM_WEB_MONITOR_MAX_URLS entries are kept (default 100, maximum 500); "
        "the least recently checked URL is evicted first. Every redirect hop is "
        "SSRF-checked, at most five redirects are followed and the body is capped "
        "at 2 MB. A local DNS or TLS failure is retried once through the "
        "server-side fetch path and reported as source=\"server_fetch\" with "
        "local_error {code, message}. Binary responses are refused; HTTP errors "
        "do not overwrite the previous snapshot. A corrupt store returns "
        "store_corrupted instead of silently discarding history."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["check", "list", "forget"],
                "default": "check",
                "description": "check: fetch and compare; list: stored URLs; forget: drop one URL.",
            },
            "url": {
                "type": "string",
                "description": "Public http(s) page URL (required for check and forget).",
            },
            "timeout": {
                "type": "number",
                "minimum": 1,
                "maximum": MAX_TIMEOUT,
                "default": DEFAULT_TIMEOUT,
                "description": "Fetch timeout in seconds (1-60).",
            },
        },
        "required": ["action"],
        "additionalProperties": False,
    },
}


registry.register(
    name="web_monitor",
    toolset="prism_web_monitor",
    schema=_SCHEMA,
    handler=_handle_web_monitor,
    description="Snapshot a web page and report added/removed/changed text on the next call.",
    emoji="👁️",
)


__all__ = [
    "ACTIONS",
    "MAX_BYTES",
    "MAX_MAX_URLS",
    "MAX_TIMEOUT",
    "MONITOR_FALLBACK_CODES",
    "MonitorError",
    "action_check",
    "action_forget",
    "action_list",
    "coerce_timeout",
    "compare_lines",
    "extract_page",
    "fetch_page",
    "fetch_page_with_fallback",
    "html_to_text",
    "load_store",
    "max_urls",
    "normalize_lines",
    "save_store",
    "store_path",
    "text_hash",
    "web_monitor_tool",
    "_SCHEMA",
]
