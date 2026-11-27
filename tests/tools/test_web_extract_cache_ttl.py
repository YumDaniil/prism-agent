"""web_extract cache freshness: 5-minute default, TTL invalidation, and bypass.

These tests exercise the cache directly and through ``_extract_safe_urls`` so a
regression in the wiring (not just the helper) fails here.
"""

from __future__ import annotations

import asyncio
import json
import time

import pytest

import tools.web_result_cache as wrc
from tools import web_tools_extract as we
from tools.web_result_cache import (
    extract_cache_get,
    extract_cache_put,
    entry_ttl_seconds,
    ttl_seconds,
)


@pytest.fixture(autouse=True)
def _isolated_cache(tmp_path, monkeypatch):
    cache_dir = tmp_path / "cache" / "web"
    cache_dir.mkdir(parents=True)
    monkeypatch.setattr(wrc, "_cache_dir", lambda: cache_dir)
    monkeypatch.setattr(wrc, "_web_config", lambda: {})
    yield cache_dir


class _Provider:
    name = "fake"
    display_name = "Fake"

    def __init__(self) -> None:
        self.calls: list[list[str]] = []

    def supports_extract(self) -> bool:
        return True

    async def extract(self, urls, **kwargs):
        self.calls.append(list(urls))
        return [
            {"url": url, "title": "T", "content": f"body-{len(self.calls)}-{url}", "error": None}
            for url in urls
        ]


def test_default_extract_ttl_is_five_minutes(monkeypatch):
    monkeypatch.setattr(wrc, "_web_config", lambda: {})
    assert ttl_seconds() == 300.0
    assert entry_ttl_seconds("https://example.com/static") == 300.0


def test_dynamic_query_url_cannot_live_a_day(monkeypatch):
    monkeypatch.setattr(wrc, "_web_config", lambda: {"cache_ttl_minutes": 1440})
    assert ttl_seconds("https://example.com/static") == 1440 * 60
    assert ttl_seconds("https://example.com/feed?page=2") == 300.0
    assert entry_ttl_seconds("https://example.com/feed?page=2") == 300.0


def test_query_string_change_is_a_different_cache_key(_isolated_cache):
    extract_cache_put("https://example.com/list?page=1", "page one")
    assert extract_cache_get("https://example.com/list?page=1")["content"] == "page one"
    assert extract_cache_get("https://example.com/list?page=2") is None


def test_cachebust_bypasses_a_fresh_entry(_isolated_cache):
    extract_cache_put("https://example.com/live", "old")
    assert extract_cache_get("https://example.com/live") is not None
    assert extract_cache_get("https://example.com/live", cachebust=True) is None
    extract_cache_put("https://example.com/live", "new")
    assert extract_cache_get("https://example.com/live")["content"] == "new"


@pytest.mark.parametrize("header", ["no-cache", "no-store", "max-age=0"])
def test_cache_control_bypasses_a_fresh_entry(header, _isolated_cache):
    extract_cache_put("https://example.com/live", "old")
    assert extract_cache_get("https://example.com/live", cache_control=header) is None


def test_no_store_never_writes(_isolated_cache):
    extract_cache_put("https://example.com/secret", "payload", cache_control="no-store")
    assert extract_cache_get("https://example.com/secret") is None
    assert not (_isolated_cache / wrc._INDEX_FILENAME).exists()


def test_expired_entry_is_invalidated_and_removed(_isolated_cache, monkeypatch):
    extract_cache_put("https://example.com/old", "old")
    key = wrc._url_digest("https://example.com/old", None, "")
    index = json.loads((_isolated_cache / wrc._INDEX_FILENAME).read_text())
    file_path = index[key]["file"]

    real_time = time.time
    monkeypatch.setattr(time, "time", lambda: real_time() + 301)
    assert extract_cache_get("https://example.com/old") is None

    saved = json.loads((_isolated_cache / wrc._INDEX_FILENAME).read_text())
    assert key not in saved, "an expired entry must be invalidated, not just hidden"
    assert not __import__("pathlib").Path(file_path).exists()


def test_max_age_shortens_this_entry_only(_isolated_cache, monkeypatch):
    extract_cache_put("https://example.com/short", "short", cache_control="max-age=30")
    key = wrc._url_digest("https://example.com/short", None, "")
    entry = json.loads((_isolated_cache / wrc._INDEX_FILENAME).read_text())[key]
    assert entry["ttl_seconds"] == 30.0

    real_time = time.time
    monkeypatch.setattr(time, "time", lambda: real_time() + 31)
    assert extract_cache_get("https://example.com/short") is None


def test_dispatch_reuses_cache_then_honors_cachebust(monkeypatch):
    provider = _Provider()
    monkeypatch.setattr(we, "check_website_access", None, raising=False)

    first = asyncio.run(we._extract_safe_urls(provider, ["https://example.com/x"], "markdown"))
    second = asyncio.run(we._extract_safe_urls(provider, ["https://example.com/x"], "markdown"))
    third = asyncio.run(
        we._extract_safe_urls(provider, ["https://example.com/x"], "markdown", cachebust=True)
    )

    assert len(provider.calls) == 2, "a normal repeat is a cache hit; cachebust forces a refetch"
    assert first[0]["content"].startswith("body-1")
    assert second[0]["content"] == first[0]["content"]
    assert third[0]["content"].startswith("body-2")


def test_dispatch_no_cache_header_forces_refetch(monkeypatch):
    provider = _Provider()
    asyncio.run(we._extract_safe_urls(provider, ["https://example.com/y"], "markdown"))
    asyncio.run(
        we._extract_safe_urls(
            provider, ["https://example.com/y"], "markdown", cache_control="no-cache"
        )
    )
    assert len(provider.calls) == 2


def test_web_extract_tool_forwards_cache_controls(monkeypatch):
    """The public tool must pass cachebust/cache_control into the cache-aware dispatcher."""
    from tools import web_tools

    provider = _Provider()

    async def _verdict(_url):
        return True, "ok"

    def _resolve(_backend):
        return provider, None

    monkeypatch.setattr(web_tools, "async_url_safety_verdict", _verdict)
    monkeypatch.setattr(web_tools, "_get_extract_backend", lambda: "fake")
    monkeypatch.setattr(web_tools, "_ensure_web_plugins_loaded", lambda: None)
    monkeypatch.setattr(web_tools, "_resolve_extract_provider", _resolve)

    async def _run():
        first = json.loads(await web_tools.web_extract_tool(["https://example.com/tool"]))
        second = json.loads(await web_tools.web_extract_tool(["https://example.com/tool"]))
        third = json.loads(
            await web_tools.web_extract_tool(["https://example.com/tool"], cachebust=True)
        )
        fourth = json.loads(
            await web_tools.web_extract_tool(["https://example.com/tool"], cache_control="no-cache")
        )
        return first, second, third, fourth

    first, second, third, fourth = asyncio.run(_run())
    assert len(provider.calls) == 3
    assert second["results"][0]["content"] == first["results"][0]["content"]
    assert third["results"][0]["content"].startswith("body-2")
    assert fourth["results"][0]["content"].startswith("body-3")
