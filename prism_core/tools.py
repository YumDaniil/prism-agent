"""Capability resolution and the only Prism-to-tool execution facade."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Protocol

from .contracts import AccessDecision, Capability, GLOBAL_APPROVAL_FLOOR, ModeDefinition, ModeId
from .registry import ModeRegistry


class CapabilityState(StrEnum):
    ALLOW = "allow"
    APPROVAL = "approval"
    DENY = "deny"
    PENDING = "pending"
    NOT_VERIFIED = "NOT VERIFIED"


@dataclass(frozen=True)
class CapabilityResolution:
    capability: Capability
    state: CapabilityState
    reason: str
    audit: dict[str, str] = field(default_factory=dict)


def resolve_capability(definition: ModeDefinition, capability: Capability, *, prompt: str = "") -> CapabilityResolution:
    """Resolve from declarations only; prompt text is never a capability source."""
    capability = Capability(capability)
    if capability not in definition.allowed_capabilities:
        if capability in GLOBAL_APPROVAL_FLOOR:
            return CapabilityResolution(capability, CapabilityState.APPROVAL, "global safety floor requires approval; mode boundary still applies", {"mode": definition.id.value, "mode_allowed": "false"})
        return CapabilityResolution(capability, CapabilityState.DENY, "capability is outside mode boundary", {"mode": definition.id.value, "mode_allowed": "false"})
    decision = definition.approval_policy.decisions.get(capability, AccessDecision.DENY)
    if decision is AccessDecision.ALLOW:
        return CapabilityResolution(capability, CapabilityState.ALLOW, "mode policy allows", {"mode": definition.id.value})
    if decision is AccessDecision.APPROVAL_REQUIRED:
        return CapabilityResolution(capability, CapabilityState.APPROVAL, "approval required by policy floor", {"mode": definition.id.value})
    return CapabilityResolution(capability, CapabilityState.DENY, "mode policy denies", {"mode": definition.id.value})


@dataclass(frozen=True)
class ToolResult:
    state: CapabilityState
    output: str = ""
    audit: dict[str, str] = field(default_factory=dict)

    @classmethod
    def success(cls, output: str, *, audit: dict[str, str] | None = None) -> "ToolResult":
        safe = {str(k): str(v) for k, v in (audit or {}).items() if "secret" not in str(k).lower() and "token" not in str(k).lower()}
        return cls(CapabilityState.ALLOW, output, safe)


class ToolHandler(Protocol):
    def __call__(self, request: Any) -> ToolResult: ...


class PrismToolExecutor:
    def execute(self, mode_id: ModeId, capability: Capability, request: Any) -> ToolResult:
        raise NotImplementedError


class PolicyToolExecutor(PrismToolExecutor):
    def __init__(self, registry: ModeRegistry, executor: ToolHandler, *, approval) -> None:
        self._registry = registry
        self._executor = executor
        self._approval = approval

    def execute(self, mode_id: ModeId, capability: Capability, request: Any) -> ToolResult:
        definition = self._registry.get(mode_id)
        resolution = resolve_capability(definition, capability)
        if resolution.state is CapabilityState.DENY:
            return ToolResult(CapabilityState.DENY, audit=resolution.audit)
        if resolution.state is CapabilityState.APPROVAL:
            decision = self._approval(resolution)
            if decision is None:
                return ToolResult(CapabilityState.PENDING, audit=resolution.audit)
            if not decision:
                return ToolResult(CapabilityState.DENY, audit=resolution.audit)
            if resolution.audit.get("mode_allowed") == "false":
                return ToolResult(CapabilityState.DENY, audit=resolution.audit)
        result = self._executor(request)
        if result.state is not CapabilityState.ALLOW:
            return result
        return ToolResult(CapabilityState.ALLOW, result.output, {**resolution.audit, **result.audit})


__all__ = ["CapabilityResolution", "CapabilityState", "PolicyToolExecutor", "PrismToolExecutor", "ToolResult", "resolve_capability"]
