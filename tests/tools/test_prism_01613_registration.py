"""0.1.6.13 discovery surface: mail and web_monitor in toolsets and tool_search."""

from __future__ import annotations

import json

import pytest

import tools.prism_mail_tool  # noqa: F401  (registers mail)
import tools.prism_web_monitor  # noqa: F401  (registers web_monitor)
from tools.registry import discover_builtin_tools, registry
from tools.tool_search_catalog import _RU_ALIASES, build_catalog, search_catalog
from toolsets import resolve_toolset

NEW_TOOLS = ["mail", "web_monitor"]
CATALOG_TOOLS = NEW_TOOLS + [
    "contacts",
    "calendar",
    "notes",
    "web_crawl",
    "web_request",
    "system_snapshot",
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
        ("name", "toolset"),
        [("mail", "prism_mail"), ("web_monitor", "prism_web_monitor")],
    )
    def test_tool_is_registered_in_its_toolset(self, name, toolset):
        entry = registry.get_entry(name)

        assert entry is not None, f"{name} is not registered"
        assert entry.toolset == toolset
        assert entry.schema["name"] == name
        assert entry.schema["description"]

    def test_modules_are_auto_discovered(self):
        found = set(discover_builtin_tools())

        assert {"tools.prism_mail_tool", "tools.prism_web_monitor"} <= found

    def test_both_tools_ride_with_the_always_available_system_bundle(self):
        resolved = set(resolve_toolset("prism_system"))

        assert set(NEW_TOOLS) <= resolved

    def test_dedicated_toolsets_resolve_exactly(self):
        assert set(resolve_toolset("prism_mail")) == {"mail"}
        assert set(resolve_toolset("prism_web_monitor")) == {"web_monitor"}

    def test_neither_tool_leaks_into_an_unrelated_toolset(self):
        assert "mail" not in set(resolve_toolset("prism_media"))
        assert "web_monitor" not in set(resolve_toolset("prism_terminal"))


class TestSchemas:
    @pytest.mark.parametrize("name", NEW_TOOLS)
    def test_object_schema_with_closed_properties(self, name):
        function = definitions()[name]
        parameters = function["parameters"]

        assert parameters["type"] == "object"
        assert parameters.get("additionalProperties") is False
        assert parameters["required"] == ["action"]
        json.dumps(function)

    def test_mail_schema_contract(self):
        function = definitions()["mail"]
        properties = function["parameters"]["properties"]

        assert properties["action"]["enum"] == ["list", "search", "read", "send"]
        assert properties["limit"]["maximum"] == 50
        assert properties["timeout"]["maximum"] == 60
        assert properties["confirm"]["default"] is False
        description = function["description"].lower()
        assert "password" in description
        assert "never accepted" in description
        assert "confirm=true" in description
        assert "tls_required" in description
        assert "body.peek" in description

    def test_web_monitor_schema_contract(self):
        function = definitions()["web_monitor"]
        properties = function["parameters"]["properties"]

        assert properties["action"]["enum"] == ["check", "list", "forget"]
        assert properties["timeout"]["maximum"] == 60
        description = function["description"].lower()
        assert "no background daemon" in description
        assert "added" in description and "removed" in description
        assert "changed" in description
        assert "sha-256" in description
        assert "evicted" in description
        assert "2 mb" in description


class TestRussianAliases:
    def test_mail_vocabulary_is_mapped(self):
        assert _RU_ALIASES["письмо"] == "mail"
        assert _RU_ALIASES["письма"] == "mail"
        assert _RU_ALIASES["отправить"] == "send"
        assert _RU_ALIASES["входящие"] == "inbox"
        assert _RU_ALIASES["непрочитанные"] == "unread"
        assert _RU_ALIASES["вложение"] == "attachment"
        assert _RU_ALIASES["отправитель"] == "sender"

    def test_monitor_vocabulary_is_mapped(self):
        assert _RU_ALIASES["мониторинг"] == "monitor"
        assert _RU_ALIASES["отслеживать"] == "monitor"
        assert _RU_ALIASES["изменилось"] == "changed"
        assert _RU_ALIASES["добавилось"] == "added"
        assert _RU_ALIASES["удалено"] == "removed"


class TestToolSearchDiscovery:
    @pytest.mark.parametrize(
        ("query", "expected"),
        [
            ("письма в почте", "mail"),
            ("непрочитанные письма", "mail"),
            ("отправить письмо", "mail"),
            ("прочитать письмо", "mail"),
            ("поиск писем от отправителя", "mail"),
            ("входящие письма", "mail"),
            ("вложения в письме", "mail"),
            ("mail imap inbox", "mail"),
            ("мониторинг сайта", "web_monitor"),
            ("мониторинг страницы", "web_monitor"),
            ("отследить изменения на странице", "web_monitor"),
            ("проверить изменения страницы", "web_monitor"),
            ("что изменилось на сайте", "web_monitor"),
            ("добавилось на странице", "web_monitor"),
            ("удалено со страницы", "web_monitor"),
            ("web page monitor changes", "web_monitor"),
            ("watch website changes", "web_monitor"),
        ],
    )
    def test_russian_and_english_queries_reach_the_tool(self, catalog, query, expected):
        hits = [entry.name for entry in search_catalog(catalog, query, limit=5)]

        assert hits, f"query {query!r} returned nothing"
        assert hits[0] == expected, hits

    def test_snapshot_page_query_still_reaches_the_monitor(self, catalog):
        hits = [entry.name for entry in search_catalog(catalog, "снимок страницы", limit=3)]

        assert "web_monitor" in hits

    def test_bridge_dispatch_finds_the_new_tools(self):
        from tools.tool_search import dispatch_tool_search

        result = json.loads(
            dispatch_tool_search(
                {"queries": ["письмо", "мониторинг страницы"], "limit": 3},
                current_tool_defs=registry.get_definitions(set(CATALOG_TOOLS)),
            )
        )

        assert [group["matches"][0] for group in result["results"]] == NEW_TOOLS
        assert result["tools"]["mail"]["source_name"] == "prism_mail"
        assert result["tools"]["web_monitor"]["source_name"] == "prism_web_monitor"
