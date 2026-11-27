"""DNS lookup tool: address shaping, IDNA, error codes and the no-socket rule."""

from __future__ import annotations

import json
import socket
import time

import pytest

from tools import prism_dns_tool as dns


def payload(result: str) -> dict:
    value = json.loads(result)
    assert isinstance(value, dict)
    return value


@pytest.fixture(autouse=True)
def _no_live_public_check(monkeypatch):
    """Every test is offline: public checks report "unavailable" by default."""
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


def fake_answers(host: str, port, **kwargs):
    """One A, one AAAA and a duplicate A, in resolver order."""
    return [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0)),
        (socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("2606:2800:220:1:248:1893:25c8:1946", 0, 0, 0)),
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0)),
    ]


@pytest.fixture
def resolver(monkeypatch):
    calls: list[tuple] = []

    def lookup(host, port, **kwargs):
        calls.append((host, port, kwargs))
        return fake_answers(host, port, **kwargs)

    monkeypatch.setattr(dns.socket, "getaddrinfo", lookup)
    return calls


class TestAddresses:
    def test_default_returns_a_and_aaaa_deduped(self, resolver):
        result = payload(dns.dns_lookup_tool("example.com"))

        assert result["ok"] is True
        assert result["count"] == 2
        assert [item["type"] for item in result["addresses"]] == ["A", "AAAA"]
        assert result["addresses"][0]["address"] == "93.184.216.34"
        assert result["queried"] == ["A", "AAAA"]

    def test_a_only(self, resolver):
        result = payload(dns.dns_lookup_tool("example.com", types=["A"]))

        assert result["count"] == 1
        assert result["addresses"][0]["type"] == "A"

    def test_aaaa_only_accepts_a_comma_string(self, resolver):
        result = payload(dns.dns_lookup_tool("example.com", types="aaaa"))

        assert result["count"] == 1
        assert result["addresses"][0]["type"] == "AAAA"
        assert result["addresses"][0]["family"] == "IPv6"

    def test_ipv4_alias_is_accepted(self, resolver):
        result = payload(dns.dns_lookup_tool("example.com", types="IPv4"))

        assert result["queried"] == ["A"]

    def test_canonical_name_is_reported(self, monkeypatch):
        def lookup(host, port, **kwargs):
            return [
                (socket.AF_INET, socket.SOCK_STREAM, 6, "real.example.net", ("93.184.216.34", 0)),
            ]

        monkeypatch.setattr(dns.socket, "getaddrinfo", lookup)
        result = payload(dns.dns_lookup_tool("www.example.com"))

        assert result["canonical_name"] == "real.example.net"

    def test_requested_family_without_answers_is_not_an_error(self, monkeypatch):
        def lookup(host, port, **kwargs):
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0))]

        monkeypatch.setattr(dns.socket, "getaddrinfo", lookup)
        result = payload(dns.dns_lookup_tool("example.com", types="AAAA"))

        assert result["ok"] is True
        assert result["count"] == 0
        assert "не найдены" in result["note"]


class TestHostNormalization:
    def test_idn_is_converted_to_ascii(self, resolver):
        dns.dns_lookup_tool("пример.рф")

        assert resolver[0][0] == "xn--e1afmkfd.xn--p1ai"

    def test_full_url_uses_only_the_host(self, resolver):
        result = payload(dns.dns_lookup_tool("https://Example.COM:8443/path?q=1#frag"))

        assert result["host"] == "example.com"
        assert resolver[0][0] == "example.com"

    def test_host_with_port_loses_the_port(self, resolver):
        assert payload(dns.dns_lookup_tool("example.com:443"))["host"] == "example.com"

    def test_trailing_dot_is_dropped(self, resolver):
        assert payload(dns.dns_lookup_tool("example.com."))["host"] == "example.com"

    def test_ipv4_literal_needs_no_resolver(self, monkeypatch):
        def explode(*args, **kwargs):
            raise AssertionError("a literal must not reach getaddrinfo")

        monkeypatch.setattr(dns.socket, "getaddrinfo", explode)
        result = payload(dns.dns_lookup_tool("127.0.0.1"))

        assert result["ok"] is True
        assert result["literal"] is True
        assert result["addresses"] == [
            {"address": "127.0.0.1", "family": "IPv4", "type": "A"}
        ]

    def test_ipv6_literal_is_typed_correctly(self, monkeypatch):
        monkeypatch.setattr(dns.socket, "getaddrinfo", lambda *a, **k: [])
        result = payload(dns.dns_lookup_tool("::1"))

        assert result["addresses"] == [{"address": "::1", "family": "IPv6", "type": "AAAA"}]

    def test_bracketed_ipv6_is_accepted(self, monkeypatch):
        monkeypatch.setattr(dns.socket, "getaddrinfo", lambda *a, **k: [])
        assert payload(dns.dns_lookup_tool("[2001:db8::1]"))["host"] == "2001:db8::1"

    def test_literal_outside_the_requested_type_is_empty(self, monkeypatch):
        monkeypatch.setattr(dns.socket, "getaddrinfo", lambda *a, **k: [])
        result = payload(dns.dns_lookup_tool("127.0.0.1", types="AAAA"))

        assert result["ok"] is True
        assert result["count"] == 0

    def test_no_socket_is_created_or_bound(self, resolver, monkeypatch):
        def explode(*args, **kwargs):
            raise AssertionError("dns_lookup must not create sockets")

        monkeypatch.setattr(dns.socket, "socket", explode)

        assert payload(dns.dns_lookup_tool("example.com"))["ok"] is True


class TestErrors:
    def test_nonexistent_intranet_name_is_a_dns_error(self, monkeypatch):
        def lookup(host, port, **kwargs):
            raise socket.gaierror(socket.EAI_NONAME, "nodename nor servname provided")

        monkeypatch.setattr(dns.socket, "getaddrinfo", lookup)
        result = payload(dns.dns_lookup_tool("no-such-host.lan"))

        assert result["ok"] is False
        assert result["code"] == "dns_error"
        assert "no-such-host.lan" in result["error"]
        assert "домена нет" in result["error"]

    def test_temporary_resolver_failure_is_explained(self, monkeypatch):
        def lookup(host, port, **kwargs):
            raise socket.gaierror(getattr(socket, "EAI_AGAIN", -3), "temporary failure")

        monkeypatch.setattr(dns.socket, "getaddrinfo", lookup)
        result = payload(dns.dns_lookup_tool("example.com"))

        assert result["code"] == "dns_error"
        assert "временно недоступен" in result["error"]

    def test_hung_resolver_times_out_with_dns_error(self, monkeypatch):
        def lookup(host, port, **kwargs):
            time.sleep(0.6)
            return fake_answers(host, port, **kwargs)

        monkeypatch.setattr(dns.socket, "getaddrinfo", lookup)
        result = payload(dns.dns_lookup_tool("slow.example", timeout=0.1))

        assert result["code"] == "dns_error"
        assert result.get("timed_out") is True
        assert "не ответил" in result["error"]

    def test_empty_host(self):
        result = payload(dns.dns_lookup_tool("   "))

        assert result["code"] == "host_required"

    @pytest.mark.parametrize("host", ["bad host", "http://", "exa/mple.com", "a" * 64 + ".com"])
    def test_malformed_host_is_rejected(self, host):
        result = payload(dns.dns_lookup_tool(host))

        assert result["code"] == "host_invalid"
        assert result["ok"] is False

    def test_overlong_host_is_rejected(self):
        host = ".".join(["a" * 60] * 5)

        assert payload(dns.dns_lookup_tool(host))["code"] == "host_too_long"

    @pytest.mark.parametrize("record", ["MX", "TXT", "SRV"])
    def test_unknown_record_type_is_rejected(self, record):
        result = payload(dns.dns_lookup_tool("example.com", types=record))

        assert result["code"] == "record_type_invalid"
        assert record in result["error"]

    @pytest.mark.parametrize("value", [0, -1, "abc", 31])
    def test_invalid_timeout_is_rejected(self, value):
        result = payload(dns.dns_lookup_tool("example.com", timeout=value))

        assert result["code"] == "timeout_invalid"

    def test_error_text_is_russian(self):
        result = payload(dns.dns_lookup_tool(""))

        assert any("а" <= ch.lower() <= "я" for ch in result["error"])


# ── resolver provenance and substitution warnings ───────────────────────────

_REAL_PUBLIC_LOOKUP = dns.public_resolver_lookup
_REAL_PUBLIC_PROBE = dns.public_resolver_probe


def _install_public(monkeypatch, mapping: dict[str, list[str]], calls: list | None = None):
    def fake(host, record_type="A", timeout=dns.PUBLIC_RESOLVER_TIMEOUT):
        if calls is not None:
            calls.append((host, record_type))
        return mapping.get(record_type)

    monkeypatch.setattr(dns, "public_resolver_lookup", fake)


def _install_probe(monkeypatch, outcomes: dict[str, object]) -> list[tuple[str, str]]:
    """Route public DoH probes to fixed outcomes; lists mean addresses."""
    calls: list[tuple[str, str]] = []

    def fake(host, record_type="A", timeout=dns.PUBLIC_RESOLVER_TIMEOUT):
        calls.append((host, record_type))
        value = outcomes.get(record_type, dns.PUBLIC_OUTCOME_UNAVAILABLE)
        if isinstance(value, list):
            return {
                "outcome": dns.PUBLIC_OUTCOME_ANSWERS,
                "addresses": list(value),
                "status": 0,
            }
        status = 3 if value == dns.PUBLIC_OUTCOME_NXDOMAIN else 0
        return {"outcome": value, "addresses": [], "status": status}

    monkeypatch.setattr(dns, "public_resolver_probe", fake)
    return calls


class TestNxdomainPublicVerdict:
    """A missing name and a locally filtered name look identical on the host."""

    @staticmethod
    def _local_nxdomain(monkeypatch, host: str = "missing.example.com") -> str:
        def lookup(name, port, **kwargs):
            if name == host:
                raise socket.gaierror(socket.EAI_NONAME, "nodename nor servname provided")
            return _answer("93.184.216.34")

        monkeypatch.setattr(dns.socket, "getaddrinfo", lookup)
        return host

    def test_public_nxdomain_returns_nxdomain_code(self, monkeypatch):
        host = self._local_nxdomain(monkeypatch)
        calls = _install_probe(
            monkeypatch,
            {"A": dns.PUBLIC_OUTCOME_NXDOMAIN, "AAAA": dns.PUBLIC_OUTCOME_NXDOMAIN},
        )

        result = payload(dns.dns_lookup_tool(host))

        assert result["ok"] is False
        assert result["code"] == "nxdomain"
        assert result["domain_filtered"] is False
        assert "домен не существует" in result["error"]
        causes = result["possible_causes"]
        assert isinstance(causes, list) and causes
        assert not any("фильтр" in cause.casefold() for cause in causes)
        assert not any("блокирует" in cause.casefold() for cause in causes)
        assert "checked_domains" not in result
        assert "timed_out" not in result
        # The public check runs on every local NXDOMAIN, not only when the
        # control domains happen to answer.
        assert calls == [(host, "A"), (host, "AAAA")]

    def test_reserved_invalid_tld_is_verified_publicly(self, monkeypatch):
        host = self._local_nxdomain(monkeypatch, "no-such-host.invalid")
        calls = _install_probe(
            monkeypatch,
            {"A": dns.PUBLIC_OUTCOME_NXDOMAIN, "AAAA": dns.PUBLIC_OUTCOME_NXDOMAIN},
        )

        result = payload(dns.dns_lookup_tool(host))

        assert result["code"] == "nxdomain"
        assert "домен не существует" in result["error"]
        assert calls == [(host, "A"), (host, "AAAA")]

    def test_intranet_name_is_not_sent_to_a_public_resolver(self, monkeypatch):
        host = self._local_nxdomain(monkeypatch, "printer.lan")
        calls = _install_probe(
            monkeypatch,
            {"A": dns.PUBLIC_OUTCOME_NXDOMAIN, "AAAA": dns.PUBLIC_OUTCOME_NXDOMAIN},
        )

        result = payload(dns.dns_lookup_tool(host))

        assert calls == []
        assert result["code"] == "dns_error"
        assert "domain_filtered" not in result

    def test_public_nodata_also_means_the_domain_does_not_exist(self, monkeypatch):
        host = self._local_nxdomain(monkeypatch)
        _install_probe(
            monkeypatch,
            {"A": dns.PUBLIC_OUTCOME_NODATA, "AAAA": dns.PUBLIC_OUTCOME_NODATA},
        )

        result = payload(dns.dns_lookup_tool(host))

        assert result["code"] == "nxdomain"
        assert result["domain_filtered"] is False
        assert "домен не существует" in result["error"]

    def test_public_addresses_prove_local_filtering(self, monkeypatch):
        host = self._local_nxdomain(monkeypatch)
        _install_probe(
            monkeypatch,
            {"A": ["93.184.216.34"], "AAAA": dns.PUBLIC_OUTCOME_NODATA},
        )

        result = payload(dns.dns_lookup_tool(host))

        assert result["code"] == "dns_error"
        assert result["domain_filtered"] is True
        assert "блокирует именно этот домен" in result["error"]
        assert "это не сбой инструмента" in result["error"]
        assert result["public_resolver"] == {
            "name": "cloudflare-dns.com",
            "answers": {"A": ["93.184.216.34"]},
        }
        assert [item["host"] for item in result["checked_domains"]] == [
            "example.org", "ya.ru",
        ]

    def test_one_public_answer_is_enough_when_the_other_query_is_lost(self, monkeypatch):
        host = self._local_nxdomain(monkeypatch)
        _install_probe(
            monkeypatch,
            {"A": ["93.184.216.34"], "AAAA": dns.PUBLIC_OUTCOME_UNAVAILABLE},
        )

        result = payload(dns.dns_lookup_tool(host))

        assert result["domain_filtered"] is True
        assert result["public_resolver"]["answers"] == {"A": ["93.184.216.34"]}

    def test_unavailable_public_check_stays_neutral(self, monkeypatch):
        host = self._local_nxdomain(monkeypatch)
        _install_probe(
            monkeypatch,
            {
                "A": dns.PUBLIC_OUTCOME_UNAVAILABLE,
                "AAAA": dns.PUBLIC_OUTCOME_UNAVAILABLE,
            },
        )

        result = payload(dns.dns_lookup_tool(host))

        assert result["code"] == "dns_error"
        assert "не разрешается локально; причину установить не удалось" in result["error"]
        assert "domain_filtered" not in result
        assert "блокирует именно этот домен" not in result["error"]
        assert "домен не существует" not in result["error"]
        assert "timed_out" not in result

    def test_a_crashing_public_probe_does_not_fail_the_lookup(self, monkeypatch):
        host = self._local_nxdomain(monkeypatch)

        def explode(*args, **kwargs):
            raise RuntimeError("probe crashed")

        monkeypatch.setattr(dns, "public_resolver_probe", explode)

        result = payload(dns.dns_lookup_tool(host))

        assert result["code"] == "dns_error"
        assert "не разрешается локально; причину установить не удалось" in result["error"]

    def test_disabled_public_check_is_neutral_and_sends_no_request(self, monkeypatch):
        monkeypatch.setenv(dns.PUBLIC_CHECK_ENV, "0")
        monkeypatch.setattr(dns, "public_resolver_probe", _REAL_PUBLIC_PROBE)
        host = self._local_nxdomain(monkeypatch)

        def explode(*args, **kwargs):
            raise AssertionError("a disabled public check must not open a connection")

        monkeypatch.setattr(dns.urllib.request, "urlopen", explode)

        result = payload(dns.dns_lookup_tool(host))

        assert result["code"] == "dns_error"
        assert "не разрешается локально; причину установить не удалось" in result["error"]
        assert "domain_filtered" not in result


def _answer(*values: str):
    infos = []
    for value in values:
        if ":" in value:
            infos.append(
                (socket.AF_INET6, socket.SOCK_STREAM, 6, "", (value, 0, 0, 0))
            )
        else:
            infos.append((socket.AF_INET, socket.SOCK_STREAM, 6, "", (value, 0)))
    return infos


class TestResolverProvenance:
    def test_normal_lookup_is_labeled_system(self, resolver):
        result = payload(dns.dns_lookup_tool("example.com"))

        assert result["resolver"] == "system"

    def test_literal_needs_no_resolver_and_says_so(self, monkeypatch):
        monkeypatch.setattr(dns.socket, "getaddrinfo", lambda *a, **k: [])
        result = payload(dns.dns_lookup_tool("127.0.0.1"))

        assert result["resolver"] == "literal"
        assert "warning" not in result


class TestSubstitutionWarning:
    def test_non_public_answer_warns_without_claiming_substitution(self, monkeypatch):
        public_calls: list = []

        def lookup(host, port, **kwargs):
            return _answer("10.0.0.5")

        monkeypatch.setattr(dns.socket, "getaddrinfo", lookup)
        _install_public(monkeypatch, {"A": ["93.184.216.34"]}, public_calls)

        result = payload(dns.dns_lookup_tool("intranet.example.com"))

        assert result["ok"] is True
        assert result["resolver"] == "system"
        assert result["addresses"] == [
            {"address": "10.0.0.5", "family": "IPv4", "type": "A"}
        ]
        assert "10.0.0.5" in result["warning"]
        assert "непубличный" in result["warning"]
        assert "не доказывает подмену" in result["warning"]
        assert public_calls == [], "the offline heuristic already has a basis"

    def test_ipv6_ula_is_warned_too(self, monkeypatch):
        def lookup(host, port, **kwargs):
            return _answer("fd00::1")

        monkeypatch.setattr(dns.socket, "getaddrinfo", lookup)
        result = payload(dns.dns_lookup_tool("nas.example.com", types="AAAA"))

        assert "fd00::1" in result["warning"]
        assert "непубличный" in result["warning"]

    def test_mismatch_with_public_resolver_cites_both_sides(self, monkeypatch):
        def lookup(host, port, **kwargs):
            return _answer("8.47.69.0")

        monkeypatch.setattr(dns.socket, "getaddrinfo", lookup)
        _install_public(
            monkeypatch, {"A": ["104.20.21.8", "172.66.175.59"]}
        )

        result = payload(dns.dns_lookup_tool("example.net", types="A"))

        warning = result["warning"]
        assert "8.47.69.0" in warning
        assert "104.20.21.8" in warning
        assert "cloudflare-dns.com" in warning
        assert "не доказывает подмену" in warning
        assert result["public_resolver"] == {
            "name": "cloudflare-dns.com",
            "answers": {"A": ["104.20.21.8", "172.66.175.59"]},
        }

    def test_matching_public_answer_has_no_warning(self, monkeypatch):
        def lookup(host, port, **kwargs):
            return _answer("93.184.216.34")

        monkeypatch.setattr(dns.socket, "getaddrinfo", lookup)
        _install_public(monkeypatch, {"A": ["93.184.216.34"]})

        result = payload(dns.dns_lookup_tool("example.com", types="A"))

        assert "warning" not in result
        assert result["public_resolver"]["answers"] == {"A": ["93.184.216.34"]}

    def test_unavailable_public_resolver_adds_nothing(self, resolver):
        result = payload(dns.dns_lookup_tool("example.com"))

        assert result["resolver"] == "system"
        assert "warning" not in result
        assert "public_resolver" not in result

    @pytest.mark.parametrize("host", ["router", "printer.local"])
    def test_local_names_do_not_warn_on_private_answers(self, monkeypatch, host):
        public_calls: list = []

        def lookup(name, port, **kwargs):
            return _answer("192.168.1.20")

        monkeypatch.setattr(dns.socket, "getaddrinfo", lookup)
        _install_public(monkeypatch, {"A": ["93.184.216.34"]}, public_calls)

        result = payload(dns.dns_lookup_tool(host))

        assert result["addresses"][0]["address"] == "192.168.1.20"
        assert "warning" not in result
        assert public_calls == []

    def test_a_broken_optional_check_never_fails_the_lookup(self, monkeypatch, resolver):
        def explode(*args, **kwargs):
            raise RuntimeError("warning check crashed")

        monkeypatch.setattr(dns, "substitution_warnings", explode)

        result = payload(dns.dns_lookup_tool("example.com"))

        assert result["ok"] is True
        assert result["resolver"] == "system"
        assert "warning" not in result


class FakeResponse:
    def __init__(self, body: bytes) -> None:
        self._body = body

    def read(self, _limit: int = -1) -> bytes:
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *args) -> bool:
        return False


class TestPublicResolverLookup:
    @pytest.fixture(autouse=True)
    def _enable_public_check(self, monkeypatch, _no_live_public_check):
        monkeypatch.setenv("PRISM_DNS_PUBLIC_CHECK", "1")
        # Exercise the real parser behind both public-check entry points.
        monkeypatch.setattr(dns, "public_resolver_probe", _REAL_PUBLIC_PROBE)
        monkeypatch.setattr(dns, "public_resolver_lookup", _REAL_PUBLIC_LOOKUP)

    def test_parses_a_doh_json_answer(self, monkeypatch):
        seen: list[tuple[str, float]] = []

        def fake_urlopen(request, timeout=None):
            seen.append((request.full_url, timeout))
            body = {
                "Status": 0,
                "Answer": [
                    {"name": "example.net.", "type": 5, "data": "example.net.cdn.test."},
                    {"name": "example.net.", "type": 1, "data": "104.20.21.8"},
                    {"name": "example.net.", "type": 1, "data": "104.20.21.8"},
                    {"name": "example.net.", "type": 28, "data": "2606:4700::1"},
                ],
            }
            return FakeResponse(json.dumps(body).encode("utf-8"))

        monkeypatch.setattr(dns.urllib.request, "urlopen", fake_urlopen)

        assert _REAL_PUBLIC_LOOKUP("example.net", "A", timeout=0.9) == ["104.20.21.8"]
        assert "name=example.net" in seen[0][0]
        assert "type=A" in seen[0][0]
        assert seen[0][1] == 0.9

    def test_http_failure_returns_none(self, monkeypatch):
        def fail(*args, **kwargs):
            raise OSError("blocked")

        monkeypatch.setattr(dns.urllib.request, "urlopen", fail)

        assert _REAL_PUBLIC_LOOKUP("example.net") is None

    def test_non_zero_status_returns_none(self, monkeypatch):
        monkeypatch.setattr(
            dns.urllib.request,
            "urlopen",
            lambda *a, **k: FakeResponse(json.dumps({"Status": 2}).encode("utf-8")),
        )

        assert _REAL_PUBLIC_LOOKUP("no-such-host.invalid") is None

    def test_nodata_answer_is_an_empty_list(self, monkeypatch):
        monkeypatch.setattr(
            dns.urllib.request,
            "urlopen",
            lambda *a, **k: FakeResponse(json.dumps({"Status": 0}).encode("utf-8")),
        )

        assert _REAL_PUBLIC_LOOKUP("example.net", "A") == []

    def test_probe_classifies_nxdomain_separately(self, monkeypatch):
        monkeypatch.setattr(
            dns.urllib.request,
            "urlopen",
            lambda *a, **k: FakeResponse(json.dumps({"Status": 3}).encode("utf-8")),
        )

        probe = _REAL_PUBLIC_PROBE("no-such-host.invalid", "A")

        assert probe["outcome"] == dns.PUBLIC_OUTCOME_NXDOMAIN
        assert probe["status"] == 3
        assert probe["addresses"] == []

    def test_probe_returns_addresses_and_nodata(self, monkeypatch):
        bodies = {
            "A": {"Status": 0, "Answer": [{"type": 1, "data": "93.184.216.34"}]},
            "AAAA": {"Status": 0},
        }
        monkeypatch.setattr(
            dns.urllib.request,
            "urlopen",
            lambda request, timeout=None: FakeResponse(
                json.dumps(bodies["AAAA" if "type=AAAA" in request.full_url else "A"]).encode(
                    "utf-8"
                )
            ),
        )

        assert _REAL_PUBLIC_PROBE("example.com", "A") == {
            "outcome": dns.PUBLIC_OUTCOME_ANSWERS,
            "addresses": ["93.184.216.34"],
            "status": 0,
        }
        assert _REAL_PUBLIC_PROBE("example.com", "AAAA")["outcome"] == dns.PUBLIC_OUTCOME_NODATA

    def test_probe_reports_servfail_as_unavailable(self, monkeypatch):
        monkeypatch.setattr(
            dns.urllib.request,
            "urlopen",
            lambda *a, **k: FakeResponse(json.dumps({"Status": 2}).encode("utf-8")),
        )

        probe = _REAL_PUBLIC_PROBE("example.com", "A")

        assert probe["outcome"] == dns.PUBLIC_OUTCOME_UNAVAILABLE
        assert probe["status"] == 2

    def test_system_answer_missing_from_public_nodata_basis_is_a_warning(self, monkeypatch):
        def lookup(host, port, **kwargs):
            return _answer("93.184.216.34")

        monkeypatch.setattr(dns.socket, "getaddrinfo", lookup)
        _install_public(monkeypatch, {"A": []})

        result = payload(dns.dns_lookup_tool("example.com", types="A"))

        assert "93.184.216.34" in result["warning"]
        assert "отсутствуют" in result["warning"]
        assert "не доказывает подмену" in result["warning"]
        assert result["public_resolver"]["answers"] == {"A": []}

    def test_env_switch_disables_the_public_request(self, monkeypatch):
        monkeypatch.setenv(dns.PUBLIC_CHECK_ENV, "0")

        def explode(*args, **kwargs):
            raise AssertionError("the public resolver must not be contacted")

        monkeypatch.setattr(dns.urllib.request, "urlopen", explode)

        assert _REAL_PUBLIC_LOOKUP("example.net") is None


# ── default-on public cross-check ────────────────────────────────────────────

class TestPublicCheckDefault:
    """The DoH cross-check runs without configuration; env 0 turns it off."""

    @pytest.fixture(autouse=True)
    def _real_public_check(self, monkeypatch, _no_live_public_check):
        monkeypatch.setattr(dns, "public_resolver_probe", _REAL_PUBLIC_PROBE)
        monkeypatch.setattr(dns, "public_resolver_lookup", _REAL_PUBLIC_LOOKUP)

    def test_enabled_when_env_is_unset(self, monkeypatch):
        monkeypatch.delenv(dns.PUBLIC_CHECK_ENV, raising=False)

        assert dns._public_check_enabled() is True

    @pytest.mark.parametrize("value", ["0", "false", "NO", "off", " disabled "])
    def test_disabled_by_falsy_env(self, monkeypatch, value):
        monkeypatch.setenv(dns.PUBLIC_CHECK_ENV, value)

        assert dns._public_check_enabled() is False

    def test_default_lookup_warns_on_disjoint_answers(self, monkeypatch):
        """No env var, no explicit opt-in: the mismatch warning still appears."""
        monkeypatch.delenv(dns.PUBLIC_CHECK_ENV, raising=False)
        monkeypatch.setattr(dns, "public_resolver_lookup", _REAL_PUBLIC_LOOKUP)

        def lookup(host, port, **kwargs):
            return _answer("8.47.69.0")

        def fake_urlopen(request, timeout=None):
            body = {"Status": 0, "Answer": [{"type": 1, "data": "104.20.26.136"}]}
            return FakeResponse(json.dumps(body).encode("utf-8"))

        monkeypatch.setattr(dns.socket, "getaddrinfo", lookup)
        monkeypatch.setattr(dns.urllib.request, "urlopen", fake_urlopen)

        result = payload(dns.dns_lookup_tool("example.org", types="A"))

        assert result["ok"] is True
        assert "8.47.69.0" in result["warning"]
        assert "104.20.26.136" in result["warning"]
        assert "не совпадают" in result["warning"]
        assert result["public_resolver"] == {
            "name": "cloudflare-dns.com",
            "answers": {"A": ["104.20.26.136"]},
        }

    def test_env_zero_keeps_the_lookup_local(self, monkeypatch):
        monkeypatch.setenv(dns.PUBLIC_CHECK_ENV, "0")
        monkeypatch.setattr(dns, "public_resolver_lookup", _REAL_PUBLIC_LOOKUP)

        def lookup(host, port, **kwargs):
            return _answer("8.47.69.0")

        def explode(*args, **kwargs):
            raise AssertionError("the public resolver must not be contacted")

        monkeypatch.setattr(dns.socket, "getaddrinfo", lookup)
        monkeypatch.setattr(dns.urllib.request, "urlopen", explode)

        result = payload(dns.dns_lookup_tool("example.org", types="A"))

        assert result["ok"] is True
        assert "warning" not in result
        assert "public_resolver" not in result


# ── one blocked domain vs a dead resolver ────────────────────────────────────

class TestDomainFilterDiagnosis:
    """A filter rule for one name must not be reported as a dead resolver."""

    def test_target_timeout_with_live_controls_names_the_filter(self, monkeypatch):
        def lookup(host, port, **kwargs):
            if host == "blocked.example.com":
                time.sleep(0.5)
                return _answer("93.184.216.34")
            return _answer("93.184.216.34")

        monkeypatch.setattr(dns.socket, "getaddrinfo", lookup)
        result = payload(dns.dns_lookup_tool("blocked.example.com", timeout=0.1))

        assert result["ok"] is False
        assert result["code"] == "dns_error"
        assert result["domain_filtered"] is True
        assert "блокирует именно этот домен" in result["error"]
        assert "другие работают" in result["error"]
        assert "это не сбой инструмента" in result["error"]
        assert "сервер не ответил" not in result["error"]
        # The controls answered, so this is a per-name filter, not a resolver
        # timeout; the two diagnoses must not be claimed together.
        assert "timed_out" not in result
        assert [item["host"] for item in result["checked_domains"]] == [
            "example.org", "ya.ru",
        ]
        assert all(item["resolves"] is True for item in result["checked_domains"])
        assert all("elapsed_ms" in item for item in result["checked_domains"])

    def test_nxdomain_with_live_controls_alone_is_not_called_filtering(self, monkeypatch):
        """Controls proving the resolver is alive do not prove a filter: a
        missing name looks identical, so without a public answer the error
        must stay neutral instead of blaming a block."""
        def lookup(host, port, **kwargs):
            if host == "removed.example.net":
                raise socket.gaierror(socket.EAI_NONAME, "nodename nor servname provided")
            return _answer("93.184.216.34")

        monkeypatch.setattr(dns.socket, "getaddrinfo", lookup)
        result = payload(dns.dns_lookup_tool("removed.example.net"))

        assert result["code"] == "dns_error"
        assert "domain_filtered" not in result
        assert "removed.example.net" in result["error"]
        assert "не разрешается локально; причину установить не удалось" in result["error"]
        assert "блокирует именно этот домен" not in result["error"]
        assert "домен не существует" not in result["error"]
        assert "timed_out" not in result

    def test_all_controls_failing_keeps_the_general_dns_cause(self, monkeypatch):
        def lookup(host, port, **kwargs):
            raise socket.gaierror(socket.EAI_AGAIN, "temporary failure")

        monkeypatch.setattr(dns.socket, "getaddrinfo", lookup)
        result = payload(dns.dns_lookup_tool("example.com"))

        assert result["code"] == "dns_error"
        assert result["domain_filtered"] is False
        assert "временно недоступен" in result["error"]
        assert "контрольные домены тоже недоступны" in result["error"]
        assert [item["resolves"] for item in result["checked_domains"]] == [False, False]

    def test_timeout_with_dead_controls_says_the_resolver_did_not_answer(
        self, monkeypatch
    ):
        monkeypatch.setattr(dns, "CONTROL_PROBE_TIMEOUT", 0.05)

        def lookup(host, port, **kwargs):
            time.sleep(0.3)
            return _answer("93.184.216.34")

        monkeypatch.setattr(dns.socket, "getaddrinfo", lookup)
        result = payload(dns.dns_lookup_tool("example.com", timeout=0.1))

        assert result["domain_filtered"] is False
        assert result["timed_out"] is True
        assert "не ответил" in result["error"]
        assert all(item["timed_out"] for item in result["checked_domains"])
        assert all(item["resolves"] is None for item in result["checked_domains"])

    def test_local_names_skip_control_probes(self, monkeypatch):
        calls: list[str] = []

        def lookup(host, port, **kwargs):
            calls.append(host)
            raise socket.gaierror(socket.EAI_NONAME, "nodename nor servname provided")

        monkeypatch.setattr(dns.socket, "getaddrinfo", lookup)
        result = payload(dns.dns_lookup_tool("no-such-host.lan"))

        assert calls == ["no-such-host.lan"]
        assert "checked_domains" not in result
        assert "домена нет" in result["error"]

    def test_wording_shares_the_web_parse_cause(self, monkeypatch):
        from tools import prism_web_common as common

        def lookup(host, port, **kwargs):
            if host == "blocked.example.com":
                raise socket.gaierror(socket.EAI_NONAME, "nodename nor servname provided")
            return _answer("93.184.216.34")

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
        web_reason = common.dns_failure_reason("blocked.example.com", resolver=lambda _host: True)

        for fragment in ("это не сбой инструмента",
                         "Проверенные альтернативы:",
                         "example.org — разрешается"):
            assert fragment in result["error"]
            assert fragment in web_reason

