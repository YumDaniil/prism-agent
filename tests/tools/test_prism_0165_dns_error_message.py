"""0.1.6.5 ``dns_error``: name the local resolver/filter, not a tool failure.

When one hostname does not resolve while other domains do, the model must see
that cause and the checked alternatives instead of reporting a Prism bug.
"""

from __future__ import annotations

import json

import pytest

from tools import prism_web_common as common


REASON_PHRASE = (
    "локальный DNS/фильтр не разрешает этот домен; другие домены работают; "
    "это не сбой инструмента"
)


def _resolver_only_example_org(host: str) -> bool:
    return host == "example.org"


def test_reason_names_the_local_resolver_and_lists_checked_alternatives():
    reason = common.dns_failure_reason("example.com", resolver=_resolver_only_example_org)

    assert REASON_PHRASE in reason
    assert "example.org — разрешается" in reason
    assert "example.net — не разрешается" in reason
    assert "iana.org — не разрешается" in reason


def test_dns_error_text_carries_host_reason_and_alternatives():
    reason = common.dns_failure_reason("example.com", resolver=_resolver_only_example_org)
    text = common.web_error_text("dns_error", host="example.com", reason=reason)

    assert text.startswith("Не удалось разрешить имя хоста: example.com.")
    assert REASON_PHRASE in text
    assert "Проверенные альтернативы:" in text
    assert "example.org — разрешается" in text


def test_all_alternatives_failing_keeps_the_cause_and_adds_a_caution():
    reason = common.dns_failure_reason("example.com", resolver=lambda _host: False)

    assert REASON_PHRASE in reason
    assert "Проверенные альтернативы тоже не ответили" in reason
    assert "общая проблема DNS или сети" in reason
    assert "example.org — не разрешается" in reason


def test_json_error_keeps_the_reason_and_the_machine_code():
    reason = common.dns_failure_reason("example.com", resolver=_resolver_only_example_org)
    payload = json.loads(common.json_error("dns_error", host="example.com", reason=reason))

    assert payload["code"] == "dns_error"
    assert REASON_PHRASE in payload["error"]
    assert payload["reason"] == reason


def test_ensure_safe_url_raises_the_explained_dns_error(monkeypatch):
    reason = "Причина: проверено тестом"
    monkeypatch.setattr("tools.url_safety.url_safety_verdict", lambda _url: (False, "dns_error"))
    monkeypatch.setattr(common, "dns_failure_reason", lambda _host: reason)

    with pytest.raises(common.WebToolError) as excinfo:
        common.ensure_safe_url("https://example.com/page")

    assert excinfo.value.code == "dns_error"
    assert excinfo.value.params["host"] == "example.com"
    assert excinfo.value.params["reason"] == reason
    assert "https://example.com/page" not in str(excinfo.value)


def test_web_check_status_returns_the_dns_explanation(monkeypatch):
    from tools import prism_web_tools

    reason = common.dns_failure_reason("example.com", resolver=_resolver_only_example_org)

    def fail_before_connecting(_url: str) -> None:
        raise common.WebToolError("dns_error", host="example.com", reason=reason)

    monkeypatch.setattr(common, "ensure_safe_url", fail_before_connecting)
    # The server fallback also fails: the original DNS explanation must survive.
    monkeypatch.setattr(common, "server_fetch", lambda *args, **kwargs: None)
    result = json.loads(prism_web_tools.web_check_status_tool("https://example.com/page"))

    assert result["code"] == "dns_error"
    assert REASON_PHRASE in result["error"]
    assert "example.org — разрешается" in result["error"]
