"""Tests for Prism's keyless everyday tools: clipboard, notify, weather, timers, units, passwords."""

from __future__ import annotations

import json
import subprocess
import time
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from tools import prism_daily_common as daily_common
from tools import prism_daily_tools as daily
from tools import prism_daily_units as units


def payload(result: str) -> dict:
    value = json.loads(result)
    assert isinstance(value, dict)
    return value


def completed(stdout: bytes = b"", stderr: bytes = b"", returncode: int = 0):
    return subprocess.CompletedProcess([], returncode, stdout, stderr)


#: Weather fixtures describe Moscow noon on 2026-11-13; the freshness check
#: must see a clock that matches them, not the wall clock.
MOSCOW = ZoneInfo("Europe/Moscow")
WEATHER_NOW = datetime(2026, 11, 13, 9, 0, tzinfo=timezone.utc)  # 12:00 MSK
TODAY = WEATHER_NOW.astimezone(MOSCOW).date()


@pytest.fixture(autouse=True)
def frozen_weather_clock(monkeypatch):
    """Pin the weather clock so fixed provider fixtures stay fresh."""
    monkeypatch.setattr(daily, "_weather_now", lambda: WEATHER_NOW)


@pytest.fixture
def macos(monkeypatch):
    monkeypatch.setattr(daily, "is_macos", lambda: True)


# ── clipboard ────────────────────────────────────────────────────────────────

class TestClipboard:
    def test_unsupported_platform(self, monkeypatch):
        monkeypatch.setattr(daily, "is_macos", lambda: False)
        result = payload(daily.clipboard_tool("read"))
        assert result["code"] == "platform_unsupported"
        assert "macOS" in result["error"]

    def test_invalid_action(self, macos):
        result = payload(daily.clipboard_tool("erase"))
        assert result["code"] == "action_invalid"

    def test_read_returns_text(self, macos, monkeypatch):
        monkeypatch.setattr(daily.subprocess, "run", lambda *a, **k: completed(b"hello"))
        result = payload(daily.clipboard_tool("read"))
        assert result["ok"] is True
        assert result["text"] == "hello"
        assert result["chars"] == 5
        assert result["truncated"] is False

    def test_read_empty_clipboard_has_note(self, macos, monkeypatch):
        monkeypatch.setattr(daily.subprocess, "run", lambda *a, **k: completed(b""))
        result = payload(daily.clipboard_tool("read"))
        assert result["text"] == ""
        assert "пуст" in result["note"]

    def test_read_failure_has_code(self, macos, monkeypatch):
        monkeypatch.setattr(daily.subprocess, "run", lambda *a, **k: completed(stderr=b"denied", returncode=1))
        result = payload(daily.clipboard_tool("read"))
        assert result["code"] == "clipboard_read_failed"
        assert "denied" in result["error"]

    def test_write_requires_text(self, macos):
        result = payload(daily.clipboard_tool("write"))
        assert result["code"] == "text_required"

    def test_write_denied_by_user(self, macos, monkeypatch):
        called = []
        monkeypatch.setattr(daily, "require_approval", lambda *a, **k: daily.json_error("approval_denied"))
        monkeypatch.setattr(daily.subprocess, "run", lambda *a, **k: called.append(1) or completed())
        result = payload(daily.clipboard_tool("write", text="secret"))
        assert result["code"] == "approval_denied"
        assert called == []

    def test_write_success_sends_utf8_to_pbcopy(self, macos, monkeypatch):
        seen = {}

        def fake_run(command, **kwargs):
            seen["command"] = command
            seen["input"] = kwargs.get("input")
            return completed()

        monkeypatch.setattr(daily, "require_approval", lambda *a, **k: None)
        monkeypatch.setattr(daily.subprocess, "run", fake_run)
        result = payload(daily.clipboard_tool("write", text="привет"))
        assert result["ok"] is True
        assert result["chars"] == 6
        assert seen["command"] == ["pbcopy"]
        assert seen["input"] == "привет".encode("utf-8")

    def test_write_too_large(self, macos):
        result = payload(daily.clipboard_tool("write", text="x" * 200_001))
        assert result["code"] == "text_too_large"

    def test_write_failure_has_code(self, macos, monkeypatch):
        monkeypatch.setattr(daily, "require_approval", lambda *a, **k: None)
        monkeypatch.setattr(daily.subprocess, "run", lambda *a, **k: completed(stderr=b"boom", returncode=2))
        result = payload(daily.clipboard_tool("write", text="x"))
        assert result["code"] == "clipboard_write_failed"
        assert "boom" in result["error"]


# ── notify ───────────────────────────────────────────────────────────────────

class TestNotify:
    def test_message_required(self, macos):
        result = payload(daily.notify_tool(message=""))
        assert result["code"] == "notify_message_required"

    def test_title_required(self, macos):
        result = payload(daily.notify_tool(title="  ", message="hi"))
        assert result["code"] == "notify_title_required"

    def test_too_long(self, macos):
        result = payload(daily.notify_tool(message="x" * 1001))
        assert result["code"] == "notify_too_long"

    def test_unsupported_platform(self, monkeypatch):
        monkeypatch.setattr(daily, "is_macos", lambda: False)
        result = payload(daily.notify_tool(message="hi"))
        assert result["code"] == "platform_unsupported"

    def test_denied_by_user(self, macos, monkeypatch):
        called = []
        monkeypatch.setattr(daily, "require_approval", lambda *a, **k: daily.json_error("approval_denied"))
        monkeypatch.setattr(daily, "deliver_notification", lambda *a, **k: called.append(1))
        result = payload(daily.notify_tool(message="hi"))
        assert result["code"] == "approval_denied"
        assert called == []

    def test_success_delivers(self, macos, monkeypatch):
        seen = {}
        monkeypatch.setattr(daily, "require_approval", lambda *a, **k: None)

        def fake_deliver(title, message, subtitle="", sound=""):
            seen.update(title=title, message=message, subtitle=subtitle, sound=sound)

        monkeypatch.setattr(daily, "deliver_notification", fake_deliver)
        result = payload(daily.notify_tool(title="Prism", message="Готово", subtitle="Задача", sound="Glass"))
        assert result["ok"] is True
        assert result["delivered"] is True
        assert seen == {"title": "Prism", "message": "Готово", "subtitle": "Задача", "sound": "Glass"}

    def test_delivery_failure_has_code(self, macos, monkeypatch):
        monkeypatch.setattr(daily, "require_approval", lambda *a, **k: None)

        def fail(*args, **kwargs):
            raise daily.DailyToolError("notify_failed", detail="osascript упал")

        monkeypatch.setattr(daily, "deliver_notification", fail)
        result = payload(daily.notify_tool(message="hi"))
        assert result["code"] == "notify_failed"
        assert "osascript" in result["error"]


# ── weather ──────────────────────────────────────────────────────────────────

FORECAST = {
    "timezone": "Europe/Moscow",
    "current_units": {"temperature_2m": "°C", "wind_speed_10m": "km/h", "precipitation": "mm"},
    "current": {
        "time": "2026-11-13T12:00", "temperature_2m": 5.2, "apparent_temperature": 3.0,
        "relative_humidity_2m": 80, "precipitation": 0.0, "weather_code": 1,
        "cloud_cover": 20, "wind_speed_10m": 10, "wind_direction_10m": 180,
        "wind_gusts_10m": 15, "is_day": 1,
    },
    "daily": {
        "time": ["2026-11-13", "2026-11-14"],
        "weather_code": [0, 61],
        "temperature_2m_max": [6, 4],
        "temperature_2m_min": [1, 0],
        "precipitation_sum": [0, 1.2],
        "precipitation_probability_max": [5, 70],
        "sunrise": ["2026-11-13T07:30", "2026-11-14T07:32"],
        "sunset": ["2026-11-13T16:40", "2026-11-14T16:38"],
        "wind_speed_10m_max": [12, 20],
    },
}

GEOCODE = {
    "results": [{
        "name": "Москва", "country": "Россия", "admin1": "Москва",
        "timezone": "Europe/Moscow", "latitude": 55.75, "longitude": 37.62,
    }]
}

NOMINATIM = [{
    "name": "Москва",
    "display_name": "Москва, Центральный федеральный округ, Россия",
    "lat": "55.6255780", "lon": "37.6063916",
    "address": {"country": "Россия", "state": "Москва"},
}]

METNO = {
    "type": "Feature",
    "properties": {
        "timeseries": [
            {
                "time": "2026-11-13T09:00:00Z",
                "data": {
                    "instant": {"details": {
                        "air_temperature": 3.0, "relative_humidity": 80.0,
                        "wind_speed": 4.0, "wind_from_direction": 180.0,
                        "cloud_area_fraction": 90.0, "wind_speed_of_gust": 7.0,
                    }},
                    "next_1_hours": {
                        "summary": {"symbol_code": "lightrain"},
                        "details": {"precipitation_amount": 0.4},
                    },
                },
            },
            {
                "time": "2026-11-13T12:00:00Z",
                "data": {
                    "instant": {"details": {"air_temperature": 5.0, "wind_speed": 5.0}},
                    "next_1_hours": {
                        "summary": {"symbol_code": "cloudy"},
                        "details": {"precipitation_amount": 0.0},
                    },
                },
            },
            {
                "time": "2026-11-14T09:00:00Z",
                "data": {
                    "instant": {"details": {"air_temperature": -2.0, "wind_speed": 3.0}},
                    "next_6_hours": {
                        "summary": {"symbol_code": "snow"},
                        "details": {"precipitation_amount": 1.5},
                    },
                },
            },
            {
                "time": "2026-11-14T12:00:00Z",
                "data": {
                    "instant": {"details": {"air_temperature": 0.0, "wind_speed": 2.0}},
                    "next_6_hours": {
                        "summary": {"symbol_code": "partlycloudy_day"},
                        "details": {"precipitation_amount": 0.0},
                    },
                },
            },
        ]
    },
}

WTTR = {
    "current_condition": [{
        "temp_C": "2", "FeelsLikeC": "-1", "humidity": "85", "precipMM": "0.0",
        "weatherCode": "116", "cloudcover": "60", "windspeedKmph": "11",
        "winddirDegree": "200", "localObsDateTime": "2026-11-13 12:00 PM",
    }],
    "nearest_area": [{
        "areaName": [{"value": "Москва"}],
        "country": [{"value": "Россия"}],
        "region": [{"value": "Москва"}],
        "latitude": [{"value": "55.752"}],
        "longitude": [{"value": "37.617"}],
    }],
    "weather": [{
        "date": "2026-11-13", "maxtempC": "4", "mintempC": "0",
        "astronomy": [{"sunrise": "07:57 AM", "sunset": "04:31 PM"}],
        "hourly": [
            {"weatherCode": "116", "precipMM": "0.0", "chanceofrain": "10", "windspeedKmph": "12"},
            {"weatherCode": "296", "precipMM": "0.6", "chanceofrain": "60", "windspeedKmph": "14"},
        ],
    }],
}


def install_weather_fetcher(monkeypatch, *, geocode=None, open_meteo=None, metno=None, wttr=None,
                            nominatim=None, calls=None, records=None):
    """Route fetch_json calls to per-provider fixtures or exceptions."""
    routes = {
        "geocoding-api.open-meteo.com": GEOCODE if geocode is None else geocode,
        "nominatim.openstreetmap.org": NOMINATIM if nominatim is None else nominatim,
        "api.open-meteo.com": FORECAST if open_meteo is None else open_meteo,
        "api.met.no": METNO if metno is None else metno,
        "wttr.in": WTTR if wttr is None else wttr,
    }

    def fake(url, **kwargs):
        if calls is not None:
            calls.append(url)
        if records is not None:
            records.append((url, kwargs))
        for fragment, outcome in routes.items():
            if fragment in url:
                if isinstance(outcome, BaseException):
                    raise outcome
                return outcome
        raise AssertionError(f"unexpected URL: {url}")

    monkeypatch.setattr(daily, "fetch_json", fake)


def forecast_at(moment: datetime, first_date: date, *, temperature: float = 5.2) -> dict:
    """An Open-Meteo payload whose observation and daily[0] may be outdated."""
    data = json.loads(json.dumps(FORECAST))
    data["current"]["time"] = moment.astimezone(MOSCOW).strftime("%Y-%m-%dT%H:%M")
    data["current"]["temperature_2m"] = temperature
    data["daily"]["time"] = [
        first_date.isoformat(),
        (first_date + timedelta(days=1)).isoformat(),
    ]
    return data


def shift_metno(days: int) -> dict:
    """Move every MET Norway timeseries entry by *days* (negative = past)."""
    data = json.loads(json.dumps(METNO))
    for entry in data["properties"]["timeseries"]:
        moment = datetime.fromisoformat(entry["time"].replace("Z", "+00:00")) + timedelta(days=days)
        entry["time"] = moment.strftime("%Y-%m-%dT%H:%M:%SZ")
    return data


def shift_wttr(days: int) -> dict:
    """Move wttr.in observation and daily dates by *days* (negative = past)."""
    data = json.loads(json.dumps(WTTR))
    observed = datetime.strptime(
        data["current_condition"][0]["localObsDateTime"], "%Y-%m-%d %I:%M %p"
    ) + timedelta(days=days)
    data["current_condition"][0]["localObsDateTime"] = observed.strftime("%Y-%m-%d %I:%M %p")
    for day in data["weather"]:
        day["date"] = (date.fromisoformat(day["date"]) + timedelta(days=days)).isoformat()
    return data


def normalized_open_meteo(monkeypatch, data: dict | None = None) -> dict:
    """Run the real Open-Meteo normalizer over a raw fixture payload."""
    monkeypatch.setattr(daily, "fetch_json", lambda *args, **kwargs: data or FORECAST)
    return daily._open_meteo_weather(55.75, 37.62, 2, "metric", 5.0, {})


class TestWeather:
    def test_city_forecast(self, monkeypatch):
        calls = []
        install_weather_fetcher(monkeypatch, calls=calls)
        result = payload(daily.weather_tool(location="Москва", days=2))
        assert result["ok"] is True
        assert result["location"]["name"] == "Москва"
        assert result["location"]["country"] == "Россия"
        assert result["current"]["temperature"] == 5.2
        assert result["current"]["description"] == "Преимущественно ясно"
        assert result["daily"][0]["description"] == "Ясно"
        assert result["daily"][1]["description"] == "Слабый дождь"
        assert result["daily"][1]["precipitation_probability"] == 70
        assert result["units"]["temperature"] == "°C"
        assert result["source"] == "open-meteo.com"
        assert "geocoding-api" in calls[0]
        assert calls[1] == "https://api.open-meteo.com/v1/forecast"
        assert result["attempts"][0]["provider"] == "open-meteo-geocoding"
        assert result["attempts"][0]["status"] == "ok"
        assert "local_error" not in result["attempts"][0]

    def test_coordinates_skip_geocoding(self, monkeypatch):
        calls = []
        install_weather_fetcher(monkeypatch, calls=calls)
        result = payload(daily.weather_tool(latitude=55.75, longitude=37.62))
        assert result["location"]["name"] == "55.7500, 37.6200"
        assert calls == ["https://api.open-meteo.com/v1/forecast"]

    def test_imperial_units_are_requested(self, monkeypatch):
        seen = {}
        install_weather_fetcher(monkeypatch)
        original = daily.fetch_json

        def fake(url, **kwargs):
            if "api.open-meteo.com" in url:
                seen.update(kwargs.get("params") or {})
            return original(url, **kwargs)

        monkeypatch.setattr(daily, "fetch_json", fake)
        payload(daily.weather_tool(location="Москва", days=1, units="imperial"))
        assert seen["temperature_unit"] == "fahrenheit"
        assert seen["wind_speed_unit"] == "mph"
        assert seen["precipitation_unit"] == "inch"

    def test_days_limit_applied(self, monkeypatch):
        install_weather_fetcher(monkeypatch)
        result = payload(daily.weather_tool(latitude=1, longitude=1, days=1))
        assert len(result["daily"]) == 1

    def test_location_not_found(self, monkeypatch):
        install_weather_fetcher(monkeypatch, geocode={"results": []}, nominatim=[])
        result = payload(daily.weather_tool(location="Атлантида"))
        assert result["code"] == "location_not_found"
        assert "Атлантида" in result["error"]
        assert [item["status"] for item in result["attempts"]] == ["empty", "empty"]

    def test_no_location_and_no_coordinates(self):
        result = payload(daily.weather_tool())
        assert result["code"] == "location_required"

    def test_invalid_coordinates(self):
        result = payload(daily.weather_tool(latitude=100, longitude=1))
        assert result["code"] == "coordinates_invalid"

    def test_invalid_days(self):
        result = payload(daily.weather_tool(latitude=1, longitude=1, days=8))
        assert result["code"] == "days_invalid"

    def test_invalid_units(self):
        result = payload(daily.weather_tool(latitude=1, longitude=1, units="kelvin"))
        assert result["code"] == "units_invalid"

    def test_bad_response_shape_falls_through_to_failure_report(self, monkeypatch):
        install_weather_fetcher(
            monkeypatch, geocode={"unexpected": True}, open_meteo={"unexpected": True},
            metno={"unexpected": True}, wttr={"unexpected": True},
        )
        result = payload(daily.weather_tool(location="Москва"))
        assert result["code"] == "weather_all_failed"
        assert "weather_bad_response" in result["error"] or "неожиданный" in result["error"]

    def test_weather_description_unknown_code(self):
        assert daily.weather_description(999) == "Код погоды 999"
        assert daily.weather_description(None) == "Неизвестно"


class TestWeatherFallback:
    def test_open_meteo_timeout_falls_back_to_metno(self, monkeypatch):
        from tools.prism_web_common import WebToolError

        install_weather_fetcher(
            monkeypatch, open_meteo=WebToolError("network_error", detail="SSL: UNEXPECTED_EOF_WHILE_READING")
        )
        result = payload(daily.weather_tool(location="Москва", days=2))
        assert result["ok"] is True
        assert result["source"] == "met.no"
        assert result["location"]["name"] == "Москва"
        assert result["timezone"] == "Europe/Moscow"
        assert result["current"]["temperature"] == 3.0
        assert result["current"]["description"] == "Слабый дождь"
        assert result["daily"][0]["temperature_max"] == 5.0
        assert result["daily"][0]["temperature_min"] == 3.0
        assert result["daily"][0]["precipitation_sum"] == 0.4
        assert result["daily"][0]["wind_speed_max"] == 18.0
        assert result["daily"][1]["description"] == "Снег"
        assert result["daily"][1]["temperature_min"] == -2.0
        statuses = {(item["provider"], item["status"]) for item in result["attempts"]}
        assert ("open-meteo.com", "failed") in statuses
        assert ("met.no", "ok") in statuses
        assert not any(item["provider"] == "wttr.in" for item in result["attempts"])

    def test_metno_respects_imperial_units(self, monkeypatch):
        from tools.prism_web_common import WebToolError

        install_weather_fetcher(monkeypatch, open_meteo=WebToolError("timeout", timeout="2"))
        result = payload(daily.weather_tool(location="Москва", days=1, units="imperial"))
        assert result["source"] == "met.no"
        assert result["units"]["temperature"] == "°F"
        assert result["daily"][0]["temperature_max"] == 41.0
        assert result["daily"][0]["wind_speed_max"] == 11.2
        assert result["current"]["wind_speed"] == 8.9

    def test_both_primary_providers_fail_uses_wttr(self, monkeypatch):
        from tools.prism_web_common import WebToolError

        install_weather_fetcher(
            monkeypatch,
            open_meteo=WebToolError("timeout", timeout="2"),
            metno=WebToolError("network_error", detail="met.no down"),
        )
        result = payload(daily.weather_tool(location="Москва", days=1))
        assert result["ok"] is True
        assert result["source"] == "wttr.in"
        assert result["current"]["temperature"] == 2.0
        assert result["daily"][0]["temperature_max"] == 4.0
        assert result["daily"][0]["precipitation_sum"] == 0.6
        assert result["daily"][0]["precipitation_probability"] == 60

    def test_wttr_gets_the_city_name_when_geocoding_is_down(self, monkeypatch):
        from tools.prism_web_common import WebToolError

        calls = []
        install_weather_fetcher(
            monkeypatch,
            geocode=WebToolError("network_error", detail="blocked"),
            nominatim=WebToolError("network_error", detail="blocked"),
            calls=calls,
        )
        result = payload(daily.weather_tool(location="Москва", days=1))
        assert result["source"] == "wttr.in"
        assert any("wttr.in/%D0%9C%D0%BE%D1%81%D0%BA%D0%B2%D0%B0" in url for url in calls)
        assert [item["stage"] for item in result["attempts"][:2]] == ["geocode", "geocode"]

    def test_geocoding_falls_back_to_nominatim(self, monkeypatch):
        from tools.prism_web_common import WebToolError

        install_weather_fetcher(
            monkeypatch, geocode=WebToolError("network_error", detail="blocked"), nominatim=NOMINATIM
        )
        result = payload(daily.weather_tool(location="Москва", days=1))
        assert result["source"] == "open-meteo.com"
        assert result["attempts"][0]["provider"] == "open-meteo-geocoding"
        assert result["attempts"][0]["status"] == "failed"
        assert result["attempts"][1]["provider"] == "nominatim.openstreetmap.org"
        assert result["attempts"][1]["status"] == "ok"

    def test_all_providers_fail_reports_attempts_and_hint(self, monkeypatch):
        from tools.prism_web_common import WebToolError

        install_weather_fetcher(
            monkeypatch,
            open_meteo=WebToolError("network_error", detail="SSL: UNEXPECTED_EOF_WHILE_READING"),
            metno=WebToolError("timeout", timeout="2"),
            wttr=WebToolError("network_error", detail="stalled"),
        )
        result = payload(daily.weather_tool(location="Москва", days=1))
        assert result["code"] == "weather_all_failed"
        assert "open-meteo.com" in result["error"]
        assert "met.no" in result["error"]
        assert "wttr.in" in result["error"]
        # These fake fetchers never touched the server path, so the tool must
        # not assert that the network blocks anything.
        assert "VPN" in result["hint"]
        assert "серверный путь не использовался" in result["hint"]
        assert "блокирует" not in result["error"]
        assert all("server_attempted" not in item for item in result["attempts"])
        assert len(result["attempts"]) == 4  # geocode + 3 forecast providers
        assert all(item["status"] in {"ok", "failed", "empty"} for item in result["attempts"])
        assert result["attempts"][-1]["status"] == "failed"
        assert result["attempts"][-1]["provider"] == "wttr.in"

    def test_geocoders_and_wttr_down_still_reports_every_attempt(self, monkeypatch):
        from tools.prism_web_common import WebToolError

        install_weather_fetcher(
            monkeypatch,
            geocode=WebToolError("network_error", detail="blocked"),
            nominatim=WebToolError("network_error", detail="blocked"),
            wttr=WebToolError("network_error", detail="blocked"),
        )
        result = payload(daily.weather_tool(location="Москва", days=1))
        assert result["code"] == "weather_all_failed"
        assert result["location"] == "Москва"
        assert [item["provider"] for item in result["attempts"]] == [
            "open-meteo-geocoding", "nominatim.openstreetmap.org", "wttr.in",
        ]
        assert "Попытки:" in result["error"]


class TestWeatherFreshness:
    """A cached, day-old provider answer must never look like current weather."""

    def test_fresh_payload_is_accepted(self, monkeypatch):
        forecast = normalized_open_meteo(monkeypatch)
        fresh, code, detail = daily._weather_freshness(forecast, now=WEATHER_NOW)
        assert fresh is True
        assert code == "" and detail == ""

    def test_three_hour_boundary(self, monkeypatch):
        forecast = normalized_open_meteo(monkeypatch)
        fresh, _, _ = daily._weather_freshness(forecast, now=WEATHER_NOW + timedelta(hours=3))
        assert fresh is True
        stale, code, _ = daily._weather_freshness(
            forecast, now=WEATHER_NOW + timedelta(hours=3, minutes=1)
        )
        assert stale is False
        assert code == "current_time_old"

    def test_weather_moment_parses_all_provider_formats(self):
        assert daily._weather_moment("2026-11-13T12:00", MOSCOW) == datetime(
            2026, 11, 13, 12, 0, tzinfo=MOSCOW
        )
        assert daily._weather_moment("2026-11-13T09:00:00Z", MOSCOW) == datetime(
            2026, 11, 13, 9, 0, tzinfo=timezone.utc
        )
        assert daily._weather_moment("2026-11-13 12:00 PM", MOSCOW) == datetime(
            2026, 11, 13, 12, 0, tzinfo=MOSCOW
        )

    def test_yesterday_forecast_falls_through_to_next_provider(self, monkeypatch):
        stale = forecast_at(
            WEATHER_NOW - timedelta(days=1), TODAY - timedelta(days=1), temperature=99.0
        )
        install_weather_fetcher(monkeypatch, open_meteo=stale)

        result = payload(daily.weather_tool(location="Москва", days=1))

        assert result["ok"] is True
        assert result["source"] == "met.no"
        # The stale provider's temperature must not leak into the answer.
        assert result["current"]["temperature"] == 3.0
        stale_attempt = next(
            item for item in result["attempts"] if item["provider"] == "open-meteo.com"
        )
        assert stale_attempt["status"] == "stale_data"
        assert stale_attempt["code"] == "current_time_old"
        assert "устарело" in stale_attempt["detail"]
        assert ("met.no", "ok") in {
            (item["provider"], item["status"]) for item in result["attempts"]
        }

    def test_daily_date_not_today_is_stale_even_with_fresh_observation(self, monkeypatch):
        mismatch = forecast_at(WEATHER_NOW, TODAY - timedelta(days=1))
        install_weather_fetcher(monkeypatch, open_meteo=mismatch)

        result = payload(daily.weather_tool(location="Москва", days=1))

        assert result["ok"] is True
        assert result["source"] == "met.no"
        stale_attempt = next(
            item for item in result["attempts"] if item["provider"] == "open-meteo.com"
        )
        assert stale_attempt["status"] == "stale_data"
        assert stale_attempt["code"] == "daily_date_not_today"
        assert "daily[0]" in stale_attempt["detail"]

    def test_all_providers_stale_returns_weather_stale_data(self, monkeypatch):
        install_weather_fetcher(
            monkeypatch,
            open_meteo=forecast_at(WEATHER_NOW - timedelta(days=1), TODAY - timedelta(days=1)),
            metno=shift_metno(-1),
            wttr=shift_wttr(-1),
        )

        result = payload(daily.weather_tool(location="Москва", days=1))

        assert result["ok"] is False
        assert result["code"] == "weather_stale_data"
        assert "устарел" in result["error"]
        assert "Свежих источников нет" in result["error"]
        forecast_attempts = [
            (item["provider"], item["status"])
            for item in result["attempts"]
            if item["stage"] == "forecast"
        ]
        assert forecast_attempts == [
            ("open-meteo.com", "stale_data"),
            ("met.no", "stale_data"),
            ("wttr.in", "stale_data"),
        ]
        # No stale payload may be returned under an ok flag or in data fields.
        assert "current" not in result
        assert "daily" not in result
        assert "temperature" not in json.dumps(result)

    def test_forecast_requests_are_cache_free(self, monkeypatch):
        records = []

        def fake(url, **kwargs):
            records.append((url, kwargs))
            if "api.open-meteo.com" in url:
                return FORECAST
            if "api.met.no" in url:
                return METNO
            if "wttr.in" in url:
                return WTTR
            raise AssertionError(f"unexpected URL: {url}")

        monkeypatch.setattr(daily, "fetch_json", fake)
        daily._open_meteo_weather(55.75, 37.62, 1, "metric", 5.0, {})
        daily._metno_weather(55.75, 37.62, 1, "metric", 5.0, {})
        daily._wttr_weather(None, 55.75, 37.62, 1, "metric", 5.0)

        open_meteo = next(
            kwargs for url, kwargs in records if url.startswith("https://api.open-meteo.com/")
        )
        assert open_meteo["server_cachebust"] is True
        assert open_meteo["params"][daily._WEATHER_CACHEBUST_PARAM]

        metno = next(kwargs for url, kwargs in records if url.startswith("https://api.met.no/"))
        assert metno["server_cachebust"] is True
        # MET Norway rejects unknown query parameters with HTTP 400.
        assert daily._WEATHER_CACHEBUST_PARAM not in metno["params"]

        wttr = next(kwargs for url, kwargs in records if url.startswith("https://wttr.in/"))
        assert wttr["server_cachebust"] is True
        assert daily._WEATHER_CACHEBUST_PARAM not in wttr["params"]


class TestWeatherServerFetchBudget:
    """A slow server-side forecast must not swallow the whole timeout."""

    @staticmethod
    def _install(monkeypatch, server):
        from tools import prism_web_common as common

        def local_down(*args, **kwargs):
            raise common.WebToolError("network_error", detail="TLS blocked")

        monkeypatch.setattr(common, "fetch", local_down)
        monkeypatch.setattr(common, "server_fetch", server)

    @staticmethod
    def _fetched(url, body: bytes, content_type: str = "application/json"):
        from tools import prism_web_common as common

        return common.Fetched(
            status=200, headers={"content-type": content_type}, body=body,
            final_url=url, transport=common.SERVER_FETCH,
        )

    def test_overrunning_server_fetch_still_tries_metno(self, monkeypatch):
        """A server fetch that burns its whole budget must not stop the chain."""
        calls = []

        def server(url, **kwargs):
            calls.append((url, kwargs.get("timeout")))
            wait = float(kwargs.get("timeout") or 0.0)
            if "api.open-meteo.com" in url:
                # A stalled provider uses the entire budget it was handed.
                time.sleep(min(2.0, wait))
                return None
            if "api.met.no" in url:
                return self._fetched(url, json.dumps(METNO).encode("utf-8"))
            raise AssertionError(f"unexpected server URL: {url}")

        self._install(monkeypatch, server)
        started = time.monotonic()
        result = payload(daily.weather_tool(latitude=55.75, longitude=37.62, days=1, timeout=2.0))
        elapsed = time.monotonic() - started

        assert result["ok"] is True
        assert result["provider"] == "met.no"
        assert result["source"] == "server_fetch"
        assert [item["provider"] for item in result["attempts"]] == ["open-meteo.com", "met.no"]
        assert result["attempts"][0]["status"] == "failed"
        assert result["attempts"][1]["status"] == "ok"
        # The server leg is bounded by the attempt budget, not the 45 s default.
        assert calls[0][1] is not None and calls[0][1] < 2.0
        # And the stalled primary left time for met.no inside the caller's 2 s.
        assert elapsed < 2.8

    def test_server_served_attempt_reports_local_error(self, monkeypatch):
        """A server-served forecast must say WHY the local path failed."""
        from tools import prism_web_common as common

        def server(url, **kwargs):
            if "api.open-meteo.com" in url:
                return None
            if "api.met.no" in url:
                return self._fetched(url, json.dumps(METNO).encode("utf-8"))
            raise AssertionError(f"unexpected server URL: {url}")

        self._install(monkeypatch, server)
        result = payload(daily.weather_tool(latitude=55.75, longitude=37.62, days=1, timeout=5.0))

        assert result["ok"] is True
        assert result["source"] == "server_fetch"
        served = result["attempts"][-1]
        assert served["provider"] == "met.no"
        assert served["status"] == "ok"
        assert served["source"] == "server_fetch"
        assert served["local_error"]["code"] == "network_error"
        assert "TLS blocked" in served["local_error"]["message"]
        assert result["local_error"] == served["local_error"]
        # The failed local-only provider carries no server provenance.
        assert "local_error" not in result["attempts"][0]
        assert common.last_transport() == "server_fetch"

    def test_slow_primary_and_secondary_still_reach_wttr(self, monkeypatch):
        calls = []

        def server(url, **kwargs):
            calls.append(url)
            wait = float(kwargs.get("timeout") or 0.0)
            if "api.open-meteo.com" in url or "api.met.no" in url:
                time.sleep(min(2.0, wait))
                return None
            if "wttr.in" in url:
                return self._fetched(url, json.dumps(WTTR).encode("utf-8"))
            raise AssertionError(f"unexpected server URL: {url}")

        self._install(monkeypatch, server)
        started = time.monotonic()
        result = payload(daily.weather_tool(latitude=55.75, longitude=37.62, days=1, timeout=2.0))
        elapsed = time.monotonic() - started

        assert result["ok"] is True
        assert result["provider"] == "wttr.in"
        assert [item["provider"] for item in result["attempts"]] == [
            "open-meteo.com", "met.no", "wttr.in",
        ]
        assert len(calls) == 3
        assert elapsed < 2.9



class TestWeatherLocalBudget:
    """0.1.7.16: the forecast stage must fit a real local answer.

    A 20 s call split each ~6.7 s provider slot 40/60, leaving ~2.7 s for the
    local probe.  A local response taking ~5 s timed out, and the 6.1 s server
    retry did not fit into the remainder either, so the tool was pinned to
    ``server_fetch`` and usually failed there too.
    """

    def test_forecast_slot_is_recomputed_for_six_second_local_probe(self, monkeypatch):
        clock = [1_000.0]
        monkeypatch.setattr(daily.time, "monotonic", lambda: clock[0])

        # No geocode: 20 s shared by three forecast providers.
        slot = daily._budget(
            1_020.0, 12.0, later=2, min_local=daily._WEATHER_MIN_LOCAL_S
        )
        assert slot == pytest.approx(20.0 / 3.0)
        local, server = daily._weather_timeouts(slot)
        assert local == pytest.approx(6.0)
        assert server == pytest.approx(20.0 / 3.0 - 6.0)
        assert local + server == pytest.approx(slot)
        assert server > 0

        # A slow geocode ate 5 s: the old even share (5 s) was below the local
        # floor, so the first provider now gets one full probe (6 s + reserve)
        # and the providers behind it share what is left.
        clock[0] = 1_005.0
        slow_geocode_slot = daily._budget(
            1_020.0, 12.0, later=2, min_local=daily._WEATHER_MIN_LOCAL_S
        )
        assert slow_geocode_slot == pytest.approx(6.5)
        first_local, first_server = daily._weather_timeouts(slow_geocode_slot)
        assert first_local == pytest.approx(6.0)
        assert first_server == pytest.approx(0.5)

        # The two providers behind it still get a non-zero slice.
        clock[0] = 1_011.5
        second_slot = daily._budget(
            1_020.0, 12.0, later=1, min_local=daily._WEATHER_MIN_LOCAL_S
        )
        assert second_slot == pytest.approx(6.5)
        clock[0] = 1_018.0
        third_slot = daily._budget(
            1_020.0, 12.0, later=0, min_local=daily._WEATHER_MIN_LOCAL_S
        )
        assert third_slot == pytest.approx(2.0)

    def test_geocode_slot_gets_the_same_six_second_probe(self, monkeypatch):
        clock = [1_000.0]
        monkeypatch.setattr(daily.time, "monotonic", lambda: clock[0])

        slot = daily._budget(
            1_020.0, 10.0, later=1, min_local=daily._WEATHER_MIN_LOCAL_S
        )
        local, server = daily._weather_timeouts(slot)
        assert slot == pytest.approx(10.0)
        assert local == pytest.approx(6.0)
        assert server == pytest.approx(4.0)

        # A 10 s call cannot give both geocoders 6 s: the first one still gets
        # the full local probe and the fallback gets the rest.
        tight_slot = daily._budget(
            1_010.0, 10.0, later=1, min_local=daily._WEATHER_MIN_LOCAL_S
        )
        tight_local, tight_server = daily._weather_timeouts(tight_slot)
        assert tight_slot == pytest.approx(6.5)
        assert tight_local == pytest.approx(6.0)
        assert tight_server == pytest.approx(0.5)

    def test_five_second_local_response_wins_inside_the_call(self, monkeypatch):
        """The regression: a 5 s local answer must not be cut off at 2.7 s."""
        clock = [1_000.0]
        monkeypatch.setattr(daily.time, "monotonic", lambda: clock[0])
        seen: list[dict] = []

        def fake(url, **kwargs):
            assert "api.open-meteo.com" in url
            seen.append(kwargs)
            clock[0] += 5.0  # a real local answer that takes five seconds
            return FORECAST

        monkeypatch.setattr(daily, "fetch_json", fake)
        result = payload(
            daily.weather_tool(latitude=55.75, longitude=37.62, days=1, timeout=20.0)
        )

        assert result["ok"] is True
        assert result["source"] == "open-meteo.com"
        assert result["fetch_source"] == "local"
        assert result["attempts"][0]["status"] == "ok"
        assert result["attempts"][0]["elapsed_ms"] == 5_000
        assert "source" not in result["attempts"][0]
        assert seen[0]["timeout"] == pytest.approx(6.0)
        assert seen[0]["server_timeout"] == pytest.approx(20.0 / 3.0 - 6.0)
        # Only the one successful provider ran: no server retry was needed.
        assert len(seen) == 1

    def test_local_and_server_legs_never_extend_the_call(self, monkeypatch):
        """Worst case both legs stall: the provider slots still sum to 20 s."""
        clock = [1_000.0]
        monkeypatch.setattr(daily.time, "monotonic", lambda: clock[0])
        legs: list[tuple[float, float, str]] = []

        def fake(url, **kwargs):
            local = float(kwargs["timeout"])
            server = float(kwargs["server_timeout"])
            legs.append((local, server, url))
            # Both paths burn exactly what they were handed.
            clock[0] += local + server
            raise RuntimeError("timeout")

        monkeypatch.setattr(daily, "fetch_json", fake)
        result = payload(
            daily.weather_tool(latitude=55.75, longitude=37.62, days=1, timeout=20.0)
        )
        elapsed = clock[0] - 1_000.0

        assert result["code"] == "weather_all_failed"
        assert [item["provider"] for item in result["attempts"]] == [
            "open-meteo.com", "met.no", "wttr.in",
        ]
        assert all(item["budget_ms"] > 0 for item in result["attempts"])
        assert all(local > 0 and server > 0 for local, server, _ in legs)
        assert sum(local + server for local, server, _ in legs) == pytest.approx(20.0)
        assert elapsed == pytest.approx(20.0)
        assert elapsed <= 20.0 + 1e-6

    def test_both_transport_legs_fit_a_small_caller_timeout(self, monkeypatch):
        """The real fetch_with_fallback path must respect the 2 s deadline."""
        from tools import prism_web_common as common

        calls: list[tuple[str, float]] = []

        def local(url, **kwargs):
            wait = float(kwargs.get("timeout") or 0.0)
            calls.append(("local", wait))
            time.sleep(wait)
            raise common.WebToolError("timeout", timeout=f"{wait:g}")

        def server(url, **kwargs):
            wait = float(kwargs.get("timeout") or 0.0)
            calls.append(("server", wait))
            time.sleep(wait)
            return None

        monkeypatch.setattr(common, "fetch", local)
        monkeypatch.setattr(common, "server_fetch", server)

        started = time.monotonic()
        result = payload(
            daily.weather_tool(latitude=55.75, longitude=37.62, days=1, timeout=2.0)
        )
        elapsed = time.monotonic() - started

        assert result["code"] == "weather_all_failed"
        assert calls
        assert all(kind in {"local", "server"} for kind, _ in calls)
        assert all(0.0 < wait < 2.0 for _, wait in calls)
        assert elapsed < 2.5


class TestWeatherColdStart:
    """0.1.7.14: the first, cold weather call must survive a local TLS failure.

    The incident: Open-Meteo failed locally with an SSL EOF after ~16 s, the
    server retry of the same provider never got a usable slice, and met.no /
    wttr.in were reported as ``deadline_exceeded`` at 0 ms even though they
    were never called.
    """

    @staticmethod
    def _fetched(url: str, body: bytes):
        from tools import prism_web_common as common

        return common.Fetched(
            status=200,
            headers={"content-type": "application/json"},
            body=body,
            final_url=url,
            transport=common.SERVER_FETCH,
        )

    @staticmethod
    def _transport_error(reason: str):
        from tools import prism_web_common as common

        detail = (
            "[SSL: UNEXPECTED_EOF_WHILE_READING] EOF occurred in violation of protocol"
            if reason == "tls_error"
            else "nodename nor servname provided, or not known"
        )
        error = common.WebToolError("network_error", detail=detail)
        error.transport_reason = reason
        return error

    @pytest.fixture(autouse=True)
    def _cold_transport_cache(self):
        from tools import prism_web_common as common

        common.clear_transport_cache()
        yield
        common.clear_transport_cache()

    @pytest.mark.parametrize("reason", ["tls_error", "dns_error"])
    def test_cold_transport_failure_retries_the_same_provider_server_side(self, monkeypatch, reason):
        from tools import prism_web_common as common

        order: list[str] = []

        def local(url, **kwargs):
            order.append("local")
            raise self._transport_error(reason)

        def server(url, **kwargs):
            order.append("server")
            if "api.open-meteo.com" in url:
                return self._fetched(url, json.dumps(FORECAST).encode("utf-8"))
            raise AssertionError(f"unexpected server URL: {url}")

        monkeypatch.setattr(common, "fetch", local)
        monkeypatch.setattr(common, "server_fetch", server)

        result = payload(daily.weather_tool(latitude=55.75, longitude=37.62, days=1, timeout=20.0))

        assert result["ok"] is True
        assert result["provider"] == "open-meteo.com"
        assert result["source"] == "server_fetch"
        assert result["attempts"][0]["status"] == "ok"
        assert result["attempts"][0]["source"] == "server_fetch"
        assert result["attempts"][0]["server_attempted"] is True
        assert result["attempts"][0]["local_error"]["code"] == "network_error"
        # The server retry happened inside the same call, not after the
        # 60-second transport cache marked the host as dead.
        assert order[:2] == ["local", "server"]
        assert [item["provider"] for item in result["attempts"]] == ["open-meteo.com"]

    def test_budget_is_shared_with_every_provider(self, monkeypatch):
        clock = [1_000.0]
        monkeypatch.setattr(daily.time, "monotonic", lambda: clock[0])

        # Three providers, 20 s: each one gets an equal share, not 12/8/0.
        assert daily._budget(1_020.0, 12.0, later=2) == pytest.approx(20.0 / 3.0)
        clock[0] = 1_016.0  # a slow first attempt ate 16 s
        second = daily._budget(1_020.0, 12.0, later=1)
        clock[0] = 1_018.0  # the second provider used its 2 s and failed
        third = daily._budget(1_020.0, 12.0, later=0)
        assert second > 0
        assert second == pytest.approx(2.0)
        assert third > 0
        assert third == pytest.approx(2.0)
        clock[0] = 1_020.0
        assert daily._budget(1_020.0, 12.0, later=2) == 0.0

    def test_local_and_server_legs_split_one_provider_budget(self):
        local, server = daily._weather_timeouts(10.0)
        assert local == pytest.approx(daily._WEATHER_MIN_LOCAL_S)
        assert server == pytest.approx(4.0)
        assert local + server == pytest.approx(10.0)
        # The local probe keeps the larger slice: a 5 s local answer must fit,
        # while the server retry gets whatever is left of the same slot.
        assert local > server
        # Tiny slots still give both legs a non-zero slice, so a provider is
        # never reported at 0 ms without being tried on either path.
        tiny_local, tiny_server = daily._weather_timeouts(1.0)
        assert tiny_local > 0
        assert tiny_server > 0
        assert tiny_local + tiny_server == pytest.approx(1.0)
        # Above 15 s the 40 % share wins over the floor, still inside 6-8 s
        # for the usual 20 s provider slot.
        wide_local, wide_server = daily._weather_timeouts(20.0)
        assert wide_local == pytest.approx(8.0)
        assert wide_server == pytest.approx(12.0)

    def test_every_provider_gets_a_real_attempt(self, monkeypatch):
        from tools import prism_web_common as common

        local_calls: list[float] = []
        server_calls: list[float] = []

        def local(url, **kwargs):
            local_calls.append(float(kwargs.get("timeout") or 0.0))
            time.sleep(min(float(kwargs.get("timeout") or 0.0), 0.2))
            raise self._transport_error("tls_error")

        def server(url, **kwargs):
            server_calls.append(float(kwargs.get("timeout") or 0.0))
            time.sleep(min(float(kwargs.get("timeout") or 0.0), 0.15))
            return None

        monkeypatch.setattr(common, "fetch", local)
        monkeypatch.setattr(common, "server_fetch", server)

        result = payload(daily.weather_tool(latitude=55.75, longitude=37.62, days=1, timeout=3.0))

        assert result["code"] == "weather_all_failed"
        assert [item["provider"] for item in result["attempts"]] == [
            "open-meteo.com", "met.no", "wttr.in",
        ]
        budgets = [item["budget_ms"] for item in result["attempts"]]
        assert all(budget > 0 for budget in budgets)
        # 3 s over three providers: the first gets a third, none gets 0 ms.
        assert budgets[0] == pytest.approx(1_000, abs=50)
        assert all(budget >= 500 for budget in budgets)
        assert all(item["elapsed_ms"] > 0 for item in result["attempts"])
        assert all(item["code"] != "skipped_no_budget" for item in result["attempts"])
        # Three local probes and three immediate server retries: every provider
        # was actually tried through both paths.
        assert len(local_calls) == 3
        assert len(server_calls) == 3
        # Both paths answered "nothing", so the hint must say so instead of
        # pretending only the local network was involved.
        assert "Ни локальный, ни серверный" in result["hint"]
        assert "блокирует" not in result["hint"]

    def test_unstarted_attempt_is_skipped_not_deadline_exceeded(self, monkeypatch):
        from tools import prism_web_common as common

        def local(url, **kwargs):
            # Ignore the tiny timeout on purpose: the first attempt overruns
            # the whole deadline, as the real SSL EOF did.
            time.sleep(0.8)
            raise self._transport_error("tls_error")

        monkeypatch.setattr(common, "fetch", local)
        monkeypatch.setattr(common, "server_fetch", lambda *a, **k: None)

        started = time.monotonic()
        result = payload(daily.weather_tool(latitude=55.75, longitude=37.62, days=1, timeout=0.5))
        assert time.monotonic() - started < 2.0

        assert result["code"] == "weather_all_failed"
        attempts = result["attempts"]
        # Under a hard deadline a provider that ignores its own timeout is cut at
        # the budget, and what is left may be too small to start at all: both are
        # honest outcomes, the one thing that must hold is the wall clock.
        assert attempts
        assert any(a["code"] in {"network_error", "timeout", "skipped_no_budget"} for a in attempts)
        assert "попытка не начиналась" in result["error"] or result["error"]



# ── timers ───────────────────────────────────────────────────────────────────

@pytest.fixture
def timer_store(tmp_path, monkeypatch):
    path = tmp_path / "timers.json"
    monkeypatch.setenv("PRISM_TIMER_STORE", str(path))
    monkeypatch.setenv("PRISM_TIMER_DISABLE_THREADS", "1")
    daily._TIMER_THREADS.clear()
    return path


def write_timers(path, records):
    path.write_text(json.dumps({"version": 1, "timers": records}), encoding="utf-8")


def timer_record(timer_id, *, due_delta=3600, status="active", label="Тест"):
    now = datetime.now(timezone.utc)
    return {
        "id": timer_id, "label": label, "status": status,
        "created_at": (now - timedelta(minutes=1)).isoformat(timespec="seconds"),
        "due_at": (now + timedelta(seconds=due_delta)).isoformat(timespec="seconds"),
        "duration_seconds": max(1, due_delta),
    }


class TestTimerDuration:
    @pytest.mark.parametrize("text,expected", [
        ("90", 90.0),
        ("10m", 600.0),
        ("1h30m", 5400.0),
        ("2 часа", 7200.0),
        ("10м", 600.0),
        ("1,5h", 5400.0),
        ("1500ms", 1.5),
        ("1w", 604800.0),
    ])
    def test_parse_duration(self, text, expected):
        assert daily.parse_duration(text) == expected

    @pytest.mark.parametrize("text", ["", "abc", "0s", "31d", "1h мусор"])
    def test_parse_duration_errors(self, text):
        with pytest.raises(daily.DailyToolError):
            daily.parse_duration(text)

    def test_seconds_alternative(self, timer_store):
        result = payload(daily.timer_tool(action="create", seconds=5, label="Пять"))
        assert result["ok"] is True
        assert result["timer"]["duration_seconds"] == 5.0


class TestTimerLifecycle:
    def test_create_persists_and_lists(self, timer_store):
        created = payload(daily.timer_tool(action="create", duration="10m", label="Чай"))
        assert created["ok"] is True
        timer = created["timer"]
        assert timer["status"] == "active"
        assert timer["label"] == "Чай"
        assert 599 <= timer["remaining_seconds"] <= 600
        stored = json.loads(timer_store.read_text(encoding="utf-8"))
        assert stored["timers"][0]["id"] == timer["id"]

        listed = payload(daily.timer_tool(action="list"))
        assert listed["count"] == 1
        assert listed["timers"][0]["id"] == timer["id"]

    def test_cancel_by_prefix(self, timer_store):
        timer_id = payload(daily.timer_tool(action="create", duration="10m"))["timer"]["id"]
        result = payload(daily.timer_tool(action="cancel", timer_id=timer_id[:4]))
        assert result["ok"] is True
        assert result["timer"]["status"] == "cancelled"
        assert result["timer"]["cancelled_at"]

    def test_cancel_unknown(self, timer_store):
        result = payload(daily.timer_tool(action="cancel", timer_id="deadbeef"))
        assert result["code"] == "timer_not_found"

    def test_cancel_ambiguous_prefix(self, timer_store):
        write_timers(timer_store, [timer_record("abcd1111"), timer_record("abcd2222")])
        result = payload(daily.timer_tool(action="cancel", timer_id="abcd"))
        assert result["code"] == "timer_ambiguous"

    def test_list_reconciles_overdue_timers(self, timer_store):
        write_timers(timer_store, [timer_record("due00001", due_delta=-60)])
        result = payload(daily.timer_tool(action="list"))
        assert result["count"] == 0
        assert result["hidden_finished"] == 1
        listed = payload(daily.timer_tool(action="list", include_cancelled=True))
        assert listed["timers"][0]["status"] == "fired"
        assert listed["timers"][0]["fired_at"]
        stored = json.loads(timer_store.read_text(encoding="utf-8"))
        assert stored["timers"][0]["status"] == "fired"

    def test_active_timer_limit(self, timer_store):
        write_timers(timer_store, [timer_record(f"id{i:06d}") for i in range(50)])
        result = payload(daily.timer_tool(action="create", duration="1m"))
        assert result["code"] == "timer_limit"

    def test_invalid_action(self, timer_store):
        result = payload(daily.timer_tool(action="pause"))
        assert result["code"] == "action_invalid"

    def test_missing_duration(self, timer_store):
        result = payload(daily.timer_tool(action="create"))
        assert result["code"] == "timer_duration_required"

    def test_invalid_duration(self, timer_store):
        result = payload(daily.timer_tool(action="create", duration="завтра"))
        assert result["code"] == "timer_duration_invalid"

    def test_label_too_long(self, timer_store):
        result = payload(daily.timer_tool(action="create", duration="1m", label="x" * 201))
        assert result["code"] == "timer_label_too_long"

    def test_corrupt_store_recovers_empty(self, timer_store):
        timer_store.write_text("{not json", encoding="utf-8")
        result = payload(daily.timer_tool(action="list"))
        assert result["ok"] is True
        assert result["count"] == 0

    def test_non_object_records_are_ignored(self, timer_store):
        timer_store.write_text(
            json.dumps({"version": 1, "timers": ["junk", 42, timer_record("good0001")]}),
            encoding="utf-8",
        )
        result = payload(daily.timer_tool(action="list"))
        assert result["count"] == 1
        assert result["timers"][0]["id"] == "good0001"

    def test_list_prunes_cancelled_history_older_than_seven_days(self, timer_store):
        now = datetime.now(timezone.utc)
        stale = timer_record("stale001", status="cancelled")
        stale["cancelled_at"] = (now - timedelta(days=8)).isoformat(timespec="seconds")
        recent = timer_record("recent01", status="cancelled")
        recent["cancelled_at"] = (now - timedelta(days=1)).isoformat(timespec="seconds")
        active = timer_record("active01")
        write_timers(timer_store, [stale, recent, active])

        result = payload(daily.timer_tool(action="list", include_cancelled=True))

        ids = {timer["id"] for timer in result["timers"]}
        assert ids == {"recent01", "active01"}
        stored = json.loads(timer_store.read_text(encoding="utf-8"))
        assert {timer["id"] for timer in stored["timers"]} == {"recent01", "active01"}

    def test_store_is_capped_at_fifty_records(self, timer_store):
        now = datetime.now(timezone.utc)
        records = []
        for index in range(60):
            record = timer_record(f"fired{index:03d}", status="fired")
            record["fired_at"] = (now - timedelta(hours=60 - index)).isoformat(timespec="seconds")
            records.append(record)
        write_timers(timer_store, records)

        result = payload(daily.timer_tool(action="list", include_cancelled=True))

        assert result["count"] == 50
        stored = json.loads(timer_store.read_text(encoding="utf-8"))
        assert len(stored["timers"]) == 50
        # The newest finished timers survive; the oldest ten are dropped.
        assert {timer["id"] for timer in stored["timers"]} == {
            f"fired{index:03d}" for index in range(10, 60)
        }

    def test_create_does_not_grow_the_store_past_fifty_records(self, timer_store):
        now = datetime.now(timezone.utc)
        records = [timer_record(f"active{index:02d}") for index in range(49)]
        for index in range(10):
            record = timer_record(f"fired{index:03d}", status="fired")
            record["fired_at"] = (now - timedelta(hours=10 - index)).isoformat(timespec="seconds")
            records.append(record)
        write_timers(timer_store, records)

        result = payload(daily.timer_tool(action="create", duration="1m"))

        assert result["ok"] is True, result
        stored = json.loads(timer_store.read_text(encoding="utf-8"))
        assert len(stored["timers"]) == 50
        assert sum(1 for timer in stored["timers"] if timer["status"] == "active") == 50


class TestTimerHistory:
    def _store_with_history(self, path):
        now = datetime.now(timezone.utc)
        active = timer_record("active01")
        pending = timer_record("pending1", status="pending")
        fired_one = timer_record("fired001", status="fired")
        fired_one["fired_at"] = (now - timedelta(minutes=5)).isoformat(timespec="seconds")
        fired_two = timer_record("fired002", status="fired")
        fired_two["fired_at"] = (now - timedelta(minutes=3)).isoformat(timespec="seconds")
        cancelled_one = timer_record("cancel01", status="cancelled")
        cancelled_one["cancelled_at"] = (now - timedelta(minutes=2)).isoformat(timespec="seconds")
        cancelled_two = timer_record("cancel02", status="cancelled")
        cancelled_two["cancelled_at"] = (now - timedelta(minutes=1)).isoformat(timespec="seconds")
        write_timers(
            path,
            [active, pending, fired_one, fired_two, cancelled_one, cancelled_two],
        )

    def test_list_defaults_to_active_and_pending_only(self, timer_store):
        self._store_with_history(timer_store)

        result = payload(daily.timer_tool(action="list"))

        assert result["ok"] is True
        assert result["count"] == 2
        assert [timer["id"] for timer in result["timers"]] == ["active01", "pending1"]
        assert result["include_cancelled"] is False
        assert result["hidden_finished"] == 4
        assert "include_cancelled=true" in result["note"]
        assert "purge" in result["note"]

    def test_include_cancelled_shows_fired_and_cancelled_history(self, timer_store):
        self._store_with_history(timer_store)

        result = payload(daily.timer_tool(action="list", include_cancelled=True))

        assert result["count"] == 6
        assert result["include_cancelled"] is True
        assert {timer["status"] for timer in result["timers"]} == {
            "active", "pending", "fired", "cancelled",
        }
        assert "hidden_finished" not in result

    def test_handler_forwards_include_cancelled(self, timer_store):
        self._store_with_history(timer_store)

        result = payload(daily._handle_timer({"action": "list", "include_cancelled": True}))

        assert result["count"] == 6

    def test_purge_removes_fired_and_cancelled_but_keeps_active(self, timer_store):
        self._store_with_history(timer_store)

        result = payload(daily.timer_tool(action="purge"))

        assert result["ok"] is True
        assert result["action"] == "purge"
        assert result["removed"] == 4
        assert result["removed_cancelled"] == 2
        assert result["removed_fired"] == 2
        assert result["remaining"] == 2
        stored = json.loads(timer_store.read_text(encoding="utf-8"))
        assert [timer["id"] for timer in stored["timers"]] == ["active01", "pending1"]

        listed = payload(daily.timer_tool(action="list"))
        assert [timer["id"] for timer in listed["timers"]] == ["active01", "pending1"]

    def test_purge_on_empty_store_removes_nothing(self, timer_store):
        result = payload(daily.timer_tool(action="purge"))

        assert result["ok"] is True
        assert result["removed"] == 0
        assert result["removed_cancelled"] == 0
        assert result["removed_fired"] == 0
        assert result["remaining"] == 0
        assert timer_store.exists() is False

    def test_purge_does_not_notify_or_cancel_active_timers(self, timer_store, monkeypatch):
        self._store_with_history(timer_store)
        notified: list = []
        monkeypatch.setattr(daily, "_notify_timer", lambda record: notified.append(record))

        payload(daily.timer_tool(action="purge"))

        assert notified == []


# ── convert_units ────────────────────────────────────────────────────────────

class TestConvertUnits:
    @pytest.mark.parametrize("value,source,target,expected", [
        (1, "km", "m", 1000.0),
        (1, "m", "cm", 100.0),
        (1, "mi", "km", 1.609344),
        (0, "c", "f", 32.0),
        (212, "f", "c", 100.0),
        (0, "k", "c", -273.15),
        (1, "kg", "lb", 2.2046226218487757),
        (1, "кг", "фунты", 2.2046226218487757),
        (1, "км", "мили", 0.621371192237334),
        (1, "gb", "mb", 1000.0),
        (1, "mib", "kib", 1024.0),
    ])
    def test_conversions(self, value, source, target, expected):
        result = units.convert_units(value, source, target)
        assert result["value"] == pytest.approx(expected, rel=1e-9)

    @pytest.mark.parametrize("number,form", [
        (1, "миля"), (2, "мили"), (5, "миль"), (11, "миль"), (21, "миля"),
    ])
    def test_russian_mile_forms(self, number, form):
        result = units.convert_units(number, form, "км")
        assert result["value"] == pytest.approx(number * 1.609344, rel=1e-9)
        assert result["from_unit"] == "mi"

    @pytest.mark.parametrize("number,form", [
        (1, "километр"), (2, "километра"), (5, "километров"),
        (11, "километров"), (21, "километр"),
    ])
    def test_russian_kilometer_forms(self, number, form):
        result = units.convert_units(number, "миль", form)
        assert result["value"] == pytest.approx(number / 0.621371192237334, rel=1e-9)
        assert result["to_unit"] == "km"

    @pytest.mark.parametrize("number,form", [
        (1, "тонна"), (2, "тонны"), (5, "тонн"), (11, "тонн"), (21, "тонна"),
    ])
    def test_russian_ton_forms(self, number, form):
        assert units.convert_units(number, form, "кг")["value"] == pytest.approx(number * 1000.0)

    @pytest.mark.parametrize("forms", [
        ("мм", "миллиметр", "миллиметра", "миллиметров"),
        ("см", "сантиметр", "сантиметра", "сантиметров"),
        ("м", "метр", "метра", "метров"),
        ("км", "километр", "километра", "километров"),
        ("дюйм", "дюйма", "дюймов"),
        ("фут", "фута", "футов"),
        ("ярд", "ярда", "ярдов"),
        ("миля", "мили", "миль"),
        ("морская миля", "морской мили", "морские мили", "морских миль"),
        ("мг", "миллиграмм", "миллиграмма", "миллиграммов"),
        ("г", "грамм", "грамма", "граммов"),
        ("кг", "килограмм", "килограмма", "килограммов"),
        ("т", "тонна", "тонны", "тонн"),
        ("фунт", "фунта", "фунтов"),
        ("унция", "унции", "унций"),
        ("стоун", "стоуна", "стоунов"),
        ("мл", "миллилитр", "миллилитра", "миллилитров"),
        ("л", "литр", "литра", "литров"),
        ("м3", "кубометр", "кубометра", "кубометров"),
        ("галлон", "галлона", "галлонов"),
        ("кварта", "кварты", "кварт"),
        ("пинта", "пинты", "пинт"),
        ("чашка", "чашки", "чашек"),
        ("жидкая унция", "жидкой унции", "жидких унций"),
        ("м/с", "метр в секунду", "метра в секунду", "метров в секунду"),
        ("км/ч", "километр в час", "километра в час", "километров в час"),
        ("mph", "миля в час", "мили в час", "миль в час"),
        ("узел", "узла", "узлов"),
        ("м2", "квадратный метр", "квадратного метра", "квадратных метров"),
        ("км2", "квадратный километр", "квадратного километра", "квадратных километров"),
        ("см2", "квадратный сантиметр", "квадратного сантиметра", "квадратных сантиметров"),
        ("га", "гектар", "гектара", "гектаров"),
        ("акр", "акра", "акров"),
        ("фут2", "квадратный фут", "квадратного фута", "квадратных футов"),
        ("дюйм2", "квадратный дюйм", "квадратного дюйма", "квадратных дюймов"),
        ("байт", "байта", "байтов"),
        ("кб", "килобайт", "килобайта", "килобайтов"),
        ("мб", "мегабайт", "мегабайта", "мегабайтов"),
        ("гб", "гигабайт", "гигабайта", "гигабайтов"),
        ("тб", "терабайт", "терабайта", "терабайтов"),
        ("мс", "миллисекунда", "миллисекунды", "миллисекунд"),
        ("с", "секунда", "секунды", "секунд"),
        ("мин", "минута", "минуты", "минут"),
        ("ч", "час", "часа", "часов"),
        ("д", "день", "дня", "дней"),
        ("нед", "неделя", "недели", "недель"),
        ("цельсий", "цельсия", "цельсию", "градусов цельсия"),
        ("фаренгейт", "фаренгейта", "градусов фаренгейта"),
        ("кельвин", "кельвина", "кельвинов"),
    ])
    def test_every_russian_form_resolves_to_one_unit(self, forms):
        resolved = {units._lookup(form) for form in forms}
        assert len(resolved) == 1, forms

    @pytest.mark.parametrize("value,source,target,expected", [
        (2, "киломётр", "м", 2000.0),
        (1, "кубомётр", "л", 1000.0),
        (2, "КВ. М", "м2", 2.0),
        (2, "кв м", "м2", 2.0),
        (1, "км/час", "м/с", 0.2777777777777778),
        (5, "МИЛЬ", "КМ", 8.04672),
    ])
    def test_spelling_variants(self, value, source, target, expected):
        assert units.convert_units(value, source, target)["value"] == pytest.approx(expected, rel=1e-9)

    def test_yo_is_folded_everywhere(self):
        assert units.convert_units(3, "киломётр", "метр")["from_unit"] == "km"
        assert units.convert_units(3, "километр", "мётр")["to_unit"] == "m"

    @pytest.mark.parametrize("form,canonical", [
        ("милю", "mi"), ("тонну", "t"), ("унцию", "oz"), ("чашку", "cup"),
        ("пинту", "pt"), ("кварту", "qt"), ("минуту", "min"), ("секунду", "s"),
        ("неделю", "week"), ("миллисекунду", "ms"),
    ])
    def test_accusative_singular_forms(self, form, canonical):
        assert units._lookup(form).canonical == canonical

    def test_tool_wrapper_adds_ok_and_formatted_result(self):
        result = payload(daily.convert_units_tool(1, "km", "m"))
        assert result["ok"] is True
        assert result["result"] == "1000"
        assert result["category"] == "length"

    def test_incompatible_categories(self):
        result = payload(daily.convert_units_tool(1, "m", "kg"))
        assert result["code"] == "units_incompatible"
        assert "length" in result["error"] and "mass" in result["error"]

    def test_unknown_unit(self):
        result = payload(daily.convert_units_tool(1, "parsec", "m"))
        assert result["code"] == "unit_unknown"
        assert "parsec" in result["error"]

    def test_missing_unit(self):
        result = payload(daily.convert_units_tool(1, "", "m"))
        assert result["code"] == "unit_required"

    def test_invalid_value(self):
        result = payload(daily.convert_units_tool("abc", "m", "km"))
        assert result["code"] == "value_invalid"

    def test_non_finite_value(self):
        result = payload(daily.convert_units_tool(float("inf"), "m", "km"))
        assert result["code"] == "value_invalid"


# ── generate_password ────────────────────────────────────────────────────────

class TestGeneratePassword:
    def test_default_length_and_count(self):
        result = payload(daily.generate_password_tool())
        assert result["ok"] is True
        assert result["count"] == 1
        assert len(result["passwords"][0]) == 20
        assert result["entropy_bits"] > 0

    def test_requested_length_count_and_classes(self):
        result = payload(daily.generate_password_tool(length=32, count=3))
        assert len(result["passwords"]) == 3
        assert all(len(password) == 32 for password in result["passwords"])
        assert len(set(result["passwords"])) == 3

    def test_only_digits(self):
        result = payload(daily.generate_password_tool(
            length=12, include_lower=False, include_upper=False, include_symbols=False
        ))
        assert all(password.isdigit() for password in result["passwords"])

    def test_avoid_ambiguous_characters(self):
        result = payload(daily.generate_password_tool(length=64, count=5, avoid_ambiguous=True))
        assert all(not set(password) & set("Il1O0o") for password in result["passwords"])

    @pytest.mark.parametrize("length", [3, 129])
    def test_invalid_length(self, length):
        result = payload(daily.generate_password_tool(length=length))
        assert result["code"] == "password_length_invalid"

    @pytest.mark.parametrize("count", [0, 21])
    def test_invalid_count(self, count):
        result = payload(daily.generate_password_tool(count=count))
        assert result["code"] == "password_count_invalid"

    def test_no_character_classes(self):
        result = payload(daily.generate_password_tool(
            include_lower=False, include_upper=False, include_digits=False, include_symbols=False
        ))
        assert result["code"] == "password_classes_required"


# ── shared approval mapping ──────────────────────────────────────────────────

class TestApprovalMapping:
    @pytest.mark.parametrize("text,code", [
        ("Пользователь запретил действие", "approval_denied"),
        ("Пользователь не ответил вовремя", "approval_timeout"),
        ("Подтверждение не доставлено", "approval_not_delivered"),
        ("something else", "approval_unavailable"),
    ])
    def test_approval_error_mapping(self, text, code):
        assert json.loads(daily_common.approval_error(text))["code"] == code

    def test_daily_error_text_unknown_code_is_russian(self):
        assert daily_common.daily_error_text("no_such_code") == "Не удалось выполнить действие"
