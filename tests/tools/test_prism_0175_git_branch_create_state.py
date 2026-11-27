"""0.1.7.5: ``branch create`` says that it also made the branch current.

``git switch -c`` creates *and* checks out.  The old payload
``{branch, created, head}`` looked like a creation-only action, so a caller
could not tell that HEAD moved (and might assume it stayed on the previous
branch).  ``switched``, ``current_branch`` and ``notice`` now state it.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(
    shutil.which("git") is None, reason="git is not installed"
)


def payload(result: str) -> dict:
    value = json.loads(result)
    assert isinstance(value, dict)
    return value


def git(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True)


@pytest.fixture(autouse=True)
def approve(monkeypatch):
    from tools import prism_ops_common as ops

    monkeypatch.setattr(ops, "request_ops_approval", lambda *a, **k: None)


@pytest.fixture
def make_repo(tmp_path):
    from tools.prism_workspace import clear_workspace_scope, register_workspace_scope

    created: list[str] = []

    def _make(branch: str = "work", name: str = "repo") -> tuple[Path, str]:
        root = tmp_path / name
        root.mkdir()
        assert git(root, "init", "-b", branch).returncode == 0
        assert git(root, "config", "user.email", "prism@example.com").returncode == 0
        assert git(root, "config", "user.name", "Prism Test").returncode == 0
        task = f"ops-git-0175-{name}"
        register_workspace_scope(task, root)
        created.append(task)
        return root, task

    yield _make
    for task in created:
        clear_workspace_scope(task)


def commit_file(root: Path, name: str = "a.txt") -> str:
    (root / name).write_text("one\n", encoding="utf-8")
    assert git(root, "add", "--", name).returncode == 0
    assert git(root, "commit", "-m", f"add {name}").returncode == 0
    return git(root, "rev-parse", "HEAD").stdout.strip()


def test_branch_create_reports_that_it_became_current(make_repo):
    from tools.prism_ops_git import git_tool

    root, task = make_repo()
    head = commit_file(root)

    data = payload(
        git_tool(
            "branch", path=".", task_id=task, branch_action="create", branch="feature/x"
        )
    )

    assert data["ok"] is True, data
    assert data["branch"] == "feature/x"
    assert data["created"] is True
    assert data["switched"] is True
    assert data["current_branch"] == "feature/x"
    assert data["notice"] == "ветка создана и сделана текущей"
    assert data["head"] == head
    # The claim matches the repository, not just the payload.
    assert git(root, "symbolic-ref", "--short", "HEAD").stdout.strip() == "feature/x"


def test_branch_create_from_a_start_point_is_also_current(make_repo):
    from tools.prism_ops_git import git_tool

    root, task = make_repo()
    first = commit_file(root, "a.txt")
    commit_file(root, "b.txt")

    data = payload(
        git_tool(
            "branch",
            path=".",
            task_id=task,
            branch_action="create",
            branch="hotfix/old",
            start_point=first,
        )
    )

    assert data["created"] is True
    assert data["switched"] is True
    assert data["current_branch"] == "hotfix/old"
    assert data["head"] == first
    assert data["notice"] == "ветка создана и сделана текущей"
    assert git(root, "symbolic-ref", "--short", "HEAD").stdout.strip() == "hotfix/old"


def test_branch_create_in_an_unborn_repository_is_current(make_repo):
    from tools.prism_ops_git import git_tool

    root, task = make_repo()

    data = payload(
        git_tool(
            "branch", path=".", task_id=task, branch_action="create", branch="first"
        )
    )

    assert data["created"] is True
    assert data["switched"] is True
    assert data["current_branch"] == "first"
    assert data["head"] is None  # no commit yet, not an error
    assert data["notice"] == "ветка создана и сделана текущей"
    assert git(root, "symbolic-ref", "--short", "HEAD").stdout.strip() == "first"


def test_switched_is_derived_from_head_not_hardcoded(make_repo, monkeypatch):
    """If the checkout ever stops moving HEAD, the payload must not claim it did."""
    from tools import prism_ops_git

    root, task = make_repo()
    commit_file(root)

    real_current_branch = prism_ops_git._current_branch
    monkeypatch.setattr(
        prism_ops_git,
        "_current_branch",
        lambda repo: ("work", False),
    )

    data = payload(
        prism_ops_git.git_tool(
            "branch", path=".", task_id=task, branch_action="create", branch="feature/z"
        )
    )

    assert data["created"] is True
    assert data["switched"] is False
    assert data["current_branch"] == "work"
    assert data["notice"] != "ветка создана и сделана текущей"
    assert "не стала" in data["notice"]
    # The branch really exists; only the reported HEAD state is simulated.
    assert real_current_branch(root) == ("feature/z", False)
