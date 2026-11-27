"""Bounded site crawler: same-domain walk, limits, titles and error paths.

All HTTP is served by an httpx MockTransport; no test reaches the network.
"""

from __future__ import annotations

import json
import time

import httpx
import pytest

from tools import prism_web_common as common
from tools import prism_web_crawl as crawl
from tools.prism_web_common import Fetched

_REAL_ENSURE_SAFE_URL = common.ensure_safe_url

ROOT_HTML = """<html><head><title>Root</title></head><body>
<a href="/a">A</a>
<a href="/b">B</a>
<a href="https://other.test/x">Other site</a>
<a href="mailto:someone@site.test">Mail</a>
<a href="/image.png">Image</a>
<a href="/a#section">A fragment</a>
<a href="/">Home</a>
<a href="https://www.site.test/w">WWW</a>
</body></html>"""

SITE: dict[str, tuple[int, str, str]] = {
    "/": (200, "text/html; charset=utf-8", ROOT_HTML),
    "/a": (200, "text/html", "<html><head><title>A page</title></head><body><a href='/a2'>A2</a><a href='/'>home</a></body></html>"),
    "/a2": (200, "text/html", "<html><head><title>A2</title></head></html>"),
    "/b": (404, "text/html", "<html><head><title>Missing</title></head></html>"),
    "/w": (200, "text/html", "<html><head><title>WWW page</title></head></html>"),
    "/image.png": (200, "image/png", ""),
}


def handler(request: httpx.Request) -> httpx.Response:
    entry = SITE.get(request.url.path)
    if entry is None:
        return httpx.Response(404, text="<html><title>404</title></html>", headers={"content-type": "text/html"})
    status, content_type, body = entry
    return httpx.Response(status, text=body, headers={"content-type": content_type})


@pytest.fixture(autouse=True)
def _allow_test_hosts(monkeypatch):
    """site.test is public by intent; the SSRF refusal is tested directly below."""
    monkeypatch.setattr(common, "ensure_safe_url", lambda url: None)
    monkeypatch.setattr(common, "build_client", _client_factory)


def _client_factory(**kwargs) -> httpx.Client:
    kwargs.pop("follow_redirects", None)
    return httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False)


def payload(result: str) -> dict:
    value = json.loads(result)
    assert isinstance(value, dict)
    return value


def crawl_site(**kwargs) -> dict:
    kwargs.setdefault("delay", 0)
    return payload(crawl.web_crawl_tool("https://site.test/", **kwargs))


class TestWalk:
    def test_returns_urls_and_titles(self):
        result = crawl_site(max_pages=10, max_depth=2)

        assert result["ok"] is True
        assert result["domain"] == "site.test"
        assert {page["title"] for page in result["pages"]} == {
            "Root", "A page", "WWW page", "A2",
        }
        assert all(page["url"].startswith("https://") for page in result["pages"])
        assert result["count"] == len(result["pages"])
        assert result["stopped_reason"] == "completed"

    def test_depth_is_recorded_for_every_page(self):
        result = crawl_site(max_depth=2)

        depths = {page["title"]: page["depth"] for page in result["pages"]}
        assert depths["Root"] == 0
        assert depths["A page"] == 1
        assert depths["A2"] == 2

    def test_other_domains_are_never_fetched(self):
        result = crawl_site(max_depth=2)

        assert all("other.test" not in page["url"] for page in result["pages"])
        assert result["skipped"]["other_domain"] >= 1

    def test_www_host_is_the_same_site(self):
        result = crawl_site(max_depth=1)

        assert any(page["title"] == "WWW page" for page in result["pages"])

    def test_fragments_and_trailing_slashes_do_not_duplicate(self):
        result = crawl_site(max_depth=2)
        urls = [page["url"] for page in result["pages"]]

        assert len(urls) == len(set(urls))
        assert sum(1 for url in urls if url.rstrip("/").endswith("/a")) == 1

    def test_binary_links_are_skipped(self):
        result = crawl_site(max_depth=1)

        assert all(not page["url"].endswith(".png") for page in result["pages"])
        assert result["skipped"]["not_crawlable"] >= 1

    def test_a_deeper_http_error_is_reported_without_failing_the_crawl(self):
        result = crawl_site(max_depth=1)

        assert result["ok"] is True
        assert result["issues"] == [
            {"url": "https://site.test/b", "code": "http_status", "status": 404}
        ]
        assert result["skipped"]["http_status"] == 1


class TestLimits:
    def test_max_pages_stops_the_walk(self):
        result = crawl_site(max_pages=1, max_depth=2)

        assert result["count"] == 1
        assert result["stopped_reason"] == "max_pages"
        assert result["attempted"] == 1

    def test_max_depth_zero_returns_only_the_start_page(self):
        result = crawl_site(max_depth=0)

        assert [page["url"] for page in result["pages"]] == ["https://site.test/"]
        assert result["stopped_reason"] == "completed"

    def test_max_depth_one_does_not_fetch_grandchildren(self):
        result = crawl_site(max_depth=1)

        assert "A2" not in {page["title"] for page in result["pages"]}
        assert "A page" in {page["title"] for page in result["pages"]}

    def test_limits_are_echoed(self):
        result = crawl_site(max_pages=3, max_depth=1, timeout=5, delay=0.5)

        assert result["limits"] == {"max_pages": 3, "max_depth": 1, "timeout": 5.0}

    def test_time_budget_stops_a_slow_site(self, monkeypatch):
        calls = {"n": 0}

        def slow_fetch(url: str, **kwargs) -> Fetched:
            calls["n"] += 1
            time.sleep(0.25)
            body = f"<html><head><title>P{calls['n']}</title></head><body><a href='/n{calls['n']}'>next</a></body></html>"
            return Fetched(
                status=200,
                headers={"content-type": "text/html"},
                body=body.encode(),
                final_url=url,
                elapsed_ms=250,
            )

        monkeypatch.setattr(crawl, "fetch", slow_fetch)
        started = time.monotonic()
        result = payload(
            crawl.web_crawl_tool("https://site.test/", max_pages=50, max_depth=5, timeout=1, delay=0)
        )
        elapsed = time.monotonic() - started

        assert result["ok"] is True
        assert result["stopped_reason"] == "time_limit"
        assert 1 <= result["count"] <= 5
        assert elapsed < 3

    def test_no_new_page_starts_with_less_than_two_seconds_left(self, monkeypatch):
        calls = {"n": 0}

        def slow_fetch(url: str, **kwargs) -> Fetched:
            calls["n"] += 1
            time.sleep(0.4)
            body = (
                f"<html><head><title>P{calls['n']}</title></head><body>"
                f"<a href='/n{calls['n']}'>next</a></body></html>"
            )
            return Fetched(
                status=200,
                headers={"content-type": "text/html"},
                body=body.encode(),
                final_url=url,
            )

        monkeypatch.setattr(crawl, "fetch", slow_fetch)
        started = time.monotonic()
        result = payload(
            crawl.web_crawl_tool(
                "https://site.test/", max_pages=50, max_depth=5, timeout=2, delay=0
            )
        )
        elapsed = time.monotonic() - started

        assert result["ok"] is True
        assert result["count"] == 1, "the 1.6 s left after page one is not a new page"
        assert result["stopped_reason"] == "time_limit"
        assert result["timed_out"] is True
        assert result["partial"] is True
        assert result["elapsed_ms"] >= 350
        assert abs(result["elapsed_ms"] / 1000 - elapsed) < 0.25

    def test_a_page_that_ignores_its_timeout_cannot_overrun_the_budget(self, monkeypatch):
        def stuck_fetch(url: str, **kwargs) -> Fetched:
            time.sleep(5)
            return Fetched(
                status=200,
                headers={"content-type": "text/html"},
                body=b"<html><head><title>Late</title></head></html>",
                final_url=url,
            )

        monkeypatch.setattr(crawl, "fetch", stuck_fetch)
        monkeypatch.setattr(common, "server_fetch", lambda *args, **kwargs: None)
        started = time.monotonic()
        result = payload(
            crawl.web_crawl_tool("https://site.test/", max_pages=3, max_depth=1, timeout=1, delay=0)
        )
        elapsed = time.monotonic() - started

        assert result["ok"] is False
        assert result["code"] == "crawl_timeout"
        assert result["timed_out"] is True
        assert result["partial"] is False
        assert result["elapsed_ms"] < 1500
        assert elapsed < 2.0

    def test_a_completed_walk_is_not_partial(self):
        result = crawl_site(max_pages=10, max_depth=2)

        assert result["timed_out"] is False
        assert result["partial"] is False

    def test_a_stalled_dns_probe_cannot_extend_the_budget(self, monkeypatch):
        def slow_safety(url: str) -> None:
            time.sleep(3)

        monkeypatch.setattr(common, "ensure_safe_url", slow_safety)
        monkeypatch.setattr(common, "server_fetch", lambda *args, **kwargs: None)
        started = time.monotonic()
        result = payload(
            crawl.web_crawl_tool("https://site.test/", max_depth=0, timeout=1, delay=0)
        )
        elapsed = time.monotonic() - started

        assert result["code"] == "crawl_timeout"
        assert result["timed_out"] is True
        assert result["elapsed_ms"] < 1500
        assert elapsed < 2.0

    @pytest.mark.parametrize(
        "kwargs,code",
        [
            ({"max_pages": 0}, "max_pages_invalid"),
            ({"max_pages": 51}, "max_pages_invalid"),
            ({"max_depth": -1}, "max_depth_invalid"),
            ({"max_depth": 6}, "max_depth_invalid"),
            ({"timeout": 0}, "timeout_invalid"),
            ({"timeout": 181}, "timeout_invalid"),
            ({"delay": -0.5}, "delay_invalid"),
            ({"delay": 6}, "delay_invalid"),
        ],
    )
    def test_invalid_limits_are_rejected(self, kwargs, code):
        result = crawl_site(**kwargs)

        assert result["ok"] is False
        assert result["code"] == code


class TestErrors:
    def test_start_page_http_error_is_fatal(self):
        result = payload(crawl.web_crawl_tool("https://site.test/b", delay=0))

        assert result["code"] == "http_status"
        assert result["status"] == 404

    def test_start_page_must_be_html(self):
        result = payload(crawl.web_crawl_tool("https://site.test/image.png", delay=0))

        assert result["code"] == "content_type_unsupported"
        assert "image/png" in result["error"]

    def test_empty_url(self):
        assert payload(crawl.web_crawl_tool("", delay=0))["code"] == "url_required"

    def test_non_http_scheme(self):
        assert payload(crawl.web_crawl_tool("ftp://site.test/", delay=0))["code"] == "url_scheme"

    def test_private_address_is_refused_by_the_ssrf_guard(self, monkeypatch):
        monkeypatch.setattr(common, "ensure_safe_url", _REAL_ENSURE_SAFE_URL)

        result = payload(crawl.web_crawl_tool("http://127.0.0.1/", delay=0))

        assert result["code"] == "url_private"
        assert "127.0.0.1" in result["error"]

    def test_redirect_to_private_is_revalidated(self, monkeypatch):
        def redirect_then_private(request: httpx.Request) -> httpx.Response:
            if request.url.host == "site.test":
                return httpx.Response(302, headers={"location": "http://127.0.0.1/secret"})
            return httpx.Response(200, text="<html><title>secret</title></html>")

        def selective(url: str) -> None:
            # site.test is a MockTransport-only host; the loopback hop is real input.
            if "127.0.0.1" in url:
                _REAL_ENSURE_SAFE_URL(url)

        monkeypatch.setattr(common, "ensure_safe_url", selective)

        def factory(**kwargs):
            kwargs.pop("follow_redirects", None)
            return httpx.Client(
                transport=httpx.MockTransport(redirect_then_private), follow_redirects=False
            )

        monkeypatch.setattr(common, "build_client", factory)

        result = payload(crawl.web_crawl_tool("https://site.test/", delay=0))

        assert result["code"] == "url_private"
        assert "secret" not in json.dumps(result, ensure_ascii=False)


# ── server fallback: two mocked transports ──────────────────────────────────

SERVER_SITE = {
    "https://site.test/": (
        "<html><head><title>Remote root</title></head><body>"
        "<a href='/a'>A</a><a href='/b'>B</a></body></html>"
    ),
    "https://site.test/a": (
        "<html><head><title>Remote A</title></head><body>"
        "<a href='/a2'>A2</a></body></html>"
    ),
    "https://site.test/b": "<html><head><title>Remote B</title></head></html>",
}


def use_failing_local(monkeypatch, calls: list[str] | None = None):
    """LOCAL transport: TLS/DNS-style connect failure."""

    def handler(request: httpx.Request) -> httpx.Response:
        if calls is not None:
            calls.append(str(request.url))
        raise httpx.ConnectError("SSL: CERTIFICATE_VERIFY_FAILED", request=request)

    def factory(**kwargs):
        kwargs.pop("follow_redirects", None)
        return httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False)

    monkeypatch.setattr(common, "build_client", factory)


def handler_ok(request: httpx.Request) -> httpx.Response:
    return handler(request)


def use_server_site(monkeypatch, site: dict[str, str] | None = None, calls: list[str] | None = None):
    """SERVER transport: the web_extract fallback seam returns real HTML."""

    pages = SERVER_SITE if site is None else site

    def fake_server(url: str, **kwargs):
        if calls is not None:
            calls.append(url)
        body = pages.get(url)
        if body is None:
            return None
        return Fetched(
            status=200,
            headers={"content-type": "text/html; charset=utf-8"},
            body=body.encode("utf-8"),
            final_url=url,
            transport=common.SERVER_FETCH,
        )

    monkeypatch.setattr(common, "server_fetch", fake_server)


class TestServerFallback:
    def test_local_dns_error_is_retried_through_the_server_path(self, monkeypatch):
        server_calls: list[str] = []

        def dns_failure(url: str, **kwargs):
            raise common.WebToolError(
                "dns_error", host="site.test", reason="локальный DNS не разрешает домен"
            )

        monkeypatch.setattr(crawl, "fetch", dns_failure)
        use_server_site(monkeypatch, calls=server_calls)

        result = crawl_site(max_depth=0)

        assert result["ok"] is True
        assert result["source"] == "server_fetch"
        assert result["pages"][0]["source"] == "server_fetch"
        assert result["pages"][0]["title"] == "Remote root"
        assert server_calls == ["https://site.test/"]

    def test_local_tls_failure_is_retried_through_the_server_path(self, monkeypatch):
        local_calls: list[str] = []
        server_calls: list[str] = []
        use_failing_local(monkeypatch, local_calls)
        use_server_site(monkeypatch, calls=server_calls)

        result = crawl_site(max_pages=10, max_depth=1)

        assert result["ok"] is True
        assert result["source"] == "server_fetch"
        assert result["server_fetch_pages"] == 3
        assert {page["title"] for page in result["pages"]} == {
            "Remote root", "Remote A", "Remote B",
        }
        assert {page["source"] for page in result["pages"]} == {"server_fetch"}
        assert local_calls == ["https://site.test/"], (
            "one host-level TLS refusal covers the whole walk; pages 2..N must not retry locally"
        )
        assert len(server_calls) == 3, "each failed page falls back exactly once"

    def test_depth_limit_still_applies_to_server_pages(self, monkeypatch):
        use_failing_local(monkeypatch)
        use_server_site(monkeypatch)

        result = crawl_site(max_depth=0)

        assert [page["title"] for page in result["pages"]] == ["Remote root"]
        assert result["source"] == "server_fetch"
        assert result["stopped_reason"] == "completed"

    def test_time_budget_stops_a_server_backed_walk(self, monkeypatch):
        use_failing_local(monkeypatch)
        counter = {"n": 0}

        def slow_server(url: str, **kwargs):
            counter["n"] += 1
            time.sleep(0.25)
            body = (
                f"<html><head><title>S{counter['n']}</title></head><body>"
                f"<a href='/n{counter['n'] + 1}'>next</a></body></html>"
            )
            return Fetched(
                status=200,
                headers={"content-type": "text/html"},
                body=body.encode("utf-8"),
                final_url=url,
                transport=common.SERVER_FETCH,
            )

        monkeypatch.setattr(common, "server_fetch", slow_server)
        started = time.monotonic()
        result = payload(
            crawl.web_crawl_tool(
                "https://site.test/", max_pages=50, max_depth=5, timeout=1, delay=0
            )
        )
        elapsed = time.monotonic() - started

        assert result["ok"] is True
        assert result["source"] == "server_fetch"
        assert result["stopped_reason"] == "time_limit"
        assert 1 <= result["count"] < 50
        assert elapsed < 4

    def test_page_limit_stops_a_server_backed_walk(self, monkeypatch):
        use_failing_local(monkeypatch)
        use_server_site(monkeypatch)

        result = crawl_site(max_pages=1, max_depth=2)

        assert result["count"] == 1
        assert result["count"] <= result["limits"]["max_pages"]
        assert result["stopped_reason"] == "max_pages"

    def test_server_retry_is_clamped_to_the_remaining_budget(self, monkeypatch):
        server_timeouts: list[float] = []

        def local_failure(url: str, **kwargs):
            raise common.WebToolError(
                "network_error", detail="SSL: CERTIFICATE_VERIFY_FAILED"
            )

        def slow_server(url: str, **kwargs):
            server_timeouts.append(float(kwargs["timeout"]))
            time.sleep(0.3)
            body = (
                f"<html><head><title>S{len(server_timeouts)}</title></head><body>"
                f"<a href='/n{len(server_timeouts)}'>next</a></body></html>"
            )
            return Fetched(
                status=200,
                headers={"content-type": "text/html"},
                body=body.encode("utf-8"),
                final_url=url,
                transport=common.SERVER_FETCH,
            )

        monkeypatch.setattr(crawl, "fetch", local_failure)
        monkeypatch.setattr(common, "server_fetch", slow_server)
        started = time.monotonic()
        result = payload(
            crawl.web_crawl_tool(
                "https://site.test/", max_pages=50, max_depth=5, timeout=2.5, delay=0
            )
        )
        elapsed = time.monotonic() - started

        assert result["ok"] is True
        assert result["source"] == "server_fetch"
        assert server_timeouts, "the local TLS failure must reach the server path"
        assert max(server_timeouts) <= 2.5
        assert result["timed_out"] is True
        assert result["partial"] is True
        assert elapsed < 2.5

    def test_mixed_walk_labels_each_page_and_the_result(self, monkeypatch):
        local_calls: list[str] = []
        server_calls: list[str] = []

        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/a":
                local_calls.append(str(request.url))
                raise httpx.ConnectError("Name or service not known", request=request)
            return handler_ok(request)

        def factory(**kwargs):
            kwargs.pop("follow_redirects", None)
            return httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False)

        monkeypatch.setattr(common, "build_client", factory)
        use_server_site(
            monkeypatch,
            site={
                "https://site.test/a": "<html><head><title>Remote A</title></head></html>",
                "https://site.test/b": "<html><head><title>Remote B</title></head></html>",
                "https://www.site.test/w": "<html><head><title>Remote W</title></head></html>",
            },
            calls=server_calls,
        )

        result = crawl_site(max_depth=1)

        sources = {page["title"]: page["source"] for page in result["pages"]}
        assert sources["Root"] == "local"
        assert sources["Remote A"] == "server_fetch"
        assert sources["Remote B"] == "server_fetch"
        assert result["source"] == "server_fetch"
        assert result["server_fetch_pages"] == 3
        # The DNS refusal on /a is host-level: the queued pages after it go
        # straight to the server path instead of paying the local failure again.
        assert local_calls == ["https://site.test/a"]
        assert server_calls == [
            "https://site.test/a", "https://site.test/b", "https://www.site.test/w",
        ]

    def test_a_real_404_is_not_masked_by_the_server_path(self, monkeypatch):
        server_calls: list[str] = []
        use_server_site(monkeypatch, calls=server_calls)

        result = crawl_site(max_depth=1)

        assert result["issues"] == [
            {"url": "https://site.test/b", "code": "http_status", "status": 404}
        ]
        assert "https://site.test/b" not in server_calls
        assert result["source"] == "local"

    def test_when_the_server_path_also_fails_the_original_error_survives(self, monkeypatch):
        use_failing_local(monkeypatch)
        monkeypatch.setattr(common, "server_fetch", lambda *args, **kwargs: None)

        result = payload(crawl.web_crawl_tool("https://site.test/", delay=0))

        assert result["code"] == "network_error"
        assert "CERTIFICATE_VERIFY_FAILED" in result["error"]

    def test_local_only_walk_reports_local_source(self):
        result = crawl_site(max_depth=1)

        assert result["source"] == "local"
        assert all(page["source"] == "local" for page in result["pages"])
        assert "server_fetch_pages" not in result
