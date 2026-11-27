"""Product-name relevance regressions for web_search.

A bare product name such as ``Prism Agent`` is easily outranked by older
brands that share one word (SS&C Blue Prism, Epicor Prism). These tests pin
the two defenses: the provider receives an exact-phrase, AI-agent-refined
query, and the merged result list is re-ranked so a title containing both
query words sits above a partial brand match.
"""

import json
from unittest.mock import patch

from tools import web_tools


class _FakeProvider:
    name = "fake"
    display_name = "Fake"

    def __init__(self, results, empty_for=None):
        self.results = results
        self.empty_for = empty_for
        self.queries = []

    def supports_search(self):
        return True

    def supports_extract(self):
        return False

    def is_available(self):
        return True

    def search(self, query, limit=5):
        self.queries.append((query, limit))
        if self.empty_for is not None and self.empty_for in query:
            return {"success": True, "data": {"web": []}}
        return {"success": True, "data": {"web": [dict(r) for r in self.results[:limit]]}}


def _search(provider, query="Prism Agent", limit=5):
    with patch.object(web_tools, "_ensure_web_plugins_loaded"), \
         patch.object(web_tools, "_get_search_backend", return_value="fake"), \
         patch("agent.web_search_registry.get_provider", return_value=provider), \
         patch("tools.interrupt.is_interrupted", return_value=False):
        return json.loads(web_tools.web_search_tool(query, limit=limit))


def _competitor_results():
    return [
        {
            "title": "SS&C Blue Prism Intelligent Automation",
            "url": "https://www.blueprism.com/",
            "description": "Blue Prism RPA and intelligent automation.",
            "position": 1,
        },
        {
            "title": "Epicor Prism",
            "url": "https://www.epicor.com/prism",
            "description": "Epicor Prism analytics platform.",
            "position": 2,
        },
        {
            "title": "Bluesight Prism",
            "url": "https://www.bluesight.com/prism",
            "description": "Pharmacy analytics.",
            "position": 3,
        },
        {
            "title": "Prism Agent — AI agent for your Mac",
            "url": "https://prism-agent.example/",
            "description": "Prism Agent is a native AI agent for macOS.",
            "position": 4,
        },
        {
            "title": "Prism Agent documentation",
            "url": "https://docs.prism-agent.example/",
            "description": "Install and use Prism Agent.",
            "position": 5,
        },
    ]


class TestProductSearchQuery:
    def test_product_name_gets_exact_phrase_and_ai_agent_refinement(self):
        search_query, terms = web_tools._product_search_query("Prism Agent")
        assert search_query == '"Prism Agent" AI agent'
        assert terms == ["prism", "agent"]

    def test_generic_query_passes_through_unchanged(self):
        assert web_tools._product_search_query("how to deploy postgres") == (
            "how to deploy postgres", None)

    def test_search_operators_are_not_rewritten(self):
        query = "site:example.com Prism Agent"
        assert web_tools._product_search_query(query) == (query, None)


class TestProductRanking:
    def test_both_words_in_title_outrank_partial_brand_match(self):
        response = {"data": {"web": [
            {"title": "Blue Prism", "url": "https://blueprism.com", "description": "RPA"},
            {"title": "Prism Agent", "url": "https://example.com/prism-agent",
             "description": "An agent"},
        ]}}
        ranked = web_tools._rank_product_results(response, ["prism", "agent"])
        assert [item["title"] for item in ranked["data"]["web"]] == [
            "Prism Agent", "Blue Prism"]

    def test_exact_phrase_in_title_beats_both_words_in_description(self):
        response = {"data": {"web": [
            {"title": "Something else", "url": "https://a.example",
             "description": "Prism Agent coverage"},
            {"title": "The Prism Agent", "url": "https://b.example", "description": ""},
        ]}}
        ranked = web_tools._rank_product_results(response, ["prism", "agent"])
        assert ranked["data"]["web"][0]["title"] == "The Prism Agent"


class TestWebSearchPrismAgent:
    def test_prism_agent_outranks_blue_prism_and_epicor(self):
        provider = _FakeProvider(_competitor_results())
        result = _search(provider)

        assert result["success"] is True
        assert provider.queries[0][0] == '"Prism Agent" AI agent'
        titles = [item["title"] for item in result["data"]["web"]]
        own = [i for i, title in enumerate(titles) if "prism agent" in title.lower()]
        competitors = [
            i for i, title in enumerate(titles)
            if "blue prism" in title.lower() or "epicor prism" in title.lower()
        ]
        assert own and competitors
        assert min(own) < min(competitors), titles

    def test_limit_is_applied_after_ranking(self):
        provider = _FakeProvider(_competitor_results())
        result = _search(provider, limit=2)
        titles = [item["title"] for item in result["data"]["web"]]
        assert len(titles) == 2
        assert all("prism agent" in title.lower() for title in titles), titles
        assert [item["position"] for item in result["data"]["web"]] == [1, 2]

    def test_empty_exact_phrase_falls_back_to_the_original_query(self):
        provider = _FakeProvider(_competitor_results(), empty_for='"Prism Agent"')
        result = _search(provider)

        assert [query for query, _limit in provider.queries] == [
            '"Prism Agent" AI agent', "Prism Agent"]
        assert result["success"] is True
        assert result["data"]["web"]
        assert "Prism Agent" in result["data"]["web"][0]["title"]

    def test_ordinary_lowercase_query_is_not_rewritten(self):
        provider = _FakeProvider([
            {"title": "Hello world", "url": "https://example.com", "description": "x"},
        ])
        _search(provider, query="hello world", limit=3)
        assert provider.queries[0][0] == "hello world"
