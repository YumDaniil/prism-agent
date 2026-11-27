"""0.1.7.10: every file/skill mutation reports the same approval audit.

``write_workspace_file``, ``edit_file``, ``multi_edit``, ``delete_file`` and
``skill_manage`` used to answer with only their action fields, while terminal,
git and image tools also said ``approval`` / ``approval_source`` /
``approval_reason``.  These tests pin the one shape every mutating path returns
(``approval`` is ``auto`` only for a recorded card-free allow, otherwise
``user_once``; ``read_only`` is false), and the matching ``read_only: true``
shape of the read-only file tools.
"""

from __future__ import annotations

import json
from contextlib import contextmanager
from pathlib import Path

import pytest

from gateway import session_context
from tools import approval
from tools.approval_context import reset_current_session_key, set_current_session_key
from tools.prism_auto_approve import (
    APPROVAL_REASON_POLICY,
    APPROVAL_REASON_TEST_MODE,
    APPROVAL_REASON_TEST_MODE_IRREVERSIBLE,
    APPROVAL_SOURCE_POLICY,
    APPROVAL_SOURCE_TEST_MODE,
    reset_auto_approval_state,
    set_auto_approve_all_actions,
)


@pytest.fixture(autouse=True)
def _clean_approval_state(monkeypatch, tmp_path):
    monkeypatch.setenv("PRISM_HOME", str(tmp_path / "runtime"))
    monkeypatch.setenv("PRISM_APPROVAL_TIMEOUT_SECONDS", "5")
    reset_auto_approval_state()
    yield
    reset_auto_approval_state()


@contextmanager
def _prism_session(*, session_key="prism-fields-session", runtime_id="prism-fields-runtime"):
    """A Prism turn with a live confirmation route, as the desktop app provides."""
    requests = []

    def notify(payload):
        requests.append(dict(payload))

    approval.register_gateway_notify(session_key, notify)
    platform_token = session_context._SESSION_PLATFORM.set("prism")
    key_token = session_context._SESSION_KEY.set(session_key)
    ui_token = session_context._SESSION_UI_SESSION_ID.set(runtime_id)
    approval_token = set_current_session_key(session_key)
    try:
        yield runtime_id, requests
    finally:
        reset_current_session_key(approval_token)
        session_context._SESSION_UI_SESSION_ID.reset(ui_token)
        session_context._SESSION_KEY.reset(key_token)
        session_context._SESSION_PLATFORM.reset(platform_token)
        approval.unregister_gateway_notify(session_key)


def _approve_once(monkeypatch):
    """A person pressed "once" on the inline card."""
    monkeypatch.setattr(
        approval,
        "await_gateway_decision",
        lambda *_args, **_kwargs: {"resolved": True, "choice": "once"},
    )


def _skill_md(name: str) -> str:
    return (
        f"---\nname: {name}\n"
        "description: Use when testing unified approval fields. Test skill.\n"
        "---\n\n"
        f"Body for {name}.\n"
    )


@pytest.fixture
def skills_root(monkeypatch, tmp_path):
    """Keep every skill mutation inside the test's own skills tree."""
    skills = tmp_path / "skills"
    skills.mkdir()
    (skills / ".bundled_manifest").write_text("", encoding="utf-8")
    monkeypatch.setattr("tools.skill_manager_tool.SKILLS_DIR", skills)
    monkeypatch.setattr("agent.skill_utils.get_all_skills_dirs", lambda: [skills])
    monkeypatch.setattr("tools.skill_usage._skills_dir", lambda: skills)
    return skills


def _invoke(tool_name: str, *, root: Path, task_id: str, runtime_id: str) -> dict:
    """Run one real mutating tool in the current Prism session and return its JSON."""
    from tools.prism_local_tools import (
        delete_file_tool,
        edit_file_tool,
        multi_edit_tool,
        write_workspace_file_tool,
    )
    from tools.skill_manager_tool import skill_manage

    if tool_name == "write_workspace_file":
        target = root / "written.txt"
        result = json.loads(
            write_workspace_file_tool(str(target), "unified approval\n", task_id=task_id)
        )
        assert target.read_text(encoding="utf-8") == "unified approval\n"
        assert result["written"] is True
        return result

    if tool_name == "edit_file":
        target = root / "edited.txt"
        target.write_text("before edit\n", encoding="utf-8")
        result = json.loads(
            edit_file_tool(str(target), "before edit", "after edit", task_id=task_id)
        )
        assert target.read_text(encoding="utf-8") == "after edit\n"
        assert result["edited"] is True
        return result

    if tool_name == "multi_edit":
        target = root / "multi.txt"
        target.write_text("alpha\nbeta\n", encoding="utf-8")
        result = json.loads(
            multi_edit_tool(
                str(target),
                [
                    {"old_string": "alpha", "new_string": "ALPHA"},
                    {"old_string": "beta", "new_string": "BETA"},
                ],
                task_id=task_id,
            )
        )
        assert target.read_text(encoding="utf-8") == "ALPHA\nBETA\n"
        assert result["edited"] is True
        return result

    if tool_name == "delete_file":
        target = root / "deleted.txt"
        target.write_text("delete me", encoding="utf-8")
        result = json.loads(delete_file_tool(str(target), task_id=task_id))
        assert not target.exists()
        assert result["deleted"] is True
        return result

    if tool_name == "skill_manage_create":
        name = "unified-fields-create"
        result = json.loads(
            skill_manage(action="create", name=name, content=_skill_md(name), session_id=runtime_id)
        )
        assert result["success"] is True
        return result

    if tool_name == "skill_manage_patch":
        name = "unified-fields-patch"
        created = json.loads(
            skill_manage(action="create", name=name, content=_skill_md(name), session_id=runtime_id)
        )
        assert created["success"] is True
        result = json.loads(
            skill_manage(
                action="patch",
                name=name,
                old_string="Body for",
                new_string="Patched body for",
                session_id=runtime_id,
            )
        )
        assert result["success"] is True
        return result

    if tool_name == "skill_manage_write_file":
        name = "unified-fields-write-file"
        created = json.loads(
            skill_manage(action="create", name=name, content=_skill_md(name), session_id=runtime_id)
        )
        assert created["success"] is True
        result = json.loads(
            skill_manage(
                action="write_file",
                name=name,
                file_path="references/notes.md",
                file_content="reference notes\n",
                session_id=runtime_id,
            )
        )
        assert result["success"] is True
        return result

    if tool_name == "skill_manage_delete":
        name = "unified-fields-delete"
        created = json.loads(
            skill_manage(action="create", name=name, content=_skill_md(name), session_id=runtime_id)
        )
        assert created["success"] is True
        result = json.loads(skill_manage(action="delete", name=name, session_id=runtime_id))
        assert result["success"] is True
        return result

    if tool_name == "skill_manage_batch":
        name = "unified-fields-batch"
        result = json.loads(
            skill_manage(
                action="",
                name="",
                operations=[
                    {"action": "create", "name": name, "content": _skill_md(name)},
                    {
                        "action": "write_file",
                        "name": name,
                        "file_path": "references/batch.md",
                        "file_content": "batch notes\n",
                    },
                ],
                session_id=runtime_id,
            )
        )
        assert result["success"] is True
        assert result["operations_applied"] == 2
        return result

    raise AssertionError(f"unknown tool {tool_name}")


MUTATING_TOOLS = [
    ("write_workspace_file", False),
    ("edit_file", False),
    ("multi_edit", False),
    ("delete_file", True),
    ("skill_manage_create", False),
    ("skill_manage_patch", False),
    ("skill_manage_write_file", False),
    ("skill_manage_delete", False),
    ("skill_manage_batch", False),
]


@pytest.mark.parametrize("tool_name,irreversible", MUTATING_TOOLS)
@pytest.mark.parametrize("mode", ["auto", "user_once"])
def test_every_mutating_tool_reports_unified_approval_fields(
    monkeypatch, tmp_path, skills_root, tool_name, irreversible, mode
):
    from tools.prism_workspace import clear_workspace_scope, register_workspace_scope

    root = tmp_path / "workspace"
    root.mkdir()
    task_id = f"fields-{tool_name}-{mode}"
    register_workspace_scope(task_id, root)
    if mode == "auto":
        set_auto_approve_all_actions(True, irreversible=True, source="test")
    else:
        _approve_once(monkeypatch)
    try:
        with _prism_session() as (runtime_id, _requests):
            result = _invoke(
                tool_name, root=root, task_id=task_id, runtime_id=runtime_id
            )
    finally:
        clear_workspace_scope(task_id)

    if mode == "auto":
        expected = {
            "approval": "auto",
            "approval_source": APPROVAL_SOURCE_TEST_MODE,
            "approval_reason": (
                APPROVAL_REASON_TEST_MODE_IRREVERSIBLE
                if irreversible
                else APPROVAL_REASON_TEST_MODE
            ),
        }
    else:
        expected = {
            "approval": "user_once",
            "approval_source": APPROVAL_SOURCE_POLICY,
            "approval_reason": APPROVAL_REASON_POLICY,
        }
    assert {key: result[key] for key in expected} == expected
    assert result["read_only"] is False


@pytest.mark.parametrize(
    "tool_name", ["list_directory", "read_workspace_file", "list_disks"]
)
def test_read_only_file_tools_report_read_only_without_approval(tmp_path, tool_name):
    from tools.prism_local_tools import (
        list_directory_tool,
        list_disks_tool,
        read_workspace_file_tool,
    )
    from tools.prism_workspace import clear_workspace_scope, register_workspace_scope

    root = tmp_path / "workspace"
    root.mkdir()
    (root / "note.txt").write_text("hello\n", encoding="utf-8")
    task_id = f"read-only-{tool_name}"
    register_workspace_scope(task_id, root)
    try:
        if tool_name == "list_directory":
            result = json.loads(list_directory_tool(str(root), task_id=task_id))
        elif tool_name == "read_workspace_file":
            result = json.loads(
                read_workspace_file_tool(str(root / "note.txt"), task_id=task_id)
            )
        else:
            result = json.loads(list_disks_tool())
    finally:
        clear_workspace_scope(task_id)

    assert result["read_only"] is True
    assert "approval" not in result
    assert "approval_source" not in result
    assert "approval_reason" not in result
