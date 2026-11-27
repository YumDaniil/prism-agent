"""0.1.6.13 web_monitor: local snapshots, diff reporting and URL-store limits."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from tools import prism_web_monitor as monitor
from tools.prism_web_common import Fetched, WebToolError
from tools.prism_web_common import ensure_safe_url as real_ensure_safe_url


class FakeTimeout(Exception):
    pass


class FakeRequestError(Exception):
    pass


class FakeInvalidURL(Exception):
    pass


class FakeResponse:
    def __init__(
        self,
        text: str = "",
        *,
        status: int = 200,
        content_type: str = "text/html; charset=utf-8",
        url: str = "https://example.com/",
        location: str | None = None,
    ) -> None:
        self.text = text
        self.content = text.encode("utf-8")
        self.status_code = status
        self.headers = {"content-type": content_type}
        if location:
            self.headers["location"] = location
        self.url = url


class FakeClient:
    routes: dict[str, Any] = {}
    requests: list[str] = []

    def __init__(self, **kwargs: Any) -> None:
        self.kwargs = kwargs

    def __enter__(self) -> "FakeClient":
        return self

    def __exit__(self, *exc_info: Any) -> bool:
        return False

    def get(self, url: str) -> FakeResponse:
        type(self).requests.append(url)
        route = type(self).routes.get(url)
        if route is None:
            return FakeResponse("not found", status=404, url=url)
        if isinstance(route, BaseException):
            raise route
        if callable(route):
            return route()
        return route


def payload(result: str) -> dict[str, Any]:
    value = json.loads(result)
    assert isinstance(value, dict)
    return value


def page(title: str, *paragraphs: str) -> str:
    body = "".join(f"<p>{text}</p>" for text in paragraphs)
    return f"<html><head><title>{title}</title></head><body>{body}</body></html>"


@pytest.fixture(autouse=True)
def monitor_env(monkeypatch, tmp_path):
    store = tmp_path / "snapshots.json"
    monkeypatch.setenv("PRISM_WEB_MONITOR_STORE", str(store))
    monkeypatch.delenv("PRISM_WEB_MONITOR_MAX_URLS", raising=False)
    monkeypatch.setattr(monitor, "ensure_safe_url", lambda url: None)
    FakeClient.routes = {}
    FakeClient.requests = []
    monkeypatch.setattr(
        monitor,
        "httpx",
        SimpleNamespace(
            Client=FakeClient,
            TimeoutException=FakeTimeout,
            RequestError=FakeRequestError,
            InvalidURL=FakeInvalidURL,
        ),
    )
    return store


def route(url: str, text: str, **kwargs: Any) -> None:
    FakeClient.routes[url] = FakeResponse(text, url=url, **kwargs)


# ── snapshots and comparison ────────────────────────────────────────────────


class TestCheck:
    def test_first_check_creates_a_baseline(self, monitor_env):
        route("https://example.com/", page("Title", "Alpha", "Beta"))

        result = payload(monitor.web_monitor_tool("check", url="https://example.com/"))

        assert result["ok"] is True
        assert result["baseline"] is True
        assert result["changed"] is False
        assert result["title"] == "Title"
        assert result["changes"] == {"added": [], "removed": [], "changed": []}
        stored = json.loads(monitor_env.read_text(encoding="utf-8"))
        record = stored["urls"]["https://example.com/"]
        assert record["title"] == "Title"
        assert record["text"] == "Alpha\nBeta"
        assert record["hash"] == hashlib.sha256(record["text"].encode()).hexdigest()
        assert record["checked_at"]

    def test_unchanged_page_reports_no_difference(self):
        route("https://example.com/", page("Title", "Alpha", "Beta"))
        monitor.web_monitor_tool("check", url="https://example.com/")

        result = payload(monitor.web_monitor_tool("check", url="https://example.com/"))

        assert result["baseline"] is False
        assert result["changed"] is False
        assert result["hash_changed"] is False
        assert result["counts"] == {"added": 0, "removed": 0, "changed": 0}

    def test_added_removed_and_changed_lines_are_reported(self):
        route("https://example.com/", page("Title", "Alpha", "Beta", "Gamma", "Keep"))
        monitor.web_monitor_tool("check", url="https://example.com/")
        route(
            "https://example.com/",
            page("Title", "Alpha", "Beta changed", "Keep", "Delta"),
        )

        result = payload(monitor.web_monitor_tool("check", url="https://example.com/"))

        assert result["changed"] is True
        assert result["counts"] == {"added": 1, "removed": 1, "changed": 1}
        assert result["changes"]["added"] == ["Delta"]
        assert result["changes"]["removed"] == ["Gamma"]
        assert result["changes"]["changed"] == [
            {"before": "Beta", "after": "Beta changed"}
        ]

    def test_only_the_title_change_is_reported_as_changed(self):
        route("https://example.com/", page("First", "Alpha"))
        monitor.web_monitor_tool("check", url="https://example.com/")
        route("https://example.com/", page("Second", "Alpha"))

        result = payload(monitor.web_monitor_tool("check", url="https://example.com/"))

        assert result["changed"] is True
        assert result["title_changed"] is True
        assert result["counts"] == {"added": 0, "removed": 0, "changed": 0}
        assert "заголовок" in result["note"]

    def test_html_scripts_and_styles_are_not_stored(self):
        route(
            "https://example.com/",
            "<html><head><title>T</title><style>x</style></head><body>"
            "<script>secret()</script><p>Visible</p></body></html>",
        )

        result = payload(monitor.web_monitor_tool("check", url="https://example.com/"))

        assert result["baseline"] is True
        stored = json.loads(monitor.store_path().read_text(encoding="utf-8"))
        text = stored["urls"]["https://example.com/"]["text"]
        assert "secret" not in text
        assert "Visible" in text

    def test_empty_page_is_not_saved(self):
        route("https://example.com/", "<html><body><script>x</script></body></html>")

        result = payload(monitor.web_monitor_tool("check", url="https://example.com/"))

        assert result["code"] == "empty_page"
        assert not monitor.store_path().exists()

    def test_body_is_truncated_at_the_byte_cap(self, monkeypatch):
        monkeypatch.setattr(monitor, "MAX_BYTES", 10)
        route("https://example.com/", "0123456789ABCDEF")

        result = payload(monitor.web_monitor_tool("check", url="https://example.com/"))

        assert result["truncated"] is True
        assert result["hash"] == monitor.text_hash(["0123456789"])


# ── store lifecycle ─────────────────────────────────────────────────────────


class TestStore:
    def test_least_recently_checked_url_is_evicted(self, monkeypatch):
        monkeypatch.setenv("PRISM_WEB_MONITOR_MAX_URLS", "2")
        for host in ("a", "b"):
            route(f"https://{host}.example/page", page("T", host))
            monitor.web_monitor_tool("check", url=f"https://{host}.example/page")
        route("https://c.example/page", page("T", "c"))
        result = payload(
            monitor.web_monitor_tool("check", url="https://c.example/page")
        )

        assert result["max_urls"] == 2
        assert result["stored_urls"] == 2
        assert result["evicted"] == ["https://a.example/page"]
        stored = json.loads(monitor.store_path().read_text(encoding="utf-8"))
        assert set(stored["urls"]) == {
            "https://b.example/page",
            "https://c.example/page",
        }

    def test_list_returns_stored_urls(self):
        route("https://a.example/page", page("A", "one"))
        route("https://b.example/page", page("B", "two"))
        monitor.web_monitor_tool("check", url="https://a.example/page")
        monitor.web_monitor_tool("check", url="https://b.example/page")

        result = payload(monitor.web_monitor_tool("list"))

        assert result["ok"] is True
        assert result["count"] == 2
        assert {item["url"] for item in result["urls"]} == {
            "https://a.example/page",
            "https://b.example/page",
        }
        assert all(item["hash"] for item in result["urls"])

    def test_forget_removes_one_url(self):
        route("https://a.example/page", page("A", "one"))
        monitor.web_monitor_tool("check", url="https://a.example/page")

        result = payload(
            monitor.web_monitor_tool("forget", url="https://a.example/page")
        )

        assert result["removed"] is True
        assert result["stored_urls"] == 0
        assert payload(monitor.web_monitor_tool("list"))["count"] == 0

    def test_forget_unknown_url_is_reported(self):
        result = payload(
            monitor.web_monitor_tool("forget", url="https://missing.example/")
        )

        assert result["code"] == "forget_not_found"

    def test_corrupted_store_is_reported_not_overwritten(self, monitor_env):
        monitor_env.write_text("{not json", encoding="utf-8")

        result = payload(monitor.web_monitor_tool("check", url="https://example.com/"))

        assert result["code"] == "store_corrupted"
        assert str(monitor_env) in result["error"]
        assert monitor_env.read_text(encoding="utf-8") == "{not json"
        assert not FakeClient.requests

    def test_url_is_required(self):
        assert payload(monitor.web_monitor_tool("check"))["code"] == "url_required"

    def test_unknown_action_is_reported(self):
        assert payload(monitor.web_monitor_tool("watch"))["code"] == "action_invalid"

    def test_non_http_scheme_is_refused(self):
        result = payload(monitor.web_monitor_tool("check", url="ftp://example.com/file"))

        assert result["code"] == "url_scheme"
        assert not FakeClient.requests


# ── fetch failures ──────────────────────────────────────────────────────────


class TestFetchFailures:
    def test_http_error_does_not_overwrite_the_previous_snapshot(self):
        route("https://example.com/", page("Title", "Alpha"))
        first = payload(monitor.web_monitor_tool("check", url="https://example.com/"))
        route("https://example.com/", page("Title", "Beta"), status=404)

        result = payload(monitor.web_monitor_tool("check", url="https://example.com/"))

        assert result["code"] == "http_error"
        stored = json.loads(monitor.store_path().read_text(encoding="utf-8"))
        assert stored["urls"]["https://example.com/"]["hash"] == first["hash"]

    def test_binary_content_is_refused(self):
        route(
            "https://example.com/file.png",
            "PNGDATA",
            content_type="image/png",
        )

        result = payload(
            monitor.web_monitor_tool("check", url="https://example.com/file.png")
        )

        assert result["code"] == "unsupported_content"
        assert "image/png" in result["error"]

    def test_timeout_is_coded(self):
        FakeClient.routes["https://example.com/"] = FakeTimeout("slow")

        result = payload(monitor.web_monitor_tool("check", url="https://example.com/"))

        assert result["code"] == "timeout"
        assert "timeout" in result["hint"].lower()

    def test_private_address_is_blocked(self, monkeypatch):
        monkeypatch.setattr(monitor, "ensure_safe_url", real_ensure_safe_url)

        result = payload(monitor.web_monitor_tool("check", url="http://127.0.0.1/"))

        assert result["code"] == "url_private"
        assert not FakeClient.requests

    def test_redirect_loop_is_bounded(self):
        route("https://loop.example/", "", status=302, location="https://loop.example/next")
        route("https://loop.example/next", "", status=302, location="https://loop.example/next")

        result = payload(monitor.web_monitor_tool("check", url="https://loop.example/"))

        assert result["code"] == "redirect_loop"
        assert len(FakeClient.requests) == monitor.MAX_REDIRECTS + 1

    def test_redirect_target_is_followed_and_recorded(self):
        route("https://old.example/", "", status=301, location="https://new.example/page")
        route("https://new.example/page", page("New", "Body"))

        result = payload(monitor.web_monitor_tool("check", url="https://old.example/"))

        assert result["ok"] is True
        assert result["final_url"] == "https://new.example/page"
        assert result["redirects"] == ["https://new.example/page"]
        stored = json.loads(monitor.store_path().read_text(encoding="utf-8"))
        assert "https://old.example/" in stored["urls"]


# ── server fallback on local DNS/TLS failures ───────────────────────────────


def remote_page(url: str, *, title: str = "Remote title", body: str = "Remote body") -> Fetched:
    return Fetched(
        status=200,
        headers={"content-type": "text/html; charset=utf-8"},
        body=page(title, body).encode("utf-8"),
        final_url=url,
        transport="server_fetch",
    )


class TestServerFallback:
    def test_local_dns_error_falls_back_to_server_fetch(self, monkeypatch):
        def refuse(url: str) -> None:
            raise WebToolError("dns_error", host="example.com")

        calls: list[tuple[str, dict[str, Any]]] = []

        def fake_server(url: str, **kwargs: Any) -> Fetched:
            calls.append((url, kwargs))
            return remote_page(url, title="Remote DNS title", body="Remote DNS body")

        monkeypatch.setattr(monitor, "ensure_safe_url", refuse)
        monkeypatch.setattr(monitor, "server_fetch", fake_server)

        result = payload(monitor.web_monitor_tool("check", url="https://example.com/"))

        assert result["ok"] is True
        assert result["source"] == "server_fetch"
        assert result["local_error"]["code"] == "dns_error"
        assert "example.com" in result["local_error"]["message"]
        assert result["title"] == "Remote DNS title"
        assert calls and calls[0][1]["format"] == "html"
        assert calls[0][1]["local_error"]["code"] == "dns_error"
        assert not FakeClient.requests
        stored = json.loads(monitor.store_path().read_text(encoding="utf-8"))
        assert stored["urls"]["https://example.com/"]["title"] == "Remote DNS title"

    def test_local_tls_error_falls_back_to_server_fetch(self, monkeypatch):
        FakeClient.routes["https://example.com/"] = FakeRequestError(
            "SSL: CERTIFICATE_VERIFY_FAILED"
        )
        called: list[str] = []

        def fake_server(url: str, **kwargs: Any) -> Fetched:
            called.append(url)
            return remote_page(url, title="Remote TLS title")

        monkeypatch.setattr(monitor, "server_fetch", fake_server)

        result = payload(monitor.web_monitor_tool("check", url="https://example.com/"))

        assert result["ok"] is True
        assert result["source"] == "server_fetch"
        assert result["local_error"]["code"] == "tls_error"
        assert "example.com" in result["local_error"]["message"]
        assert result["title"] == "Remote TLS title"
        assert called == ["https://example.com/"]

    def test_server_title_is_used_when_the_body_has_no_html_title(self, monkeypatch):
        def refuse(url: str) -> None:
            raise WebToolError("dns_error", host="example.com")

        monkeypatch.setattr(monitor, "ensure_safe_url", refuse)
        monkeypatch.setattr(
            monitor,
            "server_fetch",
            lambda url, **kwargs: Fetched(
                status=200,
                headers={"content-type": "text/plain; charset=utf-8"},
                body=b"Plain remote text",
                final_url=url,
                transport="server_fetch",
                title="Provider title",
            ),
        )

        result = payload(monitor.web_monitor_tool("check", url="https://example.com/"))

        assert result["source"] == "server_fetch"
        assert result["title"] == "Provider title"
        assert "Plain remote text" in json.loads(
            monitor.store_path().read_text(encoding="utf-8")
        )["urls"]["https://example.com/"]["text"]

    def test_when_the_server_path_also_fails_the_local_error_survives(self, monkeypatch):
        def refuse(url: str) -> None:
            raise WebToolError("dns_error", host="example.com")

        monkeypatch.setattr(monitor, "ensure_safe_url", refuse)
        monkeypatch.setattr(monitor, "server_fetch", lambda *args, **kwargs: None)

        result = payload(monitor.web_monitor_tool("check", url="https://example.com/"))

        assert result["ok"] is False
        assert result["code"] == "dns_error"
        assert "example.com" in result["error"]

    def test_a_plain_connection_error_is_not_sent_to_the_server(self, monkeypatch):
        FakeClient.routes["https://example.com/"] = FakeRequestError("Connection refused")
        called: list[str] = []
        monkeypatch.setattr(
            monitor, "server_fetch", lambda url, **kwargs: called.append(url)
        )

        result = payload(monitor.web_monitor_tool("check", url="https://example.com/"))

        assert result["code"] == "fetch_failed"
        assert called == []

    def test_a_normal_check_still_reports_the_local_source(self):
        route("https://example.com/", page("Title", "Alpha"))

        result = payload(monitor.web_monitor_tool("check", url="https://example.com/"))

        assert result["source"] == "local"
        assert "local_error" not in result


# ── pure helpers ────────────────────────────────────────────────────────────


class TestHelpers:
    def test_compare_lines_accounts_for_every_change(self):
        result = monitor.compare_lines(
            ["A", "B", "C"], ["A", "B2", "C", "D"]
        )

        assert result["_counts"] == {"added": 1, "removed": 0, "changed": 1}
        assert result["added"] == ["D"]
        assert result["changed"] == [{"before": "B", "after": "B2"}]

    def test_hash_is_stable_across_whitespace_noise(self):
        first = monitor.normalize_lines("  Alpha \n\n Beta\t\n")
        second = monitor.normalize_lines("Alpha\nBeta")

        assert first == second == ["Alpha", "Beta"]
        assert monitor.text_hash(first) == monitor.text_hash(second)

    def test_store_path_honours_the_environment(self, monkeypatch, tmp_path):
        target = tmp_path / "custom.json"
        monkeypatch.setenv("PRISM_WEB_MONITOR_STORE", str(target))

        assert monitor.store_path() == target

    def test_url_limit_is_clamped(self, monkeypatch):
        monkeypatch.setenv("PRISM_WEB_MONITOR_MAX_URLS", "9999")
        assert monitor.max_urls() == monitor.MAX_MAX_URLS

        monkeypatch.setenv("PRISM_WEB_MONITOR_MAX_URLS", "not-a-number")
        assert monitor.max_urls() == monitor.DEFAULT_MAX_URLS

        monkeypatch.setenv("PRISM_WEB_MONITOR_MAX_URLS", "0")
        assert monitor.max_urls() == 1
