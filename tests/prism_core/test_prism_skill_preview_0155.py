"""Prism skill previews accept valid YAML and name the category in approvals."""

from __future__ import annotations

import json
from contextlib import contextmanager
from unittest.mock import patch

from gateway import session_context
from tools import approval
from tools.approval_context import reset_current_session_key, set_current_session_key
from tools.skill_manager_tool import skill_manage


@contextmanager
def _prism_skill_approval(skills_dir, *, decision="once"):
    runtime_id = "skill-preview-runtime"
    session_key = "skill-preview-session"
    requests = []

    def notify(payload):
        requests.append(dict(payload))
        approval.resolve_gateway_approval(
            session_key, decision, request_id=payload.get("request_id")
        )

    approval.register_gateway_notify(session_key, notify)
    platform_token = session_context._SESSION_PLATFORM.set("prism")
    key_token = session_context._SESSION_KEY.set(session_key)
    ui_token = session_context._SESSION_UI_SESSION_ID.set(runtime_id)
    approval_token = set_current_session_key(session_key)
    try:
        with patch("tools.skill_manager_tool.SKILLS_DIR", skills_dir), \
             patch("agent.skill_utils.get_all_skills_dirs", return_value=[skills_dir]), \
             patch("tools.skill_usage._skills_dir", return_value=skills_dir):
            yield runtime_id, requests
    finally:
        reset_current_session_key(approval_token)
        session_context._SESSION_UI_SESSION_ID.reset(ui_token)
        session_context._SESSION_KEY.reset(key_token)
        session_context._SESSION_PLATFORM.reset(platform_token)
        approval.unregister_gateway_notify(session_key)


VALID_LONG_SKILL = (
    "---\n"
    "name: valid-categorized\n"
    "description: >\n"
    "  Use when testing a valid YAML skill preview that spans several\n"
    "  folded lines and deliberately exceeds the routing-budget hint.\n"
    "---\n"
    "\n"
    "Follow the approved instruction.\n"
)


def test_valid_yaml_with_a_long_folded_description_can_be_previewed_and_created(tmp_path):
    with _prism_skill_approval(tmp_path) as (runtime_id, requests):
        result = json.loads(skill_manage(
            action="create",
            name="valid-categorized",
            content=VALID_LONG_SKILL,
            category="mycat",
            session_id=runtime_id,
        ))

    assert result["success"] is True, result
    assert (tmp_path / "mycat" / "valid-categorized" / "SKILL.md").read_text() == VALID_LONG_SKILL
    assert len(requests) == 1
    # The approval prompt names the category and the exact skill, not a bare name.
    assert "\"category\":\"mycat\"" in requests[0]["command"]
    assert "Subject: skill 'mycat/valid-categorized'" in requests[0]["command"]
    assert "mycat/valid-categorized" in requests[0]["description"]


def test_skill_denial_names_the_categorized_target(tmp_path):
    with _prism_skill_approval(tmp_path, decision="deny") as (runtime_id, requests):
        result = json.loads(skill_manage(
            action="create",
            name="valid-categorized",
            content=VALID_LONG_SKILL,
            category="mycat",
            session_id=runtime_id,
        ))

    assert result["success"] is False
    assert "mycat/valid-categorized" in result["error"]
    assert "Пользователь запретил действие" in result["error"]
    assert not (tmp_path / "mycat" / "valid-categorized").exists()
    assert len(requests) == 1


def test_preview_builder_reports_a_plan_for_valid_yaml_without_the_budget_error():
    from tools.skill_manager_tool import _build_prism_skill_plan

    plan, error = _build_prism_skill_plan(
        "create", "valid-categorized", {"content": VALID_LONG_SKILL, "category": "mycat"},
    )

    assert error is None
    assert plan is not None
    assert "mycat/valid-categorized" in plan["description"]
