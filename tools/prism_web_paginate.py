"""Prism keyless pagination walker: follow a list's "next page" link.

``web_paginate`` reads a paginated listing (search results, a catalogue, a
blog archive) page by page and returns a compact record per page instead of
one giant HTML blob.  It builds on the SSRF-safe transport of
:mod:`tools.prism_web_common` and the dependency-free HTML reader of
:mod:`tools.prism_web_tools`:

* the start URL and every next URL are normalized and SSRF-checked, redirects
  are re-checked at every hop, and only ``http(s)`` GET requests are made;
* a next link is found in this order: ``rel="next"`` (``<a>`` or ``<link>``),
  an anchor whose text is "next"/"следующая"/"далее" (and close variants), or
  the smallest numbered page link greater than the current page;
* the walk stops on ``max_pages``, the wall-clock ``timeout``, a missing next
  link, a cycle, an off-site jump, an HTTP error or an unsupported body, and
  reports which of these happened in ``stopped_reason``;
* a page whose local TLS/DNS/timeout fails retries once through the same
  server-side path as the other web tools and is marked
  ``source="server_fetch"`` with ``local_error {code, message}``.

Read-only: it never posts, logs in, submits a form or drives a browser.
"""

from __future__ import annotations

import json
import re
import time
from html.parser import HTMLParser
from typing import Any, Callable
from urllib.parse import parse_qsl, urljoin, urlsplit

from tools import prism_web_common as _common
from tools.prism_web_common import (
    WebToolError,
    content_type_family,
    display_url,
    error_from_exception,
    fetch,
    fetch_with_fallback,
    json_error,
    normalize_url,
    server_source_fields,
)
from tools.prism_web_tools import parse_html
from tools.registry import registry

DEFAULT_MAX_PAGES = 5
MAX_PAGES = 20
DEFAULT_TIMEOUT = 30.0
MAX_TIMEOUT = 120.0
DEFAULT_SNIPPET_CHARS = 400
MAX_SNIPPET_CHARS = 2000
MAX_PAGE_BYTES = 1024 * 1024
MAX_TITLE = 300
MAX_ISSUES = 5

#: Stop reasons reported to the model.  Kept as plain strings so the schema
#: can document them and tests can assert them without importing an enum.
STOP_REASONS = (
    "no_next_link", "max_pages", "time_limit", "http_error",
    "unsupported_content", "network_error", "cycle", "external_next", "invalid_next",
)

MESSAGES: dict[str, str] = {
    "max_pages_invalid": "Параметр max_pages должен быть целым числом от 1 до {maximum}",
    "timeout_invalid": "Параметр timeout должен быть числом от 1 до {maximum} секунд",
    "snippet_chars_invalid": "Параметр snippet_chars должен быть целым числом от 100 до {maximum}",
    "paginate_no_pages": "Не удалось прочитать ни одной страницы списка",
    "paginate_failed": "Обход страниц не удался: {detail}",
}

#: Anchor texts that name the next page.  Compared after :func:`_normal_text`
#: (casefold, collapsed whitespace), so "Next →" and "NEXT" both match.
_NEXT_TEXTS = frozenset({
    "next", "next page", "next ›", "next »", "next →", "next >",
    "›", "»", "→", "➜", ">",
    "следующая", "следующая страница", "следующую", "следующей",
    "далее", "дальше", "вперёд", "вперед", "следующая ›", "следующая »",
})

#: Leading words accepted with trailing decoration ("Следующая страница →").
_NEXT_WORDS = ("next", "следующая", "следующую", "далее", "дальше", "вперёд", "вперед")

#: Query parameters that carry a page number in common pagers.
_PAGE_PARAMS = frozenset({"page", "p", "pg", "paged", "pagenum", "page_num", "pageindex", "page_index"})

#: File types that are not a paginated HTML page.
_SKIP_SUFFIXES = (
    ".jpg", ".jpeg", ".png", ".gif", ".webp", ".avif", ".svg", ".ico", ".bmp",
    ".pdf", ".zip", ".rar", ".7z", ".gz", ".tar", ".bz2", ".xz",
    ".mp3", ".wav", ".flac", ".ogg", ".m4a", ".mp4", ".mov", ".avi", ".mkv",
    ".webm", ".wmv", ".css", ".js", ".mjs", ".json", ".xml", ".rss", ".atom",
    ".woff", ".woff2", ".ttf", ".otf", ".eot", ".exe", ".dmg", ".pkg", ".apk",
    ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".epub",
)


class PaginateToolError(Exception):
    """Pagination failure with a stable machine code and a Russian message."""

    def __init__(self, code: str, **params: Any) -> None:
        self.code = code
        self.params = params
        super().__init__(paginate_error_text(code, **params))


def paginate_error_text(code: str, **params: Any) -> str:
    template = MESSAGES.get(code)
    if template is None:
        return "Не удалось выполнить обход страниц"
    try:
        return template.format(**params)
    except (KeyError, IndexError, ValueError):
        return template


def error_result(code: str, **fields: Any) -> str:
    payload: dict[str, Any] = {
        "ok": False,
        "error": paginate_error_text(code, **fields),
        "code": code,
    }
    for key, value in fields.items():
        payload.setdefault(key, value)
    return json.dumps(payload, ensure_ascii=False)


def _integer(value: Any, *, default: int, minimum: int, maximum: int, code: str) -> int:
    if value is None or (isinstance(value, str) and not value.strip()):
        return default
    if isinstance(value, bool):
        raise PaginateToolError(code, maximum=maximum)
    try:
        number = int(value)
    except (TypeError, ValueError) as exc:
        raise PaginateToolError(code, maximum=maximum) from exc
    if not minimum <= number <= maximum:
        raise PaginateToolError(code, maximum=maximum)
    return number


def _seconds(value: Any, *, default: float, minimum: float, maximum: float, code: str) -> float:
    if value is None or (isinstance(value, str) and not value.strip()):
        return default
    if isinstance(value, bool):
        raise PaginateToolError(code, maximum=maximum)
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise PaginateToolError(code, maximum=maximum) from exc
    if not minimum <= number <= maximum:
        raise PaginateToolError(code, maximum=maximum)
    return number


# ── URL bookkeeping ─────────────────────────────────────────────────────────


def site_host(url: str) -> str:
    """Host identity for same-site checks: lowercase, ``www.`` stripped."""
    try:
        host = (urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""
    return host[4:] if host.startswith("www.") else host


def url_key(url: str) -> str:
    """Stable de-duplication key: no fragment, no trailing slash, lower host."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return url
    path = parts.path or "/"
    if len(path) > 1 and path.endswith("/"):
        path = path.rstrip("/") or "/"
    return f"{parts.scheme.lower()}://{parts.netloc.lower()}{path}" + (
        f"?{parts.query}" if parts.query else ""
    )


def page_number(url: str) -> int | None:
    """Current page number from a query parameter or ``/page/2`` style path."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    for key, value in parse_qsl(parts.query, keep_blank_values=True):
        if key.lower() in _PAGE_PARAMS and value.isdigit():
            return int(value)
    match = re.search(r"/(?:page|pages|p)/(\d{1,4})(?:/|$)", parts.path, re.IGNORECASE)
    return int(match.group(1)) if match else None


def _paginatable(url: str) -> bool:
    """http(s), a real host, no credentials, and not an obvious binary path."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    if parts.scheme.lower() not in {"http", "https"} or not parts.hostname:
        return False
    if parts.username or parts.password:
        return False
    return not (parts.path or "").lower().endswith(_SKIP_SUFFIXES)


def _normal_text(value: str) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip().casefold()


def _is_next_text(text: str) -> bool:
    """True for "next"/"следующая"/"далее" and near variants like "Next →"."""
    cleaned = _normal_text(text)
    if not cleaned:
        return False
    if cleaned in _NEXT_TEXTS:
        return True
    return any(cleaned == word or cleaned.startswith(word + " ") for word in _NEXT_WORDS)


# ── next-link extraction ────────────────────────────────────────────────────

_SKIP_TAGS = frozenset({"script", "style", "noscript", "template"})


class _LinkParser(HTMLParser):
    """Collect every ``<a>``/``<link>`` with its href, rel tokens and text.

    ``html.parser`` is part of the standard library and already used by
    ``web_parse``; a dedicated pass is needed because ``rel="next"`` is the most
    reliable pagination signal and the generic reader does not expose it.
    """

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.links: list[dict[str, str]] = []
        self._current: dict[str, str] | None = None
        self._parts: list[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if tag in _SKIP_TAGS:
            self._skip_depth += 1
            return
        if self._skip_depth:
            return
        if tag not in {"a", "link"}:
            return
        attributes = {name.lower(): (value or "") for name, value in attrs}
        href = attributes.get("href", "").strip()
        if not href:
            return
        rel = " ".join(attributes.get("rel", "").lower().split())
        if tag == "link":
            self.links.append({"href": href, "rel": rel, "text": ""})
            return
        # An <a> may nest <span>/<b>; text is collected until its closing tag.
        self._current = {"href": href, "rel": rel}
        self._parts = []

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in _SKIP_TAGS and self._skip_depth:
            self._skip_depth -= 1
            return
        if self._skip_depth:
            return
        if tag == "a" and self._current is not None:
            self._current["text"] = _normal_text(" ".join(self._parts))
            self.links.append(self._current)
            self._current = None
            self._parts = []

    def handle_data(self, data: str) -> None:
        if self._current is not None and not self._skip_depth:
            self._parts.append(data)


def find_next_link(html: str, base_url: str, current_page: int = 1) -> str | None:
    """Return the absolute URL of the next page, or ``None``.

    Priority: ``rel="next"``, then a next-word anchor, then the smallest
    numbered page link greater than *current_page*.  Only same-origin-looking
    http(s) links are considered; the caller re-checks the host and SSRF rules.
    """
    parser = _LinkParser()
    try:
        parser.feed(html or "")
        parser.close()
    except Exception:  # HTMLParser is tolerant; this is a last-resort guard
        return None

    candidates: list[tuple[dict[str, str], str]] = []
    seen: set[str] = set()
    base_host = site_host(base_url)
    for link in parser.links:
        href = link["href"].strip()
        if not href or href.startswith(("#", "javascript:", "mailto:", "tel:", "data:")):
            continue
        absolute = urljoin(base_url, href)
        if not _paginatable(absolute) or absolute in seen:
            continue
        if base_host and site_host(absolute) != base_host:
            continue
        seen.add(absolute)
        candidates.append((link, absolute))

    for link, absolute in candidates:
        if "next" in link["rel"].split():
            return absolute
    for link, absolute in candidates:
        if _is_next_text(link["text"]):
            return absolute
    numbered = [
        (int(link["text"]), absolute)
        for link, absolute in candidates
        if link["text"].isdigit() and current_page < int(link["text"]) <= 9999
    ]
    if numbered:
        numbered.sort(key=lambda item: item[0])
        return numbered[0][1]
    return None


# ── pagination walk ─────────────────────────────────────────────────────────


def _title_of(parsed: dict[str, Any]) -> str:
    title = str(parsed.get("title") or "").strip()
    if not title:
        headings = parsed.get("headings") or []
        title = str(headings[0]).strip() if headings else ""
    return title[:MAX_TITLE]


def _snippet_of(parsed: dict[str, Any], limit: int) -> str:
    text = " ".join(str(parsed.get("text") or "").split())
    if not text:
        text = " ".join(str(parsed.get("description") or "").split())
    return text[:limit]


def web_paginate_tool(
    url: str,
    max_pages: Any = DEFAULT_MAX_PAGES,
    timeout: Any = DEFAULT_TIMEOUT,
    snippet_chars: Any = DEFAULT_SNIPPET_CHARS,
    _clock: Callable[[], float] | None = None,
) -> str:
    """Walk a paginated list from *url* and return one record per page.

    GET only.  ``_clock`` is a test seam (monotonic seconds); production calls
    leave it ``None``.
    """
    now = _clock or time.monotonic
    started = now()
    try:
        start = normalize_url(str(url or ""))
        pages_limit = _integer(
            max_pages, default=DEFAULT_MAX_PAGES, minimum=1, maximum=MAX_PAGES,
            code="max_pages_invalid",
        )
        budget = _seconds(
            timeout, default=DEFAULT_TIMEOUT, minimum=1.0, maximum=MAX_TIMEOUT,
            code="timeout_invalid",
        )
        snippet_limit = _integer(
            snippet_chars, default=DEFAULT_SNIPPET_CHARS, minimum=100,
            maximum=MAX_SNIPPET_CHARS, code="snippet_chars_invalid",
        )
        _common.ensure_safe_url(start)
    except WebToolError as exc:
        return json_error(exc.code, **exc.params)
    except PaginateToolError as exc:
        return error_result(exc.code, **exc.params)
    except Exception as exc:  # noqa: BLE001 — never leak a traceback to the model
        return error_result("paginate_failed", detail=f"{type(exc).__name__}: {exc}")

    host = site_host(start)
    deadline = started + budget
    current = start
    current_number = page_number(start) or 1
    visited = {url_key(start)}
    pages: list[dict[str, Any]] = []
    issues: list[dict[str, Any]] = []
    stopped_reason = "no_next_link"

    def note(url_text: str, code: str, **extra: Any) -> None:
        if len(issues) < MAX_ISSUES:
            issues.append({"url": display_url(url_text), "code": code, **extra})

    while True:
        remaining = deadline - now()
        if remaining <= 0:
            stopped_reason = "time_limit"
            break
        page_timeout = min(15.0, max(0.5, remaining))
        server_budget = min(60.0, max(remaining, 35.0))
        try:
            fetched = fetch_with_fallback(
                current,
                timeout=page_timeout,
                max_bytes=MAX_PAGE_BYTES,
                headers={"Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.5"},
                server_format="html",
                server_timeout=server_budget,
                transport=fetch,
            )
        except WebToolError as exc:
            if not pages:
                return json_error(exc.code, **exc.params)
            note(current, exc.code)
            stopped_reason = "network_error"
            break
        except Exception as exc:  # noqa: BLE001
            if not pages:
                return error_from_exception(exc)
            note(current, "network_error", detail=str(exc))
            stopped_reason = "network_error"
            break

        if fetched.status >= 400:
            if not pages:
                return json_error("http_status", status=fetched.status)
            note(current, "http_status", status=fetched.status)
            stopped_reason = "http_error"
            break
        if content_type_family(fetched.content_type) not in {"html", "text"}:
            if not pages:
                return json_error(
                    "content_type_unsupported", content_type=fetched.content_type or "неизвестен"
                )
            note(current, "content_type_unsupported", content_type=fetched.content_type)
            stopped_reason = "unsupported_content"
            break

        body = fetched.text()
        try:
            parsed = parse_html(
                body, base_url=fetched.final_url, max_chars=snippet_limit, include_links=False
            )
        except WebToolError as exc:
            if not pages:
                return json_error(exc.code, **exc.params)
            note(current, exc.code)
            stopped_reason = "unsupported_content"
            break

        record: dict[str, Any] = {
            "index": len(pages) + 1,
            "url": display_url(fetched.final_url or current),
            "title": _title_of(parsed),
            "text_snippet": _snippet_of(parsed, snippet_limit),
            "status": fetched.status,
            "source": fetched.transport,
        }
        record.update(server_source_fields(fetched))
        pages.append(record)

        following = find_next_link(body, fetched.final_url or current, current_number)
        if not following:
            stopped_reason = "no_next_link"
            break
        if len(pages) >= pages_limit:
            stopped_reason = "max_pages"
            break
        try:
            following = normalize_url(following)
        except WebToolError:
            note(following, "redirect_invalid")
            stopped_reason = "invalid_next"
            break
        if site_host(following) != host:
            note(following, "external_next")
            stopped_reason = "external_next"
            break
        key = url_key(following)
        if key in visited:
            note(following, "cycle")
            stopped_reason = "cycle"
            break
        visited.add(key)
        current = following
        current_number = page_number(following) or (current_number + 1)

    if not pages:
        return error_result("paginate_no_pages")

    server_pages = [page for page in pages if page["source"] == _common.SERVER_FETCH]
    payload: dict[str, Any] = {
        "ok": True,
        "start": display_url(start),
        "domain": host,
        "pages": pages,
        "count": len(pages),
        "stopped_reason": stopped_reason,
        "source": _common.SERVER_FETCH if server_pages else _common.LOCAL_FETCH,
        "elapsed_ms": int((now() - started) * 1000),
        "limits": {
            "max_pages": pages_limit,
            "timeout": budget,
            "snippet_chars": snippet_limit,
        },
    }
    if server_pages:
        payload["server_fetch_pages"] = len(server_pages)
        # The top-level source is server_fetch, so the top-level payload must
        # carry the same explanation as the pages that forced it.
        payload["local_error"] = dict(server_pages[0]["local_error"])
    if issues:
        payload["issues"] = issues
    return json.dumps(payload, ensure_ascii=False)


# ── registration ────────────────────────────────────────────────────────────

_SCHEMA = {
    "name": "web_paginate",
    "description": (
        "Walk a paginated list, catalogue (каталог) or search-results page and return one compact "
        "record per page (url, title, text_snippet) plus stopped_reason. Starting from a public "
        "http(s) URL it follows only the single next-page link (not a breadth-first crawl of the "
        "site): rel=\"next\", an anchor whose text is next / «следующая» / "
        "«далее» / «вперёд», or the smallest numbered page link (номер страницы) greater than the "
        "current page. The walk is GET-only and bounded by max_pages and a wall-clock timeout; "
        "stopped_reason is one of no_next_link, max_pages, time_limit, http_error, "
        "unsupported_content, network_error, cycle, external_next or invalid_next. Every URL and "
        "redirect is SSRF-checked, off-site next links are refused, and duplicates are never "
        "fetched twice. A page whose local TLS/DNS/timeout fails is retried once through the "
        "server-side fetch path and reported with source=\"server_fetch\" and local_error "
        "{code, message}. Read-only: no POST, no forms, no login, no browser."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "url": {
                "type": "string",
                "description": "Public http(s) URL of the first page of the list.",
            },
            "max_pages": {
                "type": "integer", "minimum": 1, "maximum": MAX_PAGES,
                "default": DEFAULT_MAX_PAGES,
                "description": "Stop after this many pages.",
            },
            "timeout": {
                "type": "number", "minimum": 1, "maximum": MAX_TIMEOUT,
                "default": DEFAULT_TIMEOUT,
                "description": "Total wall-clock budget in seconds.",
            },
            "snippet_chars": {
                "type": "integer", "minimum": 100, "maximum": MAX_SNIPPET_CHARS,
                "default": DEFAULT_SNIPPET_CHARS,
                "description": "Maximum characters of readable text kept per page.",
            },
        },
        "required": ["url"],
        "additionalProperties": False,
    },
}


def _handle_web_paginate(args: dict[str, Any], **_: Any) -> str:
    return web_paginate_tool(
        url=args.get("url", ""),
        max_pages=args.get("max_pages", DEFAULT_MAX_PAGES),
        timeout=args.get("timeout", DEFAULT_TIMEOUT),
        snippet_chars=args.get("snippet_chars", DEFAULT_SNIPPET_CHARS),
    )


registry.register(
    name="web_paginate",
    toolset="prism_web_tools",
    schema=_SCHEMA,
    handler=_handle_web_paginate,
    description="Walk a bounded set of paginated list pages and return URLs, titles and snippets.",
    emoji="📄",
)

__all__ = [
    "DEFAULT_MAX_PAGES", "MAX_PAGES", "STOP_REASONS", "PaginateToolError",
    "find_next_link", "page_number", "paginate_error_text", "site_host", "url_key",
    "web_paginate_tool", "_SCHEMA",
]
