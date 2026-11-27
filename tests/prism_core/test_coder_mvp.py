"""Checkpoint 1 behavior contracts for the minimal Coder mode."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import shlex

import pytest

from prism_core.coder import CoderCheckout
from prism_core.contracts import ModeId, ResultStatus
from prism_core.session import PrismSessionAdapter


@dataclass
class FakeSessionDB:
    rows: dict[str, dict] = field(default_factory=dict)

    def create_session(self, session_id: str, source: str, **kwargs) -> str:
        self.rows.setdefault(session_id, {"id": session_id, "source": source, **kwargs})
        return session_id

    def get_session(self, session_id: str):
        return self.rows.get(session_id)

    def update_session_meta(self, session_id: str, model_config_json: str, model=None) -> None:
        self.rows[session_id]["model_config"] = model_config_json


@pytest.fixture
def checkout(tmp_path):
    db = FakeSessionDB()
    session = PrismSessionAdapter(db, prism_home=str(tmp_path))
    return CoderCheckout(session=session), tmp_path, db


def test_plan_is_non_mutating_and_contains_required_sections(checkout):
    app, root, _ = checkout
    result = app.plan("fix parser", workspace=str(root), files=["parser.py"])

    assert result.status is ResultStatus.PARTIAL
    assert result.next_action == "manual_review"
    assert set(result.plan) == {"task", "files", "steps", "tests", "risks", "assumptions"}
    assert result.plan["steps"][1] == "prepare proposed workspace edits for explicit approval"
    assert result.plan["tests"] == ("not executed by Coder; command execution is disabled",)
    assert result.plan["risks"][2] == "writes require an approved plan and explicit approval; deletion requires explicit approval"
    assert result.changed_files == ()
    assert not (root / "coder-state.json").exists()
    assert app.session.load_mode_state("coder-plan")["action"] == "plan"


def test_implement_creates_and_overwrites_after_approval(checkout):
    app, root, _ = checkout
    existing = root / "existing.txt"
    existing.write_text("original", encoding="utf-8")
    app._approval = lambda _request: True
    approved_plan = {"approved": True}

    created = app.implement(
        "new-file.txt", "new", workspace=str(root), approved=None,
        approved_plan=approved_plan,
    )
    overwritten = app.implement(
        "existing.txt", "replacement", workspace=str(root), approved=None,
        approved_plan=approved_plan,
    )

    assert created.status is ResultStatus.SUCCESS
    assert created.changed_files == ("new-file.txt",)
    assert (root / "new-file.txt").read_text(encoding="utf-8") == "new"
    assert overwritten.status is ResultStatus.SUCCESS
    assert existing.read_text(encoding="utf-8") == "replacement"


def test_test_fails_closed_even_when_approved(checkout):
    app, root, _ = checkout
    side_effect = root / "command-side-effect.txt"
    code = f"from pathlib import Path; Path({str(side_effect)!r}).write_text('ran')"

    result = app.test(f"python -c {shlex.quote(code)}", workspace=str(root), approved=True)

    assert result.status is ResultStatus.FAILED
    assert result.errors == ("command_execution_denied",)
    assert result.final_answer == "Coder command execution is disabled."
    assert not side_effect.exists()


def test_implementation_requires_approved_plan(checkout):
    app, root, _ = checkout
    for approved in (False, None, True):
        result = app.implement("unplanned.txt", "new", workspace=str(root), approved=approved)
        assert result.status is ResultStatus.FAILED
        assert result.errors == ("unapproved_plan",)
        assert not (root / "unplanned.txt").exists()


def test_test_never_executes_even_when_marked_unverified(checkout):
    app, root, _ = checkout
    side_effect = root / "unverified-command-side-effect.txt"
    code = f"from pathlib import Path; Path({str(side_effect)!r}).write_text('ran')"
    unverified = app.test(
        f"python -c {shlex.quote(code)}", workspace=str(root),
        approved=True, verified=False,
    )
    assert unverified.status is ResultStatus.FAILED
    assert unverified.errors == ("command_execution_denied",)
    assert not side_effect.exists()


def test_debug_only_proposes_and_never_applies_patch(checkout):
    app, root, _ = checkout
    for approved in (None, True):
        result = app.debug("bad", workspace=str(root), approved=approved)
        assert result.status is ResultStatus.PARTIAL
        assert result.next_action == "manual_review"
        assert result.plan["patch_applied"] is False
        assert result.changed_files == ()
        assert not (root / ".prism" / "debug_fix.txt").exists()


def test_review_is_read_only_and_wrong_mode_state_is_rejected(checkout):
    app, root, db = checkout
    reviewed = app.review(workspace=str(root), diff="diff --git a/a.py b/a.py", tests=("exit_code=0",))
    assert reviewed.status is ResultStatus.PARTIAL
    assert reviewed.changed_files == ()

    db.rows["s"] = {"id": "s", "model_config": '{"prism": {"home": "' + str(root) + '", "mode_state": {"mode": "universal"}}}'}
    with pytest.raises(ValueError, match="mode state"):
        app.ensure_coder_state("s")


def test_delete_removes_approved_regular_workspace_file(checkout):
    app, root, _ = checkout
    target = root / "removable.txt"
    target.write_text("workspace content", encoding="utf-8")
    app._approval = lambda _request: True

    result = app.delete("removable.txt", workspace=str(root), approved=None)

    assert result.status is ResultStatus.SUCCESS
    assert result.changed_files == ("removable.txt",)
    assert result.verification_status == "verified"
    assert not target.exists()


def test_delete_without_approval_callback_returns_pending(checkout):
    app, root, _ = checkout
    target = root / "pending-delete.txt"
    target.write_text("keep until approved", encoding="utf-8")
    requests = []
    app._approval = requests.append

    result = app.delete("pending-delete.txt", workspace=str(root))

    assert result.status is ResultStatus.PENDING_APPROVAL
    assert result.pending_approvals == ("file_delete:pending-delete.txt",)
    assert len(requests) == 1
    assert requests[0].action == "delete"
    assert requests[0].target == "pending-delete.txt"
    assert target.read_text(encoding="utf-8") == "keep until approved"


def test_delete_approval_preview_uses_canonical_target(checkout):
    app, root, _ = checkout
    target = root / "package" / "pending-target.txt"
    target.parent.mkdir()
    target.write_text("keep until approved", encoding="utf-8")
    requests = []
    app._approval = requests.append

    result = app.delete("package/./pending-target.txt", workspace=str(root))

    assert result.status is ResultStatus.PENDING_APPROVAL
    assert result.pending_approvals == ("file_delete:package/pending-target.txt",)
    assert len(requests) == 1
    assert requests[0].target == "package/pending-target.txt"
    assert target.read_text(encoding="utf-8") == "keep until approved"


def test_delete_denial_preserves_regular_workspace_file(checkout):
    app, root, _ = checkout
    target = root / "denied-delete.txt"
    target.write_text("preserve", encoding="utf-8")
    app._approval = lambda _request: False

    result = app.delete("denied-delete.txt", workspace=str(root))

    assert result.status is ResultStatus.FAILED
    assert result.errors == ("approval_denied",)
    assert target.read_text(encoding="utf-8") == "preserve"


def test_delete_waits_for_approval_without_workspace_mutation(checkout):
    app, root, _ = checkout
    parent = root / "package"
    parent.mkdir()
    target = parent / "victim.txt"
    target.write_text("inside canary", encoding="utf-8")

    result = app.delete("package/victim.txt", workspace=str(root))

    assert parent.is_dir()
    assert target.read_text(encoding="utf-8") == "inside canary"
    assert result.status is ResultStatus.PENDING_APPROVAL
    assert result.pending_approvals == ("file_delete:package/victim.txt",)
    assert result.verification_status != "verified"
