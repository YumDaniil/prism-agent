"""Profile-log error journal and the local-only health check behind «Диагностика».

Two questions the Flutter settings window asks of the core:

* *what failed recently, and in which chat* — :func:`read_errors` turns the
  profile's ``logs/errors.log`` (and its rotations) plus the app-written
  ``logs/core.log`` into ``{time, chat, message, code}`` records, newest first.
  Nothing is recorded twice: the same ``errors.log`` line is the one Core wrote,
  and a duplicate across two files is dropped.
* *is the installation healthy* — :func:`build_check_report` checks the core
  itself, the profile data folder (a real write probe) and the active provider's
  credential state. It never sends a request to a model.

Two writers feed the journal, and both stamp their lines:

* the Hermes log format (``hermes_logging._LOG_FORMAT``)::

    2026-11-20 12:34:56,789 ERROR [<session id>] agent.conversation_loop: text

* the app's ``core.log`` — the desktop app writes
  ``[Prism.app] 2026-11-20 12:34:56.789 …`` and the Python child writes
  ``[2026-11-20T12:34:56+03:00] …`` (``prism_cli.private_beta_boot``).

A line without a timestamp cannot be placed in a period window, so it is not a
record: the journal never invents a time for it.  Timestamps without an offset
are the writer's local wall clock and are read in the current local zone; a
``Z``/``+03:00`` suffix is honoured exactly, so moving the machine across zones
does not shift those records.

Session ids in the tag are resolved to chat titles from the profile's
``state.db`` when it is readable; the id stays the honest fallback.
"""

from __future__ import annotations

import re
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

#: Hard cap on one answer, matching the reference store's ``limit``.
MAX_ERRORS = 200

#: Periods the wire accepts. ``all`` keeps everything.
PERIODS = ("all", "day", "week")
_PERIOD_SECONDS = {"day": 24 * 60 * 60, "week": 7 * 24 * 60 * 60}

#: The twelve failure kinds, in the reference catalog's display order. The code
#: is the one field of a record a client may rely on; the Flutter catalog
#: carries the same twelve ids.
ERROR_CODES = (
    "unauthorized",
    "forbidden",
    "not_found",
    "rate_limit",
    "server_error",
    "timeout",
    "network",
    "missing_key",
    "keychain",
    "core",
    "file_access",
    "catalog",
)

# Ordered (code, keywords). First match wins. The order is the classifier's
# priority, not the display order: a specific verdict ("keychain", "missing
# key") must beat the generic "not found" that often appears in the same line.
_FAILURE_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "missing_key",
        (
            "no app-owned credential",
            "has no saved key",
            "no saved key",
            "не имеет сохранённого ключа",
            "no api key",
            "missing api key",
            "api key is not set",
            "key required",
            "no_key",
            "credential not found",
        ),
    ),
    ("keychain", ("keychain", "storagefailed", "secitem", "osstatus")),
    (
        "unauthorized",
        (
            "unauthorized",
            "invalid api key",
            "incorrect api key",
            "invalid_api_key",
            "unauthenticated",
            "authentication failed",
            "invalid token",
            "token expired",
        ),
    ),
    ("forbidden", ("forbidden", "access denied", "security policy", "blocked")),
    ("not_found", ("not found", "no such model", "unknown model", "does not exist")),
    ("rate_limit", ("rate limit", "ratelimit", "too many requests", "quota")),
    (
        "server_error",
        (
            "internal server error",
            "bad gateway",
            "service unavailable",
            "server error",
            "upstream error",
        ),
    ),
    ("timeout", ("timeout", "timed out", "deadline exceeded", "took too long")),
    (
        "network",
        (
            "network",
            "offline",
            "not connected",
            "connection error",
            "connection failed",
            "connection failure",
            "connection refused",
            "connection reset",
            "connection closed",
            "connection aborted",
            "server disconnected",
            "client disconnected",
            "certificate verify",
            "tls handshake",
            "ssl error",
            "dns",
            "name resolution",
            "nodename nor servname",
            "unreachable",
        ),
    ),
    (
        "file_access",
        (
            "not writable",
            "operation not permitted",
            "permission denied",
            "read-only",
            "read only file system",
            "no space left",
            "errno 13",
            "errno 28",
        ),
    ),
    ("catalog", ("catalog", "model list", "models unavailable", "model list unavailable")),
    (
        "core",
        (
            "prism core",
            "gateway",
            "did not start",
            "failed to start",
            "launch failed",
            "not running",
            "readiness",
            "core exited",
            "core crashed",
        ),
    ),
)

#: HTTP status codes that name a failure kind. A bare number is only honoured
#: with an HTTP/status/error cue next to it: ``uploaded 500 MB`` or
#: ``processed 4010 rows`` must not become a provider verdict.
_STATUS_CODES: dict[str, tuple[int, ...]] = {
    "unauthorized": (401,),
    "forbidden": (403,),
    "not_found": (404,),
    "rate_limit": (429,),
    "server_error": (500, 502, 503, 504),
}
_STATUS_REASONS: dict[int, tuple[str, ...]] = {
    401: ("unauthorized",),
    403: ("forbidden",),
    404: ("not found",),
    429: ("too many requests", "rate limit"),
    500: ("internal server error",),
    502: ("bad gateway",),
    503: ("service unavailable",),
    504: ("gateway timeout", "gateway time-out"),
}
_STATUS_CUE_RE = re.compile(
    r"(?i)(?:http(?:\s*/\s*\d(?:\.\d)?)?|status(?:_code)?|code|error|failed|failure"
    r"|response|request|reason|ошибка|сбой|код|ответ)\b[^\w]{0,16}$"
)

_TIMESTAMP_RE = re.compile(
    r"(\d{4}-\d{2}-\d{2})[ T](\d{2}:\d{2}:\d{2})(?:[,. ](\d{1,9}))?(Z|[+-]\d{2}:?\d{2})?"
)
_LEVEL_RE = re.compile(r"\b(DEBUG|INFO|WARNING|ERROR|CRITICAL)\b")
# ``%(asctime)s - %(name)s - %(levelname)s - %(message)s`` (hermes_logging
# verbose handler): the level sits between two dashes, not at the start.
_VERBOSE_LEVEL_RE = re.compile(
    r"^\s*-\s*[A-Za-z_][\w.\-]{0,120}\s*-\s*(DEBUG|INFO|WARNING|ERROR|CRITICAL)\b\s*-?\s*"
)
_SESSION_RE = re.compile(r"^\[([^\]\s]{1,128})\]\s*")
_LOGGER_RE = re.compile(r"^([A-Za-z_][\w.\-]{0,120}):\s+")
# ``[Prism.app] 2026-…`` (the desktop writer), ``[2026-…+03:00] …`` (the Python
# writer), and any other ``[tag]`` a launcher may prepend before the timestamp.
_SOURCE_TAG_RE = re.compile(r"^\[([^\]\r\n]{1,80})\]\s*")

# A core.log written by the app has no level column; those lines count only when
# they say something failed.
_PLAIN_FAILURE_WORDS = ("failed", "failure", "error", "traceback", "refused", "сбой", "ошибка")
_LOG_NAME_RE = re.compile(r"^(?:errors|core)\.log(?:\.(\d+))?$")
# Both real writers rotate at 2 MB; a 4 MB tail keeps a whole journal plus
# headroom without letting a runaway file decide the RPC's memory.
_MAX_FILE_BYTES = 4 * 1024 * 1024
# A 2 MB errors.log holds ~10k lines; the answer only needs the newest 200
# records, so a bounded read keeps the RPC fast even beside an oversized
# core.log written by the desktop app.
_MAX_TOTAL_LINES = 20_000
# One log record is a line, but a broken writer can emit a multi-megabyte line;
# the list only needs enough text to recognise a failure.
_MAX_MESSAGE_CHARS = 2_000

_PLACEHOLDER = "<скрыто>"
# Prefixes that are a credential by themselves (agent/redact.py documents the
# full catalogue; these are the ones a Prism profile log can realistically hold).
_TOKEN_PREFIXES = (
    r"sk-",
    r"pk-",
    r"rk-",
    r"sk_",
    r"ghp_",
    r"gho_",
    r"ghu_",
    r"ghs_",
    r"ghr_",
    r"github_pat_",
    r"xox[baprs]-",
    r"xapp-",
    r"AIza",
    r"hf_",
    r"gsk_",
    r"xai-",
    r"pplx-",
    r"npm_",
    r"glpat-",
    r"AKIA",
    r"SG\.",
    r"ntn_",
    r"syt_",
    r"dop_v1_",
)

_REDACTIONS: tuple[tuple[re.Pattern[str], str], ...] = (
    # URL userinfo: ``imaps://user@example.com:secret@host:993``.  The user part
    # may itself be an e-mail, so the colon is required — without it the first
    # ``@`` would end the match and the password would survive.
    (
        re.compile(r"(?i)\b([a-z][a-z0-9+.\-]*://)([^/\s]+:[^/\s@]+)@"),
        r"\1" + _PLACEHOLDER + "@",
    ),
    (
        re.compile(r"(?i)\b(?:" + "|".join(_TOKEN_PREFIXES) + r")[A-Za-z0-9._\-]{6,}"),
        _PLACEHOLDER,
    ),
    # Bearer/JWT bodies include ``+ / = ~``; the old ``[A-Za-z0-9._-]`` class
    # left the signature tail of a base64 token in the record.
    (re.compile(r"(?i)(bearer\s+)[^\s\"',;]{6,}"), r"\1" + _PLACEHOLDER),
    # ``Authorization: Basic dXNlcjpwYXNz`` — the scheme word is not the
    # credential; the whole value (including the base64 after the space) is.
    (
        re.compile(r"(?i)((?:proxy-)?authorization\s*[:=]\s*)[^\r\n]+"),
        r"\1" + _PLACEHOLDER,
    ),
    (
        re.compile(
            r"(?i)((?:api[_-]?key|access[_-]?token|auth[_-]?token|token|secret|password|passwd"
            r"|authorization)\s*[:=]\s*[\"']?)(?!bearer\b)[^\s\"',;&]+"
        ),
        r"\1" + _PLACEHOLDER,
    ),
    # Mail addresses are personal data, not diagnostic detail.
    (
        re.compile(r"(?i)\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b"),
        _PLACEHOLDER,
    ),
    # Any remaining long opaque token (hashes, 32-char session-ish values).
    (
        re.compile(r"(?<![A-Za-z0-9_\-])[A-Za-z0-9_\-]{32,}(?![A-Za-z0-9_\-])"),
        _PLACEHOLDER,
    ),
)


def redact(text: str) -> str:
    """Scrub anything key-shaped before a record leaves the core.

    The rotating handlers already redact, but a message can echo a header or an
    environment line; the diagnostics answer must not become the one place a
    secret survives.  Chat titles are scrubbed by the same rules.
    """
    if not text:
        return text
    result = text
    for pattern, template in _REDACTIONS:
        result = pattern.sub(template, result)
    return result


def _bounded_message(text: str) -> str:
    """One redacted, length-bounded record message.

    Redaction runs over a small overlap past the cut so a credential straddling
    the boundary is still matched, then the visible text is capped.
    """
    if len(text) <= _MAX_MESSAGE_CHARS:
        return redact(text)
    head = redact(text[: _MAX_MESSAGE_CHARS + 256])
    return head[:_MAX_MESSAGE_CHARS].rstrip() + "…"


def _mentions_status(normalized: str, code: int) -> bool:
    """True when *code* is a standalone number with an HTTP-ish cue beside it."""
    for match in re.finditer(rf"(?<![\w.]){code}(?![\w.])", normalized):
        window = normalized[max(0, match.start() - 40) : match.start()]
        if _STATUS_CUE_RE.search(window):
            return True
        after = normalized[match.end() : match.end() + 24]
        if any(reason in after for reason in _STATUS_REASONS.get(code, ())):
            return True
    return False


def classify(message: str) -> str:
    """The catalog code for *message*, or ``""`` when no kind matches."""
    normalized = (message or "").lower()
    if not normalized:
        return ""
    for code, needles in _FAILURE_KEYWORDS:
        if any(needle in normalized for needle in needles):
            return code
        if any(_mentions_status(normalized, number) for number in _STATUS_CODES.get(code, ())):
            return code
    return ""


def _parse_stamp(match: re.Match[str]) -> float | None:
    day, clock, fraction, zone = match.groups()
    micro = (fraction or "0").ljust(6, "0")[:6]
    try:
        moment = datetime.strptime(f"{day} {clock}", "%Y-%m-%d %H:%M:%S")
        if zone:
            if zone == "Z":
                offset = timezone.utc
            else:
                sign = 1 if zone[0] == "+" else -1
                digits = zone[1:].replace(":", "")
                offset = timezone(sign * timedelta(hours=int(digits[:2]), minutes=int(digits[2:])))
            moment = moment.replace(tzinfo=offset)
        return moment.timestamp() + (int(micro) / 1_000_000)
    except (ValueError, OverflowError):
        return None


def _split_stamp(line: str) -> tuple[float, str] | None:
    """The line's timestamp and the text after it, or None when it has none."""
    text = line.lstrip("\ufeff")
    tag = _SOURCE_TAG_RE.match(text)
    if tag is not None:
        bracket = tag.group(1).strip()
        inline = _TIMESTAMP_RE.fullmatch(bracket)
        if inline is not None:
            stamp = _parse_stamp(inline)
            return None if stamp is None else (stamp, text[tag.end() :])
        remainder = text[tag.end() :]
        match = _TIMESTAMP_RE.match(remainder)
        if match is None:
            return None
        stamp = _parse_stamp(match)
        return None if stamp is None else (stamp, remainder[match.end() :])
    match = _TIMESTAMP_RE.match(text)
    if match is None:
        return None
    stamp = _parse_stamp(match)
    return None if stamp is None else (stamp, text[match.end() :])


def _might_be_a_record(line: str) -> bool:
    """Cheap pre-screen before the timestamp/level regexes.

    A 2 MB journal is mostly INFO lines; checking two substrings first keeps a
    full-journal read in the milliseconds instead of regex-parsing every line.
    """
    if "ERROR" in line or "CRITICAL" in line:
        return True
    lowered = line.lower()
    if "critical" in lowered:
        return True
    return any(word in lowered for word in _PLAIN_FAILURE_WORDS)


def parse_line(line: str) -> dict | None:
    """One ``{time, chat, message, code}`` record, or None for a non-error line."""
    if not _might_be_a_record(line):
        return None
    split = _split_stamp(line)
    if split is None:
        return None
    stamp, rest = split
    verbose_match = _VERBOSE_LEVEL_RE.match(rest)
    if verbose_match is not None:
        level = verbose_match.group(1)
        rest = rest[verbose_match.end() :].lstrip(" -\t")
    else:
        rest = rest.lstrip(" -\t")
        level_match = _LEVEL_RE.match(rest)
        if level_match is not None:
            level = level_match.group(1)
            rest = rest[level_match.end() :].lstrip(" -\t")
        else:
            level = ""
            lowered = rest.lower()
            if not any(word in lowered for word in _PLAIN_FAILURE_WORDS):
                return None
    if level and level not in {"ERROR", "CRITICAL"}:
        return None

    chat = ""
    session_match = _SESSION_RE.match(rest)
    if session_match is not None:
        chat = session_match.group(1)
        rest = rest[session_match.end() :]
    rest = rest.lstrip(" -\t")
    logger_match = _LOGGER_RE.match(rest)
    if logger_match is not None:
        rest = rest[logger_match.end() :]
    message = rest.strip()
    if not message:
        return None
    message = _bounded_message(message)
    return {"time": stamp, "chat": chat, "message": message, "code": classify(message)}


def _log_files(log_dir: Path) -> list[Path]:
    """Journal files in *log_dir*, oldest first.

    The order is the rotation suffix, never mtime: a rotated ``errors.log.1``
    is by definition older than ``errors.log``, and two files touched in the
    same second must not swap places.  Unrelated neighbours (``errors.log.bak``,
    ``errors.log.gz``) are ignored instead of being decoded as log text.
    """
    try:
        entries = list(Path(log_dir).iterdir())
    except OSError:
        return []
    found: list[tuple[int, Path]] = []
    for path in entries:
        match = _LOG_NAME_RE.match(path.name)
        if match is None:
            continue
        try:
            if path.is_symlink() or not path.is_file():
                continue
        except OSError:
            continue
        found.append((int(match.group(1) or 0), path))
    # Age descending: .2 (oldest), .1, then the live file; read_errors reverses.
    found.sort(key=lambda item: (-item[0], item[1].name))
    return [path for _, path in found]


def _read_lines(path: Path) -> list[str]:
    """The tail of one log file, at most ``_MAX_FILE_BYTES``.

    An oversized file is read from its end only; a broken byte is replaced, not
    raised, so one corrupt line cannot hide the rest of the journal.
    """
    try:
        size = path.stat().st_size
        with path.open("rb") as handle:
            if size > _MAX_FILE_BYTES:
                handle.seek(size - _MAX_FILE_BYTES)
                handle.readline()  # drop the partial first line
            data = handle.read(_MAX_FILE_BYTES)
    except OSError:
        return []
    return data.decode("utf-8", errors="replace").splitlines()


def read_errors(
    log_dir: Path,
    *,
    period: str = "all",
    now: float | None = None,
    limit: int = MAX_ERRORS,
) -> list[dict]:
    """Error records from *log_dir*, newest first, filtered by *period*.

    A missing log directory is an honest empty list; a read never creates it.
    Files are visited newest first, each one is read as a bounded tail, and only
    its newest records are kept — a multi-megabyte journal never decides the
    RPC's memory or CPU.
    """
    if period not in PERIODS:
        raise ValueError(f"unknown period: {period}")
    try:
        capped = max(0, int(limit))
    except (TypeError, ValueError):
        capped = MAX_ERRORS
    if capped == 0:
        return []
    current = time.time() if now is None else float(now)
    cutoff = None if period == "all" else current - _PERIOD_SECONDS[period]

    records: list[dict] = []
    seen: set[tuple[str, str, str]] = set()
    budget = _MAX_TOTAL_LINES
    for path in reversed(_log_files(Path(log_dir))):  # newest file first
        if budget <= 0:
            break
        lines = _read_lines(path)
        if len(lines) > budget:
            lines = lines[-budget:]  # keep the newest tail
        budget -= len(lines)
        file_records: list[dict] = []
        for line in lines:
            parsed = parse_line(line)
            if parsed is None:
                continue
            if cutoff is not None and parsed["time"] < cutoff:
                continue
            key = (f"{parsed['time']:.3f}", parsed["chat"], parsed["message"])
            if key in seen:
                continue
            seen.add(key)
            file_records.append(parsed)
        # A file may be written newest-first; keep its own newest records only.
        if len(file_records) > capped:
            file_records.sort(key=lambda row: row["time"], reverse=True)
            del file_records[capped:]
        records.extend(file_records)
    records.sort(key=lambda row: row["time"], reverse=True)
    return records[:capped]


def read_session_titles(state_db: Path, session_ids: set[str]) -> dict[str, str]:
    """Chat titles for *session_ids* from a profile's ``state.db``.

    Read-only by construction (``mode=ro``): a diagnostics read must not create
    or repair the store. Any failure answers ``{}`` and the caller keeps the
    session id as the chat label.
    """
    ids = {value for value in session_ids if value}
    if not ids or not Path(state_db).is_file():
        return {}
    placeholders = ",".join("?" for _ in ids)
    query = f"SELECT id, title FROM sessions WHERE id IN ({placeholders})"  # noqa: S608 - placeholders only
    connection = None
    try:
        connection = sqlite3.connect(
            f"file:{Path(state_db).as_posix()}?mode=ro", uri=True, timeout=2.0
        )
        rows = connection.execute(query, sorted(ids)).fetchall()
    except (sqlite3.Error, OSError):
        return {}
    finally:
        if connection is not None:
            connection.close()
    titles: dict[str, str] = {}
    for session_id, title in rows:
        text = str(title or "").strip()
        if text:
            titles[str(session_id)] = redact(text)
    return titles


# ── «Проверить всё» ───────────────────────────────────────────────────────────────────────────


def _core_version() -> str:
    try:
        from hermes_cli import __version__

        return str(__version__ or "").strip()
    except Exception:
        return ""


def _probe_folder(path: Path) -> tuple[bool, str]:
    """A real write probe: the row must not claim access it does not have."""
    if not path.exists():
        return False, f"Папка данных не найдена: {path}"
    if not path.is_dir():
        return False, f"Путь данных не является папкой: {path}"
    probe = path / ".prism-diagnostics-write-probe"
    try:
        probe.write_text("ok", encoding="utf-8")
    except OSError as exc:
        reason = exc.strerror or type(exc).__name__
        return False, f"Нет доступа на запись: {path} ({reason})"
    finally:
        try:
            probe.unlink()
        except OSError:
            pass
    return True, str(path)


def build_check_report(
    profile_home: Path,
    *,
    provider: str = "",
    provider_label: str = "",
    authenticated: bool = False,
    version: str = "",
    now: float | None = None,
) -> dict:
    """Three local checks and their honest verdicts. No model is contacted."""
    home = Path(profile_home)
    core_ok = home.is_dir()
    core_detail = (
        f"Core отвечает, версия {version}." if core_ok and version else
        "Core отвечает." if core_ok else
        f"Папка профиля недоступна: {home}"
    )
    folder_ok, folder_detail = _probe_folder(home)

    label = redact((provider_label or provider or "").strip())
    if not provider:
        key_ok, key_detail = False, "Активный провайдер не выбран."
    elif authenticated:
        key_ok, key_detail = True, f"Ключ провайдера {label} сохранён."
    else:
        key_ok, key_detail = False, f"Для провайдера {label} нет сохранённого ключа."

    items = [
        {"id": "core", "title": "Prism Core", "ok": core_ok, "detail": core_detail},
        {"id": "data_folder", "title": "Папка данных", "ok": folder_ok, "detail": folder_detail},
        {
            "id": "provider_key",
            "title": "Ключ активного провайдера",
            "ok": key_ok,
            "detail": key_detail,
        },
    ]
    passed = sum(1 for item in items if item["ok"])
    return {
        "checked_at": time.time() if now is None else now,
        "ok": passed == len(items),
        "passed": passed,
        "total": len(items),
        "items": items,
    }


def default_version() -> str:
    """The core's own version, for a caller that did not read it already."""
    return _core_version()
