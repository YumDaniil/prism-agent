"""0.1.7.5: backup_control resolves every relative path from the user's home folder.

``Downloads/x`` must mean ``~/Downloads/x`` like every other Prism file tool, not
``<workspace>/Downloads/x``; absolute paths stay exactly as given.  The grant
still confines the result, so a path outside it is still refused.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tools import prism_ops_backup as backup
from tools.prism_workspace import clear_workspace_scope, register_workspace_scope


def payload(result: str) -> dict:
    value = json.loads(result)
    assert isinstance(value, dict)
    return value


@pytest.fixture
def home_scope(tmp_path, monkeypatch):
    """A fake home inside the grant; the old workspace anchor has no Downloads."""
    home = tmp_path / "home"
    (home / "Downloads").mkdir(parents=True)
    monkeypatch.setattr(backup, "_home_directory", lambda: home)
    task_id = f"backup-home-{id(home)}"
    register_workspace_scope(task_id, tmp_path)
    try:
        yield home, task_id
    finally:
        clear_workspace_scope(task_id)


@pytest.fixture
def approve(monkeypatch):
    calls: list[dict] = []

    def fake(tool_name, arguments, *, subject=None, description=None):
        calls.append({"tool": tool_name, "arguments": dict(arguments), "subject": subject})
        return None

    monkeypatch.setattr(backup.ops, "request_ops_approval", fake)
    return calls


def make_project(root: Path) -> Path:
    source = root / "Проект"
    (source / "sub").mkdir(parents=True)
    (source / "a.txt").write_text("hello\n", encoding="utf-8")
    (source / "sub" / "b.txt").write_text("world\n", encoding="utf-8")
    return source


def test_create_list_preview_restore_from_home_relative_downloads(home_scope, approve):
    home, task_id = home_scope
    make_project(home / "Downloads")
    (home / "Downloads" / "backups").mkdir()

    created = payload(
        backup.backup_control_tool(
            "create",
            source="Downloads/Проект",
            destination="Downloads/backups",
            name="home-copy",
            task_id=task_id,
        )
    )

    assert created["ok"] is True, created
    archive = (home / "Downloads" / "backups" / "home-copy.tar.gz").resolve()
    assert Path(created["archive"]) == archive
    assert not (home.parent / "Downloads").exists(), "old workspace anchor must stay untouched"

    listed = payload(
        backup.backup_control_tool("list", destination="Downloads/backups", task_id=task_id)
    )
    assert listed["ok"] is True, listed
    assert listed["folder"] == str((home / "Downloads" / "backups").resolve())
    assert [row["name"] for row in listed["backups"]] == ["home-copy.tar.gz"]
    assert listed["backups"][0]["readable"] is True

    restored = home / "Downloads" / "restored"
    restored.mkdir()
    previewed = payload(
        backup.backup_control_tool(
            "preview",
            archive="Downloads/backups/home-copy.tar.gz",
            destination="Downloads/restored",
            task_id=task_id,
        )
    )
    assert previewed["ok"] is True, previewed
    assert previewed["destination"]["status"] == "ready"
    assert previewed["destination"]["path"] == str(restored.resolve())
    assert previewed["nothing_written"] is True
    assert list(restored.iterdir()) == []

    data = payload(
        backup.backup_control_tool(
            "restore",
            archive="Downloads/backups/home-copy.tar.gz",
            destination="Downloads/restored",
            confirm=True,
            task_id=task_id,
        )
    )

    assert data["ok"] is True, data
    assert data["verified"] is True and data["file_count"] == 2
    assert (restored / "a.txt").read_text(encoding="utf-8") == "hello\n"
    assert (restored / "sub" / "b.txt").read_text(encoding="utf-8") == "world\n"
    assert len(approve) == 1
    assert approve[0]["arguments"]["archive"] == str(archive)
    assert approve[0]["arguments"]["destination"] == str(restored.resolve())


def test_absolute_paths_are_used_exactly_as_given(home_scope):
    home, task_id = home_scope
    outside_home = home.parent / "outside"
    source = make_project(outside_home)
    backups = outside_home / "backups"
    backups.mkdir()

    created = payload(
        backup.backup_control_tool(
            "create",
            source=str(source),
            destination=str(backups),
            name="absolute-copy",
            format="zip",
            task_id=task_id,
        )
    )

    assert created["ok"] is True, created
    assert Path(created["archive"]) == (backups / "absolute-copy.zip").resolve()
    assert created["source"] == str(source.resolve())


def test_missing_relative_destination_names_the_home_path(home_scope):
    home, task_id = home_scope

    data = payload(
        backup.backup_control_tool(
            "list", destination="Downloads/no-such-folder", task_id=task_id
        )
    )

    assert data["ok"] is False
    assert data["code"] == "backup_destination_missing"
    assert str((home / "Downloads" / "no-such-folder").resolve()) in data["error"]


def test_missing_relative_source_reports_the_home_path(home_scope):
    home, task_id = home_scope
    (home / "Downloads" / "backups").mkdir()

    data = payload(
        backup.backup_control_tool(
            "create",
            source="Downloads/no-such-folder",
            destination="Downloads/backups",
            task_id=task_id,
        )
    )

    assert data["code"] == "path_not_found"
    assert str((home / "Downloads" / "no-such-folder").resolve()) in data["error"]


def test_list_without_a_destination_lists_the_home_folder(home_scope):
    home, task_id = home_scope
    (home / "copy.zip").write_bytes(b"not a prism archive")

    data = payload(backup.backup_control_tool("list", task_id=task_id))

    assert data["ok"] is True, data
    assert data["folder"] == str(home.resolve())
    assert [row["name"] for row in data["backups"]] == ["copy.zip"]


def test_relative_paths_still_cannot_escape_the_workspace_grant(tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / "Downloads").mkdir(parents=True)
    monkeypatch.setattr(backup, "_home_directory", lambda: home)
    grant = tmp_path / "grant"
    (grant / "backups").mkdir(parents=True)
    task_id = f"backup-home-grant-{id(home)}"
    register_workspace_scope(task_id, grant)
    try:
        data = payload(
            backup.backup_control_tool(
                "create",
                source="../home/Downloads",
                destination="backups",
                task_id=task_id,
            )
        )
    finally:
        clear_workspace_scope(task_id)

    assert data["ok"] is False
    assert data["code"] == "path_outside_workspace"


def test_schema_documents_home_relative_paths():
    description = backup._SCHEMA["description"].lower()
    assert "home folder" in description
    assert "absolute path" in description
    assert "~/downloads/photos" in description

    properties = backup._SCHEMA["parameters"]["properties"]
    for name in ("source", "destination", "archive"):
        assert "home folder" in properties[name]["description"].lower(), name
