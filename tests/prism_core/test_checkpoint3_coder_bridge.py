"""Checkpoint 3 behavior contracts for Coder's shared execution bridge."""
from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
import shlex
from difflib import unified_diff

from prism_core.coder import CoderCheckout
from prism_core.gateway import GatewayResult
from prism_core.session import PrismSessionAdapter
from prism_core.contracts import ResultStatus


@dataclass
class DB:
    rows: dict[str, dict] = field(default_factory=dict)

    def create_session(self, session_id, source, **kwargs):
        self.rows.setdefault(session_id, {"id": session_id, "source": source, **kwargs})
        return session_id

    def get_session(self, session_id):
        return self.rows.get(session_id)

    def update_session_meta(self, session_id, model_config_json, model=None):
        self.rows[session_id]["model_config"] = model_config_json


@dataclass
class Gateway:
    result: GatewayResult = field(default_factory=lambda: GatewayResult.success("model evidence"))
    calls: list[dict] = field(default_factory=list)

    def complete(self, request):
        self.calls.append(request)
        return self.result


def make(tmp_path, gateway=None, home="A"):
    db = DB()
    app = CoderCheckout(session=PrismSessionAdapter(db, prism_home=f"{tmp_path}/{home}"), gateway=gateway)
    return app, db


def test_plan_uses_one_read_only_model_request_and_persists_public_state(tmp_path):
    gateway = Gateway()
    app, db = make(tmp_path, gateway)
    result = app.plan("fix parser", workspace=str(tmp_path), session_id="plan-1")
    assert result.status is ResultStatus.PARTIAL
    assert len(gateway.calls) == 1
    assert gateway.calls[0]["requested_capabilities"] == {"file_read"}
    state = json.loads(db.rows["plan-1"]["model_config"])
    assert state["prism_namespaces"][f"{tmp_path}/A"]["mode_state"]["approved"] is False
    serialized = json.dumps(state).lower()
    assert '"credential"' not in serialized and '"token"' not in serialized and '"password"' not in serialized


def test_implement_rejects_unapproved_plan_and_receipt_is_verifiable(tmp_path):
    gateway = Gateway()
    app, _ = make(tmp_path, gateway)
    rejected = app.implement("x.txt", "x", workspace=str(tmp_path), approved=True, approved_plan={"approved": False})
    assert rejected.errors == ("unapproved_plan",)
    assert not (tmp_path / "x.txt").exists()
    app._approval = lambda _request: True
    result = app.implement("x.txt", "x", workspace=str(tmp_path), approved=None, approved_plan={"approved": True})
    assert result.status is ResultStatus.SUCCESS
    assert (tmp_path / "x.txt").read_text(encoding="utf-8") == "x"
    assert json.loads(result.receipt)["changed_files"] == ["x.txt"]


def test_implement_receipt_hashes_the_unified_file_diff(tmp_path):
    app, _ = make(tmp_path)
    app._approval = lambda _request: True
    target = tmp_path / "receipt.txt"
    target.write_text("before\n", encoding="utf-8")

    result = app.implement(
        "receipt.txt", "after\n", workspace=str(tmp_path), approved=None,
        approved_plan={"approved": True},
    )

    expected_diff = "".join(unified_diff(
        ["before\n"], ["after\n"],
        fromfile="a/receipt.txt", tofile="b/receipt.txt",
    ))
    assert json.loads(result.receipt)["diff_sha256"] == hashlib.sha256(
        expected_diff.encode("utf-8")
    ).hexdigest()


def test_implement_receipt_hashes_empty_file_creation_diff(tmp_path):
    app, _ = make(tmp_path)
    app._approval = lambda _request: True

    result = app.implement(
        "empty.txt", "", workspace=str(tmp_path), approved=None,
        approved_plan={"approved": True},
    )

    expected_diff = "--- /dev/null\n+++ b/empty.txt\n"
    assert json.loads(result.receipt)["diff_sha256"] == hashlib.sha256(
        expected_diff.encode("utf-8")
    ).hexdigest()


def test_delete_receipt_hashes_the_unified_file_diff(tmp_path):
    app, _ = make(tmp_path)
    app._approval = lambda _request: True
    target = tmp_path / "removed.txt"
    target.write_text("remove me\n", encoding="utf-8")

    result = app.delete("removed.txt", workspace=str(tmp_path), approved=None)

    expected_diff = "".join(unified_diff(
        ["remove me\n"], [],
        fromfile="a/removed.txt", tofile="b/removed.txt",
    ))
    assert json.loads(result.receipt)["diff_sha256"] == hashlib.sha256(
        expected_diff.encode("utf-8")
    ).hexdigest()


def test_test_rejects_command_without_side_effect(tmp_path):
    app, _ = make(tmp_path)
    side_effect = tmp_path / "command-side-effect.txt"
    code = f"from pathlib import Path; Path({str(side_effect)!r}).write_text('ran')"

    result = app.test(f"python -c {shlex.quote(code)}", workspace=str(tmp_path), approved=True)

    assert result.status is ResultStatus.FAILED
    assert result.errors == ("command_execution_denied",)
    assert not side_effect.exists()


def test_debug_stop_is_bounded_without_a_repair_loop(tmp_path):
    gateway = Gateway()
    app, _ = make(tmp_path, gateway)
    result = app.debug("failure", workspace=str(tmp_path), max_turns=0)
    assert result.status is ResultStatus.FAILED
    assert result.errors == ("debug_stop",)
    assert gateway.calls == []


def test_provider_failure_and_cancellation_are_normalized(tmp_path):
    timeout, _ = make(tmp_path, Gateway(GatewayResult.timeout()))
    cancelled, _ = make(tmp_path, Gateway(GatewayResult.cancelled()))
    assert timeout.plan("x", workspace=str(tmp_path)).errors == ("provider_timeout",)
    assert cancelled.plan("x", workspace=str(tmp_path)).errors == ("provider_cancelled",)


def test_review_is_read_only_and_state_isolated_by_home(tmp_path):
    db = DB()
    a = CoderCheckout(session=PrismSessionAdapter(db, prism_home="A"))
    b = CoderCheckout(session=PrismSessionAdapter(db, prism_home="B"))
    a._start("same")
    a.session.save_mode_state("same", {"mode": "coder", "marker": "A"})
    b._start("same")
    b.session.save_mode_state("same", {"mode": "coder", "marker": "B"})
    assert a.session.load_mode_state("same")["marker"] == "A"
    assert b.session.load_mode_state("same")["marker"] == "B"
    before = sorted(p.name for p in tmp_path.iterdir())
    reviewed = b.review(workspace=str(tmp_path), diff="security review")
    assert reviewed.plan is not None
    assert reviewed.plan["write_performed"] is False
    assert sorted(p.name for p in tmp_path.iterdir()) == before


def test_implement_without_approval_callback_returns_pending(tmp_path):
    app, _ = make(tmp_path)
    requests = []
    app._approval = requests.append

    result = app.implement(
        "pending-write.txt", "pending content", workspace=str(tmp_path),
        approved_plan={"approved": True},
    )

    assert result.status is ResultStatus.PENDING_APPROVAL
    assert result.pending_approvals == ("file_write:pending-write.txt",)
    assert len(requests) == 1
    assert requests[0].action == "write"
    assert requests[0].target == "pending-write.txt"
    assert not (tmp_path / "pending-write.txt").exists()


def test_denied_implementation_does_not_write(tmp_path):
    app, _ = make(tmp_path)
    requests = []

    def deny(request):
        requests.append(request)
        return False

    app._approval = deny
    target = tmp_path / "denied-write.txt"

    result = app.implement(
        "denied-write.txt", "denied content", workspace=str(tmp_path),
        approved_plan={"approved": True},
    )

    assert result.status is ResultStatus.FAILED
    assert result.errors == ("approval_denied",)
    assert len(requests) == 1
    assert not target.exists()


def test_approval_callback_can_authorize_implementation(tmp_path):
    app, _ = make(tmp_path)
    app._approval = lambda request: request.action == "write"

    result = app.implement(
        "callback-approved.txt", "approved by callback", workspace=str(tmp_path),
        approved_plan={"approved": True},
    )

    assert result.status is ResultStatus.SUCCESS
    assert (tmp_path / "callback-approved.txt").read_text(encoding="utf-8") == "approved by callback"


def test_approved_implementation_writes_file_after_approved_plan(tmp_path):
    app, _ = make(tmp_path)
    app._approval = lambda _request: True
    target = tmp_path / "created-by-approval.txt"

    result = app.implement(
        "created-by-approval.txt", "approved content", workspace=str(tmp_path),
        approved=None, approved_plan={"approved": True},
    )

    assert result.status is ResultStatus.SUCCESS
    assert target.read_text(encoding="utf-8") == "approved content"
