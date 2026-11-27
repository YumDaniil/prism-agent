"""0.1.7.7 — short-lived host cache for a broken local web transport.

The local runtime of this build cannot resolve or handshake with many public
hosts (DNS/SSL/peer-closed).  Every GET used to pay that failure again before
asking the server path, so a second call to the same host was as slow as the
first.  These tests pin the contract:

* the first call really tries the local transport, the second goes straight to
  ``server_fetch`` and says ``transport_cache="local_failed"``;
* the window is 60 seconds from the first failure and is not extended by a
  cached hit;
* only DNS/TLS/peer-closed failures qualify — timeouts and HTTP 4xx do not;
* POST requests and downloads never read or write the cache;
* IP literals and localhost are never cached;
* every server-sourced tool payload carries ``degradation`` metadata.
"""

from __future__ import annotations

import json
import time

import pytest

from tools import prism_web_common as common
from tools import prism_web_crawl as crawl
from tools import prism_web_tools as web
from tools.prism_web_common import Fetched

HTML_BODY = "<html><head><title>Cached page</title></head><body>Remote body.</body></html>"


def server_fetch_fake(calls: list | None = None, body: str = HTML_BODY, content_type: str = "text/html"):
    """A server transport that answers every URL with the same body."""

    def fake(url: str, **kwargs):
        if calls is not None:
            calls.append((url, kwargs))
        return Fetched(
            status=200,
            headers={"content-type": content_type},
            body=body.encode("utf-8"),
            final_url=url,
            transport=common.SERVER_FETCH,
            title="Cached page",
        )

    return fake


def dns_error() -> common.WebToolError:
    return common.WebToolError(
        "dns_error", host="example.com", reason="локальный DNS не разрешает домен"
    )


def failing_local(calls: list, error_factory=dns_error):
    """A local transport that always fails at the given layer."""

    def fake(url: str, **kwargs):
        calls.append((url, kwargs))
        raise error_factory()

    return fake


def remote_fetched(url: str, body: str = "remote", content_type: str = "text/plain") -> Fetched:
    return Fetched(
        status=200,
        headers={"content-type": content_type},
        body=body.encode("utf-8"),
        final_url=url,
        transport=common.SERVER_FETCH,
    )


@pytest.fixture(autouse=True)
def _allow_test_urls(monkeypatch):
    """Mock fakes bypass real SSRF resolution; the cache has its own host gate."""
    monkeypatch.setattr(common, "ensure_safe_url", lambda url: None)


class TestFirstCallLocalSecondCallServer:
    def test_the_first_call_tries_local_and_the_second_skips_it(self, monkeypatch):
        local: list[tuple[str, dict]] = []
        server: list[tuple[str, dict]] = []
        monkeypatch.setattr(common, "server_fetch", server_fetch_fake(server))

        first = common.fetch_with_fallback(
            "https://example.com/page",
            transport=failing_local(local),
            timeout=1,
            server_timeout=1,
        )

        assert [url for url, _ in local] == ["https://example.com/page"]
        assert [url for url, _ in server] == ["https://example.com/page"]
        assert first.transport_cache == ""
        fields = common.server_source_fields(first)
        assert fields["source_url"] == "https://example.com/page"
        assert fields["local_error"]["code"] == "dns_error"
        assert fields["degradation"] == {
            "local_failed": True,
            "reason": "dns_error",
            "cached": False,
        }
        assert "transport_cache" not in fields
        # A proven local DNS failure must also skip the extract path's own
        # blocking pre-flight.
        assert server[0][1]["local_dns_unusable"] is True

        second = common.fetch_with_fallback(
            "https://example.com/other",
            transport=failing_local(local),
            timeout=1,
            server_timeout=1,
        )

        assert len(local) == 1, "the cached host must not be tried locally again"
        assert len(server) == 2
        assert second.transport_cache == common.LOCAL_FAILED
        fields = common.server_source_fields(second)
        assert fields["transport_cache"] == "local_failed"
        assert fields["degradation"] == {
            "local_failed": True,
            "reason": "dns_error",
            "cached": True,
        }
        assert fields["local_error"]["code"] == "dns_error"
        assert second.from_server is True

    def test_the_cache_is_keyed_by_host_not_by_path(self, monkeypatch):
        local: list[tuple[str, dict]] = []
        monkeypatch.setattr(common, "server_fetch", server_fetch_fake([]))

        common.fetch_with_fallback(
            "https://example.com/a", transport=failing_local(local), timeout=1, server_timeout=1
        )
        common.fetch_with_fallback(
            "https://example.com/b?x=1", transport=failing_local(local), timeout=1, server_timeout=1
        )
        assert len(local) == 1

        # A different host is a different transport path.
        common.fetch_with_fallback(
            "https://other.example/c", transport=failing_local(local), timeout=1, server_timeout=1
        )
        assert len(local) == 2

    def test_a_cached_hit_replays_the_original_message(self, monkeypatch):
        local: list[tuple[str, dict]] = []
        monkeypatch.setattr(common, "server_fetch", server_fetch_fake([]))

        common.fetch_with_fallback(
            "https://example.com/a", transport=failing_local(local), timeout=1, server_timeout=1
        )
        entry = common.cached_local_failure("https://example.com/b")
        assert entry is not None

        replayed = common.cached_failure_error(entry)
        assert replayed.cached is True
        assert str(replayed) == entry["message"]
        payload = json.loads(common.error_from_exception(replayed))
        assert payload["code"] == "dns_error"
        assert payload["error"] == entry["message"]


class TestExpiry:
    def test_the_cache_expires_sixty_seconds_after_the_first_failure(self, monkeypatch):
        clock = {"now": 1000.0}
        monkeypatch.setattr(common, "_transport_cache_now", lambda: clock["now"])
        local: list[tuple[str, dict]] = []
        monkeypatch.setattr(common, "server_fetch", server_fetch_fake([]))

        common.fetch_with_fallback(
            "https://example.com/a", transport=failing_local(local), timeout=1, server_timeout=1
        )
        assert len(local) == 1

        clock["now"] += common.TRANSPORT_CACHE_TTL - 1.0
        cached = common.fetch_with_fallback(
            "https://example.com/b", transport=failing_local(local), timeout=1, server_timeout=1
        )
        assert len(local) == 1, "a cached hit must not retry the local transport"
        assert cached.transport_cache == common.LOCAL_FAILED

        # The hit above must not have extended the window (still 60 s from the
        # first failure, not 60 s from the cached call).
        clock["now"] += 2.0
        assert common.cached_local_failure("https://example.com/c") is None
        fresh = common.fetch_with_fallback(
            "https://example.com/c", transport=failing_local(local), timeout=1, server_timeout=1
        )
        assert len(local) == 2, "after the TTL the local transport is tried again"
        assert fresh.transport_cache == ""

    def test_expired_entries_are_dropped_on_lookup(self, monkeypatch):
        clock = {"now": 10.0}
        monkeypatch.setattr(common, "_transport_cache_now", lambda: clock["now"])
        common.remember_local_transport_failure("https://example.com/", dns_error())
        assert common.cached_local_failure("https://example.com/") is not None

        clock["now"] += common.TRANSPORT_CACHE_TTL + 0.01
        assert common.cached_local_failure("https://example.com/") is None
        assert common._TRANSPORT_FAILURES == {}


class TestExcludedTransports:
    @pytest.mark.parametrize(
        "url",
        [
            "http://localhost:8080/health",
            "http://127.0.0.1:8080/health",
            "http://[::1]:8080/health",
        ],
    )
    def test_localhost_and_ip_literals_are_never_cached(self, monkeypatch, url):
        local: list[tuple[str, dict]] = []
        monkeypatch.setattr(common, "server_fetch", server_fetch_fake([]))

        for _ in range(2):
            common.fetch_with_fallback(
                url, transport=failing_local(local, lambda: dns_error()), timeout=1, server_timeout=1
            )

        assert len(local) == 2, "an on-box service must be attempted every time"
        assert common.cached_local_failure(url) is None
        assert common.remember_local_transport_failure(url, dns_error()) is None

    def test_post_does_not_read_or_write_the_cache(self, monkeypatch):
        local: list[tuple[str, dict]] = []
        monkeypatch.setattr(common, "server_fetch", server_fetch_fake([]))

        with pytest.raises(common.WebToolError):
            common.fetch_with_fallback(
                "https://example.com/post",
                method="POST",
                json_body={"a": 1},
                transport=failing_local(local),
                timeout=1,
                server_timeout=1,
            )

        assert len(local) == 1, "a POST is never replayed through the GET-only server path"
        assert common.cached_local_failure("https://example.com/post") is None

        # With no cache entry, a following GET must still try local first.
        common.fetch_with_fallback(
            "https://example.com/post",
            transport=failing_local(local),
            timeout=1,
            server_timeout=1,
        )
        assert len(local) == 2

    def test_a_download_sink_is_never_cached(self, monkeypatch):
        local: list[tuple[str, dict]] = []
        monkeypatch.setattr(common, "server_fetch", server_fetch_fake([]))

        with pytest.raises(common.WebToolError):
            common.fetch_with_fallback(
                "https://example.com/file.bin",
                sink=lambda chunk: None,
                transport=failing_local(local),
                timeout=1,
                server_timeout=1,
            )

        assert len(local) == 1
        assert common.cached_local_failure("https://example.com/file.bin") is None

    def test_a_timeout_is_not_a_cached_host_failure(self, monkeypatch):
        local: list[tuple[str, dict]] = []
        monkeypatch.setattr(common, "server_fetch", server_fetch_fake([]))

        for _ in range(2):
            fetched = common.fetch_with_fallback(
                "https://example.com/slow",
                transport=failing_local(local, lambda: common.WebToolError("timeout", timeout="1")),
                timeout=1,
                server_timeout=1,
            )
            assert fetched.from_server is True

        assert len(local) == 2, "timeouts are transient and must be retried locally"
        assert common.cached_local_failure("https://example.com/slow") is None

    def test_a_real_http_status_is_data_and_is_not_cached(self, monkeypatch):
        calls: list[str] = []
        server: list = []

        def not_found(url: str, **kwargs):
            calls.append(url)
            return Fetched(status=404, headers={"content-type": "text/html"}, body=b"missing", final_url=url)

        monkeypatch.setattr(common, "server_fetch", server_fetch_fake(server))

        for _ in range(2):
            fetched = common.fetch_with_fallback(
                "https://example.com/missing", transport=not_found, timeout=1, server_timeout=1
            )
            assert fetched.status == 404

        assert len(calls) == 2
        assert server == []
        assert common.cached_local_failure("https://example.com/missing") is None


class TestFailureClasses:
    @pytest.mark.parametrize(
        "error_factory,reason",
        [
            (lambda: common.WebToolError("dns_error", host="example.com", reason="blocked"), "dns_error"),
            (
                lambda: common.WebToolError("network_error", detail="SSL: CERTIFICATE_VERIFY_FAILED"),
                "tls_error",
            ),
            (
                lambda: common.WebToolError(
                    "tls_error", host="example.com", detail="CERTIFICATE_VERIFY_FAILED"
                ),
                "tls_error",
            ),
            (
                lambda: common.WebToolError(
                    "network_error",
                    detail="peer closed connection without sending TLS close_notify",
                ),
                "peer_closed",
            ),
            (
                lambda: common.WebToolError("peer_closed", host="example.com", detail="eof"),
                "peer_closed",
            ),
            (
                lambda: common.WebToolError("network_error", detail="Connection reset by peer"),
                "peer_closed",
            ),
        ],
    )
    def test_dns_tls_and_peer_failures_are_cached_with_a_clear_reason(
        self, monkeypatch, error_factory, reason
    ):
        local: list[tuple[str, dict]] = []
        monkeypatch.setattr(common, "server_fetch", server_fetch_fake([]))

        first = common.fetch_with_fallback(
            "https://example.com/x", transport=failing_local(local, error_factory), timeout=1, server_timeout=1
        )
        assert first.transport_cache == ""
        assert first.local_error["code"] == error_factory().code

        second = common.fetch_with_fallback(
            "https://example.com/y", transport=failing_local(local, error_factory), timeout=1, server_timeout=1
        )
        assert len(local) == 1
        assert second.transport_cache == common.LOCAL_FAILED
        assert common.server_source_fields(second)["degradation"] == {
            "local_failed": True,
            "reason": reason,
            "cached": True,
        }


class TestToolPayloads:
    def test_web_request_reports_degradation_then_the_cached_label(self, monkeypatch):
        local: list[tuple[str, dict]] = []
        monkeypatch.setattr(web, "fetch", failing_local(local))
        monkeypatch.setattr(common, "server_fetch", server_fetch_fake([], body="hello", content_type="text/plain"))

        first = json.loads(web.web_request_tool("https://example.com/a", timeout=1))
        assert first["source"] == "server_fetch"
        assert first["degradation"] == {
            "local_failed": True,
            "reason": "dns_error",
            "cached": False,
        }
        assert "transport_cache" not in first

        second = json.loads(web.web_request_tool("https://example.com/b", timeout=1))
        assert second["source"] == "server_fetch"
        assert second["transport_cache"] == "local_failed"
        assert second["degradation"] == {
            "local_failed": True,
            "reason": "dns_error",
            "cached": True,
        }
        assert len(local) == 1

    def test_web_parse_inherits_the_cached_skip(self, monkeypatch):
        local: list[tuple[str, dict]] = []
        monkeypatch.setattr(web, "fetch", failing_local(local))
        monkeypatch.setattr(
            common,
            "server_fetch",
            server_fetch_fake([], body=HTML_BODY, content_type="text/html; charset=utf-8"),
        )

        common.fetch_with_fallback("https://example.com/warm", transport=failing_local(local), timeout=1, server_timeout=1)
        parsed = json.loads(web.web_parse_tool(url="https://example.com/page"))
        assert parsed["source"] == "server_fetch"
        assert parsed["degradation"]["cached"] is True
        assert parsed["transport_cache"] == "local_failed"
        assert len(local) == 1

    def test_a_cached_host_reports_its_error_when_the_server_path_also_fails(self, monkeypatch):
        local: list[tuple[str, dict]] = []
        monkeypatch.setattr(web, "fetch", failing_local(local))
        monkeypatch.setattr(common, "server_fetch", server_fetch_fake([]))

        common.fetch_with_fallback(
            "https://example.com/warm",
            transport=failing_local(local),
            timeout=1,
            server_timeout=1,
        )
        monkeypatch.setattr(common, "server_fetch", lambda *args, **kwargs: None)

        started = time.monotonic()
        result = json.loads(web.web_parse_tool(url="https://example.com/page"))
        elapsed = time.monotonic() - started

        assert result["code"] == "dns_error"
        assert "example.com" in result["error"]
        assert len(local) == 1, "the cached host must not be probed locally again"
        assert elapsed < 1.0, "a cached failure must not pay another resolver timeout"

    def test_web_check_status_uses_the_cache_before_head(self, monkeypatch):
        head_calls: list[str] = []

        def head_must_not_run(url: str, **kwargs):
            head_calls.append(url)
            raise AssertionError("the cached host must skip the local HEAD")

        import tools.prism_web_tools as web_tools

        monkeypatch.setattr(web_tools, "fetch", head_must_not_run)
        monkeypatch.setattr(common, "server_fetch", server_fetch_fake([]))

        common.remember_local_transport_failure("https://example.com/", dns_error())
        result = json.loads(web.web_check_status_tool("https://example.com/"))

        assert head_calls == []
        assert result["ok"] is True
        assert result["source"] == "server_fetch"
        assert result["transport_cache"] == "local_failed"
        assert result["degradation"]["cached"] is True


class TestCrawl:
    def test_second_crawl_skips_the_probe_and_the_local_attempt(self, monkeypatch):
        probes: list[str] = []
        local: list[tuple[str, dict]] = []
        server: list[tuple[str, dict]] = []

        monkeypatch.setattr(common, "ensure_safe_url", lambda url: probes.append(url))
        monkeypatch.setattr(crawl, "fetch", failing_local(local))
        monkeypatch.setattr(common, "server_fetch", server_fetch_fake(server))

        first = json.loads(
            crawl.web_crawl_tool("https://example.com/", max_pages=1, max_depth=0, timeout=10, delay=0)
        )
        assert first["ok"] is True
        assert first["count"] == 1
        assert probes == ["https://example.com/"]
        assert len(local) == 1
        assert first["degradation"]["cached"] is False
        assert first["pages"][0]["degradation"]["cached"] is False

        second = json.loads(
            crawl.web_crawl_tool("https://example.com/", max_pages=1, max_depth=0, timeout=10, delay=0)
        )
        assert second["ok"] is True
        assert probes == ["https://example.com/"], "the cached host must skip the DNS probe"
        assert len(local) == 1, "the cached host must skip the local page attempt"
        assert second["transport_cache"] == "local_failed"
        assert second["degradation"] == {
            "local_failed": True,
            "reason": "dns_error",
            "cached": True,
        }
        assert second["pages"][0]["transport_cache"] == "local_failed"
        assert second["pages"][0]["degradation"]["cached"] is True

    def test_a_crawl_populates_the_cache_for_the_next_tool(self, monkeypatch):
        local: list[tuple[str, dict]] = []
        monkeypatch.setattr(common, "ensure_safe_url", lambda url: None)
        monkeypatch.setattr(crawl, "fetch", failing_local(local))
        monkeypatch.setattr(common, "server_fetch", server_fetch_fake([]))

        crawl.web_crawl_tool("https://example.com/", max_pages=1, max_depth=0, timeout=10, delay=0)
        entry = common.cached_local_failure("https://example.com/")

        assert entry is not None
        assert entry["reason"] == "dns_error"
        assert entry["code"] == "dns_error"
