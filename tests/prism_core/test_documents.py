from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from prism_core.contracts import Capability, ModeId, ResultStatus
from prism_core.documents import DocumentFormat, DocumentValidationError, DocumentsService
from prism_modes import PRODUCTION_MODE_REGISTRY


ROOT = Path(__file__).resolve().parents[2]


def test_documents_definition_is_local_and_provider_neutral() -> None:
    definition = PRODUCTION_MODE_REGISTRY.get(ModeId.DOCUMENTS)
    assert definition.state_namespace == "mode/documents"
    assert Capability.FILE_READ in definition.allowed_capabilities
    assert Capability.FILE_WRITE in definition.allowed_capabilities
    assert Capability.DOCUMENT_READ in definition.allowed_capabilities
    assert Capability.DOCUMENT_WRITE in definition.allowed_capabilities
    assert definition.approval_policy.decisions[Capability.DOCUMENT_WRITE].value == "approval_required"
    assert Capability.NETWORK_WRITE not in definition.allowed_capabilities
    assert Capability.PUBLISH not in definition.allowed_capabilities
    assert "hermes" not in definition.system_prompt_fragment.lower()


def test_inspect_validates_supported_text_and_returns_metadata(tmp_path: Path) -> None:
    path = tmp_path / "note.md"
    path.write_text("# Hello\n", encoding="utf-8")
    response = DocumentsService().inspect(workspace=tmp_path, input_path="note.md")
    assert response.status is ResultStatus.SUCCESS
    assert response.artifact is not None
    assert response.artifact.format is DocumentFormat.MARKDOWN
    assert response.verification_status == "verified"
    receipt = json.loads(response.receipt)
    assert receipt["verification"] == "verified"
    assert "Hello" not in response.receipt


@pytest.mark.require_symlinks
def test_inspect_rejects_symlink_swap_after_path_validation(tmp_path: Path, monkeypatch) -> None:
    import prism_core.workspace as workspace_module

    source = tmp_path / "source.txt"
    source.write_text("inside canary", encoding="utf-8")
    outside = tmp_path / "outside.txt"
    outside.write_text("outside canary", encoding="utf-8")
    original_path_open = Path.open
    original_os_open = workspace_module.os.open
    swapped = False

    def swap_once(path):
        nonlocal swapped
        is_target = path == source or path == source.name
        if is_target and not swapped:
            source.unlink()
            source.symlink_to(outside)
            swapped = True

    def swap_before_path_open(path: Path, *args, **kwargs):
        swap_once(path)
        return original_path_open(path, *args, **kwargs)

    def swap_before_descriptor_open(path, *args, **kwargs):
        swap_once(path)
        return original_os_open(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", swap_before_path_open)
    monkeypatch.setattr(workspace_module.os, "open", swap_before_descriptor_open)
    monkeypatch.setattr(
        workspace_module.os,
        "supports_dir_fd",
        workspace_module.os.supports_dir_fd | {swap_before_descriptor_open},
    )

    with pytest.raises(DocumentValidationError, match="invalid_document_read"):
        DocumentsService().inspect(workspace=tmp_path, input_path="source.txt")

    assert swapped
    assert source.is_symlink()
    assert outside.read_text(encoding="utf-8") == "outside canary"


@pytest.mark.require_symlinks
def test_failed_write_cleanup_stays_on_open_parent_after_symlink_swap(
    tmp_path: Path, monkeypatch,
) -> None:
    import prism_core.workspace as workspace_module

    workspace = tmp_path / "workspace"
    nested = workspace / "nested"
    nested.mkdir(parents=True)
    moved = workspace / "moved-nested"
    outside = tmp_path / "outside"
    outside.mkdir()
    outside_canary = outside / "out.txt"
    outside_canary.write_text("outside canary", encoding="utf-8")
    original_unlink = workspace_module.os.unlink
    swapped = False
    cleanup_names: list[str] = []

    def fail_descriptor_write(*_args, **_kwargs):
        raise OSError("synthetic write failure")

    def fail_path_replace(_path: Path, *_args, **_kwargs):
        raise OSError("synthetic publish failure")

    def swap_before_cleanup(path, *args, **kwargs):
        nonlocal swapped
        name = Path(os.fsdecode(path)).name
        if name.startswith(".out.txt.prism-") and not swapped:
            nested.rename(moved)
            nested.symlink_to(outside, target_is_directory=True)
            (outside / name).write_text("outside cleanup canary", encoding="utf-8")
            cleanup_names.append(name)
            swapped = True
        return original_unlink(path, *args, **kwargs)

    monkeypatch.setattr(workspace_module.os, "write", fail_descriptor_write)
    monkeypatch.setattr(workspace_module.os, "unlink", swap_before_cleanup)
    monkeypatch.setattr(
        workspace_module.os,
        "supports_dir_fd",
        workspace_module.os.supports_dir_fd | {swap_before_cleanup},
    )
    monkeypatch.setattr(Path, "replace", fail_path_replace)

    with pytest.raises((OSError, DocumentValidationError)) as write_error:
        DocumentsService().create(
            workspace=workspace,
            output_path="nested/out.txt",
            content="new content",
            approved=True,
        )

    assert swapped, str(write_error.value)
    assert cleanup_names
    assert nested.is_symlink()
    assert outside_canary.read_text(encoding="utf-8") == "outside canary"
    assert (outside / cleanup_names[0]).read_text(encoding="utf-8") == "outside cleanup canary"
    assert not (moved / cleanup_names[0]).exists()
    assert not (moved / "out.txt").exists()


@pytest.mark.require_symlinks
def test_inspect_rejects_workspace_root_symlink_swap(tmp_path: Path, monkeypatch) -> None:
    import prism_core.workspace as workspace_module

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "source.txt").write_text("inside canary", encoding="utf-8")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "source.txt").write_text("outside canary", encoding="utf-8")
    moved = tmp_path / "moved-workspace"
    original_open_root = workspace_module._open_workspace_root
    swapped = False

    def swap_before_root_open(root_path):
        nonlocal swapped
        if Path(root_path) == workspace and not swapped:
            workspace.rename(moved)
            workspace.symlink_to(outside, target_is_directory=True)
            swapped = True
        return original_open_root(root_path)

    monkeypatch.setattr(workspace_module, "_open_workspace_root", swap_before_root_open)

    with pytest.raises(DocumentValidationError, match="invalid_workspace_path"):
        DocumentsService().inspect(workspace=workspace, input_path="source.txt")

    assert swapped
    assert workspace.is_symlink()
    assert (outside / "source.txt").read_text(encoding="utf-8") == "outside canary"


@pytest.mark.require_symlinks
def test_create_rejects_workspace_root_symlink_swap_before_write(
    tmp_path: Path, monkeypatch,
) -> None:
    import prism_core.workspace as workspace_module

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    moved = tmp_path / "moved-workspace"
    original_open_root = workspace_module._open_workspace_root
    root_opens = 0
    swapped = False

    def swap_before_write_root_open(root_path):
        nonlocal root_opens, swapped
        if Path(root_path) == workspace:
            root_opens += 1
            if root_opens == 3:
                workspace.rename(moved)
                workspace.symlink_to(outside, target_is_directory=True)
                swapped = True
        return original_open_root(root_path)

    monkeypatch.setattr(workspace_module, "_open_workspace_root", swap_before_write_root_open)

    with pytest.raises(DocumentValidationError, match="document_write_failed"):
        DocumentsService().create(
            workspace=workspace,
            output_path="out.txt",
            content="new content",
            approved=True,
        )

    assert root_opens == 3
    assert swapped
    assert workspace.is_symlink()
    assert not (outside / "out.txt").exists()
    assert not (moved / "out.txt").exists()


def test_create_requires_approval_then_writes_and_reads_back(tmp_path: Path) -> None:
    service = DocumentsService()
    pending = service.create(workspace=tmp_path, output_path="out.txt", content="hello")
    assert pending.status is ResultStatus.PENDING_APPROVAL
    assert not (tmp_path / "out.txt").exists()

    done = service.create(workspace=tmp_path, output_path="out.txt", content="hello", approved=True)
    assert done.status is ResultStatus.SUCCESS
    assert done.changed_files == ("out.txt",)
    assert (tmp_path / "out.txt").read_text(encoding="utf-8") == "hello"
    receipt = done.receipt
    assert receipt is not None
    assert "hello" not in receipt
    assert json.loads(receipt)["credentials_used"] is False


def test_create_is_anchored_to_parent_descriptor_after_symlink_swap(tmp_path: Path, monkeypatch) -> None:
    import prism_core.workspace as workspace_module

    workspace = tmp_path / "workspace"
    nested = workspace / "nested"
    nested.mkdir(parents=True)
    moved = workspace / "moved-nested"
    outside = tmp_path / "outside"
    outside.mkdir()
    original_open_parent = workspace_module._open_parent_fd
    parent_opens = 0

    def swap_after_parent_open(root_fd, parts, *, create_parents=False):
        nonlocal parent_opens
        opened_fd, name = original_open_parent(root_fd, parts, create_parents=create_parents)
        if parts[0] == "nested":
            parent_opens += 1
            if parent_opens == 3:
                nested.rename(moved)
                nested.symlink_to(outside, target_is_directory=True)
        return opened_fd, name

    monkeypatch.setattr(workspace_module, "_open_parent_fd", swap_after_parent_open)

    result = DocumentsService().create(
        workspace=workspace,
        output_path="nested/out.txt",
        content="new content",
        approved=True,
    )

    assert result.status is ResultStatus.SUCCESS
    assert nested.is_symlink()
    assert not (outside / "out.txt").exists()
    assert (moved / "out.txt").read_text(encoding="utf-8") == "new content"


def test_linux_no_overwrite_uses_renameat2_noreplace(monkeypatch) -> None:
    import prism_core.workspace as workspace_module

    calls = []

    class FakeFunction:
        argtypes = None
        restype = None

        def __call__(self, old_fd, old_name, new_fd, new_name, flags):
            calls.append((old_fd, old_name, new_fd, new_name, flags))
            return 0

    class FakeLibrary:
        def __init__(self) -> None:
            self.renameat2 = FakeFunction()

    monkeypatch.setattr(workspace_module.sys, "platform", "linux")
    monkeypatch.setattr(workspace_module.ctypes, "CDLL", lambda *_args, **_kwargs: FakeLibrary())

    workspace_module._rename_exclusive_at(7, "temporary", "target")

    assert calls == [(7, b"temporary", 7, b"target", 0x00000001)]


def test_create_preserves_racing_target_without_overwriting_it(tmp_path: Path, monkeypatch) -> None:
    import prism_core.workspace as workspace_module

    original_exclusive_rename = workspace_module._rename_exclusive_at
    original_os_write = os.write
    raced = False

    def create_competing_target_then_rename(dir_fd: int, source: str, target: str) -> None:
        nonlocal raced
        if not raced:
            competing_fd = os.open(
                target,
                os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                0o600,
                dir_fd=dir_fd,
            )
            try:
                original_os_write(competing_fd, b"racing canary")
            finally:
                os.close(competing_fd)
            raced = True
        original_exclusive_rename(dir_fd, source, target)

    monkeypatch.setattr(workspace_module, "_rename_exclusive_at", create_competing_target_then_rename)

    with pytest.raises(DocumentValidationError, match="overwrite_not_allowed"):
        DocumentsService().create(
            workspace=tmp_path,
            output_path="out.txt",
            content="new content",
            approved=True,
        )

    assert raced
    assert (tmp_path / "out.txt").read_bytes() == b"racing canary"


def test_create_uses_no_overwrite_primitive_without_hardlinks(tmp_path: Path, monkeypatch) -> None:
    def unsupported_link(*_args, **_kwargs):
        raise OSError("synthetic filesystem without hard-link support")

    monkeypatch.setattr(os, "link", unsupported_link)

    result = DocumentsService().create(
        workspace=tmp_path,
        output_path="out.txt",
        content="new content",
        approved=True,
    )

    assert result.status is ResultStatus.SUCCESS
    assert (tmp_path / "out.txt").read_text(encoding="utf-8") == "new content"


def test_existing_document_requires_explicit_overwrite_policy(tmp_path: Path) -> None:
    service = DocumentsService()
    target = tmp_path / "out.txt"
    target.write_text("old", encoding="utf-8")

    with pytest.raises(DocumentValidationError, match="overwrite_not_allowed"):
        service.create(workspace=tmp_path, output_path="out.txt", content="new", approved=True)
    assert target.read_text(encoding="utf-8") == "old"

    overwritten = service.create(
        workspace=tmp_path,
        output_path="out.txt",
        content="new",
        approved=True,
        allow_overwrite=True,
    )
    assert overwritten.status is ResultStatus.SUCCESS
    assert target.read_text(encoding="utf-8") == "new"


def test_conversion_requires_explicit_overwrite_policy(tmp_path: Path) -> None:
    service = DocumentsService()
    (tmp_path / "source.txt").write_text("new", encoding="utf-8")
    target = tmp_path / "target.txt"
    target.write_text("old", encoding="utf-8")

    with pytest.raises(DocumentValidationError, match="overwrite_not_allowed"):
        service.convert(
            workspace=tmp_path,
            input_path="source.txt",
            output_path="target.txt",
            approved=True,
        )
    assert target.read_text(encoding="utf-8") == "old"

    overwritten = service.convert(
        workspace=tmp_path,
        input_path="source.txt",
        output_path="target.txt",
        approved=True,
        allow_overwrite=True,
    )
    assert overwritten.status is ResultStatus.SUCCESS
    assert target.read_text(encoding="utf-8") == "new"


def test_overwrite_and_cancel_are_not_implicit(tmp_path: Path) -> None:
    service = DocumentsService()
    service.create(workspace=tmp_path, output_path="out.txt", content="old", approved=True)
    pending = service.create(workspace=tmp_path, output_path="out.txt", content="new")
    assert pending.status is ResultStatus.PENDING_APPROVAL
    assert (tmp_path / "out.txt").read_text() == "old"
    cancelled = service.create(workspace=tmp_path, output_path="out.txt", content="new", approved=False)
    assert cancelled.status is ResultStatus.FAILED
    assert cancelled.errors == ("cancelled",)
    assert (tmp_path / "out.txt").read_text() == "old"


def test_path_escape_sensitive_paths_and_unsupported_formats_are_rejected(tmp_path: Path) -> None:
    service = DocumentsService()
    with pytest.raises(DocumentValidationError, match="invalid_workspace_path"):
        service.create(workspace=tmp_path, output_path="../outside.txt", content="bad", approved=True)
    with pytest.raises(DocumentValidationError, match="sensitive_path_denied"):
        service.create(workspace=tmp_path, output_path="secrets.json", content="{}", approved=True)
    with pytest.raises(DocumentValidationError, match="unsupported_format"):
        service.create(workspace=tmp_path, output_path="file.pdf", content="not pdf", approved=True)


def test_json_validation_and_conversion_are_content_checked(tmp_path: Path) -> None:
    service = DocumentsService()
    with pytest.raises(DocumentValidationError, match="invalid_json"):
        service.create(workspace=tmp_path, output_path="data.json", content="{bad}", approved=True)
    (tmp_path / "source.txt").write_text("hello", encoding="utf-8")
    pending = service.convert(workspace=tmp_path, input_path="source.txt", output_path="data.json")
    assert pending.status is ResultStatus.PENDING_APPROVAL
    done = service.convert(workspace=tmp_path, input_path="source.txt", output_path="data.json", approved=True)
    assert done.status is ResultStatus.SUCCESS
    assert json.loads((tmp_path / "data.json").read_text()) == {"text": "hello"}


def _invoke(home: Path, *args: str, cwd: Path) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["PRISM_HOME"] = str(home)
    env["PYTHONPATH"] = str(ROOT)
    return subprocess.run(
        [sys.executable, "-m", "prism_cli.main", "documents", *args],
        cwd=cwd,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )


def test_cli_json_and_external_cwd_are_safe(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    home = tmp_path / "home"
    pending = _invoke(home, "create", "--workspace", str(workspace), "--output-path", "note.md", "--content", "# hi", cwd=tmp_path)
    assert pending.returncode == 3, pending.stderr
    assert json.loads(pending.stdout)["status"] == "pending_approval"
    done = _invoke(home, "create", "--workspace", str(workspace), "--output-path", "note.md", "--content", "# hi", "--approve", cwd=tmp_path)
    assert done.returncode == 0, done.stderr
    payload = json.loads(done.stdout)
    assert payload["status"] == "success"
    assert payload["verification"] == "verified"
    assert payload["credentials_used"] is False
    inspected = _invoke(home, "inspect", "--workspace", str(workspace), "--input", "note.md", cwd=tmp_path)
    assert inspected.returncode == 0
    assert json.loads(inspected.stdout)["artifact"]["format"] == "markdown"


def test_conversion_preview_exposes_exact_validated_output(tmp_path: Path) -> None:
    (tmp_path / "source.txt").write_text("source text", encoding="utf-8")

    preview = DocumentsService().preview_convert(
        workspace=tmp_path,
        input_path="source.txt",
        output_path="target.json",
    )

    assert preview.source.sha256
    assert preview.output_path == "target.json"
    assert preview.document_format is DocumentFormat.JSON
    assert json.loads(preview.content) == {"text": "source text"}


def test_conversion_refuses_to_write_if_source_changed_after_preview(tmp_path: Path) -> None:
    source = tmp_path / "source.txt"
    source.write_text("original", encoding="utf-8")
    service = DocumentsService()
    preview = service.preview_convert(
        workspace=tmp_path,
        input_path="source.txt",
        output_path="target.json",
    )
    source.write_text("changed while approval was pending", encoding="utf-8")

    with pytest.raises(DocumentValidationError, match="input_changed_since_preview"):
        service.convert(
            workspace=tmp_path,
            input_path="source.txt",
            output_path="target.json",
            approved=True,
            expected_input_sha256=preview.source.sha256,
        )

    assert not (tmp_path / "target.json").exists()
