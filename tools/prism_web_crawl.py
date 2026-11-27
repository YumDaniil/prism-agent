"""Prism keyless site crawler: breadth-first walk of one domain.

The crawler builds on the SSRF-safe transport of :mod:`tools.prism_web_common`
and the dependency-free HTML reader of :mod:`tools.prism_web_tools`:

* every URL (the start page, every redirect hop and every followed link) goes
  through ``ensure_safe_url`` / ``create_ssrf_safe_client``, so private,
  loopback and cloud-metadata addresses are refused;
* only links whose host equals the start host (``www.`` ignored) are queued;
* the walk is bounded by ``max_pages``, ``max_depth`` and a wall-clock
  ``timeout``; the budget is re-read before every page, each page timeout is
  clamped to the remaining time and no new page starts with less than two
  seconds left, so a slow transport cannot stretch the walk past its deadline;
  every response is capped at 1 MB;
* transport failures (local TLS/DNS/timeout, connection refused) retry once
  through the same server-side ``server_fetch`` path as ``web_parse``/
  ``web_feed``, so a page a filtering resolver hides from the local runtime is
  still read and marked ``source="server_fetch"``; the first host-level refusal
  is remembered for the rest of the walk, so pages 2..N do not repay the local
  resolver timeout, and the one DNS probe is bounded to three seconds.  The
  failure class in ``degradation.reason`` is the shared one used by every web
  tool: ``dns_error`` / ``tls_error`` / ``connection_refused`` / ``timeout``;
* the result is a list of ``{url, title, depth, status, source}`` plus
  counters and the reason the walk stopped.

Read-only: it never posts, logs in or follows a form.
"""

from __future__ import annotations

import json
import re
import threading
import time
from collections import Counter, deque
from typing import Any
from urllib.parse import urljoin, urlsplit

from tools import prism_web_common as _common
from tools.prism_web_common import (
    Fetched,
    WebToolError,
    content_type_family,
    display_url,
    error_from_exception,
    fetch,
    json_error,
    local_error_payload,
    normalize_url,
)
from tools.prism_web_tools import parse_html
from tools.registry import registry

DEFAULT_MAX_PAGES = 10
MAX_PAGES = 50
DEFAULT_MAX_DEPTH = 2
MAX_DEPTH = 5
DEFAULT_TIMEOUT = 30.0
MAX_TIMEOUT = 180.0
DEFAULT_DELAY = 0.2
MAX_DELAY = 5.0
MAX_PAGE_BYTES = 1024 * 1024
MAX_TITLE = 300
MAX_ISSUES = 10

#: A local page attempt never gets more than this, even when the whole crawl
#: budget is larger; one slow host must not starve the rest of the site.
PAGE_TIMEOUT_CAP = 10.0
#: Do not open a new page with less than this much crawl budget left.
MIN_NEXT_PAGE_BUDGET = 2.0
#: Upper bound for the server-side retry of one page.
MAX_SERVER_TIMEOUT = 60.0
#: The DNS/SSRF probe is an optimisation; bound its share of the budget.
PROBE_TIMEOUT_CAP = 3.0

_PAGE_HEADERS = {"Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.5"}

#: Local failures that mean "this host cannot be read locally" for the rest of
#: the walk.  ``tls_error``/``peer_closed`` are included for transports that
#: classify a trust-store or peer failure separately; the shared fetch reports
#: both as ``network_error`` and the host cache classifies the detail.
_LOCAL_REFUSAL_CODES = _common.FALLBACK_ERROR_CODES | {"tls_error", "peer_closed"}

#: ``[text](url "title")`` and ``<https://…>`` links in the markdown body the
#: server extract path returns for most providers.
_MD_LINK_RE = re.compile(
    r"\[[^\]\n]*\]\(\s*<?([^)\s>]+)>?(?:\s+(?:\"[^\"]*\"|'[^']*'))?\s*\)"
)
_MD_AUTO_RE = re.compile(r"<(https?://[^>\s]+)>")

#: File types a text crawler cannot read; they are counted as skipped.
_SKIP_SUFFIXES = (
    ".jpg", ".jpeg", ".png", ".gif", ".webp", ".avif", ".svg", ".ico", ".bmp",
    ".pdf", ".zip", ".rar", ".7z", ".gz", ".tar", ".bz2", ".xz",
    ".mp3", ".wav", ".flac", ".ogg", ".m4a", ".mp4", ".mov", ".avi", ".mkv",
    ".webm", ".wmv", ".css", ".js", ".mjs", ".json", ".xml", ".rss", ".atom",
    ".woff", ".woff2", ".ttf", ".otf", ".eot", ".exe", ".dmg", ".pkg", ".apk",
    ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".epub",
)

MESSAGES: dict[str, str] = {
    "max_pages_invalid": "Параметр max_pages должен быть целым числом от 1 до {maximum}",
    "max_depth_invalid": "Параметр max_depth должен быть целым числом от 0 до {maximum}",
    "timeout_invalid": "Параметр timeout должен быть числом от 1 до {maximum} секунд",
    "delay_invalid": "Параметр delay должен быть числом от 0 до {maximum} секунд",
    "content_type_unsupported": "Стартовая страница не является HTML: {content_type}",
    "crawl_no_pages": "Не удалось прочитать ни одной страницы сайта",
    "crawl_timeout": (
        "Обход не уложился в отведённый бюджет {seconds} с: прочитано страниц — {count}."
    ),
    "crawl_failed": "Обход сайта не удался: {detail}",
}


class CrawlToolError(Exception):
    """Crawl failure with a stable machine code and a Russian message."""

    def __init__(self, code: str, **params: Any) -> None:
        self.code = code
        self.params = params
        super().__init__(crawl_error_text(code, **params))


def crawl_error_text(code: str, **params: Any) -> str:
    template = MESSAGES.get(code)
    if template is None:
        return "Не удалось выполнить обход сайта"
    try:
        return template.format(**params)
    except (KeyError, IndexError, ValueError):
        return template


def error_result(code: str, **fields: Any) -> str:
    payload: dict[str, Any] = {"ok": False, "error": crawl_error_text(code, **fields), "code": code}
    for key, value in fields.items():
        payload.setdefault(key, value)
    return json.dumps(payload, ensure_ascii=False)


def _integer(value: Any, *, default: int, minimum: int, maximum: int, code: str) -> int:
    if value is None or (isinstance(value, str) and not value.strip()):
        return default
    if isinstance(value, bool):
        raise CrawlToolError(code, maximum=maximum)
    try:
        number = int(value)
    except (TypeError, ValueError) as exc:
        raise CrawlToolError(code, maximum=maximum) from exc
    if not minimum <= number <= maximum:
        raise CrawlToolError(code, maximum=maximum)
    return number


def _seconds(value: Any, *, default: float, minimum: float, maximum: float, code: str) -> float:
    if value is None or (isinstance(value, str) and not value.strip()):
        return default
    if isinstance(value, bool):
        raise CrawlToolError(code, maximum=maximum)
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise CrawlToolError(code, maximum=maximum) from exc
    if not minimum <= number <= maximum:
        raise CrawlToolError(code, maximum=maximum)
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


def _is_crawlable(url: str) -> bool:
    """http(s) only, no obvious binary/file path."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    if parts.scheme.lower() not in {"http", "https"} or not parts.hostname:
        return False
    if parts.username or parts.password:
        return False
    path = (parts.path or "").lower()
    return not path.endswith(_SKIP_SUFFIXES)


def _title_of(parsed: dict[str, Any], *, fallback: str = "") -> str:
    title = str(parsed.get("title") or "").strip()
    if not title:
        headings = parsed.get("headings") or []
        title = str(headings[0]).strip() if headings else ""
    if not title:
        # A markdown body from the server path has no <title>; the extract
        # backend's own title is the only one available.
        title = str(fallback or "").strip()
    return title[:MAX_TITLE]


def _markdown_links(text: str, base_url: str) -> list[dict[str, str]]:
    """Links from a markdown body, resolved against *base_url*.

    The server extract path answers with markdown for most providers, so an
    HTML-only reader sees no links and a server-backed walk would stop at the
    start page.  Only http(s) targets are returned; images and file paths are
    filtered later by :func:`_is_crawlable`.
    """
    found: dict[str, dict[str, str]] = {}
    for match in _MD_LINK_RE.finditer(text or ""):
        target = match.group(1).strip()
        if not target or target.startswith("#"):
            continue
        if target.lower().startswith(("mailto:", "javascript:", "data:", "tel:")):
            continue
        absolute = urljoin(base_url, target)
        found.setdefault(absolute, {"url": absolute})
    for match in _MD_AUTO_RE.finditer(text or ""):
        absolute = match.group(1).strip()
        found.setdefault(absolute, {"url": absolute})
    return list(found.values())


class _LocalRefusal:
    """The first host-level local transport failure of one walk.

    DNS and TLS refusals are properties of the host, not of one URL: after the
    first confirmed refusal every page goes through the server path, and the
    recorded error explains why.  ``dns_unusable`` also covers the bounded
    probe timing out — its only blocking step is the DNS lookup, so no answer
    inside the probe window means the local resolver cannot serve this host.

    ``error`` drives control flow (a stalled probe still stops the walk the way
    a timeout does); ``payload_error`` is what the result reports, and ``reason``
    is the shared transport class (``dns_error`` / ``tls_error`` /
    ``connection_refused`` / ``timeout``) every web tool puts in
    ``degradation.reason``.
    """

    __slots__ = ("error", "payload_error", "reason", "dns_unusable")

    def __init__(
        self,
        error: WebToolError | None = None,
        *,
        dns_unusable: bool = False,
        payload_error: WebToolError | None = None,
        reason: str = "",
    ) -> None:
        self.error = error
        self.payload_error = payload_error or error
        if reason:
            self.reason = reason
        elif error is not None:
            self.reason = _common.transport_failure_reason(error) or ""
        else:
            self.reason = ""
        self.dns_unusable = dns_unusable

    @property
    def active(self) -> bool:
        return self.error is not None

    def remember(
        self,
        exc: WebToolError,
        *,
        dns_unusable: bool = False,
        payload_error: WebToolError | None = None,
        reason: str = "",
    ) -> None:
        if self.error is None:
            self.error = exc
            self.payload_error = payload_error or exc
            self.reason = reason or _common.transport_failure_reason(exc) or ""
            self.dns_unusable = dns_unusable


def _bounded_call(call: Any, *, timeout: float, label: str) -> Any:
    """Run *call* in a daemon thread; stop waiting after *timeout* seconds.

    The shared server path can miss its own timeout (provider retry ring,
    non-cancellable resolver), so the crawler enforces its wall clock itself
    instead of trusting the timeout argument it passed down.
    """
    outcome: dict[str, Any] = {}

    def runner() -> None:
        try:
            outcome["value"] = call()
        except BaseException as exc:  # noqa: BLE001 - re-raised in the caller
            outcome["error"] = exc

    worker = threading.Thread(target=runner, daemon=True, name=f"prism-crawl-{label}")
    worker.start()
    wait = max(0.0, float(timeout))
    worker.join(wait)
    if worker.is_alive():
        raise WebToolError("timeout", timeout=f"{wait:g}")
    if "error" in outcome:
        raise outcome["error"]
    return outcome.get("value")


def _fetch_page(
    url: str,
    *,
    local_timeout: float,
    deadline: float,
    refusal: _LocalRefusal,
) -> Fetched:
    """Fetch one page without ever waiting past *deadline*.

    The local attempt is made only while the walk has not seen a host-level
    refusal.  It is tried once, and on a transport error (DNS/TLS/timeout) the
    refusal is remembered for every later page and the same page is retried
    through ``server_fetch``.  A real HTTP status never retries.
    """
    local_error = refusal.error
    if local_error is None:
        try:
            return _bounded_call(
                lambda: fetch(
                    url,
                    timeout=local_timeout,
                    max_bytes=MAX_PAGE_BYTES,
                    headers=_PAGE_HEADERS,
                ),
                timeout=local_timeout,
                label="page",
            )
        except WebToolError as exc:
            if exc.code not in _LOCAL_REFUSAL_CODES:
                raise
            # Classify through the shared mapping so the whole walk (and every
            # later tool) sees dns/tls/refused/timeout, not a generic
            # ``network_error`` from the HTTP layer.
            classified = _common.transport_failure_reason(exc)
            refusal.remember(exc, dns_unusable=classified == "dns_error")
            # A DNS/TLS/peer failure of the shared transport is host-level:
            # remember it for other tools too, so a following web_request or
            # crawl within the minute does not pay the same failure again.
            _common.remember_local_transport_failure(
                getattr(exc, "request_url", "") or url, exc
            )
            local_error = exc
    if local_error is None:  # defensive: the server path always carries the refusal
        local_error = WebToolError("dns_error", host=site_host(url))
        refusal.remember(local_error)
    # Report the honest failure, which differs from the control-flow error only
    # when a stalled DNS probe was recorded as a timeout to keep the walk's
    # budget semantics.
    reported_error = refusal.payload_error or local_error
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise local_error
    server_timeout = min(MAX_SERVER_TIMEOUT, remaining)
    fetched = _bounded_call(
        lambda: _common.server_fetch(
            url,
            timeout=server_timeout,
            max_bytes=MAX_PAGE_BYTES,
            format="html",
            local_error=local_error_payload(reported_error),
            local_dns_unusable=refusal.dns_unusable,
            local_reason=refusal.reason,
        ),
        timeout=server_timeout,
        label="server",
    )
    if fetched is None:
        raise local_error
    return _common.with_local_error(fetched, reported_error)


# ── crawl ───────────────────────────────────────────────────────────────────


def web_crawl_tool(
    url: str,
    max_pages: Any = DEFAULT_MAX_PAGES,
    max_depth: Any = DEFAULT_MAX_DEPTH,
    timeout: Any = DEFAULT_TIMEOUT,
    delay: Any = DEFAULT_DELAY,
) -> str:
    """Walk one site breadth-first and return page URLs with their titles."""
    started = time.monotonic()
    try:
        start = normalize_url(str(url or ""))
        pages_limit = _integer(
            max_pages, default=DEFAULT_MAX_PAGES, minimum=1, maximum=MAX_PAGES,
            code="max_pages_invalid",
        )
        depth_limit = _integer(
            max_depth, default=DEFAULT_MAX_DEPTH, minimum=0, maximum=MAX_DEPTH,
            code="max_depth_invalid",
        )
        budget = _seconds(
            timeout, default=DEFAULT_TIMEOUT, minimum=1.0, maximum=MAX_TIMEOUT,
            code="timeout_invalid",
        )
        pause = _seconds(
            delay, default=DEFAULT_DELAY, minimum=0.0, maximum=MAX_DELAY,
            code="delay_invalid",
        )
    except WebToolError as exc:
        return json_error(exc.code, **exc.params)
    except CrawlToolError as exc:
        return error_result(exc.code, **exc.params)
    except Exception as exc:  # noqa: BLE001
        return error_result("crawl_failed", detail=f"{type(exc).__name__}: {exc}")

    host = site_host(start)
    deadline = started + budget
    # A local DNS refusal is a host-level condition. Probe it once, bounded and
    # inside the crawl budget, instead of paying the resolver timeout per page;
    # the refusal is then reused for every page of this walk.  When this host
    # failed within the last minute, the probe is skipped too and the walk is
    # server-first from the first page.
    refusal = _LocalRefusal()
    cache_hit = _common.cached_local_failure(start)
    if cache_hit is not None:
        refusal.remember(
            _common.cached_failure_error(cache_hit),
            dns_unusable=cache_hit.get("reason") == "dns_error",
            reason=str(cache_hit.get("reason") or ""),
        )
    else:
        probe_budget = min(
            PROBE_TIMEOUT_CAP,
            max(0.5, budget / 4.0),
            max(0.0, deadline - time.monotonic()),
        )
        try:
            _bounded_call(
                lambda: _common.ensure_safe_url(start),
                timeout=probe_budget,
                label="probe",
            )
        except WebToolError as exc:
            if exc.code not in {"dns_error", "timeout"}:
                return json_error(exc.code, **exc.params)
            # A refusal and a resolver stall both make the server path the only
            # viable one; the probe's cost stays inside the crawl budget.  Its only
            # blocking step is the DNS lookup, so a stall means the local resolver
            # cannot serve this host — the server path must not repeat that lookup.
            # The walk keeps ``timeout`` as its control-flow reason (the budget
            # was spent), but the failure class is DNS: that is what the result
            # must report as ``degradation.reason``.
            report_error: WebToolError | None = None
            if exc.code == "timeout":
                report_error = _common.dns_probe_error(
                    host, reason="Локальный DNS не ответил за отведённое время"
                )
            refusal.remember(
                exc,
                dns_unusable=True,
                payload_error=report_error,
                reason="dns_error",
            )
            _common.remember_local_transport_failure(start, report_error or exc)
    queue: deque[tuple[str, int]] = deque([(start, 0)])
    seen = {url_key(start)}
    pages: list[dict[str, Any]] = []
    issues: list[dict[str, Any]] = []
    skipped: Counter[str] = Counter()
    attempted = 0
    stopped_reason = "completed"
    timed_out = False
    last_request = 0.0

    def note(url_text: str, code: str, **extra: Any) -> None:
        if len(issues) < MAX_ISSUES:
            issues.append({"url": display_url(url_text), "code": code, **extra})

    while queue:
        if len(pages) >= pages_limit:
            stopped_reason = "max_pages"
            break
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            stopped_reason = "time_limit"
            timed_out = True
            break
        # Starting another page with less than two seconds left would only
        # produce a transport timeout, so report the partial walk instead.
        if pages and remaining < MIN_NEXT_PAGE_BUDGET:
            stopped_reason = "time_limit"
            timed_out = True
            break
        current, depth = queue.popleft()
        if depth > depth_limit:
            skipped["depth"] += 1
            continue
        if pause and last_request:
            nap = min(pause, max(0.0, remaining - MIN_NEXT_PAGE_BUDGET))
            if nap > 0:
                time.sleep(nap)
        remaining = deadline - time.monotonic()
        if remaining <= 0 or (pages and remaining < MIN_NEXT_PAGE_BUDGET):
            stopped_reason = "time_limit"
            timed_out = True
            break
        attempted += 1
        last_request = time.monotonic()
        # The local attempt gets at most half of what is left, so the server
        # retry still fits under the same deadline.
        local_timeout = min(PAGE_TIMEOUT_CAP, max(0.25, remaining / 2.0), remaining)
        try:
            fetched = _fetch_page(
                current,
                local_timeout=local_timeout,
                deadline=deadline,
                refusal=refusal,
            )
        except WebToolError as exc:
            reported = (
                refusal.payload_error
                if exc is refusal.error and refusal.payload_error is not None
                else exc
            )
            note(current, reported.code)
            if not pages and depth == 0 and exc.code == "timeout":
                stopped_reason = "time_limit"
                timed_out = True
                break
            if not pages and depth == 0:
                return json_error(reported.code, **reported.params)
            skipped["error"] += 1
            continue
        except Exception as exc:  # noqa: BLE001
            note(current, "network_error", detail=str(exc))
            if not pages and depth == 0:
                return error_from_exception(exc)
            skipped["error"] += 1
            continue

        if fetched.status >= 400:
            note(current, "http_status", status=fetched.status)
            if not pages and depth == 0:
                return json_error("http_status", status=fetched.status)
            skipped["http_status"] += 1
            continue
        family = content_type_family(fetched.content_type)
        if family not in {"html", "text"}:
            if not pages and depth == 0:
                return error_result(
                    "content_type_unsupported", content_type=fetched.content_type or "неизвестен"
                )
            skipped["not_html"] += 1
            continue
        try:
            parsed = parse_html(
                fetched.text(), base_url=fetched.final_url, max_chars=500, include_links=True
            )
        except WebToolError as exc:
            note(current, exc.code)
            skipped["parse_error"] += 1
            continue

        final_url = fetched.final_url or current
        page = {
            "url": display_url(final_url),
            "title": _title_of(parsed, fallback=fetched.title),
            "depth": depth,
            "status": fetched.status,
            "source": fetched.transport,
        }
        page.update(_common.degradation_fields(fetched))
        if cache_hit is not None and fetched.from_server:
            # The whole walk was server-first because the host is in the
            # 60-second failure cache, not because this page failed just now.
            page["degradation"]["cached"] = True
            page["transport_cache"] = _common.LOCAL_FAILED
        pages.append(page)
        if depth >= depth_limit:
            continue
        links = list(parsed.get("links") or [])
        if fetched.from_server and family == "text":
            # Markdown from the extract backend: recover its links so a
            # server-backed walk follows the same site instead of stopping here.
            links.extend(_markdown_links(fetched.text(), final_url))
        for link in links:
            target = str(link.get("url") or "").strip()
            if not target or not _is_crawlable(target):
                skipped["not_crawlable"] += 1
                continue
            if site_host(target) != host:
                skipped["other_domain"] += 1
                continue
            key = url_key(target)
            if key in seen:
                skipped["duplicate"] += 1
                continue
            if len(seen) >= pages_limit * 8:
                skipped["queue_limit"] += 1
                continue
            seen.add(key)
            queue.append((target, depth + 1))

    if not pages:
        if timed_out or stopped_reason == "time_limit":
            payload = {
                "ok": False,
                "error": crawl_error_text(
                    "crawl_timeout", seconds=f"{budget:g}", count=0
                ),
                "code": "crawl_timeout",
                "timed_out": True,
                "partial": False,
                "elapsed_ms": int((time.monotonic() - started) * 1000),
                "attempted": attempted,
                "limits": {
                    "max_pages": pages_limit,
                    "max_depth": depth_limit,
                    "timeout": budget,
                },
            }
            return json.dumps(payload, ensure_ascii=False)
        return error_result("crawl_no_pages")

    server_pages = sum(1 for page in pages if page["source"] == "server_fetch")
    payload: dict[str, Any] = {
        "ok": True,
        "start": display_url(start),
        "domain": host,
        "pages": pages,
        "count": len(pages),
        "attempted": attempted,
        "queued": len(seen),
        "stopped_reason": stopped_reason,
        "timed_out": timed_out,
        "partial": bool(timed_out and pages),
        "source": "server_fetch" if server_pages else "local",
        "elapsed_ms": int((time.monotonic() - started) * 1000),
        "limits": {
            "max_pages": pages_limit,
            "max_depth": depth_limit,
            "timeout": budget,
        },
    }
    if server_pages:
        payload["server_fetch_pages"] = server_pages
        failure = refusal.error
        # One shared classification for every web tool: dns_error / tls_error /
        # connection_refused / timeout.  A probe that stalled in the DNS lookup
        # is a resolver failure even though the walk's control flow called it a
        # timeout.
        reason = (
            refusal.reason
            or _common.transport_failure_reason(failure)
            or (failure.code if failure is not None else "")
            or "unknown"
        )
        payload["degradation"] = {
            "local_failed": True,
            "reason": reason,
            "cached": cache_hit is not None,
        }
        if cache_hit is not None:
            payload["transport_cache"] = _common.LOCAL_FAILED
    if issues:
        payload["issues"] = issues
    if skipped:
        payload["skipped"] = dict(sorted(skipped.items()))
    return json.dumps(payload, ensure_ascii=False)


# ── registration ────────────────────────────────────────────────────────────

_SCHEMA = {
    "name": "web_crawl",
    "description": (
        "Crawl up to max_pages pages of one site breadth-first, starting from a "
        "public http(s) URL, and return each page's URL, title, depth, HTTP "
        "status and transport source. Links are followed only when they stay "
        "on the same host (www. is ignored); depth, page count and total time "
        "are bounded, and no new page starts with less than two seconds left. "
        "When the wall-clock budget expires the result carries timed_out=true "
        "and partial=true (pages read so far); with no readable page it returns "
        "code=crawl_timeout. HTML is read with the existing web_parse reader and every "
        "request goes through the SSRF-safe transport, so private/internal "
        "addresses and redirects to them are refused. If the local runtime "
        "cannot complete a page because of TLS/DNS/timeout or a refused "
        "connection, that page is fetched once through the server-side "
        "web_extract path and reported with source=\"server_fetch\"; the "
        "degradation reason names the failure class (dns_error, tls_error, "
        "connection_refused, timeout). The first such refusal covers the rest "
        "of the walk, and one DNS probe of at most three seconds decides the "
        "server-first mode. A host that failed within the last 60 seconds skips "
        "the probe entirely and the payload carries degradation {local_failed, "
        "reason, cached} with transport_cache=\"local_failed\". Real HTTP 4xx/5xx are never retried. "
        "Read-only: no forms, no POST, no login."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "url": {"type": "string", "description": "Public start URL."},
            "max_pages": {
                "type": "integer", "minimum": 1, "maximum": MAX_PAGES,
                "default": DEFAULT_MAX_PAGES,
                "description": "Stop after this many readable pages.",
            },
            "max_depth": {
                "type": "integer", "minimum": 0, "maximum": MAX_DEPTH,
                "default": DEFAULT_MAX_DEPTH,
                "description": "Link depth from the start page (0 = start page only).",
            },
            "timeout": {
                "type": "number", "minimum": 1, "maximum": MAX_TIMEOUT,
                "default": DEFAULT_TIMEOUT,
                "description": "Total wall-clock budget in seconds.",
            },
            "delay": {
                "type": "number", "minimum": 0, "maximum": MAX_DELAY,
                "default": DEFAULT_DELAY,
                "description": "Politeness pause between requests, in seconds.",
            },
        },
        "required": ["url"],
        "additionalProperties": False,
    },
}


def _handle_web_crawl(args: dict[str, Any], **_: Any) -> str:
    return web_crawl_tool(
        url=args.get("url", ""),
        max_pages=args.get("max_pages", DEFAULT_MAX_PAGES),
        max_depth=args.get("max_depth", DEFAULT_MAX_DEPTH),
        timeout=args.get("timeout", DEFAULT_TIMEOUT),
        delay=args.get("delay", DEFAULT_DELAY),
    )


registry.register(
    name="web_crawl",
    toolset="prism_net_tools",
    schema=_SCHEMA,
    handler=_handle_web_crawl,
    description="Walk a bounded set of pages on one site and return URLs with titles.",
    emoji="🕸️",
)

__all__ = ["CrawlToolError", "site_host", "url_key", "web_crawl_tool", "_SCHEMA"]
