"""0.1.7.10 — one transport-failure vocabulary for every web tool.

Field report: ``web_crawl https://example.com`` answered with
``degradation.reason="timeout"`` although the local resolver had refused the
name (NXDOMAIN / ``socket.gaierror``).  Two causes:

* the HTTP layer reports every socket failure as ``network_error``, so the
  crawler's degradation block had no class to show and fell back to whatever
  code the control flow used;
* the crawler's bounded DNS probe turned *any* probe that ran out of its
  window into ``timeout`` — and a probe whose only blocking step is the DNS
  lookup is a resolver failure, not a slow server.

These tests pin the shared mapping: ``dns_error`` / ``tls_error`` /
``connection_refused`` / ``timeout`` come from
``prism_web_common.transport_failure_reason`` for the crawler exactly as for
``web_paginate`` and ``web_request``.
"""

from __future__ import annotations

import json
import socket
import time

import httpx
import pytest

from tools import prism_web_common as common
from tools import prism_web_crawl as crawl
from tools.prism_web_common import Fetched

SERVER = common.SERVER_FETCH
PAGE = "<html><head><title>Remote</title></head><body>ok</body></html>"


@pytest.fixture(autouse=True)
def _clean_transport_cache():
    """A cached host failure from another test must not short-circuit a walk."""
    common.clear_transport_cache()
    yield
    common.clear_transport_cache()


def serve_page(monkeypatch, body: str = PAGE) -> list[str]:
    """Server path returns one readable page and records the URLs it saw."""
    calls: list[str] = []

    def fake_server(url: str, **kwargs) -> Fetched:
        calls.append(url)
        return Fetched(
            status=200,
            headers={"content-type": "text/html; charset=utf-8"},
            body=body.encode("utf-8"),
            final_url=url,
            transport=SERVER,
        )

    monkeypatch.setattr(common, "server_fetch", fake_server)
    return calls


def crawl_one(monkeypatch, url: str, *, timeout: float = 10) -> dict:
    result = json.loads(crawl.web_crawl_tool(url, max_depth=0, timeout=timeout, delay=0))
    assert isinstance(result, dict)
    return result


def local_failure(monkeypatch, error: common.WebToolError) -> None:
    def fail(_url: str, **_kwargs):
        raise error

    monkeypatch.setattr(crawl, "fetch", fail)


class TestCrawlDegradationReasons:
    def test_a_stalled_dns_probe_is_a_dns_error_not_a_timeout(self, monkeypatch):
        """The probe only blocks in getaddrinfo: running out of its window is DNS."""

        def stalled_probe(_url: str) -> None:
            time.sleep(1.5)

        monkeypatch.setattr(common, "ensure_safe_url", stalled_probe)
        serve_page(monkeypatch)

        started = time.monotonic()
        result = crawl_one(monkeypatch, "https://dns-stall.test/", timeout=4)
        elapsed = time.monotonic() - started

        assert result["ok"] is True
        assert result["source"] == SERVER
        assert result["degradation"]["reason"] == "dns_error", (
            "a resolver stall must not be reported as a server timeout"
        )
        assert result["pages"][0]["degradation"]["reason"] == "dns_error"
        assert result["pages"][0]["source"] == SERVER
        assert elapsed < 3.5

    def test_an_instant_dns_refusal_is_a_dns_error(self, monkeypatch):
        def dns_refusal(_url: str) -> None:
            raise common.WebToolError("dns_error", host="dns-refusal.test", reason="NXDOMAIN")

        monkeypatch.setattr(common, "ensure_safe_url", dns_refusal)
        serve_page(monkeypatch)

        result = crawl_one(monkeypatch, "https://dns-refusal.test/")

        assert result["degradation"]["reason"] == "dns_error"

    def test_a_tls_failure_is_a_tls_error(self, monkeypatch):
        monkeypatch.setattr(common, "ensure_safe_url", lambda url: None)
        local_failure(
            monkeypatch,
            common.WebToolError("network_error", detail="SSL: CERTIFICATE_VERIFY_FAILED"),
        )
        serve_page(monkeypatch)

        result = crawl_one(monkeypatch, "https://tls-failure.test/")

        assert result["degradation"]["reason"] == "tls_error"
        assert result["pages"][0]["degradation"]["reason"] == "tls_error"

    def test_a_local_timeout_is_a_timeout(self, monkeypatch):
        monkeypatch.setattr(common, "ensure_safe_url", lambda url: None)
        local_failure(monkeypatch, common.WebToolError("timeout", timeout="5"))
        serve_page(monkeypatch)

        result = crawl_one(monkeypatch, "https://slow-host.test/")

        assert result["degradation"]["reason"] == "timeout"

    def test_a_closed_port_is_a_connection_refusal(self, monkeypatch):
        monkeypatch.setattr(common, "ensure_safe_url", lambda url: None)
        local_failure(
            monkeypatch,
            common.WebToolError("network_error", detail="[Errno 61] Connection refused"),
        )
        serve_page(monkeypatch)

        result = crawl_one(monkeypatch, "https://closed-port.test/")

        assert result["degradation"]["reason"] == "connection_refused"
        assert result["pages"][0]["degradation"]["reason"] == "connection_refused"


class TestSharedMapping:
    """The same classifier feeds every tool's degradation block."""

    @pytest.mark.parametrize(
        ("message", "expected"),
        [
            ("[Errno 8] nodename nor servname provided, or not known", "dns_error"),
            ("SSL: CERTIFICATE_VERIFY_FAILED", "tls_error"),
            ("[Errno 61] Connection refused", "connection_refused"),
        ],
    )
    def test_fetch_records_the_class_without_changing_the_public_code(
        self, monkeypatch, message, expected,
    ):
        def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError(message, request=request)

        def factory(**kwargs) -> httpx.Client:
            kwargs.pop("follow_redirects", None)
            return httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False)

        monkeypatch.setattr(common, "ensure_safe_url", lambda url: None)
        monkeypatch.setattr(common, "build_client", factory)

        with pytest.raises(common.WebToolError) as caught:
            common.fetch("https://site.test/", timeout=5)

        error = caught.value
        assert error.code == "network_error", "the public code existing payloads quote is stable"
        assert error.transport_reason == expected
        assert common.transport_failure_reason(error) == expected

    def test_a_wrapped_gaierror_is_a_dns_error(self):
        try:
            raise socket.gaierror(8, "nodename nor servname provided, or not known")
        except socket.gaierror as cause:
            wrapped = httpx.ConnectError("All connection attempts failed")
            wrapped.__cause__ = cause

        assert common.classify_transport_exception(wrapped) == "dns_error"

    def test_a_wrapped_refusal_is_a_connection_refusal(self):
        try:
            raise ConnectionRefusedError(61, "Connection refused")
        except ConnectionRefusedError as cause:
            wrapped = httpx.ConnectError("All connection attempts failed")
            wrapped.__cause__ = cause

        assert common.classify_transport_exception(wrapped) == "connection_refused"

    def test_other_web_tools_read_the_same_reason(self):
        """web_paginate/web_request get the class through ``degradation_fields``."""
        fetched = Fetched(
            status=200,
            headers={"content-type": "text/html"},
            body=b"<html></html>",
            final_url="https://site.test/",
            transport=SERVER,
            local_error={"code": "network_error", "message": "[Errno 61] Connection refused"},
        )

        fields = common.degradation_fields(fetched)

        assert fields["degradation"]["reason"] == "connection_refused"
        assert fields["degradation"]["local_failed"] is True

    def test_the_structural_class_wins_over_an_opaque_message(self):
        """httpx sometimes reports only "All connection attempts failed"."""
        fetched = Fetched(
            status=200,
            headers={"content-type": "text/html"},
            body=b"<html></html>",
            final_url="https://site.test/",
            transport=SERVER,
            local_error={"code": "network_error", "message": "All connection attempts failed"},
            transport_reason="dns_error",
        )

        assert common.degradation_fields(fetched)["degradation"]["reason"] == "dns_error"

    def test_the_fallback_carries_the_class_onto_the_response(self, monkeypatch):
        """``fetch_with_fallback`` must keep the class after flattening local_error."""
        def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("[Errno 8] nodename nor servname provided", request=request)

        def factory(**kwargs) -> httpx.Client:
            kwargs.pop("follow_redirects", None)
            return httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False)

        def fake_server(url: str, **kwargs) -> Fetched:
            return Fetched(
                status=200,
                headers={"content-type": "text/html"},
                body=b"<html><head><title>Remote</title></head></html>",
                final_url=url,
                transport=SERVER,
                local_error=kwargs.get("local_error"),
                transport_reason=kwargs.get("local_reason", ""),
            )

        monkeypatch.setattr(common, "ensure_safe_url", lambda url: None)
        monkeypatch.setattr(common, "build_client", factory)
        monkeypatch.setattr(common, "server_fetch", fake_server)

        fetched = common.fetch_with_fallback("https://site.test/", timeout=5, server_timeout=5)

        assert fetched.from_server is True
        assert fetched.transport_reason == "dns_error"
        assert common.degradation_fields(fetched)["degradation"]["reason"] == "dns_error"
