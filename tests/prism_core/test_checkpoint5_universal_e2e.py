from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import pytest

from prism_core.contracts import Capability, ModeId, ResultStatus
from prism_core.gateway import GatewayResult, ModelGatewayAdapter
from prism_core.session import PrismSessionAdapter
from prism_core.universal import UniversalCheckout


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


def checkout(tmp_path, provider=None, executor=None):
    db = FakeSessionDB()
    session = PrismSessionAdapter(db, prism_home=str(tmp_path))
    gateway = ModelGatewayAdapter(provider or (lambda request: "deterministic answer"))
    return UniversalCheckout(session=session, gateway=gateway, executor=executor or (lambda request: {"output": "ok"}), workspace_root=tmp_path), db


def test_plain_request_returns_response_and_persists_mode_metadata(tmp_path):
    app, db = checkout(tmp_path)

    result = app.handle("hello", session_id="s1")

    assert result.status is ResultStatus.SUCCESS
    assert result.final_answer == "deterministic answer"
    assert result.mode_id is ModeId.UNIVERSAL
    assert result.mode_version == "1.0.0"
    assert db.rows["s1"]["model_config"]
    assert app.receipt(result).metadata["mode"] == "universal"


def test_file_read_is_allowed_write_is_pending_and_reports_actual_target(tmp_path):
    target = tmp_path / "input.txt"
    target.write_text("fixture content")
    app, _ = checkout(tmp_path)

    read = app.file_read(str(target), session_id="s1")
    write = app.file_write(str(tmp_path / "output.txt"), "new", session_id="s1")

    assert read.status is ResultStatus.SUCCESS
    assert read.final_answer == "fixture content"
    assert read.receipt.metadata["target"] == str(target)
    assert write.status is ResultStatus.PENDING_APPROVAL
    assert write.receipt.metadata["target"] == str(tmp_path / "output.txt")
    assert not (tmp_path / "output.txt").exists()


def test_file_read_rejects_targets_outside_workspace_root(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_text("outside secret")
    link = root / "external.txt"
    link.symlink_to(outside)
    app, _ = checkout(root)

    direct = app.file_read(str(outside), session_id="s1")
    linked = app.file_read(str(link), session_id="s2")

    assert direct.status is ResultStatus.FAILED
    assert linked.status is ResultStatus.FAILED
    assert direct.errors == linked.errors == ("workspace_path_denied",)
    assert "outside secret" not in direct.final_answer + linked.final_answer


def test_file_read_rejects_symlink_swap_after_validation(tmp_path, monkeypatch):
    root = tmp_path / "workspace"
    root.mkdir()
    target = root / "notes.txt"
    target.write_text("inside canary")
    outside = tmp_path / "outside.txt"
    outside.write_text("outside canary")
    app, _ = checkout(root)
    import prism_core.workspace as workspace_module

    original_path_open = type(target).open
    original_os_open = workspace_module.os.open
    swapped = False

    def swap_once(path):
        nonlocal swapped
        is_target = path == target or path == target.name
        if is_target and not swapped:
            target.unlink()
            target.symlink_to(outside)
            swapped = True

    def swap_before_path_open(path, *args, **kwargs):
        swap_once(path)
        return original_path_open(path, *args, **kwargs)

    def swap_before_descriptor_open(path, *args, **kwargs):
        swap_once(path)
        return original_os_open(path, *args, **kwargs)

    monkeypatch.setattr(type(target), "open", swap_before_path_open)
    monkeypatch.setattr(workspace_module.os, "open", swap_before_descriptor_open)
    monkeypatch.setattr(
        workspace_module.os,
        "supports_dir_fd",
        workspace_module.os.supports_dir_fd | {swap_before_descriptor_open},
    )

    result = app.file_read(str(target), session_id="s1")

    assert swapped
    assert result.status is ResultStatus.FAILED
    assert result.errors == ("workspace_path_denied",)
    assert "outside canary" not in result.final_answer


@pytest.mark.require_symlinks
def test_file_read_rejects_workspace_root_symlink_swap(tmp_path, monkeypatch):
    import prism_core.workspace as workspace_module

    root = tmp_path / "workspace"
    root.mkdir()
    (root / "notes.txt").write_text("inside canary")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "notes.txt").write_text("outside canary")
    moved = tmp_path / "moved-workspace"
    app, _ = checkout(root)
    original_open_root = workspace_module._open_workspace_root
    swapped = False

    def swap_before_root_open(root_path):
        nonlocal swapped
        if Path(root_path) == root and not swapped:
            root.rename(moved)
            root.symlink_to(outside, target_is_directory=True)
            swapped = True
        return original_open_root(root_path)

    monkeypatch.setattr(workspace_module, "_open_workspace_root", swap_before_root_open)

    result = app.file_read("notes.txt", session_id="s1")

    assert swapped
    assert root.is_symlink()
    assert result.status is ResultStatus.FAILED
    assert result.errors == ("workspace_path_denied",)
    assert "outside canary" not in result.final_answer


def test_automation_dry_run_precedes_approval_and_never_fakes_verification(tmp_path):
    calls = []
    app, _ = checkout(tmp_path, executor=lambda request: calls.append(request) or {"output": "executed", "receipt": "exec-1"})

    draft = app.automation("touch fixture", target="fixture.txt", session_id="s1", dry_run=True)
    blocked = app.automation("touch fixture", target="fixture.txt", session_id="s1", execute=True)
    failed = app.verify_plan(blocked.plan_id, passed=False)

    assert draft.status is ResultStatus.PARTIAL
    assert draft.receipt.metadata["phase"] == "inspect"
    assert blocked.status is ResultStatus.PENDING_APPROVAL
    assert calls == []
    assert failed.status is ResultStatus.FAILED
    assert failed.verification_status == "failed"
    assert failed.receipt.metadata["verified"] is False


def test_search_uses_the_safe_universal_internet_capabilities(tmp_path):
    requests = []
    app, _ = checkout(
        tmp_path,
        provider=lambda request: requests.append(request) or "search-enabled response",
    )

    result = app.search("Prism", session_id="s1")

    assert result.status is ResultStatus.SUCCESS
    assert result.final_answer == "search-enabled response"
    assert requests[0]["requested_capabilities"] == frozenset({"web_search", "web_extract"})


def test_complex_plan_persists_phases_and_failed_verify_is_not_verified(tmp_path):
    app, _ = checkout(tmp_path)

    result = app.plan("prepare report", target="report.md", session_id="s1", verify_passed=False)
    state = app.session.load_mode_state("s1")

    assert result.status is ResultStatus.FAILED
    assert result.verification_status == "failed"
    assert state["plan"]["phases"] == ["draft", "inspect", "approve", "execute", "verify", "report"]
    assert state["plan"]["checkpoint"]["status"] == "failed"
    assert result.receipt.metadata["verification"] == "NOT VERIFIED"


def test_handoff_exposes_only_public_result_evidence_and_plan_metadata(tmp_path):
    app, _ = checkout(tmp_path)
    result = app.plan("prepare", target="x", session_id="s1", verify_passed=True)
    app.session.save_mode_state("s1", {"secret": "nope", "approval": "local-only", "plan": {"id": result.plan_id}})

    handoff = app.handoff(ModeId.CODER, result)

    assert handoff.to_mode is ModeId.CODER
    assert set(handoff.payload) == {"status", "final_answer", "evidence", "plan_metadata"}
    assert "secret" not in repr(handoff)
    assert "approval" not in repr(handoff)


def test_provider_error_timeout_cancellation_are_safe_and_bounded_retry_keeps_policy(tmp_path):
    attempts = []

    def provider(request):
        attempts.append(1)
        if len(attempts) == 1:
            raise TimeoutError("slow")
        return GatewayResult.success("recovered")

    app, _ = checkout(tmp_path, provider=provider)
    first = app.handle("retry", session_id="s1")
    retry = app.retry("s1")

    assert first.status is ResultStatus.FAILED
    assert first.errors == ("provider_timeout",)
    assert retry.status is ResultStatus.SUCCESS
    assert retry.final_answer == "recovered"
    assert retry.receipt.metadata["policy"] == "universal"
    assert len(attempts) == 2
