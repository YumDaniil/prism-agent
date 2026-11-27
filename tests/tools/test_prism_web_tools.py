"""Tests for Prism's keyless web tools and their SSRF-safe transport."""

from __future__ import annotations

import json

import httpx
import pytest

from tools import prism_web_common as common
from tools import prism_web_tools as web
from tools.prism_web_common import Fetched, WebToolError

_REAL_ENSURE_SAFE_URL = common.ensure_safe_url


def payload(result: str) -> dict:
    value = json.loads(result)
    assert isinstance(value, dict)
    return value


@pytest.fixture(autouse=True)
def _allow_test_urls(monkeypatch):
    """MockTransport URLs are public by intent; SSRF is tested directly below."""
    monkeypatch.setattr(common, "ensure_safe_url", lambda url: None)


@pytest.fixture(autouse=True)
def _no_real_server_fallback(monkeypatch):
    """Unit tests never reach the real web_extract path; fallback has its own tests."""
    monkeypatch.setattr(common, "server_fetch", lambda *args, **kwargs: None)


@pytest.fixture
def approve(monkeypatch):
    """A live Prism approval that the user accepts."""
    import tools.prism_action_approval as gate

    monkeypatch.setattr(gate, "request_prism_action_approval", lambda *a, **k: None)


@pytest.fixture
def deny(monkeypatch):
    """A live Prism approval that the user refuses."""
    import tools.prism_action_approval as gate

    monkeypatch.setattr(
        gate, "request_prism_action_approval",
        lambda *a, **k: "Пользователь запретил действие",
    )


def use_transport(monkeypatch, handler) -> None:
    """Route the shared transport through one httpx MockTransport handler."""

    def factory(**kwargs):
        kwargs.pop("follow_redirects", None)
        return httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False)

    monkeypatch.setattr(common, "build_client", factory)


# ── URL and header safety ────────────────────────────────────────────────────

class TestUrlSafety:
    def test_bare_host_gets_https(self):
        assert common.normalize_url("example.com/a?b=1") == "https://example.com/a?b=1"

    def test_empty_url_requires_url(self):
        with pytest.raises(WebToolError) as excinfo:
            common.normalize_url("   ")
        assert excinfo.value.code == "url_required"

    def test_non_http_scheme_refused(self):
        with pytest.raises(WebToolError) as excinfo:
            common.normalize_url("ftp://example.com/file")
        assert excinfo.value.code == "url_scheme"

    def test_embedded_credentials_refused(self):
        with pytest.raises(WebToolError) as excinfo:
            common.normalize_url("https://user:secret@example.com/")
        assert excinfo.value.code == "url_credentials"
        assert "secret" not in str(excinfo.value)

    def test_loopback_refused_with_real_guard(self, monkeypatch):
        monkeypatch.setattr(common, "ensure_safe_url", _REAL_ENSURE_SAFE_URL)
        with pytest.raises(WebToolError) as excinfo:
            common.ensure_safe_url("http://127.0.0.1:8080/admin")
        assert excinfo.value.code == "url_private"

    def test_metadata_address_refused_with_real_guard(self, monkeypatch):
        monkeypatch.setattr(common, "ensure_safe_url", _REAL_ENSURE_SAFE_URL)
        with pytest.raises(WebToolError) as excinfo:
            common.ensure_safe_url("http://169.254.169.254/latest/meta-data/")
        assert excinfo.value.code == "url_metadata"

    def test_invalid_port_refused(self):
        with pytest.raises(WebToolError) as excinfo:
            common.normalize_url("https://example.com:99999/x")
        assert excinfo.value.code == "url_invalid"

    def test_display_url_survives_invalid_port(self):
        assert common.display_url("https://example.com:99999/x") == "https://example.com/x"
        assert common.display_url("https://example.com:bad/x") == "https://example.com/x"

    def test_display_url_strips_userinfo(self):
        assert common.display_url("https://u:p@example.com/x?q=1") == "https://example.com/x?q=1"

    def test_forbidden_request_header_refused(self):
        with pytest.raises(WebToolError) as excinfo:
            common.sanitize_request_headers({"Host": "internal"})
        assert excinfo.value.code == "header_forbidden"

    def test_non_mapping_headers_refused(self):
        with pytest.raises(WebToolError) as excinfo:
            common.sanitize_request_headers(["X-Test: 1"])  # type: ignore[arg-type]
        assert excinfo.value.code == "headers_invalid"

    def test_numeric_header_values_accepted(self):
        assert common.sanitize_request_headers({"X-Count": 3}) == {"X-Count": "3"}

    def test_response_cookies_never_leave_the_module(self):
        headers = common.safe_response_headers(
            {"Content-Type": "text/html", "Set-Cookie": "session=secret", "Authorization": "Bearer x"}
        )
        assert headers == {"content-type": "text/html"}

    def test_web_error_is_russian_and_carries_code(self):
        error = json.loads(common.json_error("url_private", host="127.0.0.1"))
        assert error["code"] == "url_private"
        assert "запрещён" in error["error"]
        assert "127.0.0.1" in error["error"]


# ── fetch / web_request ──────────────────────────────────────────────────────

class TestWebRequest:
    def test_get_returns_status_body_and_safe_headers(self, monkeypatch):
        def handler(request):
            assert request.method == "GET"
            return httpx.Response(
                200,
                headers={"content-type": "application/json", "set-cookie": "sid=1"},
                json={"answer": 42},
            )

        use_transport(monkeypatch, handler)
        result = payload(web.web_request_tool("https://api.example.com/data"))
        assert result["ok"] is True
        assert result["status"] == 200
        assert result["content_kind"] == "json"
        assert result["json"] == {"answer": 42}
        assert result["body"] == '{"answer":42}'
        assert "set-cookie" not in result["headers"]

    def test_get_http_error_is_ok_but_not_http_ok(self, monkeypatch):
        use_transport(monkeypatch, lambda request: httpx.Response(503, text="down"))
        result = payload(web.web_request_tool("https://example.com/"))
        # The exchange completed: an HTTP answer arrived, so ok stays true.
        assert result["ok"] is True
        assert result["http_ok"] is False
        assert result["status"] == 503
        assert result["body"] == "down"

    def test_binary_body_is_not_dumped_as_text(self, monkeypatch):
        use_transport(
            monkeypatch,
            lambda request: httpx.Response(
                200, headers={"content-type": "image/png"}, content=b"\x89PNG\r\n"
            ),
        )
        result = payload(web.web_request_tool("https://example.com/logo.png"))
        assert result["content_kind"] == "binary"
        assert result["binary"] is True
        assert result["body"] == ""
        assert result["body_bytes"] == 6

    def test_get_with_body_is_rejected(self, monkeypatch):
        called = []
        use_transport(monkeypatch, lambda request: called.append(1) or httpx.Response(200))
        result = payload(web.web_request_tool("https://example.com", json_body={"a": 1}))
        assert result["code"] == "body_on_get"
        assert called == []

    def test_invalid_method_rejected_before_any_request(self, monkeypatch):
        called = []
        use_transport(monkeypatch, lambda request: called.append(1) or httpx.Response(200))
        result = payload(web.web_request_tool("https://example.com", method="DELETE"))
        assert result["code"] == "method_invalid"
        assert called == []

    def test_post_invalid_url_never_reaches_approval(self, monkeypatch):
        called = []
        monkeypatch.setattr(web, "_approve", lambda *a, **k: called.append(1) or None)
        result = payload(web.web_request_tool("   ", method="POST", data={"a": 1}))
        assert result["code"] == "url_required"
        assert called == []

    def test_post_invalid_headers_never_reach_approval(self, monkeypatch):
        called = []
        monkeypatch.setattr(web, "_approve", lambda *a, **k: called.append(1) or None)
        result = payload(
            web.web_request_tool("https://example.com/api", method="POST", headers={"Host": "evil"}, data={})
        )
        assert result["code"] == "header_forbidden"
        assert called == []

    def test_post_requires_approval_and_denial_blocks_request(self, monkeypatch, deny):
        called = []
        use_transport(monkeypatch, lambda request: called.append(1) or httpx.Response(200))
        result = payload(
            web.web_request_tool("https://example.com/api", method="POST", json_body={"a": 1})
        )
        assert result["code"] == "approval_denied"
        assert called == []

    def test_post_sends_json_after_approval(self, monkeypatch, approve):
        seen = {}

        def handler(request):
            seen["method"] = request.method
            seen["content"] = request.content.decode()
            return httpx.Response(201, json={"created": True})

        use_transport(monkeypatch, handler)
        result = payload(
            web.web_request_tool("https://example.com/api", method="POST", json_body={"name": "тест"})
        )
        assert result["status"] == 201
        assert seen["method"] == "POST"
        assert json.loads(seen["content"]) == {"name": "тест"}

    def test_post_sends_json_string_as_one_object(self, monkeypatch, approve):
        """An already-serialized JSON string must not be quoted a second time."""
        seen = {}

        def handler(request):
            seen["content"] = request.content
            seen["content_length"] = request.headers.get("content-length")
            seen["content_type"] = request.headers.get("content-type", "")
            seen["json"] = json.loads(request.content)
            return httpx.Response(200, json={"echo": seen["json"]})

        use_transport(monkeypatch, handler)
        result = payload(
            web.web_request_tool("https://example.com/echo", method="POST", json_body='{"a": 1}')
        )
        assert result["status"] == 200
        assert result["json"] == {"echo": {"a": 1}}
        assert seen["json"] == {"a": 1}
        assert seen["content"] == b'{"a":1}'
        assert len(seen["content"]) == 7
        assert seen["content_length"] == "7"
        assert "application/json" in seen["content_type"]

    def test_post_json_string_preview_reports_wire_size(self, monkeypatch):
        captured = {}

        def approve(name, arguments, *args, **kwargs):
            captured.update(arguments)
            return None

        monkeypatch.setattr(web, "_approve", approve)
        use_transport(monkeypatch, lambda request: httpx.Response(200, json={"ok": True}))
        web.web_request_tool("https://example.com/echo", method="POST", json_body='{"a": 1}')
        assert captured["json_body_chars"] == ", JSON 7 байт"

    def test_post_invalid_json_string_is_rejected_before_approval_and_request(self, monkeypatch):
        approved = []
        called = []
        monkeypatch.setattr(web, "_approve", lambda *a, **k: approved.append(1) or None)
        use_transport(monkeypatch, lambda request: called.append(1) or httpx.Response(200))
        result = payload(
            web.web_request_tool("https://example.com/echo", method="POST", json_body='{"a":')
        )
        assert result["code"] == "json_invalid"
        assert approved == []
        assert called == []

    def test_post_sends_form_after_approval(self, monkeypatch, approve):
        seen = {}

        def handler(request):
            seen["content_type"] = request.headers.get("content-type", "")
            seen["content"] = request.content.decode()
            return httpx.Response(200, text="ok")

        use_transport(monkeypatch, handler)
        web.web_request_tool("https://example.com/api", method="POST", data={"q": "тест", "n": "2"})
        assert "application/x-www-form-urlencoded" in seen["content_type"]
        assert "q=%D1%82%D0%B5%D1%81%D1%82" in seen["content"]

    def test_post_approval_preview_redacts_credentials(self, monkeypatch):
        captured = {}

        def approve(tool_name, arguments, description="", **kwargs):
            captured.update(arguments)
            return None

        monkeypatch.setattr(web, "_approve", approve)
        use_transport(monkeypatch, lambda request: httpx.Response(200))
        web.web_request_tool(
            "https://example.com/api",
            method="POST",
            headers={"Authorization": "Bearer very-secret", "X-Trace": "1"},
            data={"q": "1"},
        )
        assert captured["headers"]["Authorization"] == "***"
        assert captured["headers"]["X-Trace"] == "1"
        assert "very-secret" not in json.dumps(captured, ensure_ascii=False)

    def test_private_url_is_refused_end_to_end(self, monkeypatch):
        monkeypatch.setattr(common, "ensure_safe_url", _REAL_ENSURE_SAFE_URL)
        result = payload(web.web_request_tool("http://127.0.0.1:8080/admin"))
        assert result["code"] == "url_private"
        assert "запрещён" in result["error"]

    def test_redirects_are_followed_and_reported(self, monkeypatch):
        def handler(request):
            if request.url.path == "/old":
                return httpx.Response(302, headers={"location": "/new"})
            return httpx.Response(200, text="moved here")

        use_transport(monkeypatch, handler)
        result = payload(web.web_request_tool("https://example.com/old"))
        assert result["status"] == 200
        assert result["final_url"] == "https://example.com/new"
        assert result["redirects"] == ["https://example.com/new"]
        assert result["body"] == "moved here"

    def test_redirect_to_private_address_is_refused(self, monkeypatch):
        def guard(url):
            if "127.0.0.1" in url:
                raise WebToolError("url_private", host="127.0.0.1")

        monkeypatch.setattr(common, "ensure_safe_url", guard)

        def handler(request):
            return httpx.Response(302, headers={"location": "http://127.0.0.1/secrets"})

        use_transport(monkeypatch, handler)
        result = payload(web.web_request_tool("https://example.com/redirect"))
        assert result["code"] == "url_private"

    def test_cross_origin_redirect_drops_credentials(self, monkeypatch):
        seen = []

        def handler(request):
            if request.url.host == "example.com":
                return httpx.Response(302, headers={"location": "https://other.example/next"})
            seen.append(request.headers.get("authorization"))
            return httpx.Response(200, text="ok")

        use_transport(monkeypatch, handler)
        result = payload(
            web.web_request_tool(
                "https://example.com/start", headers={"Authorization": "Bearer secret"}
            )
        )
        assert result["status"] == 200
        assert seen == [None]

    def test_same_origin_redirect_keeps_credentials(self, monkeypatch):
        seen = []

        def handler(request):
            if request.url.path == "/start":
                return httpx.Response(302, headers={"location": "/next"})
            seen.append(request.headers.get("authorization"))
            return httpx.Response(200, text="ok")

        use_transport(monkeypatch, handler)
        web.web_request_tool("https://example.com/start", headers={"Authorization": "Bearer secret"})
        assert seen == ["Bearer secret"]

    def test_redirect_loop_is_bounded(self, monkeypatch):
        def handler(request):
            return httpx.Response(302, headers={"location": "/loop"})

        use_transport(monkeypatch, handler)
        result = payload(web.web_request_tool("https://example.com/loop"))
        assert result["code"] == "redirect_loop"

    def test_timeout_is_reported_in_russian(self, monkeypatch):
        def handler(request):
            raise httpx.ReadTimeout("slow", request=request)

        use_transport(monkeypatch, handler)
        result = payload(web.web_request_tool("https://example.com/slow"))
        assert result["code"] == "timeout"
        assert "время ожидания" in result["error"]

    def test_body_is_capped_and_marked_truncated(self, monkeypatch):
        use_transport(
            monkeypatch,
            lambda request: httpx.Response(
                200, headers={"content-type": "text/plain"}, content=b"x" * 500
            ),
        )
        result = payload(web.web_request_tool("https://example.com/big", max_bytes=50))
        assert result["truncated"] is True
        assert result["body"] == "x" * 50


# ── web_download ─────────────────────────────────────────────────────────────

class TestWebDownload:
    def test_denied_approval_writes_nothing(self, monkeypatch, deny, tmp_path):
        called = []
        use_transport(monkeypatch, lambda request: called.append(1) or httpx.Response(200, content=b"x"))
        result = payload(web.web_download_tool("https://example.com/f.bin", path=str(tmp_path / "f.bin")))
        assert result["code"] == "approval_denied"
        assert called == []
        assert not (tmp_path / "f.bin").exists()

    def test_invalid_url_never_reaches_approval(self, monkeypatch, tmp_path):
        called = []
        monkeypatch.setattr(web, "_approve", lambda *a, **k: called.append(1) or None)
        result = payload(web.web_download_tool("", path=str(tmp_path / "f.bin")))
        assert result["code"] == "url_required"
        assert called == []

    def test_private_url_never_downloads(self, monkeypatch, approve, tmp_path):
        monkeypatch.setenv("HOME", str(tmp_path))
        monkeypatch.setattr(common, "ensure_safe_url", _REAL_ENSURE_SAFE_URL)
        target = tmp_path / "private.bin"
        result = payload(web.web_download_tool("http://169.254.169.254/latest/meta-data/", path=str(target)))
        assert result["code"] == "url_metadata"
        assert not target.exists()

    def test_success_writes_file(self, monkeypatch, approve, tmp_path):
        monkeypatch.setenv("HOME", str(tmp_path))
        use_transport(
            monkeypatch,
            lambda request: httpx.Response(
                200, headers={"content-type": "application/octet-stream"}, content=b"payload"
            ),
        )
        target = tmp_path / "out.bin"
        result = payload(web.web_download_tool("https://example.com/f.bin", path=str(target)))
        assert result["ok"] is True
        assert result["path"] == str(target)
        assert result["bytes"] == 7
        assert target.read_bytes() == b"payload"

    def test_relative_path_is_anchored_to_home(self, monkeypatch, approve, tmp_path):
        monkeypatch.setenv("HOME", str(tmp_path))
        use_transport(monkeypatch, lambda request: httpx.Response(200, content=b"data"))
        result = payload(web.web_download_tool("https://example.com/f.bin", path="nested/out.bin"))
        assert result["path"] == str(tmp_path / "nested" / "out.bin")
        assert (tmp_path / "nested" / "out.bin").read_bytes() == b"data"

    def test_downloads_folder_is_anchored_to_home_not_cwd(self, monkeypatch, approve, tmp_path):
        """The desktop app runs with cwd='/'; ``Downloads`` must mean ~/Downloads."""
        monkeypatch.setenv("HOME", str(tmp_path))
        downloads = tmp_path / "Downloads"
        downloads.mkdir()
        use_transport(monkeypatch, lambda request: httpx.Response(200, content=b"payload"))
        monkeypatch.chdir("/")

        result = payload(web.web_download_tool("https://example.com/f.bin", path="Downloads"))

        assert result["ok"] is True
        assert result["path"] == str(downloads / "f.bin")
        assert (downloads / "f.bin").read_bytes() == b"payload"
        assert list(downloads.glob(".prism-download-*")) == []

    def test_downloads_subpath_is_anchored_to_home(self, monkeypatch, approve, tmp_path):
        monkeypatch.setenv("HOME", str(tmp_path))
        (tmp_path / "Downloads").mkdir()
        use_transport(monkeypatch, lambda request: httpx.Response(200, content=b"data"))
        monkeypatch.chdir("/")

        result = payload(
            web.web_download_tool("https://example.com/f.bin", path="Downloads/report.bin")
        )

        assert result["path"] == str(tmp_path / "Downloads" / "report.bin")
        assert (tmp_path / "Downloads" / "report.bin").read_bytes() == b"data"

    def test_root_workspace_scope_keeps_downloads_in_home(self, monkeypatch, approve, tmp_path):
        """Prism's default workspace scope is '/'; it must not stage in '/'.

        With the old resolver ``path="Downloads"`` became ``/Downloads`` and an
        omitted path became ``/<file>``, whose mkstemp failed with
        "Read-only file system: '/.prism-download-…'".
        """
        from tools.prism_workspace import clear_workspace_scope, register_workspace_scope

        monkeypatch.setenv("HOME", str(tmp_path))
        downloads = tmp_path / "Downloads"
        downloads.mkdir()
        use_transport(monkeypatch, lambda request: httpx.Response(200, content=b"payload"))
        monkeypatch.chdir("/")
        register_workspace_scope("turn-root", "/")
        try:
            named = payload(web.web_download_tool(
                "https://example.com/f.bin", path="Downloads", task_id="turn-root",
            ))
            default = payload(web.web_download_tool(
                "https://example.com/default.bin", task_id="turn-root",
            ))
        finally:
            clear_workspace_scope("turn-root")

        assert named["path"] == str(downloads / "f.bin")
        assert default["path"] == str(downloads / "default.bin")
        assert (downloads / "f.bin").read_bytes() == b"payload"
        assert (downloads / "default.bin").read_bytes() == b"payload"
        assert list(downloads.glob(".prism-download-*")) == []

    def test_temp_file_is_staged_beside_the_target(self, monkeypatch, approve, tmp_path):
        monkeypatch.setenv("HOME", str(tmp_path))
        seen: list[str | None] = []
        real_mkstemp = web.tempfile.mkstemp

        def spy(*args, **kwargs):
            seen.append(kwargs.get("dir"))
            return real_mkstemp(*args, **kwargs)

        monkeypatch.setattr(web.tempfile, "mkstemp", spy)
        use_transport(monkeypatch, lambda request: httpx.Response(200, content=b"payload"))
        target = tmp_path / "out.bin"

        result = payload(web.web_download_tool("https://example.com/f.bin", path=str(target)))

        assert result["ok"] is True
        assert seen == [str(target.parent)]

    def test_download_works_when_tmpdir_is_root(self, monkeypatch, approve, tmp_path):
        """TMPDIR='/' must not send the staging file to the read-only root."""
        monkeypatch.setenv("HOME", str(tmp_path))
        monkeypatch.setenv("TMPDIR", "/")
        monkeypatch.setattr(web.tempfile, "tempdir", None)
        use_transport(monkeypatch, lambda request: httpx.Response(200, content=b"payload"))
        target = tmp_path / "root-tmp.bin"

        result = payload(web.web_download_tool("https://example.com/f.bin", path=str(target)))

        assert result["ok"] is True
        assert target.read_bytes() == b"payload"
        assert list(tmp_path.glob(".prism-download-*")) == []

    def test_content_disposition_name_wins_without_explicit_name(self, monkeypatch, approve, tmp_path):
        monkeypatch.setenv("HOME", str(tmp_path))
        use_transport(
            monkeypatch,
            lambda request: httpx.Response(
                200,
                headers={
                    "content-type": "application/pdf",
                    "content-disposition": 'attachment; filename="report final.pdf"',
                },
                content=b"%PDF-1.4",
            ),
        )
        result = payload(web.web_download_tool("https://example.com/files/original.bin"))
        assert result["path"] == str(tmp_path / "report final.pdf")
        assert (tmp_path / "report final.pdf").exists()
        assert not (tmp_path / "original.bin").exists()

    def test_content_disposition_traversal_is_stripped(self, monkeypatch, approve, tmp_path):
        monkeypatch.setenv("HOME", str(tmp_path))
        use_transport(
            monkeypatch,
            lambda request: httpx.Response(
                200,
                headers={
                    "content-type": "application/octet-stream",
                    "content-disposition": 'attachment; filename="../../evil.bin"',
                },
                content=b"x",
            ),
        )
        result = payload(web.web_download_tool("https://example.com/files/original.bin"))
        assert result["path"] == str(tmp_path / "evil.bin")
        assert (tmp_path / "evil.bin").exists()
        assert not (tmp_path.parent / "evil.bin").exists()

    def test_existing_file_refused_without_overwrite(self, monkeypatch, approve, tmp_path):
        monkeypatch.setenv("HOME", str(tmp_path))
        target = tmp_path / "exists.bin"
        target.write_bytes(b"old")
        called = []
        use_transport(monkeypatch, lambda request: called.append(1) or httpx.Response(200, content=b"new"))
        result = payload(web.web_download_tool("https://example.com/f.bin", path=str(target)))
        assert result["code"] == "download_exists"
        assert target.read_bytes() == b"old"
        assert called == []

    def test_overwrite_replaces_existing_file(self, monkeypatch, approve, tmp_path):
        monkeypatch.setenv("HOME", str(tmp_path))
        target = tmp_path / "exists.bin"
        target.write_bytes(b"old")
        use_transport(monkeypatch, lambda request: httpx.Response(200, content=b"new"))
        result = payload(
            web.web_download_tool("https://example.com/f.bin", path=str(target), overwrite=True)
        )
        assert result["ok"] is True
        assert target.read_bytes() == b"new"

    def test_path_outside_home_refused(self, monkeypatch, approve, tmp_path):
        monkeypatch.setenv("HOME", str(tmp_path))
        result = payload(web.web_download_tool("https://example.com/f.bin", path="/etc/hosts"))
        assert result["code"] == "download_outside_workspace"

    def test_traversal_outside_home_refused(self, monkeypatch, approve, tmp_path):
        monkeypatch.setenv("HOME", str(tmp_path))
        result = payload(web.web_download_tool("https://example.com/f.bin", path="../escape.bin"))
        assert result["code"] == "download_outside_workspace"

    def test_empty_body_creates_no_file(self, monkeypatch, approve, tmp_path):
        monkeypatch.setenv("HOME", str(tmp_path))
        use_transport(monkeypatch, lambda request: httpx.Response(200, content=b""))
        target = tmp_path / "empty.bin"
        result = payload(web.web_download_tool("https://example.com/empty", path=str(target)))
        assert result["code"] == "download_empty"
        assert not target.exists()
        assert list(tmp_path.glob(".prism-download-*")) == []

    def test_http_error_creates_no_file(self, monkeypatch, approve, tmp_path):
        monkeypatch.setenv("HOME", str(tmp_path))
        use_transport(monkeypatch, lambda request: httpx.Response(404, content=b"missing"))
        target = tmp_path / "missing.bin"
        result = payload(web.web_download_tool("https://example.com/missing", path=str(target)))
        assert result["code"] == "http_status"
        assert result["status"] == 404
        assert not target.exists()

    def test_oversized_body_creates_no_file(self, monkeypatch, approve, tmp_path):
        monkeypatch.setenv("HOME", str(tmp_path))
        use_transport(monkeypatch, lambda request: httpx.Response(200, content=b"x" * 100))
        target = tmp_path / "big.bin"
        result = payload(
            web.web_download_tool("https://example.com/big", path=str(target), max_bytes=10)
        )
        assert result["code"] == "response_too_large"
        assert not target.exists()


# ── web_parse ────────────────────────────────────────────────────────────────

class TestWebParse:
    def test_inline_html_extracts_structure_and_skips_scripts(self):
        result = payload(
            web.web_parse_tool(
                content=(
                    "<html><head><title>Заголовок</title>"
                    '<meta name="description" content="Описание">'
                    "<style>.x{}</style></head><body>"
                    "<script>evil()</script><h1>Первый</h1><h2>Второй</h2>"
                    '<p>Текст <a href="https://example.com/a">ссылка</a></p>'
                    "</body></html>"
                )
            )
        )
        assert result["mode"] == "html"
        assert result["title"] == "Заголовок"
        assert result["description"] == "Описание"
        assert result["headings"] == ["Первый", "Второй"]
        assert "evil()" not in result["text"]
        assert ".x{}" not in result["text"]
        assert "Текст" in result["text"]
        assert result["links"] == [{"text": "ссылка", "url": "https://example.com/a"}]

    def test_url_html_resolves_relative_links(self, monkeypatch):
        use_transport(
            monkeypatch,
            lambda request: httpx.Response(
                200, headers={"content-type": "text/html; charset=utf-8"},
                text='<html><body><a href="/next">Дальше</a></body></html>',
            ),
        )
        result = payload(web.web_parse_tool(url="https://example.com/start"))
        assert result["mode"] == "html"
        assert result["source"] == "https://example.com/start"
        assert result["links"] == [{"text": "Дальше", "url": "https://example.com/next"}]

    def test_html_ignores_json_path(self):
        result = payload(web.web_parse_tool(content="<h1>Заголовок</h1><p>Текст</p>", path="h1"))
        assert result["mode"] == "html"
        assert "selected" not in result
        assert "Текст" in result["text"]

    def test_json_path_selects_value(self):
        result = payload(
            web.web_parse_tool(content='{"items":[{"name":"first"},{"name":"second"}]}', path="items[1].name")
        )
        assert result["mode"] == "json"
        assert result["value"] == "second"
        assert result["truncated"] is False

    def test_json_root_dollar_path(self):
        result = payload(web.web_parse_tool(content='{"a": 1}', path="$.a"))
        assert result["value"] == 1

    def test_json_url_auto_detected_by_content_type(self, monkeypatch):
        use_transport(
            monkeypatch,
            lambda request: httpx.Response(
                200, headers={"content-type": "application/json"}, json={"ok": True}
            ),
        )
        result = payload(web.web_parse_tool(url="https://example.com/api"))
        assert result["mode"] == "json"
        assert result["value"] == {"ok": True}

    def test_url_http_error_has_code(self, monkeypatch):
        use_transport(monkeypatch, lambda request: httpx.Response(404, text="nope"))
        result = payload(web.web_parse_tool(url="https://example.com/missing"))
        assert result["code"] == "http_status"
        assert result["status"] == 404

    def test_invalid_json_has_code(self):
        result = payload(web.web_parse_tool(content="{not json", mode="json"))
        assert result["code"] == "json_parse_failed"
        assert "JSON" in result["error"]

    def test_missing_json_path_has_code(self):
        result = payload(web.web_parse_tool(content='{"a":1}', path="b.c"))
        assert result["code"] == "json_path_not_found"

    def test_invalid_json_path_has_code(self):
        result = payload(web.web_parse_tool(content='{"a":1}', path="a["))
        assert result["code"] == "json_path_invalid"

    def test_missing_content_requires_content(self):
        result = payload(web.web_parse_tool())
        assert result["code"] == "content_required"

    def test_invalid_mode_rejected(self):
        result = payload(web.web_parse_tool(content="<p>x</p>", mode="xml"))
        assert result["code"] == "content_type_unsupported"

    def test_text_is_truncated_at_max_chars(self):
        result = payload(web.web_parse_tool(content="<p>" + "A" * 400 + "</p>", max_chars=100))
        assert result["truncated"] is True
        assert len(result["text"]) == 100

    def test_truncated_json_omits_full_value(self):
        body = json.dumps({"blob": "x" * 500})
        result = payload(web.web_parse_tool(content=body, mode="json", max_chars=100))
        assert result["truncated"] is True
        assert result["value"] is None


# ── web_check_status ─────────────────────────────────────────────────────────

class TestWebCheckStatus:
    def test_head_success(self, monkeypatch):
        fetched = Fetched(
            status=200,
            headers={"content-type": "text/html", "server": "nginx"},
            body=b"",
            final_url="https://example.com/",
            elapsed_ms=12,
        )
        methods = []

        def fake(url, **kwargs):
            methods.append(kwargs.get("method"))
            return fetched

        monkeypatch.setattr(web, "fetch", fake)
        result = payload(web.web_check_status_tool("https://example.com"))
        assert methods == ["HEAD"]
        assert result["reachable"] is True
        assert result["ok"] is True
        assert result["server"] == "nginx"

    def test_head_405_falls_back_to_get(self, monkeypatch):
        methods = []

        def fake(url, **kwargs):
            methods.append(kwargs.get("method"))
            if kwargs.get("method") == "HEAD":
                return Fetched(405, {}, b"", "https://example.com/", elapsed_ms=1)
            return Fetched(200, {"content-type": "text/html"}, b"", "https://example.com/", elapsed_ms=2)

        monkeypatch.setattr(web, "fetch", fake)
        result = payload(web.web_check_status_tool("https://example.com"))
        assert methods == ["HEAD", "GET"]
        assert result["status"] == 200

    def test_unreachable_host_reports_reachable_false(self, monkeypatch):
        def fake(url, **kwargs):
            raise WebToolError("network_error", detail="down")

        monkeypatch.setattr(web, "fetch", fake)
        result = payload(web.web_check_status_tool("https://down.example"))
        assert result["reachable"] is False
        assert result["ok"] is False
        assert result["code"] == "network_error"

    def test_private_url_is_refused(self, monkeypatch):
        def fake(url, **kwargs):
            raise WebToolError("url_private", host="127.0.0.1")

        monkeypatch.setattr(web, "fetch", fake)
        result = payload(web.web_check_status_tool("http://127.0.0.1/"))
        assert result["code"] == "url_private"


# ── web_feed ─────────────────────────────────────────────────────────────────

RSS_BODY = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel>
<title>Новости</title><link>https://example.com</link><description>Лента</description>
<item><title>Первая</title><link>https://example.com/1</link>
<pubDate>Mon, 02 Nov 2026 10:00:00 GMT</pubDate>
<description><![CDATA[<b>Кратко</b> о главном]]></description>
<author>Редакция</author><guid>id-1</guid></item>
<item><title>Вторая</title><link>https://example.com/2</link>
<description>Второй текст</description></item>
</channel></rss>"""

ATOM_BODY = """<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
<title>Atom Feed</title><subtitle>Sub</subtitle><updated>2026-11-01T00:00:00Z</updated>
<entry><title>E1</title><link rel="alternate" href="https://example.com/e1"/>
<published>2026-11-01T09:00:00Z</published><summary>S1</summary>
<author><name>Alice</name></author><id>urn:1</id></entry>
</feed>"""


class TestWebFeed:
    def test_rss_entries_are_normalized(self):
        result = web.parse_feed(RSS_BODY)
        assert result["feed"]["format"] == "rss"
        assert result["feed"]["title"] == "Новости"
        assert result["count"] == 2
        first = result["entries"][0]
        assert first["title"] == "Первая"
        assert first["link"] == "https://example.com/1"
        assert first["summary"] == "Кратко о главном"
        assert first["author"] == "Редакция"
        assert first["id"] == "id-1"

    def test_atom_entries_are_normalized(self):
        result = web.parse_feed(ATOM_BODY)
        assert result["feed"]["format"] == "atom"
        assert result["feed"]["title"] == "Atom Feed"
        assert result["entries"][0]["link"] == "https://example.com/e1"
        assert result["entries"][0]["author"] == "Alice"
        assert result["entries"][0]["summary"] == "S1"

    def test_feed_limit_is_applied(self):
        result = web.parse_feed(RSS_BODY, limit=1)
        assert result["count"] == 1

    def test_entity_declarations_are_rejected(self):
        with pytest.raises(WebToolError) as excinfo:
            web.parse_feed('<!DOCTYPE x [<!ENTITY e "boom">]><rss/>')
        assert excinfo.value.code == "feed_parse_failed"

    def test_malformed_feed_has_code(self):
        with pytest.raises(WebToolError) as excinfo:
            web.parse_feed("<rss><channel>")
        assert excinfo.value.code == "feed_parse_failed"

    def test_empty_body_has_code(self):
        with pytest.raises(WebToolError) as excinfo:
            web.parse_feed("   ")
        assert excinfo.value.code == "feed_parse_failed"

    def test_tool_fetches_and_reports_source(self, monkeypatch):
        fetched = Fetched(
            status=200,
            headers={"content-type": "application/rss+xml"},
            body=RSS_BODY.encode(),
            final_url="https://example.com/feed.xml",
        )
        monkeypatch.setattr(web, "fetch", lambda url, **kwargs: fetched)
        result = payload(web.web_feed_tool("https://example.com/feed.xml"))
        assert result["count"] == 2
        assert result["feed"]["url"] == "https://example.com/feed.xml"

    def test_tool_http_error_has_code(self, monkeypatch):
        monkeypatch.setattr(
            web, "fetch", lambda url, **kwargs: Fetched(404, {}, b"", "https://example.com/feed")
        )
        result = payload(web.web_feed_tool("https://example.com/feed"))
        assert result["code"] == "http_status"

    def test_tool_malformed_body_has_code(self, monkeypatch):
        fetched = Fetched(
            status=200,
            headers={"content-type": "application/rss+xml"},
            body=b"<rss><channel>",
            final_url="https://example.com/feed",
        )
        monkeypatch.setattr(web, "fetch", lambda url, **kwargs: fetched)
        result = payload(web.web_feed_tool("https://example.com/feed"))
        assert result["code"] == "feed_parse_failed"

    def test_tool_limit_is_capped(self, monkeypatch):
        fetched = Fetched(
            status=200,
            headers={"content-type": "application/rss+xml"},
            body=RSS_BODY.encode(),
            final_url="https://example.com/feed.xml",
        )
        monkeypatch.setattr(web, "fetch", lambda url, **kwargs: fetched)
        result = payload(web.web_feed_tool("https://example.com/feed.xml", limit=0))
        assert result["count"] == 1
