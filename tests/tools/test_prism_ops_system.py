"""System snapshot: measured values, honest unavailable sections, no invented temperatures."""

from __future__ import annotations

import json
import platform
import socket
import sys
from types import SimpleNamespace

import pytest

pytest.importorskip("psutil")

from tools import prism_ops_system as system

_LINK_FAMILY = getattr(socket, "AF_LINK", getattr(socket, "AF_PACKET", None))


def payload(result: str) -> dict:
    value = json.loads(result)
    assert isinstance(value, dict)
    return value


# ---------------------------------------------------------------------------
# a real snapshot
# ---------------------------------------------------------------------------


def test_snapshot_returns_measured_cpu_memory_disk_and_network():
    data = payload(system.system_snapshot_tool())
    assert data["ok"] is True
    assert data["captured_at"]

    assert data["host"]["system"] == platform.system()
    assert data["cpu"]["available"] is True
    assert 0 <= data["cpu"]["percent"] <= 100
    assert data["cpu"]["logical_cores"] >= 1
    assert len(data["cpu"]["per_core_percent"]) == data["cpu"]["logical_cores"]

    memory = data["memory"]
    assert memory["available"] is True
    assert memory["total_bytes"] > 0
    assert 0 <= memory["percent"] <= 100
    assert memory["swap"]["total_bytes"] >= 0

    disk = data["disk"]
    assert disk["available"] is True
    assert disk["home"]["total_bytes"] > 0
    assert 0 <= disk["home"]["percent"] <= 100
    assert all(mount["total_bytes"] > 0 for mount in disk["mounts"])

    network = data["network"]
    assert network["available"] is True
    assert network["bytes_sent"] is not None
    assert network["recv_bytes_per_sec"] is not None
    assert network["interfaces"]


def test_snapshot_uptime_is_a_positive_number():
    data = payload(system.system_snapshot_tool())
    assert isinstance(data["uptime_seconds"], int)
    assert data["uptime_seconds"] > 0


# ---------------------------------------------------------------------------
# temperature honesty
# ---------------------------------------------------------------------------


def test_thermal_section_reports_unavailable_when_the_platform_has_no_api():
    class NoSensors:
        pass

    data = system._thermal_section(NoSensors())
    assert data["available"] is False
    assert data["sensors"] == []
    assert data["reason"]
    assert "датчик" in data["reason"].lower()


def test_thermal_section_reports_unavailable_when_the_sensor_call_raises():
    class Broken:
        @staticmethod
        def sensors_temperatures():
            raise OSError("sensor bus is gone")

    data = system._thermal_section(Broken())
    assert data["available"] is False
    assert data["sensors"] == []
    assert "OSError" in data["reason"]


def test_thermal_section_reports_unavailable_when_no_readings_exist():
    class Empty:
        @staticmethod
        def sensors_temperatures():
            return {}

    data = system._thermal_section(Empty())
    assert data["available"] is False
    assert data["reason"]


def test_thermal_section_returns_only_real_sensor_values():
    entry = SimpleNamespace(label="CPU", current=42.4, high=90.0, critical=100.0)

    class Sensors:
        @staticmethod
        def sensors_temperatures():
            return {"coretemp": [entry]}

    data = system._thermal_section(Sensors())
    assert data["available"] is True
    assert data["sensors"] == [
        {"chip": "coretemp", "label": "CPU", "current_c": 42.4, "high_c": 90.0, "critical_c": 100.0}
    ]


def test_macos_snapshot_never_invents_a_temperature():
    if platform.system() != "Darwin":
        pytest.skip("macOS-specific honesty check")
    data = payload(system.system_snapshot_tool())
    assert data["thermal"]["available"] is False
    assert data["thermal"]["sensors"] == []
    assert data["thermal"]["reason"]


# ---------------------------------------------------------------------------
# failure isolation
# ---------------------------------------------------------------------------


def test_one_failing_section_does_not_hide_the_rest(monkeypatch):
    def boom(psutil):
        raise RuntimeError("memory probe failed")

    monkeypatch.setattr(system, "_memory_section", boom)
    data = payload(system.system_snapshot_tool())
    assert data["ok"] is True
    assert data["memory"]["available"] is False
    assert "memory probe failed" in data["memory"]["reason"]
    assert "memory" in [item["section"] for item in data["unavailable"]]
    assert data["cpu"]["available"] is True
    assert data["host"]["system"]


def test_network_rates_are_null_when_counters_are_unavailable():
    data = system._network_section(SimpleNamespace(), None, None, 0.3)
    assert data["available"] is False
    assert data["send_bytes_per_sec"] is None
    assert data["recv_bytes_per_sec"] is None


class _AddresslessPsutil:
    """Enough psutil surface for ``_network_section`` without interface noise."""

    AF_LINK = _LINK_FAMILY

    @staticmethod
    def net_if_stats():
        return {}

    @staticmethod
    def net_if_addrs():
        return {}


def _fake_counters(*, sent: int, recv: int) -> SimpleNamespace:
    return SimpleNamespace(
        bytes_sent=sent, bytes_recv=recv, packets_sent=0, packets_recv=0
    )


def test_network_rates_compute_each_direction_from_its_own_delta():
    """Regression: one shared delta made send and recv identical (10066.9/10066.9)."""
    before = _fake_counters(sent=1_000_000, recv=2_000_000)
    after = _fake_counters(sent=1_004_000, recv=2_000_900)

    data = system._network_section(_AddresslessPsutil, before, after, 0.5)

    # send grew 4000 B in 0.5 s; recv grew 900 B in the same window.
    assert data["send_bytes_per_sec"] == 8000.0
    assert data["recv_bytes_per_sec"] == 1800.0
    assert data["send_bytes_per_sec"] != data["recv_bytes_per_sec"]
    # The cumulative counters are reported as measured, not as a rate.
    assert data["bytes_sent"] == 1_004_000
    assert data["bytes_recv"] == 2_000_900


def test_snapshot_tool_keeps_send_and_recv_rates_separate(monkeypatch):
    """End-to-end: the snapshot must not collapse both counters into one rate."""
    import psutil

    counters = iter(
        [
            SimpleNamespace(bytes_sent=1_000_000, bytes_recv=2_000_000),
            SimpleNamespace(bytes_sent=1_900_000, bytes_recv=2_300_000),
        ]
    )
    monkeypatch.setattr(psutil, "net_io_counters", lambda *args, **kwargs: next(counters))

    network = payload(system.system_snapshot_tool())["network"]

    # 900 kB sent vs 300 kB received in the same window: a 3:1 ratio.
    assert network["send_bytes_per_sec"] > network["recv_bytes_per_sec"] * 2.5
    assert network["bytes_sent"] == 1_900_000
    assert network["bytes_recv"] == 2_300_000


def test_network_rates_are_not_negative_when_a_counter_resets():
    before = _fake_counters(sent=10_000, recv=20_000)
    after = _fake_counters(sent=500, recv=19_500)

    data = system._network_section(_AddresslessPsutil, before, after, 1.0)

    assert data["send_bytes_per_sec"] == 0.0
    assert data["recv_bytes_per_sec"] == 0.0


def test_network_rate_is_null_only_for_the_missing_counter():
    data = system._network_section(
        _AddresslessPsutil,
        SimpleNamespace(bytes_sent=1),
        SimpleNamespace(bytes_sent=2),
        1.0,
    )

    assert data["send_bytes_per_sec"] == 1.0
    assert data["recv_bytes_per_sec"] is None


def test_live_snapshot_reports_both_directions_from_real_counters():
    data = payload(system.system_snapshot_tool())
    network = data["network"]
    if not network["available"]:
        pytest.skip("network counters are unavailable on this host")
    assert isinstance(network["send_bytes_per_sec"], float)
    assert isinstance(network["recv_bytes_per_sec"], float)
    assert network["send_bytes_per_sec"] >= 0
    assert network["recv_bytes_per_sec"] >= 0


def test_missing_psutil_is_a_russian_coded_error(monkeypatch):
    monkeypatch.setitem(sys.modules, "psutil", None)
    data = payload(system.system_snapshot_tool())
    assert data["ok"] is False
    assert data["code"] == "psutil_unavailable"
    assert "psutil" in data["error"]


def test_snapshot_output_is_json_serializable():
    text = system.system_snapshot_tool()
    assert json.loads(text)["ok"] is True


# ---------------------------------------------------------------------------
# interface addresses: int-enum families, IPv4/IPv6/MAC
# ---------------------------------------------------------------------------


def test_network_section_reads_int_enum_families_and_mac():
    """psutil's families are IntEnums whose ``str()`` is a number, not AF_*."""
    if _LINK_FAMILY is None:
        pytest.skip("platform exposes no link-level address family")

    class FakePsutil:
        AF_LINK = _LINK_FAMILY

        @staticmethod
        def net_if_stats():
            return {"awdl0": SimpleNamespace(isup=False), "en0": SimpleNamespace(isup=True)}

        @staticmethod
        def net_if_addrs():
            return {
                "awdl0": [SimpleNamespace(family=socket.AF_INET6, address="fe80::2%awdl0")],
                "en0": [
                    SimpleNamespace(family=socket.AF_INET, address="192.168.0.19"),
                    SimpleNamespace(family=socket.AF_INET6, address="fe80::1%en0"),
                    SimpleNamespace(family=_LINK_FAMILY, address="aa:bb:cc:dd:ee:ff"),
                ],
            }

    data = system._network_section(FakePsutil, None, None, 0.3)
    assert data["interfaces_error"] is None
    by_name = {item["name"]: item for item in data["interfaces"]}
    assert by_name["en0"]["is_up"] is True
    assert by_name["en0"]["addresses"] == [
        {"family": "IPv4", "address": "192.168.0.19"},
        {"family": "IPv6", "address": "fe80::1%en0"},
        {"family": "MAC", "address": "aa:bb:cc:dd:ee:ff"},
    ]
    assert by_name["awdl0"]["addresses"] == [{"family": "IPv6", "address": "fe80::2%awdl0"}]


def test_address_family_kind_ignores_unknown_families():
    assert system._address_family_kind(SimpleNamespace(AF_LINK=_LINK_FAMILY), 9999) is None
    assert system._address_family_kind(SimpleNamespace(AF_LINK=_LINK_FAMILY), "not-a-family") is None


def test_network_section_reports_net_if_addrs_failure_instead_of_hiding_it():
    class Broken:
        AF_LINK = _LINK_FAMILY

        @staticmethod
        def net_if_stats():
            return {}

        @staticmethod
        def net_if_addrs():
            raise OSError("cannot enumerate interfaces")

    data = system._network_section(Broken, None, None, 0.3)
    assert data["interfaces"] == []
    assert data["interfaces_error"] == "OSError: cannot enumerate interfaces"


def test_snapshot_surfaces_interface_errors_in_unavailable(monkeypatch):
    def broken_network(*args):
        return {"available": True, "interfaces": [], "interfaces_error": "OSError: boom"}

    monkeypatch.setattr(system, "_network_section", broken_network)
    data = payload(system.system_snapshot_tool())
    assert data["network"]["interfaces_error"] == "OSError: boom"
    assert {"section": "network.interfaces", "reason": "OSError: boom"} in data["unavailable"]


def test_live_snapshot_lists_real_interface_addresses():
    data = payload(system.system_snapshot_tool())
    network = data["network"]
    assert network["interfaces_error"] is None
    assert any(interface["addresses"] for interface in network["interfaces"])
    families = {
        address["family"]
        for interface in network["interfaces"]
        for address in interface["addresses"]
    }
    assert "IPv4" in families
    if platform.system() == "Darwin":
        assert "MAC" in families
        by_name = {item["name"]: item for item in network["interfaces"]}
        if "en0" in by_name:
            en0_families = {address["family"] for address in by_name["en0"]["addresses"]}
            assert {"IPv4", "IPv6", "MAC"} <= en0_families
