from __future__ import annotations

from pathlib import Path

import pytest

from prism_core.automation import (
    ActionKind,
    ApprovalBinding,
    AutomationPlan,
    AutomationRunner,
    AutomationStatus,
    AutomationValidationError,
    VerificationStatus,
)
from prism_core.contracts import Capability, ModeId, ResultStatus


def plan_for(tmp_path: Path, *actions: dict, mode: ModeId = ModeId.AUTOMATION) -> AutomationPlan:
    return AutomationPlan.create(owner="test", workspace=tmp_path, actions=actions)


def write_action(**extra):
    return {"id": "write", "kind": ActionKind.FILE_WRITE, "target": "note.txt", "content": "hello", "capability": Capability.FILE_WRITE, **extra}


def test_valid_plan_has_stable_order_hash_and_snapshot(tmp_path: Path) -> None:
    first = plan_for(tmp_path, write_action())
    second = plan_for(tmp_path, write_action())
    assert first.plan_hash == second.plan_hash
    assert [action.id for action in first.actions] == ["write"]
    assert '"actions"' in first.snapshot


def test_malformed_and_duplicate_action_ids_are_rejected(tmp_path: Path) -> None:
    with pytest.raises(AutomationValidationError):
        plan_for(tmp_path, write_action(id="bad id"))
    with pytest.raises(AutomationValidationError, match="duplicate"):
        plan_for(tmp_path, write_action(), write_action(id="write"))


def test_unknown_action_kind_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        plan_for(tmp_path, {"id": "x", "kind": "network", "target": "x", "capability": Capability.FILE_READ})


def test_path_escape_is_rejected_at_plan_boundary(tmp_path: Path) -> None:
    with pytest.raises(AutomationValidationError, match="path escape"):
        plan_for(tmp_path, write_action(target="../outside.txt"))


def test_command_action_runs_only_after_its_approval_binding(tmp_path: Path) -> None:
    plan = plan_for(tmp_path, {
        "id": "run", "kind": ActionKind.COMMAND, "target": "python -c 'print(1)'",
        "command": ("python", "-c", "print(1)"), "capability": Capability.TERMINAL_EXECUTE,
    })
    pending = AutomationRunner(mode_id=ModeId.UNIVERSAL).execute(plan)
    assert pending.automation_status is AutomationStatus.PENDING_APPROVAL
    assert pending.executed_action_ids == ()

    result = AutomationRunner(mode_id=ModeId.UNIVERSAL).execute(
        plan, approvals={"run": plan.approval_binding("run")}
    )
    assert result.automation_status is AutomationStatus.SUCCESS


def test_global_floor_keeps_destructive_write_pending_without_binding(tmp_path: Path) -> None:
    result = AutomationRunner().execute(plan_for(tmp_path, write_action()))
    assert result.status is ResultStatus.PENDING_APPROVAL
    assert result.pending_action_ids == ("write",)
    assert not (tmp_path / "note.txt").exists()


def test_preview_never_calls_executor_or_writes(tmp_path: Path) -> None:
    plan = plan_for(tmp_path, write_action())
    result = AutomationRunner().preview(plan)
    assert result.automation_status is AutomationStatus.PREVIEW
    assert not (tmp_path / "note.txt").exists()


def test_approval_is_bound_to_exact_plan_and_action(tmp_path: Path) -> None:
    plan = plan_for(tmp_path, write_action())
    changed = plan_for(tmp_path, write_action(content="changed"))
    result = AutomationRunner().execute(changed, approvals={"write": plan.approval_binding("write")})
    assert result.status is ResultStatus.PENDING_APPROVAL
    assert not (tmp_path / "note.txt").exists()


def test_cancellation_is_terminal_and_does_not_execute(tmp_path: Path) -> None:
    result = AutomationRunner().execute(plan_for(tmp_path, write_action()), cancel=True)
    assert result.automation_status is AutomationStatus.CANCELLED
    assert result.recovery.value == "cancelled"
    assert not (tmp_path / "note.txt").exists()


def test_success_requires_verification_evidence(tmp_path: Path) -> None:
    class Unverified:
        def execute(self, action, workspace):
            return {"verified": False, "evidence": "untrusted"}

    plan = plan_for(tmp_path, write_action())
    result = AutomationRunner(adapter=Unverified()).execute(
        plan, approvals={"write": plan.approval_binding("write")}
    )
    assert result.status is ResultStatus.NOT_VERIFIED
    assert result.verification is VerificationStatus.NOT_VERIFIED
    assert result.receipt is None


def test_receipt_contains_no_credentials_or_private_session_state(tmp_path: Path) -> None:
    plan = plan_for(tmp_path, write_action())
    result = AutomationRunner().execute(plan, approvals={"write": plan.approval_binding("write")})
    assert result.receipt is not None
    rendered = repr(result.receipt).lower()
    assert all(secret not in rendered for secret in ("token", "password", "api_key", "credential"))
    assert not hasattr(result.receipt, "session_state")
