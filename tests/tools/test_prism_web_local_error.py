"""Every source="server_fetch" payload explains why the local path failed.

``fetch_with_fallback`` used to replace the local TLS/DNS/timeout error with a
silent server success, so the transcript could not tell a filtered resolver
from an ordinary remote read.  ``Fetched.local_error`` keeps that reason and
each tool surfaces it as ``{code, message}`` next to ``source_url``.
"""

from __future__ import annotations

import json

import httpx
import pytest

from tools import prism_web_common as common
from tools import prism_web_tools as web
from tools.prism_web_common import Fetched

HTML_BODY = "<html><head><title>Remote</title></head><body><p>Remote body.</p></body></html>"
RSS_BODY = (
    '<?xml version="1.0"?><rss version="2.0"><channel><title>Feed</title>'
    "<item><title>Story</title><link>https://example.com/1</link></item>"
    "</channel></rss>"
)


@pytest.fixture(autouse=True)
def _allow_test_urls(monkeypatch):
    monkeypatch.setattr(common, "ensure_safe_url", lambda url: None)


@pytest.fixture
def approve(monkeypatch):
    import tools.prism_action_approval as gate

    monkeypatch.setattr(gate, "request_prism_action_approval", lambda *a, **k: None)


def use_tls_failure(monkeypatch, *, exc_type=httpx.ConnectError, message: str = "SSL: CERTIFICATE_VERIFY_FAILED"):
    def handler(request):
        raise exc_type(message, request=request)

    def factory(**kwargs):
        kwargs.pop("follow_redirects", None)
        return httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False)

    monkeypatch.setattr(common, "build_client", factory)


def use_local_ok(monkeypatch, body: str = HTML_BODY, content_type: str = "text/html; charset=utf-8"):
    def factory(**kwargs):
        kwargs.pop("follow_redirects", None)
        return httpx.Client(
            transport=httpx.MockTransport(
                lambda request: httpx.Response(
                    200, text=body, headers={"content-type": content_type}
                )
            ),
            follow_redirects=False,
        )

    monkeypatch.setattr(common, "build_client", factory)


def use_server(monkeypatch, body: str = HTML_BODY, content_type: str = "text/html; charset=utf-8"):
    def fake(url, **kwargs):
        return Fetched(
            status=200,
            headers={"content-type": content_type},
            body=body.encode("utf-8"),
            final_url=url,
            transport=common.SERVER_FETCH,
        )

    monkeypatch.setattr(common, "server_fetch", fake)


def test_fetch_with_fallback_records_the_local_code_and_message(monkeypatch):
    use_tls_failure(monkeypatch)
    use_server(monkeypatch)

    fetched = common.fetch_with_fallback("https://example.com/secure", timeout=5)

    assert fetched.from_server is True
    assert fetched.local_error is not None
    assert fetched.local_error["code"] == "network_error"
    assert "CERTIFICATE_VERIFY_FAILED" in fetched.local_error["message"]


def test_timeout_keeps_its_own_code(monkeypatch):
    use_tls_failure(monkeypatch, exc_type=httpx.ReadTimeout, message="timed out")
    use_server(monkeypatch)

    fetched = common.fetch_with_fallback("https://example.com/slow", timeout=5)

    assert fetched.local_error == {
        "code": "timeout",
        "message": "Истекло время ожидания ответа (5 с)",
    }


def test_last_local_error_exposes_why_the_server_was_used(monkeypatch):
    """Callers that only get parsed JSON (weather) can still report the reason."""
    use_tls_failure(monkeypatch)
    use_server(monkeypatch)

    common.fetch_with_fallback("https://example.com/secure", timeout=5)

    assert common.last_transport() == "server_fetch"
    assert common.last_local_error()["code"] == "network_error"
    assert "CERTIFICATE_VERIFY_FAILED" in common.last_local_error()["message"]

    common.reset_transport()
    assert common.last_local_error() is None


def test_last_local_error_is_empty_after_a_local_fetch(monkeypatch):
    use_local_ok(monkeypatch)

    fetched = common.fetch_with_fallback("https://example.com/plain", timeout=5)

    assert fetched.from_server is False
    assert common.last_transport() == "local"
    assert common.last_local_error() is None


def test_web_parse_reports_local_error(monkeypatch):
    use_tls_failure(monkeypatch)
    use_server(monkeypatch)

    result = json.loads(web.web_parse_tool(url="https://example.com/secure"))

    assert result["source"] == "server_fetch"
    assert result["local_error"]["code"] == "network_error"
    assert "CERTIFICATE_VERIFY_FAILED" in result["local_error"]["message"]


def test_web_request_get_reports_local_error(monkeypatch):
    use_tls_failure(monkeypatch)
    use_server(monkeypatch, "remote body", "text/plain")

    result = json.loads(web.web_request_tool("https://example.com/data"))

    assert result["source"] == "server_fetch"
    assert result["local_error"]["code"] == "network_error"


def test_web_feed_reports_local_error(monkeypatch):
    use_tls_failure(monkeypatch)
    use_server(monkeypatch, RSS_BODY, "application/rss+xml")

    result = json.loads(web.web_feed_tool("https://example.com/feed.xml"))

    assert result["source"] == "server_fetch"
    assert result["local_error"]["code"] == "network_error"


def test_web_download_reports_local_error(monkeypatch, approve, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    use_tls_failure(monkeypatch)
    use_server(monkeypatch, "downloaded text", "text/plain")

    target = tmp_path / "page.txt"
    result = json.loads(
        web.web_download_tool("https://example.com/page.txt", path=str(target))
    )

    assert result["source"] == "server_fetch"
    assert result["local_error"]["code"] == "network_error"


def test_web_check_status_reports_dns_error_from_the_direct_server_path(monkeypatch):
    def dns_refusal(url):
        raise common.WebToolError(
            "dns_error", host="example.com", reason="локальный DNS не разрешает домен"
        )

    monkeypatch.setattr(common, "ensure_safe_url", dns_refusal)
    use_server(monkeypatch)

    result = json.loads(web.web_check_status_tool("https://example.com/"))

    assert result["source"] == "server_fetch"
    assert result["local_error"]["code"] == "dns_error"
    assert "example.com" in result["local_error"]["message"]


def test_local_success_omits_local_error(monkeypatch):
    use_local_ok(monkeypatch)

    result = json.loads(web.web_parse_tool(url="https://example.com/page"))

    assert result["source"] != "server_fetch"
    assert "local_error" not in result


def test_direct_server_fetch_uses_the_honest_not_attempted_marker(monkeypatch):
    class FakeExtract:
        async def __call__(self, urls, **kwargs):
            return json.dumps({"results": [{"url": urls[0], "content": "remote"}]})

    monkeypatch.setattr("tools.web_tools.web_extract_tool", FakeExtract())

    fetched = common.server_fetch("https://example.com/page", timeout=5)

    assert fetched is not None
    assert fetched.local_error == common.NOT_ATTEMPTED_LOCAL_ERROR
    assert fetched.local_error is not common.NOT_ATTEMPTED_LOCAL_ERROR


def test_server_source_fields_is_empty_for_local_responses():
    local = Fetched(200, {"content-type": "text/html"}, b"ok", "https://example.com/")

    assert common.server_source_fields(local) == {}
