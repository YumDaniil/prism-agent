"""Registration, toolset wiring, schemas and tool_search discovery for 0.1.6.1 keyless tools."""

from __future__ import annotations

import json

import pytest

import tools.prism_daily_tools  # noqa: F401  (registers the everyday tools)
import tools.prism_web_tools  # noqa: F401  (registers the web tools)
from tools.registry import registry
from tools.tool_search_catalog import build_catalog, search_catalog
from toolsets import resolve_toolset

WEB_TOOLS = ["web_request", "web_download", "web_parse", "web_check_status", "web_feed"]
DAILY_TOOLS = ["clipboard", "notify", "weather", "timer", "convert_units", "generate_password"]
ALL_TOOLS = WEB_TOOLS + DAILY_TOOLS


@pytest.fixture(scope="module")
def catalog():
    return build_catalog(registry.get_definitions(set(ALL_TOOLS)))


def definitions() -> dict[str, dict]:
    return {entry["function"]["name"]: entry["function"] for entry in registry.get_definitions(set(ALL_TOOLS))}


def properties(name: str) -> dict:
    return definitions()[name]["parameters"]["properties"]


class TestRegistration:
    @pytest.mark.parametrize("name", ALL_TOOLS)
    def test_tool_is_registered_with_own_toolset(self, name):
        entry = registry.get_entry(name)
        assert entry is not None, f"{name} is not registered"
        expected = "prism_web_tools" if name in WEB_TOOLS else "prism_daily_tools"
        assert entry.toolset == expected
        assert entry.schema["name"] == name
        assert entry.schema["description"]

    def test_toolsets_resolve_to_the_declared_tools(self):
        assert set(resolve_toolset("prism_web_tools")) == set(WEB_TOOLS) | {"web_paginate"}
        assert set(resolve_toolset("prism_daily_tools")) == set(DAILY_TOOLS)

    def test_prism_system_bundle_includes_both_toolsets(self):
        resolved = set(resolve_toolset("prism_system"))
        assert set(ALL_TOOLS).issubset(resolved)

    def test_every_tool_has_an_object_schema(self):
        for name, function in definitions().items():
            parameters = function["parameters"]
            assert parameters["type"] == "object", name
            assert parameters.get("additionalProperties") is False, name

    @pytest.mark.parametrize("name", ["web_request", "web_download", "clipboard", "notify"])
    def test_dangerous_tools_document_confirmation(self, name):
        assert "confirmation" in definitions()[name]["description"].lower()

    def test_web_request_schema_contract(self):
        props = properties("web_request")
        assert props["method"]["enum"] == ["GET", "POST"]
        assert props["timeout"]["maximum"] == 120
        assert props["max_bytes"]["maximum"] == 10 * 1024 * 1024
        assert definitions()["web_request"]["parameters"]["required"] == ["url"]

    def test_web_download_schema_contract(self):
        props = properties("web_download")
        assert props["overwrite"]["default"] is False
        assert props["max_bytes"]["maximum"] == 200 * 1024 * 1024

    def test_web_parse_accepts_url_or_inline_content(self):
        props = properties("web_parse")
        assert {"url", "content", "mode", "path"} <= set(props)
        assert definitions()["web_parse"]["parameters"]["required"] == []
        assert props["mode"]["enum"] == ["auto", "html", "json"]

    def test_daily_schema_ranges(self):
        assert properties("weather")["days"]["minimum"] == 1
        assert properties("weather")["days"]["maximum"] == 7
        assert properties("generate_password")["length"]["minimum"] == 4
        assert properties("generate_password")["length"]["maximum"] == 128
        assert properties("clipboard")["action"]["enum"] == ["read", "write"]
        assert properties("timer")["action"]["enum"] == ["create", "list", "cancel", "purge"]
        assert properties("timer")["include_cancelled"]["default"] is False


class TestToolSearchDiscovery:
    @pytest.mark.parametrize("query,expected", [
        ("погода", "weather"),
        ("прогноз погоды", "weather"),
        ("пароль", "generate_password"),
        ("сгенерировать пароль", "generate_password"),
        ("буфер обмена", "clipboard"),
        ("таймер", "timer"),
        ("уведомление", "notify"),
        ("лента новостей", "web_feed"),
        ("rss лента", "web_feed"),
        ("скачать файл", "web_download"),
        ("распарсить html", "web_parse"),
        ("проверить доступность сайта", "web_check_status"),
        ("запрос к api", "web_request"),
        ("перевести единицы", "convert_units"),
        ("weather forecast", "weather"),
        ("generate password", "generate_password"),
        ("download file", "web_download"),
        ("rss feed", "web_feed"),
    ])
    def test_russian_and_english_queries_reach_the_tool(self, catalog, query, expected):
        results = search_catalog(catalog, query, limit=5)
        assert results, f"query {query!r} returned nothing"
        assert results[0].name == expected, [entry.name for entry in results]

    def test_feed_query_does_not_return_unrelated_tools(self, catalog):
        names = [entry.name for entry in search_catalog(catalog, "лента новостей", limit=5)]
        assert names == ["web_feed"]

    def test_bridge_dispatch_finds_keyless_tools(self):
        from tools.tool_search import dispatch_tool_search

        result = json.loads(dispatch_tool_search(
            {"queries": ["погода", "пароль", "лента новостей"], "limit": 3},
            current_tool_defs=registry.get_definitions(set(ALL_TOOLS)),
        ))
        assert result["total_available"] == len(ALL_TOOLS)
        assert [group["matches"][0] for group in result["results"]] == [
            "weather", "generate_password", "web_feed",
        ]
        assert result["tools"]["weather"]["source_name"] == "prism_daily_tools"
