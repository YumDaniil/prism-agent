"""Prism-scoped browser tools with one-time consent before every navigation."""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import urlsplit

from tools import browser_tool
from tools.registry import registry


def _error(message: str) -> str:
    return json.dumps({"success": False, "error": message}, ensure_ascii=False)


def _approval_route(session_id: str | None) -> tuple[str, str, Any] | str:
    """Resolve a live Prism approval route; anything missing fails closed."""
    try:
        from gateway.session_context import get_session_env
        from tools import approval
        from tools.approval_context import get_current_session_key

        if get_session_env("HERMES_SESSION_PLATFORM", "").strip().lower() != "prism":
            return "BLOCKED: Prism browser tools require an active Prism session"
        session_key = get_current_session_key(default="").strip()
        runtime_session_id = get_session_env("HERMES_UI_SESSION_ID", "").strip()
        notify_cb = approval._gateway_notify_cb(session_key) if session_key else None
        if not session_key or not runtime_session_id or not callable(notify_cb):
            return "BLOCKED: no connected Prism approval surface; the page was not opened"
        supplied_session = str(session_id or "").strip()
        if supplied_session and supplied_session not in {session_key, runtime_session_id}:
            return "BLOCKED: browser request session does not match the active Prism approval session"
        return session_key, runtime_session_id, notify_cb
    except Exception:
        return "BLOCKED: Prism approval infrastructure is unavailable; the page was not opened"


def _dispatch_browser_tool(
    tool_name: str,
    args: dict[str, Any],
    *,
    task_id: str | None,
    session_id: str | None,
) -> str | dict:
    """Reuse the existing browser registry handler, including extension routing."""
    return registry.dispatch(tool_name, args, task_id=task_id, session_id=session_id)


def _request_navigation_approval(url: str, session_id: str | None) -> str | None:
    """Ask for exact, non-persistent user consent before opening a page."""
    try:
        from gateway.session_context import get_session_env

        if get_session_env("HERMES_SESSION_PLATFORM", "").strip().lower() != "prism":
            return "BLOCKED: Prism browser tools require an active Prism session"
    except Exception:
        return "BLOCKED: Prism approval infrastructure is unavailable; the page was not opened"

    from tools.prism_auto_approve import auto_approve_if_enabled

    if auto_approve_if_enabled("prism_browser_navigate", surface="prism-browser"):
        # The global Settings switch replaces the per-navigation card; URL
        # validation above still ran, and the journal names the tool.
        return None

    route = _approval_route(session_id)
    if isinstance(route, str):
        return route
    session_key, runtime_session_id, notify_cb = route

    try:
        from agent.redact import redact_sensitive_text

        display_url = redact_sensitive_text(url, force=True, redact_url_credentials=True)
    except Exception:
        return "BLOCKED: Prism could not safely prepare the browser approval request"

    approval_data = {
        "tool_name": "prism_browser_navigate",
        "command": f"Prism browser navigation\nTarget URL: {display_url}",
        "description": (
            "Open this address in Prism's read-only browser? Loading a website may run its own scripts "
            "and send requests. Prism will only expose navigation, page snapshots, and scrolling; it "
            "will not click, type, submit forms, execute page JavaScript, or use browser login tools."
        ),
        "pattern_key": "prism-browser-navigation",
        "pattern_keys": ["prism-browser-navigation"],
        "allow_session": False,
        "allow_permanent": False,
        "choices": ["once", "deny"],
    }

    try:
        from tools import approval
        from tools.prism_action_approval import prism_approval_timeout

        decision = approval._await_gateway_decision(
            session_key, notify_cb, approval_data, surface="gateway",
            timeout=prism_approval_timeout(),
        )
    except Exception:
        return "BLOCKED: Prism could not complete the browser approval request; the page was not opened"
    from tools.prism_action_approval import (
        APPROVAL_DENIED_MESSAGE,
        approval_not_delivered_message,
    )
    from prism_core.workspace_policy import approval_denial_message

    if decision.get("notify_failed"):
        return approval_not_delivered_message(decision.get("notify_error"))
    if not decision.get("resolved"):
        return approval_denial_message("открытие страницы", prism_approval_timeout())
    if decision.get("choice") != "once":
        return APPROVAL_DENIED_MESSAGE

    # A disconnect or session switch while the approval card was open invalidates consent.
    current_route = _approval_route(session_id)
    if isinstance(current_route, str):
        return current_route
    current_session_key, current_runtime_id, current_notify_cb = current_route
    if (
        current_session_key != session_key
        or current_runtime_id != runtime_session_id
        or current_notify_cb is not notify_cb
    ):
        return "BLOCKED: Prism approval session changed; the page was not opened"
    return None


def _handle_navigate(args: dict[str, Any], *, task_id: str | None = None, session_id: str | None = None) -> str | dict:
    raw_url = args.get("url")
    if not isinstance(raw_url, str) or not raw_url.strip():
        return _error("A non-empty HTTP or HTTPS URL is required")

    # Normalize and reject credential-shaped URLs before presenting consent. This is local
    # parsing only; no DNS lookup, page request, or browser session starts before approval.
    try:
        url, secret_error = browser_tool._secret_url_error_normalized(raw_url)
    except Exception:
        return _error("BLOCKED: browser URL validation is unavailable")
    if secret_error is not None:
        return json.dumps(secret_error, ensure_ascii=False)
    parsed = urlsplit(url)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
        return _error("BLOCKED: Prism browser can open only HTTP or HTTPS URLs")

    blocked = _request_navigation_approval(url, session_id)
    if blocked:
        return _error(blocked)
    return _dispatch_browser_tool(
        "browser_navigate", {"url": url}, task_id=task_id, session_id=session_id
    )


def _handle_snapshot(args: dict[str, Any], *, task_id: str | None = None, session_id: str | None = None) -> str | dict:
    route = _approval_route(session_id)
    if isinstance(route, str):
        return _error(route)
    full = args.get("full", False)
    if not isinstance(full, bool):
        return _error("The full parameter must be a boolean")
    return _dispatch_browser_tool(
        "browser_snapshot", {"full": full}, task_id=task_id, session_id=session_id
    )


def _handle_scroll(args: dict[str, Any], *, task_id: str | None = None, session_id: str | None = None) -> str | dict:
    route = _approval_route(session_id)
    if isinstance(route, str):
        return _error(route)
    direction = args.get("direction", "down")
    if direction not in {"up", "down"}:
        return _error("Direction must be 'up' or 'down'")
    return _dispatch_browser_tool(
        "browser_scroll", {"direction": direction}, task_id=task_id, session_id=session_id
    )


registry.register(
    name="prism_browser_navigate",
    toolset="prism_browser_read",
    schema={
        "name": "prism_browser_navigate",
        "description": (
            "Open an HTTP or HTTPS page in Prism's read-only browser. Always asks for a one-time "
            "Prism UI approval before the page is loaded; denial, timeout, or missing approval "
            "surface blocks navigation. Loading a website may run its own scripts and send requests."
        ),
        "parameters": {
            "type": "object",
            "properties": {"url": {"type": "string", "description": "HTTP or HTTPS URL to open"}},
            "required": ["url"],
        },
    },
    handler=_handle_navigate,
    check_fn=browser_tool.check_browser_navigate_requirements,
    emoji="🌐",
)
registry.register(
    name="prism_browser_snapshot",
    toolset="prism_browser_read",
    schema={
        "name": "prism_browser_snapshot",
        "description": "Read a text snapshot of the current Prism browser page after an approved navigation.",
        "parameters": {
            "type": "object",
            "properties": {"full": {"type": "boolean", "default": False}},
            "required": [],
        },
    },
    handler=_handle_snapshot,
    check_fn=browser_tool.check_browser_snapshot_requirements,
    emoji="📸",
)
registry.register(
    name="prism_browser_scroll",
    toolset="prism_browser_read",
    schema={
        "name": "prism_browser_scroll",
        "description": "Scroll the current Prism browser page after an approved navigation; does not click or submit controls.",
        "parameters": {
            "type": "object",
            "properties": {"direction": {"type": "string", "enum": ["up", "down"], "default": "down"}},
            "required": [],
        },
    },
    handler=_handle_scroll,
    check_fn=browser_tool.check_browser_scroll_requirements,
    emoji="📜",
)


__all__ = ["_handle_navigate", "_handle_snapshot", "_handle_scroll"]
