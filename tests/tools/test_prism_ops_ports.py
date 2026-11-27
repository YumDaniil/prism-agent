"""Port tool: lsof parsing, filters, bounds, and honest lsof failures."""

from __future__ import annotations

import json
import os
import shutil
import socket

import pytest

from tools import prism_ops_ports as ports


def payload(result: str) -> dict:
    value = json.loads(result)
    assert isinstance(value, dict)
    return value


LSOF_FIXTURE = """p123
cPython
LYumDaniil
u501
PTCP
n127.0.0.1:8080
TST=LISTEN
p456
cnode
LYumDaniil
u501
PTCP
n*:3000
TST=LISTEN
n[::1]:3000
TST=LISTEN
"""
# lsof emits one p-record per process and repeats the process fields per file;
# the parser keeps the record open and appends every n-record it sees.


def row(port: int, pid: int = 100, protocol: str = "TCP", address: str = "127.0.0.1") -> dict:
    return {
        "protocol": protocol,
        "address": address,
        "port": port,
        "state": "LISTEN",
        "pid": pid,
        "command": "test",
        "user": "tester",
    }


# ---------------------------------------------------------------------------
# parsing
# ---------------------------------------------------------------------------


def test_parser_reads_process_and_address_records():
    rows = ports._parse_lsof_output(LSOF_FIXTURE)

    assert len(rows) == 3
    assert rows[0] == {
        "protocol": "TCP",
        "address": "127.0.0.1",
        "port": 8080,
        "state": "LISTEN",
        "pid": 123,
        "command": "Python",
        "user": "YumDaniil",
    }
    assert [item["port"] for item in rows] == [8080, 3000, 3000]
    assert rows[2]["address"] == "::1"
    assert rows[1]["address"] == "*"


def test_parser_keeps_state_per_file_descriptor():
    raw = (
        "p10\ncX\nPTCP\n"
        "f1\nn*:80\nTST=LISTEN\n"
        "f2\nn127.0.0.1:50000->1.2.3.4:443\nTST=ESTABLISHED\n"
    )
    rows = ports._parse_lsof_output(raw)
    assert [(item["port"], item["state"]) for item in rows] == [
        (80, "LISTEN"),
        (50000, "ESTABLISHED"),
    ]


def test_parser_skips_records_without_a_usable_address():
    raw = "p10\ncX\nPTCP\nnwithout-a-port\nTST=LISTEN\n"
    assert ports._parse_lsof_output(raw) == []


def test_parser_ignores_garbage_lines():
    assert ports._parse_lsof_output("\nnot-a-field\n") == []


# ---------------------------------------------------------------------------
# lsof invocation
# ---------------------------------------------------------------------------


def test_lsof_missing_is_a_russian_coded_error(monkeypatch):
    monkeypatch.setattr(ports, "_lsof_path", lambda: None)
    data = payload(ports.port_control_tool())
    assert data["ok"] is False
    assert data["code"] == "lsof_unavailable"


def test_lsof_exit_one_with_output_is_treated_as_a_result(monkeypatch):
    class Result:
        returncode = 1
        stdout = "p1\ncX\nPTCP\nn*:80\n"
        stderr = "lsof: warning"

    monkeypatch.setattr(ports, "_lsof_path", lambda: "/usr/sbin/lsof")
    monkeypatch.setattr(ports.ops, "run_command", lambda *a, **k: Result())
    assert ports._run_lsof(["-nP"]) == Result.stdout


def test_lsof_real_failure_becomes_port_query_failed(monkeypatch):
    class Result:
        returncode = 2
        stdout = ""
        stderr = "lsof: permission denied"

    monkeypatch.setattr(ports, "_lsof_path", lambda: "/usr/sbin/lsof")
    monkeypatch.setattr(ports.ops, "run_command", lambda *a, **k: Result())
    with pytest.raises(ports.ops.OpsError) as caught:
        ports._run_lsof(["-nP"])
    assert caught.value.code == "port_query_failed"
    assert "permission denied" in str(caught.value) or "permission denied" in (caught.value.detail or "")


# ---------------------------------------------------------------------------
# filtering and bounds
# ---------------------------------------------------------------------------


def test_port_filter_pid_filter_dedup_and_sort(monkeypatch):
    monkeypatch.setattr(
        ports,
        "_collect",
        lambda protocol, listening: [
            row(8080, 2),
            row(3000, 1, address="*"),
            row(3000, 1, address="*"),  # duplicate socket record
            row(3000, 9, address="::1"),
            row(5432, 1),
        ],
    )
    data = payload(ports.port_control_tool(port=3000))
    assert data["ok"] is True
    assert data["total"] == 2
    assert [item["pid"] for item in data["entries"]] == [1, 9]

    by_pid = payload(ports.port_control_tool(pid=1))
    assert [item["port"] for item in by_pid["entries"]] == [3000, 5432]


def test_empty_port_result_explains_itself(monkeypatch):
    monkeypatch.setattr(ports, "_collect", lambda protocol, listening: [])
    data = payload(ports.port_control_tool(port=65000))
    assert data["ok"] is True
    assert data["total"] == 0
    assert "65000" in data["note"]


def test_truncation_is_reported(monkeypatch):
    monkeypatch.setattr(
        ports, "_collect", lambda protocol, listening: [row(1000 + i, i + 1) for i in range(10)]
    )
    data = payload(ports.port_control_tool(limit=3))
    assert data["returned"] == 3
    assert data["total"] == 10
    assert data["truncated"] is True


@pytest.mark.parametrize("value", [0, 65536, True, "80"])
def test_invalid_port_is_rejected(value):
    data = payload(ports.port_control_tool(port=value))
    assert data["code"] == "port_invalid"


def test_invalid_protocol_is_rejected():
    data = payload(ports.port_control_tool(protocol="sctp"))
    assert data["code"] == "protocol_invalid"


def test_invalid_limit_and_pid_are_rejected():
    assert payload(ports.port_control_tool(limit=0))["code"] == "field_invalid"
    assert payload(ports.port_control_tool(pid=0))["code"] == "field_invalid"


# ---------------------------------------------------------------------------
# real lsof
# ---------------------------------------------------------------------------


@pytest.mark.skipif(shutil.which("lsof") is None, reason="lsof is not installed")
def test_real_lsof_finds_a_listening_socket_we_own():
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    sock.listen(1)
    try:
        port = sock.getsockname()[1]
        data = payload(ports.port_control_tool(protocol="tcp", port=port, limit=10))
        assert data["ok"] is True, data
        assert data["total"] >= 1
        assert any(
            entry["pid"] == os.getpid() and entry["port"] == port
            for entry in data["entries"]
        )
    finally:
        sock.close()
