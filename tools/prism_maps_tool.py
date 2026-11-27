"""Prism maps: geocoding, reverse geocoding and routing through OpenStreetMap.

Two public keyless services are used:

* **Nominatim** (``nominatim.openstreetmap.org``) for address → coordinates and
  coordinates → address.  Its usage policy asks for an identifying User-Agent
  and at most one request per second, so calls are throttled and every request
  carries ``PrismAgent/<version>``.
* **OSRM** (the FOSSGIS ``routing.openstreetmap.de`` instances) for routes by
  car, on foot and by bike.  The demo server at ``router.project-osrm.org``
  only serves the car profile, which is why the three-profile FOSSGIS host is
  the default.

Both endpoints can be pointed at a self-hosted instance with
``PRISM_NOMINATIM_URL`` and ``PRISM_OSRM_URL``.  Every request has a hard
timeout (25 seconds by default, 30 at most), and answers are kept in a small
in-memory TTL cache so a repeated lookup costs no network.  A request that
times out, or whose TLS/connection is dropped, is retried once with the doubled
timeout; only when that retry is also lost does the tool report
``service_timeout`` (timeouts) or ``service_unreachable`` (broken connection,
with the raw exception text in the separate ``detail`` field and no exception
names in the human message).  Other failures are reported as ``network_error``
(rate-limited or nonsense answers) or ``not_found`` (the address or the route
does not exist); all carry a Russian explanation and ``attempt``/``attempts``
fields for the final service request.
"""

from __future__ import annotations

import json
import math
import os
import re
import threading
import time
from typing import Any, NamedTuple

from tools.registry import registry

NOMINATIM_URL = (os.environ.get("PRISM_NOMINATIM_URL") or "https://nominatim.openstreetmap.org").rstrip("/")
OSRM_URL = (os.environ.get("PRISM_OSRM_URL") or "https://routing.openstreetmap.de").rstrip("/")

DEFAULT_TIMEOUT = 25.0
MAX_TIMEOUT = 30.0
#: A timed-out request is retried once with the timeout multiplied by this.
RETRY_TIMEOUT_FACTOR = 2.0
MAX_ATTEMPTS = 2
DEFAULT_LIMIT = 5
MAX_LIMIT = 10
MAX_QUERY_LENGTH = 500
MAX_STEPS = 200

CACHE_TTL = 600.0
CACHE_MAX_ENTRIES = 256
#: Nominatim's usage policy: an absolute maximum of one request per second.
NOMINATIM_MIN_INTERVAL = 1.0

MODE_PROFILES: dict[str, tuple[str, str]] = {
    # mode -> (service path segment, OSRM profile)
    "auto": ("routed-car", "driving"),
    "walk": ("routed-foot", "walking"),
    "bike": ("routed-bike", "cycling"),
}

MESSAGES: dict[str, str] = {
    "action_invalid": "Неизвестное действие: {action}. Допустимо: geocode, reverse, route.",
    "query_required": "Укажите адрес или место для геокодирования",
    "query_too_long": "Адрес длиннее {limit} символов; уточните запрос",
    "coordinates_required": "Укажите широту (latitude) и долготу (longitude)",
    "coordinates_invalid": (
        "Координаты должны быть числами: широта от -90 до 90, долгота от -180 до 180"
    ),
    "point_required": "Укажите точку «{field}»: адрес или координаты вида «55.7558,37.6173»",
    "mode_invalid": "Неизвестный режим «{mode}». Допустимо: auto, walk, bike.",
    "limit_invalid": "Количество результатов должно быть целым числом от 1 до {maximum}",
    "timeout_invalid": "Тайм-аут должен быть числом от 1 до {maximum} секунд",
    "not_found": "Адрес не найден: «{query}». Уточните улицу, номер дома или город.",
    "service_timeout": (
        "Сервис карт не ответил вовремя: первый тайм-аут {timeout:g} с, "
        "повторный тайм-аут {retry_timeout:g} с (попыток: {attempts}). "
        "Проверьте подключение к интернету или повторите запрос позже."
    ),
    "service_unreachable": (
        "Сервис карт недоступен: соединение оборвалось или не устанавливается "
        "(попыток: {attempts}). Проверьте подключение к интернету — возможно, "
        "мешает VPN, прокси или фильтрация трафика — и повторите запрос позже."
    ),
    "network_error": (
        "Не удалось получить данные от сервиса карт: {detail}. "
        "Проверьте подключение к интернету и повторите запрос."
    ),
    "internal_error": "Внутренняя ошибка инструмента карт; запрос не выполнен",
}

_STEP_TYPES: dict[str, str] = {
    "depart": "Начните движение",
    "arrive": "Прибытие в точку назначения",
    "turn": "Поверните",
    "new name": "Продолжайте движение",
    "continue": "Продолжайте движение",
    "merge": "Влейтесь в поток",
    "fork": "Держитесь",
    "end of road": "В конце дороги поверните",
    "roundabout": "Въезжайте на круговое движение",
    "rotary": "Въезжайте на круговое движение",
    "roundabout turn": "На круговом движении поверните",
    "exit roundabout": "Съезжайте с кругового движения",
    "exit rotary": "Съезжайте с кругового движения",
    "on ramp": "Выезжайте на дорогу",
    "off ramp": "Съезжайте с дороги",
    "notification": "Обратите внимание",
}
_STEP_MODIFIERS: dict[str, str] = {
    "left": "налево",
    "right": "направо",
    "slight left": "плавно налево",
    "slight right": "плавно направо",
    "sharp left": "резко налево",
    "sharp right": "резко направо",
    "straight": "прямо",
    "uturn": "развернитесь",
}
# Maneuvers where a direction word reads naturally after the verb.
_MODIFIER_TYPES = frozenset({
    "turn", "end of road", "fork", "merge", "on ramp", "off ramp", "roundabout turn",
})

_COORDINATE_RE = re.compile(r"(-?\d+(?:[.,]\d+)?)\s*[,;]\s*(-?\d+(?:[.,]\d+)?)")
_CACHE: dict[tuple[Any, ...], tuple[float, Any]] = {}
_CACHE_LOCK = threading.Lock()
_THROTTLE_LOCK = threading.Lock()
_LAST_NOMINATIM_CALL = 0.0


class MapsToolError(Exception):
    """Maps-tool failure with a stable machine code and a Russian message."""

    def __init__(self, code: str, message: str = "", **params: Any) -> None:
        self.code = code
        self.params = params
        self.message = message or maps_error_text(code, **params)
        super().__init__(self.message)


def maps_error_text(code: str, **params: Any) -> str:
    template = MESSAGES.get(code, MESSAGES["internal_error"])
    try:
        return template.format(**params)
    except (KeyError, IndexError, ValueError):
        return template


def error_result(code: str, message: str = "", **fields: Any) -> str:
    text = message or maps_error_text(code, **fields)
    attempt = fields.pop("attempt", 0)
    attempts = fields.pop("attempts", 0)
    payload: dict[str, Any] = {
        "ok": False,
        "error": text,
        "code": code,
        "attempt": attempt,
        "attempts": attempts,
    }
    for key, value in fields.items():
        payload.setdefault(key, value)
    return json.dumps(payload, ensure_ascii=False)


def application_version() -> str:
    """The live Prism version, never a literal that goes stale on release."""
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
    """Identifying User-Agent required by the Nominatim usage policy."""
    return f"PrismAgent/{application_version()} maps tool (+https://prism.app; Nominatim/OSRM)"


# ── in-memory cache ──────────────────────────────────────────────────────────

def clear_cache() -> None:
    """Drop every cached answer (tests and a manual refresh)."""
    with _CACHE_LOCK:
        _CACHE.clear()


def _cache_get(key: tuple[Any, ...]) -> Any | None:
    with _CACHE_LOCK:
        item = _CACHE.get(key)
        if item is None:
            return None
        expires, value = item
        if expires <= time.monotonic():
            _CACHE.pop(key, None)
            return None
        return value


def _cache_put(key: tuple[Any, ...], value: Any) -> None:
    now = time.monotonic()
    with _CACHE_LOCK:
        if len(_CACHE) >= CACHE_MAX_ENTRIES:
            for stale in [k for k, (expires, _) in _CACHE.items() if expires <= now]:
                _CACHE.pop(stale, None)
            while len(_CACHE) >= CACHE_MAX_ENTRIES:
                _CACHE.pop(next(iter(_CACHE)), None)
        _CACHE[key] = (now + CACHE_TTL, value)


def _respect_nominatim_rate_limit() -> None:
    """Hold Nominatim calls to one per second across threads."""
    global _LAST_NOMINATIM_CALL
    with _THROTTLE_LOCK:
        now = time.monotonic()
        wait = NOMINATIM_MIN_INTERVAL - (now - _LAST_NOMINATIM_CALL)
        if wait > 0:
            time.sleep(wait)
        _LAST_NOMINATIM_CALL = time.monotonic()


# ── HTTP ─────────────────────────────────────────────────────────────────────

class _HttpAnswer(NamedTuple):
    """Parsed JSON plus which attempt produced it and how many were made."""

    data: Any
    attempt: int
    attempts: int


def build_client(*, timeout: float) -> Any:
    """One httpx client; tests replace this seam with an httpx MockTransport."""
    import httpx

    return httpx.Client(
        timeout=timeout,
        headers={"User-Agent": user_agent(), "Accept": "application/json"},
        follow_redirects=True,
    )


def _transport_detail(exc: BaseException) -> str:
    """Raw transport error text for the separate ``detail`` field.

    The human message never contains exception names; this field keeps the
    original ``ConnectError: [SSL: UNEXPECTED_EOF_WHILE_READING]`` wording for
    logs and support without leaking it into the model-facing explanation.
    """
    text = str(exc).strip()
    name = exc.__class__.__name__
    return f"{name}: {text}"[:300] if text else name


def _get_json(
    url: str,
    params: dict[str, Any],
    *,
    timeout: float,
    throttle: bool = False,
) -> _HttpAnswer:
    """GET one JSON document.

    A timeout or a dropped TLS/connection is retried once with
    ``timeout * RETRY_TIMEOUT_FACTOR``.  Only when the retry is also lost does
    this raise ``service_timeout`` (timeouts) or ``service_unreachable``
    (broken connection; raw exception text in ``detail``).  Other transport or
    protocol failures are a ``network_error`` and are not retried.
    ``attempt``/``attempts`` travel with both answers and errors.
    """
    import httpx

    attempt = 0
    current_timeout = timeout
    while attempt < MAX_ATTEMPTS:
        attempt += 1
        if throttle:
            _respect_nominatim_rate_limit()
        try:
            with build_client(timeout=current_timeout) as client:
                response = client.get(url, params=params)
        except ImportError as exc:
            raise MapsToolError(
                "network_error",
                detail="HTTP-клиент httpx не установлен",
                attempt=attempt,
                attempts=attempt,
            ) from exc
        except httpx.TimeoutException as exc:
            if attempt < MAX_ATTEMPTS:
                current_timeout = timeout * RETRY_TIMEOUT_FACTOR
                continue
            raise MapsToolError(
                "service_timeout",
                timeout=timeout,
                retry_timeout=current_timeout,
                attempt=attempt,
                attempts=attempt,
            ) from exc
        except httpx.TransportError as exc:
            # ConnectError (including TLS handshake/EOF), ReadError,
            # RemoteProtocolError: transient by nature, so the same one retry
            # as a timeout.  If the repeat also fails, report a service-level
            # failure with a human message and the raw text kept apart.
            if attempt < MAX_ATTEMPTS:
                current_timeout = timeout * RETRY_TIMEOUT_FACTOR
                continue
            raise MapsToolError(
                "service_unreachable",
                detail=_transport_detail(exc),
                attempt=attempt,
                attempts=attempt,
            ) from exc
        except httpx.HTTPError as exc:
            raise MapsToolError(
                "network_error",
                detail=_transport_detail(exc),
                attempt=attempt,
                attempts=attempt,
            ) from exc
        except OSError as exc:
            raise MapsToolError(
                "network_error",
                detail=str(exc)[:200],
                attempt=attempt,
                attempts=attempt,
            ) from exc

        status = response.status_code
        if status == 429:
            raise MapsToolError(
                "network_error",
                detail="сервис ограничил частоту запросов (HTTP 429); повторите через минуту",
                attempt=attempt,
                attempts=attempt,
            )
        if status >= 400:
            raise MapsToolError(
                "network_error", detail=f"HTTP {status}", attempt=attempt, attempts=attempt
            )
        try:
            data = response.json()
        except ValueError as exc:
            raise MapsToolError(
                "network_error",
                detail="сервер вернул не JSON",
                attempt=attempt,
                attempts=attempt,
            ) from exc
        return _HttpAnswer(data, attempt, attempt)
    raise MapsToolError(  # pragma: no cover - the loop always returns or raises
        "internal_error", "цикл повторов карт завершился без ответа"
    )


# ── validation ───────────────────────────────────────────────────────────────

def _timeout_value(value: Any) -> float:
    try:
        wait = float(value)
    except (TypeError, ValueError):
        raise MapsToolError("timeout_invalid", maximum=f"{MAX_TIMEOUT:g}") from None
    if not math.isfinite(wait) or not 1.0 <= wait <= MAX_TIMEOUT:
        raise MapsToolError("timeout_invalid", maximum=f"{MAX_TIMEOUT:g}")
    return wait


def _limit_value(value: Any) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise MapsToolError("limit_invalid", maximum=MAX_LIMIT) from None
    if not 1 <= number <= MAX_LIMIT:
        raise MapsToolError("limit_invalid", maximum=MAX_LIMIT)
    return number


def _flag_value(value: Any, default: bool = True) -> bool:
    """A boolean argument that also accepts the strings models emit."""
    if value is None:
        return default
    if isinstance(value, str):
        text = value.strip().lower()
        if text in {"false", "0", "no", "off", ""}:
            return False
        if text in {"true", "1", "yes", "on"}:
            return True
        return default
    return bool(value)


def _coordinates(latitude: Any, longitude: Any) -> tuple[float, float]:
    if latitude is None or longitude is None:
        raise MapsToolError("coordinates_required")
    if isinstance(latitude, bool) or isinstance(longitude, bool):
        raise MapsToolError("coordinates_invalid")
    try:
        lat = float(str(latitude).replace(",", "."))
        lon = float(str(longitude).replace(",", "."))
    except (TypeError, ValueError):
        raise MapsToolError("coordinates_invalid") from None
    if not (math.isfinite(lat) and math.isfinite(lon)):
        raise MapsToolError("coordinates_invalid")
    if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
        raise MapsToolError("coordinates_invalid")
    return lat, lon


def _parse_coordinate_point(text: str) -> tuple[float, float] | None:
    match = _COORDINATE_RE.fullmatch(text.strip())
    if not match:
        return None
    return _coordinates(match.group(1), match.group(2))


# ── Nominatim ────────────────────────────────────────────────────────────────

def _place(item: dict[str, Any]) -> dict[str, Any] | None:
    """Normalize one Nominatim place; None when it has no usable coordinates."""
    try:
        latitude = float(item["lat"])
        longitude = float(item["lon"])
    except (KeyError, TypeError, ValueError):
        return None
    if not (math.isfinite(latitude) and math.isfinite(longitude)):
        return None
    address = item.get("address") if isinstance(item.get("address"), dict) else {}
    try:
        importance = float(item["importance"]) if item.get("importance") is not None else None
    except (TypeError, ValueError):
        importance = None
    return {
        "display_name": str(item.get("display_name") or ""),
        "name": str(item.get("name") or ""),
        "latitude": round(latitude, 7),
        "longitude": round(longitude, 7),
        "type": str(item.get("type") or ""),
        "category": str(item.get("class") or ""),
        "importance": importance,
        "place_id": item.get("place_id"),
        "osm_type": str(item.get("osm_type") or ""),
        "osm_id": item.get("osm_id"),
        "address": address,
    }


def _geocode_results(
    text: str, limit: int, timeout: float
) -> tuple[list[dict[str, Any]], bool, int, int]:
    """Nominatim search with the in-memory cache; returns (results, cached, attempt, attempts)."""
    key = ("geocode", text.casefold(), limit)
    cached = _cache_get(key)
    if cached is not None:
        return cached, True, 0, 0
    answer = _get_json(
        f"{NOMINATIM_URL}/search",
        {
            "q": text,
            "format": "jsonv2",
            "limit": limit,
            "addressdetails": 1,
            "accept-language": "ru,en",
        },
        timeout=timeout,
        throttle=True,
    )
    data = answer.data
    if not isinstance(data, list):
        raise MapsToolError(
            "network_error",
            detail="Nominatim вернул не список мест",
            attempt=answer.attempt,
            attempts=answer.attempts,
        )
    results = [place for place in (_place(item) for item in data if isinstance(item, dict)) if place]
    results = results[:limit]
    _cache_put(key, results)
    return results, False, answer.attempt, answer.attempts


def geocode(query: Any, limit: Any = DEFAULT_LIMIT, timeout: Any = DEFAULT_TIMEOUT) -> str:
    """Address → coordinates through Nominatim."""
    text = str(query or "").strip()
    if not text:
        return error_result("query_required")
    if len(text) > MAX_QUERY_LENGTH:
        return error_result("query_too_long", limit=MAX_QUERY_LENGTH)
    try:
        count = _limit_value(limit)
        wait = _timeout_value(timeout)
        results, cached, attempt, attempts = _geocode_results(text, count, wait)
    except MapsToolError as exc:
        return error_result(exc.code, exc.message, **exc.params)
    if not results:
        return error_result(
            "not_found", query=text, attempt=attempt, attempts=attempts
        )
    return json.dumps(
        {
            "ok": True,
            "action": "geocode",
            "query": text,
            "count": len(results),
            "cached": cached,
            "attempt": attempt,
            "attempts": attempts,
            "results": results,
        },
        ensure_ascii=False,
    )


def reverse(latitude: Any, longitude: Any, timeout: Any = DEFAULT_TIMEOUT) -> str:
    """Coordinates → address through Nominatim."""
    try:
        lat, lon = _coordinates(latitude, longitude)
        wait = _timeout_value(timeout)
    except MapsToolError as exc:
        return error_result(exc.code, exc.message, **exc.params)
    key = ("reverse", round(lat, 5), round(lon, 5))
    cached_value = _cache_get(key)
    if cached_value is not None:
        payload = dict(cached_value)
        payload["latitude"] = round(lat, 7)
        payload["longitude"] = round(lon, 7)
        payload["cached"] = True
        payload["attempt"] = 0
        payload["attempts"] = 0
        return json.dumps(payload, ensure_ascii=False)
    try:
        answer = _get_json(
            f"{NOMINATIM_URL}/reverse",
            {
                "lat": f"{lat:.7f}",
                "lon": f"{lon:.7f}",
                "format": "jsonv2",
                "addressdetails": 1,
                "accept-language": "ru,en",
                "zoom": 18,
            },
            timeout=wait,
            throttle=True,
        )
    except MapsToolError as exc:
        return error_result(exc.code, exc.message, **exc.params)
    data = answer.data
    if not isinstance(data, dict) or data.get("error") or not data.get("display_name"):
        return error_result(
            "not_found",
            f"По координатам {lat}, {lon} не найден адрес",
            latitude=lat,
            longitude=lon,
            attempt=answer.attempt,
            attempts=answer.attempts,
        )
    address = data.get("address") if isinstance(data.get("address"), dict) else {}
    payload = {
        "ok": True,
        "action": "reverse",
        "latitude": round(lat, 7),
        "longitude": round(lon, 7),
        "display_name": str(data.get("display_name") or ""),
        "name": str(data.get("name") or ""),
        "type": str(data.get("type") or ""),
        "category": str(data.get("class") or ""),
        "place_id": data.get("place_id"),
        "osm_type": str(data.get("osm_type") or ""),
        "osm_id": data.get("osm_id"),
        "address": address,
        "attempt": answer.attempt,
        "attempts": answer.attempts,
    }
    _cache_put(key, {**payload, "cached": False})
    return json.dumps({**payload, "cached": False}, ensure_ascii=False)


# ── OSRM ─────────────────────────────────────────────────────────────────────

def _human_duration(seconds: float) -> str:
    if seconds < 60:
        return f"{max(1, int(round(seconds)))} с"
    minutes = int(round(seconds / 60))
    if minutes < 60:
        return f"{minutes} мин"
    hours, rest = divmod(minutes, 60)
    return f"{hours} ч {rest} мин" if rest else f"{hours} ч"


def _human_distance(meters: float) -> str:
    if meters < 1000:
        return f"{int(round(meters))} м"
    return f"{meters / 1000:.1f} км".replace(".", ",")


def _step_instruction(step: dict[str, Any]) -> str:
    maneuver = step.get("maneuver") if isinstance(step.get("maneuver"), dict) else {}
    maneuver_type = str(maneuver.get("type") or "").strip()
    modifier = str(maneuver.get("modifier") or "").strip()
    text = _STEP_TYPES.get(maneuver_type, "Продолжайте движение")
    if maneuver_type == "arrive":
        return text
    if modifier == "uturn" and maneuver_type in _MODIFIER_TYPES:
        text = "Развернитесь"
    elif modifier and maneuver_type in _MODIFIER_TYPES:
        direction = _STEP_MODIFIERS.get(modifier, "")
        if direction:
            text = f"{text} {direction}"
    if maneuver_type in {"roundabout", "rotary"}:
        exit_number = maneuver.get("exit")
        if isinstance(exit_number, int) and exit_number > 0:
            text = f"{text}, съезд {exit_number}"
    road = str(step.get("name") or step.get("ref") or "").strip()
    if road:
        text = f"{text} — {road}"
    return text


def _route_steps(legs: list[Any]) -> tuple[list[dict[str, Any]], bool]:
    steps: list[dict[str, Any]] = []
    truncated = False
    for leg in legs:
        if not isinstance(leg, dict):
            continue
        for step in leg.get("steps") or []:
            if not isinstance(step, dict):
                continue
            if len(steps) >= MAX_STEPS:
                truncated = True
                break
            maneuver = step.get("maneuver") if isinstance(step.get("maneuver"), dict) else {}
            try:
                distance = float(step.get("distance") or 0.0)
                duration = float(step.get("duration") or 0.0)
            except (TypeError, ValueError):
                distance, duration = 0.0, 0.0
            steps.append({
                "instruction": _step_instruction(step),
                "name": str(step.get("name") or ""),
                "ref": str(step.get("ref") or ""),
                "distance_m": round(distance, 1),
                "duration_s": int(round(duration)),
                "maneuver": {
                    "type": str(maneuver.get("type") or ""),
                    "modifier": str(maneuver.get("modifier") or ""),
                    "exit": maneuver.get("exit") if isinstance(maneuver.get("exit"), int) else None,
                },
            })
        if truncated:
            break
    return steps, truncated


def _resolve_point(value: Any, field: str, timeout: float) -> dict[str, Any]:
    """A route waypoint: coordinates as text, or an address geocoded once."""
    text = str(value or "").strip()
    if not text:
        raise MapsToolError("point_required", field=field)
    coordinates = _parse_coordinate_point(text)
    if coordinates is not None:
        lat, lon = coordinates
        return {"latitude": round(lat, 7), "longitude": round(lon, 7), "display_name": "", "query": text}
    results, _cached, attempt, attempts = _geocode_results(text, 1, timeout)
    if not results:
        raise MapsToolError(
            "not_found",
            f"Не удалось найти точку «{field}»: «{text}». Уточните адрес или передайте координаты.",
            field=field,
            query=text,
            attempt=attempt,
            attempts=attempts,
        )
    first = results[0]
    return {
        "latitude": first["latitude"],
        "longitude": first["longitude"],
        "display_name": first["display_name"],
        "query": text,
    }


def _route_request(
    origin: dict[str, Any],
    destination: dict[str, Any],
    mode: str,
    steps: bool,
    timeout: float,
) -> dict[str, Any]:
    path, profile = MODE_PROFILES[mode]
    coordinates = (
        f"{origin['longitude']:.6f},{origin['latitude']:.6f};"
        f"{destination['longitude']:.6f},{destination['latitude']:.6f}"
    )
    answer = _get_json(
        f"{OSRM_URL}/{path}/route/v1/{profile}/{coordinates}",
        {
            "overview": "false",
            "steps": "true" if steps else "false",
            "alternatives": "false",
            "geometries": "geojson",
        },
        timeout=timeout,
        throttle=False,
    )
    data = answer.data
    if not isinstance(data, dict):
        raise MapsToolError(
            "network_error",
            detail="OSRM вернул не объект",
            attempt=answer.attempt,
            attempts=answer.attempts,
        )
    code = str(data.get("code") or "")
    if code in {"NoRoute", "NoRoutes"}:
        raise MapsToolError(
            "not_found",
            "Маршрут не найден между указанными точками",
            attempt=answer.attempt,
            attempts=answer.attempts,
        )
    if code == "NoSegment":
        raise MapsToolError(
            "not_found",
            "Точка слишком далеко от дороги, поэтому маршрут не построен. "
            "Сдвиньте начальную или конечную точку ближе к дороге.",
            attempt=answer.attempt,
            attempts=answer.attempts,
        )
    if code != "Ok":
        raise MapsToolError(
            "network_error",
            detail=f"OSRM: {code or 'пустой код ответа'}",
            attempt=answer.attempt,
            attempts=answer.attempts,
        )
    routes = data.get("routes") if isinstance(data.get("routes"), list) else []
    if not routes or not isinstance(routes[0], dict):
        raise MapsToolError(
            "not_found",
            "Маршрут не найден между указанными точками",
            attempt=answer.attempt,
            attempts=answer.attempts,
        )
    route = routes[0]
    try:
        distance = float(route.get("distance") or 0.0)
        duration = float(route.get("duration") or 0.0)
    except (TypeError, ValueError):
        raise MapsToolError(
            "network_error",
            detail="OSRM вернул расстояние не числом",
            attempt=answer.attempt,
            attempts=answer.attempts,
        ) from None
    legs = route.get("legs") if isinstance(route.get("legs"), list) else []
    step_list, truncated = _route_steps(legs) if steps else ([], False)
    return {
        "ok": True,
        "action": "route",
        "mode": mode,
        "profile": profile,
        "from": {
            "latitude": origin["latitude"],
            "longitude": origin["longitude"],
            "display_name": origin["display_name"],
            "query": origin["query"],
        },
        "to": {
            "latitude": destination["latitude"],
            "longitude": destination["longitude"],
            "display_name": destination["display_name"],
            "query": destination["query"],
        },
        "distance_m": round(distance, 1),
        "distance_km": round(distance / 1000.0, 2),
        "distance_text": _human_distance(distance),
        "duration_s": int(round(duration)),
        "duration_min": round(duration / 60.0, 1),
        "duration_text": _human_duration(duration),
        "steps": step_list,
        "steps_count": len(step_list),
        "steps_truncated": truncated,
        "attempt": answer.attempt,
        "attempts": answer.attempts,
    }


def route(
    from_point: Any,
    to_point: Any,
    mode: Any = "auto",
    steps: Any = True,
    timeout: Any = DEFAULT_TIMEOUT,
) -> str:
    """Route between two points through OSRM."""
    try:
        wait = _timeout_value(timeout)
        mode_text = str(mode or "auto").strip().lower()
        if mode_text not in MODE_PROFILES:
            raise MapsToolError("mode_invalid", mode=mode_text)
        origin = _resolve_point(from_point, "from", wait)
        destination = _resolve_point(to_point, "to", wait)
    except MapsToolError as exc:
        return error_result(exc.code, exc.message, **exc.params)
    want_steps = _flag_value(steps)
    key = (
        "route",
        mode_text,
        round(origin["latitude"], 6),
        round(origin["longitude"], 6),
        round(destination["latitude"], 6),
        round(destination["longitude"], 6),
        want_steps,
        # The same coordinates reached from a different address must not reuse
        # the first query's display_name in the "from"/"to" echo.
        origin["query"].casefold() if origin["display_name"] else "",
        destination["query"].casefold() if destination["display_name"] else "",
    )
    cached_value = _cache_get(key)
    if cached_value is not None:
        return json.dumps(
            {**cached_value, "cached": True, "attempt": 0, "attempts": 0},
            ensure_ascii=False,
        )
    try:
        data = _route_request(origin, destination, mode_text, want_steps, wait)
    except MapsToolError as exc:
        return error_result(exc.code, exc.message, **exc.params)
    _cache_put(key, data)
    return json.dumps({**data, "cached": False}, ensure_ascii=False)


# ── tool ─────────────────────────────────────────────────────────────────────

def maps_tool(
    action: str = "geocode",
    query: Any = "",
    latitude: Any = None,
    longitude: Any = None,
    from_point: Any = "",
    to_point: Any = "",
    mode: Any = "auto",
    limit: Any = DEFAULT_LIMIT,
    steps: Any = True,
    timeout: Any = DEFAULT_TIMEOUT,
) -> str:
    """One maps entry point: geocode, reverse or route."""
    try:
        verb = str(action or "geocode").strip().lower()
        if verb == "geocode":
            return geocode(query, limit=limit, timeout=timeout)
        if verb == "reverse":
            return reverse(latitude, longitude, timeout=timeout)
        if verb == "route":
            return route(from_point, to_point, mode=mode, steps=steps, timeout=timeout)
        return error_result("action_invalid", action=action)
    except MapsToolError as exc:
        return error_result(exc.code, exc.message, **exc.params)
    except Exception as exc:  # pragma: no cover - defensive
        return error_result("internal_error", detail=str(exc)[:200])


def _handle_maps(args: dict[str, Any], **_: Any) -> str:
    return maps_tool(
        action=args.get("action", "geocode"),
        query=args.get("query", ""),
        latitude=args.get("latitude"),
        longitude=args.get("longitude"),
        from_point=args.get("from", ""),
        to_point=args.get("to", ""),
        mode=args.get("mode", "auto"),
        limit=args.get("limit", DEFAULT_LIMIT),
        steps=args.get("steps", True),
        timeout=args.get("timeout", DEFAULT_TIMEOUT),
    )


_SCHEMA = {
    "name": "maps",
    "description": (
        "OpenStreetMap maps: geocode an address to coordinates (geocode), turn coordinates "
        "into an address (reverse), or build a route between two points (route). Route modes "
        "are auto (car), walk and bike; every route returns distance, travel time and "
        "turn-by-turn steps. Points may be addresses, geocoded once through Nominatim, or "
        "coordinates written as '55.7558,37.6173'. Data comes from Nominatim and OSRM, needs "
        "no API key, and is cached in memory for 10 minutes. Each request has a 25-second "
        "default timeout (30 maximum); a timed-out request, or one whose TLS/connection is "
        "dropped, is retried once with double the timeout. Only when the retry is also lost "
        "does the tool return service_timeout (timeout) or service_unreachable (broken "
        "connection; the human message names no exception classes and the raw exception text "
        "is in the separate detail field). Other failures return network_error; an unknown "
        "address or an impossible route returns not_found. Every answer carries attempt and "
        "attempts for its final service request (0 when served from cache)."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["geocode", "reverse", "route"],
                "default": "geocode",
                "description": "geocode an address, reverse-geocode coordinates, or build a route.",
            },
            "query": {"type": "string", "description": "Address or place name (geocode)."},
            "latitude": {
                "type": "number",
                "minimum": -90,
                "maximum": 90,
                "description": "Latitude in degrees (reverse).",
            },
            "longitude": {
                "type": "number",
                "minimum": -180,
                "maximum": 180,
                "description": "Longitude in degrees (reverse).",
            },
            "from": {
                "type": "string",
                "description": "Route start: address or 'latitude,longitude' (route).",
            },
            "to": {
                "type": "string",
                "description": "Route finish: address or 'latitude,longitude' (route).",
            },
            "mode": {
                "type": "string",
                "enum": ["auto", "walk", "bike"],
                "default": "auto",
                "description": "Travel mode: car, on foot, or by bike (route).",
            },
            "limit": {
                "type": "integer",
                "minimum": 1,
                "maximum": MAX_LIMIT,
                "default": DEFAULT_LIMIT,
                "description": "Maximum geocode results (geocode).",
            },
            "steps": {
                "type": "boolean",
                "default": True,
                "description": "Include turn-by-turn steps (route).",
            },
            "timeout": {
                "type": "number",
                "minimum": 1,
                "maximum": MAX_TIMEOUT,
                "default": DEFAULT_TIMEOUT,
                "description": (
                    "Maximum seconds to wait for each map service; a timeout is retried "
                    "once with double this value."
                ),
            },
        },
        "required": ["action"],
        "additionalProperties": False,
    },
}


registry.register(
    name="maps",
    toolset="prism_maps_tools",
    schema=_SCHEMA,
    handler=_handle_maps,
    description="Geocode addresses and build OSRM routes with distance and steps.",
    emoji="🗺️",
)

__all__ = [
    "MapsToolError",
    "clear_cache",
    "geocode",
    "maps_tool",
    "reverse",
    "route",
    "user_agent",
    "_SCHEMA",
]
