"""web_paginate: a three-page HTML fixture, limits, SSRF and discovery.

The fixture under ``tests/fixtures/prism_pagination`` is real HTML served
through ``httpx.MockTransport``; the walker must find the next page by
``rel="next"`` (page 1), by the anchor text «Следующая» (page 2), and stop on
page 3 because no later page number exists.
"""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from tools import prism_web_common as common
from tools import prism_web_paginate as paginate
from tools.prism_web_common import Fetched
from tools.registry import registry
from tools.tool_search_catalog import build_catalog, search_catalog
from toolsets import resolve_toolset

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures" / "prism_pagination"
BASE = "https://books.example.com/catalog"


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


PAGES = {"1": fixture("page1.html"), "2": fixture("page2.html"), "3": fixture("page3.html")}


@pytest.fixture
def allow_urls(monkeypatch):
    """MockTransport hosts are public by intent; SSRF is tested separately."""
    monkeypatch.setattr(common, "ensure_safe_url", lambda url: None)


@pytest.fixture
def three_pages(monkeypatch, allow_urls):
    """Serve the three fixture pages from the LOCAL transport; record requests."""
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        page = request.url.params.get("page", "1")
        body = PAGES.get(page)
        if body is None:
            return httpx.Response(404, text="not found")
        return httpx.Response(
            200, text=body, headers={"content-type": "text/html; charset=utf-8"}
        )

    def factory(**kwargs):
        kwargs.pop("follow_redirects", None)
        return httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False)

    monkeypatch.setattr(common, "build_client", factory)
    return requests


def test_walks_three_pages_in_order(three_pages):
    result = json.loads(paginate.web_paginate_tool(BASE + "?page=1"))

    assert result["ok"] is True
    assert result["count"] == 3
    assert result["stopped_reason"] == "no_next_link"
    assert result["source"] == "local"
    assert [page["url"] for page in result["pages"]] == [
        BASE + "?page=1", BASE + "?page=2", BASE + "?page=3",
    ]
    assert [page["title"] for page in result["pages"]] == [
        "Каталог книг — страница 1",
        "Каталог книг — страница 2",
        "Каталог книг — страница 3",
    ]
    assert "Мастер и Маргарита" in result["pages"][0]["text_snippet"]
    assert "Трудно быть богом" in result["pages"][1]["text_snippet"]
    assert "Град обречённый" in result["pages"][2]["text_snippet"]
    assert [page["index"] for page in result["pages"]] == [1, 2, 3]
    assert all(page["source"] == "local" for page in result["pages"])
    assert all("local_error" not in page for page in result["pages"])
    # GET only, one request per page, no re-fetch of a visited URL.
    assert [request.method for request in three_pages] == ["GET", "GET", "GET"]
    assert len(three_pages) == 3


def test_max_pages_stops_the_walk(three_pages):
    result = json.loads(paginate.web_paginate_tool(BASE + "?page=1", max_pages=2))

    assert result["count"] == 2
    assert result["stopped_reason"] == "max_pages"
    assert [page["url"] for page in result["pages"]] == [BASE + "?page=1", BASE + "?page=2"]
    assert len(three_pages) == 2


def test_numbered_page_link_is_followed(monkeypatch, allow_urls):
    """No rel=next and no next-word text: the numbered link is the only signal."""
    body = {
        BASE + "?page=1": (
            '<html><head><title>Список</title></head><body>'
            '<p>Первая страница списка</p>'
            '<nav><a href="?page=3">3</a><a href="?page=2">2</a></nav>'
            "</body></html>"
        ),
        BASE + "?page=2": (
            '<html><head><title>Список — 2</title></head><body>'
            "<p>Вторая страница списка</p></body></html>"
        ),
    }

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, text=body[str(request.url)], headers={"content-type": "text/html; charset=utf-8"}
        )

    def factory(**kwargs):
        kwargs.pop("follow_redirects", None)
        return httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False)

    monkeypatch.setattr(common, "build_client", factory)

    result = json.loads(paginate.web_paginate_tool(BASE + "?page=1"))

    assert result["stopped_reason"] == "no_next_link"
    assert [page["url"] for page in result["pages"]] == [BASE + "?page=1", BASE + "?page=2"]


def test_time_limit_stops_the_walk(three_pages):
    ticks = {"n": 0}

    def clock() -> float:
        ticks["n"] += 1
        return 0.0 if ticks["n"] <= 2 else 1000.0

    result = json.loads(paginate.web_paginate_tool(BASE + "?page=1", timeout=30, _clock=clock))

    assert result["count"] == 1
    assert result["stopped_reason"] == "time_limit"


@pytest.mark.parametrize(
    "html,current,expected",
    [
        ('<head><link rel="next" href="/p2"></head><body></body>', 1, "/p2"),
        ('<a href="/p2">next</a>', 1, "/p2"),
        ('<a href="/p2">Next →</a>', 1, "/p2"),
        ('<a href="/p2">Следующая страница</a>', 1, "/p2"),
        ('<a href="/p2">далее</a>', 1, "/p2"),
        ('<a href="/p3">3</a><a href="/p2">2</a>', 1, "/p2"),
        ('<a href="/p2">1</a><a href="/p4">4</a>', 3, "/p4"),
        ('<a href="/p2">1</a>', 3, None),
        ('<a href="https://other.example/x">next</a>', 1, None),
        ('<a href="javascript:void(0)">next</a>', 1, None),
    ],
)
def test_find_next_link_signals(html, current, expected):
    found = paginate.find_next_link(html, "https://example.com/list", current)

    assert found == (f"https://example.com{expected}" if expected else None)


def test_rel_next_wins_over_an_earlier_text_link():
    html = '<a href="/wrong">next</a><a rel="next" href="/right">x</a>'

    assert paginate.find_next_link(html, "https://example.com/list") == \
        "https://example.com/right"


def test_private_address_is_refused_without_any_request(monkeypatch):
    calls: list[httpx.Request] = []

    def factory(**kwargs):
        kwargs.pop("follow_redirects", None)
        return httpx.Client(
            transport=httpx.MockTransport(lambda request: calls.append(request)),
            follow_redirects=False,
        )

    monkeypatch.setattr(common, "build_client", factory)

    result = json.loads(paginate.web_paginate_tool("http://127.0.0.1:8080/list"))

    assert result["code"] == "url_private"
    assert "error" in result
    assert calls == []


def test_server_fallback_reports_local_error_on_every_page(monkeypatch, allow_urls):
    """A local TLS failure must leave a trace, not turn into a silent success."""
    def refuse(request):
        raise httpx.ConnectError("SSL: CERTIFICATE_VERIFY_FAILED", request=request)

    def factory(**kwargs):
        kwargs.pop("follow_redirects", None)
        return httpx.Client(transport=httpx.MockTransport(refuse), follow_redirects=False)

    def fake_server(url, **kwargs):
        page = httpx.URL(url).params.get("page", "1")
        return Fetched(
            status=200,
            headers={"content-type": "text/html; charset=utf-8"},
            body=PAGES[page].encode("utf-8"),
            final_url=url,
            transport=common.SERVER_FETCH,
        )

    monkeypatch.setattr(common, "build_client", factory)
    monkeypatch.setattr(common, "server_fetch", fake_server)

    result = json.loads(paginate.web_paginate_tool(BASE + "?page=1"))

    assert result["count"] == 3
    assert result["source"] == "server_fetch"
    assert result["server_fetch_pages"] == 3
    assert result["local_error"]["code"] == "network_error"
    assert "CERTIFICATE_VERIFY_FAILED" in result["local_error"]["message"]
    for page in result["pages"]:
        assert page["source"] == "server_fetch"
        assert page["local_error"]["code"] == "network_error"
        assert page["source_url"].startswith(BASE)


# ── registration and discovery ──────────────────────────────────────────────


def test_registered_in_the_web_toolset():
    entry = registry.get_entry("web_paginate")

    assert entry is not None
    assert entry.toolset == "prism_web_tools"
    assert entry.schema["name"] == "web_paginate"
    assert "web_paginate" in set(resolve_toolset("prism_web_tools"))


def test_schema_is_closed_and_get_only():
    function = registry.get_entry("web_paginate").schema
    properties = function["parameters"]["properties"]

    assert function["parameters"]["type"] == "object"
    assert function["parameters"]["additionalProperties"] is False
    assert function["parameters"]["required"] == ["url"]
    assert "method" not in properties, "web_paginate is GET-only by construction"
    assert properties["max_pages"]["maximum"] == paginate.MAX_PAGES
    assert properties["timeout"]["maximum"] == paginate.MAX_TIMEOUT
    assert properties["snippet_chars"]["default"] == paginate.DEFAULT_SNIPPET_CHARS
    assert "ssrf" in function["description"].lower()
    json.dumps(function)


CATALOG_TOOLS = ["web_paginate", "web_crawl", "web_parse", "web_request", "web_feed"]


@pytest.fixture(scope="module")
def catalog():
    return build_catalog(registry.get_definitions(set(CATALOG_TOOLS)))


@pytest.mark.parametrize(
    "query",
    [
        "пагинация",
        "постраничный обход",
        "следующая страница",
        "пролистать страницы",
        "номер страницы",
        "листать каталог",
        "next page",
        "pagination",
    ],
)
def test_russian_and_english_queries_reach_web_paginate(catalog, query):
    hits = [entry.name for entry in search_catalog(catalog, query, limit=5)]

    assert hits, f"query {query!r} returned nothing"
    assert hits[0] == "web_paginate", hits
