"""Checkpoint 2 workspace, snapshot, diff, and approval contracts."""
from __future__ import annotations

from dataclasses import dataclass, field
import json
import os
import shlex
from pathlib import Path

import pytest

from prism_core.coder import CoderCheckout
from prism_core.contracts import ResultStatus
from prism_core.session import PrismSessionAdapter
from prism_core.workspace import WorkspacePathError
from prism_core.workspace import read_context as read_workspace_context
from prism_core.workspace import snapshot as snapshot_workspace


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
    return CoderCheckout(session=PrismSessionAdapter(db, prism_home=str(tmp_path))), tmp_path


def test_workspace_rejects_traversal_and_absolute_outside_root(checkout):
    app, root = checkout
    (root / "ok.txt").write_text("ok")
    assert app.read_context(workspace=str(root), files=["ok.txt"]) == {"ok.txt": "ok"}
    with pytest.raises(ValueError, match="invalid_workspace"):
        app.read_context(workspace=str(root), files=["../ok.txt"])
    with pytest.raises(ValueError, match="invalid_workspace"):
        app.read_context(workspace=str(root), files=["/tmp/outside.txt"])


def test_approved_mutations_reject_path_escape(checkout):
    app, root = checkout
    outside = root.parent / "coder-outside-canary.txt"
    outside.write_text("preserve", encoding="utf-8")

    written = app.implement(
        "../coder-outside-canary.txt", "overwrite", workspace=str(root),
        approved=True, approved_plan={"approved": True},
    )
    deleted = app.delete("../coder-outside-canary.txt", workspace=str(root), approved=True)

    assert written.status is ResultStatus.FAILED
    assert written.errors == ("invalid_workspace",)
    assert deleted.status is ResultStatus.FAILED
    assert deleted.errors == ("invalid_workspace",)
    assert outside.read_text(encoding="utf-8") == "preserve"


@pytest.mark.require_symlinks
def test_approved_mutations_reject_symlink_targets(checkout):
    app, root = checkout
    outside = root.parent / "coder-symlink-canary.txt"
    outside.write_text("preserve", encoding="utf-8")
    linked = root / "linked-file.txt"
    linked.symlink_to(outside)

    written = app.implement(
        "linked-file.txt", "overwrite", workspace=str(root),
        approved=True, approved_plan={"approved": True},
    )
    deleted = app.delete("linked-file.txt", workspace=str(root), approved=True)

    assert written.status is ResultStatus.FAILED
    assert written.errors == ("invalid_workspace",)
    assert deleted.status is ResultStatus.FAILED
    assert deleted.errors == ("invalid_workspace",)
    assert linked.is_symlink()
    assert outside.read_text(encoding="utf-8") == "preserve"


def test_context_is_bounded_and_secret_free(checkout):
    app, root = checkout
    (root / "config.py").write_text("x" * 100)
    (root / ".env").write_text("TOKEN=do-not-leak")
    context = app.read_context(workspace=str(root), files=["config.py", ".env"], max_bytes=10)
    assert len(context["config.py"]) <= 10
    assert ".env" not in context
    assert "do-not-leak" not in repr(context)


@pytest.mark.require_symlinks
def test_snapshot_never_includes_file_symlink_outside_workspace(checkout, tmp_path):
    app, _ = checkout
    root = tmp_path / "workspace"
    root.mkdir()
    external = tmp_path / "outside.txt"
    external.write_text("private outside content")
    (root / "linked.txt").symlink_to(external)

    result = app.snapshot(workspace=str(root))

    assert "linked.txt" not in result.files
    assert "private outside content" not in repr(result.files)


@pytest.mark.require_symlinks
def test_context_read_rejects_symlink_swap_after_validation(tmp_path, monkeypatch):
    root = tmp_path / "workspace"
    root.mkdir()
    target = root / "notes.txt"
    target.write_text("inside canary")
    outside = tmp_path / "outside.txt"
    outside.write_text("outside canary")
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

    result = read_workspace_context(root, ["notes.txt"])

    assert swapped
    assert result == {}
    assert "outside canary" not in repr(result)


@pytest.mark.require_symlinks
def test_snapshot_rejects_symlink_swap_after_validation(tmp_path, monkeypatch):
    root = tmp_path / "workspace"
    root.mkdir()
    target = root / "notes.txt"
    target.write_text("inside canary")
    outside = tmp_path / "outside.txt"
    outside.write_text("outside canary")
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

    result = snapshot_workspace(root)

    assert swapped
    assert result.files == {}
    assert "outside canary" not in repr(result.files)


@pytest.mark.require_symlinks
def test_context_read_rejects_workspace_root_symlink_swap(tmp_path, monkeypatch):
    import prism_core.workspace as workspace_module

    root = tmp_path / "workspace"
    root.mkdir()
    (root / "notes.txt").write_text("inside canary")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "notes.txt").write_text("outside canary")
    moved = tmp_path / "moved-workspace"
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

    with pytest.raises(WorkspacePathError, match="invalid_workspace"):
        read_workspace_context(root, ["notes.txt"])

    assert swapped
    assert root.is_symlink()
    assert (outside / "notes.txt").read_text() == "outside canary"


@pytest.mark.require_symlinks
def test_snapshot_rejects_workspace_root_symlink_swap(tmp_path, monkeypatch):
    import prism_core.workspace as workspace_module

    root = tmp_path / "workspace"
    root.mkdir()
    (root / "notes.txt").write_text("inside canary")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "notes.txt").write_text("outside canary")
    moved = tmp_path / "moved-workspace"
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

    with pytest.raises(WorkspacePathError, match="invalid_workspace"):
        snapshot_workspace(root)

    assert swapped
    assert root.is_symlink()
    assert (outside / "notes.txt").read_text() == "outside canary"


def test_implement_waits_for_approval_without_workspace_write(checkout):
    app, root = checkout
    target = root / "package" / "pending-target.txt"

    result = app.implement(
        "package/pending-target.txt", "inside write", workspace=str(root),
        approved_plan={"approved": True},
    )

    assert not target.exists()
    assert result.status is ResultStatus.PENDING_APPROVAL
    assert result.pending_approvals == ("file_write:package/pending-target.txt",)
    assert result.verification_status != "verified"


def test_implement_approval_preview_uses_canonical_target(checkout):
    app, root = checkout
    requests = []
    app._approval = requests.append

    result = app.implement(
        "package/./pending-target.txt", "inside write", workspace=str(root),
        approved_plan={"approved": True},
    )

    assert result.status is ResultStatus.PENDING_APPROVAL
    assert result.pending_approvals == ("file_write:package/pending-target.txt",)
    assert len(requests) == 1
    assert requests[0].target == "package/pending-target.txt"
    assert not (root / "package" / "pending-target.txt").exists()


def test_delete_rejects_dotdot_path_before_approval(checkout):
    app, root = checkout
    target = root / "removable.txt"
    target.write_text("preserve", encoding="utf-8")
    requests = []
    app._approval = requests.append

    result = app.delete("nested/../removable.txt", workspace=str(root))

    assert result.status is ResultStatus.FAILED
    assert result.errors == ("invalid_workspace",)
    assert requests == []
    assert target.read_text(encoding="utf-8") == "preserve"


def test_unpaired_surrogate_is_invalid_content_before_approval(checkout):
    app, root = checkout
    requests = []

    def approve(request):
        requests.append(request)
        return True

    app._approval = approve

    result = app.implement(
        "invalid-utf8.txt", "unpaired surrogate: \ud800", workspace=str(root),
        approved_plan={"approved": True},
    )

    assert result.status is ResultStatus.FAILED
    assert result.errors == ("invalid_content",)
    assert requests == []
    assert not (root / "invalid-utf8.txt").exists()


def test_implement_rejects_dotdot_path_before_approval(checkout):
    app, root = checkout
    (root / "safe.txt").write_text("preserve", encoding="utf-8")
    requests = []
    app._approval = requests.append

    result = app.implement(
        "nested/../safe.txt", "overwrite", workspace=str(root),
        approved_plan={"approved": True},
    )

    assert result.status is ResultStatus.FAILED
    assert result.errors == ("invalid_workspace",)
    assert requests == []
    assert (root / "safe.txt").read_text(encoding="utf-8") == "preserve"


@pytest.mark.require_symlinks
def test_mutation_symlink_requests_fail_before_approval(checkout):
    app, root = checkout
    real = root / "real.txt"
    real.write_text("preserve", encoding="utf-8")
    linked = root / "linked.txt"
    linked.symlink_to(real)
    requests = []
    app._approval = requests.append

    written = app.implement(
        "linked.txt", "overwrite", workspace=str(root),
        approved_plan={"approved": True},
    )
    deleted = app.delete("linked.txt", workspace=str(root))

    assert written.status is ResultStatus.FAILED
    assert written.errors == ("invalid_workspace",)
    assert deleted.status is ResultStatus.FAILED
    assert deleted.errors == ("invalid_workspace",)
    assert requests == []
    assert linked.is_symlink()
    assert real.read_text(encoding="utf-8") == "preserve"


def test_delete_rejects_non_regular_workspace_entry(checkout):
    app, root = checkout
    target = root / "directory-target"
    target.mkdir()

    result = app.delete("directory-target", workspace=str(root), approved=True)

    assert result.status is ResultStatus.FAILED
    assert result.errors == ("invalid_workspace",)
    assert target.is_dir()


def test_snapshot_redacts_multiline_json_secret_values(checkout):
    app, root = checkout
    payload = '{\n  "auth": "Bearer standalone-auth-canary",\n  "access_token": "access-canary",\n  "client_secret": "client-canary",\n  "authorization": "Bearer auth-canary",\n  "visible": "keep-me"\n}\n'
    (root / "settings.json").write_text(payload)

    result = app.snapshot(workspace=str(root))

    rendered = result.files["settings.json"]
    assert all(secret not in rendered for secret in ("standalone-auth-canary", "access-canary", "client-canary", "auth-canary"))
    assert "[REDACTED]" in rendered
    assert "keep-me" in rendered


def test_snapshot_redacts_access_key_and_secret_assignment_strings(checkout):
    app, root = checkout
    (root / "settings.json").write_text(
        '{"ACCESS_KEY":"access-value-canary","message":"ACCESS_KEY=assignment-value-canary","visible":"keep-me"}',
        encoding="utf-8",
    )

    result = app.snapshot(workspace=str(root))

    rendered = result.files["settings.json"]
    assert "access-value-canary" not in rendered
    assert "assignment-value-canary" not in rendered
    assert "keep-me" in rendered


def test_snapshot_redacts_serialized_json_inside_json_string_values(checkout):
    app, root = checkout
    embedded = json.dumps({"accessKey": "serialized-access-canary", "visible": "nested-visible"})
    (root / "settings.json").write_text(
        json.dumps({"config": embedded, "visible": "outer-visible"}),
        encoding="utf-8",
    )

    result = app.snapshot(workspace=str(root))

    rendered = result.files["settings.json"]
    assert "serialized-access-canary" not in rendered
    assert "nested-visible" in rendered
    assert "outer-visible" in rendered


def test_snapshot_keeps_pretty_redaction_within_per_file_output_budget(tmp_path):
    payload = json.dumps(
        {"ACCESS_KEY": "budget-canary", "values": list(range(20))},
        separators=(",", ":"),
    )
    byte_limit = len(payload.encode("utf-8"))
    (tmp_path / "settings.json").write_text(payload, encoding="utf-8")

    result = snapshot_workspace(tmp_path, max_bytes=byte_limit, max_total_bytes=1024)

    rendered = result.files["settings.json"]
    assert "budget-canary" not in rendered
    assert len(rendered.encode("utf-8")) <= byte_limit


def test_snapshot_enforces_total_budget_on_redacted_output_bytes(tmp_path):
    payload = json.dumps(
        {"ACCESS_KEY": "aggregate-canary", "values": list(range(20))},
        separators=(",", ":"),
    )
    source_bytes = len(payload.encode("utf-8"))
    total_limit = source_bytes * 2 + 20
    (tmp_path / "a.json").write_text(payload, encoding="utf-8")
    (tmp_path / "b.json").write_text(payload, encoding="utf-8")

    with pytest.raises(ValueError, match="snapshot_total_bytes_exceeded"):
        snapshot_workspace(
            tmp_path,
            max_bytes=200,
            max_total_bytes=total_limit,
        )


def test_snapshot_stops_scanning_when_file_limit_is_reached(tmp_path, monkeypatch):
    import prism_core.workspace as workspace_module

    for name in ("a.txt", "b.txt", "c.txt"):
        (tmp_path / name).write_text(name, encoding="utf-8")
    root_stat = tmp_path.stat()
    original_scandir = workspace_module.os.scandir

    class TwoEntryScan:
        def __init__(self, iterator):
            self.iterator = iterator
            self.returned = 0

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            self.close()

        def __iter__(self):
            return self

        def __next__(self):
            if self.returned >= 2:
                raise AssertionError("snapshot scanned beyond its file limit")
            self.returned += 1
            return next(self.iterator)

        def close(self):
            close = getattr(self.iterator, "close", None)
            if close is not None:
                close()

    def bounded_scandir(path):
        try:
            scanned_stat = os.fstat(path) if isinstance(path, int) else os.stat(path)
        except (OSError, TypeError):
            return original_scandir(path)
        if (scanned_stat.st_dev, scanned_stat.st_ino) == (root_stat.st_dev, root_stat.st_ino):
            return TwoEntryScan(original_scandir(path))
        return original_scandir(path)

    monkeypatch.setattr(workspace_module.os, "scandir", bounded_scandir)

    with pytest.raises(ValueError, match="snapshot_file_limit_exceeded"):
        snapshot_workspace(tmp_path, max_files=1)


def test_snapshot_prunes_ignored_directories_before_scanning(tmp_path, monkeypatch):
    import prism_core.workspace as workspace_module

    ignored = tmp_path / ".git"
    ignored.mkdir()
    (ignored / "nested.txt").write_text("ignored canary", encoding="utf-8")
    (tmp_path / "visible.txt").write_text("visible", encoding="utf-8")
    ignored_stat = ignored.stat()
    original_scandir = workspace_module.os.scandir

    def reject_ignored_scan(path):
        try:
            current = os.fstat(path) if isinstance(path, int) else os.stat(path)
        except (OSError, TypeError):
            return original_scandir(path)
        if (current.st_dev, current.st_ino) == (ignored_stat.st_dev, ignored_stat.st_ino):
            raise AssertionError("snapshot scanned an ignored directory")
        return original_scandir(path)

    monkeypatch.setattr(workspace_module.os, "scandir", reject_ignored_scan)

    result = snapshot_workspace(tmp_path)

    assert result.files == {"visible.txt": "visible"}


def test_snapshot_rejects_too_many_files_before_returning_partial_state(tmp_path):
    for name in ("a.txt", "b.txt", "c.txt"):
        (tmp_path / name).write_text(name)

    with pytest.raises(ValueError, match="snapshot_file_limit_exceeded"):
        snapshot_workspace(tmp_path, max_files=2)


def test_snapshot_rejects_total_read_budget_exceeded(tmp_path):
    (tmp_path / "a.txt").write_text("1234")
    (tmp_path / "b.txt").write_text("5678")

    with pytest.raises(ValueError, match="snapshot_total_bytes_exceeded"):
        snapshot_workspace(tmp_path, max_total_bytes=6)


def test_snapshot_diff_reports_changed_files_without_git(checkout):
    app, root = checkout
    (root / "a.txt").write_text("before\n")
    baseline = app.snapshot(workspace=str(root))
    (root / "a.txt").write_text("after\n")
    (root / "new.txt").write_text("new\n")
    report = app.diff(workspace=str(root), baseline=baseline)
    assert report["changed_files"] == ("a.txt", "new.txt")
    assert "after" in report["diff"]
    assert ".env" not in report["diff"]


def test_unapproved_plan_is_rejected_before_approval_or_write(checkout):
    requests = []
    app, root = checkout
    app._approval = requests.append

    result = app.implement(
        "unapproved-plan.txt", "new", workspace=str(root), approved=True,
        approved_plan={"approved": False},
    )

    assert result.status is ResultStatus.FAILED
    assert result.errors == ("unapproved_plan",)
    assert requests == []
    assert not (root / "unapproved-plan.txt").exists()


def test_approved_delete_succeeds_but_command_execution_remains_denied(checkout):
    app, root = checkout
    target = root / "removable.txt"
    target.write_text("x", encoding="utf-8")
    app._approval = lambda _request: True
    deleted = app.delete("removable.txt", workspace=str(root))
    side_effect = root / "command-side-effect.txt"
    code = f"from pathlib import Path; Path({str(side_effect)!r}).write_text('x')"
    executed = app.test(f"python -c {shlex.quote(code)}", workspace=str(root), approved=True)

    assert deleted.status is ResultStatus.SUCCESS
    assert deleted.changed_files == ("removable.txt",)
    assert not target.exists()
    assert executed.status is ResultStatus.FAILED
    assert executed.errors == ("command_execution_denied",)
    assert not side_effect.exists()


def test_test_denial_does_not_depend_on_verification_flag(checkout):
    app, root = checkout
    for verified in (True, False):
        result = app.test("python -c 'print(1)'", workspace=str(root), approved=True, verified=verified)
        assert result.status is ResultStatus.FAILED
        assert result.errors == ("command_execution_denied",)


@pytest.mark.parametrize("operation", ("implement", "delete"))
def test_mutations_reject_workspace_root_replacement_during_approval(checkout, operation):
    app, root = checkout
    target_name = f"{operation}-root-target.txt"
    target = root / target_name
    target.write_text("original workspace target", encoding="utf-8")
    moved_root = root.with_name(f"{root.name}-moved")

    def replace_root(request):
        assert request.action == ("write" if operation == "implement" else "delete")
        root.rename(moved_root)
        root.mkdir()
        (root / target_name).write_text("replacement workspace canary", encoding="utf-8")
        return True

    app._approval = replace_root
    if operation == "implement":
        result = app.implement(
            target_name, "must not reach replacement workspace", workspace=str(root),
            approved_plan={"approved": True},
        )
    else:
        result = app.delete(target_name, workspace=str(root))

    assert result.status is ResultStatus.FAILED
    assert result.errors == ("workspace_changed",)
    assert (moved_root / target_name).read_text(encoding="utf-8") == "original workspace target"
    assert (root / target_name).read_text(encoding="utf-8") == "replacement workspace canary"


@pytest.mark.parametrize("operation", ("implement", "delete"))
def test_mutations_reject_target_replacement_during_approval(checkout, operation):
    app, root = checkout
    target_name = f"{operation}-target.txt"
    target = root / target_name
    target.write_text("original target", encoding="utf-8")
    displaced = root / f"{target_name}.approved-original"

    def replace_target(request):
        assert request.action == ("write" if operation == "implement" else "delete")
        target.rename(displaced)
        target.write_text("replacement target canary", encoding="utf-8")
        return True

    app._approval = replace_target
    if operation == "implement":
        result = app.implement(
            target_name, "must not overwrite replacement target", workspace=str(root),
            approved_plan={"approved": True},
        )
    else:
        result = app.delete(target_name, workspace=str(root))

    assert result.status is ResultStatus.FAILED
    assert result.errors == ("target_changed",)
    assert target.read_text(encoding="utf-8") == "replacement target canary"
    assert displaced.read_text(encoding="utf-8") == "original target"


@pytest.mark.parametrize("operation", ("implement", "delete"))
def test_mutations_reject_in_place_target_content_change_during_approval(checkout, operation):
    app, root = checkout
    target_name = f"{operation}-in-place-target.txt"
    target = root / target_name
    target.write_bytes(b"original target")
    original_identity = (target.stat().st_dev, target.stat().st_ino)
    changed_content = b"changed during approval"

    def change_contents_in_place(request):
        assert request.action == ("write" if operation == "implement" else "delete")
        target.write_bytes(changed_content)
        assert (target.stat().st_dev, target.stat().st_ino) == original_identity
        return True

    app._approval = change_contents_in_place
    if operation == "implement":
        result = app.implement(
            target_name, "must not overwrite changed content", workspace=str(root),
            approved_plan={"approved": True},
        )
    else:
        result = app.delete(target_name, workspace=str(root))

    assert result.status is ResultStatus.FAILED
    assert result.errors == ("target_changed",)
    assert (target.stat().st_dev, target.stat().st_ino) == original_identity
    assert target.read_bytes() == changed_content


def test_two_step_implement_rejects_file_appearing_after_pending(checkout):
    app, root = checkout
    target = root / "appeared-after-pending.txt"
    session_id = "coder-two-step-appeared"

    pending = app.implement(
        target.name, "proposed write", workspace=str(root), session_id=session_id,
        approved_plan={"approved": True},
    )
    target.write_text("external file", encoding="utf-8")

    resumed = app.implement(
        target.name, "proposed write", workspace=str(root), session_id=session_id,
        approved=True, approved_plan={"approved": True},
    )

    assert pending.status is ResultStatus.PENDING_APPROVAL
    assert resumed.status is ResultStatus.FAILED
    assert resumed.errors == ("target_changed",)
    assert target.read_text(encoding="utf-8") == "external file"


def test_two_step_implement_rejects_existing_target_content_change(checkout):
    app, root = checkout
    target = root / "changed-before-resume.txt"
    target.write_bytes(b"original bytes")
    session_id = "coder-two-step-write-change"

    pending = app.implement(
        target.name, "proposed replacement", workspace=str(root), session_id=session_id,
        approved_plan={"approved": True},
    )
    target.write_bytes(b"changed bytes")

    resumed = app.implement(
        target.name, "proposed replacement", workspace=str(root), session_id=session_id,
        approved=True, approved_plan={"approved": True},
    )

    assert pending.status is ResultStatus.PENDING_APPROVAL
    assert resumed.status is ResultStatus.FAILED
    assert resumed.errors == ("target_changed",)
    assert target.read_bytes() == b"changed bytes"


def test_two_step_delete_rejects_target_content_change(checkout):
    app, root = checkout
    target = root / "changed-before-delete-resume.txt"
    target.write_bytes(b"original bytes")
    session_id = "coder-two-step-delete-change"

    pending = app.delete(target.name, workspace=str(root), session_id=session_id)
    target.write_bytes(b"changed bytes")

    resumed = app.delete(
        target.name, workspace=str(root), session_id=session_id, approved=True,
    )

    assert pending.status is ResultStatus.PENDING_APPROVAL
    assert resumed.status is ResultStatus.FAILED
    assert resumed.errors == ("target_changed",)
    assert target.read_bytes() == b"changed bytes"


@pytest.mark.parametrize("operation", ("implement", "delete"))
def test_explicit_approval_without_pending_request_is_rejected(checkout, operation):
    app, root = checkout
    target = root / f"no-pending-{operation}.txt"
    if operation == "delete":
        target.write_text("preserve", encoding="utf-8")

    if operation == "implement":
        result = app.implement(
            target.name, "must not be written", workspace=str(root), approved=True,
            approved_plan={"approved": True}, session_id="coder-no-pending",
        )
    else:
        result = app.delete(
            target.name, workspace=str(root), approved=True, session_id="coder-no-pending",
        )

    assert result.status is ResultStatus.FAILED
    assert result.errors == ("approval_required",)
    if operation == "implement":
        assert not target.exists()
    else:
        assert target.read_text(encoding="utf-8") == "preserve"


@pytest.mark.parametrize("operation", ("implement", "delete"))
def test_exact_pending_request_resumes_once(checkout, operation):
    app, root = checkout
    target = root / f"exact-resume-{operation}.txt"
    session_id = f"coder-exact-resume-{operation}"
    if operation == "delete":
        target.write_bytes(b"approved source bytes")

    if operation == "implement":
        pending = app.implement(
            target.name, "approved proposed bytes", workspace=str(root), session_id=session_id,
            approved_plan={"approved": True},
        )
        resumed = app.implement(
            target.name, "approved proposed bytes", workspace=str(root), session_id=session_id,
            approved=True, approved_plan={"approved": True},
        )
    else:
        pending = app.delete(target.name, workspace=str(root), session_id=session_id)
        resumed = app.delete(target.name, workspace=str(root), session_id=session_id, approved=True)

    assert pending.status is ResultStatus.PENDING_APPROVAL
    assert resumed.status is ResultStatus.SUCCESS
    if operation == "implement":
        assert target.read_bytes() == b"approved proposed bytes"
        replay = app.implement(
            target.name, "approved proposed bytes", workspace=str(root), session_id=session_id,
            approved=True, approved_plan={"approved": True},
        )
        assert target.read_bytes() == b"approved proposed bytes"
    else:
        assert not target.exists()
        target.write_bytes(b"replacement after approved delete")
        replay = app.delete(target.name, workspace=str(root), session_id=session_id, approved=True)
    assert replay.status is ResultStatus.FAILED
    assert replay.errors == ("approval_required",)
    if operation == "delete":
        assert target.read_bytes() == b"replacement after approved delete"


@pytest.mark.parametrize("mismatch", ("session", "action", "target", "content", "workspace"))
def test_pending_approval_is_bound_to_exact_request(checkout, mismatch):
    app, root = checkout
    target = root / "bound-target.txt"
    target.write_bytes(b"original bytes")
    session_id = "coder-bound-request"
    pending = app.implement(
        target.name, "approved content", workspace=str(root), session_id=session_id,
        approved_plan={"approved": True},
    )
    other_root = root / "other-workspace"
    other_root.mkdir()
    other_target = other_root / target.name
    other_target.write_bytes(b"other root bytes")

    if mismatch == "session":
        result = app.implement(
            target.name, "approved content", workspace=str(root), session_id="different-session",
            approved=True, approved_plan={"approved": True},
        )
    elif mismatch == "action":
        result = app.delete(target.name, workspace=str(root), session_id=session_id, approved=True)
    elif mismatch == "target":
        result = app.implement(
            "different-target.txt", "approved content", workspace=str(root), session_id=session_id,
            approved=True, approved_plan={"approved": True},
        )
    elif mismatch == "content":
        result = app.implement(
            target.name, "different content", workspace=str(root), session_id=session_id,
            approved=True, approved_plan={"approved": True},
        )
    else:
        result = app.implement(
            target.name, "approved content", workspace=str(other_root), session_id=session_id,
            approved=True, approved_plan={"approved": True},
        )

    assert pending.status is ResultStatus.PENDING_APPROVAL
    assert result.status is ResultStatus.FAILED
    assert result.errors == ("approval_required",)
    assert target.read_bytes() == b"original bytes"
    assert other_target.read_bytes() == b"other root bytes"

    exact_resume = app.implement(
        target.name, "approved content", workspace=str(root), session_id=session_id,
        approved=True, approved_plan={"approved": True},
    )
    assert exact_resume.status is ResultStatus.SUCCESS
    assert target.read_bytes() == b"approved content"


@pytest.mark.parametrize("operation", ("implement", "delete"))
def test_immediate_approval_callback_true_still_executes(checkout, operation):
    app, root = checkout
    target = root / f"immediate-{operation}.txt"
    if operation == "delete":
        target.write_bytes(b"delete now")
    requests = []

    def approve(request):
        requests.append(request)
        return True

    app._approval = approve
    if operation == "implement":
        result = app.implement(
            target.name, "write now", workspace=str(root),
            approved_plan={"approved": True}, session_id="coder-immediate",
        )
    else:
        result = app.delete(target.name, workspace=str(root), session_id="coder-immediate")

    assert result.status is ResultStatus.SUCCESS
    assert len(requests) == 1
    assert requests[0].action == ("write" if operation == "implement" else "delete")
    assert target.read_bytes() == b"write now" if operation == "implement" else not target.exists()


def test_pending_approval_persists_only_safe_hash_metadata(checkout):
    app, root = checkout
    target = root / "metadata-target.txt"
    target.write_text("source-content-canary", encoding="utf-8")
    proposal = "proposed-content-canary"
    session_id = "coder-safe-metadata"

    result = app.implement(
        target.name, proposal, workspace=str(root), session_id=session_id,
        approved_plan={"approved": True},
    )

    row = app.session._db.get_session(session_id)
    assert result.status is ResultStatus.PENDING_APPROVAL
    assert row is not None
    stored = json.dumps(row["model_config"], sort_keys=True)
    assert proposal not in stored
    assert "source-content-canary" not in stored
    assert "pending_approval" in stored
    assert "sha256" in stored
