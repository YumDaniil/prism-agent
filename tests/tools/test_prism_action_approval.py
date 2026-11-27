import json

from contextlib import contextmanager

from gateway import session_context
from tools import approval
from tools.approval_context import reset_current_session_key, set_current_session_key
from tools.prism_action_approval import request_prism_action_approval


@contextmanager
def prism_approval_session(session_key="prism-action-session", *, decision="once", notify_raises=False):
    runtime_id = "prism-action-runtime"
    payloads = []

    def notify(payload):
        payloads.append(dict(payload))
        if notify_raises:
            raise RuntimeError("surface down")
        if decision is not None:
            approval.resolve_gateway_approval(session_key, decision, request_id=payload.get("request_id"))

    approval.register_gateway_notify(session_key, notify)
    platform_token = session_context._SESSION_PLATFORM.set("prism")
    key_token = session_context._SESSION_KEY.set(session_key)
    ui_token = session_context._SESSION_UI_SESSION_ID.set(runtime_id)
    approval_token = set_current_session_key(session_key)
    try:
        yield runtime_id, payloads
    finally:
        reset_current_session_key(approval_token)
        session_context._SESSION_UI_SESSION_ID.reset(ui_token)
        session_context._SESSION_KEY.reset(key_token)
        session_context._SESSION_PLATFORM.reset(platform_token)
        approval.unregister_gateway_notify(session_key)


def test_action_approval_requires_single_use_and_redacts_arguments():
    with prism_approval_session() as (runtime_id, payloads):
        result = request_prism_action_approval(
            "connectors__mail__SEND_EMAIL",
            {"to": "person@example.com", "api_key": "opaque-secret"},
            session_id=runtime_id,
        )

    assert result is None
    assert len(payloads) == 1
    assert payloads[0]["tool_name"] == "connectors__mail__SEND_EMAIL"
    assert "person@example.com" in payloads[0]["command"]
    assert "opaque-secret" not in payloads[0]["command"]
    assert payloads[0]["choices"] == ["once", "deny"]
    assert payloads[0]["allow_session"] is False
    assert payloads[0]["allow_permanent"] is False


def test_action_approval_blocks_denial_and_missing_prism_route():
    with prism_approval_session(decision="deny") as (runtime_id, _payloads):
        denied = request_prism_action_approval("cronjob_manage", {"action": "create"}, session_id=runtime_id)

    assert denied == "Пользователь запретил действие"

    wrong_platform = session_context._SESSION_PLATFORM.set("cli")
    try:
        missing = request_prism_action_approval("cronjob_manage", {"action": "create"})
    finally:
        session_context._SESSION_PLATFORM.reset(wrong_platform)
    assert missing is not None and "BLOCKED" in missing


def test_action_approval_fails_closed_when_surface_cannot_be_notified():
    with prism_approval_session(notify_raises=True) as (runtime_id, _payloads):
        result = request_prism_action_approval("cronjob_manage", {"action": "create"}, session_id=runtime_id)

    assert result is not None
    assert result.startswith("Подтверждение не доставлено:")
    assert "surface down" in result
    assert result.endswith("Действие не выполнено")
