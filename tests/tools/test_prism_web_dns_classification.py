"""0.1.7.16 — a local DNS refusal is classified like ``dns_lookup``.

An NXDOMAIN on the machine and a resolver/filter hiding an existing domain are
indistinguishable from the failed lookup alone.  The web transport now asks the
same public DoH classifier ``dns_lookup`` uses and reports one of three answers:

* public NXDOMAIN/NODATA → ``code="nxdomain"``, "домен не существует", and no
  filter wording anywhere in the payload;
* public addresses while the local lookup is dead → ``dns_error`` with
  ``domain_filtered=true`` and the existing local-filter text;
* DoH unavailable → ``dns_error`` with neutral wording that names neither cause.

A confirmed ``nxdomain`` must never enter the 60-second local-transport failure
cache: the name is missing, not the local transport broken.
"""

from __future__ import annotations

import json

import pytest

from tools import prism_dns_tool as dns
from tools import prism_web_common as common
from tools import prism_web_tools as web
from tools import url_safety
from tools.prism_web_common import Fetched

MISSING_HOST = "no-such-host.invalid"
PAGE_URL = f"https://{MISSING_HOST}/page"


def _probe_value(value):
    """Turn a short outcome label into the shape ``public_resolver_probe`` returns."""
    if isinstance(value, list):
        return {
            "outcome": dns.PUBLIC_OUTCOME_ANSWERS,
            "addresses": list(value),
            "status": 0,
        }
    if value == dns.PUBLIC_OUTCOME_NXDOMAIN:
        return {"outcome": dns.PUBLIC_OUTCOME_NXDOMAIN, "addresses": [], "status": 3}
    if value == dns.PUBLIC_OUTCOME_NODATA:
        return {"outcome": dns.PUBLIC_OUTCOME_NODATA, "addresses": [], "status": 0}
    return {"outcome": dns.PUBLIC_OUTCOME_UNAVAILABLE, "addresses": [], "status": None}


def install_public_verdict(monkeypatch, outcomes: dict[str, object]) -> list[tuple[str, str]]:
    """Route the shared DoH probe to fixed outcomes; record the queries."""
    calls: list[tuple[str, str]] = []

    def fake(host, record_type="A", timeout=dns.PUBLIC_RESOLVER_TIMEOUT):
        calls.append((host, record_type))
        return _probe_value(outcomes.get(record_type, dns.PUBLIC_OUTCOME_UNAVAILABLE))

    monkeypatch.setattr(dns, "public_resolver_probe", fake)
    return calls


def install_local_dns_refusal(monkeypatch) -> list[str]:
    """Every URL fails the SSRF pre-flight with the local ``dns_error`` verdict."""
    calls: list[str] = []

    def verdict(url: str):
        calls.append(url)
        return False, "dns_error"

    monkeypatch.setattr(url_safety, "url_safety_verdict", verdict)
    return calls


@pytest.fixture
def fast_alternatives(monkeypatch):
    """Keep ``dns_failure_reason`` deterministic: one alternative resolves."""
    monkeypatch.setattr(
        common,
        "dns_alternatives_report",
        lambda host, resolver=None: (["example.org"], [], []),
    )


def _assert_no_filter_wording(text: str) -> None:
    lowered = text.casefold()
    assert "фильтр" not in lowered
    assert "блокирует" not in lowered


class TestNxdomainBranch:
    def test_public_nxdomain_becomes_nxdomain_without_filter_words(self, monkeypatch):
        calls = install_public_verdict(
            monkeypatch,
            {
                "A": dns.PUBLIC_OUTCOME_NXDOMAIN,
                "AAAA": dns.PUBLIC_OUTCOME_NXDOMAIN,
            },
        )
        install_local_dns_refusal(monkeypatch)

        with pytest.raises(common.WebToolError) as caught:
            common.ensure_safe_url(PAGE_URL)

        error = caught.value
        assert error.code == "nxdomain"
        assert "домен не существует" in str(error)
        _assert_no_filter_wording(str(error))
        assert calls == [(MISSING_HOST, "A"), (MISSING_HOST, "AAAA")]

        payload = json.loads(common.error_from_exception(error))
        assert payload["code"] == "nxdomain"
        assert payload["error"] == str(error)
        assert payload["domain_filtered"] is False
        assert payload["possible_causes"]
        for cause in payload["possible_causes"]:
            _assert_no_filter_wording(cause)

    def test_public_nodata_is_also_a_missing_name(self, monkeypatch):
        install_public_verdict(
            monkeypatch,
            {
                "A": dns.PUBLIC_OUTCOME_NODATA,
                "AAAA": dns.PUBLIC_OUTCOME_NODATA,
            },
        )
        install_local_dns_refusal(monkeypatch)

        with pytest.raises(common.WebToolError) as caught:
            common.ensure_safe_url(PAGE_URL)

        assert caught.value.code == "nxdomain"
        assert "домен не существует" in str(caught.value)

    def test_the_public_check_is_skipped_for_intranet_names(self, monkeypatch):
        calls = install_public_verdict(
            monkeypatch,
            {
                "A": dns.PUBLIC_OUTCOME_NXDOMAIN,
                "AAAA": dns.PUBLIC_OUTCOME_NXDOMAIN,
            },
        )
        install_local_dns_refusal(monkeypatch)

        with pytest.raises(common.WebToolError) as caught:
            common.ensure_safe_url("http://printer.lan/status")

        assert caught.value.code == "dns_error"
        assert calls == [], "an intranet hostname must never reach a public resolver"
        _assert_no_filter_wording(str(caught.value))


class TestDomainFilteredBranch:
    def test_public_answers_keep_dns_error_with_the_current_filter_text(
        self, monkeypatch, fast_alternatives
    ):
        install_public_verdict(
            monkeypatch,
            {"A": ["93.184.216.34"], "AAAA": dns.PUBLIC_OUTCOME_NODATA},
        )
        install_local_dns_refusal(monkeypatch)

        with pytest.raises(common.WebToolError) as caught:
            common.ensure_safe_url("https://blocked.example.com/")

        error = caught.value
        assert error.code == "dns_error"
        assert error.params["domain_filtered"] is True
        assert "локальный DNS/фильтр не разрешает этот домен" in str(error)
        assert "это не сбой инструмента" in str(error)
        assert "Проверенные альтернативы: example.org — разрешается" in str(error)
        assert "домен не существует" not in str(error)
        assert error.params["public_resolver"] == {
            "name": dns.PUBLIC_RESOLVER_NAME,
            "answers": {"A": ["93.184.216.34"]},
        }

        payload = json.loads(common.error_from_exception(error))
        assert payload["code"] == "dns_error"
        assert payload["domain_filtered"] is True
        assert "блокирует именно этот домен" in payload["possible_causes"][0]
        assert payload["public_resolver"]["answers"] == {"A": ["93.184.216.34"]}


class TestUnavailableDohBranch:
    def test_unavailable_doh_stays_neutral(self, monkeypatch):
        install_public_verdict(
            monkeypatch,
            {
                "A": dns.PUBLIC_OUTCOME_UNAVAILABLE,
                "AAAA": dns.PUBLIC_OUTCOME_UNAVAILABLE,
            },
        )
        install_local_dns_refusal(monkeypatch)

        with pytest.raises(common.WebToolError) as caught:
            common.ensure_safe_url(PAGE_URL)

        error = caught.value
        assert error.code == "dns_error"
        assert "причину установить не удалось" in str(error)
        assert "публичная DoH-проверка недоступна" in str(error)
        assert "domain_filtered" not in error.params
        assert "домен не существует" not in str(error)
        _assert_no_filter_wording(str(error))

        payload = json.loads(common.error_from_exception(error))
        assert payload["code"] == "dns_error"
        assert "domain_filtered" not in payload
        assert "домен не существует" not in payload["error"]
        for cause in payload["possible_causes"]:
            _assert_no_filter_wording(cause)


class TestTransportCache:
    def test_remember_refuses_to_store_nxdomain(self):
        error = common.WebToolError("nxdomain", host=MISSING_HOST)

        assert common.remember_local_transport_failure(PAGE_URL, error) is None
        assert common.remember_local_transport_failure(PAGE_URL, error, reason="nxdomain") is None
        assert common.cached_local_failure(PAGE_URL) is None

    def test_local_error_payload_keeps_the_nxdomain_code(self):
        error = common.WebToolError("nxdomain", host=MISSING_HOST)

        payload = common.local_error_payload(error)

        assert payload == {"code": "nxdomain", "message": str(error)}
        assert "домен не существует" in payload["message"]
        _assert_no_filter_wording(payload["message"])

    def test_web_check_status_returns_nxdomain_and_keeps_the_host_out_of_the_cache(
        self, monkeypatch
    ):
        install_public_verdict(
            monkeypatch,
            {
                "A": dns.PUBLIC_OUTCOME_NXDOMAIN,
                "AAAA": dns.PUBLIC_OUTCOME_NXDOMAIN,
            },
        )
        verdicts = install_local_dns_refusal(monkeypatch)

        def server_must_not_run(*args, **kwargs):
            raise AssertionError("a nonexistent domain must not be retried server-side")

        monkeypatch.setattr(common, "server_fetch", server_must_not_run)

        first = json.loads(web.web_check_status_tool(PAGE_URL))
        assert first["ok"] is False
        assert first["reachable"] is False
        assert first["status"] is None
        assert first["code"] == "nxdomain"
        assert "домен не существует" in first["error"]
        _assert_no_filter_wording(first["error"])
        assert "transport_cache" not in first
        assert common.cached_local_failure(PAGE_URL) is None

        second = json.loads(web.web_check_status_tool(PAGE_URL))
        assert second["code"] == "nxdomain"
        assert len(verdicts) == 2, "each call must still try the local resolver"

    def test_fetch_with_fallback_does_not_send_nxdomain_to_the_server(self, monkeypatch):
        install_public_verdict(
            monkeypatch,
            {
                "A": dns.PUBLIC_OUTCOME_NXDOMAIN,
                "AAAA": dns.PUBLIC_OUTCOME_NXDOMAIN,
            },
        )
        install_local_dns_refusal(monkeypatch)
        server_calls: list[str] = []
        monkeypatch.setattr(
            common, "server_fetch", lambda url, **kwargs: server_calls.append(url)
        )

        with pytest.raises(common.WebToolError) as caught:
            common.fetch_with_fallback(PAGE_URL, timeout=1, server_timeout=1)

        assert caught.value.code == "nxdomain"
        assert server_calls == []
        assert common.cached_local_failure(PAGE_URL) is None

    def test_domain_filtered_still_uses_the_server_and_marks_the_local_error(
        self, monkeypatch, fast_alternatives
    ):
        install_public_verdict(
            monkeypatch, {"A": ["93.184.216.34"], "AAAA": dns.PUBLIC_OUTCOME_NODATA}
        )
        install_local_dns_refusal(monkeypatch)

        def fake_server(url, **kwargs):
            return Fetched(
                status=200,
                headers={"content-type": "text/html; charset=utf-8"},
                body=b"<html><head><title>Remote</title></head></html>",
                final_url=url,
                transport=common.SERVER_FETCH,
            )

        monkeypatch.setattr(common, "server_fetch", fake_server)

        result = json.loads(web.web_check_status_tool("https://blocked.example.com/"))

        assert result["source"] == "server_fetch"
        assert result["degradation"]["reason"] == "dns_error"
        assert result["local_error"]["code"] == "dns_error"
        assert result["local_error"]["domain_filtered"] is True
        assert "локальный DNS/фильтр не разрешает этот домен" in result["local_error"]["message"]
        assert common.cached_local_failure("https://blocked.example.com/") is not None

    def test_a_replayed_filtered_failure_keeps_the_structured_flag(
        self, monkeypatch, fast_alternatives
    ):
        install_public_verdict(
            monkeypatch, {"A": ["93.184.216.34"], "AAAA": dns.PUBLIC_OUTCOME_NODATA}
        )
        install_local_dns_refusal(monkeypatch)
        monkeypatch.setattr(
            common,
            "server_fetch",
            lambda url, **kwargs: Fetched(
                status=200,
                headers={"content-type": "text/html"},
                body=b"<html></html>",
                final_url=url,
                transport=common.SERVER_FETCH,
            ),
        )
        web.web_check_status_tool("https://blocked.example.com/")

        # The second call is served from the short-lived failure cache and the
        # server path is gone: the replayed error must still say "filtered".
        monkeypatch.setattr(common, "server_fetch", lambda *args, **kwargs: None)
        replayed = json.loads(web.web_check_status_tool("https://blocked.example.com/"))

        assert replayed["code"] == "dns_error"
        assert replayed["domain_filtered"] is True
        assert replayed["public_resolver"]["answers"] == {"A": ["93.184.216.34"]}
