"""0.1.5.14 regressions: stable listings, real terminal cwd, one file mode.

The tests use real temporary directories and the real registry; only the
interactive approval card is replaced, because a headless test has no Prism
window to answer it.  The terminal cases need macOS ``sandbox-exec``.
"""

from __future__ import annotations

import json
import os
import stat
import sys

import pytest

from tools import prism_local_tools, prism_terminal_tool
from tools.prism_workspace import clear_workspace_scope, register_workspace_scope

_MACOS_SANDBOX = pytest.mark.skipif(
    sys.platform != "darwin", reason="the Prism host terminal uses macOS sandbox-exec"
)


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    from gateway import session_context

    root = tmp_path / "workspace"
    root.mkdir()
    register_workspace_scope("01514", root)
    token = session_context._SESSION_PLATFORM.set("prism")
    monkeypatch.setattr(
        prism_local_tools, "request_prism_file_mutation_approval", lambda *_a, **_k: None
    )
    monkeypatch.setattr(
        prism_terminal_tool,
        "request_prism_terminal_approval",
        lambda *_a, **_k: (None, True),
    )
    try:
        yield root
    finally:
        session_context._SESSION_PLATFORM.reset(token)
        clear_workspace_scope("01514")


def _names(payload: dict) -> list[str]:
    return [entry["name"] for entry in payload["entries"]]


def _listing(path, **kwargs) -> dict:
    return json.loads(prism_local_tools.list_directory_tool(str(path), task_id="01514", **kwargs))


# ── 1. list_directory: one deterministic, paginated order ───────────────────


def test_list_directory_sorts_names_case_insensitively_with_folders_in_the_same_alphabet(workspace):
    directory = workspace / "order"
    directory.mkdir()
    # Created in reverse/alphabet-random order on purpose: dirent order is not
    # an order and used to leak this creation sequence to the caller.
    for name in ("zz.txt", "mm.txt", "aa.txt", "Beta", "alpha"):
        (directory / name).write_text(name, encoding="utf-8")

    first = _listing(directory)
    second = _listing(directory)

    expected = sorted(
        ("zz.txt", "mm.txt", "aa.txt", "Beta", "alpha"),
        key=lambda name: (name.casefold(), name),
    )
    assert _names(first) == ["aa.txt", "alpha", "Beta", "mm.txt", "zz.txt"]
    assert _names(first) == expected
    # A repeated call is byte-identical, not merely the same set.
    assert first == second
    assert first["sort"] == "name"


def test_list_directory_offset_pages_are_disjoint_windows_of_the_sorted_list(workspace):
    directory = workspace / "pages"
    directory.mkdir()
    created = ["note-6.txt", "note-2.txt", "note-5.txt", "note-0.txt", "note-4.txt", "note-1.txt", "note-3.txt"]
    for name in created:
        (directory / name).write_text(name, encoding="utf-8")
    expected = [f"note-{index}.txt" for index in range(7)]

    pages = []
    offset = 0
    while True:
        page = _listing(directory, limit=2, offset=offset)
        pages.append(page)
        assert page["offset"] == offset
        if not page["truncated"]:
            break
        assert page["next_offset"] == offset + len(page["entries"])
        offset = page["next_offset"]

    collected = [name for page in pages for name in _names(page)]
    assert collected == expected
    assert len(collected) == len(set(collected))
    assert [len(page["entries"]) for page in pages] == [2, 2, 2, 1]
    assert [page["offset"] for page in pages] == [0, 2, 4, 6]
    # Each page is exactly the corresponding slice of the full listing.
    full = _names(_listing(directory, limit=250))
    for page in pages:
        assert _names(page) == full[page["offset"]: page["offset"] + len(page["entries"])]


def test_list_directory_supports_date_and_size_orders(workspace):
    directory = workspace / "orders"
    directory.mkdir()
    for name, size, mtime in (("a.txt", 1, 300), ("b.txt", 3, 100), ("c.txt", 2, 200)):
        target = directory / name
        target.write_bytes(b"x" * size)
        os.utime(target, (mtime, mtime))
    (directory / "folder").mkdir()
    os.utime(directory / "folder", (50, 50))

    assert _names(_listing(directory)) == ["a.txt", "b.txt", "c.txt", "folder"]
    assert _names(_listing(directory, sort="date")) == ["a.txt", "c.txt", "b.txt", "folder"]
    assert _names(_listing(directory, sort="size")) == ["b.txt", "c.txt", "a.txt", "folder"]
    assert _listing(directory, sort="SIZE")["sort"] == "size"


def test_list_directory_rejects_an_unknown_sort_mode(workspace):
    directory = workspace / "bad-sort"
    directory.mkdir()
    (directory / "a.txt").write_text("a", encoding="utf-8")

    result = _listing(directory, sort="mtime")

    assert result["code"] == "sort_invalid"
    assert "name, date, size" in result["error"]
    assert result["entries"] == []


def test_list_directory_schema_exposes_the_sort_parameter():
    from tools.registry import registry

    entry = registry.get_entry("list_directory")
    properties = entry.schema["parameters"]["properties"]
    assert properties["sort"]["enum"] == ["name", "date", "size"]
    assert properties["sort"]["default"] == "name"


# ── 2. prism_terminal: cwd is where the command finished ────────────────────


def _run(command: str, root, *, workdir=None, timeout=15) -> dict:
    result = json.loads(
        prism_terminal_tool.prism_terminal_tool(
            command, task_id="01514", workdir=str(workdir) if workdir else None, timeout=timeout
        )
    )
    assert result.get("approved") is True, result
    return result


@_MACOS_SANDBOX
def test_terminal_reports_the_cwd_after_cd_inside_the_command(workspace):
    nested = workspace / "nested"
    nested.mkdir()

    result = _run(f"cd {nested} && /bin/pwd", workspace, workdir=workspace)

    assert result["returncode"] == 0, result
    assert result["stdout"].strip() == str(nested.resolve())
    assert result["cwd"] == str(nested.resolve())


@_MACOS_SANDBOX
def test_terminal_reports_cwd_of_a_cd_that_created_a_file_and_keeps_the_exit_code(workspace):
    downloads = workspace / "Downloads"
    downloads.mkdir()

    result = _run("cd Downloads && touch made-here.txt && false", workspace, workdir=workspace)

    assert result["returncode"] == 1
    assert result["cwd"] == str(downloads.resolve())
    assert (downloads / "made-here.txt").exists()


@_MACOS_SANDBOX
def test_terminal_reports_cwd_after_an_explicit_exit(workspace):
    nested = workspace / "nested"
    nested.mkdir()

    result = _run(f"cd {nested} && exit 7", workspace, workdir=workspace)

    assert result["returncode"] == 7
    assert result["cwd"] == str(nested.resolve())


@_MACOS_SANDBOX
def test_terminal_keeps_the_explicit_workdir_when_the_command_does_not_cd(workspace):
    explicit = workspace / "explicit"
    explicit.mkdir()

    result = _run("/bin/pwd", workspace, workdir=explicit)

    assert result["returncode"] == 0
    assert result["cwd"] == str(explicit.resolve())
    assert result["stdout"].strip() == str(explicit.resolve())


@_MACOS_SANDBOX
def test_terminal_instrumentation_does_not_touch_stdout(workspace):
    result = _run("printf terminal-ok", workspace, workdir=workspace)

    assert result["returncode"] == 0
    assert result["stdout"] == "terminal-ok"
    assert result["stderr"] == ""


@_MACOS_SANDBOX
def test_sandboxed_runner_returns_the_final_directory_not_the_start(tmp_path):
    from tools.prism_terminal_tool import run_sandboxed_command

    root = tmp_path / "root"
    deeper = root / "a" / "b"
    deeper.mkdir(parents=True)

    result = run_sandboxed_command("cd a/b && true", root, timeout=10)

    assert result["returncode"] == 0
    assert result["cwd"] == str(deeper.resolve())


# ── 3. One creation mode for every file path ────────────────────────────────


class _Umask:
    def __init__(self, mask: int) -> None:
        self.mask = mask
        self.previous = 0

    def __enter__(self) -> None:
        self.previous = os.umask(self.mask)

    def __exit__(self, *_exc) -> None:
        os.umask(self.previous)


def _mode(path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


def test_write_workspace_file_creates_new_files_with_the_umask_default(workspace):
    target = workspace / "written.txt"

    with _Umask(0o022):
        result = json.loads(prism_local_tools.write_workspace_file_tool(
            str(target), "content\n", task_id="01514"
        ))

    assert result["written"] is True
    assert _mode(target) == 0o644


def test_write_workspace_file_respects_a_restrictive_umask(workspace):
    target = workspace / "private.txt"

    with _Umask(0o077):
        result = json.loads(prism_local_tools.write_workspace_file_tool(
            str(target), "content\n", task_id="01514"
        ))

    assert result["written"] is True
    assert _mode(target) == 0o600


def test_write_workspace_file_keeps_the_mode_of_a_replaced_file(workspace):
    target = workspace / "executable.sh"
    target.write_text("#!/bin/sh\n", encoding="utf-8")
    os.chmod(target, 0o750)

    result = json.loads(prism_local_tools.write_workspace_file_tool(
        str(target), "#!/bin/sh\necho replaced\n", task_id="01514"
    ))

    assert result["written"] is True
    assert _mode(target) == 0o750


def test_edit_file_keeps_the_mode_of_the_edited_file(workspace):
    target = workspace / "edited.txt"
    target.write_text("old\n", encoding="utf-8")
    os.chmod(target, 0o640)

    result = json.loads(prism_local_tools.edit_file_tool(
        str(target), "old", "new", task_id="01514"
    ))

    assert result["edited"] is True
    assert target.read_text(encoding="utf-8") == "new\n"
    assert _mode(target) == 0o640


@_MACOS_SANDBOX
def test_write_edit_and_terminal_agree_on_file_modes(workspace):
    """The three real creation paths at the same umask 022."""
    term_dir = workspace / "terminal"
    term_dir.mkdir()
    written = workspace / "tool.txt"
    edited = workspace / "edited.txt"
    edited.write_text("old\n", encoding="utf-8")
    os.chmod(edited, 0o640)

    with _Umask(0o022):
        write_result = json.loads(prism_local_tools.write_workspace_file_tool(
            str(written), "tool\n", task_id="01514"
        ))
        edit_result = json.loads(prism_local_tools.edit_file_tool(
            str(edited), "old", "new", task_id="01514"
        ))
        term_result = _run("printf terminal > term.txt", workspace, workdir=term_dir)

    assert write_result["written"] is True
    assert edit_result["edited"] is True
    assert term_result["returncode"] == 0

    tool_mode = _mode(written)
    terminal_mode = _mode(term_dir / "term.txt")
    assert tool_mode == terminal_mode == 0o644
    # Editing an existing file preserves what it had, including group read.
    assert _mode(edited) == 0o640
