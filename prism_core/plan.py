"""Prism Plan lifecycle: draft -> inspect -> approve -> execute -> verify -> report."""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import Callable, Mapping, Any
import uuid

from .contracts import Capability, ModeId, ResultStatus


class PlanPhase(StrEnum):
    DRAFT = "draft"
    INSPECT = "inspect"
    APPROVE = "approve"
    EXECUTE = "execute"
    VERIFY = "verify"
    REPORT = "report"


class VerificationError(ValueError):
    """A plan cannot report success without verification evidence and receipt."""


@dataclass(frozen=True)
class PlanOutcome:
    status: ResultStatus
    phase: PlanPhase
    changed_files: tuple[str, ...] = ()
    tool_summary: tuple[str, ...] = ()
    evidence: tuple[str, ...] = ()
    receipt: str | None = None
    next_action: str | None = None
    errors: tuple[str, ...] = ()

    def verify(self, *, receipt: str | None, evidence=(), passed: bool) -> "PlanOutcome":
        if not passed:
            return replace(self, status=ResultStatus.FAILED, phase=PlanPhase.VERIFY,
                           evidence=tuple(evidence), receipt=receipt, next_action="report")
        if not receipt or not tuple(evidence):
            return replace(self, status=ResultStatus.NOT_VERIFIED, phase=PlanPhase.VERIFY,
                           evidence=tuple(evidence), receipt=receipt, next_action="report")
        return replace(self, status=ResultStatus.PARTIAL, phase=PlanPhase.VERIFY,
                       evidence=tuple(evidence), receipt=receipt, next_action="report")

    def report(self, next_action: str | None = None) -> "PlanOutcome":
        return report(self, next_action=next_action)


@dataclass(frozen=True)
class PrismPlan:
    plan_id: str
    mode_id: ModeId
    mode_version: str
    owner: str
    phase: PlanPhase
    requested_capabilities: tuple[Capability, ...]
    target_metadata: Mapping[str, Any]
    side_effects: tuple[str, ...] = ()
    outcome: PlanOutcome | None = None

    @classmethod
    def draft(cls, *, mode_id, mode_version: str, owner: str,
              requested_capabilities=(), target_metadata=None) -> "PrismPlan":
        return cls(str(uuid.uuid4()), ModeId(mode_id), mode_version, owner, PlanPhase.DRAFT,
                   tuple(Capability(c) for c in requested_capabilities),
                   dict(target_metadata or {}))

    def inspect(self) -> "PrismPlan":
        if self.phase is not PlanPhase.DRAFT:
            raise ValueError("inspect requires draft phase")
        return replace(self, phase=PlanPhase.INSPECT)

    def approve(self) -> "PrismPlan":
        if self.phase is not PlanPhase.INSPECT:
            raise ValueError("approve requires inspect phase")
        return replace(self, phase=PlanPhase.APPROVE)

    def execute(self, action: Callable[[], Mapping[str, Any]], *, approved: bool = True) -> PlanOutcome:
        if not approved:
            if self.phase not in {PlanPhase.INSPECT, PlanPhase.APPROVE}:
                raise ValueError("execute requires inspect or approve phase")
            return PlanOutcome(ResultStatus.PENDING_APPROVAL, self.phase, next_action="approve")
        if self.phase is not PlanPhase.APPROVE:
            raise ValueError("execute requires approve phase")
        try:
            raw = dict(action())
        except Exception as exc:
            return PlanOutcome(ResultStatus.FAILED, PlanPhase.EXECUTE, errors=(type(exc).__name__,))
        return PlanOutcome(ResultStatus.PARTIAL, PlanPhase.EXECUTE,
                           changed_files=tuple(raw.get("changed_files", ())),
                           tool_summary=tuple(raw.get("tool_summary", ())),
                           next_action="verify")

def report(outcome: PlanOutcome, *, next_action: str | None = None) -> PlanOutcome:
    if outcome.status is not ResultStatus.PARTIAL or not outcome.receipt or not outcome.evidence:
        return replace(outcome, status=ResultStatus.NOT_VERIFIED, phase=PlanPhase.REPORT,
                       next_action=next_action)
    return replace(outcome, status=ResultStatus.SUCCESS, phase=PlanPhase.REPORT,
                   next_action=next_action)


__all__ = ["PlanOutcome", "PlanPhase", "PrismPlan", "VerificationError"]
