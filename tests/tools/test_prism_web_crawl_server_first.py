"""0.1.7.6 — one host-level local refusal per crawl, not one per page.

A filtering resolver or a broken trust store fails the same way for every URL
on a host.  The crawler used to pay that failure before every page, which made
a 3–5 page walk impossible inside a 40 s budget.  These tests pin the contract:

* the bounded probe is the only local DNS lookup of a server-backed walk;
* a failing local fetcher is tried once, then the whole walk is server-first;
* a DNS refusal also tells the server path to skip its own blocking local-DNS
  pre-flight, so the resolver timeout is not paid twice;
* every page still fits inside the wall-clock budget.
"""

from __future__ import annotations

import json
import time

import pytest

from tools import prism_web_common as common
from tools import prism_web_crawl as crawl
from tools.prism_web_common import Fetched

SERVER_FETCH = common.SERVER_FETCH


def payload(result: str) -> dict:
    value = json.loads(result)
    assert isinstance(value, dict)
    return value


def page_html(title: str, next_path: str | None) -> str:
    link = f"<a href='{next_path}'>next</a>" if next_path else ""
    return f"<html><head><title>{title}</title></head><body>{link}</body></html>"


def use_server(monkeypatch, *, pages: dict[str, str], calls: list | None = None):
    """Server transport returns *pages* keyed by requested URL."""

    def fake_server(url: str, **kwargs):
        if calls is not None:
            calls.append((url, kwargs))
        body = pages.get(url)
        if body is None:
            return None
        return Fetched(
            status=200,
            headers={"content-type": "text/html; charset=utf-8"},
            body=body.encode("utf-8"),
            final_url=url,
            transport=SERVER_FETCH,
            title=f"title:{url}",
        )

    monkeypatch.setattr(common, "server_fetch", fake_server)


def use_chain(monkeypatch, count: int, *, calls: list | None = None) -> list[str]:
    """A same-host chain /p1 -> /p2 -> ... served by the server path."""
    pages = {}
    urls = []
    for index in range(1, count + 1):
        url = f"https://site.test/p{index}"
        urls.append(url)
        pages[url] = page_html(f"P{index}", f"/p{index + 1}" if index < count else None)
    use_server(monkeypatch, pages=pages, calls=calls)
    return urls


@pytest.fixture(autouse=True)
def _allow_probe(monkeypatch):
    """The probe is a real DNS call; tests supply their own verdict."""
    monkeypatch.setattr(common, "ensure_safe_url", lambda url: None)


class TestStickyLocalRefusal:
    def test_a_slow_failing_local_fetcher_is_tried_exactly_once(self, monkeypatch):
        local_calls: list[str] = []
        server_calls: list[tuple[str, dict]] = []

        def slow_dns_failure(url: str, **kwargs):
            local_calls.append(url)
            time.sleep(0.3)
            raise common.WebToolError("dns_error", host="site.test", reason="blocked")

        monkeypatch.setattr(crawl, "fetch", slow_dns_failure)
        use_chain(monkeypatch, 4, calls=server_calls)

        started = time.monotonic()
        result = payload(
            crawl.web_crawl_tool(
                "https://site.test/p1", max_pages=3, max_depth=5, timeout=10, delay=0
            )
        )
        elapsed = time.monotonic() - started

        assert result["ok"] is True
        assert result["count"] == 3
        assert result["stopped_reason"] == "max_pages"
        assert local_calls == ["https://site.test/p1"], "pages 2 and 3 must not retry locally"
        assert [url for url, _ in server_calls] == [
            "https://site.test/p1",
            "https://site.test/p2",
            "https://site.test/p3",
        ]
        assert {page["source"] for page in result["pages"]} == {SERVER_FETCH}
        assert elapsed < 2.0

    @pytest.mark.parametrize(
        "code,kwargs",
        [
            ("network_error", {"detail": "SSL: CERTIFICATE_VERIFY_FAILED"}),
            ("tls_error", {"host": "site.test", "detail": "CERTIFICATE_VERIFY_FAILED"}),
        ],
    )
    def test_a_tls_refusal_also_covers_the_whole_walk(self, monkeypatch, code, kwargs):
        local_calls: list[str] = []

        def tls_failure(url: str, **_kwargs):
            local_calls.append(url)
            raise common.WebToolError(code, **kwargs)

        monkeypatch.setattr(crawl, "fetch", tls_failure)
        use_chain(monkeypatch, 3)

        result = payload(
            crawl.web_crawl_tool(
                "https://site.test/p1", max_pages=3, max_depth=5, timeout=10, delay=0
            )
        )

        assert result["ok"] is True
        assert result["count"] == 3
        assert local_calls == ["https://site.test/p1"]

    def test_the_dns_probe_is_the_only_local_lookup_of_the_walk(self, monkeypatch):
        probe_calls: list[str] = []

        def dns_probe(url: str) -> None:
            probe_calls.append(url)
            raise common.WebToolError("dns_error", host="site.test", reason="blocked")

        def local_fetch_must_not_run(url: str, **kwargs):
            raise AssertionError("the local fetcher ran after a confirmed DNS refusal")

        monkeypatch.setattr(common, "ensure_safe_url", dns_probe)
        monkeypatch.setattr(crawl, "fetch", local_fetch_must_not_run)
        use_chain(monkeypatch, 2)

        result = payload(
            crawl.web_crawl_tool(
                "https://site.test/p1", max_pages=2, max_depth=5, timeout=10, delay=0
            )
        )

        assert result["ok"] is True
        assert result["count"] == 2
        assert probe_calls == ["https://site.test/p1"], "the probe runs once per walk"
        assert {page["source"] for page in result["pages"]} == {SERVER_FETCH}


class TestProbeAndBudget:
    def test_a_stalled_probe_is_cut_at_three_seconds(self, monkeypatch):
        def stalled_probe(url: str) -> None:
            time.sleep(6.0)

        monkeypatch.setattr(common, "ensure_safe_url", stalled_probe)
        use_chain(monkeypatch, 1)

        started = time.monotonic()
        result = payload(
            crawl.web_crawl_tool(
                "https://site.test/p1", max_pages=1, max_depth=0, timeout=40, delay=0
            )
        )
        elapsed = time.monotonic() - started

        assert crawl.PROBE_TIMEOUT_CAP == 3.0
        assert 2.9 <= elapsed < 4.5, f"probe must be cut at 3 s, took {elapsed:.2f}s"
        assert result["ok"] is True
        assert result["count"] == 1

    def test_server_timeouts_never_exceed_the_remaining_budget(self, monkeypatch):
        timeouts: list[float] = []

        def local_failure(url: str, **kwargs):
            raise common.WebToolError("dns_error", host="site.test", reason="blocked")

        def slow_server(url: str, **kwargs):
            timeouts.append(float(kwargs["timeout"]))
            time.sleep(0.3)
            index = len(timeouts)
            body = page_html(f"S{index}", f"/p{index + 1}")
            return Fetched(
                status=200,
                headers={"content-type": "text/html"},
                body=body.encode("utf-8"),
                final_url=url,
                transport=SERVER_FETCH,
            )

        monkeypatch.setattr(crawl, "fetch", local_failure)
        monkeypatch.setattr(common, "server_fetch", slow_server)

        started = time.monotonic()
        result = payload(
            crawl.web_crawl_tool(
                "https://site.test/p1", max_pages=50, max_depth=5, timeout=2.0, delay=0
            )
        )
        elapsed = time.monotonic() - started

        assert timeouts, "the server path must be used"
        assert max(timeouts) <= 2.0
        assert timeouts[0] <= 2.0
        assert elapsed < 2.3, f"walk overran its 2 s budget: {elapsed:.2f}s"
        assert result["timed_out"] is True
        assert result["partial"] is True

    def test_budget_exhaustion_before_any_page_still_reports_crawl_timeout(self, monkeypatch):
        def stalled_probe(url: str) -> None:
            time.sleep(1.0)

        monkeypatch.setattr(common, "ensure_safe_url", stalled_probe)
        monkeypatch.setattr(common, "server_fetch", lambda *args, **kwargs: None)

        started = time.monotonic()
        result = payload(
            crawl.web_crawl_tool(
                "https://site.test/", max_pages=3, max_depth=1, timeout=1, delay=0
            )
        )
        elapsed = time.monotonic() - started

        assert result["code"] == "crawl_timeout"
        assert result["timed_out"] is True
        assert elapsed < 2.9


class TestServerMarkdownLinks:
    def test_markdown_server_pages_are_followed_within_the_host(self, monkeypatch):
        pages = {
            "https://site.test/": (
                "# Root\n\n[Nested](/p2)\n[Absolute](https://site.test/p3)\n"
                "[Other](https://other.test/x)\n![image](/pic.png)\n"
            ),
            "https://site.test/p2": "# Two\n\n<https://site.test/p3>\n",
            "https://site.test/p3": "# Three\n",
        }
        calls: list[str] = []

        def local_failure(url: str, **kwargs):
            raise common.WebToolError("dns_error", host="site.test", reason="blocked")

        def markdown_server(url: str, **kwargs):
            calls.append(url)
            body = pages.get(url)
            if body is None:
                return None
            return Fetched(
                status=200,
                headers={"content-type": "text/plain; charset=utf-8"},
                body=body.encode("utf-8"),
                final_url=url,
                transport=SERVER_FETCH,
                title=f"title:{url}",
            )

        monkeypatch.setattr(crawl, "fetch", local_failure)
        monkeypatch.setattr(common, "server_fetch", markdown_server)

        result = payload(
            crawl.web_crawl_tool(
                "https://site.test/", max_pages=3, max_depth=2, timeout=10, delay=0
            )
        )

        assert result["ok"] is True
        assert [page["url"] for page in result["pages"]] == [
            "https://site.test/",
            "https://site.test/p2",
            "https://site.test/p3",
        ]
        assert "https://other.test/x" not in calls
        assert "https://site.test/pic.png" not in calls


class TestServerDnsBypass:
    def test_a_dns_refusal_asks_the_server_path_to_skip_its_local_lookup(self, monkeypatch):
        captured: list[dict] = []

        def local_failure(url: str, **kwargs):
            raise common.WebToolError("dns_error", host="site.test", reason="blocked")

        def fake_server(url: str, **kwargs):
            captured.append(dict(kwargs))
            return Fetched(
                status=200,
                headers={"content-type": "text/html"},
                body=b"<html><head><title>Remote</title></head></html>",
                final_url=url,
                transport=SERVER_FETCH,
            )

        monkeypatch.setattr(crawl, "fetch", local_failure)
        monkeypatch.setattr(common, "server_fetch", fake_server)

        crawl.web_crawl_tool("https://site.test/", max_depth=0, timeout=10, delay=0)

        assert captured[0]["local_dns_unusable"] is True
        assert captured[0]["local_error"]["code"] == "dns_error"

    def test_a_tls_refusal_does_not_claim_the_dns_is_unusable(self, monkeypatch):
        captured: list[dict] = []

        def local_failure(url: str, **kwargs):
            raise common.WebToolError("network_error", detail="SSL: CERTIFICATE_VERIFY_FAILED")

        def fake_server(url: str, **kwargs):
            captured.append(dict(kwargs))
            return Fetched(
                status=200,
                headers={"content-type": "text/html"},
                body=b"<html><head><title>Remote</title></head></html>",
                final_url=url,
                transport=SERVER_FETCH,
            )

        monkeypatch.setattr(crawl, "fetch", local_failure)
        monkeypatch.setattr(common, "server_fetch", fake_server)

        crawl.web_crawl_tool("https://site.test/", max_depth=0, timeout=10, delay=0)

        assert captured[0]["local_dns_unusable"] is False


class TestServerFetchFastPath:
    def test_local_dns_unusable_uses_the_extract_entry_without_web_extract_tool(
        self, monkeypatch
    ):
        seen: list[str] = []

        async def fake_entry(url: str, **kwargs):
            seen.append(url)
            return {"url": url, "title": "Fast", "content": "<html>fast</html>"}

        async def web_extract_must_not_run(*args, **kwargs):
            raise AssertionError("web_extract_tool paid the blocking local DNS pre-flight")

        monkeypatch.setattr(common, "_extract_entry_without_local_dns", fake_entry)
        import tools.web_tools as web_tools

        monkeypatch.setattr(web_tools, "web_extract_tool", web_extract_must_not_run)

        started = time.monotonic()
        fetched = common.server_fetch(
            "https://site.test/page",
            timeout=5,
            format="html",
            local_error={"code": "dns_error", "message": "blocked"},
            local_dns_unusable=True,
        )
        elapsed = time.monotonic() - started

        assert fetched is not None
        assert fetched.from_server is True
        assert "fast" in fetched.text()
        assert seen == ["https://site.test/page"]
        assert elapsed < 1.0

    def test_the_fast_path_is_off_by_default(self, monkeypatch):
        calls: list[str] = []

        async def fake_entry(url: str, **kwargs):
            calls.append(url)
            return {"url": url, "title": "Fast", "content": "fast"}

        monkeypatch.setattr(common, "_extract_entry_without_local_dns", fake_entry)
        import tools.web_tools as web_tools

        async def slow_extract(*args, **kwargs):
            return json.dumps({"results": [{"url": "https://site.test/", "content": "slow"}]})

        monkeypatch.setattr(web_tools, "web_extract_tool", slow_extract)

        fetched = common.server_fetch("https://site.test/", timeout=5, format="html")

        assert fetched is not None
        assert calls == [], "the bypass must be opt-in"
        assert "slow" in fetched.text()

    def test_a_private_literal_never_takes_the_fast_path(self, monkeypatch):
        calls: list[str] = []

        async def fake_entry(url: str, **kwargs):
            calls.append(url)
            return None

        monkeypatch.setattr(common, "_extract_entry_without_local_dns", fake_entry)
        import tools.web_tools as web_tools

        async def slow_extract(*args, **kwargs):
            return json.dumps({"results": [{"url": "http://10.0.0.5/", "error": "blocked"}]})

        monkeypatch.setattr(web_tools, "web_extract_tool", slow_extract)

        fetched = common.server_fetch(
            "http://10.0.0.5/",
            timeout=5,
            format="html",
            local_error={"code": "dns_error", "message": "blocked"},
            local_dns_unusable=True,
        )

        assert fetched is None
        assert calls == [], "an IP literal is not a public DNS name"
