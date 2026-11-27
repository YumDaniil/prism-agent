"""0.1.6.12 discovery surface: backup_control and ssh_control in toolsets and tool_search."""

from __future__ import annotations

import json

import pytest

import tools.prism_ops_backup  # noqa: F401  (registers backup_control)
import tools.prism_ops_ssh  # noqa: F401  (registers ssh_control)
from tools.registry import discover_builtin_tools, registry
from tools.tool_search_catalog import _RU_ALIASES, build_catalog, search_catalog
from toolsets import resolve_toolset

NEW_TOOLS = ["backup_control", "ssh_control"]
CATALOG_TOOLS = NEW_TOOLS + [
    "git",
    "system_snapshot",
    "process_control",
    "port_control",
    "service_control",
    "package_control",
    "archive_write",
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
    @pytest.mark.parametrize("name", NEW_TOOLS)
    def test_tool_is_registered_in_the_system_toolset(self, name):
        entry = registry.get_entry(name)

        assert entry is not None, f"{name} is not registered"
        assert entry.toolset == "prism_system"
        assert entry.schema["name"] == name
        assert entry.schema["description"]

    def test_modules_are_auto_discovered(self):
        found = set(discover_builtin_tools())

        assert {"tools.prism_ops_backup", "tools.prism_ops_ssh"} <= found

    def test_both_tools_ride_with_the_always_available_system_bundle(self):
        resolved = set(resolve_toolset("prism_system"))

        assert set(NEW_TOOLS) <= resolved

    def test_neither_tool_leaks_into_an_unrelated_toolset(self):
        assert "backup_control" not in set(resolve_toolset("prism_media"))
        assert "ssh_control" not in set(resolve_toolset("prism_terminal"))


class TestSchemas:
    @pytest.mark.parametrize("name", NEW_TOOLS)
    def test_object_schema_with_closed_properties(self, name):
        function = definitions()[name]
        parameters = function["parameters"]

        assert parameters["type"] == "object"
        assert parameters.get("additionalProperties") is False
        assert parameters["required"] == ["action"]
        json.dumps(function)

    def test_backup_schema_contract(self):
        function = definitions()["backup_control"]
        properties = function["parameters"]["properties"]

        assert properties["action"]["enum"] == ["create", "list", "preview", "restore"]
        assert properties["format"]["enum"] == ["tar.gz", "zip"]
        assert properties["max_size_mb"]["default"] == 1024
        assert properties["confirm"]["default"] is False
        description = function["description"].lower()
        assert "sha-256" in description
        assert "--delete" in description

    def test_ssh_schema_contract(self):
        function = definitions()["ssh_control"]
        properties = function["parameters"]["properties"]

        assert properties["action"]["enum"] == ["list", "run"]
        assert properties["timeout"]["default"] == 30
        assert properties["timeout"]["maximum"] == 600
        assert properties["confirm"]["default"] is False
        description = function["description"].lower()
        assert "batchmode=yes" in description
        assert "stricthostkeychecking=yes" in description


class TestToolSearchDiscovery:
    @pytest.mark.parametrize(
        ("query", "expected"),
        [
            ("резервная копия", "backup_control"),
            ("бэкап", "backup_control"),
            ("восстановить из архива", "backup_control"),
            ("список резервных копий", "backup_control"),
            ("манифест sha256", "backup_control"),
            ("restore backup preview", "backup_control"),
            ("ssh", "ssh_control"),
            ("список ssh хостов", "ssh_control"),
            ("выполнить команду на сервере", "ssh_control"),
            ("подключиться к серверу", "ssh_control"),
            ("ssh run command timeout", "ssh_control"),
        ],
    )
    def test_russian_and_english_queries_find_the_tool(self, catalog, query, expected):
        hits = [entry.name for entry in search_catalog(catalog, query, limit=5)]

        assert hits, f"query {query!r} returned nothing"
        assert hits[0] == expected, hits

    def test_ssh_vocabulary_is_mapped_from_russian(self):
        assert _RU_ALIASES["бэкап"] == "backup"
        assert _RU_ALIASES["восстановить"] == "restore"
        assert _RU_ALIASES["манифест"] == "manifest"
        assert _RU_ALIASES["сервер"] == "server"
        assert _RU_ALIASES["подключиться"] == "ssh"

    def test_bridge_dispatch_finds_the_new_tools(self):
        from tools.tool_search import dispatch_tool_search

        result = json.loads(
            dispatch_tool_search(
                {"queries": ["резервная копия", "ssh команда"], "limit": 3},
                current_tool_defs=registry.get_definitions(set(CATALOG_TOOLS)),
            )
        )

        assert [group["matches"][0] for group in result["results"]] == NEW_TOOLS
