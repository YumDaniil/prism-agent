"""web_extract must report DNS/empty-backend failures instead of a blank success."""

from __future__ import annotations

import json
import logging

import pytest

from tools import web_tools_extract as wte

KEENABLE_STYLE_ERROR = (
    'Keyless Keenable extract failed: HTTP 502: {"error":"Bad gateway","message":'
    '"The target page could not be reached by the fetcher (upstream fetch failed). '
    'This may be transient — retrying is reasonable.","type":"target_error","code":"target_unr'
)


class _Provider:
    name = "fake"
    display_name = "Fake"

    def supports_extract(self) -> bool:
        return True


def _wire(monkeypatch, web_tools, *, entries, verdict=(False, "dns_error")):
    async def _verdict(_url):
        return verdict

    async def _extract(_provider, urls, _format):
        return [entries(url) for url in urls]

    monkeypatch.setattr(web_tools, "async_url_safety_verdict", _verdict)
    monkeypatch.setattr(web_tools, "_get_extract_backend", lambda: "fake")
    monkeypatch.setattr(web_tools, "_ensure_web_plugins_loaded", lambda: None)
    monkeypatch.setattr(web_tools, "_resolve_extract_provider", lambda _backend: (_Provider(), None))
    monkeypatch.setattr(web_tools, "_extract_safe_urls", _extract)


@pytest.mark.asyncio
async def test_unresolvable_domain_with_empty_backend_entry_is_an_error(monkeypatch):
    from tools import web_tools

    _wire(
        monkeypatch,
        web_tools,
        entries=lambda url: {"url": url, "title": "", "content": "", "error": None},
    )

    payload = json.loads(
        await web_tools.web_extract_tool(["https://definitely-does-not-exist.invalid/page"])
    )

    assert len(payload["results"]) == 1
    error = payload["results"][0]["error"]
    assert error
    assert "resolve" in error.lower() or "dns" in error.lower()
    assert payload["results"][0]["content"] == ""


@pytest.mark.asyncio
async def test_provider_returning_no_entry_still_yields_a_per_url_error(monkeypatch):
    from tools import web_tools

    _wire(monkeypatch, web_tools, entries=lambda _url: None, verdict=(True, "ok"))

    async def _empty(_provider, urls, _format):
        return []

    monkeypatch.setattr(web_tools, "_extract_safe_urls", _empty)

    payload = json.loads(await web_tools.web_extract_tool(["https://definitely-does-not-exist.invalid/"]))

    assert len(payload["results"]) == 1
    assert payload["results"][0]["error"]
    assert "no result" in payload["results"][0]["error"].lower()


@pytest.mark.asyncio
async def test_real_content_is_still_returned_after_a_local_dns_failure(monkeypatch):
    from tools import web_tools

    _wire(
        monkeypatch,
        web_tools,
        entries=lambda url: {"url": url, "title": "Example", "content": "hello", "error": None},
    )

    payload = json.loads(await web_tools.web_extract_tool(["https://example.com/"]))

    assert payload["results"][0]["content"] == "hello"
    assert not payload["results"][0]["error"]


# ── user-facing error text: no provider names / key hints / cut codes ───────

def _entry_error(url: str, error: str) -> dict:
    return {"url": url, "title": "", "content": "", "error": error}


@pytest.mark.asyncio
async def test_nxdomain_error_is_clean_and_says_retrying_will_not_help(monkeypatch, caplog):
    from tools import web_tools

    _wire(monkeypatch, web_tools, entries=lambda url: _entry_error(url, KEENABLE_STYLE_ERROR))
    monkeypatch.setattr(wte, "classify_dns_failure", lambda host: "nxdomain")

    with caplog.at_level(logging.DEBUG, logger="tools.web_tools"):
        payload = json.loads(
            await web_tools.web_extract_tool(["https://no-such-host.invalid/page"])
        )

    error = payload["results"][0]["error"]
    assert "не существует" in error.lower()
    assert "повтор" in error.lower() and "не поможет" in error.lower()
    assert "dns" in error.lower()
    for leak in ("keenable", "firecrawl", "api_key", "retrying is reasonable", "target_unr", "{", "…"):
        assert leak not in error.lower()
    # The raw provider text is still available to support in the debug log.
    assert "target_unr" in caplog.text
    assert "Keenable" in caplog.text


@pytest.mark.asyncio
async def test_unresolved_dns_is_not_reported_as_a_missing_domain(monkeypatch):
    from tools import web_tools

    _wire(monkeypatch, web_tools, entries=lambda url: _entry_error(url, KEENABLE_STYLE_ERROR))
    monkeypatch.setattr(wte, "classify_dns_failure", lambda host: "unresolved")

    payload = json.loads(await web_tools.web_extract_tool(["https://filtered.example/page"]))

    error = payload["results"][0]["error"].lower()
    assert "не удалось разрешить домен" in error
    assert "не существует" not in error
    assert "keenable" not in error and "api_key" not in error


@pytest.mark.asyncio
async def test_temporary_upstream_failure_keeps_retry_advice_but_hides_provider(monkeypatch, caplog):
    from tools import web_tools

    _wire(
        monkeypatch,
        web_tools,
        entries=lambda url: _entry_error(url, KEENABLE_STYLE_ERROR),
        verdict=(True, "ok"),
    )

    with caplog.at_level(logging.DEBUG, logger="tools.web_tools"):
        payload = json.loads(await web_tools.web_extract_tool(["https://example.com/temporary"]))

    error = payload["results"][0]["error"]
    assert "временный сбой" in error.lower()
    assert "keenable" not in error.lower()
    assert "api_key" not in error.lower()
    assert "target_unr" not in error.lower()
    assert "…" not in error
    assert "target_unr" in caplog.text


@pytest.mark.asyncio
async def test_a_clean_provider_message_is_not_rewritten(monkeypatch):
    from tools import web_tools

    _wire(
        monkeypatch,
        web_tools,
        entries=lambda url: _entry_error(url, "Page not found or unavailable."),
        verdict=(True, "ok"),
    )

    payload = json.loads(await web_tools.web_extract_tool(["https://example.com/missing"]))

    assert payload["results"][0]["error"] == "Page not found or unavailable."


@pytest.mark.asyncio
async def test_unexpected_exception_text_does_not_reach_the_model(monkeypatch, caplog):
    from tools import web_tools

    _wire(monkeypatch, web_tools, entries=lambda url: {"url": url, "content": "x", "error": None})

    async def boom(_provider, urls, _format):
        raise RuntimeError("provider keenable rejected KEENABLE_API_KEY")

    monkeypatch.setattr(web_tools, "_extract_safe_urls", boom)

    with caplog.at_level(logging.DEBUG, logger="tools.web_tools"):
        payload = json.loads(await web_tools.web_extract_tool(["https://example.com/x"]))

    text = json.dumps(payload, ensure_ascii=False).lower()
    assert "keenable" not in text
    assert "api_key" not in text
    assert "повторите позже" in text
    assert "KEENABLE_API_KEY" in caplog.text
