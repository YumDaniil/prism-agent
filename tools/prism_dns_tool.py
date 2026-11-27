"""Prism keyless DNS lookup: A/AAAA addresses through the system resolver.

The tool asks ``socket.getaddrinfo`` what the local resolver knows and labels
the answer ``resolver="system"``.  It never connects to the looked-up host:
no port is probed and no HTTP request is sent to it, so a diagnostic lookup
does not touch the target.

A filtering resolver can silently substitute an address (a block page, a
sinkhole, split-horizon DNS).  Two independent checks make that visible
without asserting it as fact:

* an answer in a non-public/special-use range (private, loopback, link-local,
  CGNAT, documentation, multicast, reserved) adds a ``warning``;
* otherwise the A/AAAA answer is compared once with a public DNS-over-HTTPS
  resolver (Cloudflare JSON API, bounded by a short timeout).  This sends the
  queried hostname to that public resolver and is ON by default; set
  ``PRISM_DNS_PUBLIC_CHECK=0`` to keep the lookup entirely local.  Disjoint
  answers add a ``warning`` that also names geo-DNS/CDN as an innocent
  explanation.  When the cross-check is unavailable, only the local heuristic
  is used and nothing is claimed.

``timed_out`` is a resolver-level flag: it is set only when the resolver did
not answer at all (the control domains failed too).  A name that times out
while the controls resolve is reported as ``domain_filtered`` — the resolver
is alive and the filter is holding one name — so a timeout and a filter
diagnosis are never claimed at the same time.  A ``domain_filtered`` answer
never asserts one cause: it also names DNS/TLS interception by an active VPN,
proxy or antivirus and advises checking the VPN connection.

A local NXDOMAIN alone proves nothing: a name that simply does not exist
produces the same refusal.  Every local NXDOMAIN is therefore compared with
the public DoH resolver (when the cross-check is enabled).  Public addresses
mean the local resolver/filter hides a domain that exists, so the answer keeps
``domain_filtered=true`` and the filter wording.  A public NXDOMAIN or empty
answer means the domain does not exist: ``code="nxdomain"``,
``domain_filtered=false`` and ``possible_causes`` that do not mention a
filter.  When the DoH check is unavailable, the answer says only that the name
does not resolve locally and the cause could not be established — it never
guesses a filter.

Errors are ``{"error": <русский текст>, "code": "dns_error"}`` with a short,
actionable explanation; an established nonexistent name uses
``code="nxdomain"``.  The hostname is echoed, never a URL with credentials.
"""

from __future__ import annotations

import ipaddress
import json
import os
import socket
import threading
import time
import urllib.parse
import urllib.request
from typing import Any, Iterable
from urllib.parse import urlsplit

from tools.prism_web_common import VPN_DNS_INTERCEPTION_CAUSE, dns_possible_causes
from tools.registry import registry

DEFAULT_TIMEOUT = 5.0
MAX_TIMEOUT = 30.0
MAX_HOST_LENGTH = 253
RECORD_TYPES = ("A", "AAAA")

#: Public DNS-over-HTTPS endpoint used only for the substitution cross-check.
PUBLIC_RESOLVER_URL = "https://cloudflare-dns.com/dns-query"
PUBLIC_RESOLVER_NAME = "cloudflare-dns.com"
PUBLIC_RESOLVER_TIMEOUT = 1.5
PUBLIC_RESOLVER_MAX_BYTES = 64 * 1024
PUBLIC_CHECK_ENV = "PRISM_DNS_PUBLIC_CHECK"

#: DoH ``Status`` value for a name that does not exist (DNS RCODE 3).
PUBLIC_STATUS_NXDOMAIN = 3

PUBLIC_OUTCOME_ANSWERS = "answers"
PUBLIC_OUTCOME_NODATA = "nodata"
PUBLIC_OUTCOME_NXDOMAIN = "nxdomain"
PUBLIC_OUTCOME_UNAVAILABLE = "unavailable"

#: ``possible_causes`` for a name the public resolver also says does not
#: exist.  Deliberately free of any filter/local-block wording: a public
#: NXDOMAIN is evidence of a missing name, not of local filtering.
NXDOMAIN_POSSIBLE_CAUSES = (
    "домен не зарегистрирован, удалён или ещё не делегирован "
    "(публичный DNS отвечает NXDOMAIN)",
    "опечатка или неверная зона в имени домена",
)

#: ``possible_causes`` when the DoH cross-check could not be made, so a
#: missing name and a local block cannot be told apart.
UNKNOWN_POSSIBLE_CAUSES = (
    "локальный DNS-сервер не разрешает домен, а публичную DoH-проверку "
    "выполнить не удалось",
    f"{VPN_DNS_INTERCEPTION_CAUSE}",
)

#: Fixed public hosts probed only after the requested name fails.  When they
#: answer and the target does not, the local resolver/filter is blocking this
#: one name, not the resolver being down; the wording matches web_parse's
#: ``dns_failure_reason`` so both tools tell the same story.
CONTROL_DOMAINS = ("example.org", "ya.ru")
CONTROL_PROBE_TIMEOUT = 1.0
_DOMAIN_FILTERED_CAUSE = (
    "Возможная причина: локальный DNS/фильтр блокирует именно этот домен, другие работают; "
    "это не сбой инструмента. Другая возможная причина: "
    f"{VPN_DNS_INTERCEPTION_CAUSE}"
)

#: Names whose private answers are expected, not a sign of DNS substitution.
_LOCAL_NAME_SUFFIXES = (
    ".local", ".lan", ".internal", ".home", ".localhost", ".localdomain",
    ".test", ".invalid", ".example",
)

#: Names that only exist inside a local network.  A public DoH query would
#: leak an internal hostname and cannot describe local existence, so a local
#: NXDOMAIN for these stays neutral instead of being checked publicly.
_INTRANET_NAME_SUFFIXES = (
    ".local", ".lan", ".internal", ".home", ".localhost", ".localdomain",
)

MESSAGES: dict[str, str] = {
    "host_required": "Укажите имя хоста для DNS-запроса",
    "host_invalid": (
        "Некорректное имя хоста: «{host}». Передайте только домен, например example.com"
    ),
    "host_too_long": "Имя хоста длиннее {limit} символов",
    "record_type_invalid": (
        "Неизвестный тип записи «{record_type}». Допустимо: {allowed}"
    ),
    "timeout_invalid": "Тайм-аут должен быть числом от 0.1 до {maximum} секунд",
    "dns_error": "Не удалось разрешить имя хоста «{host}»: {reason}",
    "nxdomain": (
        "Не удалось разрешить имя хоста «{host}»: домен не существует "
        "(публичный DNS-резолвер подтвердил NXDOMAIN)"
    ),
    "unresolved_unknown": (
        "не разрешается локально; причину установить не удалось "
        "(публичная DoH-проверка недоступна)"
    ),
    "internal_error": "Внутренняя ошибка DNS-инструмента; запрос не выполнен",
    "warning_non_public": (
        "Системный резолвер вернул непубличный адрес: {addresses}. Это может быть "
        "подмена ответа локальным DNS-фильтром, split-horizon DNS или локальная "
        "запись; предупреждение лишь указывает на риск и не доказывает подмену."
    ),
    "warning_mismatch": (
        "{record}-записи системного резолвера ({system}) не совпадают с ответом "
        "публичного резолвера {resolver} ({public}). Это может означать подмену "
        "или фильтрацию DNS, но также geo-DNS/CDN, разный набор anycast-узлов "
        "или фильтрующий прокси; предупреждение не доказывает подмену."
    ),
    "warning_no_public": (
        "{record}-записи системного резолвера ({system}) отсутствуют в ответе "
        "публичного резолвера {resolver}. Это может означать подмену или "
        "фильтрацию DNS, но также geo-DNS/CDN или фильтрующий прокси; "
        "предупреждение не доказывает подмену."
    ),
}

#: ``socket.gaierror`` codes with a human explanation (macOS/Linux constants).
_GAI_REASONS: dict[int, str] = {
    getattr(socket, "EAI_NONAME", -2): "такого домена нет или у него нет адреса",
    getattr(socket, "EAI_AGAIN", -3): "DNS-сервер временно недоступен, повторите позже",
    getattr(socket, "EAI_FAIL", -4): "DNS-сервер вернул ошибку",
    getattr(socket, "EAI_NODATA", -5): "у домена нет записей адреса",
    getattr(socket, "EAI_SERVICE", -8): "неподдерживаемый тип записи",
    getattr(socket, "EAI_MEMORY", -10): "не хватило памяти для DNS-запроса",
}


class DnsToolError(Exception):
    """DNS-tool failure with a stable machine code and a Russian message."""

    def __init__(self, code: str, **params: Any) -> None:
        self.code = code
        self.params = params
        super().__init__(dns_error_text(code, **params))


def dns_error_text(code: str, **params: Any) -> str:
    template = MESSAGES.get(code, MESSAGES["internal_error"])
    try:
        return template.format(**params)
    except (KeyError, IndexError, ValueError):
        return template


def error_result(code: str, **fields: Any) -> str:
    payload: dict[str, Any] = {"ok": False, "error": dns_error_text(code, **fields), "code": code}
    for key, value in fields.items():
        payload.setdefault(key, value)
    if code == "dns_error":
        # Keep the stable code; the list only names what is worth checking.
        payload.setdefault(
            "possible_causes",
            dns_possible_causes(domain_filtered=fields.get("domain_filtered") is True),
        )
    elif code == "nxdomain":
        # A name the public resolver also called nonexistent is not a local
        # filter case: say so explicitly and keep the causes filter-free.
        payload.setdefault("domain_filtered", False)
        payload.setdefault("possible_causes", list(NXDOMAIN_POSSIBLE_CAUSES))
    return json.dumps(payload, ensure_ascii=False)


# ── host normalization ──────────────────────────────────────────────────────


def normalize_host(raw: Any) -> str:
    """Return an ASCII hostname or raise ``host_invalid``.

    Accepts a bare domain, a domain with a port, or a full URL (the hostname is
    extracted).  Trailing dots are dropped; non-ASCII labels are IDNA-encoded.
    """
    text = str(raw or "").strip()
    if not text:
        raise DnsToolError("host_required")
    if "://" in text:
        try:
            parsed = urlsplit(text)
            hostname = parsed.hostname or ""
        except ValueError as exc:
            raise DnsToolError("host_invalid", host=text) from exc
        if not hostname:
            raise DnsToolError("host_invalid", host=text)
        text = hostname
    text = text.strip().strip("[]")
    # ``example.com:443`` (a single colon and a numeric tail) → hostname only.
    if text.count(":") == 1:
        head, _, tail = text.partition(":")
        if tail.isdigit() and head:
            text = head
    text = text.rstrip(".")
    if not text:
        raise DnsToolError("host_required")
    try:
        literal = ipaddress.ip_address(text)
    except ValueError:
        literal = None
    if literal is not None:
        return str(literal)
    if any(character.isspace() for character in text) or any(
        character in text for character in "/?#@\\"
    ):
        raise DnsToolError("host_invalid", host=text)
    try:
        ascii_host = text.encode("idna").decode("ascii") if any(ord(c) > 127 for c in text) else text
    except UnicodeError as exc:
        raise DnsToolError("host_invalid", host=text) from exc
    ascii_host = ascii_host.lower()
    if len(ascii_host) > MAX_HOST_LENGTH:
        raise DnsToolError("host_too_long", limit=MAX_HOST_LENGTH)
    labels = ascii_host.split(".")
    if any(not label or len(label) > 63 for label in labels):
        raise DnsToolError("host_invalid", host=text)
    allowed = set("abcdefghijklmnopqrstuvwxyz0123456789-_")
    if any(set(label) - allowed for label in labels):
        raise DnsToolError("host_invalid", host=text)
    return ascii_host


def normalize_types(value: Any) -> list[str]:
    """Normalize ``types`` (``"A,AAAA"``, ``["A"]`` or ``None``) to a stable list."""
    if value is None or (isinstance(value, str) and not value.strip()):
        items: Iterable[Any] = RECORD_TYPES
    elif isinstance(value, str):
        items = [part.strip() for part in value.split(",") if part.strip()]
    elif isinstance(value, (list, tuple, set)):
        items = list(value)
    else:
        raise DnsToolError("record_type_invalid", record_type=str(value), allowed=", ".join(RECORD_TYPES))
    chosen: list[str] = []
    for item in items:
        name = str(item).strip().upper()
        if name in {"IPV4", "IP4"}:
            name = "A"
        elif name in {"IPV6", "IP6"}:
            name = "AAAA"
        if name not in RECORD_TYPES:
            raise DnsToolError("record_type_invalid", record_type=name or "(пусто)", allowed=", ".join(RECORD_TYPES))
        if name not in chosen:
            chosen.append(name)
    if not chosen:
        raise DnsToolError("record_type_invalid", record_type="(пусто)", allowed=", ".join(RECORD_TYPES))
    return chosen


def coerce_timeout(value: Any) -> float:
    if value is None or value == "":
        return DEFAULT_TIMEOUT
    if isinstance(value, bool):
        raise DnsToolError("timeout_invalid", maximum=int(MAX_TIMEOUT))
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise DnsToolError("timeout_invalid", maximum=int(MAX_TIMEOUT)) from exc
    if not 0.1 <= number <= MAX_TIMEOUT:
        raise DnsToolError("timeout_invalid", maximum=int(MAX_TIMEOUT))
    return number


# ── resolution ──────────────────────────────────────────────────────────────


def _resolve(host: str, timeout: float) -> list[tuple[int, str, str]]:
    """Run ``getaddrinfo`` off-thread so a hung resolver cannot park the agent.

    Returns ``[(family, address, canonname), ...]``.  A daemon thread that never
    finishes is abandoned; the process holds no socket from it.
    """
    outcome: dict[str, Any] = {}

    def work() -> None:
        try:
            outcome["infos"] = socket.getaddrinfo(
                host,
                None,
                family=socket.AF_UNSPEC,
                type=socket.SOCK_STREAM,
                proto=socket.IPPROTO_TCP,
            )
        except BaseException as exc:  # noqa: BLE001 - forwarded to the caller
            outcome["error"] = exc

    thread = threading.Thread(target=work, name="prism-dns-lookup", daemon=True)
    thread.start()
    thread.join(timeout)
    if thread.is_alive():
        raise DnsToolError(
            "dns_error",
            host=host,
            reason=f"локальный DNS-сервер не ответил за {timeout:g} с",
            timed_out=True,
        )
    if "error" in outcome:
        exc = outcome["error"]
        params: dict[str, Any] = {"host": host, "reason": _gaierror_reason(exc)}
        if _is_nxdomain_error(exc):
            params["nxdomain"] = True
        raise DnsToolError("dns_error", **params)
    return list(outcome.get("infos") or [])


def _is_nxdomain_error(exc: BaseException) -> bool:
    """True for ``EAI_NONAME``/``EAI_NODATA`` — the name itself does not exist."""
    if not isinstance(exc, socket.gaierror):
        return False
    code = exc.args[0] if exc.args else None
    return code in {
        getattr(socket, "EAI_NONAME", -2),
        getattr(socket, "EAI_NODATA", -5),
    }


def _gaierror_reason(exc: BaseException) -> str:
    if isinstance(exc, socket.gaierror):
        code = exc.args[0] if exc.args else None
        if isinstance(code, int) and code in _GAI_REASONS:
            return _GAI_REASONS[code]
        detail = str(exc.args[1] if len(exc.args) > 1 else exc).strip()
        return detail or "локальный DNS-сервер не смог разрешить имя"
    if isinstance(exc, UnicodeError):
        return "имя хоста не удалось привести к ASCII (IDNA)"
    return str(exc).strip() or exc.__class__.__name__


def _literal_address(host: str) -> tuple[int, str] | None:
    try:
        parsed = ipaddress.ip_address(host)
    except ValueError:
        return None
    family = socket.AF_INET if parsed.version == 4 else socket.AF_INET6
    return family, str(parsed)


# ── substitution checks ─────────────────────────────────────────────────────


def _public_check_enabled() -> bool:
    """Cross-check is ON by default; it sends the queried name to a public DoH resolver.

    ``PRISM_DNS_PUBLIC_CHECK=0`` (or false/no/off/disabled) turns it off for
    callers that must keep the lookup entirely local.
    """
    value = str(os.environ.get(PUBLIC_CHECK_ENV, "")).strip().lower()
    return value not in {"0", "false", "no", "off", "disabled", "none"}


def _is_local_name(host: str) -> bool:
    """True for single-label/local-use names, where private answers are normal."""
    lowered = host.casefold().rstrip(".")
    if "." not in lowered:
        return True
    return any(lowered.endswith(suffix) for suffix in _LOCAL_NAME_SUFFIXES)


def _is_intranet_name(host: str) -> bool:
    """True for names that exist only inside a local network (not public DNS)."""
    lowered = host.casefold().rstrip(".")
    if "." not in lowered:
        return True
    return any(lowered.endswith(suffix) for suffix in _INTRANET_NAME_SUFFIXES)


def _public_doh_payload(
    host: str, record_type: str = "A", timeout: float = PUBLIC_RESOLVER_TIMEOUT
) -> dict[str, Any] | None:
    """Fetch a parsed Cloudflare DoH JSON object; ``None`` when unavailable.

    Offline, blocked, proxied or malformed answers simply mean the cross-check
    could not be made, never that the system answer is wrong.
    """
    if not _public_check_enabled():
        return None
    record_type = str(record_type or "").strip().upper()
    if record_type not in RECORD_TYPES:
        return None
    query = urllib.parse.urlencode({"name": host, "type": record_type})
    request = urllib.request.Request(
        f"{PUBLIC_RESOLVER_URL}?{query}",
        headers={
            "Accept": "application/dns-json",
            "User-Agent": "PrismAgent dns_lookup (public resolver cross-check)",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=max(0.1, float(timeout))) as response:
            raw = response.read(PUBLIC_RESOLVER_MAX_BYTES)
    except Exception:  # noqa: BLE001 — no cross-check without a public answer
        return None
    try:
        payload = json.loads(raw.decode("utf-8", errors="replace"))
    except (TypeError, ValueError):
        return None
    return payload if isinstance(payload, dict) else None


def public_resolver_probe(
    host: str, record_type: str = "A", timeout: float = PUBLIC_RESOLVER_TIMEOUT
) -> dict[str, Any]:
    """Classify one public DoH query.

    ``outcome`` is one of :data:`PUBLIC_OUTCOME_ANSWERS` (addresses present),
    :data:`PUBLIC_OUTCOME_NODATA` (Status 0 without an address of this type),
    :data:`PUBLIC_OUTCOME_NXDOMAIN` (Status 3) or
    :data:`PUBLIC_OUTCOME_UNAVAILABLE` (check disabled, transport error,
    malformed or other status).  Only ``nxdomain``/``nodata`` say the name has
    no public addresses; ``unavailable`` never does.
    """
    result: dict[str, Any] = {
        "outcome": PUBLIC_OUTCOME_UNAVAILABLE,
        "addresses": [],
        "status": None,
    }
    payload = _public_doh_payload(host, record_type, timeout)
    if payload is None:
        return result
    status = payload.get("Status")
    if isinstance(status, int) and not isinstance(status, bool):
        result["status"] = status
    else:
        return result
    if status == PUBLIC_STATUS_NXDOMAIN:
        result["outcome"] = PUBLIC_OUTCOME_NXDOMAIN
        return result
    if status != 0:
        return result
    answers = payload.get("Answer")
    if answers is None:
        # Status 0 without an Answer section is a definitive NODATA reply.
        result["outcome"] = PUBLIC_OUTCOME_NODATA
        return result
    if not isinstance(answers, list):
        return result
    wanted_version = 4 if str(record_type).strip().upper() == "A" else 6
    found: list[str] = []
    for answer in answers:
        if not isinstance(answer, dict):
            continue
        data = str(answer.get("data") or "").strip()
        try:
            address = ipaddress.ip_address(data)
        except ValueError:
            continue
        if address.version != wanted_version:
            continue
        if data not in found:
            found.append(data)
    result["addresses"] = found
    result["outcome"] = PUBLIC_OUTCOME_ANSWERS if found else PUBLIC_OUTCOME_NODATA
    return result


def public_resolver_lookup(
    host: str, record_type: str = "A", timeout: float = PUBLIC_RESOLVER_TIMEOUT
) -> list[str] | None:
    """Ask Cloudflare's JSON DoH endpoint; ``None`` when it is unavailable.

    Kept as the list-shaped view used by the substitution warnings: a DoH
    NXDOMAIN is ``None`` here exactly as before, while
    :func:`public_resolver_probe` exposes it as a separate outcome.
    """
    probe = public_resolver_probe(host, record_type, timeout)
    outcome = probe.get("outcome")
    if outcome == PUBLIC_OUTCOME_ANSWERS:
        return list(probe.get("addresses") or [])
    if outcome == PUBLIC_OUTCOME_NODATA:
        return []
    return None


def _non_public_addresses(addresses: list[dict[str, str]]) -> list[dict[str, str]]:
    """Answers outside globally routable unicast space (private, CGNAT, reserved…)."""
    found: list[dict[str, str]] = []
    for item in addresses:
        try:
            address = ipaddress.ip_address(str(item.get("address") or ""))
        except ValueError:
            continue
        if not address.is_global:
            found.append(item)
    return found


def _format_answer_list(items: list[dict[str, str]]) -> str:
    return ", ".join(f"{item['address']} ({item['type']})" for item in items)


def _public_timeout(wait: float) -> float:
    return max(0.1, min(PUBLIC_RESOLVER_TIMEOUT, wait))


def substitution_warnings(
    host: str, addresses: list[dict[str, str]], wait: float
) -> tuple[list[str], dict[str, list[str]]]:
    """Return ``(warnings, public_answers)`` for one resolved answer set.

    Heuristics run first (free, offline).  The public cross-check runs only
    when no non-public address was seen and the name is a real public name;
    every message is a warning with an alternative explanation, never a claim.
    """
    if not addresses or _is_local_name(host):
        return [], {}
    warnings: list[str] = []
    non_public = _non_public_addresses(addresses)
    if non_public:
        warnings.append(
            dns_error_text("warning_non_public", addresses=_format_answer_list(non_public))
        )
        return warnings, {}
    public_answers: dict[str, list[str]] = {}
    for record in RECORD_TYPES:
        system_values = [item["address"] for item in addresses if item["type"] == record]
        if not system_values:
            continue
        remote = public_resolver_lookup(host, record, timeout=_public_timeout(wait))
        if remote is None:
            continue
        public_answers[record] = remote
        if not remote:
            warnings.append(
                dns_error_text(
                    "warning_no_public",
                    record=record,
                    system=", ".join(system_values),
                    resolver=PUBLIC_RESOLVER_NAME,
                )
            )
            continue
        if not set(system_values) & set(remote):
            warnings.append(
                dns_error_text(
                    "warning_mismatch",
                    record=record,
                    system=", ".join(system_values),
                    public=", ".join(remote),
                    resolver=PUBLIC_RESOLVER_NAME,
                )
            )
    return warnings, public_answers


def probe_control_domains(
    timeout: float = CONTROL_PROBE_TIMEOUT,
) -> list[dict[str, Any]]:
    """Resolve the fixed control domains with a short, bounded wait.

    The probe runs only after the requested name failed.  ``resolves`` is
    ``False`` for a definitive refusal and ``None`` when the probe itself did
    not answer in time; only a ``True`` on some control lets the caller say the
    resolver is alive and the filter is blocking one specific domain.
    """
    checks: list[dict[str, Any]] = []
    for host in CONTROL_DOMAINS:
        started = time.monotonic()
        entry: dict[str, Any] = {
            "host": host,
            "resolves": None,
            "timed_out": False,
            "addresses": 0,
            "elapsed_ms": 0,
        }
        try:
            infos = _resolve(host, timeout)
        except DnsToolError as exc:
            probe_timed_out = bool(exc.params.get("timed_out"))
            entry["timed_out"] = probe_timed_out
            entry["resolves"] = None if probe_timed_out else False
            entry["reason"] = str(exc)
        except Exception as exc:  # noqa: BLE001 — a probe must never fail the lookup
            entry["resolves"] = False
            entry["reason"] = _gaierror_reason(exc)
        else:
            addresses = {
                str(sockaddr[0])
                for _family, _socktype, _proto, _canonname, sockaddr in infos
                if sockaddr
            }
            entry["resolves"] = bool(addresses)
            entry["addresses"] = len(addresses)
        entry["elapsed_ms"] = int((time.monotonic() - started) * 1000)
        checks.append(entry)
    return checks


def _control_text(checks: list[dict[str, Any]]) -> str:
    parts: list[str] = []
    for item in checks:
        if item["resolves"]:
            parts.append(f"{item['host']} — разрешается")
        elif item.get("timed_out"):
            parts.append(f"{item['host']} — нет ответа")
        else:
            parts.append(f"{item['host']} — не разрешается")
    return ", ".join(parts) if parts else "нет доступных для проверки"


def _public_answers_text(answers: dict[str, list[str]]) -> str:
    parts = [
        f"{record}: {', '.join(values)}"
        for record, values in answers.items()
        if values
    ]
    return "; ".join(parts) or "адресов нет"


def _public_nxdomain_verdict(host: str, wait: float) -> dict[str, Any]:
    """Compare a local NXDOMAIN with the public DoH answer.

    Returns ``{"verdict": "filtered"|"nonexistent"|"unknown", ...}``:

    * ``filtered`` — the public resolver returns addresses, so the name exists
      and only the local resolver hides it;
    * ``nonexistent`` — every public query answered NXDOMAIN or NODATA;
    * ``unknown`` — at least one query was unavailable and none returned an
      address, so a missing name cannot be told from a local block.
    """
    answers: dict[str, list[str]] = {}
    outcomes: list[str] = []
    for record in RECORD_TYPES:
        probe = public_resolver_probe(host, record, timeout=_public_timeout(wait)) or {}
        outcome = str(probe.get("outcome") or PUBLIC_OUTCOME_UNAVAILABLE)
        outcomes.append(outcome)
        if outcome == PUBLIC_OUTCOME_ANSWERS and probe.get("addresses"):
            answers[record] = list(probe["addresses"])
    if answers:
        return {"verdict": "filtered", "answers": answers, "outcomes": outcomes}
    if outcomes and all(
        outcome in {PUBLIC_OUTCOME_NXDOMAIN, PUBLIC_OUTCOME_NODATA}
        for outcome in outcomes
    ):
        return {"verdict": "nonexistent", "answers": {}, "outcomes": outcomes}
    return {"verdict": "unknown", "answers": {}, "outcomes": outcomes}


def _resolution_failure(name: str, exc: DnsToolError, wait: float = DEFAULT_TIMEOUT) -> str:
    """Build a ``dns_error`` that distinguishes one blocked domain from dead DNS.

    A resolver can hold a filter rule for one name while every other name
    resolves in milliseconds.  Reporting "the DNS server did not answer" in
    that case is wrong and sends the user to debug their network; the control
    probes make the domain-specific cause explicit instead.

    A local NXDOMAIN is not enough for that conclusion — a name that does not
    exist looks the same — so it is first compared with the public DoH
    resolver.  Only public addresses prove local filtering; a public NXDOMAIN
    yields ``code="nxdomain"``, and an unavailable check stays neutral.
    """
    params = dict(exc.params)
    timed_out = bool(params.pop("timed_out", False))
    nxdomain = bool(params.pop("nxdomain", False))
    base_reason = str(params.pop("reason", "")).strip() or (
        "локальный DNS-сервер не смог разрешить имя"
    )

    if nxdomain and not _is_intranet_name(name):
        try:
            verdict = _public_nxdomain_verdict(name, wait)
        except Exception:  # noqa: BLE001 — the optional check must not fail the lookup
            verdict = {"verdict": "unknown", "answers": {}, "outcomes": []}
        if verdict["verdict"] == "filtered":
            checks = probe_control_domains(CONTROL_PROBE_TIMEOUT)
            if any(item["resolves"] for item in checks):
                reason = (
                    f"{_DOMAIN_FILTERED_CAUSE}. "
                    f"Проверенные альтернативы: {_control_text(checks)}."
                )
            else:
                reason = (
                    f"{_DOMAIN_FILTERED_CAUSE}. Публичный резолвер "
                    f"{PUBLIC_RESOLVER_NAME} находит адреса: "
                    f"{_public_answers_text(verdict['answers'])}."
                )
            fields: dict[str, Any] = {
                "host": name,
                "reason": reason,
                "domain_filtered": True,
            }
            if checks:
                fields["checked_domains"] = checks
            if verdict["answers"]:
                fields["public_resolver"] = {
                    "name": PUBLIC_RESOLVER_NAME,
                    "answers": verdict["answers"],
                }
            return error_result("dns_error", **fields)
        if verdict["verdict"] == "nonexistent":
            return error_result(
                "nxdomain",
                host=name,
                resolver=PUBLIC_RESOLVER_NAME,
            )
        # The public check could not be made: name the only established fact.
        return error_result(
            "dns_error",
            host=name,
            reason=dns_error_text("unresolved_unknown"),
            possible_causes=list(UNKNOWN_POSSIBLE_CAUSES),
        )

    checks: list[dict[str, Any]] = []
    if not _is_local_name(name):
        checks = probe_control_domains(CONTROL_PROBE_TIMEOUT)
    alive = [item for item in checks if item["resolves"]]

    if alive:
        reason = (
            f"{_DOMAIN_FILTERED_CAUSE}. "
            f"Проверенные альтернативы: {_control_text(checks)}."
        )
        # The controls prove the resolver answers, so the target's silence is
        # the filter's signature, not a resolver timeout: ``timed_out`` stays
        # out of the payload to keep the two diagnoses mutually exclusive.
        fields = {
            "host": name,
            "reason": reason,
            "domain_filtered": True,
            "checked_domains": checks,
        }
        return error_result("dns_error", **fields)

    if checks:
        base_reason = (
            f"{base_reason}; контрольные домены тоже недоступны "
            f"({_control_text(checks)})"
        )
    base_reason = (
        f"{base_reason}. Другая возможная причина: {VPN_DNS_INTERCEPTION_CAUSE}."
    )
    fields = {"host": name, "reason": base_reason}
    if timed_out:
        fields["timed_out"] = True
    if checks:
        fields["domain_filtered"] = False
        fields["checked_domains"] = checks
    return error_result("dns_error", **fields)


def dns_lookup_tool(host: str, types: Any = None, timeout: Any = DEFAULT_TIMEOUT) -> str:
    """Resolve a hostname to A/AAAA addresses; no connection is made to it."""
    started = time.monotonic()
    try:
        name = normalize_host(host)
        wanted = normalize_types(types)
        wait = coerce_timeout(timeout)
    except DnsToolError as exc:
        return error_result(exc.code, **exc.params)
    except Exception as exc:  # noqa: BLE001
        return error_result("internal_error", detail=f"{type(exc).__name__}: {exc}")

    literal = _literal_address(name)
    if literal is not None:
        family, address = literal
        record = "A" if family == socket.AF_INET else "AAAA"
        addresses = (
            [{"address": address, "family": "IPv4" if record == "A" else "IPv6", "type": record}]
            if record in wanted
            else []
        )
        return json.dumps(
            {
                "ok": True,
                "host": name,
                "queried": wanted,
                "resolver": "literal",
                "addresses": addresses,
                "count": len(addresses),
                "literal": True,
                "elapsed_ms": int((time.monotonic() - started) * 1000),
            },
            ensure_ascii=False,
        )

    try:
        infos = _resolve(name, wait)
    except DnsToolError as exc:
        return _resolution_failure(name, exc, wait)
    except Exception as exc:  # noqa: BLE001
        return error_result("dns_error", host=name, reason=_gaierror_reason(exc))

    addresses: list[dict[str, str]] = []
    seen: set[str] = set()
    canonical = ""
    for family, _socktype, _proto, canonname, sockaddr in infos:
        if family not in {socket.AF_INET, socket.AF_INET6}:
            continue
        record = "A" if family == socket.AF_INET else "AAAA"
        if record not in wanted:
            continue
        address = str(sockaddr[0]) if sockaddr else ""
        if not address or address in seen:
            continue
        seen.add(address)
        addresses.append(
            {
                "address": address,
                "family": "IPv4" if family == socket.AF_INET else "IPv6",
                "type": record,
            }
        )
        if canonname and not canonical and canonname.lower().rstrip(".") != name:
            canonical = str(canonname)
    addresses.sort(key=lambda item: (item["type"] != "A", item["address"]))

    payload: dict[str, Any] = {
        "ok": True,
        "host": name,
        "queried": wanted,
        "resolver": "system",
        "addresses": addresses,
        "count": len(addresses),
        "elapsed_ms": int((time.monotonic() - started) * 1000),
    }
    if addresses:
        try:
            warnings, public_answers = substitution_warnings(name, addresses, wait)
        except Exception:  # noqa: BLE001 — an optional check must not fail the lookup
            warnings, public_answers = [], {}
        if public_answers:
            payload["public_resolver"] = {
                "name": PUBLIC_RESOLVER_NAME,
                "answers": public_answers,
            }
        if warnings:
            payload["warning"] = " ".join(warnings)
    if canonical:
        payload["canonical_name"] = canonical
    if not addresses:
        payload["note"] = "Для запрошенных типов записи адреса не найдены"
    return json.dumps(payload, ensure_ascii=False)


# ── registration ────────────────────────────────────────────────────────────

_SCHEMA = {
    "name": "dns_lookup",
    "description": (
        "Resolve a hostname to IP addresses — IPv4 (A) and/or IPv6 (AAAA) — "
        "through the system DNS resolver, and label the answer resolver=\"system\". "
        "Accepts a bare domain, a domain with a port, or a full URL (only the "
        "host is used). No socket is opened to the looked-up host and no "
        "connection to it is made: no port probe and no HTTP request is sent "
        "to it, so a read-only diagnostic lookup, allow-list check or address "
        "discovery cannot touch the target. A non-public answer, or an A/AAAA "
        "answer that does not overlap a public DNS-over-HTTPS cross-check "
        "(Cloudflare, short timeout, on by default; disable with "
        "PRISM_DNS_PUBLIC_CHECK=0) adds an explanatory warning; it is a risk "
        "signal, not proof of DNS substitution. A local NXDOMAIN is always "
        "cross-checked with the public resolver when that check is enabled: "
        "public addresses mean the local resolver/filter hides an existing "
        "domain (domain_filtered=true), while a public NXDOMAIN/NODATA returns "
        "code=nxdomain with domain_filtered=false and says the domain does not "
        "exist, and an unavailable check says neutrally that the name does not "
        "resolve locally and the cause could not be established. A timeout "
        "with live control domains (example.org, ya.ru) still reports the "
        "local DNS/filter as the likely blocker, sets domain_filtered=true and "
        "lists checked_domains; timed_out is reserved for a resolver that "
        "stopped answering (controls failed too), so the "
        "two diagnoses are never claimed together. Every dns_error also names "
        "DNS/TLS interception by an active VPN, proxy or antivirus as a second "
        "possible cause, advises checking the VPN connection, and returns a "
        "possible_causes list without changing the code."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "host": {
                "type": "string",
                "description": "Hostname or domain to resolve (example.com, https://example.com/page, пример.рф).",
            },
            "types": {
                "type": ["array", "string"],
                "items": {"type": "string", "enum": ["A", "AAAA"]},
                "description": "Record types to return; default is both A and AAAA.",
            },
            "timeout": {
                "type": "number",
                "minimum": 0.1,
                "maximum": MAX_TIMEOUT,
                "default": DEFAULT_TIMEOUT,
                "description": "Maximum seconds to wait for the resolver.",
            },
        },
        "required": ["host"],
        "additionalProperties": False,
    },
}


def _handle_dns_lookup(args: dict[str, Any], **_: Any) -> str:
    return dns_lookup_tool(
        host=args.get("host", ""),
        types=args.get("types"),
        timeout=args.get("timeout", DEFAULT_TIMEOUT),
    )


registry.register(
    name="dns_lookup",
    toolset="prism_net_tools",
    schema=_SCHEMA,
    handler=_handle_dns_lookup,
    description="Resolve a hostname to A/AAAA addresses through the system resolver.",
    emoji="🧭",
)

__all__ = [
    "CONTROL_DOMAINS",
    "DnsToolError",
    "NXDOMAIN_POSSIBLE_CAUSES",
    "PUBLIC_OUTCOME_ANSWERS",
    "PUBLIC_OUTCOME_NODATA",
    "PUBLIC_OUTCOME_NXDOMAIN",
    "PUBLIC_OUTCOME_UNAVAILABLE",
    "dns_lookup_tool",
    "normalize_host",
    "normalize_types",
    "probe_control_domains",
    "public_resolver_lookup",
    "public_resolver_probe",
    "substitution_warnings",
    "_SCHEMA",
]
