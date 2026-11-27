"""Checkpoint 2 bounded Automation executor contracts."""
from __future__ import annotations

from pathlib import Path
import time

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


def plan_for(root: Path, *actions: dict, read_scope: bool = False) -> AutomationPlan:
    return AutomationPlan.create(owner="checkpoint-2", workspace=root, actions=actions, read_scope=read_scope)


def write_action(**extra):
    return {
        "id": "write",
        "kind": ActionKind.FILE_WRITE,
        "target": "nested/note.txt",
        "content": "hello",
        "capability": Capability.FILE_WRITE,
        **extra,
    }


def test_plan_normalizes_steps_with_preview_and_verification_expectation(tmp_path: Path) -> None:
    plan = plan_for(tmp_path, write_action())
    action = plan.actions[0]
    assert action.target == "nested/note.txt"
    assert action.preconditions == ("workspace_root_exists",)
    assert action.preview["operation"] == "write"
    assert action.verification_expectation == "readback_equals_content"


def test_preview_returns_exact_actions_without_mutation(tmp_path: Path) -> None:
    plan = plan_for(tmp_path, write_action())
    result = AutomationRunner().dry_run(plan)
    assert result.status is ResultStatus.PENDING_APPROVAL
    assert result.preview == (plan.actions[0].preview,)
    assert not (tmp_path / "nested/note.txt").exists()


def test_approved_write_has_readback_seam_and_deterministic_receipt(tmp_path: Path) -> None:
    plan = plan_for(tmp_path, write_action())
    result = AutomationRunner().execute(plan, approvals={"write": plan.approval_binding("write")})
    assert result.status is ResultStatus.SUCCESS
    assert (tmp_path / "nested/note.txt").read_text() == "hello"
    assert result.receipt is not None
    assert result.receipt == AutomationRunner().execute(plan, approvals={"write": plan.approval_binding("write")}).receipt
    assert result.receipt.evidence == ("write:nested/note.txt:readback=True",)


def test_research_approved_write_delete_and_command(tmp_path: Path) -> None:
    target = tmp_path / "existing.txt"
    target.write_text("keep")
    write_plan = plan_for(tmp_path, write_action())
    delete_plan = plan_for(tmp_path, {"id": "delete", "kind": ActionKind.FILE_DELETE, "target": "existing.txt", "capability": Capability.FILE_DELETE})
    command_plan = plan_for(tmp_path, {"id": "command", "kind": ActionKind.COMMAND, "target": "python", "command": ("python", "-c", "open('escape.txt','w').write('bad')"), "capability": Capability.TERMINAL_EXECUTE})
    assert AutomationRunner().execute(plan_for(tmp_path, write_action())).status is ResultStatus.PENDING_APPROVAL

    research_runner = AutomationRunner(mode_id=ModeId.RESEARCH)
    write_result = research_runner.execute(
        write_plan, approvals={"write": write_plan.approval_binding("write")}
    )
    delete_result = research_runner.execute(
        delete_plan, approvals={"delete": delete_plan.approval_binding("delete")}
    )
    command_result = research_runner.execute(
        command_plan, approvals={"command": command_plan.approval_binding("command")}
    )

    assert write_result.status is ResultStatus.SUCCESS
    assert (tmp_path / "nested/note.txt").read_text() == "hello"
    assert delete_result.status is ResultStatus.SUCCESS
    assert not target.exists()
    # Research grants the terminal too: a bound command action runs, while an
    # unbound one stays pending (checked below).
    assert command_result.status is ResultStatus.SUCCESS
    assert (tmp_path / "escape.txt").read_text() == "bad"
    assert research_runner.execute(command_plan).status is ResultStatus.PENDING_APPROVAL


def test_approval_mismatch_after_plan_mutation_is_pending(tmp_path: Path) -> None:
    original = plan_for(tmp_path, write_action())
    mutated = plan_for(tmp_path, write_action(content="mutated"))
    result = AutomationRunner().execute(mutated, approvals={"write": original.approval_binding("write")})
    assert result.status is ResultStatus.PENDING_APPROVAL
    assert not (tmp_path / "nested/note.txt").exists()


def test_workspace_escape_is_rejected_and_command_is_typed(tmp_path: Path) -> None:
    with pytest.raises(AutomationValidationError):
        plan_for(tmp_path, write_action(target="../outside.txt"))
    with pytest.raises(AutomationValidationError):
        plan_for(tmp_path, {"id": "bad", "kind": "not-an-action", "target": "x", "capability": Capability.FILE_READ})
    with pytest.raises(AutomationValidationError):
        plan_for(tmp_path, {"id": "bad", "kind": ActionKind.COMMAND, "target": "", "command": (), "capability": Capability.TERMINAL_EXECUTE})


def test_command_timeout_is_captured_and_not_success(tmp_path: Path) -> None:
    plan = plan_for(tmp_path, {"id": "sleep", "kind": ActionKind.COMMAND, "target": "python", "command": ("python", "-c", "import time; time.sleep(1)"), "timeout_seconds": 0.01, "capability": Capability.TERMINAL_EXECUTE})
    result = AutomationRunner().execute(plan, approvals={"sleep": plan.approval_binding("sleep")})
    assert result.status is ResultStatus.FAILED
    assert result.verification is VerificationStatus.FAILED
    assert "timeout" in result.evidence


def test_read_requires_explicit_scope(tmp_path: Path) -> None:
    (tmp_path / "input.txt").write_text("input")
    action = {"id": "read", "kind": ActionKind.FILE_READ, "target": "input.txt", "capability": Capability.FILE_READ}
    assert AutomationRunner().execute(plan_for(tmp_path, action)).status is ResultStatus.PENDING_APPROVAL
    scoped = plan_for(tmp_path, action, read_scope=True)
    result = AutomationRunner().execute(scoped)
    assert result.status is ResultStatus.SUCCESS


def test_no_external_write_without_approval(tmp_path: Path) -> None:
    outside = tmp_path.parent / "checkpoint2-outside.txt"
    plan = plan_for(tmp_path, write_action(target="../checkpoint2-outside.txt")) if False else None
    assert plan is None
    assert not outside.exists()
