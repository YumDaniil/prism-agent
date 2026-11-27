"""DNS failures are not SSRF verdicts: public hosts must not be labelled private."""

from __future__ import annotations

import json
import socket
from unittest.mock import patch

import pytest

from tools import url_safety


def test_public_host_verdict_is_ok():
    with patch("socket.getaddrinfo", return_value=[
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0))
    ]):
        assert url_safety.url_safety_verdict("https://example.com") == (True, "ok")


def test_private_host_verdict_is_private():
    with patch("socket.getaddrinfo", return_value=[
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.168.1.10", 0))
    ]):
        assert url_safety.url_safety_verdict("http://internal.example") == (False, "private")


def test_dns_failure_is_distinct_from_private(monkeypatch):
    for var in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
        monkeypatch.delenv(var, raising=False)
    with patch("socket.getaddrinfo", side_effect=socket.gaierror("temporary failure")):
        assert url_safety.url_safety_verdict("https://example.com") == (False, "dns_error")
        # is_safe_url keeps its fail-closed contract for direct callers.
        assert url_safety.is_safe_url("https://example.com") is False


def test_metadata_verdict_is_metadata():
    assert url_safety.url_safety_verdict("http://169.254.169.254/latest/") == (False, "metadata")


@pytest.mark.parametrize("url, expected", [
    ("https://example.com", True),
    ("https://sub.example.co.uk/path", True),
    ("http://intranet", False),
    ("http://printer.local", False),
    ("http://service.internal", False),
    ("http://192.168.1.10", False),
])
def test_is_public_dns_hostname(url, expected):
    assert url_safety.is_public_dns_hostname(url) is expected


class _Provider:
    name = "fake"
    display_name = "Fake"

    def supports_extract(self):
        return True


@pytest.mark.asyncio
async def test_web_extract_does_not_block_a_public_host_on_local_dns_failure(monkeypatch):
    from tools import web_tools

    seen: list[str] = []

    async def _verdict(url):
        return False, "dns_error"

    async def _extract(_provider, urls, _format):
        seen.extend(urls)
        return [{"url": url, "title": "Example", "content": "hello", "error": None} for url in urls]

    monkeypatch.setattr(web_tools, "async_url_safety_verdict", _verdict)
    monkeypatch.setattr(web_tools, "_get_extract_backend", lambda: "fake")
    monkeypatch.setattr(web_tools, "_ensure_web_plugins_loaded", lambda: None)
    monkeypatch.setattr(web_tools, "_resolve_extract_provider", lambda _backend: (_Provider(), None))
    monkeypatch.setattr(web_tools, "_extract_safe_urls", _extract)

    payload = json.loads(await web_tools.web_extract_tool(["https://example.com"]))

    assert seen == ["https://example.com"]
    assert payload["results"][0]["content"] == "hello"
    assert "Blocked" not in json.dumps(payload)


@pytest.mark.asyncio
async def test_web_extract_still_blocks_a_private_target(monkeypatch):
    from tools import web_tools

    async def _verdict(url):
        return False, "private"

    monkeypatch.setattr(web_tools, "async_url_safety_verdict", _verdict)
    monkeypatch.setattr(web_tools, "_get_extract_backend", lambda: "fake")
    monkeypatch.setattr(web_tools, "_ensure_web_plugins_loaded", lambda: None)

    payload = json.loads(await web_tools.web_extract_tool(["http://192.168.1.10/secret"]))

    assert "private or internal" in payload["results"][0]["error"]


@pytest.mark.asyncio
async def test_web_extract_keeps_a_local_name_fail_closed_on_dns_error(monkeypatch):
    from tools import web_tools

    async def _verdict(url):
        return False, "dns_error"

    monkeypatch.setattr(web_tools, "async_url_safety_verdict", _verdict)
    monkeypatch.setattr(web_tools, "_get_extract_backend", lambda: "fake")
    monkeypatch.setattr(web_tools, "_ensure_web_plugins_loaded", lambda: None)

    payload = json.loads(await web_tools.web_extract_tool(["http://intranet/secret"]))

    assert "could not be validated" in payload["results"][0]["error"]
