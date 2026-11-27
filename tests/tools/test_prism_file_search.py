"""Prism file search: content/name search, context, modes, limits and errors."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from tools import prism_file_search as search
from tools.prism_workspace import clear_workspace_scope, register_workspace_scope


def payload(result: str) -> dict:
    value = json.loads(result)
    assert isinstance(value, dict)
    return value


@pytest.fixture
def tree(tmp_path) -> Path:
    root = tmp_path / "project"
    root.mkdir()
    (root / "alpha.py").write_text(
        "first line\nTODO first\nmiddle\nTODO second\nlast line\n", encoding="utf-8"
    )
    (root / "beta.txt").write_text("hello TODO\nnothing\n", encoding="utf-8")
    (root / "gamma.md").write_text("no match here\n", encoding="utf-8")
    return root


class TestContentSearch:
    def test_matches_are_absolute_and_line_numbered(self, tree):
        result = payload(search.search_files_tool("TODO", path=str(tree)))

        assert result["ok"] is True
        assert result["target"] == "content"
        assert result["count"] == 3
        assert [item["line"] for item in result["matches"]] == [2, 4, 1]
        for item in result["matches"]:
            assert Path(item["path"]).is_absolute()
            assert item["path"].startswith(str(tree.resolve()))
            assert "TODO" in item["text"]

    def test_context_before_and_after(self, tree):
        result = payload(
            search.search_files_tool(
                "middle", path=str(tree), context_before=1, context_after=2
            )
        )

        match = result["matches"][0]
        assert match["line"] == 3
        assert match["before"] == [{"line": 2, "text": "TODO first"}]
        assert match["after"] == [
            {"line": 4, "text": "TODO second"},
            {"line": 5, "text": "last line"},
        ]

    def test_shared_context_sets_both_sides(self, tree):
        result = payload(search.search_files_tool("middle", path=str(tree), context=1))

        match = result["matches"][0]
        assert [row["line"] for row in match["before"]] == [2]
        assert [row["line"] for row in match["after"]] == [4]

    def test_files_only_returns_each_file_once(self, tree):
        result = payload(
            search.search_files_tool("TODO", path=str(tree), output_mode="files_only")
        )

        assert result["count"] == 2
        assert [Path(item["path"]).name for item in result["files"]] == [
            "alpha.py",
            "beta.txt",
        ]
        assert "matches" not in result

    def test_count_mode_counts_matching_lines_per_file(self, tree):
        result = payload(
            search.search_files_tool("TODO", path=str(tree), output_mode="count")
        )

        counts = {Path(item["path"]).name: item["count"] for item in result["counts"]}
        assert counts == {"alpha.py": 2, "beta.txt": 1}
        assert result["total_matches"] == 3
        assert result["total_matches_partial"] is False

    def test_file_glob_filters_files(self, tree):
        result = payload(
            search.search_files_tool("TODO", path=str(tree), file_glob="*.py")
        )

        assert result["count"] == 2
        assert {Path(item["path"]).name for item in result["matches"]} == {"alpha.py"}

    def test_brace_glob_is_expanded(self, tree):
        result = payload(
            search.search_files_tool("TODO", path=str(tree), file_glob="*.{py,txt}")
        )

        assert result["count"] == 3

    def test_case_insensitive_mode(self, tree):
        result = payload(
            search.search_files_tool("todo", path=str(tree), case_sensitive=False)
        )

        assert result["count"] == 3

    def test_default_is_case_sensitive(self, tree):
        result = payload(search.search_files_tool("todo", path=str(tree)))

        assert result["count"] == 0


class TestFilePath:
    """``path`` may be one file: search inside it, never report permission denied."""

    def test_content_search_inside_a_single_file(self, tree):
        target = tree / "alpha.py"

        result = payload(search.search_files_tool("TODO", path=str(target)))

        assert result["ok"] is True
        assert result["target"] == "content"
        assert result["count"] == 2
        assert result["root"] == str(target.resolve())
        assert [item["line"] for item in result["matches"]] == [2, 4]
        assert {item["path"] for item in result["matches"]} == {str(target.resolve())}
        assert result["files_scanned"] == 1
        assert result["truncated"] is False

    def test_files_only_and_count_on_a_single_file(self, tree):
        target = tree / "alpha.py"

        files_only = payload(
            search.search_files_tool(
                "TODO", path=str(target), output_mode="files_only"
            )
        )
        counts = payload(
            search.search_files_tool("TODO", path=str(target), output_mode="count")
        )

        assert files_only["files"] == [
            {"path": str(target.resolve()), "size": target.stat().st_size}
        ]
        assert counts["counts"] == [{"path": str(target.resolve()), "count": 2}]
        assert counts["total_matches"] == 2

    def test_context_works_inside_a_single_file(self, tree):
        result = payload(
            search.search_files_tool(
                "middle", path=str(tree / "alpha.py"), context=1
            )
        )

        match = result["matches"][0]
        assert match["line"] == 3
        assert match["before"] == [{"line": 2, "text": "TODO first"}]
        assert match["after"] == [{"line": 4, "text": "TODO second"}]

    def test_file_glob_can_exclude_the_single_file(self, tree):
        result = payload(
            search.search_files_tool(
                "TODO", path=str(tree / "alpha.py"), file_glob="*.txt"
            )
        )

        assert result["ok"] is True
        assert result["count"] == 0
        assert result["matches"] == []

    def test_read_only_file_is_still_searchable(self, tree):
        target = tree / "alpha.py"
        target.chmod(0o444)

        result = payload(search.search_files_tool("TODO", path=str(target)))

        assert result["ok"] is True
        assert result["count"] == 2

    def test_name_search_on_a_single_file(self, tree):
        target = tree / "alpha.py"

        hit = payload(
            search.search_files_tool("alpha", target="files", path=str(target))
        )
        miss = payload(
            search.search_files_tool("beta", target="files", path=str(target))
        )

        assert hit["count"] == 1
        assert hit["root"] == str(target.resolve())
        assert miss["count"] == 0


class TestLimits:
    def test_limit_and_next_offset_page_through_matches(self, tree):
        first = payload(search.search_files_tool("TODO", path=str(tree), limit=2))

        assert first["count"] == 2
        assert first["has_more"] is True
        assert first["truncated"] is True
        assert first["next_offset"] == 2

        second = payload(
            search.search_files_tool("TODO", path=str(tree), limit=2, offset=2)
        )
        assert second["count"] == 1
        assert second["has_more"] is False
        assert "next_offset" not in second

    def test_exact_limit_does_not_claim_more(self, tree):
        result = payload(search.search_files_tool("TODO", path=str(tree), limit=3))

        assert result["count"] == 3
        assert result["has_more"] is False
        assert result["truncated"] is False

    def test_offset_without_limit_skips_rows(self, tree):
        result = payload(
            search.search_files_tool("TODO", path=str(tree), offset=1, limit=1)
        )

        assert result["matches"][0]["line"] == 4


class TestNameSearch:
    def test_glob_finds_files_by_name(self, tree):
        result = payload(
            search.search_files_tool("*.py", target="files", path=str(tree))
        )

        assert result["target"] == "files"
        assert result["count"] == 1
        entry = result["files"][0]
        assert Path(entry["path"]).name == "alpha.py"
        assert Path(entry["path"]).is_absolute()
        assert entry["size"] > 0
        assert entry["modified"]

    def test_substring_finds_files_by_name(self, tree):
        result = payload(
            search.search_files_tool("bet", target="files", path=str(tree))
        )

        assert [Path(item["path"]).name for item in result["files"]] == ["beta.txt"]

    def test_name_search_limit(self, tree):
        result = payload(
            search.search_files_tool("*a*", target="files", path=str(tree), limit=1)
        )

        assert result["count"] == 1
        assert result["has_more"] is True
        assert result["next_offset"] == 1

    def test_glob_can_ignore_case(self, tree):
        (tree / "UPPER.PY").write_text("x\n", encoding="utf-8")
        result = payload(
            search.search_files_tool(
                "*.py", target="files", path=str(tree), case_sensitive=False
            )
        )

        assert {Path(item["path"]).name for item in result["files"]} == {
            "alpha.py",
            "UPPER.PY",
        }


class TestIgnores:
    def test_git_directory_is_ignored(self, tree):
        git = tree / ".git"
        git.mkdir()
        (git / "config").write_text("TODO in git\n", encoding="utf-8")

        result = payload(search.search_files_tool("TODO", path=str(tree)))

        assert all(".git" not in item["path"] for item in result["matches"])

    def test_binary_files_are_skipped(self, tree):
        (tree / "blob.png").write_bytes(b"\x89PNG\r\n\x1a\n\x00TODO")
        result = payload(search.search_files_tool("TODO", path=str(tree)))

        assert result["skipped"]["binary"] >= 1
        assert all(not item["path"].endswith("blob.png") for item in result["matches"])

    def test_symlinked_file_is_not_read(self, tree, tmp_path):
        outside = tmp_path / "outside.txt"
        outside.write_text("TODO secret\n", encoding="utf-8")
        os.symlink(outside, tree / "link.txt")

        result = payload(search.search_files_tool("TODO", path=str(tree)))

        assert all(not item["path"].endswith("link.txt") for item in result["matches"])


class TestErrors:
    def test_empty_pattern_is_russian_and_coded(self, tree):
        result = payload(search.search_files_tool("", path=str(tree)))

        assert result["ok"] is False
        assert result["code"] == "pattern_required"
        assert "Укажите" in result["error"]

    def test_invalid_regex_reports_position(self, tree):
        result = payload(search.search_files_tool("(unclosed", path=str(tree)))

        assert result["ok"] is False
        assert result["code"] == "regex_invalid"
        assert "Некорректное регулярное выражение" in result["error"]

    def test_missing_path(self, tree):
        result = payload(search.search_files_tool("x", path=str(tree / "missing")))

        assert result["code"] == "path_not_found"
        assert str(tree / "missing") in result["error"]

    def test_file_target_matches_the_file_itself(self, tree):
        result = payload(
            search.search_files_tool("*", target="files", path=str(tree / "alpha.py"))
        )

        assert result["ok"] is True
        assert result["count"] == 1
        assert result["files"][0]["path"] == str((tree / "alpha.py").resolve())

    def test_path_that_is_neither_file_nor_directory(self, tmp_path):
        if not hasattr(os, "mkfifo"):
            pytest.skip("mkfifo is unavailable on this platform")
        fifo = tmp_path / "pipe"
        os.mkfifo(fifo)

        result = payload(search.search_files_tool("TODO", path=str(fifo)))

        assert result["ok"] is False
        assert result["code"] == "not_a_file_or_directory"
        assert "не является файлом или папкой" in result["error"]

    def test_outside_workspace_scope_is_denied(self, tree, tmp_path):
        outside = tmp_path / "outside"
        outside.mkdir()
        register_workspace_scope("search-scope", tree)
        try:
            result = payload(
                search.search_files_tool(
                    "TODO", path=str(outside), task_id="search-scope"
                )
            )
        finally:
            clear_workspace_scope("search-scope")

        assert result["code"] == "path_outside_workspace"
        assert "вне разрешённой области" in result["error"]

    @pytest.mark.parametrize("target", ["grep", "find", "content", "files"])
    def test_known_target_aliases_are_accepted(self, tree, target):
        result = payload(
            search.search_files_tool("TODO", target=target, path=str(tree))
        )
        assert "error" not in result

    def test_unknown_target(self, tree):
        result = payload(
            search.search_files_tool("TODO", target="database", path=str(tree))
        )

        assert result["code"] == "target_invalid"

    def test_unknown_output_mode(self, tree):
        result = payload(
            search.search_files_tool("TODO", output_mode="json", path=str(tree))
        )

        assert result["code"] == "output_mode_invalid"

    def test_limit_out_of_range(self, tree):
        result = payload(search.search_files_tool("TODO", path=str(tree), limit=0))

        assert result["code"] == "limit_invalid"

    def test_context_out_of_range(self, tree):
        result = payload(search.search_files_tool("TODO", path=str(tree), context=99))

        assert result["code"] == "context_invalid"

    def test_unreadable_root_is_an_error_not_an_empty_result(self, tree, monkeypatch):
        def deny(_path):
            raise PermissionError("denied")

        monkeypatch.setattr(search.os, "scandir", deny)
        result = payload(search.search_files_tool("TODO", path=str(tree)))

        assert result["code"] == "permission_denied"
        assert "Нет доступа" in result["error"]


def test_search_is_read_only(tree):
    before = {
        path: (path.read_bytes(), path.stat().st_mtime_ns) for path in tree.iterdir()
    }
    payload(
        search.search_files_tool("TODO", path=str(tree), context=2, output_mode="count")
    )
    payload(search.search_files_tool("*", target="files", path=str(tree)))
    after = {
        path: (path.read_bytes(), path.stat().st_mtime_ns) for path in tree.iterdir()
    }

    assert before == after


def test_registry_dispatch_uses_the_prism_handler(tree):
    from tools.registry import registry

    register_workspace_scope("search-dispatch", tree)
    try:
        result = payload(
            registry.dispatch(
                "search_files",
                {"pattern": "TODO", "path": str(tree), "output_mode": "files_only"},
                task_id="search-dispatch",
            )
        )
    finally:
        clear_workspace_scope("search-dispatch")

    assert result["ok"] is True
    assert result["count"] == 2
