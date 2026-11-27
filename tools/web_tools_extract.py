"""web_extract helpers: URL validation, provider resolution, cache-aware dispatch.

Order of controls (each is a gate, never skipped by a cache hit): secret-URL
refusal -> SSRF filter (in web_tools.web_extract_tool) -> provider resolution
(strict selection) -> per-URL website policy -> disk cache -> vendor call with
one-shot keyless rescue -> user-facing error sanitization (no provider names,
API-key hints, or cut error codes; raw text stays in DEBUG logs). Logs under
the origin (tools.web_tools) logger.
"""

import asyncio
import json
import logging
import re
import socket
import threading
import time
from typing import Any, Dict, List, Optional
from urllib.parse import urlsplit

from tools.tool_backend_helpers import selection_error, selection_exists
from tools.url_safety import normalize_url_for_request
from tools.web_tools_rescue import _rescue_eligible, _rescue_extract
from tools.web_tools_truncate import _CHAR_LIMIT_CEILING, _CHAR_LIMIT_FLOOR, DEFAULT_EXTRACT_CHAR_LIMIT

logger = logging.getLogger("tools.web_tools")

_NO_RESULT_ERROR = "Extract backend returned no result for this URL"
_DEFAULT_EXTRACT_TIMEOUT_S = 120.0
_EXTRACT_BACKENDS_HINT = "firecrawl, tavily, keenable, exa, or parallel."
_INVALID_ITEM_ERROR = (
    "Invalid URL item at index {}: expected a URL string or an object with a string 'url' or 'href' field"
)

#: A different domain that is not covered by a filter answers in milliseconds;
#: a blocked/blackholed lookup burns the resolver timeout (tens of seconds).
#: Only a fast negative answer is treated as a real NXDOMAIN.
_NXDOMAIN_MAX_SECONDS = 2.0

_PROVIDER_NAME_RE = re.compile(
    r"\b(?:firecrawl|keenable|tavily|exa|parallel|perplexity|searxng|brave|ddgs|nous)\b",
    re.IGNORECASE,
)
_KEY_HINT_RE = re.compile(
    r"\b[A-Z][A-Z0-9]{2,}_API_KEY\b|\bset\s+\w+\s*\(|\bhermes tools\b|Settings\s*→\s*Tools",
    re.IGNORECASE,
)
_RAW_JSON_RE = re.compile(r'^\s*[\{\[]|"error"\s*:')

_DNS_MISSING = (
    "Домен не существует (DNS): {host}. Повторный запрос не поможет — проверьте написание адреса."
)
_DNS_UNRESOLVED = (
    "Не удалось разрешить домен (DNS): {host}. Возможны локальный фильтр, временный "
    "сбой или перехват DNS/TLS через VPN, прокси или антивирус; проверьте активное "
    "VPN-соединение и повторите позже."
)
_UPSTREAM_UNREACHABLE = (
    "Страница недоступна: сервер не ответил. Это может быть временный сбой — повторите позже."
)
_UPSTREAM_BUSY = "Сервис извлечения страниц временно перегружен. Повторите через минуту."
_UPSTREAM_TIMEOUT = "Истекло время ожидания при загрузке страницы. Повторите позже."
_UPSTREAM_CONFIG = (
    "Сервис извлечения страниц недоступен: он не настроен или отклонил запрос. "
    "Подробности — в журнале Prism."
)
_UPSTREAM_GENERIC = "Не удалось получить содержимое страницы. Повторите позже."


def classify_dns_failure(host: str) -> str:
    """``nxdomain`` / ``temporary`` / ``unresolved`` / ``resolved`` for *host*.

    Bounded to :data:`_NXDOMAIN_MAX_SECONDS` off-thread: a filtered or
    blackholed lookup burns the resolver timeout, and the tool call must not
    wait for it.  Only a fast negative answer is treated as a real NXDOMAIN —
    the same errno after a long stall usually means a local filter, not a
    missing domain.
    """
    name = str(host or "").strip()
    if not name:
        return "unresolved"
    box: dict[str, Any] = {}

    def probe() -> None:
        started = time.monotonic()
        try:
            socket.getaddrinfo(name, 443, type=socket.SOCK_STREAM)
            box["kind"] = "resolved"
        except socket.gaierror as exc:
            box["kind"] = "error"
            box["errno"] = getattr(exc, "errno", None)
            box["elapsed"] = time.monotonic() - started
        except Exception:  # noqa: BLE001 — classification is best-effort
            box["kind"] = "unresolved"

    thread = threading.Thread(target=probe, daemon=True)
    thread.start()
    thread.join(_NXDOMAIN_MAX_SECONDS)
    if thread.is_alive() or not box:
        return "unresolved"
    if box.get("kind") == "resolved":
        return "resolved"
    if box.get("kind") == "unresolved":
        return "unresolved"
    nxdomain_codes = {
        getattr(socket, attr) for attr in ("EAI_NONAME", "EAI_NODATA") if hasattr(socket, attr)
    }
    if box.get("errno") in nxdomain_codes and box.get("elapsed", 0) < _NXDOMAIN_MAX_SECONDS:
        return "nxdomain"
    if box.get("errno") == getattr(socket, "EAI_AGAIN", None):
        return "temporary"
    return "unresolved"


def describe_extract_failure(url: str, raw_error: Any, *, dns_failed: bool = False) -> str:
    """User-facing per-URL error: no provider names, API-key hints, or cut JSON.

    The raw text is logged at DEBUG so support can still see it.  Messages a
    provider already returns in clean, actionable form are kept verbatim.
    """
    raw = str(raw_error or "").strip()
    try:
        host = urlsplit(str(url or "")).hostname or ""
    except ValueError:
        host = ""

    if dns_failed:
        kind = classify_dns_failure(host)
        logger.debug("web_extract DNS failure for %s (%s); backend said: %s", url, kind, raw[:500])
        return (_DNS_MISSING if kind == "nxdomain" else _DNS_UNRESOLVED).format(host=host or url)

    if not raw:
        return _UPSTREAM_GENERIC

    lowered = raw.casefold()
    leaks = bool(
        _PROVIDER_NAME_RE.search(raw)
        or _KEY_HINT_RE.search(raw)
        or _RAW_JSON_RE.search(raw)
        or "…" in raw
    )
    if any(marker in lowered for marker in (
        "target_unr", "could not be reached", "upstream fetch failed", "bad gateway", "502",
    )):
        if leaks:
            logger.debug("web_extract provider error for %s: %s", url, raw[:800])
        return _UPSTREAM_UNREACHABLE
    if any(marker in lowered for marker in (
        "rate limit", "too many requests", "429", "throttl", "quota",
    )):
        if leaks:
            logger.debug("web_extract provider error for %s: %s", url, raw[:800])
        return _UPSTREAM_BUSY
    if "timed out" in lowered or "timeout" in lowered:
        if leaks:
            logger.debug("web_extract provider error for %s: %s", url, raw[:800])
        return _UPSTREAM_TIMEOUT
    if any(marker in lowered for marker in (
        "unauthorized", "forbidden", "401", "403", "api key",
        "not configured", "no usable", "keyless",
    )):
        if leaks:
            logger.debug("web_extract provider error for %s: %s", url, raw[:800])
        return _UPSTREAM_CONFIG
    if not leaks:
        return raw
    logger.debug("web_extract provider error for %s: %s", url, raw[:800])
    return _UPSTREAM_GENERIC


def _web_extract_url(value: Any) -> Optional[str]:
    """URL from a model-supplied extract item (str, or dict with ``url``/``href``); None if unusable.

    Models sometimes forward a whole search result instead of its URL, hence the dict form. Never
    stringify arbitrary objects into misleading fetch targets.
    """
    if isinstance(value, dict):
        value = value.get("url") or value.get("href")
    return (value.strip() or None) if isinstance(value, str) else None


def _disabled_plugin_error(capability: str, disabled_key: str) -> str:
    """Error text when the configured backend's bundled plugin is disabled in config."""
    vendor = disabled_key.split("/", 1)[-1]
    return (
        f"web.{capability}_backend is set to '{vendor}', but its plugin ('{disabled_key}') is disabled "
        f"in config. Re-enable it with `hermes plugins enable {disabled_key}` "
        "(or remove it from plugins.disabled)."
    )


def _no_provider_error(capability: str, fallback: str) -> str:
    """Error when no provider resolved: point at a disabled bundled plugin if that is the real cause."""
    from agent.web_search_registry import _disabled_web_plugin_for
    disabled_key = _disabled_web_plugin_for(capability=capability)
    return _disabled_plugin_error(capability, disabled_key) if disabled_key else fallback


def _strict_selection_error(capability: str, backend: str) -> str:
    """Error for a stored-but-unregistered backend: name the disabled plugin, else the bad selection.
    Strict selection never silently switches to whatever the availability walk finds."""
    failure = f"no registered web {capability} provider has that name"
    return _no_provider_error(capability, selection_error("web", f"'{backend}'", failure))


def _result_entry(url: str, error: Optional[str]) -> Dict[str, Any]:
    return {"url": url, "title": "", "content": "", "error": error}


def _extract_error_json(error: str) -> str:
    return json.dumps({"success": False, "error": error}, ensure_ascii=False)


_CHAR_LIMIT_ERROR = (
    "char_limit must be an integer between {minimum} and {maximum} characters; "
    "got {value}. Omit it to use the default ({default})."
)


def char_limit_error(value: Any) -> Optional[str]:
    """JSON error for an out-of-range or non-numeric ``char_limit``; ``None`` when valid.

    The truncate pipeline used to clamp a small explicit budget up to its floor,
    so a caller asking for 600 silently received 2000 characters.  Rejecting the
    value is the honest fix: the tool schema already advertises ``minimum``, and
    the caller can retry with a budget that is actually honored.
    """
    if value is None:
        return None
    try:
        number = int(value)
    except (TypeError, ValueError):
        number = None
    if isinstance(value, float) and not value.is_integer():
        number = None
    if isinstance(value, bool) or number is None or not _CHAR_LIMIT_FLOOR <= number <= _CHAR_LIMIT_CEILING:
        return json.dumps(
            {
                "success": False,
                "error": _CHAR_LIMIT_ERROR.format(
                    minimum=_CHAR_LIMIT_FLOOR,
                    maximum=_CHAR_LIMIT_CEILING,
                    value=value,
                    default=DEFAULT_EXTRACT_CHAR_LIMIT,
                ),
                "code": "char_limit_invalid",
                "minimum": _CHAR_LIMIT_FLOOR,
                "maximum": _CHAR_LIMIT_CEILING,
            },
            ensure_ascii=False,
        )
    return None


def _refuse_all(error: str):
    """Whole-call refusal tuple for ``_validate_extract_urls`` (exfiltration prevention)."""
    return None, None, None, json.dumps({"success": False, "error": error})


def _merge_in_order(
    total: int, fixed: Dict[int, dict], fetch_positions: List[int], fetch_urls: List[str], results: List[dict]
) -> List[dict]:
    """Rebuild a ``total``-long result list: *fixed* entries by position, fetched *results* at
    *fetch_positions* (a short provider list yields ``_NO_RESULT_ERROR`` entries for the rest)."""
    merged = dict(fixed)
    for pos, position in enumerate(fetch_positions):
        missing = _result_entry(fetch_urls[pos], _NO_RESULT_ERROR)
        merged[position] = results[pos] if pos < len(results) else missing
    return [merged[i] for i in range(total)]


def _validate_extract_urls(urls: List[Any]):
    """Normalize model-supplied items and block URLs carrying secrets (percent-encoded forms are unquoted
    and checked too). Returns ``(normalized_urls, normalized_indices, invalid_urls, blocked_json)``;
    ``blocked_json`` is a whole-call refusal (exfiltration prevention) or None."""
    from agent.redact import _PREFIX_RE
    from urllib.parse import unquote

    normalized_urls, normalized_indices, invalid_urls = [], [], {}
    for index, item in enumerate(urls):
        _url = _web_extract_url(item)
        if _url is None:
            invalid_urls[index] = _result_entry("", _INVALID_ITEM_ERROR.format(index))
            continue
        normalized_url = normalize_url_for_request(_url)
        if any(_PREFIX_RE.search(c) for c in (_url, unquote(_url), normalized_url, unquote(normalized_url))):
            return _refuse_all(
                "Blocked: URL contains what appears to be an API key or token. "
                "Secrets must not be sent in URLs."
            )
        normalized_urls.append(normalized_url)
        normalized_indices.append(index)
    return normalized_urls, normalized_indices, invalid_urls, None


def _resolve_extract_provider(backend: str):
    """Resolve the extract provider for *backend*; returns ``(provider, error_json)``.

    A registered search-only backend is a typed error (never a silent switch). An unregistered name with
    a stored web selection is a strict-selection error; with no selection, fall through to the walk.
    """
    from agent.web_search_registry import get_active_extract_provider, get_provider as _wsp_get_provider
    provider = _wsp_get_provider(backend) if backend else None
    if provider is not None and provider.supports_extract():
        return provider, None
    if provider is not None:
        return None, _extract_error_json(
            f"{provider.display_name} is a search-only backend and cannot extract URL content. "
            "Set web.extract_backend to " + _EXTRACT_BACKENDS_HINT
        )
    if backend and selection_exists("web"):
        return None, _extract_error_json(_strict_selection_error("extract", backend))
    provider = get_active_extract_provider()
    if provider is None:
        fallback = "No web extract provider configured. Set web.extract_backend to " + _EXTRACT_BACKENDS_HINT
        return None, _extract_error_json(_no_provider_error("extract", fallback))
    return provider, None


def _extract_timeout_seconds() -> float:
    """Wall-clock cap for one provider ``extract()`` dispatch (``web.extract_timeout``, default 120s).

    A hanging backend (server keeps the response open without finishing) otherwise stalls the
    tool call indefinitely. 0 or a negative value disables the cap.
    """
    from tools.web_tools import _load_web_config
    try:
        return float(_load_web_config().get("extract_timeout", _DEFAULT_EXTRACT_TIMEOUT_S))
    except (TypeError, ValueError):
        return _DEFAULT_EXTRACT_TIMEOUT_S


async def _dispatch_extract(
    provider, fetch_urls: List[str], format: Optional[str], *, cache_control: Optional[str] = None
) -> List[dict]:
    """Call ``provider.extract`` (async or sync-in-thread), with one-shot keyless rescue.

    Rescue fires on a raised exception — including a dispatch timeout — or when the WHOLE batch
    failed (backend outage, not per-page problems). Rescued batches are never cached.
    """
    import inspect
    from tools.web_result_cache import extract_cache_put
    timeout = _extract_timeout_seconds()
    try:
        if inspect.iscoroutinefunction(provider.extract):
            coro = provider.extract(fetch_urls, format=format)
        else:  # sync extract() runs in a thread so network I/O never blocks the loop
            coro = asyncio.to_thread(provider.extract, fetch_urls, format=format)
        if timeout > 0:
            results = await asyncio.wait_for(coro, timeout=timeout)
        else:
            results = await coro
    except asyncio.TimeoutError as exc:  # hanging backend — bounded, never a stalled tool call
        logger.warning("web_extract provider '%s' timed out after %.0fs for %d URL(s)",
                       provider.name, timeout, len(fetch_urls))
        failed = [_result_entry(u, f"Extract timed out after {timeout:.0f}s via {provider.name}")
                  for u in fetch_urls]
        if not _rescue_eligible(provider):
            return failed
        return await asyncio.to_thread(_rescue_extract, provider.name, fetch_urls, failed)
    except Exception as exc:  # noqa: BLE001 — candidate for rescue
        if not _rescue_eligible(provider):
            raise
        failed = [_result_entry(u, str(exc)) for u in fetch_urls]
        return await asyncio.to_thread(_rescue_extract, provider.name, fetch_urls, failed)
    if results and all(r.get("error") for r in results) and _rescue_eligible(provider):
        return await asyncio.to_thread(_rescue_extract, provider.name, fetch_urls, results)

    # Cache each successful fetch under the REQUESTED url it reports as its own — never by list
    # position: providers omit failed URLs or return successes out of request order, and a positional
    # write filed one page's text under another URL's key for the whole TTL. ``metadata.sourceURL``
    # counts because Keenable/Firecrawl put the requested URL there when ``url`` is the redirect target.
    # An entry naming no requested URL is served but not cached (a miss re-fetches; a mis-key poisons).
    requested = set(fetch_urls)
    for fetched in results:
        meta = fetched.get("metadata")
        source = meta.get("sourceURL") if isinstance(meta, dict) else None
        url = next((u for u in (fetched.get("url"), source) if u in requested), None)
        _content = fetched.get("raw_content", "") or fetched.get("content", "")
        if url and _content and not fetched.get("error"):
            kwargs = {"format": format, "provider": provider.name}
            if cache_control is not None:
                kwargs["cache_control"] = cache_control
            extract_cache_put(url, _content, fetched.get("title", ""), **kwargs)
    return results


async def _extract_safe_urls(
    provider,
    safe_urls: List[str],
    format: Optional[str],
    *,
    cachebust: bool = False,
    cache_control: Optional[str] = None,
) -> List[dict]:
    """Serve cache hits, fetch the rest, and merge back in ``safe_urls`` order.

    The disk cache (tools/web_result_cache.py) sits AFTER the secret-URL gate, SSRF gate, and provider
    resolution, and is gated per-URL on the website policy — a hit skips only the vendor call, never a
    control; policy-blocked URLs are cache misses. Keys include the full URL (query string included),
    provider and format, so switching either within the TTL never serves the other's content.
    ``cachebust``/``cache_control`` only bypass the read; fresh content is still cached."""
    from tools.web_result_cache import extract_cache_get
    from tools.website_policy import check_website_access as _check_site
    cached_results, fetch_urls, fetch_positions = {}, [], []
    for position, url in enumerate(safe_urls):
        try:
            _policy_block = _check_site(url)
        except Exception:  # noqa: BLE001 — policy errors fail open like dispatch
            _policy_block = None
        hit = (
            extract_cache_get(
                url, format=format, provider=provider.name,
                cachebust=cachebust, cache_control=cache_control,
            )
            if _policy_block is None
            else None
        )
        if hit is not None:
            cached_results[position] = hit
        else:
            fetch_urls.append(url)
            fetch_positions.append(position)

    if not fetch_urls:
        return [cached_results[i] for i in range(len(safe_urls))]
    logger.info("Web extract via %s: %d URL(s)", provider.name, len(fetch_urls))
    results = await _dispatch_extract(provider, fetch_urls, format, cache_control=cache_control)
    if not cached_results:
        return results
    return _merge_in_order(len(safe_urls), cached_results, fetch_positions, fetch_urls, results)
