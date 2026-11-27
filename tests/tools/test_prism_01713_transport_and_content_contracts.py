"""0.1.7.13: transport retries, HTTP-vs-transport status, raw file content.

Three contracts are pinned here:

* maps retries a dropped TLS/connection once and, when the repeat also fails,
  answers ``service_unreachable`` with human text; the raw exception string is
  confined to the separate ``detail`` field;
* ``web_request``/``web_check_status`` set ``ok=true`` for every received HTTP
  response and describe the status with ``http_ok`` (200-399) and ``status``;
  ``ok=false`` is reserved for exchanges that produced no response;
* ``read_workspace_file`` returns raw ``content`` and only adds
  ``numbered_content`` when ``include_line_numbers=true``.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import httpx
import pytest

import tools.prism_local_tools as local
import tools.prism_maps_tool as maps
import tools.prism_web_tools as web
from tools import prism_web_common as common
from tools.registry import registry

NOMINATIM_PLACE = {
    "lat": "55.7535908",
    "lon": "37.6215013",
    "display_name": "Красная площадь, Москва, Россия",
    "name": "Красная площадь",
    "type": "pedestrian",
    "class": "highway",
    "osm_type": "way",
    "osm_id": 123456,
}


def payload(result: str) -> dict:
    value = json.loads(result)
    assert isinstance(value, dict)
    return value


# ── maps: one retry, then service_unreachable ────────────────────────────────

@pytest.fixture(autouse=True)
def _isolated_maps_cache(monkeypatch):
    maps.clear_cache()
    monkeypatch.setattr(maps, "NOMINATIM_MIN_INTERVAL", 0.0)
    yield
    maps.clear_cache()


@pytest.fixture
def maps_http(monkeypatch):
    """Real httpx client over a MockTransport seeded by each test."""
    state = SimpleNamespace(calls=0, timeouts=[], handler=None)
    real_client = httpx.Client

    def fake_client(*args, **kwargs):
        state.timeouts.append(kwargs.get("timeout"))

        def handle(request):
            state.calls += 1
            return state.handler(request)

        return real_client(*args, transport=httpx.MockTransport(handle), **kwargs)

    monkeypatch.setattr(httpx, "Client", fake_client)
    return state


def test_tls_eof_is_retried_once_then_service_unreachable(maps_http):
    def boom(request):
        raise httpx.ConnectError(
            "[SSL: UNEXPECTED_EOF_WHILE_READING] EOF occurred in violation of protocol",
            request=request,
        )

    maps_http.handler = boom

    result = payload(maps.geocode("Москва", timeout=4))

    assert maps_http.calls == 2
    assert maps_http.timeouts == [4.0, 8.0]
    assert result["ok"] is False
    assert result["code"] == "service_unreachable"
    assert result["attempt"] == 2
    assert result["attempts"] == 2
    # A human explanation, never a Python exception dump.
    assert "недоступен" in result["error"]
    assert "попыток: 2" in result["error"]
    for leaked in ("ConnectError", "SSL", "UNEXPECTED_EOF", "httpx"):
        assert leaked not in result["error"]
    # The raw transport text survives in its own field.
    assert result["detail"].startswith("ConnectError:")
    assert "UNEXPECTED_EOF_WHILE_READING" in result["detail"]


def test_dropped_connection_recovers_on_the_single_retry(maps_http):
    def handler(request):
        if maps_http.calls == 1:
            raise httpx.RemoteProtocolError("peer closed connection", request=request)
        return httpx.Response(200, json=[NOMINATIM_PLACE])

    maps_http.handler = handler

    result = payload(maps.geocode("Москва", timeout=4))

    assert maps_http.calls == 2
    assert result["ok"] is True
    assert result["attempt"] == 2
    assert result["attempts"] == 2
    assert result["count"] == 1
    assert "detail" not in result


# ── web: ok means "a response arrived" ───────────────────────────────────────

@pytest.fixture(autouse=True)
def _allow_web_test_urls(monkeypatch):
    monkeypatch.setattr(common, "ensure_safe_url", lambda url: None)
    monkeypatch.setattr(common, "server_fetch", lambda *args, **kwargs: None)


def use_transport(monkeypatch, handler) -> None:
    def factory(**kwargs):
        kwargs.pop("follow_redirects", None)
        return httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False)

    monkeypatch.setattr(common, "build_client", factory)


@pytest.mark.parametrize(
    "status,http_ok,body",
    [(200, True, "hello"), (204, True, ""), (404, False, "missing"), (503, False, "down")],
)
def test_web_request_separates_transport_ok_from_http_status(monkeypatch, status, http_ok, body):
    use_transport(monkeypatch, lambda request: httpx.Response(status, text=body))

    result = payload(web.web_request_tool("https://example.com/resource"))

    assert result["ok"] is True
    assert result["http_ok"] is http_ok
    assert result["status"] == status
    assert result["body"] == body


def test_web_request_transport_failure_is_not_ok(monkeypatch):
    def boom(request):
        raise httpx.ConnectError("[SSL] tls eof", request=request)

    use_transport(monkeypatch, boom)

    result = payload(web.web_request_tool("https://example.com/resource"))

    assert result["ok"] is False
    assert result["http_ok"] is False
    assert result["status"] is None
    assert result["code"] == "network_error"


@pytest.mark.parametrize("status,http_ok", [(200, True), (301, True), (404, False), (500, False)])
def test_web_check_status_reports_any_response_as_ok(monkeypatch, status, http_ok):
    def fake_fetch(url, **kwargs):
        return common.Fetched(
            status,
            {"server": "nginx"},
            b"",
            "https://example.com/",
            elapsed_ms=3,
        )

    monkeypatch.setattr(web, "fetch", fake_fetch)

    result = payload(web.web_check_status_tool("https://example.com"))

    assert result["ok"] is True
    assert result["http_ok"] is http_ok
    assert result["reachable"] is True
    assert result["status"] == status


def test_web_check_status_transport_failure_is_not_ok(monkeypatch):
    def fake_fetch(url, **kwargs):
        raise common.WebToolError("network_error", detail="down")

    monkeypatch.setattr(web, "fetch", fake_fetch)

    result = payload(web.web_check_status_tool("https://down.example"))

    assert result["ok"] is False
    assert result["http_ok"] is False
    assert result["status"] is None
    assert result["reachable"] is False
    assert result["code"] == "network_error"


def test_status_tool_descriptions_document_ok_http_ok_and_status():
    request_description = registry.get_entry("web_request").schema["description"]
    status_description = registry.get_entry("web_check_status").schema["description"]

    for description in (request_description, status_description):
        assert "ok=true" in description
        assert "http_ok" in description
        assert "200-399" in description
        assert "ok=false" in description


# ── read_workspace_file: raw content, opt-in numbering ──────────────────────

def _scope(tmp_path, task_id: str = "read-contract"):
    from tools.prism_workspace import register_workspace_scope

    root = tmp_path / "workspace"
    root.mkdir()
    register_workspace_scope(task_id, root)
    return root


def _clear(task_id: str = "read-contract") -> None:
    from tools.prism_workspace import clear_workspace_scope

    clear_workspace_scope(task_id)


def test_read_content_has_no_line_prefixes_by_default(tmp_path):
    root = _scope(tmp_path)
    (root / "note.txt").write_text("alpha\nbeta\ngamma\n", encoding="utf-8")
    try:
        result = payload(local.read_workspace_file_tool(str(root / "note.txt"), task_id="read-contract"))
    finally:
        _clear()

    assert result["content"] == "alpha\nbeta\ngamma"
    assert "numbered_content" not in result
    assert result["total_lines"] == 3
    assert result["truncated"] is False


def test_read_numbered_content_is_opt_in_and_follows_offset(tmp_path):
    root = _scope(tmp_path)
    (root / "note.txt").write_text("alpha\nbeta\ngamma\n", encoding="utf-8")
    try:
        result = payload(
            local.read_workspace_file_tool(
                str(root / "note.txt"),
                task_id="read-contract",
                offset=2,
                limit=1,
                include_line_numbers=True,
            )
        )
    finally:
        _clear()

    # content stays raw even when the numbered view is requested.
    assert result["content"] == "beta"
    assert result["numbered_content"] == "2|beta"
    assert result["offset"] == 2
    assert result["total_lines"] == 3
    assert result["truncated"] is True
    assert result["next_offset"] == 3


def test_read_schema_exposes_a_false_default_for_line_numbers():
    function = registry.get_definitions({"read_workspace_file"}).pop()["function"]
    parameters = function["parameters"]

    flag = parameters["properties"]["include_line_numbers"]
    assert flag["type"] == "boolean"
    assert flag["default"] is False
    assert parameters["required"] == ["path"]
    assert "numbered_content" in flag["description"]


def test_read_handler_forwards_include_line_numbers(tmp_path):
    root = _scope(tmp_path)
    (root / "note.txt").write_text("only line\n", encoding="utf-8")
    try:
        result = payload(
            local._handle_read_workspace_file(
                {"path": str(root / "note.txt"), "include_line_numbers": True},
                task_id="read-contract",
            )
        )
    finally:
        _clear()

    assert result["content"] == "only line"
    assert result["numbered_content"] == "1|only line"
