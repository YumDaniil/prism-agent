"""web_feed gets the same server fallback as web_request/web_parse.

A local TLS/DNS/timeout failure *or* a 2xx answer whose body is empty is a
transport problem, not a malformed feed: web_feed retries once through
``server_fetch`` and reports ``source`` plus ``local_error``.  ``feed_parse_failed``
is reserved for a body that was really received and cannot be parsed; it quotes
the first 200 characters and the content type.
"""

from __future__ import annotations

import json

import httpx
import pytest

from tools import prism_web_common as common
from tools import prism_web_tools as web
from tools.prism_web_common import Fetched

RSS_BODY = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel>
<title>Hacker News: Front Page</title>
<link>https://news.ycombinator.com/</link>
<item><title>First story</title><link>https://example.com/1</link>
<description>First summary</description></item>
</channel></rss>"""

GARBAGE = "<html><head><title>Blocked</title></head><body><p>Access denied"


@pytest.fixture(autouse=True)
def _allow_test_urls(monkeypatch):
    """MockTransport URLs are public by intent; SSRF is covered elsewhere."""
    monkeypatch.setattr(common, "ensure_safe_url", lambda url: None)


def use_local(monkeypatch, handler) -> None:
    def factory(**kwargs):
        kwargs.pop("follow_redirects", None)
        return httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False)

    monkeypatch.setattr(common, "build_client", factory)


def use_failing_local(monkeypatch, calls=None, message="SSL: CERTIFICATE_VERIFY_FAILED") -> None:
    def handler(request):
        if calls is not None:
            calls.append(str(request.url))
        raise httpx.ConnectError(message, request=request)

    use_local(monkeypatch, handler)


def use_local_body(monkeypatch, body: bytes, content_type: str = "application/rss+xml") -> None:
    use_local(
        monkeypatch,
        lambda request: httpx.Response(200, headers={"content-type": content_type}, content=body),
    )


def use_server(monkeypatch, content: str, *, content_type: str = "application/rss+xml", calls=None) -> None:
    def fake(url, **kwargs):
        if calls is not None:
            calls.append((url, kwargs))
        return Fetched(
            status=200,
            headers={"content-type": content_type},
            body=content.encode("utf-8"),
            final_url=url,
            transport=common.SERVER_FETCH,
        )

    monkeypatch.setattr(common, "server_fetch", fake)


def test_local_tls_failure_falls_back_and_parses_server_feed(monkeypatch):
    local_calls, server_calls = [], []
    use_failing_local(monkeypatch, local_calls)
    use_server(monkeypatch, RSS_BODY, calls=server_calls)

    result = json.loads(web.web_feed_tool("https://hnrss.org/frontpage"))

    assert result["source"] == "server_fetch"
    assert result["feed"]["title"] == "Hacker News: Front Page"
    assert result["count"] == 1
    assert result["entries"][0]["link"] == "https://example.com/1"
    assert result["local_error"]["code"] == "network_error"
    assert "CERTIFICATE_VERIFY_FAILED" in result["local_error"]["message"]
    assert result["degradation"]["reason"] == "tls_error"
    assert len(local_calls) == 1 and len(server_calls) == 1
    # The XML source is requested from the server path, not a markdown rendering.
    assert server_calls[0][1]["format"] == "html"


@pytest.mark.parametrize(
    ("exc", "reason"),
    [
        (httpx.ConnectError("SSL: CERTIFICATE_VERIFY_FAILED"), "tls_error"),
        (httpx.ConnectError("Name or service not known"), "dns_error"),
        (httpx.ReadTimeout("timed out"), "timeout"),
    ],
    ids=["tls", "dns", "timeout"],
)
def test_every_local_transport_failure_falls_back(monkeypatch, exc, reason):
    local_calls, server_calls = [], []

    def handler(request):
        local_calls.append(str(request.url))
        raise exc

    use_local(monkeypatch, handler)
    use_server(monkeypatch, RSS_BODY, calls=server_calls)

    result = json.loads(web.web_feed_tool("https://example.com/feed.xml"))

    assert result["source"] == "server_fetch"
    assert result["degradation"]["reason"] == reason
    assert result["feed"]["title"] == "Hacker News: Front Page"
    assert len(local_calls) == 1 and len(server_calls) == 1


def test_empty_local_body_falls_back_to_the_server(monkeypatch):
    server_calls = []
    use_local_body(monkeypatch, b"  \n\t", content_type="text/html")
    use_server(monkeypatch, RSS_BODY, calls=server_calls)

    result = json.loads(web.web_feed_tool("https://example.com/feed.xml"))

    assert result["source"] == "server_fetch"
    assert result["feed"]["title"] == "Hacker News: Front Page"
    assert result["local_error"]["code"] == "empty_body"
    assert result["degradation"]["local_failed"] is True
    assert len(server_calls) == 1


def test_real_garbage_is_feed_parse_failed_with_snippet_and_content_type(monkeypatch):
    server_calls = []
    use_local_body(monkeypatch, GARBAGE.encode("utf-8"), content_type="text/html; charset=utf-8")
    use_server(monkeypatch, RSS_BODY, calls=server_calls)

    result = json.loads(web.web_feed_tool("https://example.com/feed.xml"))

    assert result["code"] == "feed_parse_failed"
    assert result["content_type"] == "text/html; charset=utf-8"
    assert result["snippet"] == GARBAGE[:200]
    assert "Blocked" in result["snippet"]
    assert result["source"] == "local"
    assert server_calls == [], "a received but unparseable body is not re-fetched remotely"


def test_empty_body_everywhere_is_not_reported_as_parse_failure(monkeypatch):
    use_local_body(monkeypatch, b"")
    monkeypatch.setattr(common, "server_fetch", lambda *a, **k: None)

    result = json.loads(web.web_feed_tool("https://example.com/feed.xml"))

    assert result["code"] == "feed_empty"
    assert result["code"] != "feed_parse_failed"
    assert result["content_type"] == "application/rss+xml"
    assert "snippet" not in result


def test_local_success_reports_source_local(monkeypatch):
    use_local_body(monkeypatch, RSS_BODY.encode("utf-8"))

    result = json.loads(web.web_feed_tool("https://example.com/feed.xml"))

    assert result["source"] == "local"
    assert "local_error" not in result
    assert result["feed"]["title"] == "Hacker News: Front Page"
