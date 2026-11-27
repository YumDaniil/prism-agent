"""Provider-neutral, bounded Automation contracts and local policy runner."""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
import errno
import hashlib
import json
import os
from pathlib import Path
import shlex
import signal
import stat
import subprocess
import threading
import time
from typing import Any, Mapping, Protocol

from .contracts import Capability, ModeId, ResultStatus
from .tools import CapabilityState, resolve_capability

_SIGKILL = getattr(signal, "SIGKILL", signal.SIGTERM)


def _production_mode_registry() -> Any:
    from prism_modes import PRODUCTION_MODE_REGISTRY
    return PRODUCTION_MODE_REGISTRY


class ActionKind(StrEnum):
    FILE_READ = "file_read"
    FILE_WRITE = "file_write"
    FILE_DELETE = "file_delete"
    COMMAND = "command"


class RiskLevel(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class ApprovalStatus(StrEnum):
    NOT_REQUIRED = "not_required"
    PENDING = "pending"
    APPROVED = "approved"
    DENIED = "denied"
    CANCELLED = "cancelled"


class VerificationStatus(StrEnum):
    NOT_RUN = "not_run"
    VERIFIED = "verified"
    FAILED = "failed"
    NOT_VERIFIED = "not_verified"


class RecoveryStatus(StrEnum):
    NOT_NEEDED = "not_needed"
    AVAILABLE = "available"
    CANCELLED = "cancelled"
    FAILED = "failed"
    ROLLED_BACK = "rolled_back"


class AutomationStatus(StrEnum):
    PREVIEW = "preview"
    PENDING_APPROVAL = "pending_approval"
    DENIED = "denied"
    CANCELLED = "cancelled"
    SUCCESS = "success"
    FAILED = "failed"
    NOT_VERIFIED = "not_verified"
    PARTIAL = "partial"


class AutomationValidationError(ValueError):
    pass


class AutomationAdapter(Protocol):
    """Typed seam for future bounded adapters; no external executor is provided."""

    def execute(self, action: "AutomationAction", workspace: Path) -> Mapping[str, Any]: ...


@dataclass(frozen=True)
class AutomationAction:
    id: str
    kind: ActionKind
    target: str
    capability: Capability
    content: str = ""
    command: tuple[str, ...] = ()
    risk: RiskLevel | None = None
    timeout_seconds: float = 30.0
    preconditions: tuple[str, ...] = ()
    preview: Mapping[str, Any] = field(default_factory=dict)
    verification_expectation: str = ""

    def __post_init__(self) -> None:
        if not self.id or any(ch not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_" for ch in self.id):
            raise AutomationValidationError("action id must be stable and contain only letters, digits, '-' or '_'")
        try:
            kind = ActionKind(self.kind)
            capability = Capability(self.capability)
        except (TypeError, ValueError) as exc:
            raise AutomationValidationError("unknown action kind or capability") from exc
        object.__setattr__(self, "kind", kind)
        object.__setattr__(self, "capability", capability)
        if not self.target.strip():
            raise AutomationValidationError("action target is required")
        expected = {
            ActionKind.FILE_READ: Capability.FILE_READ,
            ActionKind.FILE_WRITE: Capability.FILE_WRITE,
            ActionKind.FILE_DELETE: Capability.FILE_DELETE,
            ActionKind.COMMAND: Capability.TERMINAL_EXECUTE,
        }[kind]
        if capability is not expected:
            raise AutomationValidationError("action capability does not match action kind")
        if kind is ActionKind.COMMAND:
            try:
                words = tuple(self.command) or tuple(shlex.split(self.target))
            except ValueError as exc:
                raise AutomationValidationError("command must be valid argv") from exc
            if not words or len(words) > 32:
                raise AutomationValidationError("command must contain 1 to 32 argv items")
            object.__setattr__(self, "command", words)
        elif Path(self.target).is_absolute() or not self.target.strip() or "\\x00" in self.target:
            raise AutomationValidationError("file target must be a relative workspace path")
        if kind is ActionKind.FILE_WRITE and not isinstance(self.content, str):
            raise AutomationValidationError("file content must be text")
        if self.timeout_seconds <= 0 or self.timeout_seconds > 60:
            raise AutomationValidationError("timeout_seconds must be between 0 and 60")
        if self.risk is None:
            object.__setattr__(self, "risk", RiskLevel.HIGH if kind in {ActionKind.FILE_DELETE, ActionKind.COMMAND} else RiskLevel.MEDIUM if kind is ActionKind.FILE_WRITE else RiskLevel.LOW)
        else:
            object.__setattr__(self, "risk", RiskLevel(self.risk))
        if not self.preconditions:
            object.__setattr__(self, "preconditions", ("workspace_root_exists",))
        if not self.verification_expectation:
            expectation = {
                ActionKind.FILE_READ: "read_completed",
                ActionKind.FILE_WRITE: "readback_equals_content",
                ActionKind.FILE_DELETE: "target_absent",
                ActionKind.COMMAND: "exit_code_zero",
            }[kind]
            object.__setattr__(self, "verification_expectation", expectation)
        if not self.preview:
            preview: dict[str, Any] = {"operation": kind.value.removeprefix("file_"), "target": self.target}
            if kind is ActionKind.FILE_WRITE:
                preview["bytes"] = len(self.content.encode("utf-8"))
            if kind is ActionKind.COMMAND:
                preview["argv"] = list(self.command)
                preview["timeout_seconds"] = self.timeout_seconds
            object.__setattr__(self, "preview", preview)

    def canonical(self) -> dict[str, Any]:
        return {"id": self.id, "kind": self.kind.value, "target": self.target, "capability": self.capability.value,
                "content": self.content if self.kind is ActionKind.FILE_WRITE else "", "command": list(self.command), "risk": RiskLevel(self.risk).value,
                "timeout_seconds": self.timeout_seconds, "preconditions": list(self.preconditions),
                "preview": dict(self.preview), "verification_expectation": self.verification_expectation}

    @property
    def action_hash(self) -> str:
        return hashlib.sha256(_canonical(self.canonical()).encode()).hexdigest()


@dataclass(frozen=True)
class ApprovalBinding:
    plan_hash: str
    action_id: str
    action_hash: str

    def matches(self, plan: "AutomationPlan", action: AutomationAction) -> bool:
        return self.plan_hash == plan.plan_hash and self.action_id == action.id and self.action_hash == action.action_hash


@dataclass(frozen=True)
class AutomationPlan:
    owner: str
    workspace: str
    actions: tuple[AutomationAction, ...]
    snapshot: str
    plan_hash: str
    read_scope: bool = False

    @classmethod
    def create(cls, *, owner: str, workspace: str | Path, actions: tuple[Mapping[str, Any], ...] | list[Mapping[str, Any]], read_scope: bool = False) -> "AutomationPlan":
        if not owner.strip():
            raise AutomationValidationError("plan owner is required")
        root = Path(workspace).expanduser().resolve()
        normalized_actions = []
        for item in actions:
            action = item if isinstance(item, AutomationAction) else AutomationAction(**item)
            if action.kind is not ActionKind.COMMAND:
                canonical_target = str(_safe_path(root, action.target, allow_missing=True).relative_to(root))
                if canonical_target != action.target:
                    action = AutomationAction(**{**action.canonical(), "target": canonical_target})
            normalized_actions.append(action)
        normalized = tuple(normalized_actions)
        ids = [action.id for action in normalized]
        if len(ids) != len(set(ids)):
            raise AutomationValidationError("duplicate action id")
        for action in normalized:
            if action.kind is not ActionKind.COMMAND:
                _safe_path(root, action.target, allow_missing=True)
        snapshot = _canonical({"owner": owner, "workspace": str(root), "read_scope": read_scope, "actions": [action.canonical() for action in normalized]})
        return cls(owner, str(root), normalized, snapshot, hashlib.sha256(snapshot.encode()).hexdigest(), read_scope)

    def approval_binding(self, action_id: str) -> ApprovalBinding:
        action = next((item for item in self.actions if item.id == action_id), None)
        if action is None:
            raise AutomationValidationError("unknown action id")
        return ApprovalBinding(self.plan_hash, action.id, action.action_hash)


@dataclass(frozen=True)
class AutomationReceipt:
    plan_hash: str
    action_ids: tuple[str, ...]
    status: AutomationStatus
    approval: ApprovalStatus
    verification: VerificationStatus
    recovery: RecoveryStatus
    evidence: tuple[str, ...] = ()

    def canonical(self) -> str:
        return _canonical({"plan_hash": self.plan_hash, "action_ids": list(self.action_ids), "status": self.status.value,
                           "approval": self.approval.value, "verification": self.verification.value,
                           "recovery": self.recovery.value, "evidence": list(self.evidence)})


@dataclass(frozen=True)
class AutomationResult:
    status: ResultStatus
    automation_status: AutomationStatus
    plan_hash: str
    approval: ApprovalStatus
    verification: VerificationStatus
    recovery: RecoveryStatus
    executed_action_ids: tuple[str, ...] = ()
    pending_action_ids: tuple[str, ...] = ()
    evidence: tuple[str, ...] = ()
    receipt: AutomationReceipt | None = None
    preview: tuple[Mapping[str, Any], ...] = ()
    completed_action_ids: tuple[str, ...] = ()
    skipped_action_ids: tuple[str, ...] = ()
    failed_action_ids: tuple[str, ...] = ()
    rollback_action_ids: tuple[str, ...] = ()
    rollback_failed_action_ids: tuple[str, ...] = ()
    remaining_action_ids: tuple[str, ...] = ()


class AutomationRunner:
    """Bounded local executor for native file actions and command groups.

    Native race-resistant file access and process-tree cleanup currently require
    POSIX directory descriptors, O_NOFOLLOW, and process groups. POSIX cleanup
    covers descendants that remain in the launched group; a command that
    deliberately escapes with setsid requires OS-level containment. Windows
    would need reparse-point-safe handle traversal plus a Job Object assigned
    before the child can spawn descendants; subprocess.Popen does not expose
    that as a portable atomic operation. Windows native actions therefore fail
    closed and remain outside Prism's macOS release scope until implemented and
    tested on Windows itself.
    """

    def __init__(self, *, mode_id: ModeId = ModeId.AUTOMATION, adapter: AutomationAdapter | None = None) -> None:
        self._mode_id = mode_id
        self._adapter = adapter

    def preview(self, plan: AutomationPlan) -> AutomationResult:
        pending = tuple(action.id for action in plan.actions if action.kind is not ActionKind.FILE_READ)
        return AutomationResult(ResultStatus.PENDING_APPROVAL if pending else ResultStatus.PARTIAL, AutomationStatus.PREVIEW,
                                plan.plan_hash, ApprovalStatus.PENDING if pending else ApprovalStatus.NOT_REQUIRED,
                                VerificationStatus.NOT_RUN, RecoveryStatus.NOT_NEEDED, pending_action_ids=pending,
                                preview=tuple(action.preview for action in plan.actions))

    dry_run = preview

    def execute(self, plan: AutomationPlan, *, approvals: Mapping[str, ApprovalBinding] | None = None,
                cancel: bool = False, cancellation: threading.Event | None = None,
                retry_attempts: int = 0, rollback: bool = False,
                cancel_after_action: str | None = None) -> AutomationResult:
        approvals = approvals or {}
        cancellation = cancellation or threading.Event()
        if cancel:
            cancellation.set()
        root = Path(plan.workspace)
        definition = _production_mode_registry().get(self._mode_id)
        executed: list[str] = []
        skipped: list[str] = []
        evidence: list[str] = []
        completed: dict[str, Mapping[str, Any]] = {}
        retry_attempts = max(0, int(retry_attempts))

        def remaining_ids() -> tuple[str, ...]:
            return tuple(item.id for item in plan.actions if item.id not in executed)

        def cancelled_result() -> AutomationResult:
            skipped.extend(item.id for item in plan.actions if item.id not in executed and item.id not in skipped)
            rolled, rollback_failed, rollback_evidence = self._rollback(completed, root) if rollback and completed else ((), (), ())
            recovery = RecoveryStatus.FAILED if rollback_failed else RecoveryStatus.ROLLED_BACK if rollback and completed else RecoveryStatus.CANCELLED
            all_evidence = tuple(evidence) + tuple(rollback_evidence)
            receipt = AutomationReceipt(plan.plan_hash, tuple(executed), AutomationStatus.CANCELLED,
                                        ApprovalStatus.CANCELLED, VerificationStatus.NOT_RUN, recovery, all_evidence)
            return AutomationResult(ResultStatus.PARTIAL, AutomationStatus.CANCELLED, plan.plan_hash,
                                    ApprovalStatus.CANCELLED, VerificationStatus.NOT_RUN, recovery,
                                    tuple(executed), tuple(skipped), all_evidence, receipt, (), tuple(executed),
                                    tuple(skipped), (), tuple(rolled), tuple(rollback_failed), remaining_ids())

        for action in plan.actions:
            if cancellation.is_set():
                return cancelled_result()
            resolution = resolve_capability(definition, action.capability)
            mode_denied = resolution.audit.get("mode_allowed") == "false"
            read_scope_missing = action.kind is ActionKind.FILE_READ and not plan.read_scope
            if mode_denied or read_scope_missing or (resolution.state in {CapabilityState.DENY, CapabilityState.APPROVAL} and not self._approved(plan, action, approvals)):
                status = AutomationStatus.DENIED if mode_denied or resolution.state is CapabilityState.DENY else AutomationStatus.PENDING_APPROVAL
                skipped.extend(item.id for item in plan.actions if item.id not in executed and item.id not in skipped)
                return AutomationResult(ResultStatus.FAILED if status is AutomationStatus.DENIED else ResultStatus.PENDING_APPROVAL,
                                        status, plan.plan_hash, ApprovalStatus.DENIED if status is AutomationStatus.DENIED else ApprovalStatus.PENDING,
                                        VerificationStatus.NOT_RUN, RecoveryStatus.NOT_NEEDED, tuple(executed), tuple(skipped), tuple(evidence),
                                        None, (), tuple(executed), tuple(skipped), (), (), (), remaining_ids())
            attempts = 0
            while True:
                if cancellation.is_set():
                    return cancelled_result()
                try:
                    result = self._run_action(action, root, cancellation=cancellation)
                except subprocess.TimeoutExpired:
                    result = {"verified": False, "failed": True, "evidence": "timeout"}
                except (OSError, ValueError, subprocess.SubprocessError) as exc:
                    result = {"verified": False, "failed": True, "evidence": type(exc).__name__}
                if cancellation.is_set():
                    return cancelled_result()
                if result.get("verified") or not result.get("retry_safe") or attempts >= retry_attempts:
                    break
                attempts += 1
                time.sleep(min(0.05 * attempts, 0.2))
            evidence.append(str(result.get("evidence", "")))
            if result.get("failed"):
                rolled, rollback_failed, rollback_evidence = self._rollback(completed, root) if rollback and completed else ((), (), ())
                recovery = RecoveryStatus.FAILED if rollback_failed else RecoveryStatus.ROLLED_BACK if rollback and completed else RecoveryStatus.AVAILABLE
                return AutomationResult(ResultStatus.FAILED, AutomationStatus.FAILED, plan.plan_hash, ApprovalStatus.APPROVED,
                                        VerificationStatus.FAILED, recovery, tuple(executed), tuple(skipped), tuple(evidence) + tuple(rollback_evidence), None, (), tuple(executed), tuple(skipped), (action.id,), tuple(rolled), tuple(rollback_failed), remaining_ids())
            if not result.get("verified"):
                rolled, rollback_failed, rollback_evidence = self._rollback(completed, root) if rollback and completed else ((), (), ())
                recovery = RecoveryStatus.FAILED if rollback_failed else RecoveryStatus.ROLLED_BACK if rollback and completed else RecoveryStatus.AVAILABLE
                return AutomationResult(ResultStatus.NOT_VERIFIED, AutomationStatus.NOT_VERIFIED, plan.plan_hash, ApprovalStatus.APPROVED,
                                        VerificationStatus.NOT_VERIFIED, recovery, tuple(executed), tuple(skipped), tuple(evidence) + tuple(rollback_evidence), None, (), tuple(executed), tuple(skipped), (action.id,), tuple(rolled), tuple(rollback_failed), remaining_ids())
            executed.append(action.id)
            completed[action.id] = result
            if cancel_after_action == action.id:
                cancellation.set()
        receipt = AutomationReceipt(plan.plan_hash, tuple(executed), AutomationStatus.SUCCESS, ApprovalStatus.APPROVED,
                                    VerificationStatus.VERIFIED, RecoveryStatus.NOT_NEEDED, tuple(evidence))
        return AutomationResult(ResultStatus.SUCCESS, AutomationStatus.SUCCESS, plan.plan_hash, ApprovalStatus.APPROVED,
                                VerificationStatus.VERIFIED, RecoveryStatus.NOT_NEEDED, tuple(executed), (), tuple(evidence), receipt,
                                (), tuple(executed), (), (), (), (), ())

    @staticmethod
    def _approved(plan: AutomationPlan, action: AutomationAction, approvals: Mapping[str, ApprovalBinding]) -> bool:
        binding = approvals.get(action.id)
        return isinstance(binding, ApprovalBinding) and binding.matches(plan, action)

    @staticmethod
    def _signal_process_tree(process: subprocess.Popen, signum: int) -> None:
        try:
            if os.name == "posix":
                os.killpg(process.pid, signum)
            elif signum == _SIGKILL:
                process.kill()
            else:
                process.terminate()
        except ProcessLookupError:
            pass

    @staticmethod
    def _process_group_exists(process_group_id: int) -> bool:
        try:
            os.killpg(process_group_id, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        return True

    @classmethod
    def _wait_for_process_group_exit(cls, process_group_id: int, timeout: float) -> bool:
        deadline = time.monotonic() + timeout
        while cls._process_group_exists(process_group_id):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            time.sleep(min(0.01, remaining))
        return True

    def _terminate_process_tree(self, process: subprocess.Popen) -> tuple[str, str]:
        self._signal_process_tree(process, signal.SIGTERM)
        timed_out = False
        try:
            stdout, stderr = process.communicate(timeout=0.2)
        except subprocess.TimeoutExpired:
            timed_out = True
            stdout = stderr = ""
        if os.name == "posix" and not self._wait_for_process_group_exit(process.pid, 0.2):
            self._signal_process_tree(process, _SIGKILL)
            self._wait_for_process_group_exit(process.pid, 0.2)
        elif timed_out:
            self._signal_process_tree(process, _SIGKILL)
        if timed_out:
            return process.communicate(timeout=1)
        return stdout, stderr

    def _run_action(self, action: AutomationAction, root: Path, cancellation: threading.Event | None = None) -> Mapping[str, Any]:
        if self._adapter is not None:
            return self._adapter.execute(action, root)
        if action.kind is ActionKind.COMMAND:
            if os.name != "posix":
                raise AutomationValidationError(
                    "native Automation commands require POSIX process-group containment; Windows is not supported"
                )
            process_options = {"start_new_session": True}
            process = subprocess.Popen(
                list(action.command), cwd=root, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, **process_options,
            )
            started = time.monotonic()
            while True:
                if cancellation is not None and cancellation.is_set():
                    stdout, stderr = self._terminate_process_tree(process)
                    return {"verified": False, "failed": True, "cancelled": True, "evidence": f"cancelled:stdout={stdout!r}:stderr={stderr!r}"}
                remaining = action.timeout_seconds - (time.monotonic() - started)
                if remaining <= 0:
                    try:
                        stdout, stderr = self._terminate_process_tree(process)
                    except subprocess.TimeoutExpired as exc:
                        raise subprocess.TimeoutExpired(
                            action.command, action.timeout_seconds, output=exc.output, stderr=exc.stderr,
                        ) from exc
                    raise subprocess.TimeoutExpired(action.command, action.timeout_seconds, output=stdout, stderr=stderr)
                try:
                    stdout, stderr = process.communicate(timeout=min(0.05, remaining))
                except subprocess.TimeoutExpired:
                    continue
                break
            # Terminate the remaining process group before reporting even a
            # successful parent result, including children with DEVNULL streams.
            self._terminate_process_tree(process)
            return {"verified": process.returncode == 0, "failed": process.returncode != 0, "evidence": f"command_exit:{process.returncode}:stdout={stdout!r}:stderr={stderr!r}"}
        if action.kind is ActionKind.FILE_READ:
            _safe_path(root, action.target, allow_missing=False)
            parent_fd, name = _open_workspace_parent(root, action.target, create=False)
            try:
                descriptor = _open_target_fd(parent_fd, name, os.O_RDONLY)
                try:
                    _require_regular_file(descriptor)
                    _read_fd_bytes(descriptor).decode("utf-8")
                finally:
                    os.close(descriptor)
            finally:
                os.close(parent_fd)
            return {"verified": True, "evidence": f"read:{action.target}"}
        if action.kind is ActionKind.FILE_WRITE:
            _safe_path(root, action.target, allow_missing=True)
            parent_fd, name = _open_workspace_parent(root, action.target, create=True)
            try:
                try:
                    descriptor = _open_target_fd(
                        parent_fd, name, os.O_RDWR | os.O_CREAT | os.O_EXCL,
                    )
                    previous = None
                except FileExistsError:
                    descriptor = _open_target_fd(parent_fd, name, os.O_RDWR)
                    _require_regular_file(descriptor)
                    previous = _read_fd_bytes(descriptor)
                try:
                    _require_regular_file(descriptor)
                    verified = _write_fd_bytes(descriptor, action.content.encode("utf-8"))
                finally:
                    os.close(descriptor)
            finally:
                os.close(parent_fd)
            return {"verified": verified, "evidence": f"write:{action.target}:readback={verified}", "path": action.target, "previous": previous}
        if action.kind is ActionKind.FILE_DELETE:
            _safe_path(root, action.target, allow_missing=False)
            parent_fd, name = _open_workspace_parent(root, action.target, create=False)
            try:
                descriptor = _open_target_fd(parent_fd, name, os.O_RDONLY)
                try:
                    _require_regular_file(descriptor)
                    previous = _read_fd_bytes(descriptor)
                finally:
                    os.close(descriptor)
                os.unlink(name, dir_fd=parent_fd)
                verified = not _path_entry_exists(parent_fd, name)
            finally:
                os.close(parent_fd)
            return {"verified": verified, "evidence": f"delete:{action.target}", "path": action.target, "previous": previous}
        raise AutomationValidationError("unsupported action kind")

    def _rollback(self, completed: Mapping[str, Mapping[str, Any]], root: Path) -> tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...]]:
        rolled: list[str] = []
        failed: list[str] = []
        evidence: list[str] = []
        for action_id, result in reversed(tuple(completed.items())):
            try:
                path_text = str(result.get("path") or "")
                if not path_text:
                    continue
                _safe_path(root, path_text, allow_missing=True)
                previous = result.get("previous")
                if previous is not None and not isinstance(previous, bytes):
                    raise TypeError("rollback snapshot must be bytes")
                try:
                    parent_fd, name = _open_workspace_parent(root, path_text, create=previous is not None)
                except FileNotFoundError:
                    if previous is not None:
                        raise
                    parent_fd = None
                    name = ""
                if parent_fd is not None:
                    try:
                        if previous is None:
                            if _path_entry_exists(parent_fd, name):
                                entry = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
                                if stat.S_ISLNK(entry.st_mode):
                                    raise AutomationValidationError("rollback target became a symlink")
                                descriptor = _open_target_fd(parent_fd, name, os.O_RDONLY)
                                try:
                                    _require_regular_file(descriptor)
                                finally:
                                    os.close(descriptor)
                                os.unlink(name, dir_fd=parent_fd)
                            if _path_entry_exists(parent_fd, name):
                                raise OSError("rollback readback mismatch")
                        else:
                            try:
                                descriptor = _open_target_fd(
                                    parent_fd, name, os.O_RDWR | os.O_CREAT | os.O_EXCL,
                                )
                            except FileExistsError:
                                descriptor = _open_target_fd(parent_fd, name, os.O_RDWR)
                            try:
                                _require_regular_file(descriptor)
                                verified = _write_fd_bytes(descriptor, previous)
                                opened_stat = os.fstat(descriptor)
                                try:
                                    entry_stat = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
                                except FileNotFoundError:
                                    verified = False
                                else:
                                    verified = verified and stat.S_ISREG(entry_stat.st_mode) and (
                                        entry_stat.st_dev, entry_stat.st_ino
                                    ) == (opened_stat.st_dev, opened_stat.st_ino)
                            finally:
                                os.close(descriptor)
                            if not verified:
                                raise OSError("rollback readback mismatch")
                    finally:
                        os.close(parent_fd)
                rolled.append(action_id)
                evidence.append(f"rollback:{action_id}:verified")
            except (AutomationValidationError, OSError, TypeError) as exc:
                failed.append(action_id)
                evidence.append(f"rollback:{action_id}:{type(exc).__name__}")
        return tuple(rolled), tuple(failed), tuple(evidence)



def _require_posix_path_safety() -> None:
    if (
        os.name != "posix"
        or not hasattr(os, "O_NOFOLLOW")
        or not hasattr(os, "O_DIRECTORY")
        or any(function not in os.supports_dir_fd for function in (os.open, os.mkdir, os.stat, os.unlink))
    ):
        raise AutomationValidationError(
            "race-safe Automation file actions require POSIX dir_fd/O_NOFOLLOW support; Windows is not supported"
        )


def _path_components(target: str) -> tuple[str, ...]:
    candidate = Path(target)
    if candidate.is_absolute() or "\x00" in target:
        raise AutomationValidationError("path escape")
    components = candidate.parts
    if not components or any(component in {".", ".."} for component in components):
        raise AutomationValidationError("path escape")
    return components


def _open_workspace_root(root: Path) -> int:
    _require_posix_path_safety()
    root_path = Path(root)
    if not root_path.is_absolute():
        raise AutomationValidationError("workspace root must be absolute")
    directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
    descriptor = os.open(root_path.anchor, directory_flags)
    try:
        for component in root_path.parts[1:]:
            try:
                next_descriptor = os.open(component, directory_flags, dir_fd=descriptor)
            except OSError as exc:
                if exc.errno in {errno.ELOOP, errno.ENOTDIR}:
                    raise AutomationValidationError("workspace root contains a symlink or non-directory") from exc
                raise
            os.close(descriptor)
            descriptor = next_descriptor
        return descriptor
    except BaseException:
        os.close(descriptor)
        raise


def _open_workspace_parent(root: Path, target: str, *, create: bool) -> tuple[int, str]:
    components = _path_components(target)
    descriptor = _open_workspace_root(root)
    directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
    try:
        for component in components[:-1]:
            try:
                next_descriptor = os.open(component, directory_flags, dir_fd=descriptor)
            except FileNotFoundError:
                if not create:
                    raise
                try:
                    os.mkdir(component, 0o777, dir_fd=descriptor)
                except FileExistsError:
                    pass
                try:
                    next_descriptor = os.open(component, directory_flags, dir_fd=descriptor)
                except OSError as exc:
                    if exc.errno in {errno.ELOOP, errno.ENOTDIR}:
                        raise AutomationValidationError("workspace path contains a symlink or non-directory") from exc
                    raise
            except OSError as exc:
                if exc.errno in {errno.ELOOP, errno.ENOTDIR}:
                    raise AutomationValidationError("workspace path contains a symlink or non-directory") from exc
                raise
            os.close(descriptor)
            descriptor = next_descriptor
        return descriptor, components[-1]
    except BaseException:
        os.close(descriptor)
        raise


def _open_target_fd(parent_fd: int, name: str, flags: int, *, mode: int = 0o666) -> int:
    safe_flags = flags | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NONBLOCK", 0)
    try:
        return os.open(name, safe_flags, mode, dir_fd=parent_fd)
    except OSError as exc:
        if exc.errno in {errno.ELOOP, errno.ENOTDIR}:
            raise AutomationValidationError("workspace target is a symlink or non-file") from exc
        raise


def _require_regular_file(descriptor: int) -> None:
    if not stat.S_ISREG(os.fstat(descriptor).st_mode):
        raise AutomationValidationError("workspace target must be a regular file")


def _read_fd_bytes(descriptor: int) -> bytes:
    os.lseek(descriptor, 0, os.SEEK_SET)
    chunks: list[bytes] = []
    while True:
        chunk = os.read(descriptor, 65536)
        if not chunk:
            return b"".join(chunks)
        chunks.append(chunk)


def _write_fd_bytes(descriptor: int, content: bytes) -> bool:
    os.lseek(descriptor, 0, os.SEEK_SET)
    os.ftruncate(descriptor, 0)
    remaining = memoryview(content)
    while remaining:
        written = os.write(descriptor, remaining)
        if written <= 0:
            raise OSError("short write to workspace file")
        remaining = remaining[written:]
    return _read_fd_bytes(descriptor) == content


def _path_entry_exists(parent_fd: int, name: str) -> bool:
    try:
        os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
    except FileNotFoundError:
        return False
    return True


def _safe_path(root: Path, target: str, *, allow_missing: bool) -> Path:
    if Path(target).is_absolute() or "\x00" in target:
        raise AutomationValidationError("path escape")
    path = (root / target).resolve(strict=False)
    try:
        path.relative_to(root.resolve())
    except ValueError as exc:
        raise AutomationValidationError("path escape") from exc
    if not allow_missing and not path.exists():
        raise AutomationValidationError("missing target")
    return path


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


__all__ = ["ActionKind", "ApprovalBinding", "ApprovalStatus", "AutomationAction", "AutomationAdapter", "AutomationPlan", "AutomationReceipt", "AutomationResult", "AutomationRunner", "AutomationStatus", "AutomationValidationError", "RecoveryStatus", "RiskLevel", "VerificationStatus"]
