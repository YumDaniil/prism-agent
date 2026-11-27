"""Git tool: read actions, stdin commits, protected branches, backup-ref rollback."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")


def payload(result: str) -> dict:
    value = json.loads(result)
    assert isinstance(value, dict)
    return value


def git(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True)


@pytest.fixture(autouse=True)
def approve(monkeypatch):
    """A live Prism approval that the user accepts (the approval layer is tested separately)."""
    from tools import prism_ops_common as ops

    monkeypatch.setattr(ops, "request_ops_approval", lambda *a, **k: None)


@pytest.fixture
def make_repo(tmp_path, monkeypatch):
    """Factory: a real git repository inside a registered Prism workspace scope."""
    from tools.prism_workspace import clear_workspace_scope, register_workspace_scope

    created: list[str] = []

    def _make(branch: str = "work", name: str = "repo") -> tuple[Path, str]:
        root = tmp_path / name
        root.mkdir()
        assert git(root, "init", "-b", branch).returncode == 0
        assert git(root, "config", "user.email", "prism@example.com").returncode == 0
        assert git(root, "config", "user.name", "Prism Test").returncode == 0
        task = f"ops-git-{name}"
        register_workspace_scope(task, root)
        created.append(task)
        return root, task

    yield _make
    for task in created:
        clear_workspace_scope(task)


def commit_file(root: Path, task: str, name: str = "a.txt", text: str = "one\n") -> dict:
    from tools.prism_ops_git import git_tool

    (root / name).write_text(text, encoding="utf-8")
    data = payload(
        git_tool("commit", path=".", task_id=task, message=f"add {name}", files=[name])
    )
    assert data["ok"] is True, data
    return data


def commit_cli(root: Path, name: str = "a.txt", text: str = "one\n") -> str:
    """Commit through real git; used where the tool intentionally refuses (protected main)."""
    (root / name).write_text(text, encoding="utf-8")
    assert git(root, "add", "--", name).returncode == 0
    assert git(root, "commit", "-m", f"add {name}").returncode == 0
    return git(root, "rev-parse", "HEAD").stdout.strip()


# ---------------------------------------------------------------------------
# status / diff / log
# ---------------------------------------------------------------------------


def test_status_reports_branch_untracked_and_clean_state(make_repo):
    from tools.prism_ops_git import git_tool

    root, task = make_repo()
    (root / "new.txt").write_text("hello", encoding="utf-8")

    data = payload(git_tool("status", path=".", task_id=task))
    assert data["ok"] is True
    assert data["branch"] == "work"
    assert data["detached"] is False
    assert data["clean"] is False
    assert [item["path"] for item in data["untracked"]] == ["new.txt"]
    assert data["counts"]["untracked"] == 1


def test_status_is_clean_after_a_commit(make_repo):
    from tools.prism_ops_git import git_tool

    root, task = make_repo()
    commit_file(root, task)

    data = payload(git_tool("status", path=".", task_id=task))
    assert data["clean"] is True
    assert data["counts"] == {"staged": 0, "unstaged": 0, "untracked": 0}


def test_diff_shows_the_worktree_patch(make_repo):
    from tools.prism_ops_git import git_tool

    root, task = make_repo()
    commit_file(root, task)
    (root / "a.txt").write_text("two\n", encoding="utf-8")

    data = payload(git_tool("diff", path=".", task_id=task))
    assert data["ok"] is True
    assert data["empty"] is False
    assert "-one" in data["diff"]
    assert "+two" in data["diff"]
    assert data["truncated"] is False
    # The list is the real diff, not the (empty) request filter.
    assert data["files"] == ["a.txt"]
    assert data["changes"] == [
        {"path": "a.txt", "status": "M", "additions": 1, "deletions": 1, "binary": False}
    ]


def test_diff_empty_worktree_reports_no_files(make_repo):
    from tools.prism_ops_git import git_tool

    root, task = make_repo()
    commit_file(root, task)

    data = payload(git_tool("diff", path=".", task_id=task))
    assert data["ok"] is True
    assert data["empty"] is True
    assert data["diff"] == ""
    assert data["files"] == []
    assert data["changes"] == []
    assert data["file_count"] == 0
    assert data["patch_files"] == 0
    assert data["metadata_matches_patch"] is True

    staged = payload(git_tool("diff", path=".", task_id=task, staged=True))
    assert staged["empty"] is True
    assert staged["files"] == []


def test_diff_empty_with_a_path_filter_does_not_echo_the_filter_as_a_file(make_repo):
    """The old failure: ``files`` was the request filter, not the patch contents."""
    from tools.prism_ops_git import git_tool

    root, task = make_repo()
    commit_file(root, task)

    data = payload(git_tool("diff", path=".", task_id=task, files=["a.txt"]))

    assert data["empty"] is True
    assert data["files"] == []
    assert data["file_count"] == 0
    assert data["patch_files"] == 0


def test_diff_files_match_the_real_patch_for_several_files(make_repo):
    from tools.prism_ops_git import git_tool

    root, task = make_repo()
    commit_file(root, task, "a.txt", "one\n")
    commit_file(root, task, "b.txt", "two\n")
    (root / "a.txt").write_text("one changed\n", encoding="utf-8")
    (root / "b.txt").write_text("two\nmore\n", encoding="utf-8")

    data = payload(git_tool("diff", path=".", task_id=task))

    assert data["files"] == ["a.txt", "b.txt"]
    assert data["file_count"] == 2
    assert [change["status"] for change in data["changes"]] == ["M", "M"]
    for change in data["changes"]:
        assert change["binary"] is False
        assert isinstance(change["additions"], int)
        assert isinstance(change["deletions"], int)
        assert f"diff --git a/{change['path']} b/{change['path']}" in data["diff"]
    assert data["patch_files"] == 2
    assert data["metadata_matches_patch"] is True


def test_diff_lists_a_binary_file_without_fake_line_counts(make_repo):
    from tools.prism_ops_git import git_tool

    root, task = make_repo()
    commit_file(root, task, "data.bin", "\x00one\x01\n")
    (root / "data.bin").write_text("\x00two\x01\n", encoding="utf-8")

    data = payload(git_tool("diff", path=".", task_id=task))

    assert data["files"] == ["data.bin"]
    [change] = data["changes"]
    assert change["binary"] is True
    assert change["additions"] is None
    assert change["deletions"] is None
    assert "Binary files a/data.bin and b/data.bin differ" in data["diff"]
    assert data["empty"] is False
    assert data["metadata_matches_patch"] is True


def test_diff_reports_a_rename_with_the_original_path(make_repo):
    from tools.prism_ops_git import git_tool

    root, task = make_repo()
    commit_file(root, task, "old.txt", "same content\n")
    assert git(root, "mv", "old.txt", "new.txt").returncode == 0

    data = payload(git_tool("diff", path=".", task_id=task, staged=True))

    assert data["files"] == ["new.txt"]
    [change] = data["changes"]
    assert change["status"] == "R"
    assert change["original_path"] == "old.txt"
    assert change["additions"] == 0
    assert change["deletions"] == 0
    assert change["binary"] is False
    assert "rename from old.txt" in data["diff"]
    assert "rename to new.txt" in data["diff"]
    assert data["metadata_matches_patch"] is True


def test_diff_reports_a_rename_with_edits_and_their_counts(make_repo):
    from tools.prism_ops_git import git_tool

    root, task = make_repo()
    commit_file(root, task, "old.txt", "one\ntwo\nthree\nfour\nfive\n")
    assert git(root, "mv", "old.txt", "new.txt").returncode == 0
    (root / "new.txt").write_text("one\ntwo\nTHREE\nfour\nfive\n", encoding="utf-8")
    assert git(root, "add", "--", "new.txt").returncode == 0

    data = payload(git_tool("diff", path=".", task_id=task, staged=True))

    [change] = data["changes"]
    assert change["path"] == "new.txt"
    assert change["original_path"] == "old.txt"
    assert change["status"] == "R"
    assert change["additions"] == 1
    assert change["deletions"] == 1
    assert data["metadata_matches_patch"] is True


def test_diff_path_filter_narrows_the_reported_files(make_repo):
    from tools.prism_ops_git import git_tool

    root, task = make_repo()
    commit_file(root, task, "a.txt", "one\n")
    commit_file(root, task, "b.txt", "two\n")
    (root / "a.txt").write_text("one changed\n", encoding="utf-8")
    (root / "b.txt").write_text("two changed\n", encoding="utf-8")

    everything = payload(git_tool("diff", path=".", task_id=task))
    filtered = payload(git_tool("diff", path=".", task_id=task, files=["a.txt"]))

    assert everything["files"] == ["a.txt", "b.txt"]
    assert filtered["files"] == ["a.txt"]
    assert filtered["file_count"] == 1
    assert filtered["patch_files"] == 1
    assert "b.txt" not in filtered["diff"]


def test_diff_truncation_keeps_the_complete_file_list(make_repo):
    from tools.prism_ops_git import git_tool

    root, task = make_repo()
    for name in ("a.txt", "b.txt", "c.txt"):
        commit_file(root, task, name, "one\n")
        (root / name).write_text("two\nthree\nfour\n", encoding="utf-8")

    data = payload(git_tool("diff", path=".", task_id=task, max_lines=2))

    assert data["truncated"] is True
    assert len(data["diff"].splitlines()) <= 2
    # Clipping the patch text must not clip the metadata that explains it.
    assert data["files"] == ["a.txt", "b.txt", "c.txt"]
    assert data["file_count"] == 3


def test_diff_respects_max_lines(make_repo):
    from tools.prism_ops_git import git_tool

    root, task = make_repo()
    commit_file(root, task)
    (root / "a.txt").write_text("\n".join(f"line {i}" for i in range(200)), encoding="utf-8")

    data = payload(git_tool("diff", path=".", task_id=task, max_lines=5))
    assert data["truncated"] is True
    assert len(data["diff"].splitlines()) <= 5


def test_log_returns_commits_newest_first(make_repo):
    from tools.prism_ops_git import git_tool

    root, task = make_repo()
    commit_file(root, task, "a.txt", "a\n")
    first = commit_file(root, task, "b.txt", "b\n")

    data = payload(git_tool("log", path=".", task_id=task, limit=10))
    assert data["ok"] is True
    assert data["count"] == 2
    assert data["commits"][0]["sha"] == first["commit"]
    assert data["commits"][0]["subject"] == "add b.txt"


def test_log_in_an_unborn_repository_is_empty_not_an_error(make_repo):
    from tools.prism_ops_git import git_tool

    _root, task = make_repo()
    data = payload(git_tool("log", path=".", task_id=task))
    assert data["ok"] is True
    assert data["commits"] == []
    assert data["empty_repo"] is True


def test_log_keeps_a_subject_that_contains_the_field_separator(make_repo):
    """A 0x1f inside the subject must not silently drop the whole commit.

    The old parser split on every separator and skipped any line that no longer
    had six fields, so the commit (and its author) vanished from ``log``.
    """
    from tools.prism_ops_git import git_tool

    root, task = make_repo()
    commit_file(root, task)
    (root / "b.txt").write_text("b\n", encoding="utf-8")
    assert git(root, "add", "--", "b.txt").returncode == 0
    assert git(root, "commit", "-m", "subject with \x1f separator").returncode == 0

    data = payload(git_tool("log", path=".", task_id=task, limit=10))

    assert data["count"] == 2
    assert data["commits"][0]["subject"] == "subject with \x1f separator"
    assert data["commits"][0]["author"] == "Prism Test"


# ---------------------------------------------------------------------------
# commit: identity
# ---------------------------------------------------------------------------


def test_commit_env_drops_an_inherited_git_identity(monkeypatch):
    """The Prism process may carry GIT_AUTHOR_*; a user commit must ignore it."""
    from tools.prism_ops_git import _user_git_env

    monkeypatch.setenv("GIT_AUTHOR_NAME", "Prism")
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "prism@localhost")
    monkeypatch.setenv("GIT_COMMITTER_NAME", "Prism")
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "prism@localhost")

    env = _user_git_env()

    assert "GIT_AUTHOR_NAME" not in env
    assert "GIT_AUTHOR_EMAIL" not in env
    assert "GIT_COMMITTER_NAME" not in env
    assert "GIT_COMMITTER_EMAIL" not in env


def test_commit_uses_the_configured_author_and_reports_config(make_repo, monkeypatch):
    from tools.prism_ops_git import git_tool

    root, task = make_repo()
    assert git(root, "config", "user.name", "Prism Selftest").returncode == 0
    # A stale Prism build identity in the environment must not win over the
    # repository's configured user.name.
    monkeypatch.setenv("GIT_AUTHOR_NAME", "Prism")
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "prism@localhost")
    monkeypatch.setenv("GIT_COMMITTER_NAME", "Prism")
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "prism@localhost")

    data = commit_file(root, task)

    assert data["author"] == "Prism Selftest"
    assert data["author_email"] == "prism@example.com"
    assert data["author_source"] == "config"
    assert git(root, "log", "-1", "--format=%an").stdout.strip() == "Prism Selftest"
    assert git(root, "config", "--get", "user.name").stdout.strip() == "Prism Selftest"

    logged = payload(git_tool("log", path=".", task_id=task))
    assert logged["commits"][0]["author"] == "Prism Selftest"
    assert logged["commits"][0]["author_email"] == "prism@example.com"


def test_commit_falls_back_to_prism_without_writing_the_user_config(make_repo, monkeypatch):
    from tools.prism_ops_git import git_tool

    root, task = make_repo()
    assert git(root, "config", "--unset", "user.name").returncode == 0
    assert git(root, "config", "--unset", "user.email").returncode == 0
    # Hide any developer-wide identity so "no configured author" is real.
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")

    data = commit_file(root, task)

    assert data["ok"] is True, data
    assert data["author"] == "Prism"
    assert data["author_email"] == "prism@localhost"
    assert data["author_source"] == "prism"
    # The fallback is per commit: neither the repository nor the global config
    # gained a user.name/user.email.
    assert git(root, "config", "--get", "user.name").returncode != 0
    assert git(root, "config", "--get", "user.email").returncode != 0
    assert git(root, "log", "-1", "--format=%an").stdout.strip() == "Prism"



# ---------------------------------------------------------------------------
# commit: stdin, no option injection, protected main
# ---------------------------------------------------------------------------


def test_commit_message_goes_through_stdin_with_quotes_and_newlines(make_repo):
    from tools.prism_ops_git import git_tool

    root, task = make_repo()
    (root / "a.txt").write_text("one\n", encoding="utf-8")
    message = 'Fix "quoted" & dashed --flag\n\nBody line stays second.\n'

    data = payload(
        git_tool("commit", path=".", task_id=task, message=message, files=["a.txt"])
    )
    assert data["ok"] is True, data
    assert data["subject"] == 'Fix "quoted" & dashed --flag'
    body = git(root, "log", "-1", "--format=%B").stdout.strip()
    assert body == message.strip()
    assert git(root, "rev-parse", "HEAD").stdout.strip() == data["commit"]


def test_commit_message_that_looks_like_an_option_is_not_an_option(make_repo):
    from tools.prism_ops_git import git_tool

    root, task = make_repo()
    (root / "a.txt").write_text("one\n", encoding="utf-8")

    data = payload(
        git_tool("commit", path=".", task_id=task, message="--amend", files=["a.txt"])
    )
    assert data["ok"] is True, data
    assert data["subject"] == "--amend"
    assert git(root, "log", "-1", "--format=%s").stdout.strip() == "--amend"


def test_commit_keeps_hash_lines_in_the_message_body(make_repo):
    from tools.prism_ops_git import git_tool

    root, task = make_repo()
    (root / "a.txt").write_text("one\n", encoding="utf-8")
    message = "Subject\n\n#123 is fixed by this change\n"

    data = payload(
        git_tool("commit", path=".", task_id=task, message=message, files=["a.txt"])
    )
    assert data["ok"] is True, data
    assert "#123 is fixed" in git(root, "log", "-1", "--format=%B").stdout


def test_commit_rejects_an_overlong_message(make_repo):
    from tools.prism_ops_git import git_tool

    root, task = make_repo()
    (root / "a.txt").write_text("one\n", encoding="utf-8")

    data = payload(
        git_tool("commit", path=".", task_id=task, message="x" * 10_001, files=["a.txt"])
    )
    assert data["code"] == "git_message_too_long"
    assert git(root, "log", "--oneline").returncode != 0


def test_commit_approval_preview_contains_the_message_body(make_repo, monkeypatch):
    from tools import prism_ops_common as ops
    from tools.prism_ops_git import git_tool

    root, task = make_repo()
    (root / "a.txt").write_text("one\n", encoding="utf-8")
    seen: dict = {}

    def capture(tool_name, arguments, **kwargs):
        seen.update(arguments)
        return None

    monkeypatch.setattr(ops, "request_ops_approval", capture)
    message = "Subject line\n\nBody detail the person must see.\n"
    data = payload(git_tool("commit", path=".", task_id=task, message=message, files=["a.txt"]))
    assert data["ok"] is True, data
    assert seen["message"].startswith("Subject line")
    assert "Body detail" in seen["message"]
    assert seen["files"] == ["a.txt"]
    assert seen["message_length"] == len(message)


def test_commit_refuses_main_and_leaves_head_untouched(make_repo):
    from tools.prism_ops_git import git_tool

    root, task = make_repo(branch="main", name="main-repo")
    (root / "a.txt").write_text("one\n", encoding="utf-8")
    before = git(root, "rev-parse", "--verify", "HEAD").returncode

    data = payload(
        git_tool("commit", path=".", task_id=task, message="nope", files=["a.txt"])
    )
    assert data["ok"] is False
    assert data["code"] == "git_main_protected"
    assert data["branch"] == "main"
    assert before != 0  # unborn HEAD stayed unborn
    assert git(root, "status", "--porcelain").stdout.strip() == "?? a.txt"


@pytest.mark.parametrize("branch", ["main", "master"])
def test_commit_on_protected_branch_with_changes_but_nothing_added(
    make_repo, monkeypatch, branch
):
    """0.1.6.16 bug: an unstaged edit on main answered git_nothing_to_commit.

    The protected-branch check must run before the staged/emptiness check, so
    the answer is always git_main_protected — and no approval card is shown
    for an action that is already forbidden.
    """
    from tools import prism_ops_common as ops
    from tools.prism_ops_git import git_tool

    root, task = make_repo(branch=branch, name=f"{branch}-unstaged")
    commit_cli(root)
    head = git(root, "rev-parse", "HEAD").stdout.strip()
    (root / "a.txt").write_text("modified but not added\n", encoding="utf-8")
    approvals: list = []
    monkeypatch.setattr(
        ops, "request_ops_approval", lambda *args, **kwargs: approvals.append(args) or None
    )

    data = payload(git_tool("commit", path=".", task_id=task, message="must be refused"))

    assert data["ok"] is False
    assert data["code"] == "git_main_protected"
    assert data["branch"] == branch
    assert "git_nothing_to_commit" not in json.dumps(data, ensure_ascii=False)
    assert approvals == [], "a protected branch must be refused before the approval card"
    assert git(root, "rev-parse", "HEAD").stdout.strip() == head
    # The change is still unstaged and no index entry was created.
    assert git(root, "status", "--porcelain").stdout.rstrip("\n") == " M a.txt"
    assert git(root, "diff", "--cached", "--name-only").stdout.strip() == ""


def test_commit_requires_a_non_empty_message(make_repo):
    from tools.prism_ops_git import git_tool

    root, task = make_repo()
    (root / "a.txt").write_text("one\n", encoding="utf-8")

    data = payload(git_tool("commit", path=".", task_id=task, message="   ", files=["a.txt"]))
    assert data["ok"] is False
    assert data["code"] == "git_commit_message_required"


def test_commit_without_staged_changes_is_refused(make_repo):
    from tools.prism_ops_git import git_tool

    _root, task = make_repo()
    data = payload(git_tool("commit", path=".", task_id=task, message="empty"))
    assert data["ok"] is False
    assert data["code"] == "git_nothing_to_commit"


def test_commit_respects_an_approval_denial(make_repo, monkeypatch):
    from tools import prism_ops_common as ops
    from tools.prism_ops_git import git_tool

    root, task = make_repo()
    (root / "a.txt").write_text("one\n", encoding="utf-8")
    monkeypatch.setattr(ops, "request_ops_approval", lambda *a, **k: "Пользователь запретил действие")
    data = payload(
        git_tool("commit", path=".", task_id=task, message="no", files=["a.txt"])
    )
    assert data["code"] == "approval_denied"
    assert git(root, "log", "--oneline").returncode != 0


# ---------------------------------------------------------------------------
# branches
# ---------------------------------------------------------------------------


def test_branch_list_create_and_switch(make_repo):
    from tools.prism_ops_git import git_tool

    root, task = make_repo()
    commit_file(root, task)

    created = payload(
        git_tool(
            "branch", path=".", task_id=task, branch_action="create", branch="feature/x"
        )
    )
    assert created["ok"] is True, created
    assert created["created"] is True
    assert git(root, "symbolic-ref", "--short", "HEAD").stdout.strip() == "feature/x"

    listed = payload(git_tool("branch", path=".", task_id=task, branch_action="list"))
    names = {item["name"]: item for item in listed["branches"]}
    assert names["feature/x"]["current"] is True
    assert names["work"]["current"] is False

    switched = payload(
        git_tool("branch", path=".", task_id=task, branch_action="switch", branch="work")
    )
    assert switched["ok"] is True
    assert git(root, "symbolic-ref", "--short", "HEAD").stdout.strip() == "work"


def test_branch_switch_with_a_dirty_worktree_reports_gits_files(make_repo):
    """A blocked switch must keep git's full diagnostic and the conflicting paths."""
    from tools.prism_ops_git import git_tool

    root, task = make_repo()
    commit_file(root, task, "a.txt", "base\n")
    commit_file(root, task, "b.txt", "base\n")

    assert git(root, "switch", "-c", "other").returncode == 0
    (root / "a.txt").write_text("other version\n", encoding="utf-8")
    assert git(root, "commit", "-am", "other change").returncode == 0
    assert git(root, "switch", "work").returncode == 0

    (root / "a.txt").write_text("dirty work\n", encoding="utf-8")
    (root / "b.txt").write_text("dirty but not conflicting\n", encoding="utf-8")

    data = payload(
        git_tool("branch", path=".", task_id=task, branch_action="switch", branch="other")
    )
    assert data["ok"] is False
    assert data["code"] == "git_worktree_dirty"
    # Only the file git refuses to overwrite, not every dirty file.
    assert data["files"] == ["a.txt"]
    assert data["file_count"] == 1
    # The whole diagnostic survives; before the fix detail was just "Aborting".
    assert data["detail"] != "Aborting"
    assert "would be overwritten by checkout" in data["detail"]
    assert "a.txt" in data["detail"]
    assert "Aborting" in data["detail"]
    assert "would be overwritten by checkout" in data["stderr"]
    assert "Please commit your changes or stash them" in data["output"]
    assert data["stdout"] == ""
    # Nothing moved.
    assert git(root, "symbolic-ref", "--short", "HEAD").stdout.strip() == "work"


def test_branch_switch_lists_every_blocked_file(make_repo):
    from tools.prism_ops_git import git_tool

    root, task = make_repo()
    commit_file(root, task, "a.txt", "base\n")
    commit_file(root, task, "b.txt", "base\n")

    assert git(root, "switch", "-c", "other").returncode == 0
    (root / "a.txt").write_text("other a\n", encoding="utf-8")
    (root / "b.txt").write_text("other b\n", encoding="utf-8")
    assert git(root, "commit", "-am", "other changes").returncode == 0
    assert git(root, "switch", "work").returncode == 0

    (root / "a.txt").write_text("mine a\n", encoding="utf-8")
    (root / "b.txt").write_text("mine b\n", encoding="utf-8")

    data = payload(
        git_tool("branch", path=".", task_id=task, branch_action="switch", branch="other")
    )
    assert data["code"] == "git_worktree_dirty"
    assert sorted(data["files"]) == ["a.txt", "b.txt"]
    assert data["file_count"] == 2


def test_branch_switch_reports_an_untracked_file_that_would_be_overwritten(make_repo):
    from tools.prism_ops_git import git_tool

    root, task = make_repo()
    commit_file(root, task, "a.txt")
    assert git(root, "switch", "-c", "other").returncode == 0
    (root / "only-on-other.txt").write_text("committed there\n", encoding="utf-8")
    assert git(root, "add", "only-on-other.txt").returncode == 0
    assert git(root, "commit", "-m", "other file").returncode == 0
    assert git(root, "switch", "work").returncode == 0

    (root / "only-on-other.txt").write_text("untracked here\n", encoding="utf-8")

    data = payload(
        git_tool("branch", path=".", task_id=task, branch_action="switch", branch="other")
    )
    assert data["code"] == "git_worktree_dirty"
    assert data["files"] == ["only-on-other.txt"]


def test_branch_rejects_invalid_existing_and_missing_names(make_repo):
    from tools.prism_ops_git import git_tool

    root, task = make_repo()
    commit_file(root, task)

    invalid = payload(
        git_tool("branch", path=".", task_id=task, branch_action="create", branch="bad name")
    )
    assert invalid["code"] == "git_branch_invalid"

    missing = payload(
        git_tool("branch", path=".", task_id=task, branch_action="switch", branch="nope")
    )
    assert missing["code"] == "git_branch_not_found"

    assert payload(
        git_tool("branch", path=".", task_id=task, branch_action="create", branch="work")
    )["code"] == "git_branch_exists"


def test_branch_create_rejects_an_unknown_start_point(make_repo):
    from tools.prism_ops_git import git_tool

    root, task = make_repo()
    commit_file(root, task)
    data = payload(
        git_tool(
            "branch",
            path=".",
            task_id=task,
            branch_action="create",
            branch="feature/y",
            start_point="no-such-rev",
        )
    )
    assert data["code"] == "git_start_point_invalid"


# ---------------------------------------------------------------------------
# rollback
# ---------------------------------------------------------------------------


def test_rollback_requires_a_backup_ref(make_repo):
    from tools.prism_ops_git import git_tool

    root, task = make_repo()
    commit_file(root, task)
    data = payload(git_tool("rollback", path=".", task_id=task, confirm=True))
    assert data["ok"] is False
    assert data["code"] == "git_backup_ref_required"


def test_rollback_creates_a_backup_ref_and_moves_head(make_repo):
    from tools.prism_ops_git import git_tool

    root, task = make_repo()
    commit_file(root, task, "a.txt", "one\n")
    second = commit_file(root, task, "b.txt", "two\n")

    data = payload(
        git_tool(
            "rollback",
            path=".",
            task_id=task,
            target="HEAD~1",
            backup_ref="before-rollback",
            confirm=True,
        )
    )
    assert data["ok"] is True, data
    assert data["previous_head"] == second["commit"]
    assert data["head"] == git(root, "rev-parse", "HEAD").stdout.strip()
    assert git(root, "rev-parse", "refs/prism/backups/before-rollback").stdout.strip() == second["commit"]
    assert not (root / "b.txt").exists()


def test_rollback_refuses_a_dirty_worktree_without_discard(make_repo):
    from tools.prism_ops_git import git_tool

    root, task = make_repo()
    commit_file(root, task, "a.txt", "one\n")
    commit_file(root, task, "b.txt", "two\n")
    head = git(root, "rev-parse", "HEAD").stdout.strip()
    (root / "b.txt").write_text("dirty\n", encoding="utf-8")

    data = payload(
        git_tool(
            "rollback", path=".", task_id=task, target="HEAD~1", backup_ref="dirty", confirm=True
        )
    )
    assert data["code"] == "git_worktree_dirty"
    assert git(root, "rev-parse", "HEAD").stdout.strip() == head
    assert git(root, "rev-parse", "--verify", "refs/prism/backups/dirty").returncode != 0


def test_rollback_discards_changes_only_when_explicitly_allowed(make_repo):
    from tools.prism_ops_git import git_tool

    root, task = make_repo()
    commit_file(root, task, "a.txt", "one\n")
    commit_file(root, task, "b.txt", "two\n")
    (root / "b.txt").write_text("dirty\n", encoding="utf-8")

    data = payload(
        git_tool(
            "rollback",
            path=".",
            task_id=task,
            target="HEAD~1",
            backup_ref="discard",
            discard_changes=True,
            confirm=True,
        )
    )
    assert data["ok"] is True, data
    assert not (root / "b.txt").exists()


def test_rollback_aborts_if_head_moved_during_approval(make_repo, monkeypatch):
    from tools import prism_ops_common as ops
    from tools.prism_ops_git import git_tool

    root, task = make_repo()
    commit_file(root, task, "a.txt", "one\n")
    commit_file(root, task, "b.txt", "two\n")

    def approve_and_commit(*args, **kwargs):
        (root / "late.txt").write_text("late\n", encoding="utf-8")
        assert git(root, "add", "late.txt").returncode == 0
        assert git(root, "commit", "-m", "late").returncode == 0
        return None

    monkeypatch.setattr(ops, "request_ops_approval", approve_and_commit)
    data = payload(
        git_tool(
            "rollback", path=".", task_id=task, target="HEAD~1", backup_ref="raced", confirm=True
        )
    )
    assert data["code"] == "git_head_changed"
    assert git(root, "log", "-1", "--format=%s").stdout.strip() == "late"
    assert git(root, "rev-parse", "--verify", "refs/prism/backups/raced").returncode != 0


def test_rollback_requires_confirm_true(make_repo):
    from tools.prism_ops_git import git_tool

    root, task = make_repo()
    commit_file(root, task, "a.txt", "one\n")
    commit_file(root, task, "b.txt", "two\n")

    data = payload(
        git_tool(
            "rollback", path=".", task_id=task, target="HEAD~1", backup_ref="noconfirm"
        )
    )
    assert data["code"] == "confirmation_required"
    assert git(root, "rev-parse", "--verify", "refs/prism/backups/noconfirm").returncode != 0


def test_rollback_rejects_a_reused_backup_ref_and_a_bad_target(make_repo):
    from tools.prism_ops_git import git_tool

    root, task = make_repo()
    commit_file(root, task, "a.txt", "one\n")
    commit_file(root, task, "b.txt", "two\n")

    first = payload(
        git_tool(
            "rollback", path=".", task_id=task, target="HEAD~1", backup_ref="same", confirm=True
        )
    )
    assert first["ok"] is True
    # Move forward again so the same backup ref is still taken by the first rollback.
    (root / "c.txt").write_text("three\n", encoding="utf-8")
    third = payload(
        git_tool("commit", path=".", task_id=task, message="third", files=["c.txt"])
    )
    assert third["ok"] is True

    again = payload(
        git_tool(
            "rollback", path=".", task_id=task, target="HEAD~1", backup_ref="same", confirm=True
        )
    )
    assert again["code"] == "git_backup_ref_exists"

    bad_target = payload(
        git_tool(
            "rollback", path=".", task_id=task, target="no-such-rev", backup_ref="other", confirm=True
        )
    )
    assert bad_target["code"] == "git_target_invalid"
    assert git(root, "rev-parse", "HEAD").stdout.strip() == third["commit"]


def test_rollback_refuses_main(make_repo):
    from tools.prism_ops_git import git_tool

    root, task = make_repo(branch="main", name="main-rollback")
    commit_cli(root)

    data = payload(
        git_tool(
            "rollback", path=".", task_id=task, target="HEAD~1", backup_ref="x", confirm=True
        )
    )
    assert data["code"] == "git_main_protected"


# ---------------------------------------------------------------------------
# workspace / repository boundaries
# ---------------------------------------------------------------------------


def test_git_refuses_a_path_outside_the_workspace(make_repo, tmp_path):
    from tools.prism_ops_git import git_tool

    _root, task = make_repo()
    outside = tmp_path / "outside"
    outside.mkdir()

    data = payload(git_tool("status", path=str(outside), task_id=task))
    assert data["code"] == "path_outside_workspace"


def test_git_resolves_a_relative_path_from_home_like_the_file_tools(tmp_path, monkeypatch):
    """``Downloads/demo`` must mean ``~/Downloads/demo``, not ``<workspace>/Downloads/demo``."""
    from tools import prism_ops_git as git_module
    from tools.prism_ops_git import git_tool
    from tools.prism_workspace import clear_workspace_scope, register_workspace_scope

    home = tmp_path / "home"
    repo = home / "Downloads" / "demo"
    repo.mkdir(parents=True)
    assert git(repo, "init", "-b", "work").returncode == 0
    monkeypatch.setattr(git_module, "_home_directory", lambda: home)
    task = "ops-git-home-relative"
    # The grant contains home, and the old (wrong) anchor tmp_path/Downloads too.
    register_workspace_scope(task, tmp_path)
    try:
        data = payload(git_tool("status", path="Downloads/demo", task_id=task))
    finally:
        clear_workspace_scope(task)

    assert data["ok"] is True, data
    assert data["branch"] == "work"
    assert data["clean"] is True


def test_git_uses_an_absolute_path_exactly_as_given(make_repo):
    from tools.prism_ops_git import git_tool

    root, task = make_repo()
    data = payload(git_tool("status", path=str(root), task_id=task))
    assert data["ok"] is True, data
    assert data["branch"] == "work"


def test_git_reports_a_directory_that_is_not_a_repository(tmp_path):
    from tools.prism_ops_git import git_tool
    from tools.prism_workspace import clear_workspace_scope, register_workspace_scope

    plain = tmp_path / "plain-root"
    plain.mkdir()
    register_workspace_scope("ops-git-plain", plain)
    try:
        data = payload(git_tool("status", path=".", task_id="ops-git-plain"))
    finally:
        clear_workspace_scope("ops-git-plain")
    assert data["ok"] is False
    assert data["code"] == "git_not_a_repository"


def test_git_rejects_files_outside_the_repository(make_repo):
    from tools.prism_ops_git import git_tool

    root, task = make_repo()
    commit_file(root, task)
    data = payload(
        git_tool("commit", path=".", task_id=task, message="x", files=["../escape.txt"])
    )
    assert data["code"] == "git_pathspec_invalid"


def test_git_rejects_an_unknown_action(make_repo):
    from tools.prism_ops_git import git_tool

    _root, task = make_repo()
    data = payload(git_tool("push", path=".", task_id=task))
    assert data["code"] == "action_invalid"
    assert "push" in data["error"]

def test_rollback_does_not_block_on_untracked_files_and_keeps_them(make_repo):
    from tools.prism_ops_git import git_tool

    root, task = make_repo()
    commit_file(root, task, "a.txt", "one\n")
    commit_file(root, task, "b.txt", "two\n")
    (root / "stray.txt").write_text("mine\n", encoding="utf-8")

    # discard_changes=False: an untracked file is neither restored nor lost, so it
    # must not veto the rollback (reset --hard never touches untracked paths).
    data = payload(
        git_tool(
            "rollback", path=".", task_id=task, target="HEAD~1", backup_ref="keep",
            confirm=True,
        )
    )
    assert data["ok"] is True, data
    assert data["untracked_kept"] == 1
    assert data["discarded_files"] == 0
    assert (root / "stray.txt").read_text(encoding="utf-8") == "mine\n"
    assert not (root / "b.txt").exists()


def test_rollback_still_refuses_when_only_tracked_edits_would_be_lost(make_repo):
    from tools.prism_ops_git import git_tool

    root, task = make_repo()
    commit_file(root, task, "a.txt", "one\n")
    commit_file(root, task, "b.txt", "two\n")
    (root / "b.txt").write_text("dirty\n", encoding="utf-8")
    (root / "stray.txt").write_text("mine\n", encoding="utf-8")

    data = payload(
        git_tool(
            "rollback", path=".", task_id=task, target="HEAD~1", backup_ref="dirty2",
            confirm=True,
        )
    )
    assert data["code"] == "git_worktree_dirty"
    assert data["files"] == 1          # the tracked edit only
    assert data["untracked"] == 1

