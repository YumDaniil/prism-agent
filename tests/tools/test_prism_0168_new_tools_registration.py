"""0.1.6.8 discovery surface: registry, toolsets, schemas and tool_search."""

from __future__ import annotations

import json

import pytest

import tools.prism_dns_tool  # noqa: F401  (registers dns_lookup)
import tools.prism_image_tools  # noqa: F401  (registers image_edit)
import tools.prism_media_audio  # noqa: F401  (registers audio_edit)
import tools.prism_media_video  # noqa: F401  (registers video_edit)
import tools.prism_web_crawl  # noqa: F401  (registers web_crawl)
import tools.prism_web_tools  # noqa: F401  (registers web_parse and friends)
from tools.registry import registry
from tools.tool_search_catalog import build_catalog, search_catalog
from toolsets import resolve_toolset

NEW_TOOLS = ["image_edit", "dns_lookup", "web_crawl"]
CATALOG_TOOLS = NEW_TOOLS + [
    "video_edit", "audio_edit", "web_parse", "web_request", "web_feed",
    "weather", "convert_units", "session_search",
]


@pytest.fixture(scope="module")
def catalog():
    return build_catalog(registry.get_definitions(set(CATALOG_TOOLS)))


def definitions() -> dict[str, dict]:
    return {
        entry["function"]["name"]: entry["function"]
        for entry in registry.get_definitions(set(NEW_TOOLS))
    }


class TestRegistration:
    @pytest.mark.parametrize(
        "name,toolset",
        [
            ("image_edit", "prism_image_tools"),
            ("dns_lookup", "prism_net_tools"),
            ("web_crawl", "prism_net_tools"),
        ],
    )
    def test_tool_is_registered_in_its_toolset(self, name, toolset):
        entry = registry.get_entry(name)

        assert entry is not None, f"{name} is not registered"
        assert entry.toolset == toolset
        assert entry.schema["name"] == name
        assert entry.schema["description"]

    def test_modules_are_auto_discovered(self):
        from tools.registry import discover_builtin_tools

        found = discover_builtin_tools()

        assert {
            "tools.prism_image_tools",
            "tools.prism_dns_tool",
            "tools.prism_web_crawl",
        } <= set(found)

    def test_toolsets_resolve_to_the_declared_tools(self):
        assert set(resolve_toolset("prism_image_tools")) == {
            "image_edit", "image_remove_background", "image_upscale",
        }
        assert set(resolve_toolset("prism_net_tools")) == {"dns_lookup", "web_crawl"}

    def test_network_tools_ride_with_the_always_available_system_bundle(self):
        resolved = set(resolve_toolset("prism_system"))

        assert {"dns_lookup", "web_crawl"}.issubset(resolved)

    def test_image_editing_rides_with_the_media_capability(self):
        resolved = set(resolve_toolset("prism_media"))

        assert "image_edit" in resolved
        assert "image_remove_background" in resolved
        assert {"video_edit", "audio_edit"}.issubset(resolved)

    def test_image_editing_does_not_widen_the_ffmpeg_media_toolset(self):
        resolved = set(resolve_toolset("media"))

        assert "image_edit" not in resolved
        assert "image_remove_background" not in resolved

    def test_web_crawl_and_paginate_share_the_web_toolset(self):
        assert set(resolve_toolset("prism_web_tools")) == {
            "web_request", "web_download", "web_parse", "web_check_status", "web_feed",
            "web_paginate",
        }


class TestSchemas:
    @pytest.mark.parametrize("name", NEW_TOOLS)
    def test_object_schema_with_closed_properties(self, name):
        function = definitions()[name]
        parameters = function["parameters"]

        assert parameters["type"] == "object"
        assert parameters.get("additionalProperties") is False
        assert parameters["required"], name
        json.dumps(function)

    def test_image_actions_and_formats(self):
        properties = definitions()["image_edit"]["parameters"]["properties"]

        assert set(properties["action"]["enum"]) == {
            "info", "probe", "resize", "upscale", "crop", "rotate", "convert", "strip_metadata",
        }
        assert properties["format"]["enum"] == ["jpeg", "png", "heic", "tiff"]
        assert properties["overwrite"]["default"] is False
        assert definitions()["image_edit"]["parameters"]["required"] == ["action"]

    def test_image_description_documents_confirmation(self):
        description = definitions()["image_edit"]["description"].lower()

        assert "confirmation" in description
        assert "overwrite=true" in description

    def test_dns_schema_contract(self):
        properties = definitions()["dns_lookup"]["parameters"]["properties"]

        assert definitions()["dns_lookup"]["parameters"]["required"] == ["host"]
        assert properties["types"]["items"]["enum"] == ["A", "AAAA"]
        assert properties["timeout"]["maximum"] == 30
        assert "socket" in definitions()["dns_lookup"]["description"].lower()

    def test_crawl_schema_contract(self):
        properties = definitions()["web_crawl"]["parameters"]["properties"]

        assert definitions()["web_crawl"]["parameters"]["required"] == ["url"]
        assert properties["max_pages"]["maximum"] == 50
        assert properties["max_depth"]["maximum"] == 5
        assert properties["timeout"]["maximum"] == 180
        assert "ssrf" in definitions()["web_crawl"]["description"].lower()


class TestToolSearchDiscovery:
    @pytest.mark.parametrize(
        "query,expected",
        [
            ("изменить размер картинки", "image_edit"),
            ("ресайз фото", "image_edit"),
            ("обрезать изображение", "image_edit"),
            ("обрезка фото", "image_edit"),
            ("повернуть фото", "image_edit"),
            ("конвертировать png в jpeg", "image_edit"),
            ("удалить метаданные", "image_edit"),
            ("метаданные exif", "image_edit"),
            ("dns lookup", "dns_lookup"),
            ("днс", "dns_lookup"),
            ("ip адрес домена", "dns_lookup"),
            ("разрешить имя хоста", "dns_lookup"),
            ("резолв домена", "dns_lookup"),
            ("обойти сайт", "web_crawl"),
            ("обход сайта", "web_crawl"),
            ("краулер", "web_crawl"),
            ("просканировать страницы сайта", "web_crawl"),
            ("resize image", "image_edit"),
            ("strip exif", "image_edit"),
            ("crawl website", "web_crawl"),
            ("dns lookup hostname", "dns_lookup"),
        ],
    )
    def test_russian_and_english_queries_reach_the_tool(self, catalog, query, expected):
        hits = [entry.name for entry in search_catalog(catalog, query, limit=5)]

        assert hits, f"query {query!r} returned nothing"
        assert hits[0] == expected, hits

    def test_bridge_dispatch_finds_the_new_tools(self):
        from tools.tool_search import dispatch_tool_search

        result = json.loads(
            dispatch_tool_search(
                {"queries": ["размер фото", "dns", "обход сайта"], "limit": 3},
                current_tool_defs=registry.get_definitions(set(CATALOG_TOOLS)),
            )
        )

        assert [group["matches"][0] for group in result["results"]] == [
            "image_edit", "dns_lookup", "web_crawl",
        ]
        assert result["tools"]["web_crawl"]["source_name"] == "prism_net_tools"
