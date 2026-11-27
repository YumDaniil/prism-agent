"""One-time, fail-closed approval for Prism tool actions with side effects."""

from __future__ import annotations

import json
import os
from typing import Any

# A confirmation that never reaches the window (or is never answered) must not
# park the agent thread for the generic 300 s approvals.timeout. Prism's prompt
# is inline in the chat, so three minutes is enough to decide; the value is
# clamped by the configured approvals.timeout and can be overridden for
# diagnostics.
_DEFAULT_PRISM_APPROVAL_TIMEOUT = 180.0
_MAX_PRISM_APPROVAL_TIMEOUT = 300.0

# Fixed model-facing outcomes.  Each one names what happened and whether
# anything changed, so the model cannot turn a cancelled action into a success
# report or retry a denied one.
APPROVAL_DENIED_MESSAGE = "Пользователь запретил действие"

# Audit vocabulary for the ``approval`` field next to ``approved`` /
# ``auto_approved``.  The two booleans alone cannot tell a person pressing
# "once" apart from a command the policy proved read-only, so every answer
# names how the decision was reached:
#
# * ``read_only``  — no card was required; the command cannot change state.
# * ``auto``       — the owner's global switch skipped the card (journaled).
#                    For an irreversible action (deletion, ``rm -rf`` and
#                    peers, a process kill, a git rollback) this is used only
#                    when the separate, off-by-default full-auto switch is also
#                    on; with just the master switch those calls can only report
#                    ``user_once`` or ``denied``.
# * ``user_once``  — a person pressed "once" on the inline card.
# * ``denied``     — no approval happened, so the action did not run.
#
# ``auto`` says only "no card"; the companion fields ``approval_source`` and
# ``approval_reason`` (0.1.7.4) say *who* skipped it:
# ``user_setting`` (the owner's switch), ``test_mode`` (a harness), or
# ``policy`` (a rule that needs no confirmation).  See
# :mod:`tools.prism_auto_approve` for the canonical labels and wording.
APPROVAL_SOURCE_READ_ONLY = "read_only"
APPROVAL_SOURCE_AUTO = "auto"
APPROVAL_SOURCE_USER = "user_once"
APPROVAL_SOURCE_DENIED = "denied"


class PrismApprovalOutcome(tuple):
    """``(blocking_error, auto_approved)`` plus the audit of the decision.

    It unpacks exactly like the old two-tuple, so every existing caller keeps
    working.  ``approval_source`` / ``approval_reason`` are extra attributes for
    result builders: for a card-free allow they name ``user_setting``,
    ``test_mode`` or ``policy`` (with a Russian sentence); for a card, a
    refusal or a timeout they stay ``None`` because nothing was automatic.
    """

    approval_source: str | None
    approval_reason: str | None

    def __new__(
        cls,
        error: str | None,
        auto_approved: bool,
        *,
        source: str | None = None,
        reason: str | None = None,
    ) -> "PrismApprovalOutcome":
        instance = super().__new__(cls, (error, bool(auto_approved)))
        instance.approval_source = source
        instance.approval_reason = reason
        return instance

    def as_result_fields(self) -> dict[str, str]:
        """``approval_source`` / ``approval_reason`` for a tool answer."""
        if not self[1] or self.approval_source is None:
            return {}
        fields = {"approval_source": self.approval_source}
        if self.approval_reason:
            fields["approval_reason"] = self.approval_reason
        return fields


def mutation_approval_fields(tool_name: str, *, irreversible: bool = False) -> dict[str, Any]:
    """The audit fields every completed mutating file/skill tool returns.

    One shape for every write path: ``approval`` is ``"auto"`` only when the
    recorded card-free decision allowed this exact tool, otherwise a person
    pressed "once" on the card.  ``approval_source``/``approval_reason`` come
    from the canonical helpers in :mod:`tools.prism_auto_approve`; this function
    only composes them and adds ``read_only: false``, so no tool re-implements
    the source vocabulary.

    Irreversible mutations (``delete_file``) use
    :func:`irreversible_approval_fields` because they also consult the second,
    off-by-default switch.  Reversible writes use
    :func:`auto_approval_result_fields` so their reason never claims a
    full-auto approval of irreversible actions.
    """
    from tools.prism_auto_approve import (
        APPROVAL_REASON_POLICY,
        APPROVAL_SOURCE_POLICY,
        auto_approval_result_fields,
        irreversible_approval_fields,
    )

    if irreversible:
        fields = irreversible_approval_fields(tool_name)
        # ``irreversible_approval_fields`` names the owner's setting for every
        # allow; the recorded decision still distinguishes a real owner switch
        # from a test/preview harness, so the canonical helper wins when it has
        # an allow for this exact tool.
        auto_fields = auto_approval_result_fields(tool_name)
        if fields["approval"] == "auto" and auto_fields:
            fields["approval_source"] = auto_fields["approval_source"]
            fields["approval_reason"] = auto_fields.get(
                "approval_reason", fields["approval_reason"]
            )
    else:
        auto_fields = auto_approval_result_fields(tool_name)
        if auto_fields:
            fields = {
                "approval": "auto",
                "approval_source": auto_fields["approval_source"],
                "approval_reason": auto_fields.get("approval_reason", APPROVAL_REASON_POLICY),
            }
        else:
            fields = {
                "approval": "user_once",
                "approval_source": APPROVAL_SOURCE_POLICY,
                "approval_reason": APPROVAL_REASON_POLICY,
            }
    return {**fields, "read_only": False}


def read_only_result_fields() -> dict[str, bool]:
    """The audit fields for a read-only file tool: no approval was involved."""
    return {"read_only": True}


def approval_not_delivered_message(reason: str | None = None) -> str:
    """Outcome when the confirmation never reached the Prism window."""
    detail = str(reason or "").strip().rstrip(".") or "неизвестная причина"
    return f"Подтверждение не доставлено: {detail}. Действие не выполнено"


def prism_approval_timeout() -> float:
    """Confirmation window for one Prism action, in seconds."""
    raw = (os.environ.get("PRISM_APPROVAL_TIMEOUT_SECONDS") or "").strip()
    try:
        value = float(raw) if raw else _DEFAULT_PRISM_APPROVAL_TIMEOUT
    except ValueError:
        value = _DEFAULT_PRISM_APPROVAL_TIMEOUT
    if not (value > 0):
        value = _DEFAULT_PRISM_APPROVAL_TIMEOUT
    return min(value, _MAX_PRISM_APPROVAL_TIMEOUT)


def _timed_out_message(noun: str) -> str:
    from prism_core.workspace_policy import approval_denial_message

    return approval_denial_message(noun, prism_approval_timeout())


def live_prism_approval_surface_error(runtime_session_id: str | None) -> str | None:
    """Return a fast, clear refusal when this Prism window is gone.

    A registered notify callback is not proof that somebody can see the prompt:
    a closed desktop window leaves the queue callback in place, so the tool
    would otherwise wait the full confirmation window before denying.  The
    gateway knows whether the runtime session still has a live transport; only
    that check turns "no window" into an immediate answer.  When the runtime id
    is unknown (CLI/TUI or a focused unit test), this helper stays out of the
    way and the normal notify path reports its own failure.

    A stale session record is not a closed window: after a reconnect the
    record can still point at the old socket while the client that issued this
    call is alive.  Treat the bound request transport, or any connected peer,
    as a live surface — the notify path makes the authoritative decision.
    """
    runtime_id = str(runtime_session_id or "").strip()
    if not runtime_id:
        return None
    try:
        from tui_gateway import server as gateway_server

        sessions = getattr(gateway_server, "_sessions", None)
        if not isinstance(sessions, dict):
            return None
        session = sessions.get(runtime_id)
        if session is None:
            return None
        # ``None``/missing means the test double or an older record did not carry
        # a transport object; the notify path still makes the authoritative
        # delivery decision there.  A real closed window has a transport object
        # marked dead, which is what this pre-check exists to catch.
        if session.get("transport") is None:
            return None
        has_live = getattr(gateway_server, "_session_has_live_transport", None)
        is_live_peer = getattr(gateway_server, "_transport_is_live_peer", None)
        if callable(has_live) and has_live(session):
            return None
        try:
            from tui_gateway.transport import current_transport

            transport = current_transport()
            if transport is not None and callable(is_live_peer) and is_live_peer(transport):
                return None
        except Exception:
            pass
        connected = getattr(gateway_server, "_live_transports", None)
        if isinstance(connected, (set, list, tuple)) and callable(is_live_peer):
            lock = getattr(gateway_server, "_live_transports_lock", None) or _NullLock()
            with lock:
                if any(is_live_peer(peer) for peer in list(connected)):
                    return None
    except Exception:
        return None
    return approval_not_delivered_message("окно Prism не подключено к подтверждениям")


class _NullLock:
    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False


def _approval_route(session_id: str | None) -> tuple[str, str, Any] | str:
    try:
        from gateway.session_context import get_session_env
        from tools import approval
        from tools.approval_context import get_current_session_key

        if get_session_env("HERMES_SESSION_PLATFORM", "").strip().lower() != "prism":
            return "BLOCKED: this action requires an active Prism session"
        session_key = get_current_session_key(default="").strip()
        runtime_id = get_session_env("HERMES_UI_SESSION_ID", "").strip()
        notify = approval._gateway_notify_cb(session_key) if session_key else None
        if not session_key or not runtime_id or not callable(notify):
            return approval_not_delivered_message("окно Prism не подключено к подтверждениям")
        if (surface_error := live_prism_approval_surface_error(runtime_id)) is not None:
            return surface_error
        supplied = str(session_id or "").strip()
        if supplied and supplied not in {session_key, runtime_id}:
            # A delegated child carries its own AIAgent session id while the
            # approval queue/UI stay on the parent turn's key. Accept that id
            # only when delegation shared the parent's exact notify callback;
            # the decision is still queued under the parent key so the UI's
            # resolve_gateway_approval(parent_key) reaches this wait.
            if approval._gateway_notify_cb(supplied) is not notify:
                return "BLOCKED: action session does not match the active Prism approval session"
        return session_key, runtime_id, notify
    except Exception:
        return "BLOCKED: Prism approval infrastructure is unavailable; the action was not run"


def _redacted_preview(arguments: dict[str, Any]) -> str | None:
    try:
        from agent.redact import redact_sensitive_text

        serialized = json.dumps(arguments, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        preview = redact_sensitive_text(serialized, force=True, redact_url_credentials=True)
        return preview if isinstance(preview, str) else None
    except Exception:
        return None


def inherit_prism_approval(parent_session_id: str | None, child_session_id: str | None) -> bool:
    """Let a delegated child reuse its parent turn's live Prism approval route.

    The gateway registers a notify callback under the parent turn's session key.
    ``delegate_task`` runs the child under its own session id, so the child's
    approval-gated tools found no notifier and failed closed ("no live Prism
    approval surface"). Sharing the parent's callback keeps every child action
    on the SAME UI approval surface and still requires a per-call decision.
    """
    parent_key = str(parent_session_id or "").strip()
    child_key = str(child_session_id or "").strip()
    if not parent_key or not child_key or parent_key == child_key:
        return False
    try:
        from tools import approval

        callback = approval._gateway_notify_cb(parent_key)
        if not callable(callback):
            return False
        if approval._gateway_notify_cb(child_key) is callback:
            return True
        approval.register_gateway_notify(child_key, callback)
        return True
    except Exception:
        return False


def clear_inherited_prism_approval(child_session_id: str | None, parent_session_id: str | None) -> None:
    """Remove only a child's shared route; the parent's own callback stays registered."""
    parent_key = str(parent_session_id or "").strip()
    child_key = str(child_session_id or "").strip()
    if not parent_key or not child_key or parent_key == child_key:
        return
    try:
        from tools import approval

        # Child session ids are unique to this delegation; dropping the entry is
        # safe even if the parent route was already unregistered (otherwise the
        # stale callback would outlive the child).
        approval.unregister_gateway_notify(child_key)
    except Exception:
        return


def _prism_session_active() -> bool:
    """True only inside a Prism turn; the global switch never widens that scope."""
    try:
        from gateway.session_context import get_session_env

        return get_session_env("HERMES_SESSION_PLATFORM", "").strip().lower() == "prism"
    except Exception:
        return False


def request_prism_action_approval(
    tool_name: str,
    arguments: dict[str, Any],
    *,
    session_id: str | None = None,
    description: str | None = None,
    subject: str | None = None,
) -> str | None:
    """Return a blocking error unless the active Prism UI approved this exact call once."""
    error, _auto_approved = request_prism_action_approval_outcome(
        tool_name,
        arguments,
        session_id=session_id,
        description=description,
        subject=subject,
    )
    return error


def request_prism_action_approval_outcome(
    tool_name: str,
    arguments: dict[str, Any],
    *,
    session_id: str | None = None,
    description: str | None = None,
    subject: str | None = None,
) -> PrismApprovalOutcome:
    """Return ``(blocking_error, auto_approved)`` for this exact call once.

    ``auto_approved`` distinguishes a bypass without a card from a person
    pressing "once": both produce no error, but only the global switch (or a
    policy that needs no confirmation at all) skips the card, and a tool result
    that says so cannot be misread as a classifier bug.  Callers that only need
    the verdict keep using :func:`request_prism_action_approval`.

    The returned :class:`PrismApprovalOutcome` still unpacks as the two-tuple
    above; it additionally names *why* a card was skipped
    (``user_setting`` / ``test_mode`` / ``policy`` plus a Russian sentence), so
    a tool answer can show the source instead of a bare ``auto``.
    """
    from tools.prism_auto_approve import (
        auto_approve_if_enabled,
        auto_approval_result_fields,
        clear_auto_approval_decision,
        record_card_approval,
    )

    # A decision from an earlier call must not label this one.  Every path
    # below records its own outcome, including a refusal.
    clear_auto_approval_decision()
    if not _prism_session_active():
        return PrismApprovalOutcome(
            "BLOCKED: this action requires an active Prism session", False
        )
    if auto_approve_if_enabled(tool_name, surface="prism-action", arguments=arguments):
        # The owner explicitly disabled confirmations in Settings: the action
        # proceeds without a card, and the journal names this exact tool.
        # Irreversible calls reach this branch only with the second switch on.
        fields = auto_approval_result_fields(tool_name)
        return PrismApprovalOutcome(
            None,
            True,
            source=fields.get("approval_source"),
            reason=fields.get("approval_reason"),
        )
    route = _approval_route(session_id)
    if isinstance(route, str):
        return PrismApprovalOutcome(route, False)
    session_key, runtime_id, notify = route

    preview = _redacted_preview(arguments)
    if preview is None:
        return PrismApprovalOutcome(
            "BLOCKED: Prism could not safely prepare the approval preview; the action was not run",
            False,
        )
    if len(preview) > 6000:
        return PrismApprovalOutcome(
            "BLOCKED: approval preview is too large; narrow the action so the complete preview can be reviewed",
            False,
        )

    subject_line = f"\nSubject: {subject}" if subject else ""
    approval_data = {
        "tool_name": tool_name,
        "command": f"Prism action: {tool_name}{subject_line}\nRedacted arguments: {preview}",
        "description": description or (
            "This call may change external or scheduled state. Review the exact redacted tool arguments "
            "before approving once. Prism will not remember this approval."
        ),
        "pattern_key": "prism-action-once",
        "pattern_keys": ["prism-action-once"],
        "allow_session": False,
        "allow_permanent": False,
        "choices": ["once", "deny"],
    }
    try:
        from tools import approval

        decision = approval.await_gateway_decision(
            session_key, notify, approval_data, surface="gateway",
            timeout=prism_approval_timeout(),
        )
    except Exception:
        return PrismApprovalOutcome(
            "BLOCKED: Prism could not complete the approval request; the action was not run",
            False,
        )
    if decision.get("notify_failed"):
        return PrismApprovalOutcome(
            approval_not_delivered_message(decision.get("notify_error")), False
        )
    if not decision.get("resolved"):
        return PrismApprovalOutcome(_timed_out_message(subject or "действие"), False)
    if decision.get("choice") != "once":
        return PrismApprovalOutcome(APPROVAL_DENIED_MESSAGE, False)

    current = _approval_route(session_id)
    if isinstance(current, str):
        return PrismApprovalOutcome(current, False)
    current_key, current_runtime, current_notify = current
    if current_key != session_key or current_runtime != runtime_id or current_notify is not notify:
        return PrismApprovalOutcome(
            "BLOCKED: the Prism approval session changed; the action was not run", False
        )
    # A real card decided this call.  Recording it keeps a later
    # ``irreversible_approval_source()`` from reading a stale automatic allow
    # and calling a person's "once" an automatic approval.
    record_card_approval(tool_name)
    return PrismApprovalOutcome(None, False)
