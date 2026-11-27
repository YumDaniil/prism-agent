"""Process tool: listing, validation, and exact-PID termination with consent gates."""

from __future__ import annotations

import json
import os
import signal
import subprocess

import pytest

pytest.importorskip("psutil")


def payload(result: str) -> dict:
    value = json.loads(result)
    assert isinstance(value, dict)
    return value


@pytest.fixture(autouse=True)
def approve(monkeypatch):
    from tools import prism_ops_common as ops

    monkeypatch.setattr(ops, "request_ops_approval", lambda *a, **k: None)


@pytest.fixture
def sleeper():
    """A real child process that is safe to terminate."""
    process = subprocess.Popen(["sleep", "30"])
    yield process
    if process.poll() is None:
        process.kill()
    process.wait(timeout=5)


# ---------------------------------------------------------------------------
# list
# ---------------------------------------------------------------------------


def test_list_returns_real_process_fields():
    from tools.prism_ops_process import process_control_tool

    data = payload(process_control_tool("list", limit=5))
    assert data["ok"] is True
    assert data["action"] == "list"
    assert data["returned"] == len(data["items"]) <= 5
    assert data["total"] >= data["returned"] >= 1
    first = data["items"][0]
    for key in (
        "pid",
        "ppid",
        "name",
        "username",
        "status",
        "cpu_percent",
        "memory_percent",
        "rss_bytes",
        "create_time",
        "cmdline",
    ):
        assert key in first


def test_omitted_action_defaults_to_list():
    """Calling the tool without an action is a read-only listing, never a kill."""
    from tools.prism_ops_process import process_control_tool

    data = payload(process_control_tool(limit=3))

    assert data["ok"] is True
    assert data["action"] == "list"
    assert data["returned"] == len(data["items"]) <= 3
    assert data["total"] >= data["returned"] >= 1


@pytest.mark.parametrize("blank", [None, "", "   "])
def test_blank_action_also_defaults_to_list(blank):
    from tools.prism_ops_process import process_control_tool

    assert payload(process_control_tool(blank, limit=1))["action"] == "list"


def test_non_string_action_is_still_invalid():
    from tools.prism_ops_process import process_control_tool

    assert payload(process_control_tool(0))["code"] == "action_invalid"


def test_handler_treats_a_missing_action_as_list():
    from tools.prism_ops_process import _handle_process_control

    data = payload(_handle_process_control({"limit": 3}))

    assert data["ok"] is True
    assert data["action"] == "list"
    assert data["returned"] <= 3


def test_schema_defaults_action_to_list_without_requiring_it():
    from tools.prism_ops_process import _SCHEMA

    parameters = _SCHEMA["parameters"]
    assert parameters.get("required", []) == []
    assert parameters["properties"]["action"]["default"] == "list"
    assert parameters["properties"]["action"]["enum"] == ["list", "kill"]


def test_list_filters_by_name_or_cmdline():
    from tools.prism_ops_process import process_control_tool

    data = payload(process_control_tool("list", filter_text="python", limit=100))
    assert data["ok"] is True
    assert data["filter"] == "python"
    assert data["items"], "the running pytest interpreter should match 'python'"
    for item in data["items"]:
        haystack = f"{item['name']} {item['cmdline'] or ''}".casefold()
        assert "python" in haystack


def test_list_filters_by_an_existing_pid():
    """An exact PID must reach the backend and narrow the table to one row."""
    from tools.prism_ops_process import process_control_tool

    data = payload(process_control_tool("list", pid=os.getpid(), limit=100))
    assert data["ok"] is True
    assert data["total"] == 1
    assert data["returned"] == 1
    assert data["truncated"] is False
    assert [item["pid"] for item in data["items"]] == [os.getpid()]
    assert data["filter"] == os.getpid()
    assert data["filter_kind"] == "pid"


def test_list_of_a_missing_pid_is_empty_not_the_whole_table():
    from tools.prism_ops_process import process_control_tool

    missing = 2**31 - 1
    data = payload(process_control_tool("list", pid=missing, limit=100))
    assert data["ok"] is True
    assert data["total"] == 0
    assert data["returned"] == 0
    assert data["truncated"] is False
    assert data["items"] == []
    assert data["filter"] == missing
    assert data["filter_kind"] == "pid"


@pytest.mark.parametrize("pid", [0, -1, True, "1", 2**31])
def test_list_rejects_an_invalid_pid(pid):
    from tools.prism_ops_process import process_control_tool

    assert payload(process_control_tool("list", pid=pid))["code"] == "pid_invalid"


def test_list_combines_a_pid_with_a_text_filter():
    from tools.prism_ops_process import process_control_tool

    data = payload(
        process_control_tool(
            "list", pid=os.getpid(), filter_text="no-such-process-name-xyz", limit=10
        )
    )
    assert data["total"] == 0
    assert data["items"] == []


def test_list_pid_passes_through_the_registry_handler():
    from tools.prism_ops_process import _handle_process_control

    data = payload(_handle_process_control({"action": "list", "pid": os.getpid(), "limit": 10}))
    assert data["total"] == 1
    assert data["items"][0]["pid"] == os.getpid()


def test_list_sorts_by_pid_ascending():
    from tools.prism_ops_process import process_control_tool

    data = payload(process_control_tool("list", sort="pid", limit=10))
    pids = [item["pid"] for item in data["items"]]
    assert pids == sorted(pids)


def test_list_limit_is_bounded_and_reported():
    from tools.prism_ops_process import process_control_tool

    data = payload(process_control_tool("list", limit=1, filter_text=""))
    assert data["returned"] == 1
    assert data["truncated"] is True


def test_list_rejects_invalid_limit():
    from tools.prism_ops_process import process_control_tool

    assert payload(process_control_tool("list", limit=0))["code"] == "field_invalid"
    assert payload(process_control_tool("list", limit=101))["code"] == "field_invalid"


def test_unknown_action_is_a_russian_coded_error():
    from tools.prism_ops_process import process_control_tool

    data = payload(process_control_tool("restart"))
    assert data["code"] == "action_invalid"
    assert "restart" in data["error"]


# ---------------------------------------------------------------------------
# kill validation
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("pid", [0, -1, True, "123", 2**31, None])
def test_kill_rejects_an_invalid_pid(pid):
    from tools.prism_ops_process import process_control_tool

    data = payload(process_control_tool("kill", pid=pid, confirm=True))
    assert data["code"] == "pid_invalid"


def test_kill_refuses_this_very_process():
    from tools.prism_ops_process import process_control_tool

    data = payload(process_control_tool("kill", pid=os.getpid(), confirm=True))
    assert data["code"] == "process_kill_forbidden"


def test_kill_refuses_pid_one():
    from tools.prism_ops_process import process_control_tool

    data = payload(process_control_tool("kill", pid=1, confirm=True))
    assert data["code"] == "process_kill_forbidden"


def test_kill_refuses_an_ancestor_of_this_process():
    from tools.prism_ops_process import process_control_tool

    parent = os.getppid()
    if parent <= 1:
        pytest.skip("pytest has no useful parent on this run")
    data = payload(process_control_tool("kill", pid=parent, confirm=True))
    assert data["code"] == "process_kill_forbidden"


def test_kill_refuses_a_protected_system_process_name(monkeypatch):
    from tools import prism_ops_process as process

    monkeypatch.setattr(process, "_process_identity", lambda pid: ("WindowServer", 1000.0))
    monkeypatch.setattr(
        process, "_send_signal", lambda pid, sig: pytest.fail("a protected process was signalled")
    )
    data = payload(process.process_control_tool("kill", pid=424242, confirm=True))
    assert data["code"] == "process_kill_forbidden"


def test_kill_of_a_missing_pid_is_reported():
    from tools.prism_ops_process import process_control_tool

    data = payload(process_control_tool("kill", pid=2**31 - 1, confirm=True))
    assert data["code"] == "pid_not_found"


def test_kill_approval_preview_contains_process_identity(sleeper, monkeypatch):
    from tools import prism_ops_common as ops
    from tools.prism_ops_process import process_control_tool

    seen: dict = {}

    def capture(tool_name, arguments, **kwargs):
        seen.update(arguments)
        return None

    monkeypatch.setattr(ops, "request_ops_approval", capture)
    data = payload(process_control_tool("kill", pid=sleeper.pid, confirm=True))
    assert data["ok"] is True, data
    assert seen["pid"] == sleeper.pid
    assert seen["name"] == "sleep"
    assert seen["signal"] == "SIGTERM"
    assert "cmdline" in seen
    assert "create_time" in seen


def test_kill_requires_explicit_confirmation(sleeper):
    from tools.prism_ops_process import process_control_tool

    data = payload(process_control_tool("kill", pid=sleeper.pid))
    assert data["code"] == "confirmation_required"
    assert sleeper.poll() is None


def test_kill_requires_a_matching_process_name(sleeper):
    from tools.prism_ops_process import process_control_tool

    data = payload(
        process_control_tool("kill", pid=sleeper.pid, process_name="not-sleep", confirm=True)
    )
    assert data["code"] == "process_name_mismatch"
    assert sleeper.poll() is None


def test_kill_respects_an_approval_denial(sleeper, monkeypatch):
    from tools import prism_ops_common as ops
    from tools.prism_ops_process import process_control_tool

    monkeypatch.setattr(
        ops, "request_ops_approval", lambda *a, **k: "Пользователь запретил действие"
    )
    data = payload(process_control_tool("kill", pid=sleeper.pid, confirm=True))
    assert data["code"] == "approval_denied"
    assert sleeper.poll() is None


def test_kill_refuses_another_users_process(sleeper, monkeypatch):
    from tools import prism_ops_process as process

    monkeypatch.setattr(process, "_process_username", lambda pid: "someone-else")
    data = payload(process.process_control_tool("kill", pid=sleeper.pid, confirm=True))
    assert data["code"] == "process_other_user"
    assert sleeper.poll() is None


def test_kill_rechecks_pid_identity_after_approval(monkeypatch):
    from tools import prism_ops_process as process

    calls = iter([("sleep", 1000.0), ("sleep", 1005.0)])
    monkeypatch.setattr(process, "_process_identity", lambda pid: next(calls))
    sent: list[tuple[int, signal.Signals]] = []
    monkeypatch.setattr(process, "_send_signal", lambda pid, sig: sent.append((pid, sig)))

    data = payload(process.process_control_tool("kill", pid=424242, confirm=True))
    assert data["code"] == "pid_reused"
    assert sent == []


def test_kill_rejects_an_unsupported_signal(sleeper):
    from tools.prism_ops_process import process_control_tool

    data = payload(
        process_control_tool("kill", pid=sleeper.pid, signal_name="HUP", confirm=True)
    )
    assert data["code"] == "process_signal_invalid"


# ---------------------------------------------------------------------------
# kill, for real
# ---------------------------------------------------------------------------


def test_kill_terminates_exactly_one_process(sleeper):
    from tools.prism_ops_process import process_control_tool

    data = payload(process_control_tool("kill", pid=sleeper.pid, confirm=True))
    assert data["ok"] is True, data
    assert data["pid"] == sleeper.pid
    assert data["signal"] == "SIGTERM"
    assert data["terminated"] is True
    assert sleeper.wait(timeout=5) is not None


def test_kill_with_sigkill_is_explicit(sleeper):
    from tools.prism_ops_process import process_control_tool

    data = payload(
        process_control_tool("kill", pid=sleeper.pid, signal_name="KILL", confirm=True)
    )
    assert data["ok"] is True, data
    assert data["signal"] == "SIGKILL"
    assert data["terminated"] is True
