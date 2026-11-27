"""Approval-gated Coder actions over Prism's workspace and model seams."""
from __future__ import annotations

from dataclasses import dataclass
import difflib
import hashlib
import json
from pathlib import Path
import threading
from typing import Any, Callable, Mapping

from .contracts import Capability, ModeId, ModeResult, ResultStatus
from .gateway import GatewayResult, GatewayStatus
from .session import PrismSessionAdapter, PrismSessionMetadata
from .workspace import (
    WorkspaceSnapshot,
    delete_workspace_entry,
    diff_snapshots,
    read_context,
    read_workspace_bytes,
    resolve_workspace_path,
    snapshot,
    validate_workspace,
    workspace_file_exists,
    write_workspace_bytes,
)


_APPROVAL_STATE_LOCK = threading.RLock()
_PENDING_APPROVAL_KEY = "pending_approval"


@dataclass(frozen=True)
class ApprovalRequest:
    """Legacy side-effect preview type retained for API compatibility."""

    action: str
    target: str
    preview: Mapping[str, str]


@dataclass(frozen=True)
class CoderResponse:
    result: ModeResult
    plan: Mapping[str, Any] | None = None
    diff: Mapping[str, object] | None = None

    def __getattr__(self, name: str):
        return getattr(self.result, name)


class CoderCheckout:
    """Technical Coder facade; providers and runtimes remain behind ``gateway``."""

    mode_id = ModeId.CODER
    mode_version = "1.0.0"
    state_namespace = "mode/coder"

    def __init__(self, *, session: PrismSessionAdapter,
                 approval: Callable[[ApprovalRequest], bool | None] | None = None,
                 gateway: Any | None = None) -> None:
        self.session = session
        self.gateway = gateway
        self._approval = approval or (lambda _request: None)

    def _start(self, session_id: str) -> None:
        self.session.ensure_session(session_id, PrismSessionMetadata("coder", self.mode_version, "coder-turn"))

    def ensure_coder_state(self, session_id: str) -> None:
        state = self.session.load_mode_state(session_id)
        if state and state.get("mode") != self.mode_id.value:
            raise ValueError("mode state does not belong to coder")

    @staticmethod
    def _workspace(value: str) -> Path:
        return validate_workspace(value)

    @staticmethod
    def _relative(root: Path, target: str, *, allow_missing: bool = True) -> Path:
        return resolve_workspace_path(root, target, allow_missing=allow_missing)

    @staticmethod
    def _preflight_target(root: Path, target: str, *, allow_missing: bool) -> tuple[Path, bool]:
        if not isinstance(target, str) or ".." in Path(target).parts:
            raise ValueError("invalid_workspace")
        exists = workspace_file_exists(root, target)
        if not allow_missing and not exists:
            raise ValueError("missing_target")
        resolved = resolve_workspace_path(root, target, allow_missing=allow_missing)
        return resolved, exists

    @staticmethod
    def _path_identity(path: Path) -> tuple[int, int] | None:
        try:
            info = path.lstat()
        except FileNotFoundError:
            return None
        return info.st_dev, info.st_ino

    @classmethod
    def _identity_matches(cls, path: Path, expected: tuple[int, int] | None) -> bool:
        try:
            return cls._path_identity(path) == expected
        except OSError:
            return False

    @staticmethod
    def _sha256(value: bytes) -> str:
        return hashlib.sha256(value).hexdigest()

    @staticmethod
    def _stored_identity(identity: tuple[int, int] | None) -> list[int] | None:
        return list(identity) if identity is not None else None

    @classmethod
    def _approval_state(cls, *, session_id: str, action: str, target: str, root: Path,
                        root_identity: tuple[int, int], target_exists: bool,
                        target_identity: tuple[int, int] | None, target_bytes: bytes | None,
                        proposed_bytes: bytes | None = None) -> dict[str, Any]:
        return {
            "version": 1,
            "session_id_sha256": cls._sha256(session_id.encode("utf-8", errors="surrogateescape")),
            "action": action,
            "target": target,
            "workspace_sha256": cls._sha256(str(root).encode("utf-8", errors="surrogateescape")),
            "workspace_identity": cls._stored_identity(root_identity),
            "target_present": target_exists,
            "target_identity": cls._stored_identity(target_identity),
            "target_sha256": cls._sha256(target_bytes) if target_bytes is not None else None,
            "proposed_sha256": cls._sha256(proposed_bytes) if proposed_bytes is not None else None,
        }

    @staticmethod
    def _approval_request_matches(pending: object, expected: Mapping[str, Any]) -> bool:
        if not isinstance(pending, Mapping):
            return False
        return all(
            pending.get(key) == expected.get(key)
            for key in (
                "version", "session_id_sha256", "action", "target", "workspace_sha256", "proposed_sha256",
            )
        )

    def _save_pending_approval(self, session_id: str, approval_state: Mapping[str, Any]) -> None:
        with _APPROVAL_STATE_LOCK:
            self._start(session_id)
            state = self.session.load_mode_state(session_id)
            if state and state.get("mode") != self.mode_id.value:
                raise ValueError("mode state does not belong to coder")
            updated: dict[str, Any] = dict(state or {})
            updated.setdefault("mode", self.mode_id.value)
            updated[_PENDING_APPROVAL_KEY] = dict(approval_state)
            self.session.save_mode_state(session_id, updated)

    def _clear_pending_approval(self, session_id: str) -> None:
        with _APPROVAL_STATE_LOCK:
            state = self.session.load_mode_state(session_id)
            if state is None:
                return
            if state.get("mode") != self.mode_id.value:
                raise ValueError("mode state does not belong to coder")
            if _PENDING_APPROVAL_KEY not in state:
                return
            updated = dict(state)
            updated.pop(_PENDING_APPROVAL_KEY, None)
            self.session.save_mode_state(session_id, updated)

    def _take_pending_approval(self, session_id: str, expected: Mapping[str, Any]) -> dict[str, Any] | None:
        with _APPROVAL_STATE_LOCK:
            state = self.session.load_mode_state(session_id)
            if not state or state.get("mode") != self.mode_id.value:
                return None
            pending = state.get(_PENDING_APPROVAL_KEY)
            if not isinstance(pending, Mapping) or not self._approval_request_matches(pending, expected):
                return None
            updated = dict(state)
            updated.pop(_PENDING_APPROVAL_KEY, None)
            self.session.save_mode_state(session_id, updated)
            return {str(key): value for key, value in pending.items()}

    @staticmethod
    def _file_diff(
        relative: str, before: bytes, after: bytes, *, before_exists: bool, after_exists: bool,
    ) -> str:
        before_text = before.decode("utf-8", errors="surrogateescape")
        after_text = after.decode("utf-8", errors="surrogateescape")
        diff = "".join(difflib.unified_diff(
            before_text.splitlines(keepends=True),
            after_text.splitlines(keepends=True),
            fromfile=f"a/{relative}",
            tofile=f"b/{relative}",
        ))
        if not diff and before_exists != after_exists:
            fromfile = f"a/{relative}" if before_exists else "/dev/null"
            tofile = f"b/{relative}" if after_exists else "/dev/null"
            return f"--- {fromfile}\n+++ {tofile}\n"
        return diff

    @staticmethod
    def _receipt(action: str, *, status: str, changed_files=(), tests=(), diff: str = "") -> str:
        payload = {"action": action, "status": status, "changed_files": tuple(changed_files),
                   "tests": tuple(tests), "diff_sha256": hashlib.sha256(diff.encode("utf-8", errors="surrogateescape")).hexdigest()}
        return json.dumps(payload, sort_keys=True, separators=(",", ":"))

    @staticmethod
    def _result(status: ResultStatus, answer: str, *, errors=(), next_action=None,
                changed_files=(), tests=(), verification="not_applicable", tool_calls=(),
                plan=None, pending=(), receipt=None, diff=None) -> CoderResponse:
        return CoderResponse(ModeResult(
            status=status, final_answer=answer, mode_id=ModeId.CODER, mode_version="1.0.0",
            changed_files=tuple(changed_files), tests_summary=tuple(tests), tool_calls_summary=tuple(tool_calls),
            errors=tuple(errors), verification_status=verification, next_action=next_action,
            pending_approvals=tuple(pending), receipt=receipt,
        ), plan=plan, diff=diff)

    def _model(self, *, action: str, user_input: str, workspace: Path, session_id: str,
               plan_context: Mapping[str, Any] | None = None) -> GatewayResult | None:
        if self.gateway is None:
            return None
        try:
            return self.gateway.complete({
                "mode": self.mode_id.value, "input": user_input, "session_id": session_id,
                "workspace_context": {"root": str(workspace)},
                "requested_capabilities": {Capability.FILE_READ},
                "plan_context": dict(plan_context) if plan_context else None,
                "action": action,
            })
        except TimeoutError as exc:
            return GatewayResult.timeout(str(exc) or "provider timeout")
        except (KeyboardInterrupt, GeneratorExit):
            return GatewayResult.cancelled()
        except Exception as exc:
            return GatewayResult.failure(type(exc).__name__)

    @staticmethod
    def _provider_failure(result: GatewayResult | None) -> CoderResponse | None:
        if result is None or result.status is GatewayStatus.SUCCESS:
            return None
        error = "provider_timeout" if result.status is GatewayStatus.TIMEOUT else "provider_cancelled" if result.status is GatewayStatus.CANCELLED else "provider_error"
        return CoderCheckout._result(ResultStatus.FAILED, "Coder model request did not complete.", errors=(error,))

    def plan(self, task: str, *, workspace: str, files: list[str] | tuple[str, ...] = (),
             session_id: str = "coder-plan") -> CoderResponse:
        root = self._workspace(workspace)
        listed = tuple(str(self._relative(root, item).relative_to(root)) for item in files)
        # A plan may name files that do not exist yet; missing inputs are an
        # assumption to surface, not a failed plan request.
        context = read_context(root, tuple(name for name in listed if (root / name).is_file())) if listed else {}
        model = self._model(action="plan", user_input=f"Plan this repository task: {task}\nFiles: {listed}\nContext: {context}", workspace=root, session_id=session_id)
        failed = self._provider_failure(model)
        if failed:
            return failed
        model_answer = model.text if model else "No model response; deterministic plan scaffold."
        plan = {"task": task, "files": listed,
                "steps": ("inspect relevant files", "prepare proposed workspace edits for explicit approval", "identify tests to run manually because command execution is disabled", "review the resulting diff manually"),
                "tests": ("not executed by Coder; command execution is disabled",),
                "risks": ("scope outside workspace", "manual validation required", "writes require an approved plan and explicit approval; deletion requires explicit approval"),
                "assumptions": (f"workspace={root}", "no credentials, commit, push, publication, or autonomous patch application", model_answer[:4000])}
        self._start(session_id)
        self.session.save_mode_state(session_id, {"mode": "coder", "action": "plan", "plan": plan, "approved": False})
        return self._result(ResultStatus.PARTIAL, "Coder plan prepared; no workspace write or command execution performed.", next_action="manual_review", plan=plan,
                            receipt=self._receipt("plan", status="prepared"))

    def read_context(self, *, workspace: str, files: list[str] | tuple[str, ...], max_bytes: int = 16_000) -> dict[str, str]:
        return read_context(self._workspace(workspace), files, max_bytes=max_bytes)

    def snapshot(self, *, workspace: str, max_bytes: int = 64_000) -> WorkspaceSnapshot:
        return snapshot(self._workspace(workspace), max_bytes=max_bytes)

    def diff(self, *, workspace: str, baseline: WorkspaceSnapshot | Mapping[str, str]) -> dict[str, object]:
        return diff_snapshots(baseline, snapshot(self._workspace(workspace)))

    def implement(self, target: str, content: str, *, workspace: str, approved: bool | None = None,
                  approved_plan: Mapping[str, Any] | None = None, session_id: str = "coder-implement") -> CoderResponse:
        """Write one approved file inside the selected workspace."""
        if not isinstance(approved_plan, Mapping) or approved_plan.get("approved") is not True:
            return self._result(ResultStatus.FAILED, "Coder requires an approved plan before writing.", errors=("unapproved_plan",))
        if not isinstance(content, str):
            return self._result(ResultStatus.FAILED, "Coder received invalid file content.", errors=("invalid_content",))
        try:
            content_bytes = content.encode("utf-8")
        except UnicodeEncodeError:
            return self._result(ResultStatus.FAILED, "Coder received invalid file content.", errors=("invalid_content",))
        try:
            root = self._workspace(workspace)
            resolved, target_existed = self._preflight_target(root, target, allow_missing=True)
            relative = str(resolved.relative_to(root))
            root_identity = self._path_identity(root)
            target_identity = self._path_identity(resolved)
            if root_identity is None:
                raise ValueError("invalid_workspace")
        except ValueError as exc:
            error = str(exc)
            if error not in {"invalid_workspace", "missing_target"}:
                error = "invalid_workspace"
            return self._result(ResultStatus.FAILED, "Coder could not write the requested workspace file.", errors=(error,))
        before_bytes: bytes | None = None
        if target_existed and approved is None:
            try:
                before_bytes = read_workspace_bytes(root, target)[0]
            except ValueError as exc:
                error = str(exc)
                if error not in {"invalid_workspace", "missing_target"}:
                    error = "invalid_workspace"
                return self._result(ResultStatus.FAILED, "Coder could not write the requested workspace file.", errors=(error,))
            except OSError:
                return self._result(ResultStatus.FAILED, "Coder could not write the requested workspace file.", errors=("workspace_write_failed",))
        approval_state = self._approval_state(
            session_id=session_id, action="implement", target=relative, root=root,
            root_identity=root_identity, target_exists=target_existed,
            target_identity=target_identity, target_bytes=before_bytes,
            proposed_bytes=content_bytes,
        )
        if approved is None:
            try:
                self._clear_pending_approval(session_id)
            except Exception:
                return self._result(ResultStatus.FAILED, "Coder approval state could not be updated.", errors=("approval_state_failed",))
            request = ApprovalRequest(action="write", target=relative, preview={"content": content})
            try:
                decision = self._approval(request)
            except Exception:
                return self._result(ResultStatus.FAILED, "Coder approval could not be resolved.", errors=("approval_error",))
            if decision is None:
                try:
                    self._save_pending_approval(session_id, approval_state)
                except Exception:
                    return self._result(ResultStatus.FAILED, "Coder approval state could not be saved.", errors=("approval_state_failed",))
                return self._result(
                    ResultStatus.PENDING_APPROVAL,
                    "Coder is waiting for approval to write this file.",
                    next_action="approve",
                    pending=(f"file_write:{relative}",),
                )
            if decision is False:
                return self._result(ResultStatus.FAILED, "Coder approval was denied.", errors=("approval_denied",))
            if decision is not True:
                return self._result(ResultStatus.FAILED, "Coder approval could not be resolved.", errors=("approval_error",))
            selected_approval = approval_state
        elif approved is True:
            try:
                selected_approval = self._take_pending_approval(session_id, approval_state)
            except Exception:
                return self._result(ResultStatus.FAILED, "Coder approval state could not be updated.", errors=("approval_state_failed",))
            if selected_approval is None:
                return self._result(ResultStatus.FAILED, "Coder requires a matching pending approval request.", errors=("approval_required",))
        elif approved is False:
            try:
                self._take_pending_approval(session_id, approval_state)
            except Exception:
                return self._result(ResultStatus.FAILED, "Coder approval state could not be updated.", errors=("approval_state_failed",))
            return self._result(ResultStatus.FAILED, "Coder approval was denied.", errors=("approval_denied",))
        else:
            return self._result(ResultStatus.FAILED, "Coder requires a matching pending approval request.", errors=("approval_required",))
        if not self._approval_request_matches(selected_approval, approval_state):
            return self._result(ResultStatus.FAILED, "Coder requires a matching pending approval request.", errors=("approval_required",))
        if not self._identity_matches(root, root_identity):
            return self._result(ResultStatus.FAILED, "Coder workspace changed during approval.", errors=("workspace_changed",))
        if selected_approval.get("workspace_identity") != self._stored_identity(root_identity):
            return self._result(ResultStatus.FAILED, "Coder workspace changed during approval.", errors=("workspace_changed",))
        if selected_approval.get("workspace_sha256") != approval_state["workspace_sha256"]:
            return self._result(ResultStatus.FAILED, "Coder workspace changed during approval.", errors=("workspace_changed",))
        if selected_approval.get("target_present") is not target_existed or selected_approval.get("target_identity") != self._stored_identity(target_identity):
            return self._result(ResultStatus.FAILED, "Coder target changed during approval.", errors=("target_changed",))
        if target_existed and target_identity is None:
            return self._result(ResultStatus.FAILED, "Coder target changed during approval.", errors=("target_changed",))
        try:
            if target_existed and before_bytes is None:
                before_bytes = read_workspace_bytes(root, target)[0]
            if target_existed:
                if selected_approval.get("target_sha256") != self._sha256(before_bytes or b""):
                    return self._result(ResultStatus.FAILED, "Coder target changed during approval.", errors=("target_changed",))
            else:
                if selected_approval.get("target_sha256") is not None:
                    return self._result(ResultStatus.FAILED, "Coder target changed during approval.", errors=("target_changed",))
                before_bytes = b""
        except ValueError as exc:
            error = str(exc)
            if error not in {"invalid_workspace", "missing_target"}:
                error = "invalid_workspace"
            return self._result(ResultStatus.FAILED, "Coder could not write the requested workspace file.", errors=(error,))
        except OSError:
            return self._result(ResultStatus.FAILED, "Coder could not write the requested workspace file.", errors=("workspace_write_failed",))
        try:
            overwrite = target_existed
            current_bytes = read_workspace_bytes(root, target)[0] if overwrite else b""
            if current_bytes != before_bytes:
                return self._result(ResultStatus.FAILED, "Coder target changed during approval.", errors=("target_changed",))
            before_bytes = current_bytes
            written = write_workspace_bytes(root, target, content_bytes, overwrite=overwrite)
            if written != content_bytes:
                raise OSError("workspace_write_verification_failed")
            change_diff = self._file_diff(
                relative, before_bytes, content_bytes,
                before_exists=overwrite, after_exists=True,
            )
        except ValueError as exc:
            error = str(exc)
            if error not in {"invalid_workspace", "missing_target"}:
                error = "invalid_workspace"
            return self._result(ResultStatus.FAILED, "Coder could not write the requested workspace file.", errors=(error,))
        except OSError:
            return self._result(ResultStatus.FAILED, "Coder could not write the requested workspace file.", errors=("workspace_write_failed",))
        return self._result(
            ResultStatus.SUCCESS,
            "Approved workspace file written and verified.",
            changed_files=(relative,),
            verification="verified",
            receipt=self._receipt("implement", status="written", changed_files=(relative,), diff=change_diff),
        )

    def delete(self, target: str, *, workspace: str, approved: bool | None = None,
               session_id: str = "coder-delete") -> CoderResponse:
        """Delete one approved regular file inside the selected workspace."""
        try:
            root = self._workspace(workspace)
            resolved, _exists = self._preflight_target(root, target, allow_missing=False)
            relative = str(resolved.relative_to(root))
            root_identity = self._path_identity(root)
            target_identity = self._path_identity(resolved)
            if root_identity is None:
                raise ValueError("invalid_workspace")
            if target_identity is None:
                raise ValueError("missing_target")
        except ValueError as exc:
            error = str(exc)
            if error not in {"invalid_workspace", "missing_target"}:
                error = "invalid_workspace"
            return self._result(ResultStatus.FAILED, "Coder could not delete the requested workspace file.", errors=(error,))
        before_bytes: bytes | None = None
        if approved is None:
            try:
                before_bytes = read_workspace_bytes(root, target)[0]
            except ValueError as exc:
                error = str(exc)
                if error not in {"invalid_workspace", "missing_target"}:
                    error = "invalid_workspace"
                return self._result(ResultStatus.FAILED, "Coder could not delete the requested workspace file.", errors=(error,))
            except OSError:
                return self._result(ResultStatus.FAILED, "Coder could not delete the requested workspace file.", errors=("workspace_delete_failed",))
        approval_state = self._approval_state(
            session_id=session_id, action="delete", target=relative, root=root,
            root_identity=root_identity, target_exists=True,
            target_identity=target_identity, target_bytes=before_bytes,
        )
        if approved is None:
            try:
                self._clear_pending_approval(session_id)
            except Exception:
                return self._result(ResultStatus.FAILED, "Coder approval state could not be updated.", errors=("approval_state_failed",))
            request = ApprovalRequest(action="delete", target=relative, preview={"operation": "delete"})
            try:
                decision = self._approval(request)
            except Exception:
                return self._result(ResultStatus.FAILED, "Coder approval could not be resolved.", errors=("approval_error",))
            if decision is None:
                try:
                    self._save_pending_approval(session_id, approval_state)
                except Exception:
                    return self._result(ResultStatus.FAILED, "Coder approval state could not be saved.", errors=("approval_state_failed",))
                return self._result(
                    ResultStatus.PENDING_APPROVAL,
                    "Coder is waiting for approval to delete this file.",
                    next_action="approve",
                    pending=(f"file_delete:{relative}",),
                )
            if decision is False:
                return self._result(ResultStatus.FAILED, "Coder approval was denied.", errors=("approval_denied",))
            if decision is not True:
                return self._result(ResultStatus.FAILED, "Coder approval could not be resolved.", errors=("approval_error",))
            selected_approval = approval_state
        elif approved is True:
            try:
                selected_approval = self._take_pending_approval(session_id, approval_state)
            except Exception:
                return self._result(ResultStatus.FAILED, "Coder approval state could not be updated.", errors=("approval_state_failed",))
            if selected_approval is None:
                return self._result(ResultStatus.FAILED, "Coder requires a matching pending approval request.", errors=("approval_required",))
        elif approved is False:
            try:
                self._take_pending_approval(session_id, approval_state)
            except Exception:
                return self._result(ResultStatus.FAILED, "Coder approval state could not be updated.", errors=("approval_state_failed",))
            return self._result(ResultStatus.FAILED, "Coder approval was denied.", errors=("approval_denied",))
        else:
            return self._result(ResultStatus.FAILED, "Coder requires a matching pending approval request.", errors=("approval_required",))
        if not self._approval_request_matches(selected_approval, approval_state):
            return self._result(ResultStatus.FAILED, "Coder requires a matching pending approval request.", errors=("approval_required",))
        if not self._identity_matches(root, root_identity):
            return self._result(ResultStatus.FAILED, "Coder workspace changed during approval.", errors=("workspace_changed",))
        if selected_approval.get("workspace_identity") != self._stored_identity(root_identity):
            return self._result(ResultStatus.FAILED, "Coder workspace changed during approval.", errors=("workspace_changed",))
        if selected_approval.get("workspace_sha256") != approval_state["workspace_sha256"]:
            return self._result(ResultStatus.FAILED, "Coder workspace changed during approval.", errors=("workspace_changed",))
        if selected_approval.get("target_present") is not True or selected_approval.get("target_identity") != self._stored_identity(target_identity):
            return self._result(ResultStatus.FAILED, "Coder target changed during approval.", errors=("target_changed",))
        if target_identity is None:
            return self._result(ResultStatus.FAILED, "Coder target changed during approval.", errors=("target_changed",))
        try:
            if not workspace_file_exists(root, target):
                return self._result(ResultStatus.FAILED, "Coder could not find a regular workspace file to delete.", errors=("missing_target",))
            if before_bytes is None:
                before_bytes = read_workspace_bytes(root, target)[0]
            if selected_approval.get("target_sha256") != self._sha256(before_bytes):
                return self._result(ResultStatus.FAILED, "Coder target changed during approval.", errors=("target_changed",))
            current_bytes = read_workspace_bytes(root, target)[0]
            if current_bytes != before_bytes:
                return self._result(ResultStatus.FAILED, "Coder target changed during approval.", errors=("target_changed",))
            before_bytes = current_bytes
            delete_workspace_entry(root, target)
            if workspace_file_exists(root, target):
                raise OSError("workspace_delete_verification_failed")
            change_diff = self._file_diff(
                relative, before_bytes, b"",
                before_exists=True, after_exists=False,
            )
        except ValueError as exc:
            error = str(exc)
            if error not in {"invalid_workspace", "missing_target"}:
                error = "invalid_workspace"
            return self._result(ResultStatus.FAILED, "Coder could not delete the requested workspace file.", errors=(error,))
        except OSError:
            return self._result(ResultStatus.FAILED, "Coder could not delete the requested workspace file.", errors=("workspace_delete_failed",))
        return self._result(
            ResultStatus.SUCCESS,
            "Approved workspace file deleted and verified.",
            changed_files=(relative,),
            verification="verified",
            receipt=self._receipt("delete", status="deleted", changed_files=(relative,), diff=change_diff),
        )

    def test(self, command: str, *, workspace: str, approved: bool | None = None, verified: bool = True,
             session_id: str = "coder-test") -> CoderResponse:
        """Reject command execution; workspace mutations have separate approval gates."""
        return self._result(ResultStatus.FAILED, "Coder command execution is disabled.", errors=("command_execution_denied",))

    def debug(self, error: str, *, workspace: str, approved: bool | None = None,
              session_id: str = "coder-debug", max_turns: int = 4) -> CoderResponse:
        if max_turns < 1:
            return self._result(ResultStatus.FAILED, "Debug stopped by bound.", errors=("debug_stop",))
        root = self._workspace(workspace)
        model = self._model(action="debug", user_input=f"Bounded debug investigation (max turns {max_turns}): reproduce -> evidence -> root cause hypothesis -> one proposed fix -> targeted test. Error: {error}", workspace=root, session_id=session_id)
        failed = self._provider_failure(model)
        if failed:
            return failed
        investigation = model.text if model else "No model response; no patch was applied."
        return self._result(
            ResultStatus.PARTIAL,
            "Debug investigation completed; any fix remains a proposal and was not applied.",
            next_action="manual_review",
            plan={"investigation": investigation[:4000], "max_turns": max_turns, "patch_applied": False},
        )

    def review(self, *, workspace: str, diff: str = "", baseline: WorkspaceSnapshot | Mapping[str, str] | None = None,
               tests: tuple[str, ...] = ()) -> CoderResponse:
        root = self._workspace(workspace)
        report = diff_snapshots(baseline, snapshot(root)) if baseline is not None else {"changed_files": (), "diff": diff}
        status = ResultStatus.PARTIAL if all(item.startswith("exit_code=0") for item in tests) else ResultStatus.NOT_VERIFIED
        return self._result(status, "Read-only diff, test, and security review completed.", changed_files=report["changed_files"], tests=tests,
                            verification="verified" if status is ResultStatus.PARTIAL else "not_verified",
                            plan={"diff": report["diff"], "risks": ("manual security review required",), "write_performed": False},
                            receipt=self._receipt("review", status="read_only", changed_files=report["changed_files"], diff=str(report["diff"])), diff=report)


__all__ = ["ApprovalRequest", "CoderCheckout", "CoderResponse"]
