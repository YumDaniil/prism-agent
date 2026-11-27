"""Deterministic Universal checkout seam for Prism end-to-end behavior tests."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
import uuid

from .contracts import Capability, ModeId, ResultStatus
from .gateway import GatewayStatus, ModelGateway
from .session import PrismSessionAdapter, PrismSessionMetadata
from .tools import CapabilityState
from .workspace import read_workspace_bytes, validate_workspace, workspace_path


@dataclass(frozen=True)
class UniversalReceipt:
    receipt_id: str
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class UniversalResponse:
    status: ResultStatus
    final_answer: str
    mode_id: ModeId = ModeId.UNIVERSAL
    mode_version: str = "1.0.0"
    receipt: UniversalReceipt = field(default_factory=lambda: UniversalReceipt(str(uuid.uuid4())))
    errors: tuple[str, ...] = ()
    verification_status: str = "not_applicable"
    next_action: str | None = None
    plan_id: str | None = None


@dataclass(frozen=True)
class Handoff:
    to_mode: ModeId
    payload: dict[str, Any]


class UniversalCheckout:
    """Small real-import checkout: policy, gateway, state, and receipts stay visible."""

    def __init__(self, *, session: PrismSessionAdapter, gateway: ModelGateway, executor,
                 workspace_root: str | Path | None = None) -> None:
        self.session = session
        self.gateway = gateway
        self._executor = executor
        self.workspace_root = validate_workspace(workspace_root) if workspace_root is not None else None
        self._plans: dict[str, dict[str, Any]] = {}
        self._last_request: dict[str, str] = {}

    def _start(self, session_id: str) -> None:
        self.session.ensure_session(session_id, PrismSessionMetadata("universal", "1.0.0", str(uuid.uuid4())))

    def _response(self, status, text, *, session_id, metadata=None, **kwargs) -> UniversalResponse:
        self._start(session_id)
        receipt = UniversalReceipt(str(uuid.uuid4()), {"mode": "universal", "policy": "universal", **(metadata or {})})
        response = UniversalResponse(status, text, receipt=receipt, **kwargs)
        return response

    def handle(self, user_input: str, *, session_id: str) -> UniversalResponse:
        self._last_request[session_id] = user_input
        gateway_result = self.gateway.complete({
            "mode": "universal",
            "input": user_input,
            "session_id": session_id,
            "requested_capabilities": frozenset({Capability.WEB_SEARCH.value, Capability.WEB_EXTRACT.value}),
        })
        if gateway_result.status is GatewayStatus.SUCCESS:
            result = self._response(ResultStatus.SUCCESS, gateway_result.text, session_id=session_id, metadata=gateway_result.metadata)
        elif gateway_result.status is GatewayStatus.PENDING_APPROVAL:
            result = self._response(
                ResultStatus.PENDING_APPROVAL,
                "Approval is required before this request can continue.",
                session_id=session_id,
                metadata=gateway_result.metadata,
                next_action="approve",
            )
        elif gateway_result.status is GatewayStatus.TIMEOUT:
            result = self._response(ResultStatus.FAILED, "Provider did not complete the request.", session_id=session_id, errors=("provider_timeout",))
        elif gateway_result.status is GatewayStatus.CANCELLED:
            result = self._response(ResultStatus.FAILED, "Request cancelled safely.", session_id=session_id, errors=("provider_cancelled",))
        else:
            result = self._response(ResultStatus.FAILED, "Provider request failed.", session_id=session_id, errors=("provider_error",))
        self.session.save_mode_state(session_id, {"last_status": result.status.value, "mode": "universal"})
        return result

    def retry(self, session_id: str) -> UniversalResponse:
        request = self._last_request.get(session_id)
        if not request:
            return self._response(ResultStatus.FAILED, "No bounded retry is available.", session_id=session_id, errors=("retry_unavailable",))
        return self.handle(request, session_id=session_id)

    def file_read(self, target: str, *, session_id: str) -> UniversalResponse:
        if self.workspace_root is None:
            return self._response(ResultStatus.FAILED, "File read failed.", session_id=session_id,
                                  metadata={"target": str(target)}, errors=("workspace_root_required",))
        try:
            path = workspace_path(self.workspace_root, target, allow_absolute=True)
            raw, _size = read_workspace_bytes(
                self.workspace_root, target, allow_absolute=True,
            )
            text = raw.decode("utf-8")
        except ValueError:
            return self._response(ResultStatus.FAILED, "File read failed.", session_id=session_id,
                                  metadata={"target": str(target)}, errors=("workspace_path_denied",))
        except (OSError, UnicodeError) as exc:
            return self._response(ResultStatus.FAILED, "File read failed.", session_id=session_id,
                                  metadata={"target": str(target)}, errors=(type(exc).__name__,))
        return self._response(ResultStatus.SUCCESS, text, session_id=session_id, metadata={"target": str(path), "capability": Capability.FILE_READ.value})

    def file_write(self, target: str, content: str, *, session_id: str) -> UniversalResponse:
        return self._response(ResultStatus.PENDING_APPROVAL, "File write requires approval.", session_id=session_id, metadata={"target": str(Path(target)), "capability": Capability.FILE_WRITE.value}, next_action="approve")

    def automation(self, instruction: str, *, target: str, session_id: str, dry_run: bool = False, execute: bool = False) -> UniversalResponse:
        plan_id = str(uuid.uuid4())
        phases = ["draft", "inspect", "approve", "execute", "verify", "report"]
        self._plans[plan_id] = {"phases": phases, "target": target, "session_id": session_id, "status": "inspect"}
        self.session.save_mode_state(session_id, {"plan": {"id": plan_id, "phases": phases, "checkpoint": {"status": "inspect", "target": target}}})
        if dry_run:
            return self._response(ResultStatus.PARTIAL, "Dry-run inspected; nothing executed.", session_id=session_id, metadata={"phase": "inspect", "target": target}, next_action="approve", plan_id=plan_id)
        if execute:
            return self._response(ResultStatus.PENDING_APPROVAL, "Execution requires approval.", session_id=session_id, metadata={"phase": "approve", "target": target}, next_action="approve", plan_id=plan_id)
        return self._response(ResultStatus.PARTIAL, "Plan drafted and inspected.", session_id=session_id, metadata={"phase": "inspect", "target": target}, next_action="approve", plan_id=plan_id)

    def verify_plan(self, plan_id: str, *, passed: bool) -> UniversalResponse:
        plan = self._plans[plan_id]
        status = "verified" if passed else "failed"
        plan["status"] = status
        self.session.save_mode_state(plan["session_id"], {"plan": {"id": plan_id, "phases": plan["phases"], "checkpoint": {"status": status, "target": plan["target"]}}})
        return self._response(ResultStatus.SUCCESS if passed else ResultStatus.FAILED, "Plan verified." if passed else "Plan verification failed.", session_id=plan["session_id"], metadata={"verification": "verified" if passed else "NOT VERIFIED", "verified": passed, "target": plan["target"]}, verification_status=status, plan_id=plan_id)

    def plan(self, instruction: str, *, target: str, session_id: str, verify_passed: bool) -> UniversalResponse:
        draft = self.automation(instruction, target=target, session_id=session_id)
        plan_id = draft.plan_id
        if plan_id is None:
            raise RuntimeError("automation did not return a plan id")
        self._plans[plan_id]["status"] = "execute"
        return self.verify_plan(plan_id, passed=verify_passed)

    def search(self, query: str, *, session_id: str) -> UniversalResponse:
        return self.handle(f"Найди информацию в интернете по запросу: {query}", session_id=session_id)

    def handoff(self, to_mode: ModeId, result: UniversalResponse) -> Handoff:
        if ModeId(to_mode) not in {ModeId.CODER, ModeId.RESEARCH}:
            raise ValueError("Universal handoff target must be Coder or Research")
        return Handoff(ModeId(to_mode), {"status": result.status.value, "final_answer": result.final_answer, "evidence": list(result.receipt.metadata.get("evidence", [])), "plan_metadata": {"plan_id": result.plan_id, "verification_status": result.verification_status}})

    def receipt(self, result: UniversalResponse) -> UniversalReceipt:
        return result.receipt


__all__ = ["Handoff", "UniversalCheckout", "UniversalReceipt", "UniversalResponse"]
