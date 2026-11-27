"""0.1.7.9 ``dns_error``: name VPN/proxy interception as a second cause.

A local DNS/filter block and DNS/TLS interception by an active VPN, proxy or
antivirus look identical from ``getaddrinfo``.  The error text must not send
the user to a DNS block list only, and every code-bearing ``dns_error`` must
carry the same ``possible_causes`` list without changing its machine code.
"""

from __future__ import annotations

import json
import socket

import pytest

from tools import prism_dns_tool as dns
from tools import prism_web_common as common


VPN_PHRASE = "перехват DNS/TLS через VPN, прокси или антивирус"
VPN_HINT = "VPN-соединение"


def payload(result: str) -> dict:
    value = json.loads(result)
    assert isinstance(value, dict)
    return value


@pytest.fixture(autouse=True)
def _offline_public_check(monkeypatch):
    monkeypatch.setattr(dns, "public_resolver_lookup", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        dns,
        "public_resolver_probe",
        lambda *args, **kwargs: {
            "outcome": dns.PUBLIC_OUTCOME_UNAVAILABLE,
            "addresses": [],
            "status": None,
        },
    )


def _answer():
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0))]


# ── dns_lookup ──────────────────────────────────────────────────────────────


def test_domain_filtered_text_names_vpn_and_lists_possible_causes(monkeypatch):
    def lookup(host, port, **kwargs):
        if host == "blocked.example.com":
            raise socket.gaierror(socket.EAI_NONAME, "nodename nor servname provided")
        return _answer()

    def probe(host, record_type="A", timeout=dns.PUBLIC_RESOLVER_TIMEOUT):
        if record_type == "A":
            return {
                "outcome": dns.PUBLIC_OUTCOME_ANSWERS,
                "addresses": ["93.184.216.34"],
                "status": 0,
            }
        return {"outcome": dns.PUBLIC_OUTCOME_NODATA, "addresses": [], "status": 0}

    monkeypatch.setattr(dns.socket, "getaddrinfo", lookup)
    monkeypatch.setattr(dns, "public_resolver_probe", probe)
    result = payload(dns.dns_lookup_tool("blocked.example.com"))

    assert result["code"] == "dns_error"
    assert result["domain_filtered"] is True
    assert "блокирует именно этот домен" in result["error"]
    assert VPN_PHRASE in result["error"]
    assert VPN_HINT in result["error"]
    assert "это не сбой инструмента" in result["error"]

    causes = result["possible_causes"]
    assert isinstance(causes, list)
    assert len(causes) == 2
    assert "блокирует именно этот домен" in causes[0]
    assert VPN_PHRASE in causes[1]
    assert VPN_HINT in causes[1]


def test_general_dns_error_text_names_vpn_and_lists_possible_causes(monkeypatch):
    def lookup(host, port, **kwargs):
        raise socket.gaierror(getattr(socket, "EAI_AGAIN", -3), "temporary failure")

    monkeypatch.setattr(dns.socket, "getaddrinfo", lookup)
    result = payload(dns.dns_lookup_tool("example.com"))

    assert result["code"] == "dns_error"
    assert result["domain_filtered"] is False
    assert "контрольные домены тоже недоступны" in result["error"]
    assert VPN_PHRASE in result["error"]
    assert VPN_HINT in result["error"]

    causes = result["possible_causes"]
    assert isinstance(causes, list)
    assert len(causes) == 2
    assert "DNS-сервер" in causes[0]
    assert VPN_PHRASE in causes[1]


def test_non_dns_codes_keep_their_shape(monkeypatch):
    result = payload(dns.dns_lookup_tool("   "))

    assert result["code"] == "host_required"
    assert "possible_causes" not in result


# ── shared web-tool errors ──────────────────────────────────────────────────


def _only_example_org(host: str) -> bool:
    return host == "example.org"


def test_web_dns_reason_names_vpn_and_keeps_alternatives():
    reason = common.dns_failure_reason("example.com", resolver=_only_example_org)

    assert VPN_PHRASE in reason
    assert VPN_HINT in reason
    assert "example.org — разрешается" in reason


def test_json_error_dns_adds_possible_causes_without_changing_code():
    reason = common.dns_failure_reason("example.com", resolver=_only_example_org)
    result = json.loads(common.json_error("dns_error", host="example.com", reason=reason))

    assert result["code"] == "dns_error"
    assert result["reason"] == reason
    assert isinstance(result["possible_causes"], list)
    assert any(VPN_PHRASE in cause for cause in result["possible_causes"])
    assert any(VPN_HINT in cause for cause in result["possible_causes"])


def test_json_error_with_another_code_has_no_possible_causes():
    result = json.loads(common.json_error("timeout", timeout="5"))

    assert result["code"] == "timeout"
    assert "possible_causes" not in result


def test_error_from_exception_keeps_the_dns_code_and_adds_possible_causes():
    exc = common.WebToolError(
        "dns_error", host="example.com", reason="Причина: проверено тестом"
    )
    result = json.loads(common.error_from_exception(exc))

    assert result["code"] == "dns_error"
    assert result["error"].endswith("Причина: проверено тестом")
    assert isinstance(result["possible_causes"], list)
    assert len(result["possible_causes"]) == 2


def test_web_check_status_payload_carries_possible_causes(monkeypatch):
    from tools import prism_web_tools

    reason = common.dns_failure_reason("example.com", resolver=_only_example_org)

    def fail_before_connecting(_url: str) -> None:
        raise common.WebToolError("dns_error", host="example.com", reason=reason)

    monkeypatch.setattr(common, "ensure_safe_url", fail_before_connecting)
    monkeypatch.setattr(common, "server_fetch", lambda *args, **kwargs: None)

    result = json.loads(prism_web_tools.web_check_status_tool("https://example.com/page"))

    assert result["code"] == "dns_error"
    assert VPN_HINT in result["error"]
    assert isinstance(result["possible_causes"], list)
    assert any(VPN_PHRASE in cause for cause in result["possible_causes"])


def test_web_monitor_dns_error_carries_possible_causes():
    from tools import prism_web_monitor as monitor

    result = json.loads(monitor.error_result("dns_error", host="example.com"))

    assert result["code"] == "dns_error"
    assert VPN_PHRASE in result["error"]
    assert VPN_HINT in result["error"]
    assert isinstance(result["possible_causes"], list)
    assert any(VPN_HINT in cause for cause in result["possible_causes"])


def test_web_extract_unresolved_text_mentions_vpn(monkeypatch):
    from tools import web_tools_extract as wte

    monkeypatch.setattr(wte, "classify_dns_failure", lambda _host: "unresolved")
    text = wte.describe_extract_failure(
        "https://filtered.example/page", "backend dns failure", dns_failed=True
    )

    assert VPN_PHRASE in text
    assert VPN_HINT in text
    assert "повторите позже" in text
