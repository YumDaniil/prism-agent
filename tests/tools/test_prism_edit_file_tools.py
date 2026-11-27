"""Targeted Prism file editing: exact-match edit_file and multi_edit.

The tests use a real temporary workspace and the real registry; only the
interactive approval card is replaced, because a headless test has no Prism
window to answer it.
"""

from __future__ import annotations

import hashlib
import json


def _scope(task_id: str, root):
    from tools.prism_workspace import register_workspace_scope

    register_workspace_scope(task_id, root)


def _clear(task_id: str):
    from tools.prism_workspace import clear_workspace_scope

    clear_workspace_scope(task_id)


def _large_file(path, line_count: int = 4000) -> list[str]:
    lines = [f"{index:05d} | ordinary content that must survive the edit\n" for index in range(line_count)]
    lines[line_count // 2] = f"{line_count // 2:05d} | UNIQUE EDIT TARGET\n"
    path.write_text("".join(lines), encoding="utf-8")
    return lines


def test_edit_file_replaces_one_line_in_a_large_file_without_touching_the_rest(monkeypatch, tmp_path):
    import hashlib

    from tools import prism_local_tools
    from tools.prism_auto_approve import APPROVAL_REASON_POLICY, APPROVAL_SOURCE_POLICY

    root = tmp_path / "workspace"
    root.mkdir()
    target = root / "large.txt"
    original_lines = _large_file(target)
    before = target.read_bytes()
    _scope("edit-large", root)
    monkeypatch.setattr(prism_local_tools, "request_prism_file_mutation_approval", lambda *_a, **_k: None)
    try:
        result = json.loads(prism_local_tools.edit_file_tool(
            str(target), "UNIQUE EDIT TARGET", "REPLACED EDIT TARGET", task_id="edit-large"
        ))
    finally:
        _clear("edit-large")

    assert result == {
        "edited": True,
        "path": str(target.resolve()),
        "replacements": 1,
        "bytes_written": target.stat().st_size,
        "approval": "user_once",
        "approval_source": APPROVAL_SOURCE_POLICY,
        "approval_reason": APPROVAL_REASON_POLICY,
        "read_only": False,
    }
    edited_lines = target.read_text(encoding="utf-8").splitlines(keepends=True)
    assert len(edited_lines) == len(original_lines)
    assert edited_lines[2000] == "02000 | REPLACED EDIT TARGET\n"
    # Every other byte is the same: the tool must not normalize line endings,
    # reorder lines, or drop the tail.
    untouched_before = original_lines[:2000] + original_lines[2001:]
    untouched_after = edited_lines[:2000] + edited_lines[2001:]
    assert untouched_after == untouched_before
    assert hashlib.sha256("".join(edited_lines).encode()).digest() != hashlib.sha256(before).digest()


def test_edit_file_reports_missing_old_string_and_writes_nothing(monkeypatch, tmp_path):
    from tools import prism_local_tools

    root = tmp_path / "workspace"
    root.mkdir()
    target = root / "note.txt"
    target.write_text("alpha beta gamma\n", encoding="utf-8")
    _scope("edit-missing", root)
    monkeypatch.setattr(prism_local_tools, "request_prism_file_mutation_approval", lambda *_a, **_k: None)
    try:
        result = json.loads(prism_local_tools.edit_file_tool(
            str(target), "not-present", "replacement", task_id="edit-missing"
        ))
    finally:
        _clear("edit-missing")

    assert result["edited"] is False
    assert result["code"] == "old_string_not_found"
    assert "не найден" in result["error"]
    assert target.read_text(encoding="utf-8") == "alpha beta gamma\n"


def test_edit_file_reports_how_many_times_old_string_occurs(monkeypatch, tmp_path):
    from tools import prism_local_tools

    root = tmp_path / "workspace"
    root.mkdir()
    target = root / "repeats.txt"
    target.write_text("token token token\n", encoding="utf-8")
    _scope("edit-repeats", root)
    monkeypatch.setattr(prism_local_tools, "request_prism_file_mutation_approval", lambda *_a, **_k: None)
    try:
        result = json.loads(prism_local_tools.edit_file_tool(
            str(target), "token", "changed", task_id="edit-repeats"
        ))
    finally:
        _clear("edit-repeats")

    assert result["edited"] is False
    assert result["code"] == "old_string_not_unique"
    assert "встречается 3 раза" in result["error"]
    assert "ровно один раз" in result["error"]
    assert target.read_text(encoding="utf-8") == "token token token\n"


def test_multi_edit_applies_every_edit_with_one_approval_and_preserves_the_file(monkeypatch, tmp_path):
    from tools import prism_local_tools

    root = tmp_path / "workspace"
    root.mkdir()
    target = root / "document.md"
    original_lines = _large_file(target, line_count=3000)
    _scope("multi-edit", root)
    approvals = []

    def approve(tool_name, paths, *, task_id, preview=""):
        approvals.append({"tool_name": tool_name, "paths": list(paths), "preview": preview})
        return None

    monkeypatch.setattr(prism_local_tools, "request_prism_file_mutation_approval", approve)
    try:
        result = json.loads(prism_local_tools.multi_edit_tool(
            str(target),
            [
                {"old_string": "00000 | ordinary content", "new_string": "00000 | HEADER REWRITTEN"},
                {"old_string": "UNIQUE EDIT TARGET", "new_string": "MIDDLE REWRITTEN"},
                {"old_string": "02999 | ordinary content", "new_string": "02999 | FOOTER REWRITTEN"},
            ],
            task_id="multi-edit",
        ))
    finally:
        _clear("multi-edit")

    assert result["edited"] is True
    assert result["replacements"] == 3
    assert len(approvals) == 1
    assert approvals[0]["tool_name"] == "multi_edit"
    assert "HEADER REWRITTEN" in approvals[0]["preview"]
    assert "FOOTER REWRITTEN" in approvals[0]["preview"]
    edited_lines = target.read_text(encoding="utf-8").splitlines(keepends=True)
    assert len(edited_lines) == len(original_lines)
    assert edited_lines[0].startswith("00000 | HEADER REWRITTEN")
    assert edited_lines[1500] == "01500 | MIDDLE REWRITTEN\n"
    assert edited_lines[-1].startswith("02999 | FOOTER REWRITTEN")


def test_multi_edit_is_atomic_when_a_later_edit_does_not_match(monkeypatch, tmp_path):
    from tools import prism_local_tools

    root = tmp_path / "workspace"
    root.mkdir()
    target = root / "atomic.txt"
    original = "first line\nsecond line\nthird line\n"
    target.write_text(original, encoding="utf-8")
    _scope("multi-edit-atomic", root)
    monkeypatch.setattr(prism_local_tools, "request_prism_file_mutation_approval", lambda *_a, **_k: None)
    try:
        result = json.loads(prism_local_tools.multi_edit_tool(
            str(target),
            [
                {"old_string": "first line", "new_string": "FIRST LINE"},
                {"old_string": "missing line", "new_string": "NEVER"},
            ],
            task_id="multi-edit-atomic",
        ))
    finally:
        _clear("multi-edit-atomic")

    assert result["edited"] is False
    assert result["code"] == "old_string_not_found"
    assert "Правка №2" in result["error"]
    assert "не найден" in result["error"]
    assert target.read_text(encoding="utf-8") == original


def test_edit_file_preserves_crlf_and_the_rest_of_the_file(monkeypatch, tmp_path):
    from tools import prism_local_tools

    root = tmp_path / "workspace"
    root.mkdir()
    target = root / "windows.txt"
    target.write_bytes(b"alpha\r\nbeta\r\ngamma\r\n")
    _scope("edit-crlf", root)
    monkeypatch.setattr(prism_local_tools, "request_prism_file_mutation_approval", lambda *_a, **_k: None)
    try:
        result = json.loads(prism_local_tools.edit_file_tool(
            str(target), "beta", "BETA", task_id="edit-crlf"
        ))
    finally:
        _clear("edit-crlf")

    assert result["edited"] is True
    assert target.read_bytes() == b"alpha\r\nBETA\r\ngamma\r\n"


def test_edit_file_does_not_change_content_when_approval_is_denied(monkeypatch, tmp_path):
    from tools import prism_local_tools

    root = tmp_path / "workspace"
    root.mkdir()
    target = root / "keep.txt"
    target.write_text("keep this\n", encoding="utf-8")
    _scope("edit-denied", root)
    monkeypatch.setattr(
        prism_local_tools,
        "request_prism_file_mutation_approval",
        lambda *_a, **_k: "Approval denied",
    )
    try:
        result = json.loads(prism_local_tools.edit_file_tool(
            str(target), "keep", "replace", task_id="edit-denied"
        ))
    finally:
        _clear("edit-denied")

    assert result["edited"] is False
    assert target.read_text(encoding="utf-8") == "keep this\n"


def test_edit_tools_are_registered_in_the_prism_file_write_toolset():
    from tools import prism_local_tools  # noqa: F401 — registers the tools
    from tools.registry import registry
    from toolsets import resolve_toolset

    names = set(resolve_toolset("prism_file_write"))
    assert {"edit_file", "multi_edit", "write_workspace_file"} <= names
    schemas = {definition["function"]["name"]: definition for definition in registry.get_definitions(names)}
    assert schemas["edit_file"]["function"]["parameters"]["required"] == ["path", "old_string", "new_string"]
    assert schemas["multi_edit"]["function"]["parameters"]["required"] == ["path", "edits"]


def test_edit_error_reports_the_resolved_absolute_path(monkeypatch, tmp_path):
    """A failed edit names the absolute path that was checked, not the raw input."""
    from tools import prism_local_tools

    root = tmp_path / "workspace"
    root.mkdir()
    target = root / "note.txt"
    target.write_text("hello\n", encoding="utf-8")
    _scope("edit-error-path", root)
    try:
        result = json.loads(
            prism_local_tools.edit_file_tool(
                path=str(target), old_string="missing", new_string="x", task_id="edit-error-path"
            )
        )
    finally:
        _clear("edit-error-path")

    assert result["code"] == "old_string_not_found"
    assert result["path"] == str(target.resolve())
    assert result["resolved_path"] == str(target.resolve())
