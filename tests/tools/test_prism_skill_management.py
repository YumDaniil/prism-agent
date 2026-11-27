"""Prism skill operations stay available but require the trusted approval surface."""

from contextlib import contextmanager
import json
import pytest
from unittest.mock import patch


def test_prism_system_toolset_exposes_skill_lifecycle_tools():
    from toolsets import resolve_toolset
    from prism_core.adapters.hermes_compat import _capabilities_to_toolsets

    assert _capabilities_to_toolsets(frozenset(), False, False) == ["prism_system"]
    tools = set(resolve_toolset("prism_system"))

    # The system toolset also carries read-only utilities (datetime, disks)
    # registered by other modules; this test owns the skill lifecycle subset.
    assert {"skills_list", "skill_view", "skill_manage"} <= tools
    assert not {"read_file", "write_file", "terminal", "delete_file"} & tools


@contextmanager
def _prism_approval_session(
        skills_dir, *, decision="once", decisions=None, manifest: str | None = "", on_request=None,
        session_key="prism-skill-test-session", runtime_id="prism-skill-test-runtime"):
    from gateway import session_context
    from tools import approval
    from tools.approval_context import reset_current_session_key, set_current_session_key

    requests = []
    decision_queue = list(decisions) if decisions is not None else [decision]
    if manifest is not None:
        skills_dir.mkdir(parents=True, exist_ok=True)
        (skills_dir / ".bundled_manifest").write_text(manifest, encoding="utf-8")

    def notify(payload):
        requests.append(dict(payload))
        if on_request is not None:
            on_request(payload)
        choice = decision_queue.pop(0) if decision_queue else None
        if choice is not None:
            approval.resolve_gateway_approval(
                session_key, choice, request_id=payload.get("request_id"))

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


VALID_SKILL = (
    "---\nname: owner-approved\ndescription: Use when testing approval. "
    "Create a test skill.\n---\n\nFollow the approved test instruction.\n"
)


def test_prism_skill_creation_requires_one_time_ui_approval(tmp_path):
    from tools.skill_manager_tool import skill_manage

    with _prism_approval_session(tmp_path, decision="once", manifest=None) as (runtime_id, requests):
        result = json.loads(skill_manage(
            action="create", name="owner-approved", content=VALID_SKILL, session_id=runtime_id))

    assert result["success"] is True
    assert (tmp_path / "owner-approved" / "SKILL.md").read_text() == VALID_SKILL
    assert len(requests) == 1
    assert requests[0]["tool_name"] == "skill_manage"
    assert requests[0]["choices"] == ["once", "deny"]
    assert "Follow the approved test instruction." in requests[0]["description"]


def test_prism_create_cannot_shadow_manifested_skill_missing_from_disk(tmp_path):
    from tools.skill_manager_tool import skill_manage

    content = VALID_SKILL.replace("name: owner-approved", "name: bundled-missing")
    with _prism_approval_session(
            tmp_path, manifest="bundled-missing:trusted-origin-hash\n") as (runtime_id, requests):
        result = json.loads(skill_manage(
            action="create", name="bundled-missing", content=content, session_id=runtime_id))

    assert result["success"] is False
    assert not (tmp_path / "bundled-missing").exists()
    assert requests == []


def test_prism_create_cannot_shadow_manifested_skill_using_another_name(tmp_path):
    from tools.skill_manager_tool import skill_manage

    content = VALID_SKILL.replace("name: owner-approved", "name: bundled-canonical")
    with _prism_approval_session(
            tmp_path, manifest="bundled-canonical:trusted-origin-hash\n") as (runtime_id, requests):
        result = json.loads(skill_manage(
            action="create", name="friendly-user-name", content=content, session_id=runtime_id))

    assert result["success"] is False
    assert not (tmp_path / "friendly-user-name").exists()
    assert requests == []


def test_prism_create_cannot_shadow_manifested_skill_with_duplicate_frontmatter_name(tmp_path):
    from tools.skill_manager_tool import skill_manage

    content = VALID_SKILL.replace(
        "name: owner-approved", "name: intermediate-name\nname: bundled-canonical")
    with _prism_approval_session(
            tmp_path, manifest="bundled-canonical:trusted-origin-hash\n") as (runtime_id, requests):
        result = json.loads(skill_manage(
            action="create", name="friendly-user-name", content=content, session_id=runtime_id))

    assert result["success"] is False
    assert not (tmp_path / "friendly-user-name").exists()
    assert requests == []


def test_prism_create_fails_closed_when_manifest_read_raises_oserror(tmp_path):
    from tools.skill_manager_tool import skill_manage

    name = "synthetic-bundled-oserror"
    content = VALID_SKILL.replace("name: owner-approved", f"name: {name}")
    (tmp_path / ".bundled_manifest").mkdir()

    with _prism_approval_session(tmp_path, manifest=None) as (runtime_id, requests):
        result = json.loads(skill_manage(
            action="create", name=name, content=content, session_id=runtime_id))

    assert result["success"] is False
    assert not (tmp_path / name).exists()
    assert requests == []


def test_prism_create_fails_closed_when_manifest_has_invalid_utf8(tmp_path):
    from tools.skill_manager_tool import skill_manage

    name = "synthetic-bundled-unicodeerror"
    content = VALID_SKILL.replace("name: owner-approved", f"name: {name}")
    (tmp_path / ".bundled_manifest").write_bytes(b"\xff\xfe\xfa")

    with _prism_approval_session(tmp_path, manifest=None) as (runtime_id, requests):
        result = json.loads(skill_manage(
            action="create", name=name, content=content, session_id=runtime_id))

    assert result["success"] is False
    assert not (tmp_path / name).exists()
    assert requests == []


def test_prism_skill_created_without_manifest_remains_editable(tmp_path):
    from tools.skill_manager_tool import skill_manage

    edited = VALID_SKILL.replace("Follow the approved test instruction.", "Use the edited instruction.")
    with _prism_approval_session(
            tmp_path, decisions=["once", "once"], manifest=None) as (runtime_id, requests):
        created = json.loads(skill_manage(
            action="create", name="owner-approved", content=VALID_SKILL, session_id=runtime_id))
        updated = json.loads(skill_manage(
            action="edit", name="owner-approved", content=edited, session_id=runtime_id))

        skill_dir = tmp_path / "owner-approved"
        old_dir = tmp_path / "owner-approved-before-replacement"
        skill_dir.rename(old_dir)
        skill_dir.mkdir()
        (skill_dir / "SKILL.md").write_text(edited)
        replaced = json.loads(skill_manage(
            action="edit", name="owner-approved", content=VALID_SKILL, session_id=runtime_id))

    assert created["success"] is True
    assert updated["success"] is True
    assert replaced["success"] is False
    assert "could not verify" in replaced["error"].lower()
    assert (skill_dir / "SKILL.md").read_text() == edited
    assert len(requests) == 2


def test_owner_approved_skill_can_be_loaded_without_reapproval(tmp_path):
    from tools.skill_manager_tool import skill_manage
    from tools.skills_tool import skill_view

    with _prism_approval_session(tmp_path, decision="once") as (runtime_id, requests):
        created = json.loads(skill_manage(
            action="create", name="owner-approved", content=VALID_SKILL, session_id=runtime_id))
        with patch("tools.skills_tool._skill_search_dirs", return_value=([], [tmp_path], tmp_path)):
            loaded = json.loads(skill_view("owner-approved", preprocess=False))

    assert created["success"] is True
    assert loaded["success"] is True
    assert "Follow the approved test instruction." in loaded["content"]
    assert len(requests) == 1


def test_prism_skill_approval_does_not_implicitly_upload_to_skill_sync(tmp_path):
    from tools.skill_manager_tool import skill_manage

    with _prism_approval_session(tmp_path, decision="once") as (runtime_id, _requests):
        with patch("tools.skill_manager_tool._maybe_debounced_sync_push") as sync_push:
            result = json.loads(skill_manage(
                action="create", name="owner-approved", content=VALID_SKILL, session_id=runtime_id))

    assert result["success"] is True
    sync_push.assert_not_called()


def test_prism_skill_creation_denial_leaves_no_skill(tmp_path):
    from tools.skill_manager_tool import skill_manage

    with _prism_approval_session(tmp_path, decision="deny") as (runtime_id, requests):
        result = json.loads(skill_manage(
            action="create", name="owner-approved", content=VALID_SKILL, session_id=runtime_id))

    assert result["success"] is False
    assert not (tmp_path / "owner-approved").exists()
    assert len(requests) == 1


def test_bundled_skills_remain_read_only_in_prism(tmp_path):
    from tools.skill_manager_tool import skill_manage

    edit_dir = tmp_path / "bundled-edit"
    delete_dir = tmp_path / "bundled-delete"
    edit_dir.mkdir()
    delete_dir.mkdir()
    (edit_dir / "SKILL.md").write_text(VALID_SKILL)
    (delete_dir / "SKILL.md").write_text(VALID_SKILL)
    edited = VALID_SKILL.replace("Follow the approved test instruction.", "Must remain unchanged.")

    with _prism_approval_session(
            tmp_path, decisions=["once", "once"], manifest="owner-approved:trusted-origin-hash\n") as (runtime_id, requests):
        edit_result = json.loads(skill_manage(
            action="edit", name="bundled-edit", content=edited, session_id=runtime_id))
        delete_result = json.loads(skill_manage(
            action="delete", name="bundled-delete", session_id=runtime_id))

    assert edit_result["success"] is False
    assert delete_result["success"] is False
    assert (edit_dir / "SKILL.md").read_text() == VALID_SKILL
    assert (delete_dir / "SKILL.md").read_text() == VALID_SKILL
    assert requests == []


def test_prism_categorized_alias_uses_canonical_name_and_local_path(tmp_path):
    from tools.skill_manager_tool import skill_manage

    skill_dir = tmp_path / "category" / "skill-directory"
    skill_dir.mkdir(parents=True)
    bundled_content = VALID_SKILL.replace("name: owner-approved", "name: bundled-canonical")
    (skill_dir / "SKILL.md").write_text(bundled_content)
    edited = bundled_content.replace("Follow the approved test instruction.", "Must remain unchanged.")
    manifest = "bundled-canonical:trusted-origin-hash\n"

    with _prism_approval_session(tmp_path, manifest=manifest) as (runtime_id, requests):
        result = json.loads(skill_manage(
            action="edit", name="category/skill-directory", content=edited, session_id=runtime_id))

    assert result["success"] is False
    assert (skill_dir / "SKILL.md").read_text() == bundled_content
    assert requests == []


def test_prism_unknown_existing_skill_is_blocked_without_manifest(tmp_path):
    from tools.skill_manager_tool import skill_manage

    skill_dir = tmp_path / "unknown-existing"
    skill_dir.mkdir()
    (skill_dir / "SKILL.md").write_text(VALID_SKILL)
    edited = VALID_SKILL.replace("Follow the approved test instruction.", "Must remain unchanged.")

    with _prism_approval_session(tmp_path, manifest=None) as (runtime_id, requests):
        result = json.loads(skill_manage(
            action="edit", name="unknown-existing", content=edited, session_id=runtime_id))

    assert result["success"] is False
    assert "could not verify" in result["error"].lower()
    assert (skill_dir / "SKILL.md").read_text() == VALID_SKILL
    assert requests == []


def test_prism_unknown_existing_skill_is_blocked_with_unreadable_manifest(tmp_path):
    from tools.skill_manager_tool import skill_manage

    skill_dir = tmp_path / "unknown-existing"
    skill_dir.mkdir()
    (skill_dir / "SKILL.md").write_text(VALID_SKILL)
    (tmp_path / ".bundled_manifest").mkdir()
    edited = VALID_SKILL.replace("Follow the approved test instruction.", "Must remain unchanged.")

    with _prism_approval_session(tmp_path, manifest=None) as (runtime_id, requests):
        result = json.loads(skill_manage(
            action="edit", name="unknown-existing", content=edited, session_id=runtime_id))

    assert result["success"] is False
    assert "could not verify" in result["error"].lower()
    assert (skill_dir / "SKILL.md").read_text() == VALID_SKILL
    assert requests == []


def test_prism_unknown_existing_skill_not_listed_in_manifest_is_blocked(tmp_path):
    from tools.skill_manager_tool import skill_manage

    skill_dir = tmp_path / "unknown-existing"
    skill_dir.mkdir()
    (skill_dir / "SKILL.md").write_text(VALID_SKILL)
    edited = VALID_SKILL.replace("Follow the approved test instruction.", "Must remain unchanged.")

    with _prism_approval_session(tmp_path, manifest="") as (runtime_id, requests):
        result = json.loads(skill_manage(
            action="edit", name="unknown-existing", content=edited, session_id=runtime_id))

    assert result["success"] is False
    assert "could not verify" in result["error"].lower()
    assert (skill_dir / "SKILL.md").read_text() == VALID_SKILL
    assert requests == []


def test_prism_batch_patches_bundled_skill_into_a_user_override(tmp_path):
    from tools.skill_manager_tool import skill_manage

    skills = tmp_path / "skills"
    skills.mkdir()
    skill_dir = skills / "bundled-batch"
    skill_dir.mkdir()
    (skill_dir / "SKILL.md").write_text(VALID_SKILL)
    operations = [{
        "action": "patch", "name": "bundled-batch",
        "old_string": "Follow the approved test instruction.",
        "new_string": "Use the override instruction.",
    }]
    with _prism_approval_session(
            skills, decision="once", manifest="owner-approved:trusted-origin-hash\n") as (runtime_id, requests):
        result = json.loads(skill_manage(
            action="", name="", operations=operations, session_id=runtime_id))

    assert result["success"] is True, result
    assert (skill_dir / "SKILL.md").read_text() == VALID_SKILL
    override = skills / "_overrides" / "bundled-batch" / "SKILL.md"
    assert "Use the override instruction." in override.read_text()
    assert len(requests) == 1
    assert "User override:" in requests[0]["description"]


def test_prism_skill_preview_is_readable_and_redacts_secret_values(tmp_path):
    from tools.skill_manager_tool import skill_manage

    secret = "A9f3kZq7Lm2Xw8Rt4Yv6"
    content = VALID_SKILL + f"\nMY_SERVICE_TOKEN={secret}\n"
    with _prism_approval_session(tmp_path, decision="once") as (runtime_id, requests):
        result = json.loads(skill_manage(
            action="create", name="owner-approved", content=content, session_id=runtime_id))

    assert result["success"] is True
    assert "MY_SERVICE_TOKEN" in requests[0]["description"]
    assert secret not in requests[0]["description"]
    assert secret not in requests[0]["command"]
    assert "SHA-256" not in requests[0]["description"]
    assert "preview_sha256" not in requests[0]["command"]


def test_prism_can_review_and_create_long_skills_without_truncation(tmp_path):
    from tools.skill_manager_tool import skill_manage

    tail = "TAIL-OF-OWNER-REVIEWED-SKILL"
    content = VALID_SKILL + ("Detailed approved instruction.\n" * 350) + tail + "\n"
    with _prism_approval_session(tmp_path, decision="once") as (runtime_id, requests):
        result = json.loads(skill_manage(
            action="create", name="owner-approved", content=content, session_id=runtime_id))

    assert result["success"] is True
    assert (tmp_path / "owner-approved" / "SKILL.md").read_text() == content
    assert tail in requests[0]["description"]
    assert str((tmp_path / "owner-approved" / "SKILL.md").resolve()) in requests[0]["description"]


def test_prism_skill_edit_and_delete_each_require_approval(tmp_path):
    from tools.skill_manager_tool import skill_manage

    skill_dir = tmp_path / "owner-approved"
    edited = VALID_SKILL.replace("Follow the approved test instruction.", "Use the edited instruction.")

    with _prism_approval_session(
            tmp_path, decisions=["once", "once", "once"], manifest=None) as (runtime_id, requests):
        created = json.loads(skill_manage(
            action="create", name="owner-approved", content=VALID_SKILL, session_id=runtime_id))
        edit_result = json.loads(skill_manage(
            action="edit", name="owner-approved", content=edited, session_id=runtime_id))
        delete_result = json.loads(skill_manage(
            action="delete", name="owner-approved", session_id=runtime_id))

    assert created["success"] is True
    assert edit_result["success"] is True
    assert delete_result["success"] is True
    assert not skill_dir.exists()
    assert len(requests) == 3
    assert "Follow the approved test instruction." in requests[0]["description"]
    assert "Use the edited instruction." in requests[1]["description"]
    assert '"action":"delete"' in requests[2]["command"]


def test_apply_skill_pending_cannot_substitute_for_prism_owner_approval(tmp_path):
    from tools.skill_manager_tool import apply_skill_pending

    payload = {"action": "create", "name": "owner-approved", "content": VALID_SKILL}
    with _prism_approval_session(tmp_path, decision="deny") as (runtime_id, requests):
        result = json.loads(apply_skill_pending({**payload, "session_id": runtime_id}))

    assert result["success"] is False
    assert not (tmp_path / "owner-approved").exists()
    assert len(requests) == 1
    assert "Follow the approved test instruction." in requests[0]["description"]


def test_prism_skill_write_fails_closed_without_live_ui_route(tmp_path):
    from gateway import session_context
    from tools.approval_context import reset_current_session_key, set_current_session_key
    from tools.skill_manager_tool import skill_manage

    platform_token = session_context._SESSION_PLATFORM.set("prism")
    key_token = session_context._SESSION_KEY.set("prism-unrouted-session")
    ui_token = session_context._SESSION_UI_SESSION_ID.set("prism-unrouted-runtime")
    approval_token = set_current_session_key("prism-unrouted-session")
    try:
        with patch("tools.skill_manager_tool.SKILLS_DIR", tmp_path), \
             patch("agent.skill_utils.get_all_skills_dirs", return_value=[tmp_path]):
            result = json.loads(skill_manage(
                action="create", name="owner-approved", content=VALID_SKILL))
    finally:
        reset_current_session_key(approval_token)
        session_context._SESSION_UI_SESSION_ID.reset(ui_token)
        session_context._SESSION_KEY.reset(key_token)
        session_context._SESSION_PLATFORM.reset(platform_token)

    assert result["success"] is False
    assert not (tmp_path / "owner-approved").exists()


def test_prism_skill_approval_recovers_after_a_denial(tmp_path):
    from tools.skill_manager_tool import skill_manage

    with _prism_approval_session(tmp_path, decisions=["deny", "once"]) as (runtime_id, requests):
        refused = json.loads(skill_manage(
            action="create", name="owner-approved", content=VALID_SKILL, session_id=runtime_id))
        accepted = json.loads(skill_manage(
            action="create", name="owner-approved", content=VALID_SKILL, session_id=runtime_id))

    assert refused["success"] is False
    assert accepted["success"] is True
    assert (tmp_path / "owner-approved" / "SKILL.md").read_text() == VALID_SKILL
    assert len(requests) == 2


def test_prism_skill_batch_uses_one_exact_owner_approval(tmp_path):
    from tools.skill_manager_tool import skill_manage

    operations = [
        {"action": "create", "name": "owner-approved", "content": VALID_SKILL},
        {"action": "write_file", "name": "owner-approved", "file_path": "references/extra.md",
         "file_content": "Approved supporting text.\n"},
    ]
    with _prism_approval_session(tmp_path, decision="once") as (runtime_id, requests):
        result = json.loads(skill_manage(
            action="create", name="", operations=operations, session_id=runtime_id))

    assert result["success"] is True
    assert result["operations_applied"] == 2
    assert (tmp_path / "owner-approved" / "references" / "extra.md").read_text() == "Approved supporting text.\n"
    assert len(requests) == 1
    assert '"action":"batch"' in requests[0]["command"]
    assert "Approved supporting text." in requests[0]["description"]
    assert "Operation 1 — create" in requests[0]["description"]
    assert "Operation 2 — write_file" in requests[0]["description"]
    assert str((tmp_path / "owner-approved" / "SKILL.md").resolve()) in requests[0]["description"]
    assert str((tmp_path / "owner-approved" / "references" / "extra.md").resolve()) in requests[0]["description"]


def test_prism_batch_can_create_user_skill_without_manifest(tmp_path):
    from tools.skill_manager_tool import skill_manage

    operations = [
        {"action": "create", "name": "owner-approved", "content": VALID_SKILL},
        {"action": "write_file", "name": "owner-approved", "file_path": "references/extra.md",
         "file_content": "Approved supporting text.\n"},
    ]
    with _prism_approval_session(tmp_path, manifest=None) as (runtime_id, requests):
        result = json.loads(skill_manage(
            action="create", name="", operations=operations, session_id=runtime_id))

    assert result["success"] is True
    assert result["operations_applied"] == 2
    assert (tmp_path / "owner-approved" / "references" / "extra.md").read_text() == "Approved supporting text.\n"
    assert len(requests) == 1


def test_prism_create_preview_shows_exact_absolute_target_and_effect(tmp_path):
    from tools.skill_manager_tool import skill_manage

    with _prism_approval_session(tmp_path, decision="once") as (runtime_id, requests):
        result = json.loads(skill_manage(
            action="create", name="owner-approved", content=VALID_SKILL, session_id=runtime_id))

    preview = requests[0]["description"]
    assert result["success"] is True
    assert f"Target skill: {(tmp_path / 'owner-approved').resolve()}" in preview
    assert f"Target file: {(tmp_path / 'owner-approved' / 'SKILL.md').resolve()}" in preview
    assert "Effect: add new skill and file" in preview
    assert "New complete content:" in preview
    assert VALID_SKILL in preview


def test_prism_edit_preview_shows_the_complete_replacement(tmp_path):
    from tools.skill_manager_tool import skill_manage

    edited = VALID_SKILL.replace("Follow the approved test instruction.", "Use the approved edit.")
    with _prism_approval_session(
            tmp_path, decisions=["once", "once"]) as (runtime_id, requests):
        created = json.loads(skill_manage(
            action="create", name="owner-approved", content=VALID_SKILL, session_id=runtime_id))
        result = json.loads(skill_manage(
            action="edit", name="owner-approved", content=edited, session_id=runtime_id))

    preview = requests[1]["description"]
    assert created["success"] is True
    assert result["success"] is True
    assert f"Target file: {(tmp_path / 'owner-approved' / 'SKILL.md').resolve()}" in preview
    assert "Effect: replace existing file" in preview
    assert "Proposed complete content:" in preview
    assert edited in preview


def test_prism_patch_preview_shows_computed_full_file_result(tmp_path):
    from tools.skill_manager_tool import skill_manage

    replacement = "Use the computed patch result."
    expected = VALID_SKILL.replace("Follow the approved test instruction.", replacement)
    with _prism_approval_session(
            tmp_path, decisions=["once", "once"]) as (runtime_id, requests):
        skill_manage(action="create", name="owner-approved", content=VALID_SKILL, session_id=runtime_id)
        result = json.loads(skill_manage(
            action="patch", name="owner-approved",
            old_string="Follow the approved test instruction.", new_string=replacement,
            session_id=runtime_id))

    preview = requests[1]["description"]
    assert result["success"] is True
    assert f"Target file: {(tmp_path / 'owner-approved' / 'SKILL.md').resolve()}" in preview
    assert "Effect: replace existing file with computed patch result" in preview
    assert "Proposed complete content:" in preview
    assert expected in preview


def test_prism_supporting_file_write_and_remove_previews_show_exact_effects(tmp_path):
    from tools.skill_manager_tool import skill_manage

    support_path = tmp_path / "owner-approved" / "references" / "extra.md"
    with _prism_approval_session(
            tmp_path, decisions=["once", "once", "once"]) as (runtime_id, requests):
        skill_manage(action="create", name="owner-approved", content=VALID_SKILL, session_id=runtime_id)
        written = json.loads(skill_manage(
            action="write_file", name="owner-approved", file_path="references/extra.md",
            file_content="New supporting details.\n", session_id=runtime_id))
        removed = json.loads(skill_manage(
            action="remove_file", name="owner-approved", file_path="references/extra.md",
            session_id=runtime_id))

    write_preview = requests[1]["description"]
    remove_preview = requests[2]["description"]
    assert written["success"] is True and removed["success"] is True
    assert f"Target file: {support_path.resolve()}" in write_preview
    assert "Effect: add new file" in write_preview
    assert "New complete content:" in write_preview
    assert "New supporting details." in write_preview
    assert f"Target file: {support_path.resolve()}" in remove_preview
    assert "Effect: remove existing file" in remove_preview
    assert "Existing file content:" in remove_preview
    assert "New supporting details." in remove_preview


def test_prism_delete_preview_lists_the_full_absolute_inventory(tmp_path):
    from tools.skill_manager_tool import skill_manage

    support_path = tmp_path / "owner-approved" / "references" / "extra.md"
    skill_md = tmp_path / "owner-approved" / "SKILL.md"
    with _prism_approval_session(
            tmp_path, decisions=["once", "once", "once"]) as (runtime_id, requests):
        skill_manage(action="create", name="owner-approved", content=VALID_SKILL, session_id=runtime_id)
        skill_manage(action="write_file", name="owner-approved", file_path="references/extra.md",
                     file_content="Inventory item.\n", session_id=runtime_id)
        result = json.loads(skill_manage(action="delete", name="owner-approved", session_id=runtime_id))

    preview = requests[2]["description"]
    assert result["success"] is True
    assert f"Target skill: {(tmp_path / 'owner-approved').resolve()}" in preview
    assert "Effect: permanently delete skill package" in preview
    assert "Delete inventory:" in preview
    assert str(skill_md.resolve()) in preview
    assert str(support_path.resolve()) in preview


def test_prism_duplicate_skill_names_fail_closed_before_approval(tmp_path):
    from tools.skill_manager_tool import skill_manage

    first = tmp_path / "same-name"
    second_root = tmp_path.parent / f"{tmp_path.name}-second-skills"
    second = second_root / "same-name"
    first.mkdir()
    second.mkdir(parents=True)
    same_name_content = VALID_SKILL.replace("owner-approved", "same-name")
    (first / "SKILL.md").write_text(same_name_content, encoding="utf-8")
    (second / "SKILL.md").write_text(same_name_content, encoding="utf-8")

    with _prism_approval_session(tmp_path, manifest="") as (runtime_id, requests):
        with patch("agent.skill_utils.get_all_skills_dirs", return_value=[tmp_path, second_root]):
            result = json.loads(skill_manage(
                action="edit", name="same-name", content=same_name_content, session_id=runtime_id))

    assert result["success"] is False
    assert "ambiguous" in result["error"].lower()
    assert requests == []
    assert (first / "SKILL.md").read_text(encoding="utf-8") == same_name_content
    assert (second / "SKILL.md").read_text(encoding="utf-8") == same_name_content


def test_prism_refuses_to_mutate_when_approval_callback_changes_target_bytes(tmp_path):
    from tools.skill_manager_tool import skill_manage

    skill_md = tmp_path / "owner-approved" / "SKILL.md"
    drifted = VALID_SKILL.replace("Follow the approved test instruction.", "Changed during approval.")
    edited = VALID_SKILL.replace("Follow the approved test instruction.", "Approved replacement.")
    seen = []

    def change_on_edit_request(_payload):
        seen.append(True)
        if len(seen) == 2:
            skill_md.write_text(drifted, encoding="utf-8")

    with _prism_approval_session(
            tmp_path, decisions=["once", "once"], on_request=change_on_edit_request) as (runtime_id, requests):
        skill_manage(action="create", name="owner-approved", content=VALID_SKILL, session_id=runtime_id)
        result = json.loads(skill_manage(
            action="edit", name="owner-approved", content=edited, session_id=runtime_id))

    assert result["success"] is False
    assert "changed while approval was pending" in result["error"].lower()
    assert skill_md.read_text(encoding="utf-8") == drifted
    assert len(requests) == 2


def test_prism_batch_preserves_snapshot_under_active_hermes_home(tmp_path, monkeypatch):
    from pathlib import Path
    from tools import skill_manager_batch
    from tools.skill_manager_tool import skill_manage

    runtime_home = tmp_path / "active-runtime"
    runtime_home.mkdir()
    skills_dir = runtime_home / "skills"
    skill_name = "snapshot-home-check"
    skill_content = VALID_SKILL.replace("owner-approved", skill_name)
    monkeypatch.setenv("PRISM_HOME", str(runtime_home))
    monkeypatch.setenv("HERMES_HOME", str(runtime_home))

    observed_roots = []
    original_snapshot = skill_manager_batch._snapshot_skills

    def observe_snapshot(names, snap_root, find_skill, create_targets=None):
        observed_roots.append(Path(snap_root))
        return original_snapshot(names, snap_root, find_skill, create_targets)

    operations = [
        {"action": "create", "name": skill_name, "content": skill_content},
        {"action": "write_file", "name": skill_name, "file_path": "references/extra.md",
         "file_content": "Approved supporting text.\n"},
    ]
    with _prism_approval_session(
            skills_dir, decision="once", manifest="",
            session_key=f"prism-snapshot-{tmp_path.name}",
            runtime_id=f"prism-snapshot-runtime-{tmp_path.name}") as (runtime_id, _requests):
        # Plan-drift revalidation is covered separately; isolate snapshot placement here.
        with patch("tools.skill_manager_tool._prism_approval_plan_matches", return_value=True):
            with patch("tools.skill_manager_batch._snapshot_skills", side_effect=observe_snapshot):
                result = json.loads(skill_manage(
                    action="create", name="", operations=operations, session_id=runtime_id))

    assert result["success"] is True
    assert len(observed_roots) == 1
    snap_root = observed_roots[0]
    assert snap_root.parent == runtime_home
    assert snap_root.name.startswith(".")
    assert not snap_root.is_relative_to(skills_dir)
    assert snap_root.exists()
    assert result["snapshot_preserved_at"] == str(snap_root)


def test_prism_batch_fails_closed_when_snapshot_location_cannot_be_prepared(tmp_path, monkeypatch):
    from tools.skill_manager_tool import skill_manage

    runtime_home = tmp_path / "active-runtime"
    runtime_home.mkdir()
    skills_dir = runtime_home / "skills"
    skill_name = "snapshot-failure-check"
    skill_content = VALID_SKILL.replace("owner-approved", skill_name)
    monkeypatch.setenv("PRISM_HOME", str(runtime_home))
    monkeypatch.setenv("HERMES_HOME", str(runtime_home))
    skill_dir = skills_dir / skill_name
    operations = [
        {"action": "create", "name": skill_name, "content": skill_content},
        {"action": "write_file", "name": skill_name, "file_path": "references/extra.md",
         "file_content": "Must not be written.\n"},
    ]

    with _prism_approval_session(
            skills_dir, decision="once", manifest="",
            session_key=f"prism-snapshot-failure-{tmp_path.name}",
            runtime_id=f"prism-snapshot-failure-runtime-{tmp_path.name}") as (runtime_id, _requests):
        # Isolate snapshot-preparation failure from the separate plan-drift guard.
        with patch("tools.skill_manager_tool._prism_approval_plan_matches", return_value=True):
            with patch("tools.skill_manager_batch.tempfile.mkdtemp", side_effect=OSError("location denied")):
                try:
                    response = skill_manage(
                        action="create", name="", operations=operations, session_id=runtime_id)
                    result = json.loads(response)
                except OSError as exc:
                    result = {"raised": True, "error": str(exc)}

    assert not skill_dir.exists()
    assert result.get("success") is False
    assert "snapshot" in result.get("error", "").lower()
    assert "location denied" in result.get("error", "")


@pytest.mark.parametrize("manifest_failure", ["oserror", "unicodeerror"])
def test_prism_existing_user_skill_blocks_unreadable_manifest_before_approval(
        tmp_path, manifest_failure):
    from tools import skill_manager_tool, skill_usage
    from tools.skill_manager_tool import skill_manage

    skill_name = "owner-approved"
    skill_dir = tmp_path / skill_name
    skill_dir.mkdir()
    skill_md = skill_dir / "SKILL.md"
    skill_md.write_text(VALID_SKILL, encoding="utf-8")
    manifest = tmp_path / ".bundled_manifest"
    manifest.write_text("", encoding="utf-8")
    edited = VALID_SKILL.replace(
        "Follow the approved test instruction.", "Must remain unchanged.")

    with _prism_approval_session(tmp_path, manifest=None) as (runtime_id, requests):
        skill_usage.record_created(skill_name, agent_created=False, skill_path=skill_dir)
        assert skill_usage.has_user_created_skill_provenance(skill_name, skill_dir)
        original_check = skill_manager_tool._prism_check_resulting_skill_name

        def make_manifest_unreadable_after_preview(content):
            original_check(content)
            if manifest_failure == "oserror":
                manifest.unlink()
                manifest.mkdir()
            else:
                manifest.write_bytes(b"\xff\xfe\xfa")

        with patch("tools.skill_manager_tool._prism_check_resulting_skill_name",
                   side_effect=make_manifest_unreadable_after_preview):
            result = json.loads(skill_manage(
                action="edit", name=skill_name, content=edited, session_id=runtime_id))

    assert result["success"] is False
    assert skill_md.read_text(encoding="utf-8") == VALID_SKILL
    assert requests == []


def test_prism_create_fails_closed_when_manifest_has_malformed_entry(tmp_path):
    from tools.skill_manager_tool import skill_manage

    name = "synthetic-malformed-manifest"
    content = VALID_SKILL.replace("name: owner-approved", f"name: {name}")
    with _prism_approval_session(
            tmp_path, manifest="entry-without-a-colon\n") as (runtime_id, requests):
        result = json.loads(skill_manage(
            action="create", name=name, content=content, session_id=runtime_id))

    assert result["success"] is False
    assert not (tmp_path / name).exists()
    assert requests == []


def test_prism_context_lookup_failure_blocks_skill_write(tmp_path):
    from tools.skill_manager_tool import skill_manage

    with _prism_approval_session(tmp_path, manifest=None) as (runtime_id, requests):
        with patch("gateway.session_context.get_session_env",
                   side_effect=RuntimeError("context unavailable")), \
             patch("tools.skill_manager_tool._run_write_gate", return_value=None):
            result = json.loads(skill_manage(
                action="create", name="owner-approved", content=VALID_SKILL, session_id=runtime_id))

    assert result["success"] is False
    assert not (tmp_path / "owner-approved").exists()
    assert requests == []


def test_skill_write_gate_blocks_when_write_approval_import_fails(tmp_path, monkeypatch):
    import sys
    import tools
    from tools.skill_manager_tool import skill_manage

    monkeypatch.delattr(tools, "write_approval", raising=False)
    monkeypatch.setitem(sys.modules, "tools.write_approval", None)
    with patch("gateway.session_context.get_session_env", return_value=""), \
         patch("tools.skill_manager_tool.SKILLS_DIR", tmp_path), \
         patch("agent.skill_utils.get_all_skills_dirs", return_value=[tmp_path]), \
         patch("tools.skill_usage._skills_dir", return_value=tmp_path):
        result = json.loads(skill_manage(
            action="create", name="owner-approved", content=VALID_SKILL))

    assert result["success"] is False
    assert not (tmp_path / "owner-approved").exists()

