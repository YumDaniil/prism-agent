"""Prism adapter for cron scheduling, with per-mutation one-time approval."""

from __future__ import annotations

import copy
import json

from gateway.session_context import get_session_env
from tools import cronjob_tools
from tools.prism_action_approval import request_prism_action_approval
from tools.registry import registry


def _is_prism_session() -> bool:
    try:
        return get_session_env("HERMES_SESSION_PLATFORM", "").strip().lower() == "prism"
    except Exception:
        return False


def _dispatch_cronjob(args: dict, *, task_id: str | None = None, session_id: str | None = None):
    return registry.dispatch("cronjob_manage", args, task_id=task_id, session_id=session_id)


def _handle_prism_schedule(
    args: dict,
    *,
    task_id: str | None = None,
    session_id: str | None = None,
) -> str:
    if not _is_prism_session():
        return json.dumps({"success": False, "error": "BLOCKED: schedule tools require an active Prism session"})
    action = str(args.get("action") or "").strip().lower()
    if action != "list":
        blocked = request_prism_action_approval(
            "prism_cronjob_manage",
            args,
            session_id=session_id,
            description=(
                "This schedule operation may create, update, run, pause, resume, resnap, or remove an autonomous job. "
                "Review the exact redacted parameters before approving this operation once."
            ),
        )
        if blocked:
            return json.dumps({"success": False, "error": blocked}, ensure_ascii=False)
    result = _dispatch_cronjob(args, task_id=task_id, session_id=session_id)
    return result if isinstance(result, str) else json.dumps(result, ensure_ascii=False)


_SCHEMA = copy.deepcopy(cronjob_tools.CRONJOB_SCHEMA)
_SCHEMA["name"] = "prism_cronjob_manage"
_SCHEMA["description"] = (
    "Prism's scheduled-task tool. Listing is read-only. Every other action requires an exact, redacted, "
    "one-time approval in the Prism UI before the inherited scheduler is called. "
    + str(cronjob_tools.CRONJOB_SCHEMA.get("description") or "")
)

registry.register(
    name="prism_cronjob_manage",
    toolset="prism_schedule",
    schema=_SCHEMA,
    handler=lambda args, **kw: _handle_prism_schedule(
        args, task_id=kw.get("task_id"), session_id=kw.get("session_id")
    ),
    check_fn=cronjob_tools.check_cronjob_requirements,
    emoji="⏰",
    dynamic_schema_overrides=cronjob_tools._cronjob_schema_overrides,
)
