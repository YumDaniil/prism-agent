"""Provider-independent Prism mode contract types.

This module contains declarative data and validation only.  It does not import
Hermes, a provider SDK, an executor, or the network.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum, StrEnum
from types import MappingProxyType
from typing import Any, Mapping

from .attachments import PrismAttachment


class ValidationError(ValueError):
    """Base error for invalid Prism contract data."""


# The one public reasoning vocabulary.  ``ultra`` is an accepted input alias only:
# it is normalized to ``max`` before it reaches an execution backend, so a request
# never carries a level the runtime cannot map onto a provider control.
REASONING_LEVELS: tuple[str, ...] = ("off", "low", "medium", "high", "xhigh", "max")
REASONING_LEVEL_ALIASES: Mapping[str, str] = MappingProxyType({"ultra": "max"})
REASONING_LEVEL_INPUTS: tuple[str, ...] = (*REASONING_LEVELS, *REASONING_LEVEL_ALIASES)
REASONING_LEVEL_MESSAGE = "must be off, low, medium, high, xhigh, max, or ultra"


def normalize_reasoning_level(value: Any) -> str | None:
    """Return the applied reasoning level, mapping input aliases; None stays None.

    This is the single normalization point shared by both contracts, the RPC handler,
    and the execution adapter, so a level cannot be silently reinterpreted per layer.
    """
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValidationError(f"reasoning level {REASONING_LEVEL_MESSAGE}")
    normalized = value.strip().lower()
    if normalized in REASONING_LEVEL_ALIASES:
        return REASONING_LEVEL_ALIASES[normalized]
    if normalized not in REASONING_LEVELS:
        raise ValidationError(f"reasoning level {REASONING_LEVEL_MESSAGE}")
    return normalized


def _coerce_capability(value: Any) -> "Capability":
    """Convert one capability id, reporting an unknown id instead of a bare ValueError."""
    try:
        return Capability(value)
    except (TypeError, ValueError) as exc:
        raise ValidationError(f"unsupported capability: {value!r}") from exc


def _coerce_capabilities(values: Any) -> frozenset["Capability"]:
    return frozenset(_coerce_capability(item) for item in values)


@dataclass(frozen=True)
class GenerationSettings:
    """Validated per-request model controls; None-valued caps inherit runtime defaults."""

    reasoning_effort: str = "auto"
    max_response_tokens: int | None = None
    max_tool_steps: int | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.reasoning_effort, str):
            raise ValidationError(f"reasoning_effort {REASONING_LEVEL_MESSAGE}")
        effort = self.reasoning_effort.strip().lower()
        if effort != "auto":
            effort = normalize_reasoning_level(effort)
        object.__setattr__(self, "reasoning_effort", effort)
        for name, value, minimum, maximum in (
            ("max_response_tokens", self.max_response_tokens, 128, 32768),
            ("max_tool_steps", self.max_tool_steps, 1, 100),
        ):
            if value is not None and (
                isinstance(value, bool) or not isinstance(value, int) or not minimum <= value <= maximum
            ):
                raise ValidationError(f"{name} must be between {minimum} and {maximum}")

    @classmethod
    def from_mapping(cls, value: "GenerationSettings | Mapping[str, Any] | None") -> "GenerationSettings":
        if isinstance(value, cls):
            return value
        if value is None:
            return cls()
        if not isinstance(value, Mapping):
            raise ValidationError("generation_settings must be an object")
        allowed = {"reasoning_effort", "max_response_tokens", "max_tool_steps"}
        unknown = set(value) - allowed
        if unknown:
            raise ValidationError(f"unsupported generation settings: {sorted(map(str, unknown))}")
        return cls(
            reasoning_effort=value.get("reasoning_effort", "auto"),
            max_response_tokens=value.get("max_response_tokens"),
            max_tool_steps=value.get("max_tool_steps"),
        )


class UnknownModeError(ValidationError):
    """Raised when a mode id is not one of the stable Prism ids."""


class UnsupportedVersionError(ValidationError):
    """Raised when a request targets a mode version not supported by Prism."""


class Capability(StrEnum):
    FILE_READ = "file_read"
    FILE_WRITE = "file_write"
    FILE_DELETE = "file_delete"
    DOCUMENT_READ = "document_read"
    DOCUMENT_WRITE = "document_write"
    TERMINAL_EXECUTE = "terminal_execute"
    WEB_SEARCH = "web_search"
    WEB_EXTRACT = "web_extract"
    BROWSER = "browser"
    MEMORY_READ = "memory_read"
    MEMORY_WRITE = "memory_write"
    SESSION_STATE_READ = "session_state_read"
    SESSION_STATE_WRITE = "session_state_write"
    MCP_EXTERNAL = "mcp_external"
    NETWORK_WRITE = "network_write"
    PUBLISH = "publish"
    SCHEDULE = "schedule"
    DELEGATE = "delegate"


class ModeId(StrEnum):
    UNIVERSAL = "universal"
    CODER = "coder"
    RESEARCH = "research"
    AUTOMATION = "automation"
    DOCUMENTS = "documents"

    @classmethod
    def from_value(cls, value: str) -> "ModeId":
        try:
            return cls(value)
        except (TypeError, ValueError) as exc:
            raise UnknownModeError(f"unknown Prism mode id: {value!r}") from exc

    @property
    def label(self) -> str:
        return {
            ModeId.UNIVERSAL: "Universal",
            ModeId.CODER: "Coder Mini",
            ModeId.RESEARCH: "Research",
            ModeId.AUTOMATION: "Automation",
            ModeId.DOCUMENTS: "Documents",
        }[self]


class AccessDecision(StrEnum):
    ALLOW = "allow"
    DENY = "deny"
    APPROVAL_REQUIRED = "approval_required"
    NOT_APPLICABLE = "not_applicable"


GLOBAL_APPROVAL_FLOOR = frozenset(
    {
        Capability.FILE_WRITE,
        Capability.DOCUMENT_WRITE,
        Capability.FILE_DELETE,
        Capability.TERMINAL_EXECUTE,
        Capability.MCP_EXTERNAL,
        Capability.NETWORK_WRITE,
        Capability.PUBLISH,
        Capability.SCHEDULE,
    }
)


class ResultStatus(StrEnum):
    SUCCESS = "success"
    PARTIAL = "partial"
    PENDING_APPROVAL = "pending_approval"
    FAILED = "failed"
    NOT_VERIFIED = "not_verified"


@dataclass(frozen=True)
class ApprovalPolicy:
    """Mode hints only; the core/global approval floor remains authoritative."""

    decisions: Mapping[Capability, AccessDecision]

    def __post_init__(self) -> None:
        normalized = {_coerce_capability(key): AccessDecision(value) for key, value in self.decisions.items()}
        lowered = sorted(
            capability.value
            for capability in GLOBAL_APPROVAL_FLOOR
            if normalized.get(capability) is AccessDecision.ALLOW
        )
        if lowered:
            raise ValidationError(f"approval policy cannot lower global floor: {lowered}")
        object.__setattr__(self, "decisions", MappingProxyType(normalized))


@dataclass(frozen=True)
class MemoryPolicy:
    read: bool
    write: bool
    provenance_required: bool
    scope: str = "mode-local"

    def __post_init__(self) -> None:
        if self.scope not in {"session-local", "mode-local", "shared"}:
            raise ValidationError(f"unsupported memory scope: {self.scope!r}")
        if self.provenance_required and not self.write:
            raise ValidationError("provenance_required needs memory write policy")


@dataclass(frozen=True)
class ModeDefinition:
    id: ModeId
    label: str
    description: str
    version: str
    system_prompt_fragment: str
    allowed_capabilities: frozenset[Capability]
    approval_policy: ApprovalPolicy
    memory_policy: MemoryPolicy
    state_namespace: str
    input_contract: Mapping[str, Any]
    output_contract: Mapping[str, Any]
    supports_plan: bool
    supports_mode_switch: bool
    acceptance_requirements: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        mode_id = ModeId.from_value(self.id)
        object.__setattr__(self, "id", mode_id)
        object.__setattr__(self, "allowed_capabilities", _coerce_capabilities(self.allowed_capabilities))
        object.__setattr__(self, "input_contract", MappingProxyType(dict(self.input_contract)))
        object.__setattr__(self, "output_contract", MappingProxyType(dict(self.output_contract)))
        object.__setattr__(self, "acceptance_requirements", tuple(self.acceptance_requirements))
        if not self.label.strip() or not self.description.strip() or not self.version.strip():
            raise ValidationError("mode label, description, and version must be non-empty")
        if self.label != mode_id.label and not (mode_id is ModeId.CODER and self.label == "Coder"):
            raise ValidationError(f"mode label must be {mode_id.label!r} for {mode_id.value!r}")
        object.__setattr__(self, "label", mode_id.label)
        if not self.system_prompt_fragment.strip():
            raise ValidationError("mode system prompt fragment must be non-empty")
        if self.state_namespace != f"mode/{mode_id.value}":
            raise ValidationError("state namespace must be namespaced by mode id")
        if set(self.approval_policy.decisions) - self.allowed_capabilities:
            raise ValidationError("approval policy cannot mention unavailable capabilities")


@dataclass(frozen=True)
class ModeRequest:
    user_input: str
    mode_id: ModeId
    workspace_context: Mapping[str, Any]
    session_id: str
    requested_capabilities: frozenset[Capability] = field(default_factory=frozenset)
    plan_context: Mapping[str, Any] | None = None
    mode_version: str | None = None
    generation_settings: GenerationSettings = field(default_factory=GenerationSettings)
    attachments: tuple[PrismAttachment, ...] = ()
    action_id: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "mode_id", ModeId.from_value(self.mode_id))
        object.__setattr__(self, "requested_capabilities", _coerce_capabilities(self.requested_capabilities))
        object.__setattr__(self, "workspace_context", MappingProxyType(dict(self.workspace_context)))
        if self.plan_context is not None:
            object.__setattr__(self, "plan_context", MappingProxyType(dict(self.plan_context)))
        if self.action_id is not None:
            if not isinstance(self.action_id, str) or not self.action_id.strip():
                raise ValidationError("mode request action_id must be a non-empty string when provided")
            object.__setattr__(self, "action_id", self.action_id.strip())
        if not isinstance(self.generation_settings, GenerationSettings):
            object.__setattr__(self, "generation_settings", GenerationSettings.from_mapping(self.generation_settings))
        attachments = tuple(self.attachments)
        if any(not isinstance(item, PrismAttachment) for item in attachments):
            raise ValidationError("attachments must contain validated PrismAttachment values")
        object.__setattr__(self, "attachments", attachments)
        if not self.user_input.strip() or not self.session_id.strip():
            raise ValidationError("mode request user_input and session_id must be non-empty")

    def validate_against(self, definition: ModeDefinition) -> None:
        if self.mode_id is not definition.id:
            raise ValidationError("request mode id does not match mode definition")
        if self.mode_version is not None and self.mode_version != definition.version:
            raise UnsupportedVersionError(
                f"unsupported version {self.mode_version!r} for mode {definition.id.value!r}; "
                f"supported version is {definition.version!r}"
            )
        if not self.requested_capabilities.issubset(definition.allowed_capabilities):
            denied = sorted(cap.value for cap in self.requested_capabilities - definition.allowed_capabilities)
            raise ValidationError(f"requested capabilities are not allowed: {denied}")
        if self.action_id is not None:
            # Local import: the catalog module depends on these contract types.
            from .actions import resolve_action

            resolve_action(definition.id, self.action_id)


@dataclass(frozen=True)
class ModeResult:
    status: ResultStatus
    final_answer: str
    mode_id: ModeId
    mode_version: str
    changed_files: tuple[str, ...] = ()
    tool_calls_summary: tuple[str, ...] = ()
    tests_summary: tuple[str, ...] = ()
    citations: tuple[str, ...] = ()
    pending_approvals: tuple[str, ...] = ()
    next_action: str | None = None
    errors: tuple[str, ...] = ()
    verification_status: str = "not_applicable"
    receipt: str | None = None
    action_id: str | None = None
    reasoning_level: str | None = None
    reasoning_level_status: str = "not_requested"
    # Model reasoning is a separate channel: it is never part of ``final_answer``.
    reasoning: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "status", ResultStatus(self.status))
        object.__setattr__(self, "mode_id", ModeId.from_value(self.mode_id))
        for name in ("changed_files", "tool_calls_summary", "tests_summary", "citations", "pending_approvals", "errors"):
            object.__setattr__(self, name, tuple(getattr(self, name)))
        if not self.mode_version.strip() or not self.final_answer.strip():
            raise ValidationError("mode result mode_version and final_answer must be non-empty")
        if self.status is ResultStatus.SUCCESS and self.changed_files and self.verification_status != "verified":
            raise ValidationError("successful side effects require verified verification_status")
        if self.reasoning_level is not None:
            object.__setattr__(self, "reasoning_level", normalize_reasoning_level(self.reasoning_level))
        if self.reasoning_level_status not in {"not_requested", "applied", "unsupported"}:
            raise ValidationError("reasoning_level_status must be not_requested, applied, or unsupported")
        if self.reasoning_level is None and self.reasoning_level_status != "not_requested":
            raise ValidationError("reasoning_level_status requires a reasoning_level")


__all__ = [
    "AccessDecision",
    "ApprovalPolicy",
    "Capability",
    "GenerationSettings",
    "MemoryPolicy",
    "ModeDefinition",
    "ModeId",
    "ModeRequest",
    "ModeResult",
    "REASONING_LEVELS",
    "REASONING_LEVEL_ALIASES",
    "REASONING_LEVEL_INPUTS",
    "REASONING_LEVEL_MESSAGE",
    "ResultStatus",
    "UnknownModeError",
    "UnsupportedVersionError",
    "ValidationError",
    "normalize_reasoning_level",
]
