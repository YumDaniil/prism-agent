"""0.1.6.9 discovery surface: registry, toolsets, schemas and tool_search."""

from __future__ import annotations

import json

import pytest

import tools.prism_dns_tool  # noqa: F401  (catalog neighbour)
import tools.prism_file_search  # noqa: F401  (registers search_files)
import tools.prism_ops_system  # noqa: F401  (system_snapshot, catalog neighbour)
import tools.prism_screen_tool  # noqa: F401  (registers screenshot_capture)
import tools.prism_web_crawl  # noqa: F401  (catalog neighbour)
from tools.registry import registry
from tools.tool_search_catalog import _RU_ALIASES, build_catalog, search_catalog
from toolsets import resolve_toolset

NEW_TOOLS = ["search_files", "screenshot_capture"]
CATALOG_TOOLS = NEW_TOOLS + [
    "system_snapshot",
    "dns_lookup",
    "web_crawl",
    "web_request",
    "read_workspace_file",
    "list_directory",
    "weather",
    "session_search",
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
            ("search_files", "prism_file_read"),
            ("screenshot_capture", "prism_screen"),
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

        found = set(discover_builtin_tools())

        assert {"tools.prism_file_search", "tools.prism_screen_tool"} <= found

    def test_search_rides_with_the_file_read_capability(self):
        assert "search_files" in resolve_toolset("prism_file_read")
        # The generic file toolset still resolves the name from its static list.
        assert "search_files" in resolve_toolset("file")

    def test_screen_capture_is_always_available(self):
        assert set(resolve_toolset("prism_screen")) == {"screenshot_capture"}
        resolved = set(resolve_toolset("prism_system"))
        assert "screenshot_capture" in resolved
        assert "search_files" not in resolved  # stays behind FILE_READ

    def test_screenshot_does_not_inflate_the_media_toolset(self):
        assert "screenshot_capture" not in set(resolve_toolset("prism_media"))


class TestSchemas:
    @pytest.mark.parametrize("name", NEW_TOOLS)
    def test_object_schema_with_closed_properties(self, name):
        function = definitions()[name]
        parameters = function["parameters"]

        assert parameters["type"] == "object"
        assert parameters.get("additionalProperties") is False
        json.dumps(function)

    def test_search_schema_contract(self):
        from tools import prism_file_search as module

        function = definitions()["search_files"]
        properties = function["parameters"]["properties"]

        assert function["parameters"]["required"] == ["pattern"]
        assert properties["target"]["enum"] == ["content", "files"]
        assert properties["output_mode"]["enum"] == ["content", "files_only", "count"]
        assert properties["context"]["maximum"] == module.MAX_CONTEXT_LINES
        assert properties["limit"]["maximum"] == module.MAX_LIMIT
        description = function["description"].lower()
        assert ".git" in description
        assert "binary" in description
        assert "absolute" in description
        assert "read-only" in description

    def test_screenshot_schema_contract(self):
        function = definitions()["screenshot_capture"]
        properties = function["parameters"]["properties"]

        assert function["parameters"]["required"] == []
        assert properties["mode"]["enum"] == ["screen", "window"]
        assert properties["format"]["enum"] == ["png", "jpeg"]
        assert properties["window_id"]["minimum"] == 1
        assert properties["overwrite"]["default"] is False
        description = function["description"].lower()
        assert "confirmation" in description
        assert "screen_permission_denied" in description
        assert "screencapture" in description

    def test_russian_alias_table_names_both_capabilities(self):
        assert _RU_ALIASES["скриншот"] == "screenshot"
        assert _RU_ALIASES["экрана"] == "screen"
        assert _RU_ALIASES["поиск"] == "search"
        assert _RU_ALIASES["содержимого"] == "content"
        assert _RU_ALIASES["имени"] == "name"


class TestToolSearchDiscovery:
    @pytest.mark.parametrize(
        "query,expected",
        [
            ("поиск по содержимому файлов", "search_files"),
            ("найти файл по имени", "search_files"),
            ("grep по файлам", "search_files"),
            ("искать текст в файлах", "search_files"),
            ("регулярное выражение в файлах", "search_files"),
            ("сколько совпадений в файлах", "search_files"),
            ("search file contents", "search_files"),
            ("find files by name", "search_files"),
            ("скриншот экрана", "screenshot_capture"),
            ("снимок экрана", "screenshot_capture"),
            ("скриншот окна", "screenshot_capture"),
            ("сделай скриншот", "screenshot_capture"),
            ("захватить экран", "screenshot_capture"),
            ("снять окно", "screenshot_capture"),
            ("запись экрана", "screenshot_capture"),
            ("screenshot", "screenshot_capture"),
            ("screen capture", "screenshot_capture"),
        ],
    )
    def test_russian_and_english_queries_reach_the_tool(self, catalog, query, expected):
        hits = [entry.name for entry in search_catalog(catalog, query, limit=5)]

        assert hits, f"query {query!r} returned nothing"
        assert hits[0] == expected, hits

    def test_snapshot_system_keeps_pointing_at_system_snapshot(self, catalog):
        hits = [
            entry.name for entry in search_catalog(catalog, "снимок системы", limit=3)
        ]

        assert hits[0] == "system_snapshot"

    def test_bridge_dispatch_finds_both_tools(self):
        from tools.tool_search import dispatch_tool_search

        result = json.loads(
            dispatch_tool_search(
                {"queries": ["поиск по файлам", "скриншот окна"], "limit": 3},
                current_tool_defs=registry.get_definitions(set(CATALOG_TOOLS)),
            )
        )

        assert [group["matches"][0] for group in result["results"]] == [
            "search_files",
            "screenshot_capture",
        ]
        assert result["tools"]["screenshot_capture"]["source_name"] == "prism_screen"
        assert result["tools"]["search_files"]["source_name"] == "prism_file_read"
