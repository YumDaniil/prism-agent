"""Prism keyless everyday tools: clipboard, notifications, weather, timers, units, passwords.

Clipboard writes and notifications require a one-time Prism confirmation. Timers
persist in the Prism home directory and fire a macOS notification either from
their scheduling thread or when the timer list is next read.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import threading
import time
import uuid
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

from tools.prism_daily_common import (
    DailyToolError,
    daily_error_text,
    deliver_notification,
    is_macos,
    json_error,
    require_approval,
)
from tools.prism_daily_units import convert_units, generate_passwords
from tools.prism_web_common import (
    FALLBACK_ERROR_CODES,
    WebToolError,
    fetch_json,
    last_local_error,
    last_transport,
    reset_transport,
)
from tools.registry import registry

_CLIPBOARD_LIMIT = 200_000
_NOTIFY_TITLE_LIMIT = 200
_NOTIFY_MESSAGE_LIMIT = 1_000
_TIMER_LIMIT = 50
_TIMER_MAX_SECONDS = 30 * 24 * 3600
# Finished timers are history, not state. Keep cancellation history for a week
# and cap the whole store so repeated create/cancel cycles cannot grow it forever.
_TIMER_CANCELLED_RETENTION = timedelta(days=7)
_TIMER_HISTORY_LIMIT = 50
#: Finished timers are history: hidden from the default list and removed by purge.
_TIMER_FINISHED_STATUSES = frozenset({"fired", "cancelled"})


# ── clipboard ────────────────────────────────────────────────────────────────

def clipboard_tool(action: str = "read", text: str | None = None) -> str:
    """Read or write the macOS clipboard (text only)."""
    action = str(action or "read").strip().lower()
    if action not in {"read", "write"}:
        return json_error("action_invalid", action=action)
    if not is_macos():
        return json_error("platform_unsupported")
    if action == "write":
        if text is None:
            return json_error("text_required")
        payload = str(text)
        if len(payload) > _CLIPBOARD_LIMIT:
            return json_error("text_too_large", limit=_CLIPBOARD_LIMIT)
        blocked = require_approval(
            "clipboard",
            {"action": "write", "text_chars": len(payload), "text_preview": payload[:500]},
            "Записать текст в системный буфер обмена. Предыдущее содержимое будет заменено.",
        )
        if blocked:
            return blocked
        try:
            result = subprocess.run(
                ["pbcopy"], input=payload.encode("utf-8"), capture_output=True, timeout=5, check=False
            )
        except (OSError, subprocess.SubprocessError) as exc:
            return json_error("clipboard_write_failed", detail=str(exc))
        if result.returncode != 0:
            detail = result.stderr.decode("utf-8", errors="replace").strip() or f"код {result.returncode}"
            return json_error("clipboard_write_failed", detail=detail[:500])
        return json.dumps({"ok": True, "action": "write", "chars": len(payload)}, ensure_ascii=False)

    try:
        result = subprocess.run(["pbpaste"], capture_output=True, timeout=5, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        return json_error("clipboard_read_failed", detail=str(exc))
    if result.returncode != 0:
        detail = result.stderr.decode("utf-8", errors="replace").strip() or f"код {result.returncode}"
        return json_error("clipboard_read_failed", detail=detail[:500])
    raw = result.stdout.decode("utf-8", errors="replace")
    if not raw:
        return json.dumps({"ok": True, "action": "read", "text": "", "chars": 0, "truncated": False,
                           "note": daily_error_text("clipboard_empty")}, ensure_ascii=False)
    truncated = len(raw) > _CLIPBOARD_LIMIT
    return json.dumps(
        {
            "ok": True,
            "action": "read",
            "text": raw[:_CLIPBOARD_LIMIT],
            "chars": len(raw),
            "truncated": truncated,
        },
        ensure_ascii=False,
    )


# ── notify ───────────────────────────────────────────────────────────────────

def notify_tool(title: str = "Prism", message: str = "", subtitle: str = "", sound: str = "") -> str:
    """Show a macOS notification after a one-time confirmation."""
    title = str(title or "").strip()
    message = str(message or "").strip()
    subtitle = str(subtitle or "").strip()
    sound = str(sound or "").strip()
    if not title:
        return json_error("notify_title_required")
    if not message:
        return json_error("notify_message_required")
    if len(title) > _NOTIFY_TITLE_LIMIT or len(message) > _NOTIFY_MESSAGE_LIMIT:
        return json_error(
            "notify_too_long",
            title_limit=_NOTIFY_TITLE_LIMIT,
            message_limit=_NOTIFY_MESSAGE_LIMIT,
        )
    if not is_macos():
        return json_error("platform_unsupported")
    blocked = require_approval(
        "notify",
        {"title": title, "message": message, "subtitle": subtitle, "sound": sound},
        "Показать системное уведомление macOS.",
    )
    if blocked:
        return blocked
    try:
        deliver_notification(title, message, subtitle, sound)
    except DailyToolError as exc:
        return json_error(exc.code, **exc.params)
    except Exception as exc:
        return json_error("notify_failed", detail=str(exc)[:500])
    return json.dumps({"ok": True, "delivered": True, "title": title}, ensure_ascii=False)


# ── weather (Open-Meteo → met.no → wttr.in, keyless) ────────────────────────
#
# Providers are tried in order and every attempt is reported to the caller.
# No provider is authoritative: on some networks api.open-meteo.com is
# TLS-blocked while MET Norway and wttr.in answer normally, so a single
# hard-coded host would make the whole tool useless.

_WEATHER_DESCRIPTIONS: dict[int, str] = {
    0: "Ясно", 1: "Преимущественно ясно", 2: "Переменная облачность", 3: "Пасмурно",
    45: "Туман", 48: "Изморозь и туман",
    51: "Слабая морось", 53: "Морось", 55: "Сильная морось",
    56: "Слабая ледяная морось", 57: "Ледяная морось",
    61: "Слабый дождь", 63: "Дождь", 65: "Сильный дождь",
    66: "Слабый ледяной дождь", 67: "Ледяной дождь",
    71: "Слабый снег", 73: "Снег", 75: "Сильный снег", 77: "Снежные зёрна",
    80: "Слабый ливень", 81: "Ливень", 82: "Сильный ливень",
    85: "Слабый снегопад", 86: "Сильный снегопад",
    95: "Гроза", 96: "Гроза с слабым градом", 99: "Гроза с сильным градом",
}


def weather_description(code: Any) -> str:
    try:
        number = int(code)
    except (TypeError, ValueError):
        return "Неизвестно"
    return _WEATHER_DESCRIPTIONS.get(number, f"Код погоды {number}")


# MET Norway symbol_code base -> WMO code (the numbering the descriptions use).
_METNO_SYMBOLS: dict[str, int] = {
    "clearsky": 0, "fair": 1, "partlycloudy": 2, "cloudy": 3, "fog": 45,
    "lightrain": 61, "rain": 63, "heavyrain": 65,
    "lightrainshowers": 80, "rainshowers": 81, "heavyrainshowers": 82,
    "lightrainandthunder": 95, "rainandthunder": 95, "heavyrainandthunder": 99,
    "lightsleet": 66, "sleet": 67, "heavysleet": 67,
    "lightsnow": 71, "snow": 73, "heavysnow": 75,
    "lightsnowshowers": 85, "snowshowers": 86, "heavysnowshowers": 86,
}

# wttr.in (WorldWeatherOnline) condition code -> WMO code.
_WTTR_SYMBOLS: dict[int, int] = {
    113: 0, 116: 2, 119: 3, 122: 3, 143: 45, 248: 45, 260: 48,
    176: 61, 263: 51, 266: 53, 293: 61, 296: 61, 299: 63, 302: 63, 305: 65, 308: 65,
    353: 80, 356: 81, 359: 82,
    179: 71, 182: 66, 185: 56, 227: 75, 230: 75,
    317: 71, 320: 71, 323: 73, 326: 73, 329: 75, 332: 75, 335: 75, 338: 75,
    350: 77, 368: 85, 371: 86, 374: 77, 377: 77,
    281: 56, 284: 57, 311: 66, 314: 67,
    200: 95, 386: 95, 389: 96, 392: 95, 395: 96,
}

_WEATHER_NETWORK_HINT = (
    "Ни локальный, ни серверный путь не получил ответа от погодных сервисов — "
    "проверьте VPN, прокси или DNS и повторите позже. Инструмент не привязан к одному источнику."
)
#: Used when no attempt reached the server-side path.  Saying "the network
#: blocks" here would be a guess: a local-only failure does not prove that an
#: independent server could not fetch the same provider.
_WEATHER_LOCAL_ONLY_HINT = (
    "Локальные запросы к погодным сервисам не прошли, серверный путь не использовался — "
    "проверьте VPN, прокси или DNS и повторите позже."
)
_METNO_USER_AGENT = "PrismAgent weather tool (+https://prism.app)"
_NOMINATIM_USER_AGENT = "PrismAgent weather geocoder (+https://prism.app)"
_ATTEMPT_DETAIL_LIMIT = 160
#: Smallest share handed to a provider when the remaining time allows it.  A
#: provider queued behind a slow one must still get a real attempt instead of
#: the 0 ms it used to receive when the deadline was already spent.
_WEATHER_MIN_ATTEMPT_S = 4.0
#: Part of one provider's budget spent on the local transport; the rest is
#: reserved for the immediate server-side retry of the SAME provider.  Without
#: that reserve a local TLS EOF can consume the whole budget and the server
#: fallback (which works on this network) never gets a chance in the cold call.
_WEATHER_LOCAL_SHARE = 0.4
#: Smallest local probe for geocoding and forecast.  The old 40 % split gave a
#: 20 s call's first forecast provider only ~2.7 s: a real local answer taking
#: ~5 s timed out, and the 6.1 s server retry did not fit into the remainder
#: either.  Six seconds lets a 5 s local response finish with margin.
_WEATHER_MIN_LOCAL_S = 6.0
#: A slot never hands its whole length to the local leg: the server retry is
#: the only path that works when local TLS is blocked, so it keeps at least
#: this much (or half of a very small slot).
_WEATHER_MIN_SERVER_S = 0.5
#: A weather answer is only usable when its observation is recent and its first
#: daily row is today in the location's own time zone.  When local TLS is
#: blocked, the server-side fallback can replay a day-old cached body; without
#: this check the tool reported that body as a normal success.
_WEATHER_MAX_AGE = timedelta(hours=3)
_WEATHER_FUTURE_SKEW = timedelta(hours=3)
#: Query value appended to Open-Meteo forecast requests so no cache layer
#: (web_extract memo, CDN, provider edge) can replay an older body.  MET Norway
#: and wttr.in reject unknown query parameters with 400/500, so they rely on
#: ``server_cachebust=True`` and their own short-lived cache headers instead.
_WEATHER_CACHEBUST_PARAM = "_prism_nocache"
_WEATHER_STALE_HINT = (
    "Свежих данных нет ни у одного источника: старый ответ не выдан как текущий. "
    "Проверьте время на устройстве и повторите запрос позже; если ошибка повторяется, "
    "источник отдаёт устаревший кэш."
)


@dataclass(frozen=True)
class _WeatherAttempt:
    """One provider call, kept so the model can report what actually happened."""

    stage: str
    provider: str
    status: str
    elapsed_ms: int = 0
    code: str = ""
    detail: str = ""
    source: str = ""
    #: Time the attempt was allowed to take.  ``0`` means it never started: a
    #: provider skipped for lack of budget must not look like a real timeout.
    budget_ms: int = 0
    #: True when the server-side path was actually tried for this attempt.
    server_attempted: bool = False
    #: ``{code, message}`` when this attempt was served by the server-side
    #: fallback: tells the model WHY the local request did not work (TLS, DNS,
    #: timeout) instead of silently presenting a healthy provider.
    local_error: dict[str, str] | None = None

    def as_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "stage": self.stage,
            "provider": self.provider,
            "status": self.status,
            "elapsed_ms": self.elapsed_ms,
        }
        if self.budget_ms:
            data["budget_ms"] = self.budget_ms
        if self.server_attempted:
            data["server_attempted"] = True
        if self.source:
            data["source"] = self.source
        if self.local_error:
            data["local_error"] = dict(self.local_error)
        if self.code:
            data["code"] = self.code
        if self.detail:
            data["detail"] = self.detail
        return data


def _attempt_summary(attempts: list[_WeatherAttempt]) -> str:
    parts: list[str] = []
    for attempt in attempts:
        if attempt.status == "ok":
            parts.append(f"{attempt.provider}: ок")
        elif attempt.status == "stale_data":
            parts.append(f"{attempt.provider}: устаревшие данные")
        elif attempt.status == "empty":
            parts.append(f"{attempt.provider}: не найдено")
        else:
            reason = attempt.detail or attempt.code or "ошибка"
            parts.append(f"{attempt.provider}: {reason}")
    return "; ".join(parts) or "попыток не было"


def _describe_failure(exc: BaseException) -> tuple[str, str]:
    if isinstance(exc, (WebToolError, DailyToolError)):
        return exc.code, str(exc)[:_ATTEMPT_DETAIL_LIMIT]
    if isinstance(exc, TimeoutError):
        # The per-attempt wall-clock deadline, not a provider-specific failure.
        return "timeout", (str(exc) or "попытка не уложилась в бюджет")[:_ATTEMPT_DETAIL_LIMIT]
    return exc.__class__.__name__, (str(exc) or exc.__class__.__name__)[:_ATTEMPT_DETAIL_LIMIT]


def _server_local_error() -> dict[str, str] | None:
    """The local failure behind a server-served attempt, or ``None``."""
    if last_transport() != "server_fetch":
        return None
    return last_local_error()


def _server_path_attempted(exc: BaseException) -> bool:
    """Whether ``fetch_with_fallback`` must have tried the server leg.

    A transport failure raised by :func:`tools.prism_web_common.fetch` carries
    ``transport_reason`` (TLS/DNS/timeout); :func:`fetch_json` then retries the
    same URL through ``server_fetch`` before re-raising.  A cached failure
    (``exc.cached``) was replayed from a host already marked local-failed, so
    its server retry is the only path that ran.  Weather payloads use this to
    avoid claiming "the network blocks" when no server path was ever tried.
    """
    if not isinstance(exc, WebToolError):
        return False
    if getattr(exc, "cached", False):
        return True
    reason = str(getattr(exc, "transport_reason", "") or "")
    return bool(reason) and str(exc.code or "") in FALLBACK_ERROR_CODES


def _weather_timeouts(
    budget: float, *, min_local: float = _WEATHER_MIN_LOCAL_S
) -> tuple[float, float]:
    """Split one provider's slot into ``(local_timeout, server_timeout)``.

    Both legs of the SAME provider share its slice.  The local probe now gets
    ``max(min_local, 40 %)`` of the slot, capped by the slot minus a small
    server reserve; the remainder is kept for the immediate server-side
    retry.  The old 40 % split gave a 20 s call's first forecast provider
    ~2.7 s, so a 5 s local answer timed out and the 6.1 s server retry did not
    fit either.  The two values always add up to *budget*, so a provider can
    never stretch the caller's deadline.  A token server slice is preserved
    even on tiny slots because the server leg is the only path that works
    when local TLS is blocked.
    """
    total = max(0.0, float(budget))
    if total <= 0:
        return 0.0, 0.0
    reserve = min(_WEATHER_MIN_SERVER_S, total * (1.0 - _WEATHER_LOCAL_SHARE))
    preferred = max(float(min_local), total * _WEATHER_LOCAL_SHARE)
    local = max(0.0, min(preferred, total - reserve))
    return local, total - local


def _call_with_deadline(call, seconds: float, provider: str):
    """Run one provider attempt under a hard wall-clock deadline.

    httpx timeouts cover a single socket operation; a slow TLS handshake plus a
    server-side fallback can still run far past the slot the scheduler reserved
    (17.5 s against a 6.5 s budget in the 0.1.7.20 self-test).  The attempt runs
    on a worker thread and is abandoned when the budget is gone.

    Transport bookkeeping lives in ContextVars, so the worker runs a *copy* of
    the caller's context and its recorded transport/local-error values are copied
    back — otherwise every attempt would look like it never touched the network.
    """
    import concurrent.futures
    import contextvars

    from tools import prism_web_common as web_common

    if seconds <= 0:
        raise TimeoutError(f"{provider}: бюджет попытки исчерпан")
    context = contextvars.copy_context()
    pool = concurrent.futures.ThreadPoolExecutor(max_workers=1)
    future = pool.submit(context.run, call)
    try:
        value = future.result(timeout=seconds)
    except concurrent.futures.TimeoutError as exc:
        future.cancel()
        raise TimeoutError(
            f"{provider}: попытка не уложилась в бюджет {seconds:.1f} с"
        ) from exc
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    for var in (web_common._LAST_TRANSPORT, web_common._LAST_LOCAL_ERROR):
        try:
            var.set(context.get(var))
        except LookupError:
            pass
    return value


def _budget(
    deadline: float, cap: float = 12.0, later: int = 0, *,
    min_local: float = 0.0,
) -> float:
    """Seconds left for one attempt, shared fairly with providers behind it.

    ``later`` is the number of providers still queued behind this one.  The
    remaining time is divided by all remaining slots; while at least
    ``_WEATHER_MIN_ATTEMPT_S`` per slot is available every provider is
    guaranteed that floor.  When the deadline is already so close that the
    floor does not fit, the plain ``remaining / slots`` share is used, so a
    later provider still gets a non-zero slice instead of 0 ms.  Returns 0
    only when the deadline has actually passed.

    ``min_local`` reallocates the slots around the local probe: when the even
    share is too small to fit one (for example after a slow geocode), the
    current provider still receives ``min_local`` plus a server reserve and
    the providers behind it share what is left.  Every later provider keeps
    at least the server reserve, so the 0.1.7.14 regression (a provider
    reported at 0 ms without ever being called) cannot come back.
    """
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        return 0.0
    slots = max(1, later + 1)
    share = remaining / slots
    if remaining >= _WEATHER_MIN_ATTEMPT_S * slots:
        share = max(share, _WEATHER_MIN_ATTEMPT_S)
    if min_local > 0:
        floor = float(min_local) + _WEATHER_MIN_SERVER_S
        if remaining >= floor + _WEATHER_MIN_SERVER_S * later:
            share = max(share, floor)
    return min(cap, remaining, share)


def _coords(latitude: Any, longitude: Any) -> tuple[float, float]:
    try:
        lat = float(latitude)
        lon = float(longitude)
    except (TypeError, ValueError) as exc:
        raise DailyToolError("coordinates_invalid") from exc
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise DailyToolError("coordinates_invalid")
    return lat, lon


def _location_payload(place: dict[str, Any] | None, lat: float, lon: float) -> dict[str, Any]:
    if place:
        return dict(place)
    return {"name": f"{lat:.4f}, {lon:.4f}", "latitude": lat, "longitude": lon}


def _weather_timezone(name: Any, longitude: float) -> Any:
    """IANA zone from geocoding, else a longitude estimate (whole hours)."""
    if name:
        try:
            from zoneinfo import ZoneInfo

            return ZoneInfo(str(name))
        except Exception:
            pass
    hours = max(-12, min(14, int(round(float(longitude) / 15.0))))
    return timezone(timedelta(hours=hours))


def _weather_now() -> datetime:
    """Clock seam: tests freeze it instead of rewriting provider fixtures."""
    return datetime.now(timezone.utc)


def _weather_tzinfo(forecast: dict[str, Any]) -> Any:
    """The location's time zone from the payload, else a longitude estimate."""
    zone = str((forecast or {}).get("timezone") or "").strip()
    location = (forecast or {}).get("location")
    place = location if isinstance(location, dict) else {}
    if not zone:
        zone = str(place.get("timezone") or "").strip()
    try:
        longitude = float(place.get("longitude"))
    except (TypeError, ValueError):
        longitude = 0.0
    return _weather_timezone(zone or None, longitude)


def _weather_moment(value: Any, tzinfo: Any) -> datetime | None:
    """Parse a provider timestamp; naive values are local to *tzinfo*.

    Handles Open-Meteo's ``2026-11-16T16:30``, MET Norway's
    ``2026-11-16T13:00:00Z`` and wttr.in's ``2026-11-16 04:00 PM``.
    """
    text = str(value or "").strip()
    if not text:
        return None
    parsed: datetime | None = None
    try:
        parsed = datetime.fromisoformat(text[:-1] + "+00:00" if text.endswith("Z") else text)
    except ValueError:
        match = re.match(
            r"^(\d{4})-(\d{2})-(\d{2})[ T](\d{1,2}):(\d{2})(?::(\d{2}))?\s*([AP]M)?$",
            text,
            re.IGNORECASE,
        )
        if not match:
            return None
        hour = int(match.group(4))
        suffix = (match.group(7) or "").upper()
        if suffix == "PM" and hour != 12:
            hour += 12
        elif suffix == "AM" and hour == 12:
            hour = 0
        try:
            parsed = datetime(
                int(match.group(1)), int(match.group(2)), int(match.group(3)),
                hour, int(match.group(5)), int(match.group(6) or 0),
            )
        except ValueError:
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=tzinfo)
    return parsed


def _weather_date(value: Any) -> date | None:
    try:
        return date.fromisoformat(str(value or "").strip()[:10])
    except ValueError:
        return None


def _weather_freshness(
    forecast: dict[str, Any], *, now: datetime | None = None
) -> tuple[bool, str, str]:
    """``(fresh, code, detail)`` for one provider payload.

    A payload is stale when its observation is more than three hours old (or
    suspiciously far in the future), or when its first daily row is not today
    in the location's time zone.  A day-old server-side cached body fails both
    checks; the caller must try the next provider instead of showing it.
    """
    tzinfo = _weather_tzinfo(forecast)
    current = forecast.get("current") if isinstance(forecast.get("current"), dict) else {}
    moment = _weather_moment(current.get("time"), tzinfo)
    if moment is None:
        return False, "current_time_missing", "нет отметки времени наблюдения"
    reference = (now or _weather_now()).astimezone(timezone.utc)
    age = reference - moment.astimezone(timezone.utc)
    if age > _WEATHER_MAX_AGE:
        hours = age.total_seconds() / 3600.0
        return (
            False,
            "current_time_old",
            f"наблюдение {moment.isoformat()} устарело на {hours:.1f} ч",
        )
    if age < -_WEATHER_FUTURE_SKEW:
        return False, "current_time_future", f"наблюдение {moment.isoformat()} в будущем"

    daily = forecast.get("daily") if isinstance(forecast.get("daily"), list) else []
    first = daily[0] if daily and isinstance(daily[0], dict) else {}
    first_date = _weather_date(first.get("date"))
    expected = reference.astimezone(tzinfo).date()
    if first_date is None:
        return False, "daily_missing", "нет первой даты дневного прогноза"
    if first_date != expected:
        return (
            False,
            "daily_date_not_today",
            f"daily[0]={first_date.isoformat()}, ожидалось {expected.isoformat()}",
        )
    return True, "", ""


def _weather_cachebust_params() -> dict[str, str]:
    """A unique query value that defeats every cache layer on Open-Meteo."""
    return {_WEATHER_CACHEBUST_PARAM: str(time.time_ns())}


def _weather_temp(value: Any, imperial: bool) -> Any:
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return round(number * 9.0 / 5.0 + 32.0, 1) if imperial else round(number, 1)


def _weather_speed(value: Any, imperial: bool, *, from_ms: bool = False) -> Any:
    if value is None:
        return None
    try:
        number = float(value) * (3.6 if from_ms else 1.0)
    except (TypeError, ValueError):
        return None
    return round(number * 0.621371192, 1) if imperial else round(number, 1)


def _weather_precip(value: Any, imperial: bool) -> Any:
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return round(number / 25.4, 2) if imperial else round(number, 2)


def _weather_units(imperial: bool) -> dict[str, str]:
    return {
        "temperature": "°F" if imperial else "°C",
        "wind_speed": "mph" if imperial else "km/h",
        "precipitation": "inch" if imperial else "mm",
    }


def _int_or_none(value: Any) -> Any:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _clock_minutes(value: Any) -> int | None:
    """Minutes since midnight from ``07:57 AM`` or ``2026-11-13 3:20 PM``."""
    match = re.search(r"(\d{1,2}):(\d{2})\s*([AP]M)?", str(value or ""), re.IGNORECASE)
    if not match:
        return None
    hour = int(match.group(1))
    minute = int(match.group(2))
    suffix = (match.group(3) or "").upper()
    if suffix == "PM" and hour != 12:
        hour += 12
    elif suffix == "AM" and hour == 12:
        hour = 0
    return hour * 60 + minute if hour < 24 else None


def _metno_code(symbol: Any) -> Any:
    base = str(symbol or "").strip().lower()
    for suffix in ("_day", "_night", "_polar_twilight"):
        if base.endswith(suffix):
            base = base[: -len(suffix)]
            break
    return _METNO_SYMBOLS.get(base)


def _wttr_code(value: Any) -> Any:
    try:
        number = int(float(value))
    except (TypeError, ValueError):
        return None
    return _WTTR_SYMBOLS.get(number)


# ── geocoding providers ─────────────────────────────────────────────────────

def _geocode_open_meteo(name: str, timeout: float) -> dict[str, Any] | None:
    local_timeout, server_timeout = _weather_timeouts(timeout)
    data = fetch_json(
        "https://geocoding-api.open-meteo.com/v1/search",
        params={"name": name, "count": 1, "language": "ru", "format": "json"},
        timeout=local_timeout,
        server_timeout=server_timeout,
        server_fallback=True,
    )
    results = data.get("results") if isinstance(data, dict) else None
    if not results:
        return None
    first = results[0] if isinstance(results[0], dict) else {}
    try:
        lat, lon = float(first["latitude"]), float(first["longitude"])
    except (KeyError, TypeError, ValueError):
        return None
    return {
        "name": first.get("name") or name,
        "country": first.get("country", ""),
        "admin1": first.get("admin1", ""),
        "timezone": first.get("timezone", ""),
        "latitude": lat,
        "longitude": lon,
    }


def _geocode_nominatim(name: str, timeout: float) -> dict[str, Any] | None:
    local_timeout, server_timeout = _weather_timeouts(timeout)
    data = fetch_json(
        "https://nominatim.openstreetmap.org/search",
        params={
            "q": name,
            "format": "jsonv2",
            "limit": 1,
            "addressdetails": 1,
            "accept-language": "ru",
        },
        headers={"User-Agent": _NOMINATIM_USER_AGENT},
        timeout=local_timeout,
        server_timeout=server_timeout,
        server_fallback=True,
    )
    if not isinstance(data, list) or not data:
        return None
    first = data[0] if isinstance(data[0], dict) else {}
    try:
        lat, lon = float(first["lat"]), float(first["lon"])
    except (KeyError, TypeError, ValueError):
        return None
    address = first.get("address") if isinstance(first.get("address"), dict) else {}
    display = str(first.get("display_name") or "")
    return {
        "name": first.get("name") or display.split(",")[0] or name,
        "country": address.get("country", ""),
        "admin1": address.get("state") or address.get("region") or "",
        "timezone": "",
        "latitude": lat,
        "longitude": lon,
    }


# ── forecast providers ──────────────────────────────────────────────────────

def _open_meteo_weather(
    lat: float, lon: float, days: int, units: str, timeout: float, place: dict[str, Any] | None
) -> dict[str, Any]:
    """Open-Meteo forecast (primary: ready-made daily aggregates)."""
    params: dict[str, Any] = {
        "latitude": lat,
        "longitude": lon,
        "current": "temperature_2m,relative_humidity_2m,apparent_temperature,is_day,precipitation,"
                   "weather_code,cloud_cover,wind_speed_10m,wind_direction_10m,wind_gusts_10m",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_sum,"
                 "precipitation_probability_max,sunrise,sunset,wind_speed_10m_max",
        "timezone": "auto",
        "forecast_days": days,
    }
    if units == "imperial":
        params.update({
            "temperature_unit": "fahrenheit",
            "wind_speed_unit": "mph",
            "precipitation_unit": "inch",
        })
    # A unique query value makes the request uncacheable at every layer: the
    # server-side extract memo, a CDN, and Open-Meteo's own edge cache.
    params.update(_weather_cachebust_params())
    local_timeout, server_timeout = _weather_timeouts(timeout)
    forecast = fetch_json(
        "https://api.open-meteo.com/v1/forecast",
        params=params,
        timeout=local_timeout,
        server_timeout=server_timeout,
        server_cachebust=True,
        server_fallback=True,
    )
    if not isinstance(forecast, dict) or "current" not in forecast:
        raise DailyToolError("weather_bad_response")
    current = forecast.get("current") or {}
    daily = forecast.get("daily") or {}
    dates = daily.get("time") or []
    rows: list[dict[str, Any]] = []
    for index, date in enumerate(dates[:days]):
        def at(key: str) -> Any:
            values = daily.get(key) or []
            return values[index] if index < len(values) else None

        code = at("weather_code")
        rows.append({
            "date": date,
            "weather_code": code,
            "description": weather_description(code),
            "temperature_max": at("temperature_2m_max"),
            "temperature_min": at("temperature_2m_min"),
            "precipitation_sum": at("precipitation_sum"),
            "precipitation_probability": at("precipitation_probability_max"),
            "wind_speed_max": at("wind_speed_10m_max"),
            "sunrise": at("sunrise"),
            "sunset": at("sunset"),
        })
    current_code = current.get("weather_code")
    return {
        "ok": True,
        "location": _location_payload(place, lat, lon),
        "timezone": forecast.get("timezone", ""),
        "current": {
            "time": current.get("time"),
            "temperature": current.get("temperature_2m"),
            "apparent_temperature": current.get("apparent_temperature"),
            "humidity": current.get("relative_humidity_2m"),
            "precipitation": current.get("precipitation"),
            "weather_code": current_code,
            "description": weather_description(current_code),
            "cloud_cover": current.get("cloud_cover"),
            "wind_speed": current.get("wind_speed_10m"),
            "wind_direction": current.get("wind_direction_10m"),
            "wind_gusts": current.get("wind_gusts_10m"),
            "is_day": bool(current.get("is_day", 1)),
        },
        "daily": rows,
        "units": {
            "temperature": forecast.get("current_units", {}).get("temperature_2m", ""),
            "wind_speed": forecast.get("current_units", {}).get("wind_speed_10m", ""),
            "precipitation": forecast.get("current_units", {}).get("precipitation", ""),
        },
        "source": "open-meteo.com",
    }


def _metno_weather(
    lat: float, lon: float, days: int, units: str, timeout: float, place: dict[str, Any] | None
) -> dict[str, Any]:
    """MET Norway locationforecast: hourly series aggregated into local days."""
    local_timeout, server_timeout = _weather_timeouts(timeout)
    data = fetch_json(
        "https://api.met.no/weatherapi/locationforecast/2.0/complete",
        params={"lat": f"{lat:.4f}", "lon": f"{lon:.4f}"},
        headers={"User-Agent": _METNO_USER_AGENT},
        timeout=local_timeout,
        server_timeout=server_timeout,
        server_cachebust=True,
        server_fallback=True,
    )
    try:
        series = data["properties"]["timeseries"]
    except (KeyError, TypeError):
        raise DailyToolError("weather_bad_response") from None
    if not isinstance(series, list) or not series:
        raise DailyToolError("weather_bad_response")

    imperial = units == "imperial"
    tzinfo = _weather_timezone((place or {}).get("timezone"), lon)
    buckets: dict[str, dict[str, Any]] = {}
    current: tuple[dict[str, Any], dict[str, Any]] | None = None

    for entry in series:
        if not isinstance(entry, dict):
            continue
        moment = _parse_iso(str(entry.get("time") or ""))
        block = entry.get("data") if isinstance(entry.get("data"), dict) else {}
        instant = block.get("instant") if isinstance(block.get("instant"), dict) else {}
        details = instant.get("details") if isinstance(instant.get("details"), dict) else {}
        if moment is None or "air_temperature" not in details:
            continue
        if current is None:
            current = (entry, details)
        day = moment.astimezone(tzinfo).date().isoformat()
        bucket = buckets.setdefault(
            day, {"temps": [], "wind": [], "gusts": [], "precip": 0.0, "symbols": Counter()}
        )
        try:
            bucket["temps"].append(float(details["air_temperature"]))
        except (TypeError, ValueError):
            pass
        for key, target in (("wind_speed", "wind"), ("wind_speed_of_gust", "gusts")):
            if details.get(key) is not None:
                try:
                    bucket[target].append(float(details[key]))
                except (TypeError, ValueError):
                    pass
        period = block.get("next_1_hours") or block.get("next_6_hours") or {}
        if isinstance(period, dict):
            summary = period.get("summary") if isinstance(period.get("summary"), dict) else {}
            symbol = summary.get("symbol_code")
            if symbol:
                bucket["symbols"][str(symbol)] += 1
            period_details = period.get("details") if isinstance(period.get("details"), dict) else {}
            amount = period_details.get("precipitation_amount")
            if amount is not None:
                try:
                    bucket["precip"] += float(amount)
                except (TypeError, ValueError):
                    pass

    if current is None or not buckets:
        raise DailyToolError("weather_bad_response")

    entry, details = current
    block = entry.get("data") or {}
    period = block.get("next_1_hours") or block.get("next_6_hours") or {}
    summary = period.get("summary") if isinstance(period, dict) and isinstance(period.get("summary"), dict) else {}
    current_symbol = str(summary.get("symbol_code") or "")
    current_code = _metno_code(current_symbol)
    period_details = period.get("details") if isinstance(period, dict) and isinstance(period.get("details"), dict) else {}

    rows: list[dict[str, Any]] = []
    for day in sorted(buckets)[:days]:
        bucket = buckets[day]
        symbol = bucket["symbols"].most_common(1)[0][0] if bucket["symbols"] else ""
        code = _metno_code(symbol)
        temps = bucket["temps"]
        winds = bucket["wind"]
        rows.append({
            "date": day,
            "weather_code": code,
            "description": weather_description(code),
            "temperature_max": _weather_temp(max(temps), imperial) if temps else None,
            "temperature_min": _weather_temp(min(temps), imperial) if temps else None,
            "precipitation_sum": _weather_precip(bucket["precip"], imperial),
            "precipitation_probability": None,
            "wind_speed_max": _weather_speed(max(winds), imperial, from_ms=True) if winds else None,
            "sunrise": None,
            "sunset": None,
        })

    return {
        "ok": True,
        "location": _location_payload(place, lat, lon),
        "timezone": getattr(tzinfo, "key", None) or str(tzinfo),
        "current": {
            "time": entry.get("time"),
            "temperature": _weather_temp(details.get("air_temperature"), imperial),
            "apparent_temperature": None,
            "humidity": _int_or_none(details.get("relative_humidity")),
            "precipitation": _weather_precip(period_details.get("precipitation_amount"), imperial),
            "weather_code": current_code,
            "description": weather_description(current_code),
            "cloud_cover": _int_or_none(details.get("cloud_area_fraction")),
            "wind_speed": _weather_speed(details.get("wind_speed"), imperial, from_ms=True),
            "wind_direction": _int_or_none(details.get("wind_from_direction")),
            "wind_gusts": _weather_speed(details.get("wind_speed_of_gust"), imperial, from_ms=True),
            "is_day": not current_symbol.endswith("_night"),
        },
        "daily": rows,
        "units": _weather_units(imperial),
        "source": "met.no",
        # met.no's locationforecast does not publish these fields. Say so
        # explicitly: a bare null reads as "no data" rather than "this provider
        # has no such metric".
        "unsupported_fields": [
            "apparent_temperature",
            "sunrise",
            "sunset",
            "precipitation_probability",
        ],
    }


def _wttr_weather(
    location: str | None, lat: float | None, lon: float | None,
    days: int, units: str, timeout: float,
) -> dict[str, Any]:
    """wttr.in JSON (last resort; also geocodes a city name by itself)."""
    query = f"{lat:.4f},{lon:.4f}" if lat is not None and lon is not None else str(location or "").strip()
    if not query:
        raise DailyToolError("location_required")
    local_timeout, server_timeout = _weather_timeouts(timeout)
    data = fetch_json(
        f"https://wttr.in/{quote(query, safe=',')}",
        params={"format": "j1"},
        timeout=local_timeout,
        server_timeout=server_timeout,
        server_cachebust=True,
        server_fallback=True,
    )
    if not isinstance(data, dict) or not data.get("current_condition"):
        raise DailyToolError("weather_bad_response")

    imperial = units == "imperial"
    current_raw = (data.get("current_condition") or [{}])[0] or {}
    code = _wttr_code(current_raw.get("weatherCode"))

    nearest = (data.get("nearest_area") or [{}])[0] or {}
    try:
        nlat = float((nearest.get("latitude") or [{}])[0].get("value"))
        nlon = float((nearest.get("longitude") or [{}])[0].get("value"))
    except (TypeError, ValueError, IndexError, AttributeError):
        nlat, nlon = lat, lon

    place: dict[str, Any] = {}
    if nlat is not None and nlon is not None:
        area = (nearest.get("areaName") or [{}])[0] or {}
        country = (nearest.get("country") or [{}])[0] or {}
        region = (nearest.get("region") or [{}])[0] or {}
        place = {
            "name": area.get("value") or str(location or f"{nlat:.4f}, {nlon:.4f}"),
            "country": country.get("value", ""),
            "admin1": region.get("value", ""),
            "timezone": "",
            "latitude": nlat,
            "longitude": nlon,
        }

    today = ((data.get("weather") or [{}])[0] or {})
    astronomy = (today.get("astronomy") or [{}])[0] or {}
    now_minutes = _clock_minutes(current_raw.get("localObsDateTime"))
    sunrise_minutes = _clock_minutes(astronomy.get("sunrise"))
    sunset_minutes = _clock_minutes(astronomy.get("sunset"))
    if None not in (now_minutes, sunrise_minutes, sunset_minutes):
        is_day = sunrise_minutes <= now_minutes < sunset_minutes
    else:
        is_day = True

    rows: list[dict[str, Any]] = []
    for day in (data.get("weather") or [])[:days]:
        if not isinstance(day, dict):
            continue
        hourly = [item for item in (day.get("hourly") or []) if isinstance(item, dict)]
        codes = Counter(_wttr_code(item.get("weatherCode")) for item in hourly if item.get("weatherCode"))
        day_code = codes.most_common(1)[0][0] if codes else None
        precipitation = 0.0
        for item in hourly:
            try:
                precipitation += float(item.get("precipMM") or 0)
            except (TypeError, ValueError):
                pass
        probabilities = [_int_or_none(item.get("chanceofrain")) or 0 for item in hourly]
        winds = [_weather_speed(item.get("windspeedKmph"), False) or 0 for item in hourly]
        day_astronomy = (day.get("astronomy") or [{}])[0] or {}
        rows.append({
            "date": day.get("date"),
            "weather_code": day_code,
            "description": weather_description(day_code),
            "temperature_max": _weather_temp(day.get("maxtempC"), imperial),
            "temperature_min": _weather_temp(day.get("mintempC"), imperial),
            "precipitation_sum": _weather_precip(precipitation, imperial),
            "precipitation_probability": max(probabilities) if probabilities else None,
            "wind_speed_max": _weather_speed(max(winds), imperial) if winds else None,
            "sunrise": day_astronomy.get("sunrise"),
            "sunset": day_astronomy.get("sunset"),
        })

    return {
        "ok": True,
        "location": place or {"name": str(location or query)},
        "timezone": "",
        "current": {
            "time": current_raw.get("localObsDateTime", ""),
            "temperature": _weather_temp(current_raw.get("temp_C"), imperial),
            "apparent_temperature": _weather_temp(current_raw.get("FeelsLikeC"), imperial),
            "humidity": _int_or_none(current_raw.get("humidity")),
            "precipitation": _weather_precip(current_raw.get("precipMM"), imperial),
            "weather_code": code,
            "description": weather_description(code),
            "cloud_cover": _int_or_none(current_raw.get("cloudcover")),
            "wind_speed": _weather_speed(current_raw.get("windspeedKmph"), imperial),
            "wind_direction": _int_or_none(current_raw.get("winddirDegree")),
            "wind_gusts": _weather_speed(
                current_raw.get("WindGustKmph") or current_raw.get("windspeedGustKmph"), imperial
            ),
            "is_day": is_day,
        },
        "daily": rows,
        "units": _weather_units(imperial),
        "source": "wttr.in",
    }


# ── provider chain ──────────────────────────────────────────────────────────

def weather_tool(
    location: str | None = None,
    latitude: Any = None,
    longitude: Any = None,
    days: int = 3,
    units: str = "metric",
    timeout: float = 20.0,
) -> str:
    """Current weather and a short forecast; several keyless providers are tried."""
    try:
        days = int(days)
    except (TypeError, ValueError):
        return json_error("days_invalid")
    if not 1 <= days <= 7:
        return json_error("days_invalid")
    units = str(units or "metric").strip().lower()
    if units not in {"metric", "imperial"}:
        return json_error("units_invalid")
    location_text = str(location or "").strip()
    if not location_text and (latitude is None or longitude is None):
        return json_error("location_required")

    try:
        wait = min(60.0, float(timeout))
    except (TypeError, ValueError):
        wait = 20.0
    if not wait > 0:
        wait = 20.0
    deadline = time.monotonic() + wait
    attempts: list[_WeatherAttempt] = []

    place: dict[str, Any] = {}
    lat: float | None = None
    lon: float | None = None
    if latitude is not None and longitude is not None:
        try:
            lat, lon = _coords(latitude, longitude)
        except DailyToolError as exc:
            return json_error(exc.code, **exc.params)

    if location_text:
        geocoders = (
            ("open-meteo-geocoding", _geocode_open_meteo),
            ("nominatim.openstreetmap.org", _geocode_nominatim),
        )
        for provider, geocoder in geocoders:
            started = time.monotonic()
            reset_transport()
            geocode_budget = _budget(
                deadline, 10.0, later=1, min_local=_WEATHER_MIN_LOCAL_S
            )
            if geocode_budget <= 0:
                attempts.append(_WeatherAttempt(
                    "geocode", provider, "failed", 0, "skipped_no_budget",
                    "бюджет времени исчерпан; попытка не начиналась",
                ))
                continue
            try:
                found = geocoder(location_text, geocode_budget)
            except Exception as exc:
                code, detail = _describe_failure(exc)
                served_by_server = _server_local_error() is not None
                server_tried = served_by_server or _server_path_attempted(exc)
                attempts.append(_WeatherAttempt(
                    "geocode", provider, "failed", int((time.monotonic() - started) * 1000), code, detail,
                    budget_ms=round(geocode_budget * 1000),
                    server_attempted=server_tried,
                    local_error=_server_local_error(),
                ))
                continue
            elapsed = int((time.monotonic() - started) * 1000)
            transport = last_transport()
            local_error = _server_local_error()
            if found is None:
                attempts.append(_WeatherAttempt(
                    "geocode", provider, "empty", elapsed,
                    budget_ms=round(geocode_budget * 1000),
                    server_attempted=transport == "server_fetch",
                    local_error=local_error,
                ))
                continue
            attempts.append(_WeatherAttempt(
                "geocode", provider, "ok", elapsed,
                budget_ms=round(geocode_budget * 1000),
                server_attempted=transport == "server_fetch",
                source=transport if transport == "server_fetch" else "",
                local_error=local_error,
            ))
            place = found
            lat, lon = found["latitude"], found["longitude"]
            break
        if not place:
            answered = [item for item in attempts if item.stage == "geocode" and item.status == "empty"]
            if answered and len(answered) == len(geocoders):
                return json_error(
                    "location_not_found",
                    location=location_text,
                    attempts=[item.as_dict() for item in attempts],
                )
            # Geocoders were unreachable: wttr.in can still resolve the name itself.

    # Geocoding is a separate stage; the final weather hint describes the
    # forecast providers, so only their attempts decide which path was tried.
    server_path_tried = False

    providers: list[tuple[str, Any]] = []
    if lat is not None and lon is not None:
        providers.append(("open-meteo.com", lambda wait_for: _open_meteo_weather(
            lat, lon, days, units, wait_for, place)))
        providers.append(("met.no", lambda wait_for: _metno_weather(
            lat, lon, days, units, wait_for, place)))
    if location_text or (lat is not None and lon is not None):
        providers.append(("wttr.in", lambda wait_for: _wttr_weather(
            location_text or None, lat, lon, days, units, wait_for)))

    for index, (provider, call) in enumerate(providers):
        attempt_budget = _budget(
            deadline, 12.0, later=len(providers) - index - 1,
            min_local=_WEATHER_MIN_LOCAL_S,
        )
        # A sliver of time left after an overrun is not an attempt: starting it
        # only produces an immediate deadline hit and hides the real reason.
        if attempt_budget < 0.2:
            # The attempt never started.  "deadline_exceeded" would claim a
            # timeout that did not happen; name the actual reason instead.
            attempts.append(_WeatherAttempt(
                "forecast", provider, "failed", 0, "skipped_no_budget",
                "бюджет времени исчерпан; попытка не начиналась",
            ))
            continue
        started = time.monotonic()
        reset_transport()
        try:
            forecast = _call_with_deadline(lambda: call(attempt_budget), attempt_budget, provider)
        except Exception as exc:
            code, detail = _describe_failure(exc)
            served_by_server = _server_local_error() is not None
            server_tried = served_by_server or _server_path_attempted(exc)
            server_path_tried = server_path_tried or server_tried
            attempts.append(_WeatherAttempt(
                "forecast", provider, "failed", int((time.monotonic() - started) * 1000), code, detail,
                budget_ms=round(attempt_budget * 1000),
                server_attempted=server_tried,
                local_error=_server_local_error(),
            ))
            continue
        transport = last_transport()
        local_error = _server_local_error()
        if local_error is not None or transport == "server_fetch":
            server_path_tried = True
        if not isinstance(forecast, dict) or not forecast.get("current"):
            attempts.append(_WeatherAttempt(
                "forecast", provider, "failed", int((time.monotonic() - started) * 1000),
                "weather_bad_response", "пустой ответ",
                budget_ms=round(attempt_budget * 1000),
                server_attempted=transport == "server_fetch",
                local_error=local_error,
            ))
            continue
        elapsed = int((time.monotonic() - started) * 1000)
        fresh, stale_code, stale_detail = _weather_freshness(forecast)
        if not fresh:
            # A cached body can be a day old. Never present it as success:
            # record why and give the next provider the remaining budget.
            attempts.append(_WeatherAttempt(
                "forecast", provider, "stale_data", elapsed,
                stale_code or "stale_data", stale_detail,
                budget_ms=round(attempt_budget * 1000),
                server_attempted=transport == "server_fetch",
                source=transport if transport == "server_fetch" else "",
                local_error=local_error,
            ))
            continue
        attempts.append(_WeatherAttempt(
            "forecast", provider, "ok", elapsed,
            budget_ms=round(attempt_budget * 1000),
            server_attempted=transport == "server_fetch",
            source=transport if transport == "server_fetch" else "",
            local_error=local_error,
        ))
        if transport == "server_fetch":
            # Keep the vendor visible, but make the transport explicit for the model.
            forecast["provider"] = forecast.get("source") or provider
            forecast["source"] = "server_fetch"
            forecast["fetch_source"] = "server_fetch"
            if local_error:
                forecast["local_error"] = dict(local_error)
        else:
            # Same key on both paths: a caller measuring "did the local budget
            # work?" no longer has to treat a missing field as local.
            forecast["fetch_source"] = "local"
        forecast["attempts"] = [item.as_dict() for item in attempts]
        return json.dumps(forecast, ensure_ascii=False)

    stale = [item for item in attempts if item.status == "stale_data"]
    if stale:
        # Every provider that answered was outdated. Returning the freshest of
        # bad answers with ok=true is what let a day-old cache masquerade as
        # current weather; the caller gets an explicit error instead.
        details = "; ".join(f"{item.provider}: {item.detail}" for item in stale)
        return json.dumps(
            {
                "ok": False,
                "code": "weather_stale_data",
                "error": (
                    f"Данные о погоде устарели ({details}). Свежих источников нет, "
                    "поэтому старые данные не выданы как текущие."
                ),
                "attempts_text": _attempt_summary(attempts),
                "hint": _WEATHER_STALE_HINT,
                "attempts": [item.as_dict() for item in attempts],
                "location": location_text or None,
            },
            ensure_ascii=False,
        )

    return json_error(
        "weather_all_failed",
        attempts_text=_attempt_summary(attempts),
        hint=_WEATHER_NETWORK_HINT if server_path_tried else _WEATHER_LOCAL_ONLY_HINT,
        attempts=[item.as_dict() for item in attempts],
        location=location_text or None,
    )


# ── timers ───────────────────────────────────────────────────────────────────

_STORE_LOCK = threading.RLock()
_TIMER_THREADS: dict[str, threading.Timer] = {}


def timer_store_path() -> Path:
    override = os.environ.get("PRISM_TIMER_STORE", "").strip()
    if override:
        return Path(override).expanduser()
    from hermes_constants import get_hermes_home

    return Path(get_hermes_home()) / "prism" / "timers.json"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(moment: datetime) -> str:
    return moment.isoformat(timespec="seconds")


def _parse_iso(value: str) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _load_timers() -> dict[str, Any]:
    path = timer_store_path()
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {"version": 1, "timers": []}
    except OSError as exc:
        raise DailyToolError("timer_store_failed", detail=str(exc)) from exc
    try:
        data = json.loads(raw)
    except ValueError:
        return {"version": 1, "timers": []}
    if not isinstance(data, dict) or not isinstance(data.get("timers"), list):
        return {"version": 1, "timers": []}
    data["timers"] = [item for item in data["timers"] if isinstance(item, dict)]
    return data


def _save_timers(data: dict[str, Any]) -> None:
    path = timer_store_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        descriptor, raw_temp = tempfile.mkstemp(prefix=".timers-", dir=str(path.parent))
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                json.dump(data, handle, ensure_ascii=False, indent=2)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(raw_temp, path)
            try:
                os.chmod(path, 0o600)
            except OSError:
                pass
        except Exception:
            try:
                os.unlink(raw_temp)
            except OSError:
                pass
            raise
    except OSError as exc:
        raise DailyToolError("timer_store_failed", detail=str(exc)) from exc


_DURATION_UNITS = {
    "ms": 0.001, "мс": 0.001,
    "s": 1.0, "sec": 1.0, "secs": 1.0, "second": 1.0, "seconds": 1.0, "с": 1.0, "сек": 1.0,
    "секунда": 1.0, "секунды": 1.0, "секунд": 1.0,
    "m": 60.0, "min": 60.0, "mins": 60.0, "minute": 60.0, "minutes": 60.0, "мин": 60.0, "м": 60.0,
    "минута": 60.0, "минуты": 60.0, "минут": 60.0,
    "h": 3600.0, "hr": 3600.0, "hrs": 3600.0, "hour": 3600.0, "hours": 3600.0,
    "ч": 3600.0, "час": 3600.0, "часа": 3600.0, "часов": 3600.0,
    "d": 86400.0, "day": 86400.0, "days": 86400.0, "д": 86400.0, "день": 86400.0,
    "дня": 86400.0, "дней": 86400.0, "сутки": 86400.0,
    "w": 604800.0, "week": 604800.0, "weeks": 604800.0, "нед": 604800.0,
    "неделя": 604800.0, "недели": 604800.0,
}

_DURATION_TOKEN = re.compile(r"(?P<number>\d+(?:[.,]\d+)?)\s*(?P<unit>[A-Za-zА-Яа-я]+)")


def parse_duration(value: Any) -> float:
    """Parse ``90``, ``10m``, ``1h30m``, ``2 часа`` into seconds."""
    if value is None or str(value).strip() == "":
        raise DailyToolError("timer_duration_required")
    text = str(value).strip().casefold().replace(",", ".")
    if re.fullmatch(r"\d+(?:\.\d+)?", text):
        seconds = float(text)
    else:
        position = 0
        seconds = 0.0
        matched = False
        for match in _DURATION_TOKEN.finditer(text):
            if text[position:match.start()].strip():
                raise DailyToolError("timer_duration_invalid", duration=str(value))
            unit = match.group("unit")
            factor = _DURATION_UNITS.get(unit)
            if factor is None:
                raise DailyToolError("timer_duration_invalid", duration=str(value))
            seconds += float(match.group("number")) * factor
            position = match.end()
            matched = True
        if not matched or text[position:].strip():
            raise DailyToolError("timer_duration_invalid", duration=str(value))
    if not (1 <= seconds <= _TIMER_MAX_SECONDS):
        raise DailyToolError("timer_duration_range")
    return seconds


def _public_timer(record: dict[str, Any], now: datetime) -> dict[str, Any]:
    due = _parse_iso(record.get("due_at", ""))
    remaining = max(0, int((due - now).total_seconds())) if due and record.get("status") == "active" else 0
    return {
        "id": record.get("id", ""),
        "label": record.get("label", ""),
        "status": record.get("status", "active"),
        "created_at": record.get("created_at", ""),
        "due_at": record.get("due_at", ""),
        # The person reads the answer in their own clock; the ISO value stays
        # UTC so nothing that compares timestamps has to change.
        "due_at_local": _local_iso(record.get("due_at", "")),
        "created_at_local": _local_iso(record.get("created_at", "")),
        "fired_at": record.get("fired_at"),
        "cancelled_at": record.get("cancelled_at"),
        "duration_seconds": record.get("duration_seconds", 0),
        "remaining_seconds": remaining,
    }


def _local_iso(value: Any) -> str:
    """UTC ISO stamp rendered in the machine's local zone; "" when unreadable."""
    moment = _parse_iso(value)
    return _iso(moment.astimezone()) if moment is not None else ""


def _reconcile_due(records: list[dict[str, Any]], now: datetime) -> list[dict[str, Any]]:
    """Mark active timers whose moment has passed as fired (caller saves)."""
    fired: list[dict[str, Any]] = []
    for record in records:
        if record.get("status") != "active":
            continue
        due = _parse_iso(record.get("due_at", ""))
        if due is not None and due <= now:
            record["status"] = "fired"
            record["fired_at"] = _iso(now)
            fired.append(record)
    return fired


def _timer_history_stamp(record: dict[str, Any]) -> datetime:
    """Newest timestamp a finished timer carries, for history ordering."""
    for key in ("cancelled_at", "fired_at", "created_at", "due_at"):
        stamp = _parse_iso(record.get(key, ""))
        if stamp is not None:
            return stamp
    return datetime.min.replace(tzinfo=timezone.utc)


def _prune_timers(data: dict[str, Any], now: datetime) -> bool:
    """Drop expired cancellation history and cap the store; True when records changed.

    Active timers are never dropped. Cancelled records older than the retention
    window go first; if the store is still over the cap, the oldest finished
    records are removed and active timers always survive.
    """
    records = data.get("timers", [])
    kept: list[dict[str, Any]] = []
    for record in records:
        if record.get("status") == "cancelled":
            stamp = _parse_iso(record.get("cancelled_at") or record.get("created_at") or "")
            if stamp is not None and now - stamp > _TIMER_CANCELLED_RETENTION:
                continue
        kept.append(record)
    if len(kept) > _TIMER_HISTORY_LIMIT:
        active = [record for record in kept if record.get("status") == "active"]
        finished = [record for record in kept if record.get("status") != "active"]
        finished.sort(key=_timer_history_stamp, reverse=True)
        room = max(0, _TIMER_HISTORY_LIMIT - len(active))
        kept = active + finished[:room]
    changed = len(kept) != len(records)
    data["timers"] = kept
    return changed


def _notify_timer(record: dict[str, Any]) -> None:
    try:
        deliver_notification(
            "Prism · таймер",
            str(record.get("label") or "Таймер сработал"),
            "Время вышло",
        )
    except Exception:
        pass


def _fire_timer(timer_id: str) -> None:
    with _STORE_LOCK:
        try:
            data = _load_timers()
        except DailyToolError:
            return
        record = next((item for item in data.get("timers", []) if item.get("id") == timer_id), None)
        if record is None or record.get("status") != "active":
            return
        due = _parse_iso(record.get("due_at", ""))
        if due is not None and due > _now():
            return
        record["status"] = "fired"
        record["fired_at"] = _iso(_now())
        try:
            _save_timers(data)
        except DailyToolError:
            return
    _notify_timer(record)


def _schedule_timer(timer_id: str, seconds: float) -> None:
    if os.environ.get("PRISM_TIMER_DISABLE_THREADS", "").strip() in {"1", "true", "yes"}:
        return
    timer = threading.Timer(seconds, _fire_timer, args=(timer_id,))
    timer.daemon = True
    _TIMER_THREADS[timer_id] = timer
    timer.start()


def _cancel_thread(timer_id: str) -> None:
    thread = _TIMER_THREADS.pop(timer_id, None)
    if thread is not None:
        thread.cancel()


def timer_tool(
    action: str = "list",
    duration: str | None = None,
    seconds: Any = None,
    label: str | None = None,
    timer_id: str | None = None,
    include_cancelled: bool = False,
) -> str:
    """Create, list, cancel, or purge persistent timers."""
    action = str(action or "list").strip().lower()
    if action not in {"create", "list", "cancel", "purge"}:
        return json_error("action_invalid", action=action)
    if action == "create":
        raw_duration = duration if duration is not None else seconds
        try:
            total = parse_duration(raw_duration)
        except DailyToolError as exc:
            return json_error(exc.code, **exc.params)
        label_text = str(label or "Таймер").strip() or "Таймер"
        if len(label_text) > 200:
            return json_error("timer_label_too_long", limit=200)
        with _STORE_LOCK:
            try:
                data = _load_timers()
            except DailyToolError as exc:
                return json_error(exc.code, **exc.params)
            now = _now()
            _reconcile_due(data.get("timers", []), now)
            _prune_timers(data, now)
            active = [item for item in data.get("timers", []) if item.get("status") == "active"]
            if len(active) >= _TIMER_LIMIT:
                return json_error("timer_limit", limit=_TIMER_LIMIT)
            record = {
                "id": uuid.uuid4().hex[:8],
                "label": label_text,
                "status": "active",
                "created_at": _iso(now),
                "due_at": _iso(now + timedelta(seconds=total)),
                "duration_seconds": round(total, 3),
            }
            data.setdefault("timers", []).append(record)
            _prune_timers(data, now)
            try:
                _save_timers(data)
            except DailyToolError as exc:
                return json_error(exc.code, **exc.params)
        _schedule_timer(record["id"], total)
        return json.dumps({"ok": True, "timer": _public_timer(record, now)}, ensure_ascii=False)

    if action == "cancel":
        wanted = str(timer_id or "").strip()
        if not wanted:
            return json_error("timer_not_found", id="")
        with _STORE_LOCK:
            try:
                data = _load_timers()
            except DailyToolError as exc:
                return json_error(exc.code, **exc.params)
            matches = [item for item in data.get("timers", [])
                       if str(item.get("id", "")) == wanted or str(item.get("id", "")).startswith(wanted)]
            if not matches:
                return json_error("timer_not_found", id=wanted)
            if len(matches) > 1:
                return json_error("timer_ambiguous", id=wanted)
            record = matches[0]
            if record.get("status") == "active":
                record["status"] = "cancelled"
                record["cancelled_at"] = _iso(_now())
                try:
                    _save_timers(data)
                except DailyToolError as exc:
                    return json_error(exc.code, **exc.params)
                _cancel_thread(record["id"])
            return json.dumps({"ok": True, "timer": _public_timer(record, _now())}, ensure_ascii=False)

    if action == "purge":
        with _STORE_LOCK:
            try:
                data = _load_timers()
            except DailyToolError as exc:
                return json_error(exc.code, **exc.params)
            records = data.get("timers", [])
            kept = [
                record
                for record in records
                if record.get("status") not in _TIMER_FINISHED_STATUSES
            ]
            removed_cancelled = sum(
                1 for record in records if record.get("status") == "cancelled"
            )
            removed_fired = sum(1 for record in records if record.get("status") == "fired")
            if len(kept) != len(records):
                data["timers"] = kept
                try:
                    _save_timers(data)
                except DailyToolError as exc:
                    return json_error(exc.code, **exc.params)
        return json.dumps(
            {
                "ok": True,
                "action": "purge",
                "removed": removed_cancelled + removed_fired,
                "removed_cancelled": removed_cancelled,
                "removed_fired": removed_fired,
                "remaining": len(kept),
            },
            ensure_ascii=False,
        )

    with _STORE_LOCK:
        try:
            data = _load_timers()
        except DailyToolError as exc:
            return json_error(exc.code, **exc.params)
        now = _now()
        fired = _reconcile_due(data.get("timers", []), now)
        pruned = _prune_timers(data, now)
        if fired or pruned:
            try:
                _save_timers(data)
            except DailyToolError:
                pass
    for record in fired:
        _notify_timer(record)
    all_timers = data.get("timers", [])
    visible = (
        all_timers
        if include_cancelled
        else [
            record
            for record in all_timers
            if record.get("status") not in _TIMER_FINISHED_STATUSES
        ]
    )
    timers = [_public_timer(item, now) for item in visible]
    order = {"active": 0, "fired": 1, "cancelled": 2}
    timers.sort(key=lambda item: (order.get(item["status"], 9), item.get("due_at", "")))
    payload = {
        "ok": True,
        "action": "list",
        "count": len(timers),
        "include_cancelled": bool(include_cancelled),
        "timers": timers,
    }
    hidden = len(all_timers) - len(visible)
    if hidden:
        payload["hidden_finished"] = hidden
        payload["note"] = (
            f"Скрыто завершённых таймеров: {hidden}. Включите include_cancelled=true, "
            "чтобы увидеть их, или вызовите action=purge, чтобы удалить."
        )
    return json.dumps(payload, ensure_ascii=False)


# ── units and passwords ──────────────────────────────────────────────────────

def convert_units_tool(value: Any, from_unit: str, to_unit: str) -> str:
    """Convert a value between compatible units."""
    try:
        result = convert_units(value, from_unit, to_unit)
    except DailyToolError as exc:
        return json_error(exc.code, **exc.params)
    result["ok"] = True
    result["result"] = result["formatted"]
    return json.dumps(result, ensure_ascii=False)


def generate_password_tool(
    length: int = 20,
    count: int = 1,
    include_lower: bool = True,
    include_upper: bool = True,
    include_digits: bool = True,
    include_symbols: bool = True,
    avoid_ambiguous: bool = False,
) -> str:
    """Generate cryptographically strong passwords (never logged)."""
    try:
        result = generate_passwords(
            length,
            count,
            use_lower=bool(include_lower),
            use_upper=bool(include_upper),
            use_digits=bool(include_digits),
            use_symbols=bool(include_symbols),
            avoid_ambiguous=bool(avoid_ambiguous),
        )
    except DailyToolError as exc:
        return json_error(exc.code, **exc.params)
    result["ok"] = True
    return json.dumps(result, ensure_ascii=False)


# ── registration ─────────────────────────────────────────────────────────────

def _handle_clipboard(args: dict[str, Any], **_: Any) -> str:
    return clipboard_tool(action=args.get("action", "read"), text=args.get("text"))


def _handle_notify(args: dict[str, Any], **_: Any) -> str:
    return notify_tool(
        title=args.get("title", "Prism"),
        message=args.get("message", ""),
        subtitle=args.get("subtitle", ""),
        sound=args.get("sound", ""),
    )


def _handle_weather(args: dict[str, Any], **_: Any) -> str:
    return weather_tool(
        location=args.get("location"),
        latitude=args.get("latitude"),
        longitude=args.get("longitude"),
        days=args.get("days", 3),
        units=args.get("units", "metric"),
        timeout=args.get("timeout", 20.0),
    )


def _handle_timer(args: dict[str, Any], **_: Any) -> str:
    return timer_tool(
        action=args.get("action", "list"),
        duration=args.get("duration"),
        seconds=args.get("seconds"),
        label=args.get("label"),
        timer_id=args.get("id"),
        include_cancelled=bool(args.get("include_cancelled", False)),
    )


def _handle_convert_units(args: dict[str, Any], **_: Any) -> str:
    return convert_units_tool(args.get("value"), args.get("from_unit", ""), args.get("to_unit", ""))


def _handle_generate_password(args: dict[str, Any], **_: Any) -> str:
    return generate_password_tool(
        length=args.get("length", 20),
        count=args.get("count", 1),
        include_lower=args.get("include_lower", True),
        include_upper=args.get("include_upper", True),
        include_digits=args.get("include_digits", True),
        include_symbols=args.get("include_symbols", True),
        avoid_ambiguous=args.get("avoid_ambiguous", False),
    )


registry.register(
    name="clipboard",
    toolset="prism_daily_tools",
    schema={
        "name": "clipboard",
        "description": (
            "Read or write the macOS text clipboard. Reading is immediate; writing replaces the "
            "current clipboard after a one-time confirmation."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["read", "write"], "default": "read"},
                "text": {"type": "string", "description": "Text to place on the clipboard (write only)."},
            },
            "required": [],
            "additionalProperties": False,
        },
    },
    handler=_handle_clipboard,
    emoji="📋",
)

registry.register(
    name="notify",
    toolset="prism_daily_tools",
    schema={
        "name": "notify",
        "description": (
            "Show a macOS notification with a title, message, optional subtitle and sound. "
            "Requires one-time confirmation before it is delivered."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "title": {"type": "string", "default": "Prism", "description": "Notification title."},
                "message": {"type": "string", "description": "Notification body."},
                "subtitle": {"type": "string", "description": "Optional subtitle."},
                "sound": {"type": "string", "description": "Optional macOS sound name, e.g. Glass."},
            },
            "required": ["message"],
            "additionalProperties": False,
        },
    },
    handler=_handle_notify,
    emoji="🔔",
)

registry.register(
    name="weather",
    toolset="prism_daily_tools",
    schema={
        "name": "weather",
        "description": (
            "Current weather and a 1–7 day forecast (no API key). Tries Open-Meteo, then MET "
            "Norway (met.no), then wttr.in, and reports which sources answered. A local TLS/DNS "
            "failure is retried once through the server-side fetch path; then source is "
            "\"server_fetch\" and provider names the weather service. A response whose observation "
            "is older than 3 hours, or whose first daily row is not today in the location's time "
            "zone, is rejected as stale and the next provider is tried; if none is fresh the tool "
            "returns code \"weather_stale_data\" instead of old data. Accepts a city "
            "name or latitude/longitude. Returns Russian descriptions and metric units by default."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "location": {"type": "string", "description": "City or place name, e.g. Москва."},
                "latitude": {"type": "number", "minimum": -90, "maximum": 90},
                "longitude": {"type": "number", "minimum": -180, "maximum": 180},
                "days": {"type": "integer", "minimum": 1, "maximum": 7, "default": 3},
                "units": {"type": "string", "enum": ["metric", "imperial"], "default": "metric"},
                "timeout": {"type": "number", "minimum": 1, "maximum": 60, "default": 20},
            },
            "required": [],
            "additionalProperties": False,
        },
    },
    handler=_handle_weather,
    emoji="🌤️",
)

registry.register(
    name="timer",
    toolset="prism_daily_tools",
    schema={
        "name": "timer",
        "description": (
            "Create, list, cancel, or purge persistent timers. Durations accept 90, 10m, "
            "1h30m, or '2 часа'. When a timer expires Prism shows a macOS notification (the "
            "scheduling thread fires it; a later listing also reconciles overdue timers). "
            "Times are returned as UTC ISO (created_at, due_at) plus the local clock "
            "(created_at_local, due_at_local) — quote the local pair when telling the person when it rings. "
            "list returns only active/pending timers by default; set include_cancelled=true "
            "to also see fired and cancelled history. action=purge deletes all fired and "
            "cancelled records and keeps active timers. Cancelled timers are kept for 7 days, "
            "and the store is capped at 50 records."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["create", "list", "cancel", "purge"],
                    "default": "list",
                },
                "duration": {"type": "string", "description": "e.g. 30s, 10m, 1h30m; create only."},
                "seconds": {"type": "number", "minimum": 1, "description": "Alternative to duration."},
                "label": {"type": "string", "description": "What the timer is for."},
                "id": {"type": "string", "description": "Timer id (or unique prefix) for cancel."},
                "include_cancelled": {
                    "type": "boolean",
                    "default": False,
                    "description": (
                        "list only: also return finished timers (fired and cancelled); "
                        "default false returns active/pending timers only."
                    ),
                },
            },
            "required": [],
            "additionalProperties": False,
        },
    },
    handler=_handle_timer,
    emoji="⏱️",
)

registry.register(
    name="convert_units",
    toolset="prism_daily_tools",
    schema={
        "name": "convert_units",
        "description": (
            "Convert between length, mass, volume, speed, area, data, time, and temperature units. "
            "Accepts English and Russian unit names (m, км, lb, кг, c, f, °C)."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "value": {"type": "number"},
                "from_unit": {"type": "string"},
                "to_unit": {"type": "string"},
            },
            "required": ["value", "from_unit", "to_unit"],
            "additionalProperties": False,
        },
    },
    handler=_handle_convert_units,
    emoji="📐",
)

registry.register(
    name="generate_password",
    toolset="prism_daily_tools",
    schema={
        "name": "generate_password",
        "description": (
            "Generate cryptographically strong passwords with secrets.choice. Choose length "
            "(4–128), count (1–20), character classes, and whether to avoid ambiguous characters."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "length": {"type": "integer", "minimum": 4, "maximum": 128, "default": 20},
                "count": {"type": "integer", "minimum": 1, "maximum": 20, "default": 1},
                "include_lower": {"type": "boolean", "default": True},
                "include_upper": {"type": "boolean", "default": True},
                "include_digits": {"type": "boolean", "default": True},
                "include_symbols": {"type": "boolean", "default": True},
                "avoid_ambiguous": {"type": "boolean", "default": False},
            },
            "required": [],
            "additionalProperties": False,
        },
    },
    handler=_handle_generate_password,
    emoji="🔑",
)

__all__ = [
    "clipboard_tool", "convert_units_tool", "generate_password_tool", "notify_tool",
    "parse_duration", "timer_store_path", "timer_tool", "weather_description", "weather_tool",
]
