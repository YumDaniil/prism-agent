"""Workspace confinement tests for Prism's per-turn local tool scope."""

import pytest


def test_workspace_path_resolves_relative_files_under_the_selected_root(tmp_path):
    from tools.prism_workspace import clear_workspace_scope, register_workspace_scope, resolve_workspace_path

    root = tmp_path / "chosen"
    root.mkdir()
    register_workspace_scope("turn-1", root)
    try:
        assert resolve_workspace_path("notes/today.txt", "turn-1") == root / "notes" / "today.txt"
    finally:
        clear_workspace_scope("turn-1")


def test_workspace_scope_rejects_absolute_and_relative_escape(tmp_path):
    from tools.prism_workspace import clear_workspace_scope, register_workspace_scope, resolve_workspace_path

    root = tmp_path / "chosen"
    root.mkdir()
    outside = tmp_path / "outside.txt"
    register_workspace_scope("turn-2", root)
    try:
        with pytest.raises(PermissionError):
            resolve_workspace_path("../outside.txt", "turn-2")
        with pytest.raises(PermissionError):
            resolve_workspace_path(outside, "turn-2")
    finally:
        clear_workspace_scope("turn-2")


def test_workspace_scope_rejects_symlink_escape(tmp_path):
    from tools.prism_workspace import clear_workspace_scope, register_workspace_scope, resolve_workspace_path

    root = tmp_path / "chosen"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (root / "shortcut").symlink_to(outside, target_is_directory=True)
    register_workspace_scope("turn-3", root)
    try:
        with pytest.raises(PermissionError):
            resolve_workspace_path("shortcut/secret.txt", "turn-3")
    finally:
        clear_workspace_scope("turn-3")


def test_file_tool_path_resolution_uses_the_prism_turn_scope(monkeypatch, tmp_path):
    from gateway import session_context
    from tools.file_tools_paths import _resolve_path_for_task
    from tools.prism_workspace import clear_workspace_scope, register_workspace_scope

    root = tmp_path / "chosen"
    root.mkdir()
    register_workspace_scope("turn-4", root)
    monkeypatch.setattr(
        session_context,
        "get_session_env",
        lambda name, default="": "prism" if name == "HERMES_SESSION_PLATFORM" else default,
    )
    try:
        assert _resolve_path_for_task("inside.txt", "turn-4") == root / "inside.txt"
        with pytest.raises(PermissionError):
            _resolve_path_for_task("../outside.txt", "turn-4")
    finally:
        clear_workspace_scope("turn-4")


def test_file_tool_path_resolution_rejects_external_prism_paths(monkeypatch, tmp_path):
    from gateway import session_context
    from tools.file_tools_paths import _resolve_path_for_task
    from tools.prism_workspace import clear_workspace_scope, register_workspace_scope

    root = tmp_path / "chosen"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (root / "shortcut").symlink_to(outside, target_is_directory=True)
    register_workspace_scope("turn-5", root)
    monkeypatch.setattr(
        session_context,
        "get_session_env",
        lambda name, default="": "prism" if name == "HERMES_SESSION_PLATFORM" else default,
    )
    try:
        with pytest.raises(PermissionError):
            _resolve_path_for_task(str(outside / "secret.txt"), "turn-5")
        with pytest.raises(PermissionError):
            _resolve_path_for_task("shortcut/secret.txt", "turn-5")
    finally:
        clear_workspace_scope("turn-5")


def test_file_tool_path_resolution_fails_closed_without_prism_scope(monkeypatch):
    from gateway import session_context
    from tools.file_tools_paths import _resolve_path_for_task

    monkeypatch.setattr(
        session_context,
        "get_session_env",
        lambda name, default="": "prism" if name == "HERMES_SESSION_PLATFORM" else default,
    )

    with pytest.raises(PermissionError):
        _resolve_path_for_task("inside.txt", "turn-without-scope")


def test_file_tool_path_resolution_fails_closed_when_session_context_is_unavailable(monkeypatch):
    from gateway import session_context
    from tools.file_tools_paths import _resolve_path_for_task

    def unavailable_context(name, default=""):
        raise RuntimeError("session context unavailable")

    monkeypatch.setattr(session_context, "get_session_env", unavailable_context)

    with pytest.raises(PermissionError):
        _resolve_path_for_task("inside.txt", "turn-unknown")


def test_file_tool_path_resolution_preserves_non_prism_behavior(monkeypatch, tmp_path):
    from gateway import session_context
    from tools import file_tools_paths

    root = tmp_path / "normal-workspace"
    root.mkdir()
    monkeypatch.setattr(
        session_context,
        "get_session_env",
        lambda name, default="": "telegram" if name == "HERMES_SESSION_PLATFORM" else default,
    )
    monkeypatch.setattr(file_tools_paths, "_uses_container_paths", lambda task_id: False)
    monkeypatch.setattr(
        file_tools_paths,
        "_resolve_base_dir",
        lambda task_id, *, container_paths: root,
    )

    assert file_tools_paths._resolve_path_for_task("normal.txt", "telegram-turn") == root / "normal.txt"
