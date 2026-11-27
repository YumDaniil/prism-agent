"""OpenStreetMap maps tool: geocoding, reverse geocoding, routing, cache and discovery."""

from __future__ import annotations

import json
import time
from types import SimpleNamespace

import httpx
import pytest

import tools.prism_maps_tool as maps
from tools.registry import registry
from tools.tool_search_catalog import _RU_ALIASES, build_catalog, search_catalog
from toolsets import resolve_toolset

NOMINATIM_PLACE = {
    "place_id": 101,
    "lat": "55.7535908",
    "lon": "37.6215013",
    "display_name": "Красная площадь, Тверской район, Москва, Россия",
    "name": "Красная площадь",
    "type": "pedestrian",
    "class": "highway",
    "importance": 0.82,
    "osm_type": "way",
    "osm_id": 123456,
    "address": {"city": "Москва", "country": "Россия", "road": "Красная площадь"},
}


def payload(result: str) -> dict:
    value = json.loads(result)
    assert isinstance(value, dict)
    return value


def osrm_payload(distance: float = 1200.5, duration: float = 600.0, steps: int = 2) -> dict:
    step_list = [
        {
            "distance": 300.0,
            "duration": 120.0,
            "name": "Тверская улица",
            "ref": "",
            "maneuver": {"type": "turn", "modifier": "left"},
        },
        {
            "distance": 900.5,
            "duration": 480.0,
            "name": "",
            "ref": "М-1",
            "maneuver": {"type": "arrive", "modifier": ""},
        },
    ]
    if steps != 2:
        step_list = [
            {
                "distance": 10.0,
                "duration": 5.0,
                "name": f"Улица {index}",
                "maneuver": {"type": "turn", "modifier": "right"},
            }
            for index in range(steps)
        ]
    return {
        "code": "Ok",
        "routes": [{
            "distance": distance,
            "duration": duration,
            "legs": [{"steps": step_list}],
        }],
    }


@pytest.fixture(autouse=True)
def _isolated_cache(monkeypatch):
    maps.clear_cache()
    monkeypatch.setattr(maps, "NOMINATIM_MIN_INTERVAL", 0.0)
    yield
    maps.clear_cache()


@pytest.fixture
def http(monkeypatch):
    """Replace httpx's transport, keeping our real client construction and headers."""
    state = SimpleNamespace(requests=[], handler=None, client_kwargs=[])
    real_client = httpx.Client

    def fake_client(*args, **kwargs):
        state.client_kwargs.append(dict(kwargs))

        def handle(request):
            state.requests.append(request)
            return state.handler(request)

        transport = httpx.MockTransport(handle)
        return real_client(*args, transport=transport, **kwargs)

    monkeypatch.setattr(httpx, "Client", fake_client)
    return state


def search_route(request: httpx.Request) -> httpx.Response:
    raise AssertionError(f"unexpected request: {request.url}")


# ── geocode ──────────────────────────────────────────────────────────────────

class TestGeocode:
    def test_returns_normalized_results_and_identifies_itself(self, http):
        http.handler = lambda request: httpx.Response(200, json=[NOMINATIM_PLACE, {"lat": "bad"}])

        result = payload(maps.geocode("  Красная площадь, Москва  ", limit=3))

        assert result["ok"] is True
        assert result["action"] == "geocode"
        assert result["query"] == "Красная площадь, Москва"
        assert result["count"] == 1
        assert result["cached"] is False
        assert result["attempt"] == 1
        assert result["attempts"] == 1
        place = result["results"][0]
        assert place["latitude"] == 55.7535908
        assert place["longitude"] == 37.6215013
        assert place["display_name"].startswith("Красная площадь")
        assert place["address"]["city"] == "Москва"
        assert place["osm_id"] == 123456

        request = http.requests[0]
        assert request.url.host == "nominatim.openstreetmap.org"
        assert request.url.path == "/search"
        assert request.url.params["q"] == "Красная площадь, Москва"
        assert request.url.params["format"] == "jsonv2"
        assert request.url.params["limit"] == "3"
        assert request.url.params["accept-language"] == "ru,en"
        headers = http.client_kwargs[0]["headers"]
        assert headers["User-Agent"] == maps.user_agent()
        assert headers["User-Agent"].startswith("PrismAgent/")
        assert "maps" in headers["User-Agent"]
        assert http.client_kwargs[0]["timeout"] == 25.0

    def test_default_timeout_is_25_seconds(self):
        assert maps.DEFAULT_TIMEOUT == 25.0
        assert maps.MAX_TIMEOUT == 30.0
        assert maps.MAX_ATTEMPTS == 2
        assert maps.RETRY_TIMEOUT_FACTOR == 2.0

    def test_empty_answer_is_not_found(self, http):
        http.handler = lambda request: httpx.Response(200, json=[])

        result = payload(maps.geocode("ул. Несуществующая 999"))

        assert result["ok"] is False
        assert result["code"] == "not_found"
        assert "не найден" in result["error"].lower()
        assert "ул. Несуществующая 999" in result["error"]

    def test_query_is_required(self, http):
        result = payload(maps.geocode("   "))
        assert result["code"] == "query_required"
        assert http.requests == []

    def test_query_length_is_bounded(self, http):
        result = payload(maps.geocode("x" * 501))
        assert result["code"] == "query_too_long"
        assert http.requests == []

    @pytest.mark.parametrize("limit", [0, 11, "junk", None])
    def test_invalid_limit_is_rejected(self, http, limit):
        result = payload(maps.geocode("Москва", limit=limit))
        assert result["code"] == "limit_invalid"
        assert http.requests == []

    def test_http_error_is_network_error(self, http):
        http.handler = lambda request: httpx.Response(503, text="maintenance")

        result = payload(maps.geocode("Москва"))

        assert result["code"] == "network_error"
        assert "HTTP 503" in result["error"]

    def test_rate_limit_explains_itself(self, http):
        http.handler = lambda request: httpx.Response(429, text="slow down")

        result = payload(maps.geocode("Москва"))

        assert result["code"] == "network_error"
        assert "429" in result["error"]

    def test_first_timeout_is_retried_with_doubled_timeout_and_succeeds(self, http):
        state = SimpleNamespace(calls=0)

        def handler(request):
            state.calls += 1
            if state.calls == 1:
                raise httpx.TimeoutException("slow", request=request)
            return httpx.Response(200, json=[NOMINATIM_PLACE])

        http.handler = handler

        result = payload(maps.geocode("Москва", timeout=3))

        assert state.calls == 2
        assert result["ok"] is True
        assert result["attempt"] == 2
        assert result["attempts"] == 2
        assert result["count"] == 1
        assert [kwargs["timeout"] for kwargs in http.client_kwargs] == [3.0, 6.0]

    def test_both_timeouts_return_service_timeout(self, http):
        state = SimpleNamespace(calls=0)

        def boom(request):
            state.calls += 1
            raise httpx.TimeoutException("slow", request=request)

        http.handler = boom

        result = payload(maps.geocode("Москва", timeout=3))

        assert state.calls == 2
        assert result["ok"] is False
        assert result["code"] == "service_timeout"
        assert result["attempt"] == 2
        assert result["attempts"] == 2
        assert "тайм-аут 3" in result["error"]
        assert "тайм-аут 6" in result["error"]
        assert "попыток: 2" in result["error"]
        assert "network_error" not in result["error"]
        assert [kwargs["timeout"] for kwargs in http.client_kwargs] == [3.0, 6.0]

    def test_connection_error_is_retried_once_then_reported_as_service_unreachable(self, http):
        state = SimpleNamespace(calls=0)

        def boom(request):
            state.calls += 1
            raise httpx.ConnectError(
                "[SSL: UNEXPECTED_EOF_WHILE_READING] EOF occurred in violation of protocol",
                request=request,
            )

        http.handler = boom

        result = payload(maps.geocode("Москва", timeout=3))

        assert state.calls == 2
        assert result["code"] == "service_unreachable"
        assert result["attempt"] == 2
        assert result["attempts"] == 2
        # The model-facing message is human text, not a Python exception dump.
        assert "ConnectError" not in result["error"]
        assert "SSL" not in result["error"]
        assert "UNEXPECTED_EOF" not in result["error"]
        assert "недоступен" in result["error"]
        assert "попыток: 2" in result["error"]
        # The raw transport text is preserved apart from that message.
        assert "ConnectError" in result["detail"]
        assert "UNEXPECTED_EOF_WHILE_READING" in result["detail"]
        assert [kwargs["timeout"] for kwargs in http.client_kwargs] == [3.0, 6.0]

    def test_connection_break_recovers_on_the_retry(self, http):
        state = SimpleNamespace(calls=0)

        def handler(request):
            state.calls += 1
            if state.calls == 1:
                raise httpx.ConnectError("tls eof", request=request)
            return httpx.Response(200, json=[NOMINATIM_PLACE])

        http.handler = handler

        result = payload(maps.geocode("Москва", timeout=3))

        assert state.calls == 2
        assert result["ok"] is True
        assert result["attempt"] == 2
        assert result["attempts"] == 2
        assert result["count"] == 1

    def test_non_json_answer_is_network_error(self, http):
        http.handler = lambda request: httpx.Response(200, content=b"<html>oops</html>")

        result = payload(maps.geocode("Москва"))

        assert result["code"] == "network_error"
        assert "не JSON" in result["error"]

    def test_unexpected_shape_is_network_error(self, http):
        http.handler = lambda request: httpx.Response(200, json={"error": "rate limited"})

        result = payload(maps.geocode("Москва"))

        assert result["code"] == "network_error"
        assert "не список" in result["error"]

    def test_second_identical_lookup_comes_from_memory(self, http):
        http.handler = lambda request: httpx.Response(200, json=[NOMINATIM_PLACE])

        first = payload(maps.geocode("Москва"))
        second = payload(maps.geocode("москва"))

        assert first["cached"] is False
        assert second["cached"] is True
        assert second["results"] == first["results"]
        assert first["attempt"] == 1
        assert first["attempts"] == 1
        assert second["attempt"] == 0
        assert second["attempts"] == 0
        assert len(http.requests) == 1

    def test_clear_cache_forces_a_new_request(self, http):
        http.handler = lambda request: httpx.Response(200, json=[NOMINATIM_PLACE])

        maps.geocode("Москва")
        maps.clear_cache()
        maps.geocode("Москва")

        assert len(http.requests) == 2


# ── reverse ──────────────────────────────────────────────────────────────────

class TestReverse:
    def test_returns_the_address(self, http):
        http.handler = lambda request: httpx.Response(200, json={
            "place_id": 7,
            "lat": "55.7535908",
            "lon": "37.6215013",
            "display_name": "Красная площадь, Москва",
            "name": "Красная площадь",
            "type": "pedestrian",
            "class": "highway",
            "osm_type": "way",
            "osm_id": 42,
            "address": {"road": "Красная площадь", "city": "Москва"},
        })

        result = payload(maps.reverse(55.7535908, 37.6215013))

        assert result["ok"] is True
        assert result["action"] == "reverse"
        assert result["attempt"] == 1
        assert result["attempts"] == 1
        assert result["display_name"] == "Красная площадь, Москва"
        assert result["address"]["road"] == "Красная площадь"
        request = http.requests[0]
        assert request.url.path == "/reverse"
        assert request.url.params["lat"] == "55.7535908"
        assert request.url.params["lon"] == "37.6215013"

    def test_comma_decimals_are_accepted(self, http):
        http.handler = lambda request: httpx.Response(200, json={"display_name": "x"})
        result = payload(maps.reverse("55,75", "37,61"))
        assert result["ok"] is True
        assert http.requests[0].url.params["lat"] == "55.7500000"

    def test_unknown_coordinates_are_not_found(self, http):
        http.handler = lambda request: httpx.Response(200, json={"error": "Unable to geocode"})

        result = payload(maps.reverse(0.0, 0.0))

        assert result["code"] == "not_found"
        assert "0.0, 0.0" in result["error"]
    @pytest.mark.parametrize("lat,lon", [(91, 0), (-91, 0), (0, 181), (0, -181), ("x", 1), (None, 1), (True, 1)])
    def test_invalid_coordinates_are_rejected(self, http, lat, lon):
        result = payload(maps.reverse(lat, lon))
        assert result["code"] in {"coordinates_invalid", "coordinates_required"}
        assert http.requests == []

    def test_missing_coordinates_are_explained(self, http):
        result = payload(maps.reverse(None, None))
        assert result["code"] == "coordinates_required"
        assert http.requests == []

    def test_reverse_result_is_cached(self, http):
        http.handler = lambda request: httpx.Response(200, json={"display_name": "Москва"})

        maps.reverse(55.75, 37.61)
        second = payload(maps.reverse(55.75, 37.61))

        assert second["cached"] is True
        assert second["attempt"] == 0
        assert second["attempts"] == 0
        assert len(http.requests) == 1


# ── route ────────────────────────────────────────────────────────────────────

class TestRoute:
    def test_coordinate_route_has_distance_time_and_steps(self, http):
        http.handler = lambda request: httpx.Response(200, json=osrm_payload())

        result = payload(maps.route("55.75,37.61", "55.76,37.62", mode="auto"))

        assert result["ok"] is True
        assert result["action"] == "route"
        assert result["mode"] == "auto"
        assert result["profile"] == "driving"
        assert result["distance_m"] == 1200.5
        assert result["distance_km"] == 1.2
        assert result["distance_text"] == "1,2 км"
        assert result["duration_s"] == 600
        assert result["duration_min"] == 10.0
        assert result["duration_text"] == "10 мин"
        assert result["steps_count"] == 2
        assert result["steps"][0]["instruction"] == "Поверните налево — Тверская улица"
        assert result["steps"][1]["instruction"] == "Прибытие в точку назначения"
        assert result["from"]["latitude"] == 55.75
        assert result["to"]["longitude"] == 37.62

        request = http.requests[0]
        assert request.url.host == "routing.openstreetmap.de"
        assert request.url.path == "/routed-car/route/v1/driving/37.610000,55.750000;37.620000,55.760000"
        assert request.url.params["overview"] == "false"
        assert request.url.params["steps"] == "true"
        assert request.url.params["alternatives"] == "false"

    @pytest.mark.parametrize("mode,path_part", [
        ("walk", "/routed-foot/route/v1/walking/"),
        ("bike", "/routed-bike/route/v1/cycling/"),
    ])
    def test_walking_and_cycling_profiles(self, http, mode, path_part):
        http.handler = lambda request: httpx.Response(200, json=osrm_payload())

        result = payload(maps.route("55.75,37.61", "55.76,37.62", mode=mode))

        assert result["ok"] is True
        assert result["profile"] in {"walking", "cycling"}
        assert path_part in http.requests[0].url.path

    def test_addresses_are_geocoded_once_each_and_cached(self, http):
        def handler(request):
            if request.url.path == "/search":
                query = request.url.params["q"]
                return httpx.Response(200, json=[{
                    **NOMINATIM_PLACE,
                    "display_name": f"Адрес: {query}",
                }])
            return httpx.Response(200, json=osrm_payload())

        http.handler = handler

        first = payload(maps.route("Красная площадь, Москва", "Патриаршие пруды, Москва"))
        second = payload(maps.route("Красная площадь, Москва", "Патриаршие пруды, Москва"))

        assert first["ok"] is True
        assert first["from"]["display_name"] == "Адрес: Красная площадь, Москва"
        assert first["to"]["display_name"] == "Адрес: Патриаршие пруды, Москва"
        assert first["cached"] is False
        assert second["cached"] is True
        assert len(http.requests) == 3  # two geocodes + one route; the repeat is cached

    def test_no_route_is_not_found(self, http):
        http.handler = lambda request: httpx.Response(200, json={"code": "NoRoute", "routes": []})

        result = payload(maps.route("55.75,37.61", "55.76,37.62"))

        assert result["code"] == "not_found"
        assert "не найден" in result["error"].lower()

    def test_point_too_far_from_a_road_is_explained(self, http):
        http.handler = lambda request: httpx.Response(200, json={"code": "NoSegment", "routes": []})

        result = payload(maps.route("55.75,37.61", "55.76,37.62"))

        assert result["code"] == "not_found"
        assert "далеко от дороги" in result["error"]

    def test_unknown_address_point_is_not_found(self, http):
        http.handler = lambda request: httpx.Response(200, json=[])

        result = payload(maps.route("Затерянный город", "55.76,37.62"))

        assert result["code"] == "not_found"
        assert result["field"] == "from"
        assert "Затерянный город" in result["error"]

    def test_missing_points_and_bad_mode_do_not_hit_the_network(self, http):
        http.handler = search_route

        missing = payload(maps.route("", "55.76,37.62"))
        bad_mode = payload(maps.route("55.75,37.61", "55.76,37.62", mode="fly"))

        assert missing["code"] == "point_required"
        assert "from" in missing["error"]
        assert bad_mode["code"] == "mode_invalid"
        assert http.requests == []

    def test_steps_can_be_switched_off(self, http):
        http.handler = lambda request: httpx.Response(200, json=osrm_payload())

        result = payload(maps.route("55.75,37.61", "55.76,37.62", steps=False))

        assert result["steps"] == []
        assert result["steps_count"] == 0
        assert http.requests[0].url.params["steps"] == "false"

    def test_string_false_also_switches_steps_off(self, http):
        http.handler = lambda request: httpx.Response(200, json=osrm_payload())

        result = payload(maps.route("55.75,37.61", "55.76,37.62", steps="false"))

        assert result["steps"] == []
        assert http.requests[0].url.params["steps"] == "false"

    def test_steps_are_capped(self, http):
        http.handler = lambda request: httpx.Response(200, json=osrm_payload(steps=205))

        result = payload(maps.route("55.75,37.61", "55.76,37.62"))

        assert result["steps_count"] == maps.MAX_STEPS
        assert result["steps_truncated"] is True

    def test_route_failure_is_network_error(self, http):
        http.handler = lambda request: httpx.Response(200, json={"code": "InvalidQuery"})

        result = payload(maps.route("55.75,37.61", "55.76,37.62"))

        assert result["code"] == "network_error"
        assert "InvalidQuery" in result["error"]

    def test_timeout_is_bounded(self, http):
        result = payload(maps.route("55.75,37.61", "55.76,37.62", timeout=31))
        assert result["code"] == "timeout_invalid"
        assert http.requests == []

    def test_route_timeout_is_retried_with_doubled_timeout(self, http):
        state = SimpleNamespace(calls=0)

        def handler(request):
            state.calls += 1
            if state.calls == 1:
                raise httpx.TimeoutException("slow", request=request)
            return httpx.Response(200, json=osrm_payload())

        http.handler = handler

        result = payload(maps.route("55.75,37.61", "55.76,37.62", timeout=4))

        assert state.calls == 2
        assert result["ok"] is True
        assert result["attempt"] == 2
        assert result["attempts"] == 2
        assert [kwargs["timeout"] for kwargs in http.client_kwargs] == [4.0, 8.0]

    def test_route_uses_the_default_25_second_timeout(self, http):
        http.handler = lambda request: httpx.Response(200, json=osrm_payload())

        result = payload(maps.route("55.75,37.61", "55.76,37.62"))

        assert result["ok"] is True
        assert result["attempt"] == 1
        assert result["attempts"] == 1
        assert http.client_kwargs[0]["timeout"] == 25.0


# ── dispatch ─────────────────────────────────────────────────────────────────

class TestDispatch:
    def test_registry_routes_actions(self, http):
        http.handler = lambda request: httpx.Response(200, json=[NOMINATIM_PLACE])

        result = payload(registry.dispatch("maps", {"action": "geocode", "query": "Москва"}))

        assert result["ok"] is True
        assert result["action"] == "geocode"
        assert result["attempt"] == 1
        assert result["attempts"] == 1

    def test_unknown_action_is_rejected(self, http):
        result = payload(registry.dispatch("maps", {"action": "explode"}))
        assert result["code"] == "action_invalid"


# ── registration and discovery ───────────────────────────────────────────────

class TestRegistration:
    def test_tool_is_registered_in_the_maps_toolset(self):
        entry = registry.get_entry("maps")

        assert entry is not None
        assert entry.toolset == "prism_maps_tools"
        assert entry.schema["name"] == "maps"
        assert entry.schema["description"]

    def test_module_is_auto_discovered(self):
        from tools.registry import discover_builtin_tools

        assert "tools.prism_maps_tool" in set(discover_builtin_tools())

    def test_toolset_resolves_and_rides_with_prism_system(self):
        assert set(resolve_toolset("prism_maps_tools")) == {"maps"}
        assert "maps" in set(resolve_toolset("prism_system"))

    def test_schema_is_a_closed_object_with_action_enum(self):
        function = registry.get_definitions({"maps"}).pop()["function"]
        parameters = function["parameters"]

        assert parameters["type"] == "object"
        assert parameters.get("additionalProperties") is False
        assert parameters["required"] == ["action"]
        assert parameters["properties"]["action"]["enum"] == ["geocode", "reverse", "route"]
        assert parameters["properties"]["mode"]["enum"] == ["auto", "walk", "bike"]
        assert parameters["properties"]["limit"]["maximum"] == maps.MAX_LIMIT
        assert parameters["properties"]["timeout"]["maximum"] == maps.MAX_TIMEOUT

    def test_description_documents_errors_and_cache(self):
        description = registry.get_entry("maps").schema["description"].lower()
        assert "network_error" in description
        assert "service_timeout" in description
        assert "service_unreachable" in description
        assert "detail" in description
        assert "not_found" in description
        assert "10 minutes" in description
        assert "25-second" in description
        assert "openstreetmap" in description

    def test_user_agent_carries_the_live_version(self):
        assert maps.user_agent().startswith(f"PrismAgent/{maps.application_version()} ")
        assert "maps" in maps.user_agent()

    def test_russian_aliases_cover_maps(self):
        assert _RU_ALIASES["маршрут"] == "route"
        assert _RU_ALIASES["карта"] == "map"
        assert _RU_ALIASES["геокодинг"] == "geocode"
        assert _RU_ALIASES["пешком"] == "walk"
        assert _RU_ALIASES["велосипед"] == "bike"
        assert _RU_ALIASES["обратный"] == "reverse"


@pytest.fixture(scope="module")
def catalog():
    from tools.registry import discover_builtin_tools

    discover_builtin_tools()
    names = set(registry.get_all_tool_names())
    names.update({"maps", "weather", "dns_lookup", "web_crawl", "notes", "contacts"})
    return build_catalog(registry.get_definitions(names))


class TestToolSearchDiscovery:
    @pytest.mark.parametrize("query,expected", [
        ("маршрут", "maps"),
        ("проложить маршрут", "maps"),
        ("маршрут на машине", "maps"),
        ("маршрут пешком", "maps"),
        ("маршрут на велосипеде", "maps"),
        ("сколько ехать", "maps"),
        ("геокод", "maps"),
        ("геокодировать адрес", "maps"),
        ("обратный геокодинг", "maps"),
        ("карта", "maps"),
        ("maps", "maps"),
        ("route", "maps"),
    ])
    def test_russian_and_english_queries_reach_the_tool(self, catalog, query, expected):
        hits = [entry.name for entry in search_catalog(catalog, query, limit=5)]
        assert hits, f"query {query!r} returned nothing"
        assert hits[0] == expected, hits

    def test_bridge_dispatch_finds_maps(self):
        from tools.tool_search import dispatch_tool_search

        result = json.loads(dispatch_tool_search(
            {"queries": ["маршрут", "геокодинг"], "limit": 3},
            current_tool_defs=registry.get_definitions({"maps", "weather", "dns_lookup"}),
        ))

        assert [group["matches"][0] for group in result["results"]] == ["maps", "maps"]
        assert result["tools"]["maps"]["source_name"] == "prism_maps_tools"


# ── live service ─────────────────────────────────────────────────────────────

@pytest.mark.integration
def test_live_geocode_of_red_square_with_the_default_timeout():
    """A real Nominatim lookup with no explicit timeout (25 s default)."""
    maps.clear_cache()
    started = time.monotonic()
    result = payload(maps.geocode("Красная площадь"))
    elapsed = time.monotonic() - started

    assert result["ok"] is True, result
    assert result["cached"] is False
    assert result["count"] >= 1
    assert result["attempt"] == 1, f"the default timeout needed a retry ({elapsed:.1f} s)"
    assert result["attempts"] == 1
    place = result["results"][0]
    assert "Красная площадь" in place["display_name"]
    assert 55.70 <= place["latitude"] <= 55.80
    assert 37.55 <= place["longitude"] <= 37.70
