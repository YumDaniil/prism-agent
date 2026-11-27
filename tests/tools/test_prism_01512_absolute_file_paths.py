"""0.1.5.12: file-tool paths are absolute and can be fed straight back.

``Path.relative_to("/")`` drops the leading slash, so in the default whole-disk
scope the tools answered ``Users/…`` instead of ``/Users/…``.  Worse, a
relative answer is not reusable: the file tools anchor a relative input at the
user's home folder, not at the workspace root.  These tests pin the contract on
the real tools — write/read/edit/multi_edit/list/delete return an absolute path
with a leading slash, and that exact string is accepted by the next call.
"""

from __future__ import annotations

import json
from pathlib import Path


def _scope(task_id: str, root) -> None:
    from tools.prism_workspace import register_workspace_scope

    register_workspace_scope(task_id, root)


def _clear(task_id: str) -> None:
    from tools.prism_workspace import clear_workspace_scope

    clear_workspace_scope(task_id)


def _approve(monkeypatch) -> None:
    from tools import prism_local_tools

    monkeypatch.setattr(
        prism_local_tools,
        "request_prism_file_mutation_approval",
        lambda *_args, **_kwargs: None,
    )


def test_display_path_never_drops_the_leading_slash():
    from prism_core.workspace_policy import display_path

    assert display_path("/", Path("/Users/example/Downloads/a.txt")) == "/Users/example/Downloads/a.txt"
    assert display_path("/", Path("/")) == "/"
    # A folder-scoped turn reports the real location too: a relative answer
    # would be resolved from $HOME, not from the workspace root, on the way back.
    assert (
        display_path("/Users/example/project", Path("/Users/example/project/src/a.py"))
        == "/Users/example/project/src/a.py"
    )


def test_device_root_file_tools_return_absolute_paths_and_accept_them_back(monkeypatch, tmp_path):
    from tools import prism_local_tools

    _approve(monkeypatch)
    folder = tmp_path / "prism-absolute"
    folder.mkdir()
    target = folder / "note.txt"
    expected = str(target.resolve())

    _scope("device-absolute", "/")
    try:
        written = json.loads(
            prism_local_tools.write_workspace_file_tool(str(target), "one\n", task_id="device-absolute")
        )
        assert written["written"] is True, written
        assert written["path"] == expected
        assert written["path"].startswith("/")

        # The returned string is a valid input, not a decorative label.
        read = json.loads(
            prism_local_tools.read_workspace_file_tool(written["path"], task_id="device-absolute")
        )
        assert "error" not in read, read
        assert read["path"] == expected
        assert read["path"].startswith("/")
        assert read["content"] == "one"
        assert "numbered_content" not in read

        edited = json.loads(
            prism_local_tools.edit_file_tool(
                read["path"], "one", "two", task_id="device-absolute"
            )
        )
        assert edited["edited"] is True, edited
        assert edited["path"] == expected

        multi = json.loads(
            prism_local_tools.multi_edit_tool(
                edited["path"],
                [{"old_string": "two", "new_string": "three"}],
                task_id="device-absolute",
            )
        )
        assert multi["edited"] is True, multi
        assert multi["path"] == expected
        assert target.read_text(encoding="utf-8") == "three\n"

        listing = json.loads(
            prism_local_tools.list_directory_tool(str(folder), task_id="device-absolute")
        )
        assert "error" not in listing, listing
        assert listing["path"] == str(folder.resolve())
        assert listing["path"].startswith("/")
        assert [entry["name"] for entry in listing["entries"]] == ["note.txt"]

        deleted = json.loads(
            prism_local_tools.delete_file_tool(listing["path"] + "/note.txt", task_id="device-absolute")
        )
        assert deleted["deleted"] is True, deleted
        assert deleted["path"] == expected
        assert not target.exists()
    finally:
        _clear("device-absolute")


def test_folder_scoped_file_tools_return_absolute_paths_and_accept_them_back(monkeypatch, tmp_path):
    from tools import prism_local_tools

    _approve(monkeypatch)
    root = tmp_path / "project"
    root.mkdir()
    target = root / "nested.txt"
    expected = str(target.resolve())

    _scope("project-absolute", root)
    try:
        written = json.loads(
            prism_local_tools.write_workspace_file_tool(str(target), "seed", task_id="project-absolute")
        )
        assert written["written"] is True, written
        assert written["path"] == expected
        assert written["path"].startswith("/")

        read = json.loads(
            prism_local_tools.read_workspace_file_tool(written["path"], task_id="project-absolute")
        )
        assert "error" not in read, read
        assert read["path"] == expected

        folder_listing = json.loads(
            prism_local_tools.list_directory_tool(str(root), task_id="project-absolute")
        )
        assert folder_listing["path"] == str(root.resolve())

        deleted = json.loads(
            prism_local_tools.delete_file_tool(read["path"], task_id="project-absolute")
        )
        assert deleted["deleted"] is True, deleted
        assert deleted["path"] == expected
    finally:
        _clear("project-absolute")
