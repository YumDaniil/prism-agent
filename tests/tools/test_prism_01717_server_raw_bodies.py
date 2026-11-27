"""0.1.7.17: server fallback must preserve the origin body and content type.

The extract pipeline answers with markdown/HTML: it drops the XML prolog,
escapes ``[`` as ``\\[`` and substitutes ``text/plain``.  RSS/Atom, XML, JSON
and low-level ``web_request`` bodies need the origin bytes, so ``server_fetch``
gained a ``raw`` mode and the feed/request/parse tools ask for it.

No test reaches the network: the local transport is an ``httpx.MockTransport``
that fails the way a filtered resolver / broken trust store does, and
``web_extract_tool`` is the server seam.  The one live BBC check is opt-in via
``PRISM_LIVE_WEB=1``.
"""

from __future__ import annotations

import json
import os

import httpx
import pytest

from tools import prism_web_common as common
from tools import prism_web_tools as web
from tools.prism_web_common import Fetched

RSS_XML = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/">
<channel>
<title><![CDATA[Test [feed] & news]]></title>
<link>https://example.com/</link>
<description><![CDATA[Feed with <b>markup</b> and [brackets]]]></description>
<item>
  <title>A &amp; B [1]</title>
  <link>https://example.com/1?a=1&amp;b=2</link>
  <description><![CDATA[<p>First [summary]</p>]]></description>
</item>
</channel>
</rss>"""

MARKDOWN_RSS = (
    "<!\\[CDATA\\[Test feed\\]\\]>https://example.com/\n"
    " https://example.com/logo.pngTest feed\n\n"
    "<!\\[CDATA\\[First \\[summary\\]\\]\\]>"
)


@pytest.fixture(autouse=True)
def _allow_test_urls(monkeypatch):
    """MockTransport URLs are public by intent; SSRF is covered elsewhere."""
    monkeypatch.setattr(common, "ensure_safe_url", lambda url: None)


def use_failing_local(monkeypatch, message: str = "SSL: CERTIFICATE_VERIFY_FAILED", calls=None) -> None:
    def handler(request):
        if calls is not None:
            calls.append(str(request.url))
        raise httpx.ConnectError(message, request=request)

    def factory(**kwargs):
        kwargs.pop("follow_redirects", None)
        return httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False)

    monkeypatch.setattr(common, "build_client", factory)


def use_extract(monkeypatch, content: str, *, content_type: str = "", status: int = 200, calls=None):
    """Install the server seam; record the requested ``format``."""

    async def fake_extract(urls, **kwargs):
        if calls is not None:
            calls.append((urls[0], kwargs))
        entry = {"url": urls[0], "title": "Test feed", "content": content, "error": None}
        if content_type:
            entry["content_type"] = content_type
        if status != 200:
            entry["status"] = status
        return json.dumps({"results": [entry]})

    monkeypatch.setattr("tools.web_tools.web_extract_tool", fake_extract)


def test_raw_server_fetch_returns_the_origin_xml_with_cdata_and_escaping(monkeypatch):
    calls: list = []
    use_extract(
        monkeypatch,
        RSS_XML,
        content_type="application/rss+xml; charset=utf-8",
        status=206,
        calls=calls,
    )

    fetched = common.server_fetch("https://example.com/feed.xml", raw=True, timeout=5)

    assert fetched is not None
    # Byte-for-byte: prolog, CDATA delimiters and raw ampersands survive.
    assert fetched.text() == RSS_XML
    assert fetched.raw is True
    assert fetched.body_mangled is False
    assert fetched.content_type == "application/rss+xml; charset=utf-8"
    assert fetched.content_type_source == common.CONTENT_TYPE_ORIGIN
    assert fetched.status == 206
    assert calls and calls[0][1]["format"] == common.RAW_FORMAT

    parsed = web.parse_feed(fetched.text())
    assert parsed["feed"]["title"] == "Test [feed] & news"
    assert parsed["entries"][0]["title"] == "A & B [1]"
    assert parsed["entries"][0]["summary"] == "First [summary]"


@pytest.mark.parametrize(
    "content_type, body",
    [
        ("application/json; charset=utf-8", '{"items": [1, 2], "ok": true}'),
        ("application/octet-stream", "\x00\x01binary-ish"),
        ("text/plain; charset=utf-8", "plain [text]"),
        ("application/atom+xml", "<feed><title>t</title></feed>"),
    ],
)
def test_raw_server_fetch_preserves_the_origin_content_type_and_body(monkeypatch, content_type, body):
    use_extract(monkeypatch, body, content_type=content_type)

    fetched = common.server_fetch("https://example.com/resource", raw=True, timeout=5)

    assert fetched is not None
    assert fetched.text() == body
    assert fetched.content_type == content_type
    assert fetched.content_type_source == common.CONTENT_TYPE_ORIGIN
    assert fetched.raw is True


def test_raw_server_fetch_reads_content_type_and_status_from_entry_metadata(monkeypatch):
    async def fake_extract(urls, **kwargs):
        return json.dumps(
            {
                "results": [
                    {
                        "url": urls[0],
                        "title": "Feed",
                        "content": RSS_XML,
                        "metadata": {
                            "contentType": "application/rss+xml; charset=utf-8",
                            "statusCode": 203,
                        },
                        "error": None,
                    }
                ]
            }
        )

    monkeypatch.setattr("tools.web_tools.web_extract_tool", fake_extract)

    fetched = common.server_fetch("https://example.com/feed.xml", raw=True, timeout=5)

    assert fetched is not None
    assert fetched.content_type == "application/rss+xml; charset=utf-8"
    assert fetched.content_type_source == common.CONTENT_TYPE_ORIGIN
    assert fetched.status == 203


def test_raw_server_fetch_repairs_a_mangled_body_through_the_raw_transport(monkeypatch):
    use_extract(monkeypatch, MARKDOWN_RSS)
    repaired: list = []

    def fake_raw_transport(url, *, timeout):
        repaired.append(url)
        return {
            "content": RSS_XML,
            "content_type": "application/rss+xml; charset=utf-8",
            "status": 200,
            "final_url": url,
            "title": "Test feed",
        }

    monkeypatch.setattr(common, "_server_raw_transport", fake_raw_transport)

    fetched = common.server_fetch(
        "https://example.com/feed.xml",
        raw=True,
        timeout=5,
        local_error={"code": "timeout", "message": "timed out"},
        local_reason="timeout",
    )

    assert repaired == ["https://example.com/feed.xml"]
    assert fetched is not None
    assert fetched.text() == RSS_XML
    assert fetched.raw is True
    assert fetched.body_mangled is False
    assert fetched.content_type == "application/rss+xml; charset=utf-8"
    assert web.parse_feed(fetched.text())["feed"]["title"] == "Test [feed] & news"


def test_raw_mode_does_not_trust_a_converted_body_labelled_with_the_origin_type(monkeypatch):
    """Firecrawl metadata reports contentType=text/xml while its body is markdown."""
    use_extract(
        monkeypatch,
        MARKDOWN_RSS,
        content_type="application/rss+xml; charset=utf-8",
    )

    fetched = common.server_fetch("https://example.com/feed.xml", raw=True, timeout=5)

    assert fetched is not None
    assert fetched.raw is False
    assert fetched.body_mangled is True
    assert fetched.content_type_source == common.CONTENT_TYPE_CONVERTED
    # The reported MIME header is kept, but it is explicitly marked as not the
    # source of the body.
    assert fetched.content_type == "application/rss+xml; charset=utf-8"


def test_converted_html_is_unchanged_for_non_raw_callers(monkeypatch):
    markdown = "# Server Page\n\nBody with \\[escaped\\] brackets."
    use_extract(monkeypatch, markdown, content_type="text/plain; charset=utf-8")

    fetched = common.server_fetch("https://example.com/page", timeout=5)

    assert fetched is not None
    assert fetched.text() == markdown
    assert fetched.raw is False
    assert fetched.body_mangled is True
    assert fetched.content_type_source == common.CONTENT_TYPE_CONVERTED
    # The converted rendering is still labelled by what it is, not by the
    # origin page's HTML.
    assert fetched.content_type == "text/plain; charset=utf-8"


def test_web_feed_uses_raw_mode_and_parses_cdata_xml(monkeypatch):
    calls: list = []
    use_failing_local(monkeypatch)
    use_extract(
        monkeypatch,
        RSS_XML,
        content_type="application/rss+xml; charset=utf-8",
        calls=calls,
    )

    result = json.loads(web.web_feed_tool("https://example.com/feed.xml"))

    assert "error" not in result
    assert result["source"] == "server_fetch"
    assert result["feed"]["title"] == "Test [feed] & news"
    assert result["count"] == 1
    assert result["content_type"] == "application/rss+xml; charset=utf-8"
    assert result["content_type_source"] == "origin"
    assert result["body_mangled"] is False
    assert calls and calls[0][1]["format"] == common.RAW_FORMAT


def test_web_feed_names_a_mangled_server_body_instead_of_blaming_the_feed(monkeypatch):
    use_failing_local(monkeypatch)

    def mangled_server(url, **kwargs):
        return Fetched(
            status=200,
            headers={"content-type": "text/plain; charset=utf-8"},
            body=MARKDOWN_RSS.encode("utf-8"),
            final_url=url,
            transport=common.SERVER_FETCH,
            raw=False,
            content_type_source=common.CONTENT_TYPE_CONVERTED,
            body_mangled=True,
            local_error={"code": "network_error", "message": "SSL: CERTIFICATE_VERIFY_FAILED"},
        )

    monkeypatch.setattr(common, "server_fetch", mangled_server)

    result = json.loads(web.web_feed_tool("https://example.com/feed.xml"))

    assert result["code"] == "server_fetch_body_mangled"
    assert result["content_type_source"] == "converted"
    assert result["content_type"] == "text/plain; charset=utf-8"
    assert result["source"] == "server_fetch"
    assert "<!\\[CDATA" in result["snippet"]
    assert "<!\\[CDATA" not in result["error"].replace("CDATA", "")


def test_web_feed_detects_conversion_artifacts_without_any_flag(monkeypatch):
    """A bare server Fetched (older fake/plugin) still gets the mangled code."""
    use_failing_local(monkeypatch)

    def bare_server(url, **kwargs):
        return Fetched(
            status=200,
            headers={"content-type": "text/plain; charset=utf-8"},
            body=MARKDOWN_RSS.encode("utf-8"),
            final_url=url,
            transport=common.SERVER_FETCH,
        )

    monkeypatch.setattr(common, "server_fetch", bare_server)

    result = json.loads(web.web_feed_tool("https://example.com/feed.xml"))

    assert result["code"] == "server_fetch_body_mangled"
    assert result["content_type_source"] == "converted"


def test_web_request_server_leg_is_raw_for_non_html_content(monkeypatch):
    calls: list = []
    use_failing_local(monkeypatch)
    use_extract(
        monkeypatch,
        '{"items": [1, 2]}',
        content_type="application/json; charset=utf-8",
        calls=calls,
    )

    result = json.loads(web.web_request_tool("https://example.com/api.json"))

    assert result["source"] == "server_fetch"
    assert result["content_type"] == "application/json; charset=utf-8"
    assert result["content_type_source"] == "origin"
    assert result["body"] == '{"items": [1, 2]}'
    assert result["json"] == {"items": [1, 2]}
    assert calls and calls[0][1]["format"] == common.RAW_FORMAT


def test_web_parse_server_leg_is_raw_and_still_parses_html(monkeypatch):
    calls: list = []
    html = '<html><head><title>Raw Page</title></head><body><h1>H</h1><p>Body</p></body></html>'
    use_failing_local(monkeypatch)
    use_extract(monkeypatch, html, content_type="text/html; charset=utf-8", calls=calls)

    result = json.loads(web.web_parse_tool(url="https://example.com/page"))

    assert result["source"] == "server_fetch"
    assert result["title"] == "Raw Page"
    assert result["headings"] == ["H"]
    assert "Body" in result["text"]
    assert calls and calls[0][1]["format"] == common.RAW_FORMAT


@pytest.mark.skipif(
    os.environ.get("PRISM_LIVE_WEB") != "1",
    reason="set PRISM_LIVE_WEB=1 to run the live BBC RSS check",
)
def test_live_bbc_rss_feed_parses_through_the_server_fallback():
    result = json.loads(web.web_feed_tool("https://feeds.bbci.co.uk/news/rss.xml", limit=3))

    assert "error" not in result, result
    assert result["source"] == "server_fetch"
    assert result["content_type"].startswith(("text/xml", "application/rss+xml", "application/xml"))
    # ``origin`` when the server route reports the origin headers (Firecrawl
    # rawHtml); ``guessed`` when another keyless provider returns the raw XML
    # without a MIME label.  Both are honest; a converted body would be
    # ``converted`` and fail the parse above.
    assert result["content_type_source"] in {"origin", "guessed"}
    assert result["feed"]["title"]
    assert result["count"] == 3
    assert all(entry["link"].startswith("http") for entry in result["entries"])
