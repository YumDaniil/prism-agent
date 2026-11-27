"""Fail-closed consent tests for Prism's read-only browser adapter."""

from contextlib import contextmanager
import json

import pytest


@contextmanager
def _prism_approval_session(
    session_key="browser-stored-session", *, decision=None, notify_raises=False, events=None
):
    from gateway import session_context
    from tools import approval
    from tools.approval_context import reset_current_session_key, set_current_session_key

    runtime_id = "browser-runtime-session"
    notify_payloads = []

    def notify(payload):
        notify_payloads.append(dict(payload))
        if events is not None:
            events.append("approval")
        if notify_raises:
            raise RuntimeError("approval surface unavailable")
        if decision is not None:
            approval.resolve_gateway_approval(
                session_key, decision, request_id=payload.get("request_id")
            )

    approval.register_gateway_notify(session_key, notify)
    platform_token = session_context._SESSION_PLATFORM.set("prism")
    key_token = session_context._SESSION_KEY.set(session_key)
    ui_token = session_context._SESSION_UI_SESSION_ID.set(runtime_id)
    approval_token = set_current_session_key(session_key)
    try:
        yield session_key, runtime_id, notify_payloads
    finally:
        reset_current_session_key(approval_token)
        session_context._SESSION_UI_SESSION_ID.reset(ui_token)
        session_context._SESSION_KEY.reset(key_token)
        session_context._SESSION_PLATFORM.reset(platform_token)
        approval.unregister_gateway_notify(session_key)


def test_browser_capability_is_approval_gated_and_exposes_only_prism_read_tools():
    from prism_core.adapters.hermes_compat import _capabilities_to_toolsets
    from prism_core.contracts import AccessDecision, Capability
    from prism_modes.registry import PRODUCTION_MODE_REGISTRY
    from tools import prism_browser_tools as _prism_browser_tools  # noqa: F401
    from toolsets import resolve_toolset

    definition = PRODUCTION_MODE_REGISTRY.get("research")
    assert Capability.BROWSER in definition.allowed_capabilities
    assert definition.approval_policy.decisions[Capability.BROWSER] is AccessDecision.APPROVAL_REQUIRED
    assert _capabilities_to_toolsets(frozenset({Capability.BROWSER}), False, False) == ["prism_system"]
    assert _capabilities_to_toolsets(frozenset({Capability.BROWSER}), True, False) == [
        "prism_system", "prism_browser_read"
    ]
    assert resolve_toolset("prism_browser_read") == [
        "prism_browser_navigate", "prism_browser_scroll", "prism_browser_snapshot"
    ]


def test_browser_navigation_waits_for_one_time_consent_before_dispatch(monkeypatch):
    from tools import prism_browser_tools

    events = []
    browser_calls = []

    def navigate(tool_name, args, *, task_id=None, session_id=None):
        events.append("navigate")
        browser_calls.append((tool_name, args, task_id, session_id))
        return json.dumps({"success": True, "url": args["url"]})

    monkeypatch.setattr(prism_browser_tools, "_dispatch_browser_tool", navigate)

    with _prism_approval_session(decision="once", events=events) as (session_key, runtime_id, payloads):
        result = json.loads(prism_browser_tools._handle_navigate(
            {"url": "https://example.com/research?api_key=opaque-secret"},
            task_id="browser-task",
            session_id=runtime_id,
        ))

    assert result["success"] is True
    assert events == ["approval", "navigate"]
    assert browser_calls == [(
        "browser_navigate",
        {"url": "https://example.com/research?api_key=opaque-secret"},
        "browser-task",
        runtime_id,
    )]
    assert len(payloads) == 1
    assert payloads[0]["tool_name"] == "prism_browser_navigate"
    assert "https://example.com/research" in payloads[0]["command"]
    assert "opaque-secret" not in payloads[0]["command"]
    assert payloads[0]["choices"] == ["once", "deny"]
    assert payloads[0]["allow_session"] is False
    assert payloads[0]["allow_permanent"] is False
    assert session_key == "browser-stored-session"


@pytest.mark.parametrize(
    ("decision", "notify_raises", "is_timeout"),
    [
        ("deny", False, False),
        (None, False, True),
        (None, True, False),
    ],
)
def test_browser_navigation_never_dispatches_after_denial_timeout_or_notify_failure(
    monkeypatch, decision, notify_raises, is_timeout
):
    from tools import approval_context, prism_browser_tools

    browser_calls = []
    monkeypatch.setattr(
        prism_browser_tools,
        "_dispatch_browser_tool",
        lambda *args, **kwargs: browser_calls.append((args, kwargs)) or "unexpected navigation",
    )
    if is_timeout:
        monkeypatch.setattr(approval_context, "_get_approval_timeout", lambda: 0)

    with _prism_approval_session(decision=decision, notify_raises=notify_raises):
        result = json.loads(prism_browser_tools._handle_navigate(
            {"url": "https://example.com/private"},
            task_id="browser-task",
            session_id="browser-runtime-session",
        ))

    assert result["success"] is False
    expected = {
        ("deny", False, False): "Пользователь запретил действие",
        (None, False, True): (
            "Пользователь не ответил в течение 3 минут. Действие отменено, изменений нет"
        ),
        (None, True, False): (
            "Подтверждение не доставлено: approval surface unavailable. Действие не выполнено"
        ),
    }[(decision, notify_raises, is_timeout)]
    assert result["error"] == expected
    assert browser_calls == []


def test_browser_navigation_fails_closed_without_prism_approval_route(monkeypatch):
    from gateway import session_context
    from tools import prism_browser_tools

    browser_calls = []
    monkeypatch.setattr(
        prism_browser_tools,
        "_dispatch_browser_tool",
        lambda *args, **kwargs: browser_calls.append((args, kwargs)) or "unexpected navigation",
    )
    tokens = (
        session_context._SESSION_PLATFORM.set(""),
        session_context._SESSION_KEY.set(""),
        session_context._SESSION_UI_SESSION_ID.set(""),
    )
    try:
        result = json.loads(prism_browser_tools._handle_navigate(
            {"url": "https://example.com"}, task_id="browser-task", session_id=""
        ))
    finally:
        session_context._SESSION_UI_SESSION_ID.reset(tokens[2])
        session_context._SESSION_KEY.reset(tokens[1])
        session_context._SESSION_PLATFORM.reset(tokens[0])

    assert result["success"] is False
    assert "BLOCKED" in result["error"]
    assert browser_calls == []
