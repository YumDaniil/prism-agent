"""Behavior tests for Prism's scoped local utility tools."""

import json


def test_list_directory_is_shallow_and_confined_to_the_selected_folder(tmp_path):
    from tools.prism_local_tools import list_directory_tool
    from tools.prism_workspace import clear_workspace_scope, register_workspace_scope

    root = tmp_path / "workspace"
    root.mkdir()
    (root / "note.txt").write_text("hello")
    nested = root / "nested"
    nested.mkdir()
    (nested / "secret.txt").write_text("not listed recursively")
    register_workspace_scope("list-turn", root)
    try:
        result = json.loads(list_directory_tool(str(root), task_id="list-turn"))
    finally:
        clear_workspace_scope("list-turn")

    names = {entry["name"] for entry in result["entries"]}
    assert names == {"nested", "note.txt"}
    assert result["truncated"] is False


def test_list_directory_rejects_parent_traversal(tmp_path):
    from tools.prism_local_tools import list_directory_tool
    from tools.prism_workspace import clear_workspace_scope, register_workspace_scope

    root = tmp_path / "workspace"
    root.mkdir()
    register_workspace_scope("list-turn", root)
    try:
        result = json.loads(list_directory_tool("..", task_id="list-turn"))
    finally:
        clear_workspace_scope("list-turn")

    assert "error" in result
    assert result["code"] == "path_outside_workspace"
    assert "вне разрешённой области" in result["error"]


def test_list_disks_reports_read_only_mount_usage():
    from tools.prism_local_tools import list_disks_tool

    result = json.loads(list_disks_tool())

    assert result["disks"]
    assert all({"mountpoint", "total_bytes", "used_bytes", "free_bytes"} <= set(item) for item in result["disks"])


def test_prism_workspace_write_fails_closed_without_a_live_approval_route(monkeypatch, tmp_path):
    from gateway import session_context
    from tools.approval_context import reset_current_session_key, set_current_session_key
    from tools.prism_local_tools import write_workspace_file_tool
    from tools.prism_workspace import clear_workspace_scope, register_workspace_scope

    root = tmp_path / "workspace"
    root.mkdir()
    target = root / "new.txt"
    register_workspace_scope("write-turn", root)
    platform_token = session_context._SESSION_PLATFORM.set("prism")
    key_token = session_context._SESSION_KEY.set("stored-session")
    ui_token = session_context._SESSION_UI_SESSION_ID.set("runtime-session")
    approval_token = set_current_session_key("stored-session")
    try:
        result = write_workspace_file_tool(str(target), "must not be written", task_id="write-turn")
    finally:
        reset_current_session_key(approval_token)
        session_context._SESSION_UI_SESSION_ID.reset(ui_token)
        session_context._SESSION_KEY.reset(key_token)
        session_context._SESSION_PLATFORM.reset(platform_token)
        clear_workspace_scope("write-turn")

    assert not target.exists()
    assert "Подтверждение не доставлено" in result


def test_prism_workspace_write_fails_closed_outside_prism(monkeypatch, tmp_path):
    from gateway import session_context
    from tools.prism_local_tools import write_workspace_file_tool
    from tools.prism_workspace import clear_workspace_scope, register_workspace_scope

    root = tmp_path / "workspace"
    root.mkdir()
    target = root / "new.txt"
    register_workspace_scope("non-prism-write-turn", root)
    platform_token = session_context._SESSION_PLATFORM.set("hermes")
    try:
        result = write_workspace_file_tool(str(target), "must stay blocked", task_id="non-prism-write-turn")
    finally:
        session_context._SESSION_PLATFORM.reset(platform_token)
        clear_workspace_scope("non-prism-write-turn")

    assert not target.exists()
    assert "только в сеансе Prism" in result
    assert "approval_wrong_surface" in result


def test_delete_file_does_not_mutate_when_one_time_approval_is_denied(monkeypatch, tmp_path):
    from tools import prism_local_tools
    from tools.prism_workspace import clear_workspace_scope, register_workspace_scope

    root = tmp_path / "workspace"
    root.mkdir()
    target = root / "keep.txt"
    target.write_text("keep")
    register_workspace_scope("delete-turn", root)
    seen = {}

    def deny_once(tool_name, paths, *, task_id, preview=""):
        seen.update(tool_name=tool_name, paths=paths, task_id=task_id, preview=preview)
        return "Approval denied"

    monkeypatch.setattr(prism_local_tools, "request_prism_file_mutation_approval", deny_once)
    try:
        result = json.loads(prism_local_tools.delete_file_tool(str(target), task_id="delete-turn"))
    finally:
        clear_workspace_scope("delete-turn")

    assert target.read_text() == "keep"
    assert result["deleted"] is False
    assert seen["tool_name"] == "delete_file"


def test_delete_file_removes_only_the_approved_file(monkeypatch, tmp_path):
    from tools import prism_local_tools
    from tools.prism_workspace import clear_workspace_scope, register_workspace_scope

    root = tmp_path / "workspace"
    root.mkdir()
    target = root / "remove.txt"
    target.write_text("remove me")
    register_workspace_scope("delete-turn", root)
    seen = {}

    def approve_once(tool_name, paths, *, task_id, preview=""):
        seen.update(tool_name=tool_name, paths=paths, task_id=task_id, preview=preview)
        return None

    monkeypatch.setattr(prism_local_tools, "request_prism_file_mutation_approval", approve_once)
    try:
        result = json.loads(prism_local_tools.delete_file_tool(str(target), task_id="delete-turn"))
    finally:
        clear_workspace_scope("delete-turn")

    assert not target.exists()
    assert result["deleted"] is True
    assert seen["paths"] == [target]


def test_delete_file_refuses_directories_even_after_approval(monkeypatch, tmp_path):
    from tools import prism_local_tools
    from tools.prism_workspace import clear_workspace_scope, register_workspace_scope

    root = tmp_path / "workspace"
    root.mkdir()
    directory = root / "folder"
    directory.mkdir()
    monkeypatch.setattr(
        prism_local_tools,
        "request_prism_file_mutation_approval",
        lambda *_args, **_kwargs: None,
    )
    register_workspace_scope("delete-turn", root)
    try:
        result = json.loads(prism_local_tools.delete_file_tool(str(directory), task_id="delete-turn"))
    finally:
        clear_workspace_scope("delete-turn")

    assert directory.is_dir()
    assert result["deleted"] is False
    assert result["code"] == "directory_delete_disabled"
    assert "удаление папок отключено" in result["error"]


def test_read_workspace_file_redacts_secret_assignments_inside_selected_folder(tmp_path):
    from tools.prism_local_tools import read_workspace_file_tool
    from tools.prism_workspace import clear_workspace_scope, register_workspace_scope

    root = tmp_path / "workspace"
    root.mkdir()
    (root / ".env").write_text("API_KEY=fixture-not-a-credential\nSAFE=value\n", encoding="utf-8")
    register_workspace_scope("read-turn", root)
    try:
        result = json.loads(read_workspace_file_tool(str(root / ".env"), task_id="read-turn"))
    finally:
        clear_workspace_scope("read-turn")

    assert "fixture-not-a-credential" not in result["content"]
    assert "redacted" in result["content"].lower()
    assert "SAFE=value" in result["content"]


def test_write_workspace_file_creates_only_the_approved_scoped_file(monkeypatch, tmp_path):
    from tools import prism_local_tools
    from tools.prism_auto_approve import APPROVAL_REASON_POLICY, APPROVAL_SOURCE_POLICY
    from tools.prism_workspace import clear_workspace_scope, register_workspace_scope

    root = tmp_path / "workspace"
    root.mkdir()
    target = root / "new.txt"
    register_workspace_scope("write-workspace-turn", root)
    seen = {}

    def approve_once(tool_name, paths, *, task_id, preview=""):
        seen.update(tool_name=tool_name, paths=paths, task_id=task_id, preview=preview)
        return None

    monkeypatch.setattr(prism_local_tools, "request_prism_file_mutation_approval", approve_once)
    try:
        result = json.loads(prism_local_tools.write_workspace_file_tool(
            str(target), "created by Prism", task_id="write-workspace-turn"
        ))
    finally:
        clear_workspace_scope("write-workspace-turn")

    assert target.read_text(encoding="utf-8") == "created by Prism"
    assert result == {
        "written": True,
        "path": str(target.resolve()),
        "bytes_written": 16,
        "approval": "user_once",
        "approval_source": APPROVAL_SOURCE_POLICY,
        "approval_reason": APPROVAL_REASON_POLICY,
        "read_only": False,
    }
    assert seen["tool_name"] == "write_workspace_file"
    assert seen["paths"] == [target.resolve()]


def test_write_workspace_file_does_not_change_content_when_approval_is_denied(monkeypatch, tmp_path):
    from tools import prism_local_tools
    from tools.prism_workspace import clear_workspace_scope, register_workspace_scope

    root = tmp_path / "workspace"
    root.mkdir()
    target = root / "existing.txt"
    target.write_text("keep", encoding="utf-8")
    register_workspace_scope("write-denied-turn", root)
    monkeypatch.setattr(
        prism_local_tools,
        "request_prism_file_mutation_approval",
        lambda *_args, **_kwargs: "Approval denied",
    )
    try:
        result = json.loads(prism_local_tools.write_workspace_file_tool(
            str(target), "replace", task_id="write-denied-turn"
        ))
    finally:
        clear_workspace_scope("write-denied-turn")

    assert target.read_text(encoding="utf-8") == "keep"
    assert result["written"] is False


def test_delete_file_does_not_unlink_a_replacement_inode_during_approval(monkeypatch, tmp_path):
    from tools import prism_local_tools
    from tools.prism_workspace import clear_workspace_scope, register_workspace_scope

    root = tmp_path / "workspace"
    root.mkdir()
    target = root / "approved.txt"
    original_copy = root / "original.txt"
    target.write_text("approved source", encoding="utf-8")
    approved_identity = (target.stat().st_dev, target.stat().st_ino)
    register_workspace_scope("delete-replaced-turn", root)

    def replace_during_approval(_tool_name, _paths, *, task_id, preview=""):
        target.rename(original_copy)
        target.write_text("canary replacement", encoding="utf-8")
        assert (target.stat().st_dev, target.stat().st_ino) != approved_identity
        return None

    monkeypatch.setattr(prism_local_tools, "request_prism_file_mutation_approval", replace_during_approval)
    try:
        result = json.loads(prism_local_tools.delete_file_tool(str(target), task_id="delete-replaced-turn"))
    finally:
        clear_workspace_scope("delete-replaced-turn")

    assert result["code"] == "file_changed_deleted"
    assert result["error"] == "Файл изменился во время подтверждения; ничего не удалено"
    assert result["deleted"] is False
    assert original_copy.read_text(encoding="utf-8") == "approved source"
    assert target.read_text(encoding="utf-8") == "canary replacement"


def test_write_workspace_file_preserves_same_inode_content_changed_during_approval(monkeypatch, tmp_path):
    import os

    from tools import prism_local_tools
    from tools.prism_workspace import clear_workspace_scope, register_workspace_scope

    root = tmp_path / "workspace"
    root.mkdir()
    target = root / "existing.txt"
    target.write_text("approved", encoding="utf-8")
    original_stat = target.stat()
    register_workspace_scope("write-content-race-turn", root)

    def change_content_during_approval(_tool_name, _paths, *, task_id, preview=""):
        target.write_text("canary!!", encoding="utf-8")
        os.utime(target, ns=(original_stat.st_atime_ns, original_stat.st_mtime_ns))
        current = target.stat()
        assert (current.st_dev, current.st_ino) == (original_stat.st_dev, original_stat.st_ino)
        assert current.st_size == original_stat.st_size
        assert current.st_mtime_ns == original_stat.st_mtime_ns
        return None

    monkeypatch.setattr(prism_local_tools, "request_prism_file_mutation_approval", change_content_during_approval)
    try:
        result = json.loads(prism_local_tools.write_workspace_file_tool(
            str(target), "new data", task_id="write-content-race-turn"
        ))
    finally:
        clear_workspace_scope("write-content-race-turn")

    assert result["code"] == "file_changed"
    assert result["error"] == "Файл изменился во время подтверждения; ничего не записано"
    assert result["written"] is False
    assert target.read_text(encoding="utf-8") == "canary!!"


def test_delete_file_preserves_same_inode_content_changed_during_approval(monkeypatch, tmp_path):
    import os

    from tools import prism_local_tools
    from tools.prism_workspace import clear_workspace_scope, register_workspace_scope

    root = tmp_path / "workspace"
    root.mkdir()
    target = root / "existing.txt"
    target.write_text("approved", encoding="utf-8")
    original_stat = target.stat()
    register_workspace_scope("delete-content-race-turn", root)

    def change_content_during_approval(_tool_name, _paths, *, task_id, preview=""):
        target.write_text("canary!!", encoding="utf-8")
        os.utime(target, ns=(original_stat.st_atime_ns, original_stat.st_mtime_ns))
        current = target.stat()
        assert (current.st_dev, current.st_ino) == (original_stat.st_dev, original_stat.st_ino)
        assert current.st_size == original_stat.st_size
        assert current.st_mtime_ns == original_stat.st_mtime_ns
        return None

    monkeypatch.setattr(prism_local_tools, "request_prism_file_mutation_approval", change_content_during_approval)
    try:
        result = json.loads(prism_local_tools.delete_file_tool(str(target), task_id="delete-content-race-turn"))
    finally:
        clear_workspace_scope("delete-content-race-turn")

    assert result["code"] == "file_changed_deleted"
    assert result["error"] == "Файл изменился во время подтверждения; ничего не удалено"
    assert result["deleted"] is False
    assert target.read_text(encoding="utf-8") == "canary!!"
