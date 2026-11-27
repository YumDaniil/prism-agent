"""Shared HTTP plumbing for Prism's keyless web tools.

Every outbound request goes through :func:`fetch`, which

* validates the URL (scheme, embedded credentials) and every redirect target
  with :func:`tools.url_safety.url_safety_verdict` (private/loopback/metadata
  addresses are refused);
* builds the client through :func:`tools.url_safety.create_ssrf_safe_client`,
  so a DNS answer that changes between validation and connect (rebinding) is
  re-checked at TCP connect time;
* never forwards response ``Set-Cookie`` / auth headers to the model and never
  puts URL credentials into an error message.

:func:`fetch_with_fallback` adds one network-only retry for GET requests: when
the local client cannot complete a TLS/DNS/HTTP exchange, the same URL is
fetched once through the server-side ``web_extract`` path and marked
``transport="server_fetch"``.  The local failure is preserved on
``Fetched.local_error`` (``{code, message}``), so every server-sourced tool
payload can say whether TLS, DNS or a timeout forced the retry.
Real HTTP 4xx responses are data, never retried.

A host whose local transport just failed at DNS/TLS/peer level is remembered
for :data:`TRANSPORT_CACHE_TTL` seconds.  The next GET for that host skips the
guaranteed-failing local attempt, goes straight to ``server_fetch`` and carries
``transport_cache="local_failed"`` plus ``degradation`` metadata.  The cache is
never consulted or populated for POST requests or downloads, and public DNS
names only: IP literals and localhost stay entirely local.  A confirmed
``nxdomain`` is never cached as a broken local transport.
Errors are returned as ``{"error": <русский текст>, "code": <machine code>}``;
a ``dns_error`` additionally carries ``possible_causes``, a list that names a
local DNS/filter block and DNS/TLS interception by an active VPN, proxy or
antivirus, because the two are indistinguishable from one failed lookup.  A
local DNS refusal is first classified with the same public DoH verdict as
``dns_lookup``: public NXDOMAIN/NODATA becomes ``code="nxdomain"`` with
"домен не существует" and no filter wording, public addresses keep
``dns_error``/``domain_filtered=true`` and the filter text, and an unavailable
DoH check stays neutral.
"""

from __future__ import annotations

import asyncio
import contextvars
import inspect
import json
import re
import socket
import threading
import time
from dataclasses import dataclass, field, replace
from typing import Any, Mapping
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

from tools.url_safety import is_public_dns_hostname, normalize_url_for_request

DEFAULT_TIMEOUT = 20.0
MAX_TIMEOUT = 120.0
DEFAULT_MAX_BYTES = 2 * 1024 * 1024
MAX_DOWNLOAD_BYTES = 200 * 1024 * 1024
MAX_REDIRECTS = 5

#: The server-side extract path may consult several providers and a keyless
#: rescue ring, so it is routinely slower than one direct GET.  When a caller
#: does not budget the fallback separately, give it at least this much time;
#: otherwise a normal 20 s tool timeout cancels the retry mid-provider and the
#: user still sees the local DNS error.
SERVER_FALLBACK_MIN_TIMEOUT = 45.0

#: Transport label carried by a response fetched through Hermes' cloud
#: ``web_extract`` path instead of the local httpx client.  The label is
#: surfaced to the model as ``source="server_fetch"``.
SERVER_FETCH = "server_fetch"
LOCAL_FETCH = "local"

#: ``format`` that asks the server path for the origin representation instead
#: of the extractor's markdown/HTML rendering.  XML/RSS/JSON bodies cannot
#: survive that conversion: the XML prolog is dropped, ``[`` is escaped as
#: ``\[`` and the origin content type is replaced by ``text/plain``.
RAW_FORMAT = "raw"

#: Where :attr:`Fetched.content_type` came from.  ``origin`` means the server
#: reported the origin response headers (raw mode); ``guessed`` means the MIME
#: type was inferred from a raw body the server did not label; ``converted``
#: means it describes the extractor's rendering, not the page.
CONTENT_TYPE_ORIGIN = "origin"
CONTENT_TYPE_GUESSED = "guessed"
CONTENT_TYPE_CONVERTED = "converted"

#: Local failures that a server-side fetch may recover from.  A real HTTP
#: 4xx is NOT an exception (``fetch`` returns it as ``Fetched.status``), so it
#: can never be masked by the fallback.  ``tls_error``/``peer_closed`` are
#: included for transports that classify those cases instead of reporting a
#: generic ``network_error``; ``connection_refused`` is the honest class for a
#: closed port on a host that resolves fine.
FALLBACK_ERROR_CODES = frozenset(
    {"network_error", "dns_error", "timeout", "tls_error", "peer_closed", "connection_refused"}
)

#: Every class :func:`transport_failure_reason` may return.  One vocabulary for
#: all web tools: ``web_crawl``, ``web_paginate``, ``web_request`` and the rest
#: read ``degradation.reason`` from this set, never from a tool-local if-chain.
TRANSPORT_FAILURE_CLASSES = frozenset(
    {"dns_error", "tls_error", "connection_refused", "peer_closed", "timeout"}
)

#: How long a host stays marked ``local_failed`` after the first DNS/TLS/
#: peer-closed failure.  A fixed window from the *first* failure: cached calls
#: do not extend it, so a recovering network is retried within a minute.
TRANSPORT_CACHE_TTL = 60.0

#: Value of ``Fetched.transport_cache`` when the local attempt was skipped
#: because this host failed recently.
LOCAL_FAILED = "local_failed"

#: Failure classes that mean "the local transport cannot reach this host",
#: as opposed to a transient timeout or an HTTP-level answer.  They are the
#: only ones remembered in the short-lived host cache.
TRANSPORT_CACHE_REASONS = frozenset({"dns_error", "tls_error", "peer_closed"})

#: Reported when a response came from the server path without any local
#: attempt (the crawler's server-first mode, an explicitly server-side call).
#: Every ``source="server_fetch"`` response carries ``local_error``; this is
#: the honest value when there is no local failure to quote.
NOT_ATTEMPTED_LOCAL_ERROR: dict[str, str] = {
    "code": "not_attempted",
    "message": "Локальный запрос не выполнялся: сразу использован серверный путь",
}

#: Per-request context: how the content being processed reached us.  Weather
#: reads it right after ``fetch_json`` to annotate the winning provider.
_LAST_TRANSPORT: contextvars.ContextVar[str] = contextvars.ContextVar(
    "prism_web_transport", default=LOCAL_FETCH
)

#: Per-request context: the local failure that forced the last ``server_fetch``.
#: ``fetch_json`` returns only parsed data, so without this marker a caller such
#: as weather cannot report that the provider answered through the fallback
#: because TLS/DNS was blocked locally.
_LAST_LOCAL_ERROR: contextvars.ContextVar[dict[str, Any] | None] = contextvars.ContextVar(
    "prism_web_local_error", default=None
)


def last_transport() -> str:
    """``local`` or ``server_fetch`` for the most recent completed fetch."""
    return _LAST_TRANSPORT.get()


def last_local_error() -> dict[str, Any] | None:
    """``{code, message}`` for the local failure behind the last server fetch.

    ``None`` when the most recent fetch completed locally (or no fetch ran).
    """
    value = _LAST_LOCAL_ERROR.get()
    return dict(value) if value else None


def reset_transport() -> None:
    """Reset the per-call transport markers (weather runs several providers)."""
    _LAST_TRANSPORT.set(LOCAL_FETCH)
    _LAST_LOCAL_ERROR.set(None)


def application_version() -> str:
    """The version of the running Prism build, read live from ``prism_cli``.

    A baked-in literal goes stale on every release, so the value is looked up
    per request instead of being captured at import time.
    """
    try:
        from prism_cli import __version__ as version
    except Exception:
        try:
            from hermes_cli import __version__ as version
        except Exception:
            return "unknown"
    text = str(version or "").strip()
    return text or "unknown"


def user_agent() -> str:
    """Outbound User-Agent carrying the actual application version."""
    return f"PrismAgent/{application_version()} (+https://prism.app; keyless web tools)"


# Response headers a model may see. Everything else (notably ``set-cookie`` and
# ``authorization`` echoes) stays out of the transcript.
_SAFE_RESPONSE_HEADERS = frozenset({
    "content-type", "content-length", "content-encoding", "content-language",
    "server", "date", "last-modified", "etag", "cache-control", "expires",
    "location", "retry-after", "vary", "x-ratelimit-limit",
    "x-ratelimit-remaining", "x-ratelimit-reset",
})

# Request headers a caller may not override: the transport owns framing.
_FORBIDDEN_REQUEST_HEADERS = frozenset({
    "host", "content-length", "transfer-encoding", "connection", "upgrade",
    "proxy-authorization", "proxy-authenticate", "te", "trailer",
})

WEB_MESSAGES: dict[str, str] = {
    "url_required": "Укажите URL",
    "content_required": "Укажите HTML- или JSON-содержимое либо URL",
    "url_invalid": "Некорректный URL: {url}",
    "url_scheme": "Поддерживаются только адреса http:// и https://",
    "url_credentials": "URL содержит логин или пароль; передайте их в заголовке Authorization",
    "url_private": "Запрос к локальному или внутреннему адресу запрещён: {host}",
    "url_metadata": "Запрос к адресу метаданных облака запрещён",
    "url_blocked": "URL не прошёл проверку безопасности: {reason}",
    "dns_error": "Не удалось разрешить имя хоста: {host}. {reason}",
    "nxdomain": (
        "Не удалось разрешить имя хоста «{host}»: домен не существует "
        "(публичный DNS-резолвер подтвердил NXDOMAIN)"
    ),
    "network_error": "Сетевая ошибка: {detail}",
    "timeout": "Истекло время ожидания ответа ({timeout} с)",
    "response_too_large": "Ответ больше допустимого размера ({limit} байт)",
    "body_too_large": "Содержимое больше допустимого размера ({limit} байт)",
    "method_invalid": "Метод должен быть GET или POST",
    "body_on_get": "Тело запроса допустимо только для метода POST",
    "headers_invalid": "Заголовки должны быть объектом со строковыми значениями",
    "header_forbidden": "Заголовок {header} нельзя задавать вручную",
    "json_invalid": "Тело запроса не является корректным JSON",
    "data_invalid": "Поле data должно быть объектом",
    "http_status": "Сервер вернул статус {status}",
    "redirect_loop": "Слишком много перенаправлений (больше {limit})",
    "redirect_invalid": "Перенаправление на недопустимый адрес",
    "download_path_required": "Укажите путь для сохранения файла",
    "download_path_invalid": "Недопустимый путь сохранения: {path}",
    "download_outside_workspace": "Путь сохранения вне рабочей папки Prism: {path}",
    "download_exists": "Файл уже существует: {path}; укажите overwrite=true, чтобы заменить его",
    "download_failed": "Не удалось сохранить файл: {detail}",
    "download_empty": "Сервер вернул пустой ответ; файл не создан",
    "filename_invalid": "Не удалось определить безопасное имя файла",
    "content_type_unsupported": "Неподдерживаемый тип содержимого: {content_type}",
    "html_parse_failed": "Не удалось разобрать HTML: {detail}",
    "json_parse_failed": "Не удалось разобрать JSON: {detail}",
    "json_path_not_found": "Путь {path} не найден в JSON",
    "json_path_invalid": "Некорректный путь JSON: {path}",
    "feed_parse_failed": "Не удалось разобрать ленту RSS/Atom: {detail}",
    "server_fetch_body_mangled": (
        "Серверный путь вернул преобразованный текст вместо исходного тела ленты "
        "(XML-пролог, CDATA или экранирование изменены конвертером); разбор RSS/Atom невозможен"
    ),
    "feed_empty": "В ленте не найдено ни одной записи",
    "approval_denied": "Пользователь запретил действие; ничего не отправлено",
    "approval_timeout": "Пользователь не ответил вовремя; действие отменено",
    "approval_not_delivered": "Подтверждение не доставлено; действие не выполнено",
    "approval_unavailable": "Действие заблокировано: подтверждение Prism недоступно",
    "unsupported_platform": "Инструмент доступен только в macOS",
}


class WebToolError(Exception):
    """A web-tool failure with a stable machine code and Russian message."""

    def __init__(self, code: str, _message: str | None = None, **params: Any) -> None:
        self.code = code
        self.params = params
        #: Structural failure class when the public ``code`` must stay generic:
        #: ``fetch`` reports every socket failure as ``network_error`` for
        #: compatibility, and records the honest class (``dns_error`` /
        #: ``tls_error`` / ``connection_refused`` / ``timeout``) here so
        #: :func:`transport_failure_reason` does not have to re-parse English
        #: exception text.
        self.transport_reason = ""
        #: Set by the transport-failure cache: the error is replayed without a
        #: fresh network attempt, so callers must not record it again.
        self.cached = False
        #: URL whose request actually failed (a redirect hop, not the start).
        self.request_url = ""
        self.explicit_message = _message
        super().__init__(_message if _message else web_error_text(code, **params))


#: Stable hosts probed only when a name fails to resolve.  They separate
#: "this one domain is blocked by the local resolver/filter" from "DNS is down
#: entirely", so the model does not report a tool bug for a local network rule.
DNS_ALTERNATIVE_HOSTS = ("example.org", "example.net", "iana.org")
_DNS_PROBE_TIMEOUT = 1.0

#: A DNS refusal on one's own machine has a second explanation that a local
#: filter-only message hides: an active VPN, local proxy or antivirus can
#: intercept DNS/TLS and fail one name while other names resolve.  The same
#: wording is shared with ``dns_lookup`` so both tools give the same advice.
VPN_DNS_INTERCEPTION_CAUSE = (
    "перехват DNS/TLS через VPN, прокси или антивирус; проверьте активное "
    "VPN-соединение и при необходимости отключите его для проверки"
)

#: First ``possible_causes`` entry when the control domains proved the resolver
#: alive and only the requested name failed.
DNS_DOMAIN_FILTER_CAUSE = (
    "локальный DNS/фильтр блокирует именно этот домен, другие домены работают"
)

#: First entry for a general refusal, where a filter rule is not proven.
DNS_GENERAL_CAUSE = (
    "локальный DNS/фильтр или DNS-сервер не разрешает домен "
    "(другие домены могут работать)"
)

#: Budget for the public DoH verdict.  Matches ``dns_lookup``'s per-query
#: timeout: the check runs only after a local failure, so a slow public answer
#: must not park the tool.
DNS_PUBLIC_VERDICT_TIMEOUT = 1.5

#: Neutral wording when the local resolver failed and the public DoH check
#: could not be made.  It names only the established fact, exactly like
#: ``dns_lookup``'s ``unresolved_unknown`` reason: a missing name and a local
#: block cannot be told apart, so neither is claimed.
DNS_UNVERIFIED_REASON = (
    "не разрешается локально; причину установить не удалось "
    "(публичная DoH-проверка недоступна)"
)

#: ``possible_causes`` for the unverified branch.  Deliberately free of any
#: "the filter blocks this domain" claim: without a public answer that would
#: be a guess.
DNS_UNVERIFIED_CAUSES = (
    "локальный DNS-сервер не разрешает домен, а публичную DoH-проверку "
    "выполнить не удалось",
    f"{VPN_DNS_INTERCEPTION_CAUSE}",
)

#: Filter-free fallback if the DNS tool's own list cannot be imported.  The
#: live list lives in :mod:`tools.prism_dns_tool` so both tools say the same
#: thing about a name the public resolver also called nonexistent.
_NXDOMAIN_CAUSES_FALLBACK = (
    "домен не зарегистрирован, удалён или ещё не делегирован "
    "(публичный DNS отвечает NXDOMAIN)",
    "опечатка или неверная зона в имени домена",
)


def dns_possible_causes(*, domain_filtered: bool = False) -> list[str]:
    """Possible causes of a ``dns_error``, most specific first.

    ``domain_filtered`` is set only when the control domains resolved, so the
    first entry may name a per-domain filter.  Every list also carries the
    VPN/proxy/antivirus interception alternative: on a machine with an active
    VPN it is indistinguishable from a DNS block without checking the tunnel.
    The list never changes the machine code or asserts one cause as fact.
    """
    first = DNS_DOMAIN_FILTER_CAUSE if domain_filtered else DNS_GENERAL_CAUSE
    return [first, VPN_DNS_INTERCEPTION_CAUSE]


def _default_dns_resolver(host: str) -> bool:
    try:
        socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        return True
    except (OSError, UnicodeError):
        return False


def _bounded_dns_probe(host: str, *, timeout: float = _DNS_PROBE_TIMEOUT) -> bool | None:
    """Resolve *host* off-thread; ``None`` when it did not answer in time."""
    answers: list[bool] = []
    thread = threading.Thread(
        target=lambda: answers.append(_default_dns_resolver(host)),
        daemon=True,
    )
    thread.start()
    thread.join(timeout)
    return answers[0] if answers else None


def dns_alternatives_report(
    host: str,
    *,
    resolver: Any | None = None,
) -> tuple[list[str], list[str], list[str]]:
    """Probe the fixed alternatives; return ``(resolved, failed, unknown)``.

    ``resolver`` is the test seam: a callable ``(host) -> bool`` replaces the
    real lookup, which keeps the message deterministic and offline in tests.
    """
    target = str(host or "").strip().casefold()
    resolved: list[str] = []
    failed: list[str] = []
    unknown: list[str] = []
    for candidate in DNS_ALTERNATIVE_HOSTS:
        if candidate.casefold() == target:
            continue
        if resolver is not None:
            answer: bool | None = bool(resolver(candidate))
        else:
            answer = _bounded_dns_probe(candidate)
        if answer is True:
            resolved.append(candidate)
        elif answer is False:
            failed.append(candidate)
        else:
            unknown.append(candidate)
    return resolved, failed, unknown


def dns_failure_reason(host: str, *, resolver: Any | None = None) -> str:
    """Explain a ``dns_error`` without blaming the tool.

    A local DNS resolver or content filter commonly refuses one domain while
    every other domain works.  The message names that likely cause, adds
    DNS/TLS interception by an active VPN, proxy or antivirus as a second
    possibility (check the VPN connection first), states whether the probed
    alternatives resolve, and lists each checked host with its result, so the
    model can retry a working alternative instead of reporting a bug.
    """
    resolved, failed, unknown = dns_alternatives_report(host, resolver=resolver)
    checks = [f"{name} — разрешается" for name in resolved]
    checks += [f"{name} — не разрешается" for name in failed]
    checks += [f"{name} — нет ответа" for name in unknown]
    if resolved:
        cause = (
            "Возможная причина: локальный DNS/фильтр не разрешает этот домен; другие домены работают; "
            "это не сбой инструмента. Другая возможная причина: "
            f"{VPN_DNS_INTERCEPTION_CAUSE}"
        )
    else:
        # The required diagnosis stays verbatim; the caution below keeps the
        # message honest when even the alternatives failed to answer.
        cause = (
            "Возможная причина: локальный DNS/фильтр не разрешает этот домен; другие домены работают; "
            "это не сбой инструмента. Проверенные альтернативы тоже не ответили — если это "
            "повторяется, возможна общая проблема DNS или сети. Другая возможная причина: "
            f"{VPN_DNS_INTERCEPTION_CAUSE}"
        )
    checked = ", ".join(checks) if checks else "нет доступных для проверки"
    return f"{cause}. Проверенные альтернативы: {checked}."


def dns_public_verdict(
    host: str, *, timeout: float = DNS_PUBLIC_VERDICT_TIMEOUT
) -> dict[str, Any]:
    """Classify a local DNS failure with ``dns_lookup``'s public DoH verdict.

    This delegates to :func:`tools.prism_dns_tool._public_nxdomain_verdict`,
    the single classifier ``dns_lookup`` already uses, so a missing name and a
    locally filtered name get the same verdict in both tools:

    * ``filtered`` — the public resolver returns addresses, so the name exists
      and only the local resolver/filter hides it;
    * ``nonexistent`` — every public query answered NXDOMAIN/NODATA;
    * ``unknown`` — the DoH check was unavailable or the name is intranet-only.

    An intranet name is never sent to a public resolver: it cannot exist there
    and the query would leak an internal hostname.  Any failure of the optional
    check degrades to ``unknown``, never to a guess.
    """
    name = str(host or "").strip().rstrip(".")
    unknown: dict[str, Any] = {"verdict": "unknown", "answers": {}, "outcomes": []}
    if not name:
        return unknown
    # A special-use/private name cannot be described by public DNS, and asking
    # would leak an internal hostname.  ``.invalid`` is deliberately not in this
    # set: it is the reserved TLD used to prove a name does not exist.
    if not is_public_dns_hostname(f"https://{name}"):
        return unknown
    try:
        from tools.prism_dns_tool import _is_intranet_name, _public_nxdomain_verdict

        if _is_intranet_name(name):
            return unknown
        verdict = _public_nxdomain_verdict(name, max(0.1, float(timeout)))
    except Exception:  # noqa: BLE001 — the optional check must not fail the tool
        return unknown
    return verdict if isinstance(verdict, dict) else unknown


def _public_resolver_name() -> str:
    try:
        from tools.prism_dns_tool import PUBLIC_RESOLVER_NAME

        return str(PUBLIC_RESOLVER_NAME)
    except Exception:  # noqa: BLE001 — label only, never worth failing for
        return "cloudflare-dns.com"


def dns_nxdomain_causes() -> list[str]:
    """``possible_causes`` for a name the public resolver confirmed missing.

    Reuses ``dns_lookup``'s list when available so both tools never drift into
    blaming a local filter for a name that simply does not exist.
    """
    try:
        from tools.prism_dns_tool import NXDOMAIN_POSSIBLE_CAUSES

        return list(NXDOMAIN_POSSIBLE_CAUSES)
    except Exception:  # noqa: BLE001 — stable fallback, still filter-free
        return list(_NXDOMAIN_CAUSES_FALLBACK)


def dns_local_failure(
    host: str, *, timeout: float = DNS_PUBLIC_VERDICT_TIMEOUT
) -> WebToolError:
    """Build the honest error for a local DNS refusal.

    A resolver can hide one existing domain while everything else resolves, but
    a name that simply does not exist produces the same local refusal.  The
    verdict therefore comes from the same public DoH classifier as
    ``dns_lookup``:

    * public NXDOMAIN/NODATA → ``code="nxdomain"`` and the "домен не
      существует" wording, with no filter claim anywhere in the payload;
    * public addresses while the local lookup failed → ``dns_error`` with
      ``domain_filtered=True`` and the existing local-filter text;
    * DoH unavailable → ``dns_error`` with neutral wording that claims neither
      cause.
    """
    name = str(host or "").strip().rstrip(".")
    verdict = dns_public_verdict(name, timeout=timeout)
    outcome = str(verdict.get("verdict") or "unknown")
    if outcome == "nonexistent":
        error = WebToolError("nxdomain", host=name, resolver=_public_resolver_name())
        # Structurally this is still a DNS failure; the code stays ``nxdomain``
        # so callers never mistake it for an unhealthy local transport.
        error.transport_reason = "dns_error"
        return error
    if outcome == "filtered":
        try:
            reason = dns_failure_reason(name)
        except Exception:  # noqa: BLE001 — the diagnosis must not fail the tool
            reason = (
                f"Возможная причина: {DNS_DOMAIN_FILTER_CAUSE}; "
                f"это не сбой инструмента. Другая возможная причина: "
                f"{VPN_DNS_INTERCEPTION_CAUSE}"
            )
        params: dict[str, Any] = {
            "host": name,
            "reason": reason,
            "domain_filtered": True,
        }
        answers = verdict.get("answers")
        if isinstance(answers, dict) and answers:
            params["public_resolver"] = {
                "name": _public_resolver_name(),
                "answers": {
                    str(record): list(values)
                    for record, values in answers.items()
                    if isinstance(values, (list, tuple)) and values
                },
            }
        return WebToolError("dns_error", **params)
    return WebToolError(
        "dns_error",
        host=name,
        reason=DNS_UNVERIFIED_REASON,
        possible_causes=list(DNS_UNVERIFIED_CAUSES),
    )


def web_error_text(code: str, **params: Any) -> str:
    """Render one Russian message; unknown codes degrade without English text."""
    if code == "dns_error" and not params.get("reason"):
        params["reason"] = dns_failure_reason(str(params.get("host") or ""))
    template = WEB_MESSAGES.get(code, "Не удалось выполнить веб-действие")
    try:
        return template.format(**params)
    except (KeyError, IndexError, ValueError):
        return template


def json_error(
    code: str,
    *,
    detail: str | None = None,
    message: str | None = None,
    **extra: Any,
) -> str:
    """Serialize the one error shape every Prism web tool returns.

    ``message`` overrides the template rendering for errors replayed from the
    transport cache: their text was produced when the real failure happened and
    must not trigger a fresh DNS diagnosis (or lose the original detail).
    """
    params = dict(extra)
    if detail:
        params.setdefault("detail", detail)
    text = message or web_error_text(code, **params)
    payload: dict[str, Any] = {"error": text, "code": code, **extra}
    if code == "dns_error":
        # A stable code is not a diagnosis: name the VPN/proxy/antivirus
        # interception alternative next to the local DNS/filter cause so a
        # model on a VPN does not send the user to inspect a DNS block list.
        payload.setdefault(
            "possible_causes",
            dns_possible_causes(domain_filtered=extra.get("domain_filtered") is True),
        )
    elif code == "nxdomain":
        # The public resolver confirmed the name does not exist.  Never let a
        # filter explanation leak into this answer: it is not a local block.
        payload.setdefault("domain_filtered", False)
        payload.setdefault("possible_causes", dns_nxdomain_causes())
    return json.dumps(payload, ensure_ascii=False)


def error_from_exception(exc: BaseException, fallback: str = "network_error") -> str:
    """Turn a transport/parse exception into the JSON error shape."""
    if isinstance(exc, WebToolError):
        if exc.explicit_message:
            # Replayed failures keep the message produced when the real failure
            # happened, but their structured fields (host, domain_filtered,
            # public_resolver, possible_causes) must survive the replay too.
            return json_error(exc.code, message=exc.explicit_message, **exc.params)
        return json_error(exc.code, **exc.params)
    return json_error(fallback, detail=str(exc) or exc.__class__.__name__)


def local_error_payload(exc: BaseException | None) -> dict[str, Any]:
    """``{code, message}`` explaining why the local path did not complete.

    The server fallback used to replace the local error with a silent success,
    so a model could not tell a blocked DNS/TLS handshake from a page that was
    simply fetched remotely.  Every ``source="server_fetch"`` response now
    carries this shape next to ``source_url``.  A DNS error that the public
    resolver classified as a local filter also carries ``domain_filtered=true``
    so the nested shape is distinguishable from a generic ``dns_error``.
    """
    if exc is None:
        return dict(NOT_ATTEMPTED_LOCAL_ERROR)
    if isinstance(exc, WebToolError):
        payload: dict[str, Any] = {"code": exc.code, "message": str(exc)}
        if exc.params.get("domain_filtered") is True:
            payload["domain_filtered"] = True
        return payload
    return {"code": "network_error", "message": str(exc) or exc.__class__.__name__}


def with_local_error(fetched: Fetched | None, exc: BaseException | None) -> Fetched | None:
    """Return *fetched* with the local failure recorded when it came from the server.

    Callers that invoke :func:`server_fetch` directly (downloads, status checks,
    server-first crawls) know the local error themselves; this keeps the
    ``local_error`` guarantee at the emission point even when a test or plugin
    substitutes a server transport that does not set it.  The structural class
    travels on ``transport_reason`` so ``degradation.reason`` survives the
    ``{code, message}`` flattening.
    """
    if fetched is None or not fetched.from_server:
        return fetched
    return replace(
        fetched,
        local_error=local_error_payload(exc),
        transport_reason=transport_failure_reason(exc) or fetched.transport_reason,
    )


def approval_error(blocked: str) -> str:
    """Map the Prism approval refusal text to a code + Russian message."""
    text = str(blocked or "")
    if "запретил" in text or "denied" in text.lower():
        return json_error("approval_denied")
    if "не ответил" in text or "timed out" in text.lower():
        return json_error("approval_timeout")
    if "не доставлено" in text:
        return json_error("approval_not_delivered")
    return json_error("approval_unavailable")


def _reject_embedded_credentials(url: str) -> None:
    try:
        parts = urlsplit(url)
    except ValueError as exc:
        raise WebToolError("url_invalid", url=url) from exc
    if parts.username or parts.password:
        raise WebToolError("url_credentials")


def normalize_url(url: str) -> str:
    """Trim, add ``https://`` to a bare host, IDNA-encode, and reject credentials."""
    raw = str(url or "").strip()
    if not raw:
        raise WebToolError("url_required")
    if "://" not in raw:
        raw = "https://" + raw
    normalized = normalize_url_for_request(raw).strip()
    _reject_embedded_credentials(normalized)
    parts = urlsplit(normalized)
    if parts.scheme.lower() not in {"http", "https"}:
        raise WebToolError("url_scheme")
    if not parts.hostname:
        raise WebToolError("url_invalid", url=raw)
    try:
        parts.port
    except ValueError as exc:
        raise WebToolError("url_invalid", url=raw) from exc
    return normalized


def url_host(url: str) -> str:
    try:
        return urlsplit(url).hostname or ""
    except ValueError:
        return ""


# ── short-lived local-transport failure cache ───────────────────────────────
#
# A broken local resolver, trust store or egress proxy fails the same way for
# every request to a host.  Re-paying that failure (30 s on some resolvers)
# before every GET is pure latency: the server path is the only one that can
# answer.  The cache is deliberately tiny and short-lived, and it is *not* a
# general "host is down" claim: only DNS/TLS/peer-closed failures qualify, and
# only public DNS names are keyed (IP literals and localhost never are).

#: host -> (expires_at on the monotonic clock, entry mapping)
_TRANSPORT_FAILURES: dict[str, tuple[float, dict[str, Any]]] = {}
_TRANSPORT_FAILURES_LOCK = threading.Lock()
_TRANSPORT_FAILURES_LIMIT = 256

_TLS_MARKERS = (
    "ssl", "tls", "certificate", "cert verify", "certificate_verify_failed",
    "handshake", "wrong version number", "unknown ca", "self-signed",
)
_PEER_MARKERS = (
    "peer closed", "connection reset", "connection aborted", "server disconnected",
    "remote protocol error", "broken pipe", "unexpected eof", "eof occurred",
    "connection closed", "closed connection",
)
_DNS_MARKERS = (
    "nodename nor servname", "name or service not known", "name resolution",
    "getaddrinfo", "gaierror", "temporary failure in name resolution",
)
#: A host that resolves but has nothing listening on the port.  Kept separate
#: from ``network_error``: retrying it through the server path is pointless, and
#: the user needs to see "port closed", not "network failure".
_REFUSED_MARKERS = (
    "connection refused", "econnrefused", "connect call failed",
    "errno 61", "errno 111", "winerror 10061",
)
_TIMEOUT_MARKERS = (
    "timed out", "timeout", "time out", "read timeout", "connect timeout",
)
#: POSIX/macOS/Windows errno values for ECONNREFUSED.
_REFUSED_ERRNOS = frozenset({61, 111, 10061})


def _exception_chain(exc: BaseException | None) -> list[BaseException]:
    """*exc* plus its ``__cause__``/``__context__`` chain, cycle-safe."""
    chain: list[BaseException] = []
    seen: set[int] = set()
    current = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        chain.append(current)
        current = current.__cause__ or current.__context__
    return chain


def classify_transport_exception(exc: BaseException | None) -> str:
    """Classify a raw transport exception as one of :data:`TRANSPORT_FAILURE_CLASSES`.

    httpx wraps everything in ``ConnectError``/``ReadError`` with an English
    message, so the class is read from the exception chain first (``gaierror``,
    ``SSLError``, ``ConnectionRefusedError``, ``TimeoutError``, ``errno``) and
    only then from the message markers.  ``network_error`` is the honest
    fallback for a failure none of the classes describe.

    This is the single mapping shared by every web tool: ``fetch`` records the
    result on ``WebToolError.transport_reason`` and
    :func:`transport_failure_reason` replays it, so ``degradation.reason`` is
    the same whether the tool is ``web_crawl``, ``web_paginate`` or
    ``web_request``.
    """
    if exc is None:
        return "network_error"
    if isinstance(exc, WebToolError):
        return transport_failure_reason(exc) or str(exc.code or "") or "network_error"
    import ssl

    chain = _exception_chain(exc)
    for item in chain:
        if isinstance(item, socket.gaierror):
            return "dns_error"
        errno = getattr(item, "errno", None)
        if isinstance(errno, int) and errno in _REFUSED_ERRNOS:
            return "connection_refused"
        if isinstance(item, (ssl.SSLError, ssl.CertificateError)):
            return "tls_error"
        if isinstance(item, (TimeoutError, socket.timeout)):
            return "timeout"
    text = " ".join(str(item) for item in chain).casefold()
    if any(marker in text for marker in _DNS_MARKERS):
        return "dns_error"
    if any(marker in text for marker in _REFUSED_MARKERS):
        return "connection_refused"
    if any(marker in text for marker in _PEER_MARKERS):
        return "peer_closed"
    if any(marker in text for marker in _TLS_MARKERS):
        return "tls_error"
    if any(marker in text for marker in _TIMEOUT_MARKERS):
        return "timeout"
    return "network_error"


def transport_failure_reason(error_or_code: Any, message: str = "") -> str | None:
    """Classify a failure as ``dns_error`` / ``tls_error`` / ``connection_refused`` /
    ``peer_closed`` / ``timeout``.

    The HTTP layer reports every socket/TLS problem as ``network_error`` with a
    detail string.  The cache only cares whether the failure is host-level and
    repeatable, so the detail is classified here instead of changing the
    public error code (which existing tool payloads already quote).  A
    :class:`WebToolError` that already carries ``transport_reason`` (set by
    :func:`fetch` from :func:`classify_transport_exception`) is replayed
    verbatim, so the structural class wins over English message markers.
    """
    if hasattr(error_or_code, "code"):
        code = str(getattr(error_or_code, "code") or "")
        message = str(error_or_code)
        preclassified = str(getattr(error_or_code, "transport_reason", "") or "")
        if preclassified in TRANSPORT_FAILURE_CLASSES:
            return preclassified
    else:
        code = str(error_or_code or "")
    lowered_code = code.casefold()
    text = f"{lowered_code} {message}".casefold()
    if lowered_code == "dns_error" or any(marker in text for marker in _DNS_MARKERS):
        return "dns_error"
    if lowered_code == "connection_refused" or any(
        marker in text for marker in _REFUSED_MARKERS
    ):
        return "connection_refused"
    # Peer markers win over TLS ones: a peer closing the connection during a
    # TLS handshake is a peer failure, not a certificate rejection.
    if lowered_code in {"peer_closed", "peer_closed_connection"} or any(
        marker in text for marker in _PEER_MARKERS
    ):
        return "peer_closed"
    if lowered_code in {"tls_error", "ssl_error"} or any(marker in text for marker in _TLS_MARKERS):
        return "tls_error"
    if lowered_code == "timeout" or any(marker in text for marker in _TIMEOUT_MARKERS):
        return "timeout"
    return None


def _transport_cache_now() -> float:
    """Monotonic clock seam; tests advance it instead of sleeping."""
    return time.monotonic()


def transport_cache_host(url: str) -> str | None:
    """Cache key for *url*, or ``None`` when the cache must not apply.

    Only public DNS names are eligible.  IP literals, ``localhost`` and other
    single-label/private names remain entirely local: a cached failure must
    never stop an on-box service from being reached.
    """
    host = url_host(url).strip().casefold().rstrip(".")
    if not host or host == "localhost" or host.endswith(".localhost"):
        return None
    if not is_public_dns_hostname(url):
        return None
    return host


def remember_local_transport_failure(
    url: str, exc: BaseException, *, reason: str | None = None
) -> str | None:
    """Mark *url*'s host as locally unreachable; return the stored reason.

    Returns ``None`` (and stores nothing) for timeouts, connection refusals,
    HTTP errors and any non-public host.  A confirmed ``nxdomain`` is also
    excluded: the name does not exist, so this is not an unhealthy local
    transport and the 60-second server-first shortcut would be wrong.  The
    window starts now and is never extended by later cached hits, so a host is
    retried locally at most once per minute.
    """
    host = transport_cache_host(url)
    if not host:
        return None
    if str(getattr(exc, "code", "") or "") == "nxdomain":
        return None
    normalized = reason or transport_failure_reason(exc)
    if normalized == "nxdomain" or normalized not in TRANSPORT_CACHE_REASONS:
        return None
    entry: dict[str, Any] = {
        "host": host,
        "url": str(url),
        "code": str(getattr(exc, "code", "") or "network_error"),
        "message": str(exc),
        "reason": normalized,
        "params": dict(getattr(exc, "params", {}) or {}),
    }
    now = _transport_cache_now()
    with _TRANSPORT_FAILURES_LOCK:
        for key in [name for name, (expires, _) in _TRANSPORT_FAILURES.items() if expires <= now]:
            _TRANSPORT_FAILURES.pop(key, None)
        _TRANSPORT_FAILURES[host] = (now + TRANSPORT_CACHE_TTL, entry)
        while len(_TRANSPORT_FAILURES) > _TRANSPORT_FAILURES_LIMIT:
            _TRANSPORT_FAILURES.pop(next(iter(_TRANSPORT_FAILURES)))
    return normalized


def cached_local_failure(url: str) -> dict[str, Any] | None:
    """The cached failure for *url*'s host, or ``None`` when absent/expired."""
    host = transport_cache_host(url)
    if not host:
        return None
    now = _transport_cache_now()
    with _TRANSPORT_FAILURES_LOCK:
        stored = _TRANSPORT_FAILURES.get(host)
        if stored is None:
            return None
        expires, entry = stored
        if expires <= now:
            _TRANSPORT_FAILURES.pop(host, None)
            return None
        payload = dict(entry)
        payload["age_s"] = round(max(0.0, TRANSPORT_CACHE_TTL - (expires - now)), 3)
        payload["cached"] = True
        return payload


def cached_failure_error(entry: Mapping[str, Any]) -> WebToolError:
    """Replay a cached failure as a :class:`WebToolError` without any I/O."""
    code = str(entry.get("code") or "network_error")
    message = str(entry.get("message") or "") or None
    error = WebToolError(code, _message=message, **dict(entry.get("params") or {}))
    error.cached = True
    error.request_url = str(entry.get("url") or "")
    return error


def clear_transport_cache() -> None:
    """Drop every cached host (tests and explicit transport resets)."""
    with _TRANSPORT_FAILURES_LOCK:
        _TRANSPORT_FAILURES.clear()


def _origin(url: str) -> tuple[str, str, int | None]:
    """(scheme, host, port) for redirect credential scoping; best-effort."""
    try:
        parts = urlsplit(url)
        try:
            port = parts.port
        except ValueError:
            port = None
        return (parts.scheme.lower(), (parts.hostname or "").lower(), port)
    except ValueError:
        return ("", "", None)


def _drop_cross_origin_credentials(headers: dict[str, str], previous: str, target: str) -> None:
    """Never forward caller credentials to a different origin on redirect."""
    if _origin(previous) == _origin(target):
        return
    for name in [key for key in headers if key.lower() in {"authorization", "cookie", "proxy-authorization", "x-api-key"}]:
        headers.pop(name, None)


def dns_probe_error(host: str, *, reason: str = "") -> WebToolError:
    """A ``dns_error`` built without the control-domain diagnosis.

    :func:`dns_failure_reason` resolves three fixed hosts to tell a per-domain
    filter from a dead resolver.  That is worth three seconds on a user-facing
    error, but not inside a bounded probe that only needs the class: the probe
    would spend its whole window building a message and look like a timeout.
    ``reason`` overrides the default text (a probe stall says so explicitly).
    """
    text = reason or f"Локальный DNS не разрешает имя хоста: {host or 'неизвестен'}"
    return WebToolError("dns_error", _message=text, host=host)


def ensure_safe_url(url: str) -> None:
    """Pre-flight SSRF check; raises :class:`WebToolError` when refused."""
    from tools.url_safety import url_safety_verdict

    allowed, reason = url_safety_verdict(url)
    if allowed:
        return
    host = url_host(url)
    if reason == "metadata":
        raise WebToolError("url_metadata")
    if reason == "private":
        raise WebToolError("url_private", host=host)
    if reason == "dns_error":
        # A local NXDOMAIN and a local filter look identical here.  Ask the
        # same public classifier dns_lookup uses: a confirmed missing name is
        # ``nxdomain`` (never a filter claim), a live public answer keeps the
        # existing dns_error/domain_filtered wording, and an unavailable DoH
        # check stays neutral.
        raise dns_local_failure(host)
    if reason == "unsupported_scheme":
        raise WebToolError("url_scheme")
    if reason == "invalid_url":
        raise WebToolError("url_invalid", url=url)
    raise WebToolError("url_blocked", reason=reason)


def build_client(**kwargs: Any) -> Any:
    """SSRF-safe httpx client. Tests monkeypatch this seam with MockTransport."""
    from tools.url_safety import create_ssrf_safe_client

    return create_ssrf_safe_client(**kwargs)


def sanitize_request_headers(headers: Mapping[str, Any] | None) -> dict[str, str]:
    """Validate caller headers; framing/proxy headers are refused by name."""
    if headers is None:
        return {}
    if not isinstance(headers, Mapping):
        raise WebToolError("headers_invalid")
    cleaned: dict[str, str] = {}
    for raw_name, raw_value in headers.items():
        name = str(raw_name).strip()
        if not name:
            continue
        lowered = name.lower()
        if lowered in _FORBIDDEN_REQUEST_HEADERS:
            raise WebToolError("header_forbidden", header=name)
        if not isinstance(raw_value, (str, int, float)) or isinstance(raw_value, bool):
            raise WebToolError("headers_invalid")
        cleaned[name] = str(raw_value)
    return cleaned


def safe_response_headers(headers: Mapping[str, str]) -> dict[str, str]:
    """Only the allow-listed response headers; cookies never leave this module."""
    return {
        str(name).lower(): str(value)
        for name, value in headers.items()
        if str(name).lower() in _SAFE_RESPONSE_HEADERS
    }


@dataclass
class Fetched:
    """One completed HTTP exchange with its body capped at ``max_bytes``."""

    status: int
    headers: dict[str, str]
    body: bytes
    final_url: str
    redirects: list[str] = field(default_factory=list)
    elapsed_ms: int = 0
    truncated: bool = False
    transport: str = LOCAL_FETCH
    #: Why the local attempt failed (``{"code", "message"}``, plus
    #: ``domain_filtered=true`` for a classified local filter) when this body
    #: came from ``server_fetch``; ``None`` for a local response.
    local_error: dict[str, Any] | None = None
    #: ``"local_failed"`` when the local attempt was skipped because this host
    #: failed at DNS/TLS/peer level within :data:`TRANSPORT_CACHE_TTL`; empty
    #: for a fresh local failure and for a purely local response.
    transport_cache: str = ""
    #: Page title reported by the extract backend; empty for a local fetch and
    #: for providers that return no title.  A markdown body has no ``<title>``,
    #: so callers use this instead of losing the title on the server path.
    title: str = ""
    #: Structural class of the failure that forced ``server_fetch``
    #: (``dns_error`` / ``tls_error`` / ``connection_refused`` / ``timeout``).
    #: ``local_error`` stays ``{code, message}`` for compatibility; this field
    #: keeps the class httpx hides behind a generic ``ConnectError`` so every
    #: tool's ``degradation.reason`` is the same for the same failure.
    transport_reason: str = ""
    #: True when ``body`` is the origin representation (raw mode), not an
    #: extractor's markdown/HTML rendering.
    raw: bool = False
    #: ``origin`` / ``guessed`` / ``converted`` — see :data:`CONTENT_TYPE_ORIGIN`.
    #: Empty for a local response, whose headers are authoritative by definition.
    content_type_source: str = ""
    #: True when a server body is a converted rendering rather than the origin
    #: bytes.  ``web_feed`` reports ``server_fetch_body_mangled`` instead of
    #: blaming a valid feed for the converter's syntax.
    body_mangled: bool = False

    @property
    def from_server(self) -> bool:
        return self.transport == SERVER_FETCH

    @property
    def content_type(self) -> str:
        return self.headers.get("content-type", "")

    @property
    def charset(self) -> str:
        match = re.search(r"charset=([\w.-]+)", self.content_type, re.IGNORECASE)
        return match.group(1) if match else "utf-8"

    def text(self) -> str:
        """Decode the body; undecodable bytes use replacement, never raise."""
        try:
            return self.body.decode(self.charset, errors="replace")
        except LookupError:
            return self.body.decode("utf-8", errors="replace")


def degradation_fields(fetched: Fetched) -> dict[str, Any]:
    """Transport-degradation block for a tool payload.

    Present only for a response that came from ``server_fetch``.  ``reason`` is
    the normalized failure class (``dns_error`` / ``tls_error`` /
    ``peer_closed`` / ``timeout`` / ``network_error``), and ``cached`` says the
    local attempt was skipped because the host is in the 60-second cache rather
    than failing during this call.  Returns ``{}`` for a local response so
    callers can ``payload.update(degradation_fields(fetched))`` unconditionally.
    """
    if not fetched.from_server:
        return {}
    error = dict(fetched.local_error or NOT_ATTEMPTED_LOCAL_ERROR)
    code = str(error.get("code") or "")
    local_failed = bool(code and code != NOT_ATTEMPTED_LOCAL_ERROR["code"])
    reason = "not_attempted"
    if local_failed:
        reason = (
            fetched.transport_reason
            or transport_failure_reason(code, str(error.get("message") or ""))
            or code
            or "network_error"
        )
    return {
        "degradation": {
            "local_failed": local_failed,
            "reason": reason,
            "cached": fetched.transport_cache == LOCAL_FAILED,
        }
    }


def _normalize_max_bytes(value: Any, default: int, maximum: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(1, min(maximum, number))


def _timeout_value(value: Any) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return DEFAULT_TIMEOUT
    if not number > 0:
        return DEFAULT_TIMEOUT
    return min(MAX_TIMEOUT, number)


def _read_capped(response: Any, max_bytes: int, sink: Any = None) -> tuple[bytes, bool]:
    chunks: list[bytes] = []
    total = 0
    truncated = False
    for chunk in response.iter_bytes():
        if not chunk:
            continue
        remaining = max_bytes - total
        if len(chunk) >= remaining:
            piece = chunk[:remaining]
            if sink is not None:
                sink(piece)
            else:
                chunks.append(piece)
            total += remaining
            truncated = True
            break
        if sink is not None:
            sink(chunk)
        else:
            chunks.append(chunk)
        total += len(chunk)
    return (b"" if sink is not None else b"".join(chunks)), truncated


def _redirect_method(status: int, method: str) -> str:
    """301/302/303 turn a POST into a GET; 307/308 preserve the request."""
    return "GET" if status in {301, 302, 303} and method == "POST" else method


def fetch(
    url: str,
    *,
    method: str = "GET",
    headers: Mapping[str, Any] | None = None,
    params: Mapping[str, Any] | None = None,
    json_body: Any = None,
    form: Mapping[str, Any] | None = None,
    timeout: Any = DEFAULT_TIMEOUT,
    max_bytes: Any = DEFAULT_MAX_BYTES,
    max_redirects: int = MAX_REDIRECTS,
    allow_redirects: bool = True,
    sink: Any = None,
) -> Fetched:
    """Perform one SSRF-checked request, following redirects manually.

    A redirect is a fresh URL: it is re-validated before every hop, so an
    internal address cannot be reached through a public redirector.
    """
    import httpx

    method = str(method or "GET").strip().upper()
    if method not in {"GET", "POST", "HEAD"}:
        raise WebToolError("method_invalid")
    target = normalize_url(url)
    request_headers = sanitize_request_headers(headers)
    request_headers.setdefault("User-Agent", user_agent())
    request_headers.setdefault("Accept", "*/*")
    cap = _normalize_max_bytes(max_bytes, DEFAULT_MAX_BYTES, MAX_DOWNLOAD_BYTES)
    wait = _timeout_value(timeout)
    redirects: list[str] = []
    started = time.monotonic()

    current = target
    current_method = method
    current_json = json_body
    current_form = form
    for hop in range(max(0, int(max_redirects)) + 1):
        ensure_safe_url(current)
        if current != target:
            redirects.append(current)
        try:
            with build_client(timeout=wait, follow_redirects=False) as client:
                request_kwargs: dict[str, Any] = {
                    "headers": request_headers,
                    "params": params if hop == 0 else None,
                }
                if current_method == "POST":
                    if current_json is not None:
                        request_kwargs["json"] = current_json
                    elif current_form is not None:
                        request_kwargs["data"] = current_form
                with client.stream(current_method, current, **request_kwargs) as response:
                    response_headers = {str(k).lower(): str(v) for k, v in response.headers.items()}
                    if allow_redirects and response.is_redirect:
                        location = response_headers.get("location")
                        if not location:
                            raise WebToolError("redirect_invalid")
                        nxt = urljoin(current, location)
                        nxt = normalize_url(nxt)
                        _drop_cross_origin_credentials(request_headers, current, nxt)
                        current_method = _redirect_method(response.status_code, current_method)
                        if current_method == "GET":
                            current_json, current_form = None, None
                        current = nxt
                        continue
                    body, truncated = _read_capped(response, cap, sink)
                    return Fetched(
                        status=response.status_code,
                        headers=response_headers,
                        body=body,
                        final_url=str(response.url),
                        redirects=redirects,
                        elapsed_ms=int((time.monotonic() - started) * 1000),
                        truncated=truncated,
                    )
        except WebToolError:
            raise
        except httpx.TimeoutException as exc:
            error = WebToolError("timeout", timeout=f"{wait:g}")
            error.transport_reason = "timeout"
            error.request_url = current
            raise error from exc
        except httpx.InvalidURL as exc:
            error = WebToolError("url_invalid", url=current)
            error.request_url = current
            raise error from exc
        except Exception as exc:  # httpx.ConnectError, SSRFConnectionBlocked, OSError
            name = exc.__class__.__name__
            if name == "SSRFConnectionBlocked":
                host = url_host(current)
                error = WebToolError("url_private", host=host)
            else:
                error = WebToolError("network_error", detail=str(exc) or name)
                # The public code stays ``network_error`` (existing payloads
                # quote it), but the honest class — dns/tls/refused/timeout —
                # travels with the error so every tool's ``degradation.reason``
                # is the same for the same failure.
                error.transport_reason = classify_transport_exception(exc)
            error.request_url = current
            raise error from exc
    raise WebToolError("redirect_loop", limit=max_redirects)


def _url_with_params(url: str, params: Mapping[str, Any] | None) -> str:
    """Merge *params* into *url*'s query string (server path has no params arg)."""
    if not params:
        return url
    parts = urlsplit(url)
    merged = list(parse_qsl(parts.query, keep_blank_values=True))
    merged.extend((str(key), str(value)) for key, value in params.items() if value is not None)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(merged), parts.fragment))


def _guess_content_type(text: str) -> str:
    """Best-effort MIME for a server-extracted body (web_extract returns no headers)."""
    head = (text or "").lstrip("\ufeff \t\r\n")[:512].casefold()
    if head.startswith("{") or head.startswith("["):
        return "application/json; charset=utf-8"
    if head.startswith("<?xml") or "<rss" in head or "<feed" in head or "<rdf:rdf" in head:
        return "application/xml; charset=utf-8"
    if head.startswith("<!doctype html") or "<html" in head:
        return "text/html; charset=utf-8"
    return "text/plain; charset=utf-8"


def _strip_code_fence(text: str) -> str:
    """A provider sometimes wraps JSON/XML in a ``` fence; unwrap one whole-document fence."""
    stripped = text.strip()
    if not stripped.startswith("```"):
        return text
    lines = stripped.splitlines()
    if len(lines) < 2:
        return text
    body = lines[1:]
    if body and body[-1].strip().startswith("```"):
        body = body[:-1]
    return "\n".join(body).strip()


def _run_awaitable(factory: Any, timeout: float) -> Any:
    """Run an awaitable factory with a hard timeout, even inside a live event loop."""
    async def _bounded() -> Any:
        return await asyncio.wait_for(factory(), timeout=timeout)

    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(_bounded())

    # Sync tool code can be invoked from a thread that owns a running loop.
    # Run the coroutine on a private loop in a worker thread instead of
    # nesting ``asyncio.run``.
    outcome: dict[str, Any] = {}

    def _worker() -> None:
        try:
            outcome["value"] = asyncio.run(_bounded())
        except BaseException as exc:  # noqa: BLE001 — re-raised below
            outcome["error"] = exc

    thread = threading.Thread(target=_worker, daemon=True)
    thread.start()
    thread.join()
    if "error" in outcome:
        raise outcome["error"]
    return outcome.get("value")


async def _extract_entry_without_local_dns(
    url: str, *, format: str, cachebust: bool = True
) -> dict[str, Any] | None:
    """One ``web_extract`` entry for a public host whose local DNS is unusable.

    ``web_extract_tool`` always resolves the requested hostname first, as an
    SSRF pre-flight.  On a filtered or blackholed resolver that lookup spends
    the resolver timeout (tens of seconds) only to reach the verdict the caller
    already knows: ``dns_error`` for a public name, which the extract path
    deliberately allows and hands to the provider.  This runs the same provider
    dispatch — secret-URL refusal, website policy, cache, keyless rescue — with
    that redundant lookup skipped.  It is used only when the caller proved the
    local resolver cannot answer and the name is a public DNS hostname; every
    other failure keeps the ordinary path.
    """
    from tools.web_tools import _ensure_web_plugins_loaded, _get_extract_backend
    from tools.web_tools_extract import (
        _extract_safe_urls,
        _resolve_extract_provider,
        _validate_extract_urls,
    )

    normalized, _indices, _invalid, blocked = _validate_extract_urls([url])
    if blocked or not normalized:
        return None
    _ensure_web_plugins_loaded()
    provider, error_json = _resolve_extract_provider(_get_extract_backend())
    if error_json is not None or provider is None:
        return None
    results = await _extract_safe_urls(provider, normalized, format, cachebust=cachebust)
    if not results or not isinstance(results[0], dict):
        return None
    return results[0]


def _entry_metadata(entry: Mapping[str, Any]) -> Mapping[str, Any]:
    """The provider entry's ``metadata`` mapping, or an empty one."""
    metadata = entry.get("metadata")
    return metadata if isinstance(metadata, Mapping) else {}


def _entry_text(entry: Mapping[str, Any], *names: str) -> str:
    """First non-empty string/int field from the entry or its metadata."""
    metadata = _entry_metadata(entry)
    for source in (entry, metadata):
        for name in names:
            value = source.get(name)
            if isinstance(value, str) and value.strip():
                return value.strip()
            if isinstance(value, int) and not isinstance(value, bool):
                return str(value)
    return ""


def _entry_status(entry: Mapping[str, Any], default: int = 200) -> int:
    """Origin HTTP status reported by a raw-capable extractor, else *default*."""
    for name in ("status", "status_code", "statusCode", "http_status"):
        value = _entry_text(entry, name)
        if not value:
            continue
        try:
            code = int(value)
        except ValueError:
            continue
        if 100 <= code <= 599:
            return code
    return default


def _entry_content(entry: Mapping[str, Any], *, raw: bool) -> str:
    """Body text from a provider entry; raw mode prefers ``raw_content``."""
    keys = ("raw_content", "content") if raw else ("content", "raw_content")
    for key in keys:
        value = entry.get(key)
        if isinstance(value, str) and value.strip():
            return value
    return ""


def _server_body_is_mangled(content: str, explicit_type: str) -> bool:
    """True when a server body carries extractor artifacts instead of origin bytes.

    The markdown converter escapes ``[``/``]`` (``\\[CDATA\\[``), rendered HTML
    starts with a heading/list marker, and Firecrawl's ``html`` format wraps an
    XML feed in ``<html><body>``.  Those artifacts are decisive even when the
    entry also reports the origin content type: Firecrawl's metadata carries
    ``contentType: text/xml`` while its ``markdown`` field is still converted.
    An explicit type only suppresses the gentler "does not look raw" heuristic.
    """
    text = (content or "").lstrip()
    if not text:
        return False
    if "\\[" in text or "\\]" in text:
        return True
    if text.startswith(("# ", "## ", "### ", "- ", "* ", "> ")):
        return True
    head = text[:512].lower()
    # Firecrawl's ``html`` format wraps an XML feed as
    # ``<!--?xml ...--><html><body><rss ...>``; a genuine HTML page does not
    # carry an RSS/Atom root inside its first 512 characters.
    if "<html" in head and any(tag in head for tag in ("<rss", "<feed", "<rdf")):
        return True
    return False


def _has_local_failure(local_error: Mapping[str, Any] | None) -> bool:
    """True when *local_error* names a real failure, not the honest placeholder."""
    code = str((local_error or {}).get("code") or "")
    return bool(code) and code != NOT_ATTEMPTED_LOCAL_ERROR["code"]


def _raw_transport_url_allowed(url: str) -> bool:
    """Apply the same public-URL, secret and website-policy gates as web_extract.

    A local DNS refusal is not an SSRF verdict: the remote provider resolves the
    name itself and the raw route must remain usable exactly when the local
    resolver cannot answer.  Private/loopback/metadata targets stay refused.
    """
    try:
        ensure_safe_url(url)
    except WebToolError as exc:
        if exc.code != "dns_error":
            return False
    except Exception:  # noqa: BLE001 — a broken gate fails closed
        return False
    try:
        from tools.web_tools_extract import _validate_extract_urls

        normalized, _indices, invalid, blocked = _validate_extract_urls([url])
        if blocked or invalid or not normalized:
            return False
    except Exception:  # noqa: BLE001 — optional in stripped runtimes
        pass
    try:
        from tools.website_policy import check_website_access

        if check_website_access(url) is not None:
            return False
    except Exception:  # noqa: BLE001 — policy errors fail open like dispatch
        pass
    return True


def _server_raw_transport(url: str, *, timeout: float) -> dict[str, Any] | None:
    """Fetch the origin body through Firecrawl's ``rawHtml`` server route.

    Extract providers answer with markdown or a re-serialized HTML document;
    for RSS/Atom (and any XML/JSON API) that destroys the payload.  Firecrawl's
    ``rawHtml`` format is the one server-side route that returns the response
    bytes unchanged and reports the origin ``statusCode``/``contentType``.
    The keyless client is used because the configured gateway may be absent
    exactly when a local TLS/DNS failure forced this fallback.
    """
    if not _raw_transport_url_allowed(url):
        return None
    try:
        from plugins.web.firecrawl.provider import _KeylessFirecrawlClient
    except Exception:  # noqa: BLE001 — Firecrawl plugin optional
        return None

    def _scrape() -> dict[str, Any] | None:
        payload = _KeylessFirecrawlClient().scrape(url=url, formats=["rawHtml"])
        data = payload.get("data") if isinstance(payload, Mapping) else None
        if not isinstance(data, Mapping):
            data = payload if isinstance(payload, Mapping) and payload.get("rawHtml") else None
        if not isinstance(data, Mapping):
            return None
        content = data.get("rawHtml")
        if not isinstance(content, str) or not content.strip():
            return None
        metadata = data.get("metadata") if isinstance(data.get("metadata"), Mapping) else {}
        content_type = str(
            metadata.get("contentType") or metadata.get("content_type") or ""
        ).strip()
        status: Any = metadata.get("statusCode") or metadata.get("status_code") or 200
        try:
            status_code = int(status)
        except (TypeError, ValueError):
            status_code = 200
        final_url = str(metadata.get("url") or metadata.get("sourceURL") or url)
        return {
            "content": content,
            "content_type": content_type,
            "status": status_code if 100 <= status_code <= 599 else 200,
            "final_url": final_url,
            "title": str(metadata.get("title") or ""),
        }

    try:
        return _run_awaitable(lambda: asyncio.to_thread(_scrape), timeout=timeout)
    except Exception:  # noqa: BLE001 — no raw body: the caller keeps the converted one
        return None


def server_fetch(
    url: str,
    *,
    timeout: Any = DEFAULT_TIMEOUT,
    max_bytes: Any = DEFAULT_MAX_BYTES,
    params: Mapping[str, Any] | None = None,
    format: str = "markdown",
    cachebust: bool = True,
    char_limit: int | None = None,
    local_error: Mapping[str, Any] | None = None,
    local_dns_unusable: bool = False,
    local_reason: str = "",
    raw: bool = False,
) -> Fetched | None:
    """Fetch *url* through Hermes' server-side ``web_extract`` path.

    Returns ``None`` when that path is unavailable or returns no usable
    content; callers then keep the original local error.  This is a network
    fallback, not a content fallback: the same URL is fetched, and the body
    is whatever the extract provider returns (raw XML/JSON or markdown).

    ``raw=True`` asks for the origin representation instead of the extractor's
    markdown/HTML rendering: the body is returned byte-for-byte (as UTF-8
    bytes), the origin ``content-type``/``status`` are kept when the provider
    reports them, and the result carries ``raw=True`` with
    ``content_type_source="origin"`` (or ``"guessed"`` when the server labelled
    nothing).  RSS/Atom, XML and JSON callers need this mode: the converter
    drops the XML prolog, escapes ``[`` as ``\\[`` and substitutes
    ``text/plain``, which no feed parser can read.

    ``local_error`` is the failure that sent the caller here; it is stored on
    the returned :class:`Fetched` so every ``source="server_fetch"`` payload
    can explain why the local path did not work.

    ``local_dns_unusable`` says the caller already proved the local resolver
    cannot answer for this public host (a bounded crawl probe, a failed DNS
    fetch).  The extract path then skips its own blocking local-DNS pre-flight
    instead of paying the resolver timeout a second time; the provider still
    resolves the name remotely and the secret/website-policy gates still run.

    ``local_reason`` is the structural class behind ``local_error`` (see
    :func:`classify_transport_exception`).  It is stored on the response so
    ``degradation.reason`` does not have to re-classify an English message.
    """
    started = time.monotonic()
    wait = _timeout_value(timeout)
    cap = _normalize_max_bytes(max_bytes, DEFAULT_MAX_BYTES, MAX_DOWNLOAD_BYTES)
    target = _url_with_params(normalize_url(url), params)
    requested_format = RAW_FORMAT if raw else format
    fast_extract = bool(local_dns_unusable) and is_public_dns_hostname(target)
    try:
        from tools.web_tools import web_extract_tool
    except Exception:  # noqa: BLE001 — web_extract is optional in some runtimes
        web_extract_tool = None

    async def _call() -> Any:
        if fast_extract:
            try:
                entry = await _extract_entry_without_local_dns(
                    target, format=requested_format, cachebust=cachebust
                )
            except Exception:  # noqa: BLE001 — internal seam moved: use the public path
                entry = None
            if entry is not None:
                return {"results": [entry]}
        kwargs = {"format": requested_format, "char_limit": char_limit or 500_000}
        try:
            parameters = inspect.signature(web_extract_tool).parameters
            accepts_cachebust = "cachebust" in parameters or any(
                param.kind is inspect.Parameter.VAR_KEYWORD for param in parameters.values()
            )
        except (TypeError, ValueError):
            accepts_cachebust = True
        if accepts_cachebust:
            result = web_extract_tool([target], cachebust=cachebust, **kwargs)
        else:
            # Older/alternate web_extract signature without cache controls.
            result = web_extract_tool([target], **kwargs)
        if inspect.isawaitable(result):
            return await result
        return result

    entry: dict[str, Any] | None = None
    if web_extract_tool is not None:
        try:
            result = _run_awaitable(_call, timeout=wait)
        except Exception:  # noqa: BLE001 — timeout/transport failure: try the raw route
            result = None
        try:
            payload = json.loads(result) if isinstance(result, str) else result
        except (TypeError, ValueError):
            payload = None
        if isinstance(payload, dict):
            entries = payload.get("results")
            if isinstance(entries, list) and entries:
                candidate = entries[0]
                if isinstance(candidate, dict) and not candidate.get("error"):
                    entry = candidate

    content = ""
    content_type = ""
    status = 200
    final_url = target
    title = ""
    content_type_source = ""
    body_mangled = False

    if entry is not None:
        content = _entry_content(entry, raw=raw)
        final_url = str(entry.get("url") or target)
        if not final_url.lower().startswith(("http://", "https://")):
            final_url = target
        title_value = entry.get("title")
        title = str(title_value).strip() if isinstance(title_value, str) else ""
        explicit_type = _entry_text(
            entry, "content_type", "contentType", "mime_type", "mimeType"
        )
        status = _entry_status(entry)
        if raw:
            body_mangled = _server_body_is_mangled(content, explicit_type)
            if body_mangled and _has_local_failure(local_error):
                repaired = _server_raw_transport(target, timeout=wait)
                if repaired is not None and int(repaired.get("status") or 200) < 400:
                    content = str(repaired["content"])
                    explicit_type = str(repaired.get("content_type") or "")
                    status = int(repaired.get("status") or 200)
                    final_url = str(repaired.get("final_url") or target)
                    title = str(repaired.get("title") or title)
                    body_mangled = False
            content_type = explicit_type or _guess_content_type(content)
            if body_mangled:
                # The entry may carry the origin MIME header while its body is
                # still a markdown/HTML rendering; the body source wins.
                content_type_source = CONTENT_TYPE_CONVERTED
            else:
                content_type_source = (
                    CONTENT_TYPE_ORIGIN if explicit_type else CONTENT_TYPE_GUESSED
                )
        else:
            content = _strip_code_fence(content)
            content_type = _guess_content_type(content)
            content_type_source = CONTENT_TYPE_CONVERTED
            body_mangled = True
    elif raw and _has_local_failure(local_error):
        # The extract path itself failed.  The origin body is still worth one
        # direct server-side request: a mangled/missing rendering must not make
        # a valid feed look broken.
        repaired = _server_raw_transport(target, timeout=wait)
        if repaired is not None:
            content = str(repaired["content"])
            content_type = str(repaired.get("content_type") or "")
            status = int(repaired.get("status") or 200)
            final_url = str(repaired.get("final_url") or target)
            title = str(repaired.get("title") or "")
            content_type_source = (
                CONTENT_TYPE_ORIGIN if content_type else CONTENT_TYPE_GUESSED
            )
            if not content_type:
                content_type = _guess_content_type(content)

    if not content.strip():
        return None
    body = content.encode("utf-8")
    truncated = len(body) > cap
    if truncated:
        body = body[:cap]
    fetched = Fetched(
        status=status,
        headers={
            "content-type": content_type or _guess_content_type(content),
            "x-prism-transport": SERVER_FETCH,
        },
        body=body,
        final_url=final_url,
        elapsed_ms=int((time.monotonic() - started) * 1000),
        truncated=truncated,
        transport=SERVER_FETCH,
        local_error=dict(local_error or NOT_ATTEMPTED_LOCAL_ERROR),
        title=title,
        transport_reason=str(local_reason or ""),
        raw=bool(raw and not body_mangled),
        content_type_source=content_type_source or CONTENT_TYPE_CONVERTED,
        body_mangled=body_mangled,
    )
    _LAST_TRANSPORT.set(SERVER_FETCH)
    _LAST_LOCAL_ERROR.set(dict(fetched.local_error or NOT_ATTEMPTED_LOCAL_ERROR))
    return fetched


def fetch_with_fallback(
    url: str,
    *,
    method: str = "GET",
    headers: Mapping[str, Any] | None = None,
    params: Mapping[str, Any] | None = None,
    json_body: Any = None,
    form: Mapping[str, Any] | None = None,
    timeout: Any = DEFAULT_TIMEOUT,
    max_bytes: Any = DEFAULT_MAX_BYTES,
    max_redirects: int = MAX_REDIRECTS,
    allow_redirects: bool = True,
    sink: Any = None,
    server_fallback: bool = True,
    server_format: str = "markdown",
    server_raw: bool = False,
    server_cachebust: bool = True,
    server_timeout: Any = None,
    transport: Any = None,
) -> Fetched:
    """``fetch`` plus ONE server-side retry on TLS/DNS/timeout failures.

    A real HTTP status (including every 4xx/5xx) is returned by ``fetch`` as
    data, so only transport-level failures reach the fallback.  Callers that
    stream to a sink (downloads) never fall back here: the server path returns
    a decoded body, not a byte stream; ``web_download`` handles that case
    itself and labels the result.

    ``timeout`` bounds the local attempt.  ``server_timeout`` bounds the
    server-side retry and defaults to at least
    :data:`SERVER_FALLBACK_MIN_TIMEOUT`, because the extract path may walk
    several providers before it answers.

    ``server_raw`` requests the origin representation (:func:`server_fetch`
    ``raw=True``) for callers whose body must not be converted — RSS/Atom,
    XML, JSON and low-level ``web_request`` bodies.

    ``transport`` is a test/plugin seam: it defaults to this module's
    :func:`fetch` at call time, and Prism's tool wrappers pass their own
    module-level ``fetch`` so existing monkeypatches keep working.

    When the host failed at DNS/TLS/peer level in the last
    :data:`TRANSPORT_CACHE_TTL` seconds, the local attempt is skipped entirely
    and the same request goes straight to ``server_fetch``; the result carries
    ``transport_cache="local_failed"``.  Only GET without a sink participates:
    a POST or a download must keep its exact local semantics.
    """
    reset_transport()
    local_fetch = transport or fetch
    request_method = str(method or "GET").strip().upper()
    cache_eligible = server_fallback and sink is None and request_method == "GET"
    server_wait = (
        _timeout_value(server_timeout)
        if server_timeout is not None
        else max(_timeout_value(timeout), SERVER_FALLBACK_MIN_TIMEOUT)
    )

    if cache_eligible:
        cached = cached_local_failure(url)
        if cached is not None:
            cached_error = cached_failure_error(cached)
            reason = local_error_payload(cached_error)
            fetched = server_fetch(
                url,
                timeout=server_wait,
                max_bytes=max_bytes,
                params=params,
                format=server_format,
                cachebust=server_cachebust,
                local_error=reason,
                local_dns_unusable=cached.get("reason") == "dns_error",
                local_reason=str(cached.get("reason") or ""),
                raw=server_raw,
            )
            if fetched is None:
                # The server path is the only one that can work for a host the
                # local transport just failed; do not spend another resolver
                # timeout to prove it again inside the same minute.
                raise cached_error
            _LAST_TRANSPORT.set(SERVER_FETCH)
            _LAST_LOCAL_ERROR.set(reason)
            if fetched.from_server:
                fetched = replace(
                    fetched, local_error=reason, transport_cache=LOCAL_FAILED
                )
            return fetched

    try:
        return local_fetch(
            url,
            method=method,
            headers=headers,
            params=params,
            json_body=json_body,
            form=form,
            timeout=timeout,
            max_bytes=max_bytes,
            max_redirects=max_redirects,
            allow_redirects=allow_redirects,
            sink=sink,
        )
    except WebToolError as exc:
        eligible = (
            server_fallback
            and sink is None
            and request_method == "GET"
            and exc.code in FALLBACK_ERROR_CODES
        )
        if not eligible:
            raise
        reason = local_error_payload(exc)
        failure_reason = transport_failure_reason(exc)
        if cache_eligible and not exc.cached:
            # Key by the URL that actually failed (a redirect hop may be the
            # broken host), never by a URL the server path cannot fetch.
            remember_local_transport_failure(getattr(exc, "request_url", "") or url, exc)
        fetched = server_fetch(
            url,
            timeout=server_wait,
            max_bytes=max_bytes,
            params=params,
            format=server_format,
            cachebust=server_cachebust,
            local_error=reason,
            # A DNS refusal already proves the local resolver cannot serve this
            # public name; the extract path must not repeat the same lookup.
            local_dns_unusable=failure_reason == "dns_error",
            local_reason=failure_reason or "",
            raw=server_raw,
        )
        if fetched is None:
            _LAST_TRANSPORT.set(LOCAL_FETCH)
            raise
        if fetched.from_server:
            _LAST_TRANSPORT.set(SERVER_FETCH)
            # The local failure is data, not noise: keep it on the response so
            # the tool payload can say TLS/DNS/timeout instead of implying that
            # the local path was never tried.
            fetched = replace(fetched, local_error=reason)
            _LAST_LOCAL_ERROR.set(reason)
        return fetched


def fetch_json(url: str, *, server_fallback: bool = True, **kwargs: Any) -> Any:
    """GET a URL expected to return JSON; parse errors carry a Russian code.

    Import/API endpoints routinely sit on hosts whose TLS chain the local
    runtime cannot validate (corporate MITM, stale trust store).  Those
    failures retry once through the server-side ``web_extract`` path.
    """
    fetched = fetch_with_fallback(url, server_fallback=server_fallback, **kwargs)
    try:
        return json.loads(fetched.text())
    except (ValueError, TypeError) as exc:
        raise WebToolError("json_parse_failed", detail=str(exc)) from exc


def content_type_family(content_type: str) -> str:
    """``json`` / ``html`` / ``xml`` / ``text`` / ``binary`` from a MIME type."""
    lowered = (content_type or "").split(";", 1)[0].strip().lower()
    if "json" in lowered or lowered.endswith("+json"):
        return "json"
    if "html" in lowered or lowered.endswith("+html"):
        return "html"
    if "xml" in lowered or lowered.endswith("+xml") or lowered in {"application/rss+xml", "application/atom+xml"}:
        return "xml"
    if lowered.startswith("text/") or lowered in {"application/javascript", "application/x-www-form-urlencoded"}:
        return "text"
    return "binary"


def strip_html_fragment(value: str, *, limit: int = 1000) -> str:
    """Small, dependency-free HTML-to-text used for feed summaries and JSON titles."""
    from html import unescape

    text = re.sub(r"(?is)<(script|style|noscript)\b.*?</\1>", " ", value or "")
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    text = unescape(re.sub(r"\s+", " ", text)).strip()
    return text[:limit]


def coerce_limit(value: Any, default: int, maximum: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(1, min(maximum, number))


def display_url(url: str) -> str:
    """URL for model output with userinfo removed (query string preserved)."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return url
    host = parts.hostname or ""
    try:
        port = parts.port
    except ValueError:
        port = None
    if port:
        host = f"{host}:{port}"
    return urlunsplit((parts.scheme, host, parts.path, parts.query, parts.fragment))


def server_source_fields(fetched: Fetched) -> dict[str, Any]:
    """Fields every ``source="server_fetch"`` payload must carry.

    Returns an empty mapping for a local response, so callers can simply call
    ``payload.update(server_source_fields(fetched))``.  ``local_error`` is
    always populated: the recorded TLS/DNS/timeout failure when there was one,
    otherwise the honest ``not_attempted`` marker.  ``degradation`` says whether
    the local transport failed for this call or was skipped from the 60-second
    host cache, and ``transport_cache="local_failed"`` appears only on the
    latter.
    """
    if not fetched.from_server:
        return {}
    fields: dict[str, Any] = {
        "source_url": display_url(fetched.final_url),
        "local_error": dict(fetched.local_error or NOT_ATTEMPTED_LOCAL_ERROR),
    }
    if fetched.content_type_source:
        fields["content_type_source"] = fetched.content_type_source
        fields["body_mangled"] = fetched.body_mangled
    fields.update(degradation_fields(fetched))
    if fetched.transport_cache:
        fields["transport_cache"] = fetched.transport_cache
    return fields


__all__ = [
    "DEFAULT_MAX_BYTES", "DNS_ALTERNATIVE_HOSTS", "DNS_DOMAIN_FILTER_CAUSE",
    "DNS_GENERAL_CAUSE", "DNS_PUBLIC_VERDICT_TIMEOUT", "DNS_UNVERIFIED_CAUSES",
    "DNS_UNVERIFIED_REASON", "FALLBACK_ERROR_CODES", "LOCAL_FAILED", "LOCAL_FETCH",
    "MAX_DOWNLOAD_BYTES", "MAX_REDIRECTS", "NOT_ATTEMPTED_LOCAL_ERROR",
    "SERVER_FALLBACK_MIN_TIMEOUT", "SERVER_FETCH", "TRANSPORT_CACHE_REASONS",
    "CONTENT_TYPE_CONVERTED", "CONTENT_TYPE_GUESSED", "CONTENT_TYPE_ORIGIN", "RAW_FORMAT",
    "TRANSPORT_CACHE_TTL", "TRANSPORT_FAILURE_CLASSES", "VPN_DNS_INTERCEPTION_CAUSE", "Fetched",
    "WebToolError", "application_version", "approval_error", "build_client",
    "cached_failure_error", "cached_local_failure", "classify_transport_exception",
    "clear_transport_cache", "coerce_limit", "content_type_family", "degradation_fields",
    "display_url", "dns_alternatives_report", "dns_failure_reason", "dns_local_failure",
    "dns_nxdomain_causes", "dns_possible_causes", "dns_public_verdict",
    "dns_probe_error", "ensure_safe_url", "error_from_exception", "fetch", "fetch_json",
    "fetch_with_fallback", "json_error", "last_local_error", "last_transport",
    "local_error_payload", "normalize_url", "remember_local_transport_failure",
    "reset_transport", "safe_response_headers", "sanitize_request_headers", "server_fetch",
    "server_source_fields", "strip_html_fragment", "transport_cache_host",
    "transport_failure_reason", "url_host", "user_agent", "web_error_text",
    "with_local_error",
]
