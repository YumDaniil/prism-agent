"""Network fallback: local TLS/DNS/timeout failures retry once through the server path.

The tests mock BOTH transports: a local ``httpx.MockTransport`` that fails the
way a broken trust store / filtered DNS does, and the server-side
``web_extract`` seam that returns the same page from outside the local network.
A real 4xx must never reach the fallback: it is data, not a transport error.
"""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone

import httpx
import pytest

from tools import prism_daily_tools as daily
from tools import prism_web_common as common
from tools import prism_web_tools as web
from tools.prism_web_common import Fetched

RSS_BODY = """<?xml version="1.0"?>
<rss version="2.0"><channel>
<title>Hacker News: Front Page</title>
<link>https://news.ycombinator.com/</link>
<description>Links for the intellectually curious</description>
<item><title>First story</title><link>https://example.com/1</link>
<pubDate>Sat, 14 Nov 2026 14:09:25 +0000</pubDate>
<description>First summary</description></item>
</channel></rss>"""

HTML_BODY = """<html><head><title>Server Page</title>
<meta name="description" content="Fetched remotely"></head>
<body><h1>Remote heading</h1><p>Server-side content.</p></body></html>"""

FORECAST = {
    "latitude": 55.75,
    "longitude": 37.62,
    "timezone": "Europe/Moscow",
    "current_units": {"temperature_2m": "°C", "wind_speed_10m": "km/h", "precipitation": "mm"},
    "current": {
        "time": "2026-11-14T18:45", "temperature_2m": 3.0, "relative_humidity_2m": 80,
        "apparent_temperature": 1.0, "precipitation": 0.0, "weather_code": 1,
        "cloud_cover": 20, "wind_speed_10m": 5.0, "wind_direction_10m": 180,
        "wind_gusts_10m": 8.0, "is_day": 0,
    },
    "daily": {
        "time": ["2026-11-14"], "weather_code": [1],
        "temperature_2m_max": [4.0], "temperature_2m_min": [0.0],
        "precipitation_sum": [0.0], "precipitation_probability_max": [10],
        "sunrise": ["2026-11-14T07:57"], "sunset": ["2026-11-14T16:31"],
        "wind_speed_10m_max": [9.0],
    },
}


@pytest.fixture(autouse=True)
def _allow_test_urls(monkeypatch):
    """MockTransport URLs are public by intent; SSRF is covered elsewhere."""
    monkeypatch.setattr(common, "ensure_safe_url", lambda url: None)


def use_local_transport(monkeypatch, handler) -> None:
    """Install the LOCAL transport (httpx MockTransport)."""

    def factory(**kwargs):
        kwargs.pop("follow_redirects", None)
        return httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False)

    monkeypatch.setattr(common, "build_client", factory)


def use_failing_local(
    monkeypatch, message: str = "SSL: CERTIFICATE_VERIFY_FAILED", calls=None, exc_type=httpx.ConnectError
) -> None:
    """Local transport fails at connect/read time, as a TLS-intercepted host does."""

    def handler(request):
        if calls is not None:
            calls.append(str(request.url))
        raise exc_type(message, request=request)

    use_local_transport(monkeypatch, handler)


def use_server(monkeypatch, content: str, *, content_type: str = "text/plain", calls=None, title: str = "") -> None:
    """Install the SERVER transport (the web_extract fallback seam)."""

    def fake(url, **kwargs):
        if calls is not None:
            calls.append((url, kwargs))
        return Fetched(
            status=200,
            headers={"content-type": content_type},
            body=content.encode("utf-8"),
            final_url=url,
            transport=common.SERVER_FETCH,
            title=title,
        )

    monkeypatch.setattr(common, "server_fetch", fake)


def test_web_parse_falls_back_on_tls_failure_and_labels_source(monkeypatch):
    local_calls, server_calls = [], []
    use_failing_local(monkeypatch, "SSL: CERTIFICATE_VERIFY_FAILED", local_calls)
    use_server(monkeypatch, HTML_BODY, content_type="text/html; charset=utf-8", calls=server_calls)

    result = json.loads(web.web_parse_tool(url="https://example.com/secure"))

    assert result["source"] == "server_fetch"
    assert result["source_url"] == "https://example.com/secure"
    assert result["title"] == "Server Page"
    assert result["headings"] == ["Remote heading"]
    assert "Server-side content." in result["text"]
    assert len(local_calls) == 1 and len(server_calls) == 1


def test_web_parse_server_markdown_keeps_backend_title_and_headings(monkeypatch):
    """web_extract returns markdown: tags are gone, so title/headings come from the body."""
    markdown = (
        "# Удалённый заголовок\n\nТекст страницы.\n\n"
        "## Второй раздел\n\n```python\n# not a heading\n```\n"
    )
    use_failing_local(monkeypatch, "SSL: CERTIFICATE_VERIFY_FAILED")
    use_server(
        monkeypatch, markdown, content_type="text/plain; charset=utf-8",
        title="Заголовок из бэкенда",
    )

    result = json.loads(web.web_parse_tool(url="https://example.com/server"))

    assert result["source"] == "server_fetch"
    assert result["title"] == "Заголовок из бэкенда"
    assert result["headings"] == ["Удалённый заголовок", "Второй раздел"]
    assert "Текст страницы." in result["text"]


def test_web_feed_falls_back_on_dns_failure_and_parses_server_xml(monkeypatch):
    local_calls, server_calls = [], []
    use_failing_local(monkeypatch, "Name or service not known", local_calls)
    use_server(monkeypatch, RSS_BODY, content_type="application/rss+xml", calls=server_calls)

    result = json.loads(web.web_feed_tool("https://hnrss.org/frontpage"))

    assert result["source"] == "server_fetch"
    assert result["feed"]["title"] == "Hacker News: Front Page"
    assert result["count"] == 1
    assert result["entries"][0]["link"] == "https://example.com/1"
    assert len(local_calls) == 1 and len(server_calls) == 1


def test_dns_verdict_falls_back_to_server(monkeypatch):
    """A local DNS refusal is a transport failure, not an SSRF block."""
    local_calls, server_calls = [], []

    def dns_refusal(url):
        local_calls.append(url)
        raise common.WebToolError("dns_error", host="hnrss.org", reason="локальный DNS не разрешает домен")

    monkeypatch.setattr(common, "ensure_safe_url", dns_refusal)
    use_server(monkeypatch, RSS_BODY, content_type="application/rss+xml", calls=server_calls)

    result = json.loads(web.web_feed_tool("https://hnrss.org/frontpage"))

    assert result["source"] == "server_fetch"
    assert result["feed"]["title"] == "Hacker News: Front Page"
    assert len(local_calls) == 1 and len(server_calls) == 1


def test_private_url_is_not_sent_to_the_server(monkeypatch):
    """SSRF refusals are policy, not transport failures: never retried remotely."""
    server_calls = []

    def private_refusal(url):
        raise common.WebToolError("url_private", host="127.0.0.1")

    monkeypatch.setattr(common, "ensure_safe_url", private_refusal)
    use_server(monkeypatch, HTML_BODY, calls=server_calls)

    result = json.loads(web.web_parse_tool(url="http://127.0.0.1:8080/secret"))

    assert result["code"] == "url_private"
    assert server_calls == []


def test_real_4xx_is_not_masked_by_the_fallback(monkeypatch):
    server_calls = []
    use_local_transport(monkeypatch, lambda request: httpx.Response(403, text="bot wall"))
    use_server(monkeypatch, HTML_BODY, calls=server_calls)

    result = json.loads(web.web_parse_tool(url="https://example.com/private"))

    assert result["code"] == "http_status"
    assert result["status"] == 403
    assert "error" in result
    assert server_calls == [], "a real 403 must stay a 403, not be re-fetched remotely"


def test_feed_4xx_is_not_masked(monkeypatch):
    server_calls = []
    use_local_transport(monkeypatch, lambda request: httpx.Response(404, text="missing"))
    use_server(monkeypatch, RSS_BODY, calls=server_calls)

    result = json.loads(web.web_feed_tool("https://example.com/missing.xml"))

    assert result["code"] == "http_status"
    assert result["status"] == 404
    assert server_calls == []


def test_timeout_falls_back_exactly_once(monkeypatch):
    local_calls, server_calls = [], []
    use_failing_local(monkeypatch, "timed out", local_calls, exc_type=httpx.ReadTimeout)
    use_server(monkeypatch, HTML_BODY, content_type="text/html", calls=server_calls)

    result = json.loads(web.web_parse_tool(url="https://example.com/slow"))

    assert result["source"] == "server_fetch"
    assert len(local_calls) == 1, "the local attempt is not retried"
    assert len(server_calls) == 1, "the server fallback is attempted exactly once"


def test_server_failure_keeps_the_original_network_error(monkeypatch):
    use_failing_local(monkeypatch, "SSL: CERTIFICATE_VERIFY_FAILED")
    monkeypatch.setattr(common, "server_fetch", lambda *a, **k: None)

    result = json.loads(web.web_parse_tool(url="https://example.com/secure"))

    assert result["code"] == "network_error"
    assert "CERTIFICATE_VERIFY_FAILED" in result["error"]


def test_weather_falls_back_and_reports_provider_and_transport(monkeypatch):
    local_calls, server_calls = [], []
    # The fixture describes 18:45 MSK on 2026-11-14; pin the freshness clock.
    monkeypatch.setattr(
        daily, "_weather_now",
        lambda: datetime(2026, 11, 14, 15, 45, tzinfo=timezone.utc),
    )
    use_failing_local(monkeypatch, "SSL: CERTIFICATE_VERIFY_FAILED", local_calls)
    use_server(monkeypatch, json.dumps(FORECAST), content_type="application/json", calls=server_calls)

    result = json.loads(daily.weather_tool(latitude=55.75, longitude=37.62, days=1))

    assert result["ok"] is True
    assert result["source"] == "server_fetch"
    assert result["provider"] == "open-meteo.com"
    assert result["attempts"][0]["source"] == "server_fetch"
    assert len(local_calls) == 1 and len(server_calls) == 1
    # The server leg must bypass the extract cache, not replay an older body.
    assert server_calls[0][1]["cachebust"] is True


def test_server_fetch_units_build_a_fetched_response(monkeypatch):
    class FakeExtract:
        calls = []

        async def __call__(self, urls, **kwargs):
            FakeExtract.calls.append((urls, kwargs))
            return json.dumps({"results": [{"url": urls[0], "title": "Hacker News", "content": RSS_BODY, "error": None}]})

    monkeypatch.setattr("tools.web_tools.web_extract_tool", FakeExtract())

    fetched = common.server_fetch(
        "https://hnrss.org/frontpage", params={"page": 2}, cachebust=True, timeout=5
    )

    assert fetched is not None
    assert fetched.transport == common.SERVER_FETCH
    assert fetched.from_server is True
    assert fetched.status == 200
    assert fetched.title == "Hacker News"
    assert "xml" in fetched.content_type
    assert fetched.final_url == "https://hnrss.org/frontpage?page=2"
    assert "page=2" in FakeExtract.calls[0][0][0]
    assert FakeExtract.calls[0][1]["cachebust"] is True


def test_server_fetch_returns_none_when_extract_reports_an_error(monkeypatch):
    async def fake(urls, **kwargs):
        return json.dumps({"results": [{"url": urls[0], "error": "blocked", "content": ""}]})

    monkeypatch.setattr("tools.web_tools.web_extract_tool", fake)

    assert common.server_fetch("https://example.com/blocked", timeout=5) is None


def test_fetch_with_fallback_does_not_fallback_for_post(monkeypatch):
    server_calls = []
    use_failing_local(monkeypatch, "connection refused")
    use_server(monkeypatch, "ok", calls=server_calls)

    with pytest.raises(common.WebToolError) as excinfo:
        common.fetch_with_fallback("https://example.com/api", method="POST", json_body={"x": 1})

    assert excinfo.value.code == "network_error"
    assert server_calls == []


def test_check_status_content_type_comes_from_the_html_source(monkeypatch):
    """A markdown extract body has no MIME marker; the status probe asks for
    the source HTML so an HTML page is reported as text/html, not text/plain."""
    local_calls, formats = [], []

    async def fake_extract(urls, **kwargs):
        formats.append(kwargs.get("format"))
        content = HTML_BODY if kwargs.get("format") == "html" else "# Server Page\n\nServer-side content."
        return json.dumps({"results": [{"url": urls[0], "title": "Server Page",
                                        "content": content, "error": None}]})

    use_failing_local(monkeypatch, "SSL: CERTIFICATE_VERIFY_FAILED", local_calls)
    monkeypatch.setattr("tools.web_tools.web_extract_tool", fake_extract)

    result = json.loads(web.web_check_status_tool("https://example.com/page"))

    assert result["source"] == "server_fetch"
    assert result["ok"] is True
    assert result["content_type"].startswith("text/html")
    assert formats and formats[0] == "html"


def test_check_status_server_markdown_is_not_reported_as_plain_text(monkeypatch):
    """Even when the extract backend ignores format=html and returns prose, the
    status reports the HTML source rather than the transport's text/plain."""
    local_calls, server_calls = [], []
    use_failing_local(monkeypatch, "SSL: CERTIFICATE_VERIFY_FAILED", local_calls)
    use_server(
        monkeypatch, "# Server Page\n\nServer-side content.",
        content_type="text/plain; charset=utf-8", calls=server_calls,
    )

    result = json.loads(web.web_check_status_tool("https://example.com/page"))

    assert result["source"] == "server_fetch"
    assert result["content_type"].startswith("text/html")


