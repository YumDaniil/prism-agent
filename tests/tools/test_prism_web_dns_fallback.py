"""Server fallback on a LOCAL DNS failure for every Prism GET tool.

The local transport is refused by the SSRF-safe pre-flight with ``dns_error``
(exactly what a filtering resolver produces); the server-side ``web_extract``
seam returns the page.  Each tool must report ``source="server_fetch"`` and
the content it got, not the local error.
"""

from __future__ import annotations

import json

import httpx
import pytest

from tools import prism_web_common as common
from tools import prism_web_crawl as crawl
from tools import prism_web_tools as web
from tools.prism_web_common import Fetched

HTML_BODY = (
    "<html><head><title>Remote Page</title></head><body>"
    "<h1>Remote heading</h1><p>Server-side content.</p>"
    "<a href='/next'>Next</a></body></html>"
)


def use_dns_refusal(monkeypatch, calls: list[str] | None = None) -> None:
    """Local resolver refuses every host, as a filtered DNS does."""

    def refuse(url: str) -> None:
        if calls is not None:
            calls.append(url)
        raise common.WebToolError(
            "dns_error", host=common.url_host(url), reason="локальный DNS не разрешает домен"
        )

    monkeypatch.setattr(common, "ensure_safe_url", refuse)


def use_server(
    monkeypatch,
    body: str = HTML_BODY,
    *,
    content_type: str = "text/html; charset=utf-8",
    calls: list | None = None,
):
    """Server transport (the web_extract seam) succeeds for every URL."""

    def fake_server(url: str, **kwargs):
        if calls is not None:
            calls.append((url, kwargs))
        return Fetched(
            status=200,
            headers={"content-type": content_type, "x-prism-transport": common.SERVER_FETCH},
            body=body.encode("utf-8"),
            final_url=url,
            transport=common.SERVER_FETCH,
        )

    monkeypatch.setattr(common, "server_fetch", fake_server)


@pytest.fixture
def approve(monkeypatch):
    import tools.prism_action_approval as gate

    monkeypatch.setattr(gate, "request_prism_action_approval", lambda *a, **k: None)


def test_web_parse_falls_back_on_dns_error(monkeypatch):
    local_calls, server_calls = [], []
    use_dns_refusal(monkeypatch, local_calls)
    use_server(monkeypatch, calls=server_calls)

    result = json.loads(web.web_parse_tool(url="https://example.com/page"))

    assert result["source"] == "server_fetch"
    assert result["source_url"] == "https://example.com/page"
    assert result["title"] == "Remote Page"
    assert "Server-side content." in result["text"]
    assert len(local_calls) == 1 and len(server_calls) == 1


def test_web_crawl_falls_back_on_dns_error(monkeypatch):
    server_calls = []
    use_dns_refusal(monkeypatch)
    use_server(monkeypatch, calls=server_calls)

    result = json.loads(crawl.web_crawl_tool("https://example.com/", max_depth=0, delay=0))

    assert result["ok"] is True
    assert result["source"] == "server_fetch"
    assert result["pages"][0]["source"] == "server_fetch"
    assert result["pages"][0]["title"] == "Remote Page"
    assert server_calls


def test_web_request_get_falls_back_on_dns_error(monkeypatch):
    server_calls = []
    use_dns_refusal(monkeypatch)
    use_server(monkeypatch, "remote body", content_type="text/plain", calls=server_calls)

    result = json.loads(web.web_request_tool("https://example.com/data"))

    assert result["ok"] is True
    assert result["status"] == 200
    assert result["source"] == "server_fetch"
    assert result["source_url"] == "https://example.com/data"
    assert result["body"] == "remote body"
    assert len(server_calls) == 1


def test_web_check_status_falls_back_on_dns_error(monkeypatch):
    server_calls = []
    use_dns_refusal(monkeypatch)
    use_server(monkeypatch, calls=server_calls)

    result = json.loads(web.web_check_status_tool("https://example.com/"))

    assert result["ok"] is True
    assert result["reachable"] is True
    assert result["status"] == 200
    assert result["source"] == "server_fetch"
    assert result["source_url"] == "https://example.com/"
    assert len(server_calls) == 1


def test_web_download_falls_back_on_dns_error(monkeypatch, approve, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    use_dns_refusal(monkeypatch)
    use_server(monkeypatch, "downloaded text", content_type="text/plain")

    target = tmp_path / "page.txt"
    result = json.loads(
        web.web_download_tool("https://example.com/page.txt", path=str(target))
    )

    assert result["ok"] is True
    assert result["source"] == "server_fetch"
    assert result["source_url"] == "https://example.com/page.txt"
    assert target.read_text() == "downloaded text"


def test_web_download_refuses_a_decoded_binary_server_body(monkeypatch, approve, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    use_dns_refusal(monkeypatch)
    use_server(monkeypatch, "%PDF-1.4 not really a pdf", content_type="text/plain")

    target = tmp_path / "document.pdf"
    result = json.loads(
        web.web_download_tool("https://example.com/document.pdf", path=str(target))
    )

    assert result["code"] == "dns_error"
    assert not target.exists()


def test_web_request_post_stays_local_and_reports_source(monkeypatch):
    server_calls = []
    monkeypatch.setattr(common, "server_fetch", lambda *a, **k: server_calls.append(a))
    monkeypatch.setattr(common, "ensure_safe_url", lambda url: None)

    def factory(**kwargs):
        kwargs.pop("follow_redirects", None)
        return httpx.Client(
            transport=httpx.MockTransport(lambda request: httpx.Response(200, text="ok")),
            follow_redirects=False,
        )

    monkeypatch.setattr(common, "build_client", factory)
    monkeypatch.setattr(web, "_approve", lambda *a, **k: None)

    result = json.loads(web.web_request_tool("https://example.com/api", method="POST", data={"a": 1}))

    assert result["ok"] is True
    assert result["source"] == "local"
    assert server_calls == [], "POST must never be replayed as a server-side GET"


def test_fetch_with_fallback_gives_the_server_path_a_real_budget(monkeypatch):
    captured = {}

    def refuse(*args, **kwargs):
        raise common.WebToolError("dns_error", host="example.com", reason="blocked")

    def fake_server(url, **kwargs):
        captured.update(kwargs)
        return Fetched(200, {"content-type": "text/html"}, b"<html>ok</html>", url,
                       transport=common.SERVER_FETCH)

    monkeypatch.setattr(common, "fetch", refuse)
    monkeypatch.setattr(common, "server_fetch", fake_server)

    fetched = common.fetch_with_fallback("https://example.com/", timeout=5)

    assert fetched.from_server is True
    assert captured["timeout"] >= common.SERVER_FALLBACK_MIN_TIMEOUT
