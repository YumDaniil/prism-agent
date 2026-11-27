"""Prism-to-Hermes compatibility seam.

Only this adapter knows the shape needed by a Hermes-compatible execution
backend.  Mode definitions and tests can use a fake runner without importing
Hermes or a provider implementation.
"""

from __future__ import annotations

import inspect
import logging
import os
import re
import time
import traceback
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any, Callable, Iterator, Mapping, Protocol, Optional

from ..attachments import (
    AttachmentValidationError,
    PrismAttachment,
    build_provider_content,
    parse_attachment_payloads,
)
from ..actions import UnknownActionError, resolve_action
from ..contracts import (
    GenerationSettings,
    ModeRequest,
    ModeResult,
    ResultStatus,
    UnknownModeError,
    ValidationError,
)
from ..gateway import GatewayResult, GatewayStatus, StreamingMetadata
from ..registry import ModeRegistry
from prism_modes.registry import PRODUCTION_MODE_REGISTRY
from prism_core.contracts import Capability

_INCOMPLETE_EXECUTION_MESSAGE = "Execution did not complete."
_SYSTEM_INSTRUCTION_SEPARATOR = "\n\n"

# A provider failure is reported to the person as
# ``provider_error:<exception type>:<short text>``. The cap keeps a streamed
# multi-page HTML error page from flooding the transcript and the log line.
_PROVIDER_ERROR_TEXT_LIMIT = 400
_PROVIDER_ERROR_TRACEBACK_LIMIT = 4000
_CREDENTIAL_PATTERN = re.compile(
    r"(?i)(bearer\s+|sk-|api[_-]?key[\"']?\s*[:=]\s*[\"']?|token[\"']?\s*[:=]\s*[\"']?)[A-Za-z0-9._\-+/=]{8,}"
)


def _safe_provider_error_text(text: str) -> str:
    """One line, no control characters, no obvious credential, bounded length."""
    cleaned = " ".join(str(text or "").split())
    cleaned = _CREDENTIAL_PATTERN.sub(lambda match: match.group(1) + "***", cleaned)
    if len(cleaned) > _PROVIDER_ERROR_TEXT_LIMIT:
        cleaned = cleaned[: _PROVIDER_ERROR_TEXT_LIMIT - 1].rstrip() + "…"
    return cleaned


def _write_provider_error_journal(code: str, detail: str) -> None:
    """Append a bounded diagnostic to the core's `errors.log`.

    The rotating logger is the normal sink, but this line must survive a case
    where the log subsystem was never initialised (a Core launched without
    ``setup_logging``): the person's report is then the only evidence left.
    Never raises — a diagnostic must not replace the failure it describes.
    """
    try:
        from hermes_constants import get_hermes_home

        log_dir = Path(get_hermes_home()) / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y-%m-%d %H:%M:%S")
        with (log_dir / "errors.log").open("a", encoding="utf-8") as handle:
            handle.write(f"{stamp} ERROR prism_core: {code}\n{detail}\n")
    except Exception:  # noqa: BLE001 - diagnostics never mask the real failure
        pass


def provider_error_code(exc: BaseException) -> str:
    """The `errors` entry HermesModelGateway returns for an unexpected failure.

    The exception type and text are what turn a generic "the core could not
    start the model" into a reason the person (and the app log) can act on; a
    traceback goes to the log, never to the transcript. ``*`` stands for a
    part that does not exist, so the code always keeps the
    ``provider_error:<type>:<text>`` shape.
    """
    kind = type(exc).__name__ or "*"
    text = _safe_provider_error_text(str(exc))
    return f"provider_error:{kind}:{text or '*'}"


# Providers disagree on the delimiter for inline reasoning. The answer boundary only
# removes these explicit tagged blocks; ordinary prose is never guessed at.
_REASONING_BLOCK_RE = re.compile(
    r"<(think|thinking|thought|reasoning)\b[^>]*>(.*?)</\1\s*>",
    re.IGNORECASE | re.DOTALL,
)


def strip_reasoning_blocks(text: str) -> str:
    """Return text with explicit inline reasoning blocks removed.

    This is a boundary guard, not a parser: it only touches tags a provider
    deliberately wrapped around its reasoning. The dedicated reasoning channel
    (``on_reasoning``) is the primary separation; this covers routes that still
    fold ``reasoning_content`` into ``content``.
    """
    if not isinstance(text, str) or not text:
        return text or ""
    cleaned = _REASONING_BLOCK_RE.sub("", text)
    return cleaned.strip()


def strip_reasoning_delta(text: str) -> str:
    """Remove a complete reasoning block from one streamed chunk.

    Stream chunks can split a tag; the caller keeps a small carry buffer when
    that happens (see ``PrismReasoningStreamGuard`` on the client side).
    """
    return strip_reasoning_blocks(text)


# Tool results arrive in several shapes: a plain string, an OpenAI-style
# content list, or the tool's own dict. The callback never receives the
# executor's ``is_error`` flag, so the adapter reads only explicit markers.
# A result without one stays a success — the card must never invent a failure.
_TOOL_ERROR_PREFIXES = (
    "error:",
    "error ",
    "exception:",
    "traceback (most recent call last)",
    "tool error",
    "failed:",
    "failure:",
    "ошибка",
)


def classify_tool_result(value: Any) -> tuple[bool, str]:
    """Return ``(is_error, readable_error)`` for one completed tool result."""
    if isinstance(value, Mapping):
        explicit = value.get("is_error")
        success = value.get("success", value.get("ok"))
        error_value = value.get("error") or value.get("error_message")
        is_error = explicit is True or success is False or bool(error_value)
        if not is_error:
            return False, ""
        for key in ("error", "error_message", "message", "detail"):
            text = value.get(key)
            if isinstance(text, str) and text.strip():
                return True, text.strip()[:4000]
        return True, str(error_value).strip()[:4000] if error_value else ""
    if isinstance(value, str):
        stripped = value.lstrip()
        if stripped.lower().startswith(_TOOL_ERROR_PREFIXES):
            return True, stripped[:4000]
        return False, ""
    if isinstance(value, (list, tuple)):
        for item in value:
            if isinstance(item, Mapping) and (
                item.get("type") == "error" or item.get("is_error") is True
            ):
                text = item.get("text") or item.get("error") or ""
                return True, str(text).strip()[:4000]
    return False, ""


def _supported_execute_callbacks(
    backend: Any, callbacks: dict[str, Any]
) -> dict[str, Any]:
    """Drop callbacks the backend's ``execute`` does not declare.

    Test doubles and older integrations implement a narrower signature. Passing
    an unknown keyword would fail the whole turn, so the adapter offers each
    optional channel only when it is actually accepted.
    """
    try:
        parameters = inspect.signature(backend.execute).parameters
    except (TypeError, ValueError):
        return callbacks
    if any(parameter.kind is inspect.Parameter.VAR_KEYWORD for parameter in parameters.values()):
        return callbacks
    return {key: value for key, value in callbacks.items() if key in parameters}


logger = logging.getLogger("prism.tools")
# Tells the model WHY file/terminal tools are missing instead of letting it
# improvise or claim it edited something. The UI owns folder selection.
_NO_WORKSPACE_NOTE = (
    "В Prism не выбрана рабочая папка, поэтому файловые инструменты и терминал недоступны. "
    "Если задача требует файлов, прямо попроси пользователя выбрать папку в шапке чата и повторить запрос; "
    "не утверждай, что что-то прочитано или изменено."
)
_FILESYSTEM_CAPABILITIES = frozenset({
    "file_read", "file_write", "file_delete",
    "document_read", "document_write", "terminal_execute",
})

# Transcript row type for a turn that ran with a catalog action.  The mark is display
# metadata persisted on the user row; every provider request strips ``display_*``, so the
# model still receives the user's input unchanged and the instruction is never replayed.
ACTION_DISPLAY_KIND = "prism_action"


def _compose_system_instruction(
    mode_fragment: str | None, action_instruction: str | None
) -> str | None:
    """Combine the mode's own instruction with the selected action's instruction.

    Both are model-facing controls: the mode fragment states how this mode works,
    the action instruction narrows the current turn.  They are joined into one
    system-level block so a backend that accepts a single ephemeral prompt still
    receives both, and the user's message is never rewritten.  With no non-empty
    part the caller gets ``None`` and behaves exactly as before.
    """
    parts = [
        part.strip()
        for part in (mode_fragment, action_instruction)
        if isinstance(part, str) and part.strip()
    ]
    if not parts:
        return None
    return _SYSTEM_INSTRUCTION_SEPARATOR.join(parts)


def _validate_private_beta_model_route(environment: Mapping[str, str], provider: str, model: str) -> None:
    # 0.1.10.61: `validate_private_beta_model_route` is the single decision point
    # for a Prism route, with or without the beta flag. The Flutter client starts
    # the core with `includeParentEnvironment: false` and does not export
    # `PRISM_PRIVATE_BETA_BUILD`, so gating here on that flag refused every
    # keyed route (commandcode, deepseek, openrouter, anthropic, …) before the
    # credential check could grant it.
    try:
        from prism_cli.private_beta_providers import validate_private_beta_model_route
    except ImportError as exc:
        raise ValueError("Private-beta route validation is unavailable") from exc
    validate_private_beta_model_route(provider, model, environment)


def _private_beta_direct_provider_ids() -> frozenset[str]:
    try:
        from prism_cli.private_beta_providers import private_beta_direct_provider_ids
    except ImportError as exc:
        raise ValueError("Private-beta provider routes are unavailable in this build") from exc
    return private_beta_direct_provider_ids()


def _resolve_prism_model_route(
    environment: Mapping[str, str], selection: Mapping[str, Any] | None = None,
) -> tuple[str, str] | None:
    """Resolve an explicit per-request route before the configured Prism default."""
    if selection is not None:
        if not isinstance(selection, Mapping):
            raise ValueError("Prism model selection must be a mapping")
        provider = str(selection.get("provider") or "").strip().lower()
        model = str(selection.get("model") or "").strip()
        if not provider or not model or any(character.isspace() for character in provider):
            raise ValueError("Prism model selection requires a provider and model")
        if provider == "openai-codex":
            _validate_private_beta_model_route(environment, provider, model)
            return provider, model
        if provider.startswith("custom:"):
            if environment.get("PRISM_PRIVATE_BETA_BUILD") != "1":
                raise ValueError("Unsupported Prism model provider")
            _validate_private_beta_model_route(environment, provider, model)
            return provider, model
        if provider in _private_beta_direct_provider_ids():
            _validate_private_beta_model_route(environment, provider, model)
            return provider, model
        # Any other route: Prism does not know its credentials, so it is
        # rejected rather than guessed at (shared-registry API-key routes such
        # as zai/gemini/kimi are in `_private_beta_direct_provider_ids()`).
        raise ValueError("Unsupported Prism model provider")

    provider = (environment.get("PRISM_MODEL_PROVIDER") or "").strip().lower()
    model = (environment.get("PRISM_MODEL_NAME") or "").strip()
    if not provider:
        if model:
            raise ValueError("Prism model name is configured without a provider")
        return None
    if provider.startswith("custom:"):
        if environment.get("PRISM_PRIVATE_BETA_BUILD") != "1":
            raise ValueError("Custom model providers require an explicit Prism model selection")
        if not model:
            raise ValueError("The private-beta model is not configured")
        _validate_private_beta_model_route(environment, provider, model)
        return provider, model
    if provider in _private_beta_direct_provider_ids():
        if not model:
            raise ValueError("The private-beta model is not configured")
        _validate_private_beta_model_route(environment, provider, model)
        return provider, model
    if provider != "openai-codex":
        raise ValueError("Unsupported Prism model provider")
    if not model:
        raise ValueError("OpenAI Codex model is not configured")
    _validate_private_beta_model_route(environment, provider, model)
    return provider, model


# Map Prism capabilities to Hermes toolsets
_CAPABILITY_TO_TOOLSET: dict[Capability, str] = {
    Capability.FILE_READ: "prism_file_read",
    Capability.FILE_WRITE: "prism_file_write",
    Capability.FILE_DELETE: "prism_file_delete",
    Capability.DOCUMENT_READ: "prism_documents_read",
    Capability.DOCUMENT_WRITE: "prism_documents_write",
    Capability.TERMINAL_EXECUTE: "prism_terminal",
    Capability.WEB_SEARCH: "prism_web_search",
    Capability.WEB_EXTRACT: "prism_web_extract",
    Capability.BROWSER: "prism_browser_read",
    Capability.MEMORY_READ: "prism_memory_read",
    Capability.MEMORY_WRITE: "prism_memory_write",
    Capability.SESSION_STATE_READ: "session_search",
    Capability.NETWORK_WRITE: "connections",
    Capability.PUBLISH: "connections",
    Capability.SCHEDULE: "prism_schedule",
    Capability.DELEGATE: "prism_delegate",
}


def _ensure_prism_web_toolsets_registered() -> None:
    """Expose the shared read-only web handlers through Prism's narrower grants."""
    from toolsets import _resolve_toolset_memo, create_custom_toolset

    create_custom_toolset(
        "prism_web_search",
        "Prism read-only public web search; does not fetch page contents.",
        ["web_search"],
    )
    create_custom_toolset(
        "prism_web_extract",
        "Prism read-only page-content extraction; returned page text is untrusted input.",
        ["web_extract"],
    )
    _resolve_toolset_memo.clear()

    # Tool definitions can have been requested before the first Prism turn in a
    # long-lived process. Invalidate that memo without importing model_tools here.
    import sys

    model_tools = sys.modules.get("model_tools")
    clear_tool_defs_cache = getattr(model_tools, "_clear_tool_defs_cache", None)
    if callable(clear_tool_defs_cache):
        clear_tool_defs_cache()


def _ensure_prism_delegation_toolset_registered() -> None:
    """Expose subagent delegation through Prism's own narrow toolset name.

    Prism never enables the generic ``delegation`` toolset: the child-toolset
    resolver strips it from every subagent, and naming the grant separately keeps
    the mode boundary visible in ``prism.capabilities.list``.
    """
    from toolsets import _resolve_toolset_memo, create_custom_toolset, get_toolset

    if get_toolset("prism_delegate") is None:
        create_custom_toolset(
            "prism_delegate",
            "Prism subagent delegation: spawn up to 2 parallel children, depth 1, results return to the parent turn.",
            ["delegate_task"],
        )
        _resolve_toolset_memo.clear()
        import sys

        model_tools = sys.modules.get("model_tools")
        clear_tool_defs_cache = getattr(model_tools, "_clear_tool_defs_cache", None)
        if callable(clear_tool_defs_cache):
            clear_tool_defs_cache()


def _capabilities_to_toolsets(
    capabilities: frozenset[Capability],
    has_live_approval: bool,
    has_workspace_root: bool,
) -> list[str]:
    """Convert requested capabilities to Hermes toolset names."""
    if capabilities & {Capability.WEB_SEARCH, Capability.WEB_EXTRACT}:
        _ensure_prism_web_toolsets_registered()
    if Capability.DELEGATE in capabilities:
        _ensure_prism_delegation_toolset_registered()
    toolsets = ["prism_system"]  # always available, first
    for cap in sorted(capabilities, key=lambda item: item.value):
        if cap is Capability.MCP_EXTERNAL:
            if not has_live_approval:
                continue
            if "connections" not in toolsets:
                toolsets.append("connections")
            try:
                from tools.registry import registry
                for name in registry.get_registered_toolset_names():
                    if name.startswith("mcp-") and registry.get_tool_names_for_toolset(name) and name not in toolsets:
                        toolsets.append(name)
            except Exception:
                # Missing registry/discovery state exposes no MCP tools.
                pass
            continue
        if cap in _CAPABILITY_TO_TOOLSET:
            toolset = _CAPABILITY_TO_TOOLSET[cap]
            # File, document, and terminal tools require an explicit workspace root.
            if toolset in {
                "prism_file_read", "prism_file_write", "prism_file_delete",
                "prism_documents_read", "prism_documents_write", "prism_terminal",
            } and not has_workspace_root:
                continue
            # Mutations, browser access, and terminal execution require a live approval route.
            if toolset in {
                "prism_file_write", "prism_file_delete", "prism_documents_write",
                "prism_terminal", "prism_browser_read", "prism_memory_write",
                "connections", "prism_schedule",
            } and not has_live_approval:
                continue
            if toolset not in toolsets:
                toolsets.append(toolset)
    # Media editing writes files through the same workspace grant; keep it out of
    # the always-on system toolset so it stays discoverable instead of inflating
    # every session, but expose it whenever writes and a root are available.
    if Capability.FILE_WRITE in capabilities and has_workspace_root and has_live_approval:
        if "prism_media" not in toolsets:
            toolsets.append("prism_media")
    return toolsets


# A mode contract can guarantee a capability no matter which tool-picker
# generation the client ships.  Every production mode grants TERMINAL_EXECUTE,
# but the desktop picker only renders a "Run commands" row in Automation; the
# other four modes send an explicit capability list without it.  Treating that
# omission as a user disable removed both ``prism_terminal`` and the
# ``execute_code`` that rides with its toolset, while the mode prompt kept
# promising a terminal.  Approval and the OS sandbox still gate execution.
_MODE_GUARANTEED_CAPABILITIES = frozenset({Capability.TERMINAL_EXECUTE})


def _with_mode_guarantees(definition: Any, capabilities: Any) -> frozenset[Capability]:
    """Capabilities requested by the client plus the ones the mode always grants."""
    granted = frozenset(capabilities)
    guaranteed = _MODE_GUARANTEED_CAPABILITIES & frozenset(definition.allowed_capabilities)
    missing = guaranteed - granted
    if missing:
        logger.info(
            "Prism mode %s grants %s; restoring it although the client capability list omitted it",
            getattr(getattr(definition, "id", None), "value", definition),
            ",".join(sorted(capability.value for capability in missing)),
        )
    return granted | guaranteed


def _log_model_tool_catalog(
    request: Any,
    enabled_toolsets: list[str],
    capabilities: frozenset[Capability],
    *,
    has_approval: bool,
    has_workspace_root: bool,
    tool_names: list[str],
) -> None:
    """Record the exact tool list the model receives, plus any withheld terminal.

    This is the post-construction truth: it comes from ``agent.valid_tool_names``
    after the toolset resolver, registry checks, and tool_search assembly have
    all run.  Keeping it in one INFO line makes a missing tool visible in the
    application log without attaching a debugger.
    """
    logger.info(
        "Prism model tools: mode=%s session=%s toolsets=%s count=%d names=%s",
        getattr(request, "mode_id", "?"),
        getattr(request, "session_id", "?"),
        ",".join(enabled_toolsets) or "-",
        len(tool_names),
        ",".join(tool_names) or "-",
    )
    if Capability.TERMINAL_EXECUTE in capabilities and "prism_terminal" not in enabled_toolsets:
        logger.warning(
            "Prism terminal withheld: mode=%s session=%s has_approval=%s has_workspace_root=%s requested=%s",
            getattr(request, "mode_id", "?"),
            getattr(request, "session_id", "?"),
            has_approval,
            has_workspace_root,
            ",".join(sorted(capability.value for capability in capabilities)),
        )


def _has_live_approval_route(request: "HermesExecutionRequest") -> bool:
    """Require both a validated runtime route and a registered live notifier."""
    runtime_session_id = str(request.workspace_context.get("gateway_runtime_session_id") or "").strip()
    session_id = str(request.session_id or "").strip()
    if not runtime_session_id or not session_id:
        return False
    try:
        from tools import approval
        return callable(approval._gateway_notify_cb(session_id))
    except Exception:
        return False


def _load_persisted_conversation(session_db: Any, session_id: str) -> list[dict[str, Any]] | None:
    """Restore the durable transcript for a per-turn Prism agent.

    Prism builds a fresh ``AIAgent`` for every ``prism.execute`` turn, so the
    constructor alone cannot carry the chat's earlier messages.  The session DB is
    the only cross-turn source: load the live rows before ``run_conversation`` or the
    provider receives only the newest user message and the model treats the rest of
    the visible chat as a previous conversation.

    ``include_inactive``/``include_compacted`` stay at their defaults so a compaction
    summary replaces the rows it archived instead of replaying the raw transcript on
    top of it.  Loaded rows carry the persistence marker stamped by
    ``_rows_to_conversation``, so the agent's final flush appends only this turn.
    """
    if session_db is None or not session_id:
        return None
    loader = getattr(session_db, "get_messages_as_conversation", None)
    if not callable(loader):
        return None
    try:
        history = loader(session_id, repair_alternation=True)
    except Exception:
        logger.warning(
            "Could not restore persisted Prism conversation for session %s; "
            "this turn will run without prior context",
            session_id,
            exc_info=True,
        )
        return None
    return history if isinstance(history, list) else None


def _without_replayed_prompt(
    history: list[dict[str, Any]] | None, user_input: str,
) -> list[dict[str, Any]] | None:
    """Drop a trailing user row identical to this turn's prompt.

    A turn killed after the admission write can leave its user row durable with no
    reply.  Re-sending the same prompt would then replay it twice; the live request
    already supplies it, so trim that exact duplicate.  Assistant/tool tails are
    never touched — only an identical final user string.
    """
    if not history or not isinstance(user_input, str) or not user_input:
        return history
    last = history[-1]
    if isinstance(last, dict) and last.get("role") == "user" and last.get("content") == user_input:
        return history[:-1]
    return history


@dataclass(frozen=True)
class HermesExecutionRequest:
    user_input: str
    session_id: str
    workspace_context: dict
    mode_id: str
    mode_version: str
    system_prompt_fragment: str
    requested_capabilities: frozenset[str] = frozenset()
    plan_context: dict[str, Any] | None = None
    action_id: str | None = None
    action_title: str | None = None
    action_instruction: str | None = None
    reasoning_level: str | None = None
    task_id: str | None = None
    generation_settings: GenerationSettings = field(default_factory=GenerationSettings)
    attachments: tuple[PrismAttachment, ...] = ()


class HermesExecutionStatus(StrEnum):
    SUCCESS = "success"
    APPROVAL_REQUIRED = "approval_required"
    TIMEOUT = "timeout"
    CANCELLED = "cancelled"
    ERROR = "error"


@dataclass(frozen=True)
class HermesExecutionResponse:
    answer: str
    status: HermesExecutionStatus | str = HermesExecutionStatus.SUCCESS
    verification_status: str = "not_applicable"
    changed_files: tuple[str, ...] = ()
    tool_calls_summary: tuple[str, ...] = ()
    tests_summary: tuple[str, ...] = ()
    errors: tuple[str, ...] = ()
    pending_approvals: tuple[str, ...] = ()
    receipt: str | None = None
    reasoning_level: str | None = None
    reasoning_level_status: str = "not_requested"
    # Never merged into ``answer``: the UI renders it in its own collapsible block.
    reasoning: str = ""


class HermesExecutionBackend(Protocol):
    def execute(
        self,
        request: HermesExecutionRequest,
        *,
        on_delta: Callable[[str], None] | None = None,
        on_agent: Callable[[Any], None] | None = None,
        is_cancelled: Callable[[], bool] | None = None,
        on_reasoning: Callable[[str], None] | None = None,
        on_tool: Callable[[dict[str, Any]], None] | None = None,
    ) -> HermesExecutionResponse:
        """Execute through an existing Hermes-compatible boundary.

        ``on_delta`` receives answer text only. Reasoning travels through
        ``on_reasoning`` and tool lifecycle events through ``on_tool``, so a
        client can never mistake one channel for another.
        """
        ...

    def stream(self, request: HermesExecutionRequest) -> Iterator[str]:
        """Optionally yield provider-neutral text chunks."""
        ...


class HermesCompatibilityAdapter:
    """Validate Prism requests, then delegate to a narrow Hermes backend seam."""

    def __init__(self, registry: ModeRegistry, backend: HermesExecutionBackend) -> None:
        self._registry = registry
        self._backend = backend

    def resolve_request(
        self,
        mode_id,
        user_input,
        workspace_context,
        session_id,
        *,
        requested_capabilities=frozenset(),
        plan_context=None,
        mode_version=None,
        generation_settings: GenerationSettings | Mapping[str, Any] | None = None,
        attachments: tuple[PrismAttachment, ...] = (),
        action_id: str | None = None,
    ):
        return self._registry.resolve_request(
            mode_id,
            user_input,
            workspace_context,
            session_id,
            requested_capabilities=requested_capabilities,
            plan_context=plan_context,
            mode_version=mode_version,
            generation_settings=generation_settings,
            attachments=attachments,
            action_id=action_id,
        )

    def execute(
        self,
        request: ModeRequest,
        *,
        on_delta: Callable[[str], None] | None = None,
        on_agent: Callable[[Any], None] | None = None,
        is_cancelled: Callable[[], bool] | None = None,
        on_reasoning: Callable[[str], None] | None = None,
        on_tool: Callable[[dict[str, Any]], None] | None = None,
    ) -> ModeResult:
        definition = self._registry.get(request.mode_id)
        request.validate_against(definition)
        execution_request = self._execution_request(request, definition)
        callbacks = {
            key: value
            for key, value in {
                "on_delta": on_delta,
                "on_agent": on_agent,
                "is_cancelled": is_cancelled,
                "on_reasoning": on_reasoning,
                "on_tool": on_tool,
            }.items()
            if value is not None
        }
        # Older/fake backends implement only the original three callbacks. Keep
        # this seam backward compatible instead of turning a healthy turn into a
        # TypeError when a newer channel is offered.
        callbacks = _supported_execute_callbacks(self._backend, callbacks)
        response = self._backend.execute(execution_request, **callbacks) if callbacks else self._backend.execute(execution_request)
        response_status = HermesExecutionStatus(response.status)
        status = ResultStatus.SUCCESS if response_status is HermesExecutionStatus.SUCCESS else ResultStatus.FAILED
        if response_status is HermesExecutionStatus.APPROVAL_REQUIRED:
            status = ResultStatus.PENDING_APPROVAL
        if response_status is HermesExecutionStatus.ERROR or response.errors:
            status = ResultStatus.FAILED
        errors = response.errors
        pending_approvals = response.pending_approvals
        if response_status is HermesExecutionStatus.TIMEOUT:
            errors = ("provider_timeout",)
        elif response_status is HermesExecutionStatus.CANCELLED:
            errors = response.errors or ("provider_cancelled",)
        requested_level = request.generation_settings.reasoning_effort
        if requested_level == "auto":
            requested_level = None
        return ModeResult(
            status=status,
            final_answer=strip_reasoning_blocks(response.answer) or _INCOMPLETE_EXECUTION_MESSAGE,
            mode_id=definition.id,
            mode_version=definition.version,
            changed_files=response.changed_files,
            tool_calls_summary=response.tool_calls_summary,
            tests_summary=response.tests_summary,
            pending_approvals=pending_approvals,
            errors=errors,
            verification_status=response.verification_status,
            receipt=response.receipt,
            action_id=request.action_id,
            reasoning_level=response.reasoning_level or requested_level,
            reasoning_level_status=response.reasoning_level_status,
            reasoning=response.reasoning,
        )

    @staticmethod
    def _execution_request(request: ModeRequest, definition) -> HermesExecutionRequest:
        action = resolve_action(definition.id, request.action_id) if request.action_id is not None else None
        # GenerationSettings already normalized the level (ultra -> max); only the
        # "auto" sentinel means "no explicit level for this turn".
        reasoning_level = request.generation_settings.reasoning_effort
        if reasoning_level == "auto":
            reasoning_level = None
        return HermesExecutionRequest(
            user_input=request.user_input,
            session_id=request.session_id,
            workspace_context=dict(request.workspace_context),
            mode_id=definition.id.value,
            mode_version=definition.version,
            system_prompt_fragment=definition.system_prompt_fragment,
            requested_capabilities=frozenset(
                capability.value
                for capability in _with_mode_guarantees(definition, request.requested_capabilities)
            ),
            plan_context=dict(request.plan_context) if request.plan_context is not None else None,
            action_id=request.action_id,
            action_title=action.title if action is not None else None,
            action_instruction=action.instruction if action is not None else None,
            reasoning_level=reasoning_level,
            task_id=request.session_id,
            generation_settings=request.generation_settings,
            attachments=request.attachments,
        )

    def stream(self, request: ModeRequest):
        definition = self._registry.get(request.mode_id)
        request.validate_against(definition)
        stream = getattr(self._backend, "stream", None)
        if stream is None:
            raise NotImplementedError("streaming is not configured")
        yield from stream(self._execution_request(request, definition))


def _selection_metadata(result: ModeResult) -> dict[str, Any]:
    """Client-visible selection state: the action that ran and how its reasoning level was handled."""
    metadata: dict[str, Any] = {}
    if result.action_id is not None:
        metadata["action_id"] = result.action_id
    if result.reasoning_level is not None:
        metadata["reasoning_level"] = result.reasoning_level
        metadata["reasoning_level_status"] = result.reasoning_level_status
    return metadata


class HermesModelGateway:
    """Expose one Hermes-compatible execution path as Prism's model gateway."""

    def __init__(self, adapter: HermesCompatibilityAdapter, *, workspace_context: dict[str, Any] | None = None) -> None:
        self._adapter = adapter
        self._workspace_context = dict(workspace_context or {})
        self.last_streaming = StreamingMetadata()

    def complete(
        self,
        request: Any,
        *,
        on_delta: Callable[[str], None] | None = None,
        on_agent: Callable[[Any], None] | None = None,
        is_cancelled: Callable[[], bool] | None = None,
        on_reasoning: Callable[[str], None] | None = None,
        on_tool: Callable[[dict[str, Any]], None] | None = None,
    ) -> GatewayResult:
        try:
            mode_id = request.get("mode", "universal")
            attachments = parse_attachment_payloads(request.get("attachments"))
            prism_request = self._adapter.resolve_request(
                mode_id,
                request["input"],
                request.get("workspace_context", self._workspace_context),
                request.get("session_id", "universal-request"),
                requested_capabilities=request.get("requested_capabilities", frozenset()),
                plan_context=request.get("plan_context"),
                mode_version=request.get("mode_version"),
                generation_settings=request.get("generation_settings"),
                attachments=attachments,
                action_id=request.get("action_id"),
            )
            result = self._adapter.execute(
                prism_request,
                on_delta=on_delta,
                on_agent=on_agent,
                is_cancelled=is_cancelled,
                on_reasoning=on_reasoning,
                on_tool=on_tool,
            )
        except AttachmentValidationError as exc:
            return GatewayResult.failure(f"attachment_error:{exc.code}")
        except UnknownActionError:
            return GatewayResult.failure("unknown_action")
        except UnknownModeError:
            # An unknown mode is a request error, never a provider failure.
            return GatewayResult.failure("unknown_mode")
        except ValidationError:
            return GatewayResult.failure("invalid_request")
        except Exception as exc:
            # 0.1.10.60: a bare "provider_error" hid the real cause (a missing
            # key, a rejected route, a refused connection). Keep the exception
            # type and text for the person and put the traceback in the core
            # log; the turn still fails, it just tells the truth about why.
            code = provider_error_code(exc)
            detail = "".join(traceback.format_exception(exc))[
                : _PROVIDER_ERROR_TRACEBACK_LIMIT
            ]
            logger.error("Prism model execution failed: %s\n%s", code, detail)
            _write_provider_error_journal(code, detail)
            return GatewayResult.failure(code)
        if "provider_timeout" in result.errors:
            return GatewayResult.timeout()
        if "user_cancelled" in result.errors:
            return GatewayResult(
                GatewayStatus.CANCELLED,
                text=result.final_answer,
                error="user_cancelled",
                metadata={"cancellation_origin": "user"},
            )
        if "provider_cancelled" in result.errors:
            return GatewayResult(
                GatewayStatus.ERROR,
                error="provider_cancelled",
                metadata={"cancellation_origin": "provider"},
            )
        if result.status is ResultStatus.FAILED:
            return GatewayResult.failure("provider_error")
        selection_metadata = _selection_metadata(result)
        if result.status is ResultStatus.PENDING_APPROVAL:
            return GatewayResult.pending_approval(
                metadata={
                    "execution_backend": "hermes-compatible",
                    "pending_approvals": result.pending_approvals,
                    "receipt": result.receipt,
                    **selection_metadata,
                }
            )
        return GatewayResult.success(
            result.final_answer,
            metadata={
                "execution_backend": "hermes-compatible",
                "reasoning": result.reasoning,
                "side_effects": result.changed_files,
                "tool_calls": result.tool_calls_summary,
                "verification_status": result.verification_status,
                "receipt": result.receipt,
                **selection_metadata,
            },
        )

    def stream(self, request: Any):
        """Yield text only; streaming metadata is retained on the gateway."""
        mode_id = request.get("mode", "universal")
        attachments = parse_attachment_payloads(request.get("attachments"))
        prism_request = self._adapter.resolve_request(
            mode_id,
            request["input"],
            request.get("workspace_context", self._workspace_context),
            request.get("session_id", "universal-request"),
            requested_capabilities=request.get("requested_capabilities", frozenset()),
            plan_context=request.get("plan_context"),
            mode_version=request.get("mode_version"),
            generation_settings=request.get("generation_settings"),
            attachments=attachments,
            action_id=request.get("action_id"),
        )
        count = 0
        try:
            for chunk in self._adapter.stream(prism_request):
                count += 1
                yield str(chunk)
        finally:
            self.last_streaming = StreamingMetadata(streamed=True, chunks=count, completed=True)


def _generation_settings_agent_kwargs(settings: GenerationSettings) -> dict[str, Any]:
    """Translate Prism's validated, optional controls into AIAgent constructor arguments."""
    settings = GenerationSettings.from_mapping(settings)
    kwargs: dict[str, Any] = {}
    if settings.reasoning_effort != "auto":
        # The contract already normalized the level (ultra -> max); this only maps it
        # onto the agent's reasoning_config shape.
        effort = settings.reasoning_effort
        kwargs["reasoning_config"] = (
            {"enabled": False}
            if effort == "off"
            else {"enabled": True, "effort": effort}
        )
    if settings.max_response_tokens is not None:
        kwargs["max_tokens"] = settings.max_response_tokens
    if settings.max_tool_steps is not None:
        kwargs["max_iterations"] = settings.max_tool_steps
    return kwargs


def _route_supports_reasoning_level(agent: Any) -> bool:
    """True when the resolved route can carry an explicit reasoning level.

    Codex Responses and Anthropic Messages map the level onto their native request shape;
    every other route emits reasoning controls only when the agent's provider gate allows it
    (OpenRouter/Nous catalogs, local runtimes, GitHub Models).
    """
    api_mode = str(getattr(agent, "api_mode", "") or "").strip().lower()
    if api_mode in {"codex_responses", "anthropic_messages"}:
        return True
    gate = getattr(agent, "_supports_reasoning_extra_body", None)
    if not callable(gate):
        return False
    try:
        return bool(gate())
    except Exception:
        return False


def _action_display_metadata(request: HermesExecutionRequest) -> dict[str, str] | None:
    """The durable, display-only mark of the action that produced this turn.

    It rides on the persisted user row so history can show which action ran, while the
    provider request keeps only the user's own text.
    """
    if request.action_id is None:
        return None
    mark = {"mode_id": request.mode_id, "action_id": request.action_id}
    if request.action_title:
        mark["action_title"] = request.action_title
    return mark


def _history_mark_kwargs(agent: Any, request: HermesExecutionRequest) -> dict[str, Any]:
    """Turn-mark kwargs, only for a turn API that declares them (older backends do not)."""
    mark = _action_display_metadata(request)
    if mark is None:
        return {}
    try:
        parameters = inspect.signature(agent.run_conversation).parameters
    except (TypeError, ValueError):
        return {}
    if "persist_user_display_kind" not in parameters or "persist_user_display_metadata" not in parameters:
        return {}
    return {"persist_user_display_kind": ACTION_DISPLAY_KIND, "persist_user_display_metadata": mark}


def _supports_conversation_history(agent: Any) -> bool:
    """Whether this run_conversation accepts a restored transcript.

    Real ``AIAgent`` declares ``conversation_history``; lightweight test doubles and
    older compatible backends may not.  Probe instead of passing a keyword that would
    turn an otherwise healthy turn into a TypeError.
    """
    try:
        return "conversation_history" in inspect.signature(agent.run_conversation).parameters
    except (TypeError, ValueError):
        return False


def _apply_reasoning_level(agent: Any, reasoning_level: str | None) -> str:
    """Apply an explicit level, or report it unsupported instead of dropping it silently.

    A route that cannot carry the control would otherwise send a parameter it rejects, so the
    turn runs with reasoning disabled and the caller gets ``unsupported`` back.
    """
    if reasoning_level is None:
        return "not_requested"
    if _route_supports_reasoning_level(agent):
        return "applied"
    try:
        agent.reasoning_config = {"enabled": False}
    except Exception:
        pass
    return "unsupported"


class HermesRuntimeExecutionBackend:
    """Run a no-tools request through Hermes' configured provider resolver and agent."""

    def execute(
        self,
        request: HermesExecutionRequest,
        *,
        on_delta: Callable[[str], None] | None = None,
        on_agent: Callable[[Any], None] | None = None,
        is_cancelled: Callable[[], bool] | None = None,
        on_reasoning: Callable[[str], None] | None = None,
        on_tool: Callable[[dict[str, Any]], None] | None = None,
    ) -> HermesExecutionResponse:
        from hermes_cli.config import load_config
        from hermes_cli.oneshot import _resolve_model_and_provider
        from hermes_cli.runtime_provider import resolve_runtime_provider
        from run_agent import AIAgent

        config = load_config()
        model_selection = request.workspace_context.get("model_selection")
        prism_route = _resolve_prism_model_route(os.environ, selection=model_selection)
        if prism_route is None:
            choice = _resolve_model_and_provider(config, None, None)
        else:
            provider, model = prism_route
            choice = _resolve_model_and_provider(config, model, provider)
        runtime = resolve_runtime_provider(requested=choice.provider, target_model=choice.model or None)
        has_approval = _has_live_approval_route(request)
        has_workspace_root = bool(request.workspace_context.get("workspace_root"))
        needs_filesystem = bool(
            frozenset(request.requested_capabilities) & _FILESYSTEM_CAPABILITIES
        )
        # The gateway opens the session's own state.db for this turn. Passing it
        # into AIAgent is what makes the transcript (and per-call token usage)
        # durable: without it the agent runs persistence-disabled and both
        # `sessions`/`messages` and `session_model_usage` stay empty.
        session_db = request.workspace_context.get("_session_db")
        # Convert string capabilities to Capability enum
        cap_enums = frozenset(Capability(c) for c in request.requested_capabilities)
        enabled_toolsets = _capabilities_to_toolsets(cap_enums, has_approval, has_workspace_root)
        # Chat memory is a Prism-level feature, not a per-turn capability. Without
        # "memory" in the toolset the provider is still loaded, but its system-prompt
        # block and the chat_memory tool are gated away — memory then silently never
        # records anything the model cannot see.
        if "memory" not in enabled_toolsets:
            enabled_toolsets = [*enabled_toolsets, "memory"]
        agent_kwargs = _generation_settings_agent_kwargs(request.generation_settings)
        system_instruction = _compose_system_instruction(
            request.system_prompt_fragment, request.action_instruction
        )
        if needs_filesystem and not has_workspace_root:
            system_instruction = _compose_system_instruction(system_instruction, _NO_WORKSPACE_NOTE)
        if system_instruction:
            # Mode and action instructions stay a system-level control; the user's
            # message is never rewritten, and an empty fragment keeps the old shape.
            agent_kwargs["ephemeral_system_prompt"] = system_instruction
        # Reasoning and tool lifecycle get their own callbacks. ``stream_callback``
        # below receives answer text only; this is the single place that can put
        # reasoning into a channel, and it is never the answer channel.
        reasoning_parts: list[str] = []
        if on_reasoning is not None:
            def _reasoning_chunk(text: str) -> None:
                if isinstance(text, str) and text:
                    reasoning_parts.append(text)
                    on_reasoning(text)

            agent_kwargs["reasoning_callback"] = _reasoning_chunk
        if on_tool is not None:
            def _tool_started(tool_call_id: Any, name: Any, arguments: Any) -> None:
                on_tool({
                    "phase": "start",
                    "tool_call_id": str(tool_call_id or ""),
                    "name": str(name or "tool"),
                    "arguments": arguments,
                })

            def _tool_completed(tool_call_id: Any, name: Any, arguments: Any, result: Any) -> None:
                event = {
                    "phase": "complete",
                    "tool_call_id": str(tool_call_id or ""),
                    "name": str(name or "tool"),
                    "arguments": arguments,
                    "result": result,
                }
                is_error, error_text = classify_tool_result(result)
                if is_error:
                    event["is_error"] = True
                    if error_text:
                        event["error"] = error_text
                on_tool(event)

            agent_kwargs["tool_start_callback"] = _tool_started
            agent_kwargs["tool_complete_callback"] = _tool_completed
        agent = AIAgent(
            api_key=runtime.get("api_key"),
            base_url=runtime.get("base_url"),
            provider=runtime.get("provider"),
            requested_provider=runtime.get("requested_provider"),
            api_mode=runtime.get("api_mode"),
            model=choice.model,
            enabled_toolsets=enabled_toolsets,
            quiet_mode=True,
            platform="prism",
            session_id=request.session_id,
            session_db=session_db,
            skip_context_files=True,
            # Prism keeps its own files out of the prompt, but chat memory must run:
            # every turn is a fresh agent here, so skipping memory means no recall and
            # no persistence at all (0.1.8.1 shipped that way by mistake).
            skip_memory=False,
            save_trajectories=False,
            **agent_kwargs,
        )
        # One AIAgent is built per Prism turn and closed in the finally block.
        # Closing must not end the durable session row after every message — the
        # user is still in the same chat and will send another turn.
        setattr(agent, "_end_session_on_close", False)
        model_tool_names = sorted(getattr(agent, "valid_tool_names", None) or ())
        _log_model_tool_catalog(
            request,
            enabled_toolsets,
            cap_enums,
            has_approval=has_approval,
            has_workspace_root=has_workspace_root,
            tool_names=model_tool_names,
        )
        # Delegated children resolve terminal/write policy from this flag and
        # use the hint to name the workspace in their system prompt.
        setattr(agent, "_prism_terminal_granted", "prism_terminal" in enabled_toolsets)
        if has_workspace_root:
            setattr(agent, "_prism_workspace_root", str(request.workspace_context["workspace_root"]))
        reasoning_level_status = _apply_reasoning_level(agent, request.reasoning_level)
        task_id = request.task_id or request.action_id or request.session_id
        session_context = None
        session_context_tokens = None
        workspace_scope_registered = False
        try:
            from gateway import session_context
            session_context_tokens = session_context.set_session_vars(
                platform="prism",
                session_key=request.session_id,
                ui_session_id=request.workspace_context.get("gateway_runtime_session_id", ""),
            )
            if has_workspace_root:
                from tools.prism_workspace import register_workspace_scope
                register_workspace_scope(task_id, request.workspace_context["workspace_root"])
                workspace_scope_registered = True
            if on_agent is not None:
                on_agent(agent)
            if is_cancelled is not None and is_cancelled():
                return HermesExecutionResponse(
                    answer="Execution cancelled.",
                    status=HermesExecutionStatus.CANCELLED,
                    errors=("user_cancelled",),
                    reasoning_level=request.reasoning_level,
                    reasoning_level_status=reasoning_level_status,
                )
            run_kwargs: dict[str, Any] = {"stream_callback": on_delta, "task_id": task_id}
            # Prism builds a fresh AIAgent for every turn: without the durable
            # transcript the provider sees only the newest message and the model
            # treats the rest of the visible chat as a previous conversation.
            if _supports_conversation_history(agent):
                run_kwargs["conversation_history"] = _without_replayed_prompt(
                    _load_persisted_conversation(session_db, request.session_id),
                    request.user_input,
                )
            # The action travels as a display-only mark on the persisted turn: Hermes strips
            # display_* from every provider request, so the instruction is never replayed.
            run_kwargs.update(_history_mark_kwargs(agent, request))
            result = agent.run_conversation(
                build_provider_content(request.user_input, request.attachments),
                **run_kwargs,
            )
            user_cancelled = is_cancelled is not None and is_cancelled()
            provider_interrupted = bool(result.get("interrupted"))
            last_reasoning = result.get("last_reasoning")
            reasoning = "".join(reasoning_parts) or (
                last_reasoning.strip() if isinstance(last_reasoning, str) else ""
            )
            raw_answer = str(result.get("final_response") or "")
            # A reasoning-only clean stop is promoted by Hermes into
            # ``final_response`` for other surfaces. Prism keeps the answer
            # channel clean: that text belongs to ``reasoning`` only.
            answer = strip_reasoning_blocks(raw_answer)
            if reasoning and answer.strip() and answer.strip() == reasoning.strip():
                answer = ""
            return HermesExecutionResponse(
                answer=answer,
                status=(
                    HermesExecutionStatus.CANCELLED
                    if user_cancelled or provider_interrupted
                    else HermesExecutionStatus.SUCCESS
                ),
                errors=(
                    ("user_cancelled",)
                    if user_cancelled
                    else (("provider_cancelled",) if provider_interrupted else ())
                ),
                verification_status="not_applicable",
                tool_calls_summary=(),
                reasoning_level=request.reasoning_level,
                reasoning_level_status=reasoning_level_status,
                reasoning=reasoning,
            )
        finally:
            try:
                if workspace_scope_registered:
                    from tools.prism_workspace import clear_workspace_scope
                    clear_workspace_scope(task_id)
            finally:
                try:
                    if session_context_tokens is not None and session_context is not None:
                        session_context.clear_session_vars(session_context_tokens)
                finally:
                    agent.close()


def create_hermes_execution_backend(runtime: str, *, fake_backend=None):
    """Select a backend explicitly; credentials remain runtime-owned."""
    if runtime == "fake":
        if fake_backend is None:
            raise ValueError("fake runtime requires an injected backend")
        return fake_backend
    if runtime == "live":
        return HermesRuntimeExecutionBackend()
    raise ValueError("unknown runtime; choose an explicit runtime: fake or live")


__all__ = [
    "ACTION_DISPLAY_KIND",
    "HermesCompatibilityAdapter",
    "HermesExecutionBackend",
    "HermesExecutionRequest",
    "HermesExecutionResponse",
    "HermesExecutionStatus",
    "HermesModelGateway",
    "HermesRuntimeExecutionBackend",
    "create_hermes_execution_backend",
    "strip_reasoning_blocks",
]
