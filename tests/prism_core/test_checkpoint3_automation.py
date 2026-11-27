"""Checkpoint 3 safety tests for verification, cancellation, retry, and recovery."""
from __future__ import annotations

import os
from pathlib import Path
import signal
import sys
import threading
import time

import pytest

import prism_core.automation as automation_module
from prism_core.automation import (
    ActionKind,
    AutomationPlan,
    AutomationRunner,
    AutomationStatus,
    RecoveryStatus,
    VerificationStatus,
)
from prism_core.contracts import Capability, ResultStatus


def plan_for(root: Path, *actions: dict) -> AutomationPlan:
    return AutomationPlan.create(owner="checkpoint-3", workspace=root, actions=actions, read_scope=True)


def write_action(action_id="write", target="note.txt", content="hello"):
    return {"id": action_id, "kind": ActionKind.FILE_WRITE, "target": target, "content": content, "capability": Capability.FILE_WRITE}


def approved(plan: AutomationPlan):
    return {action.id: plan.approval_binding(action.id) for action in plan.actions}


def race_parent_symlink(monkeypatch, root: Path, outside: Path, target: str, armed=lambda: True):
    original = automation_module._safe_path
    state = {"swapped": False}

    def racing_safe_path(check_root, check_target, *, allow_missing):
        resolved = original(check_root, check_target, allow_missing=allow_missing)
        if (
            not state["swapped"]
            and Path(check_root) == root
            and check_target == target
            and armed()
        ):
            (root / "nested").rename(root / "parked-nested")
            (root / "nested").symlink_to(outside, target_is_directory=True)
            state["swapped"] = True
        return resolved

    monkeypatch.setattr(automation_module, "_safe_path", racing_safe_path)
    return state


def test_verification_mismatch_is_not_success_and_has_no_receipt(tmp_path: Path):
    class Mismatch:
        def execute(self, action, workspace):
            (workspace / action.target).write_text("changed")
            return {"verified": False, "evidence": "readback_mismatch"}

    plan = plan_for(tmp_path, write_action())
    result = AutomationRunner(adapter=Mismatch()).execute(plan, approvals=approved(plan))
    assert result.status is ResultStatus.NOT_VERIFIED
    assert result.verification is VerificationStatus.NOT_VERIFIED
    assert result.receipt is None


def test_changed_file_after_write_is_detected(tmp_path: Path):
    class ChangedAfterWrite(AutomationRunner):
        def _run_action(self, action, root, cancellation=None):
            result = super()._run_action(action, root, cancellation=cancellation)
            (root / action.target).write_text("tampered")
            return {"verified": (root / action.target).read_text() == action.content, "evidence": "readback_mismatch"}

    plan = plan_for(tmp_path, write_action())
    result = ChangedAfterWrite().execute(plan, approvals=approved(plan))
    assert result.status is ResultStatus.NOT_VERIFIED
    assert result.verification is VerificationStatus.NOT_VERIFIED


def test_command_nonzero_is_failed(tmp_path: Path):
    plan = plan_for(tmp_path, {"id": "cmd", "kind": ActionKind.COMMAND, "target": "python", "command": ("python", "-c", "raise SystemExit(7)"), "capability": Capability.TERMINAL_EXECUTE})
    result = AutomationRunner().execute(plan, approvals=approved(plan))
    assert result.status is ResultStatus.FAILED
    assert result.verification is VerificationStatus.FAILED
    assert any("command_exit:7" in item for item in result.evidence)


def test_read_rejects_parent_symlink_raced_after_validation(tmp_path: Path, monkeypatch):
    root = tmp_path / "workspace"
    outside = tmp_path / "outside"
    (root / "nested").mkdir(parents=True)
    outside.mkdir()
    target = "nested/note.txt"
    (root / target).write_text("inside")
    (outside / "note.txt").write_text("outside")
    plan = plan_for(root, {
        "id": "read",
        "kind": ActionKind.FILE_READ,
        "target": target,
        "capability": Capability.FILE_READ,
    })
    state = race_parent_symlink(monkeypatch, root, outside, target)

    result = AutomationRunner().execute(plan)

    assert state["swapped"]
    assert result.status is not ResultStatus.SUCCESS


def test_delete_rejects_parent_symlink_raced_after_validation(tmp_path: Path, monkeypatch):
    root = tmp_path / "workspace"
    outside = tmp_path / "outside"
    (root / "nested").mkdir(parents=True)
    outside.mkdir()
    target = "nested/note.txt"
    (root / target).write_text("inside")
    (outside / "note.txt").write_text("outside")
    plan = plan_for(root, {
        "id": "delete",
        "kind": ActionKind.FILE_DELETE,
        "target": target,
        "capability": Capability.FILE_DELETE,
    })
    state = race_parent_symlink(monkeypatch, root, outside, target)

    result = AutomationRunner().execute(plan, approvals=approved(plan))

    assert state["swapped"]
    assert result.status is not ResultStatus.SUCCESS
    assert (outside / "note.txt").read_text() == "outside"


def test_write_rejects_parent_symlink_raced_after_validation(tmp_path: Path, monkeypatch):
    root = tmp_path / "workspace"
    outside = tmp_path / "outside"
    (root / "nested").mkdir(parents=True)
    outside.mkdir()
    target = "nested/note.txt"
    plan = plan_for(root, write_action(target=target, content="escaped"))
    state = race_parent_symlink(monkeypatch, root, outside, target)

    result = AutomationRunner().execute(plan, approvals=approved(plan))

    assert state["swapped"]
    assert result.status is not ResultStatus.SUCCESS
    assert not (outside / "note.txt").exists()


def test_rollback_rejects_parent_symlink_raced_after_validation(tmp_path: Path, monkeypatch):
    root = tmp_path / "workspace"
    outside = tmp_path / "outside"
    (root / "nested").mkdir(parents=True)
    outside.mkdir()
    target = "nested/note.txt"
    (root / target).write_text("before")
    (outside / "note.txt").write_text("outside")
    armed = {"value": False}

    class FailingCommand(AutomationRunner):
        def _run_action(self, action, workspace, cancellation=None):
            if action.kind is ActionKind.COMMAND:
                armed["value"] = True
                return {"verified": False, "failed": True, "evidence": "fake_failure"}
            return super()._run_action(action, workspace, cancellation=cancellation)

    plan = plan_for(root, write_action(target=target, content="after"), {
        "id": "failure",
        "kind": ActionKind.COMMAND,
        "target": "fake",
        "command": ("fake",),
        "capability": Capability.TERMINAL_EXECUTE,
    })
    state = race_parent_symlink(monkeypatch, root, outside, target, armed=lambda: armed["value"])

    result = FailingCommand().execute(plan, approvals=approved(plan), rollback=True)

    assert state["swapped"]
    assert result.rollback_failed_action_ids == ("write",)
    assert (outside / "note.txt").read_text() == "outside"


def test_rollback_restores_previous_write_and_reports_success(tmp_path: Path):
    target = tmp_path / "note.txt"
    target.write_text("before")
    plan = plan_for(tmp_path, write_action(), {"id": "bad", "kind": ActionKind.COMMAND, "target": "python", "command": ("python", "-c", "raise SystemExit(3)"), "capability": Capability.TERMINAL_EXECUTE})
    result = AutomationRunner().execute(plan, approvals=approved(plan), rollback=True)
    assert result.status is ResultStatus.FAILED
    assert result.recovery is RecoveryStatus.ROLLED_BACK
    assert target.read_text() == "before"
    assert result.rollback_action_ids == ("write",)


def test_rollback_rejects_path_traversal_from_completed_action(tmp_path: Path):
    victim = tmp_path.parent / "rollback-victim.txt"
    victim.write_text("outside guard")
    (tmp_path / "note.txt").write_text("inside original")

    class TraversalResult(AutomationRunner):
        def _run_action(self, action, root, cancellation=None):
            result = super()._run_action(action, root, cancellation=cancellation)
            if action.id == "write":
                return {**result, "path": "../rollback-victim.txt"}
            return result

    plan = plan_for(tmp_path, write_action(), {"id": "bad", "kind": ActionKind.COMMAND, "target": "python", "command": ("python", "-c", "raise SystemExit(3)"), "capability": Capability.TERMINAL_EXECUTE})
    result = TraversalResult().execute(plan, approvals=approved(plan), rollback=True)

    assert victim.read_text() == "outside guard"
    assert result.recovery is RecoveryStatus.FAILED
    assert result.rollback_failed_action_ids == ("write",)


def test_rollback_failure_is_explicit(tmp_path: Path):
    class NoRollback(AutomationRunner):
        def _rollback(self, completed, root):
            return ((), ("write",), ("rollback_failed",))

    plan = plan_for(tmp_path, write_action(), {"id": "bad", "kind": ActionKind.COMMAND, "target": "python", "command": ("python", "-c", "raise SystemExit(3)"), "capability": Capability.TERMINAL_EXECUTE})
    result = NoRollback().execute(plan, approvals=approved(plan), rollback=True)
    assert result.status is ResultStatus.FAILED
    assert result.recovery is RecoveryStatus.FAILED
    assert result.rollback_failed_action_ids == ("write",)


def test_partial_plan_reports_completed_skipped_failed_and_remaining(tmp_path: Path):
    plan = plan_for(tmp_path, write_action(), write_action("second", "second.txt", "two"))
    result = AutomationRunner().execute(plan, approvals={"write": plan.approval_binding("write")})
    assert result.status is ResultStatus.PENDING_APPROVAL
    assert result.completed_action_ids == ("write",)
    assert result.skipped_action_ids == ("second",)
    assert result.remaining_action_ids == ("second",)


def test_cancellation_event_stops_future_steps_and_receipts_cancelled(tmp_path: Path):
    event = threading.Event()
    plan = plan_for(tmp_path, write_action(), write_action("second", "second.txt", "two"))
    result = AutomationRunner().execute(plan, approvals=approved(plan), cancellation=event, cancel_after_action="write")
    assert result.status is ResultStatus.PARTIAL
    assert result.automation_status is AutomationStatus.CANCELLED
    assert result.receipt is not None and result.receipt.status is AutomationStatus.CANCELLED
    assert not (tmp_path / "second.txt").exists()


def test_cancellation_during_retry_does_not_retry_or_succeed(tmp_path: Path):
    event = threading.Event()
    attempts = 0

    class Retryable:
        def execute(self, action, workspace):
            nonlocal attempts
            attempts += 1
            event.set()
            return {"verified": False, "retry_safe": True, "evidence": "temporary"}

    plan = plan_for(tmp_path, {"id": "read", "kind": ActionKind.FILE_READ, "target": "input.txt", "capability": Capability.FILE_READ})
    (tmp_path / "input.txt").write_text("x")
    result = AutomationRunner(adapter=Retryable()).execute(plan, approvals=approved(plan), cancellation=event, retry_attempts=3)
    assert result.automation_status is AutomationStatus.CANCELLED
    assert attempts == 1


def test_timeout_is_bounded_and_not_success(tmp_path: Path):
    plan = plan_for(tmp_path, {"id": "sleep", "kind": ActionKind.COMMAND, "target": "python", "command": ("python", "-c", "import time; time.sleep(2)"), "timeout_seconds": 0.05, "capability": Capability.TERMINAL_EXECUTE})
    started = time.monotonic()
    result = AutomationRunner().execute(plan, approvals=approved(plan))
    assert time.monotonic() - started < 1
    assert result.status is ResultStatus.FAILED


def test_subprocess_cancellation_terminates_running_command(tmp_path: Path):
    event = threading.Event()
    plan = plan_for(tmp_path, {"id": "sleep", "kind": ActionKind.COMMAND, "target": "python", "command": ("python", "-c", "import time; time.sleep(2)"), "timeout_seconds": 5, "capability": Capability.TERMINAL_EXECUTE})
    threading.Thread(target=lambda: (time.sleep(0.05), event.set()), daemon=True).start()
    result = AutomationRunner().execute(plan, approvals=approved(plan), cancellation=event)
    assert result.automation_status is AutomationStatus.CANCELLED
    assert result.status is not ResultStatus.SUCCESS


def test_successful_command_stops_redirected_descendant_before_return(tmp_path: Path):
    ready = tmp_path / "child-ready"
    marker = tmp_path / "child-survived"
    pid_file = tmp_path / "child.pid"
    child_code = (
        "import time; from pathlib import Path; "
        f"Path({str(ready)!r}).write_text('ready'); "
        "time.sleep(0.35); "
        f"Path({str(marker)!r}).write_text('survived')"
    )
    parent_code = (
        "import subprocess,sys,time\n"
        "from pathlib import Path\n"
        f"child=subprocess.Popen([sys.executable, '-c', {child_code!r}], "
        "stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n"
        f"ready=Path({str(ready)!r})\n"
        "deadline=time.monotonic()+1\n"
        "while not ready.exists() and time.monotonic()<deadline:\n"
        "    time.sleep(0.005)\n"
        "if not ready.exists():\n"
        "    raise SystemExit(8)\n"
        f"Path({str(pid_file)!r}).write_text(str(child.pid))\n"
    )
    plan = plan_for(tmp_path, {
        "id": "quick-parent",
        "kind": ActionKind.COMMAND,
        "target": sys.executable,
        "command": (sys.executable, "-c", parent_code),
        "timeout_seconds": 2,
        "capability": Capability.TERMINAL_EXECUTE,
    })

    result = AutomationRunner().execute(plan, approvals=approved(plan))

    assert result.status is ResultStatus.SUCCESS
    assert pid_file.exists()
    deadline = time.monotonic() + 0.75
    while not marker.exists() and time.monotonic() < deadline:
        time.sleep(0.01)
    assert not marker.exists(), "successful command left its redirected descendant running"


@pytest.mark.parametrize("termination", ("cancel", "timeout"))
def test_command_termination_stops_descendant_processes(tmp_path: Path, termination: str):
    ready = tmp_path / "child-ready"
    pid_file = tmp_path / "child.pid"
    marker = tmp_path / "child-survived"
    child_code = (
        "import signal,time\n"
        "from pathlib import Path\n"
        "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
        f"Path({str(ready)!r}).write_text('ready')\n"
        "time.sleep(0.8)\n"
        f"Path({str(marker)!r}).write_text('survived')\n"
    )
    parent_code = (
        "import subprocess,sys,time\n"
        "from pathlib import Path\n"
        f"child=subprocess.Popen([sys.executable, '-c', {child_code!r}], "
        "stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n"
        f"ready=Path({str(ready)!r})\n"
        "deadline=time.monotonic()+1\n"
        "while not ready.exists() and time.monotonic()<deadline:\n"
        "    time.sleep(0.005)\n"
        "if not ready.exists():\n"
        "    raise SystemExit(8)\n"
        f"Path({str(pid_file)!r}).write_text(str(child.pid))\n"
        "time.sleep(30)\n"
    )
    cancellation = threading.Event()
    timeout = 0.5 if termination == "timeout" else 5
    plan = plan_for(tmp_path, {
        "id": "tree",
        "kind": ActionKind.COMMAND,
        "target": sys.executable,
        "command": (sys.executable, "-c", parent_code),
        "timeout_seconds": timeout,
        "capability": Capability.TERMINAL_EXECUTE,
    })

    watcher = None
    if termination == "cancel":
        def cancel_after_child_starts():
            deadline = time.monotonic() + 2
            while not pid_file.exists() and time.monotonic() < deadline:
                time.sleep(0.005)
            cancellation.set()

        watcher = threading.Thread(target=cancel_after_child_starts, daemon=True)
        watcher.start()

    result = AutomationRunner().execute(
        plan,
        approvals=approved(plan),
        cancellation=cancellation if termination == "cancel" else None,
    )
    if watcher is not None:
        watcher.join(timeout=1)

    assert ready.exists()
    assert pid_file.exists()
    if termination == "cancel":
        assert result.automation_status is AutomationStatus.CANCELLED
    else:
        assert result.status is ResultStatus.FAILED
    deadline = time.monotonic() + 1.1
    while not marker.exists() and time.monotonic() < deadline:
        time.sleep(0.01)
    assert not marker.exists(), "descendant survived Automation termination"


def test_idempotent_action_retries_and_succeeds(tmp_path: Path):
    attempts = 0

    class Retryable:
        def execute(self, action, workspace):
            nonlocal attempts
            attempts += 1
            return {"verified": attempts == 2, "retry_safe": True, "evidence": f"attempt:{attempts}"}

    plan = plan_for(tmp_path, {"id": "read", "kind": ActionKind.FILE_READ, "target": "input.txt", "capability": Capability.FILE_READ})
    (tmp_path / "input.txt").write_text("x")
    result = AutomationRunner(adapter=Retryable()).execute(plan, approvals=approved(plan), retry_attempts=1)
    assert result.status is ResultStatus.SUCCESS
    assert attempts == 2


def test_sigterm_handler_can_cancel_without_success(tmp_path: Path):
    event = threading.Event()
    plan = plan_for(tmp_path, write_action())
    old = signal.getsignal(signal.SIGTERM)
    try:
        signal.signal(signal.SIGTERM, lambda *_: event.set())
        signal.raise_signal(signal.SIGTERM)
        result = AutomationRunner().execute(plan, approvals=approved(plan), cancellation=event)
    finally:
        signal.signal(signal.SIGTERM, old)
    assert result.automation_status is AutomationStatus.CANCELLED
    assert result.status is not ResultStatus.SUCCESS


def test_state_cleanup_and_two_home_isolation(tmp_path: Path):
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir(); b.mkdir()
    plan = plan_for(a, write_action())
    result = AutomationRunner().execute(plan, approvals=approved(plan))
    assert (a / "note.txt").read_text() == "hello"
    assert not (b / "note.txt").exists()
    assert not (a / ".automation-state").exists()
    assert not (b / ".automation-state").exists()
