"""0.1.5.13: one Russian message per file-tool error, with a machine code.

Pins the three user-visible contracts:
* ``edit_file``/``multi_edit`` decline the occurrence count correctly
  (1 раз, 2-4 раза, 5+ раз, including 11-14);
* every file tool returns a Russian ``error`` plus a stable ``code``;
* the message catalog itself contains no English-only entries.
"""

from __future__ import annotations

import json
import re

import pytest

_CYRILLIC = re.compile(r"[А-Яа-яЁё]")
_ENGLISH_LEAKS = (
    "Select a Prism",
    "File does not exist",
    "Selected path",
    "Only regular",
    "Only UTF-8",
    "Symbolic links",
    "must occur",
    "was not found",
    "occurs ",
    "BLOCKED",
    "non-empty list",
)


def _scope(task_id: str, root) -> None:
    from tools.prism_workspace import register_workspace_scope

    register_workspace_scope(task_id, root)


def _clear(task_id: str) -> None:
    from tools.prism_workspace import clear_workspace_scope

    clear_workspace_scope(task_id)


def _assert_russian(payload: dict) -> None:
    assert isinstance(payload.get("code"), str) and payload["code"], payload
    assert isinstance(payload.get("error"), str) and payload["error"], payload
    assert _CYRILLIC.search(payload["error"]), payload
    for leak in _ENGLISH_LEAKS:
        assert leak not in payload["error"], (leak, payload["error"])


@pytest.mark.parametrize(
    ("count", "word"),
    [
        (1, "раз"),
        (2, "раза"),
        (3, "раза"),
        (4, "раза"),
        (5, "раз"),
        (11, "раз"),
        (12, "раз"),
        (13, "раз"),
        (14, "раз"),
        (21, "раз"),
        (22, "раза"),
        (24, "раза"),
        (25, "раз"),
        (101, "раз"),
        (111, "раз"),
        (112, "раз"),
    ],
)
def test_russian_plural_picks_the_right_form(count, word):
    from prism_core.file_tool_errors import times_ru

    assert times_ru(count) == f"{count} {word}"


@pytest.mark.parametrize(
    ("count", "times"),
    [
        (2, "2 раза"),
        (3, "3 раза"),
        (4, "4 раза"),
        (5, "5 раз"),
        (11, "11 раз"),
        (12, "12 раз"),
        (21, "21 раз"),
        (22, "22 раза"),
    ],
)
def test_edit_file_declines_the_occurrence_count(monkeypatch, tmp_path, count, times):
    from tools import prism_local_tools

    root = tmp_path / "workspace"
    root.mkdir()
    target = root / "repeats.txt"
    target.write_text("x " * count, encoding="utf-8")
    _scope("declension", root)
    monkeypatch.setattr(prism_local_tools, "request_prism_file_mutation_approval", lambda *_a, **_k: None)
    try:
        payload = json.loads(
            prism_local_tools.edit_file_tool(str(target), "x", "y", task_id="declension")
        )
    finally:
        _clear("declension")

    assert payload["edited"] is False
    assert payload["code"] == "old_string_not_unique"
    assert payload["error"] == (
        f"Фрагмент old_string встречается {times} в {target.resolve()}; "
        "он должен встречаться ровно один раз"
    )
    assert target.read_text(encoding="utf-8") == "x " * count


def test_edit_file_message_has_no_english_scaffold(monkeypatch, tmp_path):
    from tools import prism_local_tools

    root = tmp_path / "workspace"
    root.mkdir()
    target = root / "note.txt"
    target.write_text("token token\n", encoding="utf-8")
    _scope("no-english", root)
    monkeypatch.setattr(prism_local_tools, "request_prism_file_mutation_approval", lambda *_a, **_k: None)
    try:
        payload = json.loads(
            prism_local_tools.edit_file_tool(str(target), "token", "changed", task_id="no-english")
        )
    finally:
        _clear("no-english")

    _assert_russian(payload)
    assert "times" not in payload["error"]
    assert "occurs" not in payload["error"]
    assert "exactly once" not in payload["error"]


def test_every_file_tool_error_is_russian_and_coded(tmp_path):
    from tools import prism_local_tools

    root = tmp_path / "workspace"
    root.mkdir()
    file_path = root / "note.txt"
    file_path.write_text("alpha\n", encoding="utf-8")
    _scope("all-errors", root)
    cases = {
        "list_missing": json.loads(
            prism_local_tools.list_directory_tool(str(root / "missing"), task_id="all-errors")
        ),
        "list_file": json.loads(
            prism_local_tools.list_directory_tool(str(file_path), task_id="all-errors")
        ),
        "read_missing": json.loads(
            prism_local_tools.read_workspace_file_tool(str(root / "missing.txt"), task_id="all-errors")
        ),
        "read_directory": json.loads(
            prism_local_tools.read_workspace_file_tool(str(root), task_id="all-errors")
        ),
        "write_missing_parent": json.loads(
            prism_local_tools.write_workspace_file_tool(
                str(root / "nope" / "a.txt"), "x", task_id="all-errors"
            )
        ),
        "write_directory": json.loads(
            prism_local_tools.write_workspace_file_tool(str(root), "x", task_id="all-errors")
        ),
        "edit_missing_file": json.loads(
            prism_local_tools.edit_file_tool(
                str(root / "missing.txt"), "a", "b", task_id="all-errors"
            )
        ),
        "edit_missing_fragment": json.loads(
            prism_local_tools.edit_file_tool(str(file_path), "zzz", "b", task_id="all-errors")
        ),
        "multi_edit_invalid": json.loads(
            prism_local_tools.multi_edit_tool(str(file_path), "not-a-list", task_id="all-errors")
        ),
        "delete_missing": json.loads(
            prism_local_tools.delete_file_tool(str(root / "missing.txt"), task_id="all-errors")
        ),
        "delete_directory": json.loads(
            prism_local_tools.delete_file_tool(str(root), task_id="all-errors")
        ),
    }
    _clear("all-errors")

    for payload in cases.values():
        _assert_russian(payload)

    assert cases["list_missing"]["code"] == "path_not_found"
    assert cases["list_file"]["code"] == "not_a_directory"
    assert cases["read_missing"]["code"] == "file_not_found"
    assert cases["read_directory"]["code"] == "not_a_file"
    assert cases["write_missing_parent"]["code"] == "parent_missing"
    assert cases["write_directory"]["code"] == "directory_write_disabled"
    assert cases["edit_missing_file"]["code"] == "file_not_found"
    assert cases["edit_missing_fragment"]["code"] == "old_string_not_found"
    assert cases["multi_edit_invalid"]["code"] == "edits_required"
    assert cases["delete_missing"]["code"] == "file_not_found"
    assert cases["delete_directory"]["code"] == "directory_delete_disabled"


def test_every_tool_reports_workspace_unavailable_in_russian():
    from tools import prism_local_tools

    cases = [
        json.loads(prism_local_tools.list_directory_tool("/tmp", task_id="absent")),
        json.loads(prism_local_tools.read_workspace_file_tool("/tmp/a.txt", task_id="absent")),
        json.loads(prism_local_tools.write_workspace_file_tool("/tmp/a.txt", "x", task_id="absent")),
        json.loads(prism_local_tools.edit_file_tool("/tmp/a.txt", "a", "b", task_id="absent")),
        json.loads(prism_local_tools.multi_edit_tool("/tmp/a.txt", [], task_id="absent")),
        json.loads(prism_local_tools.delete_file_tool("/tmp/a.txt", task_id="absent")),
    ]

    for index in (0, 1, 2, 3, 5):
        _assert_russian(cases[index])
        assert cases[index]["code"] == "workspace_unavailable"
    # multi_edit validates its argument list before resolving the workspace;
    # an empty list is a Russian argument error, not a workspace error.
    _assert_russian(cases[4])
    assert cases[4]["code"] == "edits_required"


def test_path_outside_scope_is_russian_and_coded(tmp_path):
    from tools import prism_local_tools

    root = tmp_path / "workspace"
    root.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_text("secret", encoding="utf-8")
    _scope("outside", root)
    try:
        payload = json.loads(
            prism_local_tools.read_workspace_file_tool(str(outside), task_id="outside")
        )
    finally:
        _clear("outside")

    _assert_russian(payload)
    assert payload["code"] == "path_outside_workspace"
    assert "вне разрешённой области" in payload["error"]


def test_message_catalog_is_russian_and_names_every_code():
    from prism_core.file_tool_errors import FILE_TOOL_MESSAGES

    assert len(FILE_TOOL_MESSAGES) >= 30
    for code, template in FILE_TOOL_MESSAGES.items():
        assert code == code.lower() and " " not in code, code
        assert _CYRILLIC.search(template), (code, template)
        for leak in _ENGLISH_LEAKS:
            assert leak not in template, (code, leak)
