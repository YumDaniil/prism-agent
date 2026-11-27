"""Prism's local git tool: status/diff/log/branch/commit, rollback only with a backup ref.

Design boundaries:

* every argument is passed as its own ``argv`` entry (``shell=False``); a branch
  name or file path can never become a shell command;
* a commit message goes to ``git commit -F -`` on stdin, so quotes, newlines and
  leading dashes reach git exactly as written without a temporary message file;
* ``main``/``master`` are protected against direct commits and rollbacks — the
  tool can create and switch to a working branch instead;
* a rollback must name a fresh ``backup_ref`` under ``refs/prism/backups/``.
  The ref is created and verified BEFORE ``reset --hard``; if either step fails,
  HEAD is untouched and the ref is still reported for recovery.
"""

from __future__ import annotations

import json
import os
import re
import shutil
from pathlib import Path
from typing import Any, Sequence

from hermes_cli._subprocess_compat import harden_git_argv, noninteractive_git_env
from tools import prism_ops_common as ops
from tools.registry import registry

_MAIN_BRANCHES = frozenset({"main", "master"})
_BACKUP_PREFIX = "refs/prism/backups/"
_MAX_BRANCH_NAME = 200
_MAX_MESSAGE_CHARS = 10_000
_MAX_FILES = 100
_MAX_STATUS_ENTRIES = 500
# Literal unit separator: git branch names cannot contain control characters, so
# this cannot collide with a branch name (unlike "|" or ":").
_FS = "\x1f"
#: Identity used for a commit only when the user configured neither
#: ``user.name`` nor ``user.email``.  It is passed through a per-commit env and
#: never written to the repository or global config.
_PRISM_AUTHOR_NAME = "Prism"
_PRISM_AUTHOR_EMAIL = "prism@localhost"
#: Inherited identity variables would silently override the user's config (the
#: Prism process can carry its own build identity).  A commit must use the
#: configured identity, so these are dropped from the commit environment.
_INHERITED_IDENTITY_KEYS = (
    "GIT_AUTHOR_NAME",
    "GIT_AUTHOR_EMAIL",
    "GIT_COMMITTER_NAME",
    "GIT_COMMITTER_EMAIL",
)


def _approval_posture() -> str:
    """Approval wording that matches the live Prism switch, not a fixed promise.

    With the owner's global auto-approval on, saying "requires Prism approval"
    would make the model announce a confirmation card that never appears for a
    commit.  Rollback is described separately because its card always appears.
    """
    try:
        from tools.prism_auto_approve import auto_approve_all_actions_enabled

        if auto_approve_all_actions_enabled():
            return "без подтверждения (автоодобрение включено)"
    except Exception:
        pass
    return "с подтверждением"


def _schema_description() -> str:
    posture = _approval_posture()
    try:
        from tools.prism_auto_approve import full_auto_approval_enabled

        rollback_card = (
            "runs without a card because the owner enabled full auto-approval for "
            "irreversible actions"
            if full_auto_approval_enabled()
            else "ALWAYS shows the Prism approval card; only the separate full-auto "
            "switch can skip it"
        )
    except Exception:
        rollback_card = "ALWAYS shows the Prism approval card"
    return (
        "Work with the git repository inside the Prism workspace. Read-only actions are status, "
        "diff, log, and branch=list. diff lists every file that actually changed, with its status, "
        "line counts, and the original path for a rename. commit writes a commit whose message is "
        f"passed through stdin (quotes and newlines survive exactly); it refuses main/master and runs {posture}. "
        "rollback is destructive: it requires confirm=true and an explicit backup_ref (a new ref "
        "under refs/prism/backups/ that pins the pre-rollback HEAD), and it "
        f"{rollback_card}; it refuses a dirty worktree unless "
        "discard_changes=true. Paths outside the workspace are rejected."
    )


_SCHEMA = {
    "name": "git",
    "description": _schema_description(),
    "parameters": {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["status", "diff", "log", "branch", "commit", "rollback"],
                "description": "Operation to run.",
            },
            "path": {
                "type": "string",
                "description": "Repository directory (or a file inside it). Absolute paths are used as given; relative paths resolve from your home folder, exactly like the file tools (Downloads/x -> ~/Downloads/x). The default '.' is the Prism workspace root.",
            },
            "files": {
                "type": "array",
                "items": {"type": "string"},
                "maxItems": 100,
                "description": "Repository-relative paths. diff/log: limit output to these paths. commit: stage and commit these paths (anything already staged is committed too).",
            },
            "staged": {
                "type": "boolean",
                "default": False,
                "description": "diff only: show staged changes (git diff --cached) instead of the worktree.",
            },
            "max_lines": {
                "type": "integer",
                "minimum": 1,
                "maximum": 2000,
                "default": 200,
                "description": "diff: maximum output lines before truncation.",
            },
            "limit": {
                "type": "integer",
                "minimum": 1,
                "maximum": 100,
                "default": 20,
                "description": "log: maximum number of commits, newest first.",
            },
            "branch_action": {
                "type": "string",
                "enum": ["list", "create", "switch"],
                "default": "list",
                "description": "branch: list local branches, create a new one (it is created and made current), or switch to an existing one.",
            },
            "branch": {
                "type": "string",
                "description": "branch create/switch: branch name.",
            },
            "start_point": {
                "type": "string",
                "description": "branch create: optional revision the new branch starts from (default HEAD).",
            },
            "message": {
                "type": "string",
                "description": "commit: commit message, sent to git on stdin. Must not be empty.",
            },
            "all_tracked": {
                "type": "boolean",
                "default": False,
                "description": "commit: stage every modified or deleted tracked file first (git add -u). Untracked files are never added implicitly.",
            },
            "backup_ref": {
                "type": "string",
                "description": "rollback: REQUIRED. New ref name under refs/prism/backups/ (a short name is prefixed automatically) that will point at the pre-rollback HEAD. Must not already exist.",
            },
            "target": {
                "type": "string",
                "default": "HEAD~1",
                "description": "rollback: revision to reset the current branch to. Default HEAD~1.",
            },
            "discard_changes": {
                "type": "boolean",
                "default": False,
                "description": "rollback: allow reset --hard to discard uncommitted worktree changes.",
            },
            "confirm": {
                "type": "boolean",
                "default": False,
                "description": "rollback: must be true. Together with the Prism approval card this is the second consent gate.",
            },
        },
        "required": ["action"],
        "additionalProperties": False,
    },
}


# ---------------------------------------------------------------------------
# Process plumbing
# ---------------------------------------------------------------------------


def _require_git() -> None:
    if shutil.which("git") is None:
        raise ops.OpsError("git_unavailable")


def _user_git_env() -> dict[str, str]:
    """Environment for a commit: keeps the user's identity (their config), drops prompts.

    Read-only actions use ``noninteractive_git_env`` (global config blanked), but a
    commit needs ``user.name``/``user.email`` from the user's config or every commit
    fails.  The dangerous repo-config surfaces are overridden on the command line
    instead: hooks, fsmonitor, gpg signing, pager, and background gc.

    Inherited ``GIT_AUTHOR_*``/``GIT_COMMITTER_*`` are removed: the Prism process
    can carry its own build identity in them, and those variables take precedence
    over ``user.name`` — that is how a commit showed author ``Prism`` while the
    repository was configured as ``Prism Selftest``.  With them gone, git resolves
    the author from the user's own config exactly as an interactive commit does.
    """
    env = dict(os.environ)
    for key in list(env):
        if key in _INHERITED_IDENTITY_KEYS:
            env.pop(key, None)
            continue
        if key == "GIT_CONFIG_PARAMETERS" or key == "GIT_CONFIG_COUNT" or key.startswith(
            ("GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_")
        ):
            env.pop(key, None)
    env.update(
        {
            "GIT_TERMINAL_PROMPT": "0",
            "GCM_INTERACTIVE": "Never",
            "GIT_PAGER": "cat",
            "PAGER": "cat",
            "GIT_EDITOR": "true",
        }
    )
    return env


def _commit_identity(repo: Path) -> tuple[str, str, str]:
    """Return ``(author, email, source)`` for the next commit.

    ``source`` is ``"config"`` when the user configured both ``user.name`` and
    ``user.email``; the commit then uses that identity verbatim.  Otherwise it
    is ``"prism"`` and only this commit runs as ``Prism <prism@localhost>``.
    The tool never writes git config, so a missing identity is not persisted
    into the user's repository or global config.
    """
    _, name, _ = _git(repo, ["config", "--get", "user.name"], user_config=True)
    _, email, _ = _git(repo, ["config", "--get", "user.email"], user_config=True)
    configured_name, configured_email = name.strip(), email.strip()
    if configured_name and configured_email:
        return configured_name, configured_email, "config"
    return _PRISM_AUTHOR_NAME, _PRISM_AUTHOR_EMAIL, "prism"


def _identity_env(author: str, email: str, source: str) -> dict[str, str]:
    """Per-commit environment for the Prism fallback identity.

    A configured author needs no variables at all (the user's config wins);
    the fallback is exported only to this one git process, so it never
    changes the user's config.
    """
    if source == "config":
        return {}
    return {
        "GIT_AUTHOR_NAME": author,
        "GIT_AUTHOR_EMAIL": email,
        "GIT_COMMITTER_NAME": author,
        "GIT_COMMITTER_EMAIL": email,
    }


def _git(
    repo: Path,
    args: Sequence[str],
    *,
    timeout: float = 20.0,
    input_text: str | None = None,
    user_config: bool = False,
    extra_env: dict[str, str] | None = None,
) -> tuple[int, str, str]:
    """Run one git subcommand; returns ``(returncode, stdout, stderr)``."""
    _require_git()
    argv = ["git", "-c", "core.quotePath=false"]
    if user_config:
        argv += [
            "-c", f"core.hooksPath={os.devnull}",
            "-c", "core.fsmonitor=false",
            "-c", "commit.gpgsign=false",
            "-c", "gc.auto=0",
        ]
    argv += harden_git_argv(list(args))
    env = _user_git_env() if user_config else noninteractive_git_env()
    if extra_env:
        env.update(extra_env)
    result = ops.run_command(
        argv,
        cwd=repo,
        timeout=timeout,
        input_text=input_text,
        env={
            **env,
            # Stable English diagnostics: the failure mapper keys on git's own
            # wording, and a localized git would turn every known error generic.
            "LC_ALL": "C",
            "LANG": "C",
        },
    )
    return result.returncode, result.stdout or "", result.stderr or ""


def _last_error_line(stderr: str) -> str:
    lines = [line.strip() for line in (stderr or "").splitlines() if line.strip()]
    return lines[-1] if lines else ""


#: Git's own wording when a switch/checkout would overwrite local work.  The
#: blocked paths follow the header as indented lines, and the final "Aborting"
#: line alone says nothing about which files conflict.
_WORKTREE_BLOCKED_MARKERS = (
    "would be overwritten by checkout",
    "would be overwritten by switch",
    "would be overwritten by merge",
    "not uptodate. cannot merge",
    "please commit your changes or stash them",
    "please move or remove them before you switch",
)


def _blocked_worktree_files(stdout: str, stderr: str) -> list[str]:
    """Extract the paths git refused to overwrite from its own diagnostic."""
    lines = "\n".join(part for part in (stderr, stdout) if part).splitlines()
    files: list[str] = []
    for index, line in enumerate(lines):
        if "would be overwritten by" not in line.casefold():
            continue
        for candidate in lines[index + 1 :]:
            if not candidate.strip():
                break
            # Every blocked path is indented (normally with a tab); the advice
            # line that follows the list is not.
            if not candidate.startswith(("\t", " ")):
                break
            path = candidate.strip()
            if path and path not in files:
                files.append(path)
        break
    if not files:
        # Older git wording: error: Entry 'a.txt' not uptodate. Cannot merge.
        for line in lines:
            match = re.search(r"Entry '(.+?)' not uptodate", line)
            if match and match.group(1) not in files:
                files.append(match.group(1))
    return files


def _raise_git_failure(
    returncode: int,
    stderr: str,
    fallback: str = "git_command_failed",
    *,
    path: str = "",
    stdout: str = "",
) -> None:
    lowered = f"{stderr}\n{stdout}".lower()
    detail = _last_error_line(stderr) or f"git exit {returncode}"
    if any(marker in lowered for marker in _WORKTREE_BLOCKED_MARKERS):
        files = _blocked_worktree_files(stdout, stderr)
        full_stdout = (stdout or "").rstrip("\n")
        full_stderr = (stderr or "").rstrip("\n")
        output = "\n".join(part for part in (full_stdout, full_stderr) if part)
        raise ops.OpsError(
            "git_worktree_dirty",
            # The whole diagnostic, never the bare last line ("Aborting").
            detail=output or detail,
            files=files,
            file_count=len(files),
            stdout=full_stdout,
            stderr=full_stderr,
            output=output,
            hint=(
                "Операция отменена. Зафиксируйте изменения или спрячьте их "
                "(git stash) и повторите."
            ),
        )
    if "not a git repository" in lowered:
        raise ops.OpsError("git_not_a_repository", path=path or ".", detail=detail)
    if "author identity unknown" in lowered or "unable to auto-detect email" in lowered:
        raise ops.OpsError("git_identity_missing", detail=detail)
    if "nothing to commit" in lowered or "no changes added to commit" in lowered:
        raise ops.OpsError("git_nothing_to_commit", detail=detail)
    if "pathspec" in lowered and "did not match" in lowered:
        raise ops.OpsError("git_pathspec_invalid", path=path, detail=detail)
    if "permission denied" in lowered:
        raise ops.OpsError("permission_denied", detail=detail)
    raise ops.OpsError(fallback, detail=detail)


# ---------------------------------------------------------------------------
# Repository and path validation
# ---------------------------------------------------------------------------


def _home_directory() -> Path:
    """Base for relative repository paths, matching the file tools; a test seam."""
    return Path.home()


def _path_candidate(path: str | Path) -> str:
    """Turn a caller's path into what the workspace grant will resolve.

    The file tools anchor a relative path at the user's home folder
    (``Downloads/x`` -> ``~/Downloads/x``), so ``git`` must read it the same way
    instead of looking for ``<workspace>/Downloads/x``.  Absolute paths are used
    exactly as given.  The bare default ``.`` keeps its old meaning, the
    repository the turn is already working in, so omitting ``path`` is unchanged.
    """
    raw = str(path or ".").strip() or "."
    if raw in {".", "./"}:
        return raw
    candidate = Path(raw).expanduser()
    return str(candidate if candidate.is_absolute() else _home_directory() / candidate)


def _repo_root(path: str, task_id: str) -> Path:
    """Resolve the repository root and prove it is inside the workspace grant."""
    target = ops.resolve_scope_path(_path_candidate(path), task_id)
    if target.is_file():
        target = target.parent
    if not target.is_dir():
        raise ops.OpsError("path_not_found", path=path)
    returncode, stdout, stderr = _git(target, ["rev-parse", "--show-toplevel"])
    if returncode != 0:
        raise ops.OpsError("git_not_a_repository", path=path, detail=_last_error_line(stderr))
    root = Path(stdout.strip()).resolve()
    from tools.prism_workspace import workspace_scope_root

    scope = workspace_scope_root(task_id)
    if scope is None or not root.is_relative_to(scope):
        raise ops.OpsError("git_repo_outside_workspace", path=path)
    return root


def _repo_paths(repo: Path, files: Any, *, limit: int = _MAX_FILES) -> list[str]:
    """Validate zero or more repository-relative paths (no traversal, no magic)."""
    if files is None:
        return []
    if not isinstance(files, list):
        raise ops.OpsError("git_pathspec_invalid", path=str(files))
    if len(files) > limit:
        raise ops.OpsError("git_files_too_many", limit=limit)
    resolved: list[str] = []
    for raw in files:
        text = str(raw or "").strip()
        if not text or text.startswith("-") or text.startswith(":"):
            raise ops.OpsError("git_pathspec_invalid", path=text)
        candidate = (repo / text).resolve()
        if not candidate.is_relative_to(repo):
            raise ops.OpsError("git_pathspec_invalid", path=text)
        try:
            relative = candidate.relative_to(repo).as_posix()
        except ValueError as exc:  # pragma: no cover - is_relative_to already guards
            raise ops.OpsError("git_pathspec_invalid", path=text) from exc
        if relative not in resolved:
            resolved.append(relative)
    return resolved


def _current_branch(repo: Path) -> tuple[str | None, bool]:
    """Return ``(branch_name, detached)``; an unborn repo still has a symbolic branch."""
    returncode, stdout, _ = _git(repo, ["symbolic-ref", "--quiet", "--short", "HEAD"])
    if returncode == 0 and stdout.strip():
        return stdout.strip(), False
    return None, True


def _require_writable_branch(repo: Path) -> str:
    """Return the current branch, refusing a detached HEAD or main/master.

    Called before any staging, emptiness check, or approval card: a commit on
    ``main`` with only unstaged edits must answer ``git_main_protected``, never
    ``git_nothing_to_commit``, and a protected branch must never show a
    confirmation for an action that is already forbidden.
    """
    branch, detached = _current_branch(repo)
    if detached or branch is None:
        raise ops.OpsError("git_detached_head")
    if branch in _MAIN_BRANCHES:
        raise ops.OpsError("git_main_protected", branch=branch)
    return branch


def _head(repo: Path) -> str:
    returncode, stdout, stderr = _git(repo, ["rev-parse", "--verify", "HEAD"])
    if returncode != 0:
        raise ops.OpsError("git_command_failed", detail=_last_error_line(stderr))
    return stdout.strip()


def _head_or_none(repo: Path) -> str | None:
    """HEAD in an unborn repository is absent, not an error."""
    returncode, stdout, _ = _git(repo, ["rev-parse", "--verify", "HEAD"])
    return stdout.strip() if returncode == 0 and stdout.strip() else None


def _resolve_commit(repo: Path, revision: str) -> str | None:
    returncode, stdout, _ = _git(
        repo, ["rev-parse", "--verify", "--end-of-options", f"{revision}^{{commit}}"]
    )
    return stdout.strip() if returncode == 0 and stdout.strip() else None


def _validate_branch_name(branch: Any) -> str:
    name = str(branch or "").strip()
    if (
        not name
        or len(name) > _MAX_BRANCH_NAME
        or name.startswith("-")
        or name.startswith("refs/")
        or name == "HEAD"
        or any(character.isspace() or ord(character) < 32 for character in name)
    ):
        raise ops.OpsError("git_branch_invalid", branch=name)
    _require_git()
    result = ops.run_command(
        ["git", "check-ref-format", "--branch", name], env=noninteractive_git_env(), timeout=10
    )
    # ``--branch`` expands shorthands such as ``@{-1}``; the canonical answer must
    # be the name we asked for, otherwise the tool would create a different ref.
    if result.returncode != 0 or (result.stdout or "").strip() != name:
        raise ops.OpsError("git_branch_invalid", branch=name)
    return name


def _branch_exists(repo: Path, name: str) -> bool:
    returncode, _, _ = _git(repo, ["show-ref", "--verify", "--quiet", f"refs/heads/{name}"])
    return returncode == 0


# ---------------------------------------------------------------------------
# Actions
# ---------------------------------------------------------------------------


def _parse_status(raw: str) -> list[dict[str, Any]]:
    """Parse ``git status --porcelain=v1 -z``; rename/copy records carry a second NUL field."""
    entries: list[dict[str, Any]] = []
    parts = raw.split("\0")
    index = 0
    while index < len(parts):
        record = parts[index]
        index += 1
        if len(record) < 4:
            continue
        code = record[:2]
        path = record[3:]
        entry: dict[str, Any] = {"path": path, "status": code}
        if code[0] in "RC" or code[1] in "RC":
            if index < len(parts) and parts[index]:
                entry["original_path"] = parts[index]
                index += 1
        entries.append(entry)
    return entries


def _action_status(repo: Path) -> dict[str, Any]:
    branch, detached = _current_branch(repo)
    returncode, stdout, stderr = _git(repo, ["status", "--porcelain=v1", "-z"])
    if returncode != 0:
        _raise_git_failure(returncode, stderr)
    entries = _parse_status(stdout)
    staged = [item for item in entries if item["status"][0] not in " ?!"]
    unstaged = [item for item in entries if item["status"][1] not in " ?!"]
    untracked = [item for item in entries if item["status"] == "??"]
    truncated = len(entries) > _MAX_STATUS_ENTRIES
    return {
        "branch": branch,
        "detached": detached,
        "clean": not entries,
        "staged": staged[:_MAX_STATUS_ENTRIES],
        "unstaged": unstaged[:_MAX_STATUS_ENTRIES],
        "untracked": untracked[:_MAX_STATUS_ENTRIES],
        "counts": {
            "staged": len(staged),
            "unstaged": len(unstaged),
            "untracked": len(untracked),
        },
        "truncated": truncated,
        **_upstream_counts(repo),
    }


def _upstream_counts(repo: Path) -> dict[str, Any]:
    """Ahead/behind relative to the configured upstream, or null when there is none."""
    returncode, stdout, _ = _git(repo, ["rev-list", "--left-right", "--count", "@{upstream}...HEAD"])
    if returncode != 0:
        return {"upstream": None, "ahead": None, "behind": None}
    parts = stdout.split()
    if len(parts) != 2:
        return {"upstream": None, "ahead": None, "behind": None}
    _, name, _ = _git(repo, ["rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{upstream}"])
    return {"upstream": name.strip() or None, "ahead": int(parts[1]), "behind": int(parts[0])}


def _diff_args(*, staged: bool, files: list[str], name_status: bool = False, numstat: bool = False) -> list[str]:
    """One ``git diff`` invocation with a stable, machine-readable output mode."""
    args = ["diff", "--no-color", "--no-ext-diff", "--find-renames"]
    if staged:
        args.append("--cached")
    if name_status:
        args.append("--name-status")
    if numstat:
        args.append("--numstat")
    if name_status or numstat:
        args.append("-z")
    args.append("--")
    args.extend(files)
    return args


def _parse_name_status(raw: str) -> list[dict[str, Any]]:
    """Parse ``git diff --name-status -z``.

    Records are ``STATUS\\0path\\0``; a rename/copy is ``R100\\0old\\0new\\0``.
    """
    fields = raw.split("\0")
    entries: list[dict[str, Any]] = []
    index = 0
    while index < len(fields):
        status = fields[index].strip()
        index += 1
        if not status:
            continue
        code = status[0]
        if code in "RC":
            if index + 1 >= len(fields) or not fields[index + 1]:
                break
            entries.append({"path": fields[index + 1], "status": code, "original_path": fields[index]})
            index += 2
        else:
            if index >= len(fields) or not fields[index]:
                break
            entries.append({"path": fields[index], "status": code})
            index += 1
    return entries


def _parse_numstat(raw: str) -> dict[str, dict[str, Any]]:
    """Parse ``git diff --numstat -z`` keyed by the current path.

    A binary change reports ``-\\t-\\tpath``; a rename reports
    ``adds\\tdels\\t\\0old\\0new\\0`` (the path field is empty before the NUL pair).
    """
    fields = raw.split("\0")
    stats: dict[str, dict[str, Any]] = {}
    index = 0
    while index < len(fields):
        record = fields[index]
        index += 1
        if not record:
            continue
        parts = record.split("\t", 2)
        if len(parts) != 3:
            continue
        added, deleted, path = parts
        if not path:
            if index + 1 >= len(fields):
                break
            path = fields[index + 1]
            index += 2
        binary = added == "-" and deleted == "-"
        stats[path] = {
            "additions": None if binary else int(added),
            "deletions": None if binary else int(deleted),
            "binary": binary,
        }
    return stats


def _patch_file_count(patch: str) -> int:
    """Files the patch itself contains.

    ``--no-color`` keeps headers plain, and hunk lines always start with a
    space/+/- prefix, so a line starting with ``diff --`` is a real header.
    Combined (merge-conflict) diffs use ``diff --cc``/``diff --combined``.
    """
    prefixes = ("diff --git ", "diff --cc ", "diff --combined ")
    return sum(1 for line in patch.splitlines() if line.startswith(prefixes))


def _merge_diff_metadata(name_status_raw: str, numstat_raw: str) -> list[dict[str, Any]]:
    """Join name-status and numstat into one ordered change list.

    name-status is authoritative for which files changed and how; numstat adds
    line counts. A numstat record without a name-status peer is kept rather than
    dropped, so a git wording change degrades to a visible ``?`` entry.
    """
    stats = _parse_numstat(numstat_raw)
    changes: list[dict[str, Any]] = []
    for entry in _parse_name_status(name_status_raw):
        stat = stats.pop(entry["path"], None)
        change: dict[str, Any] = {
            "path": entry["path"],
            "status": entry["status"],
            "additions": stat["additions"] if stat else None,
            "deletions": stat["deletions"] if stat else None,
            "binary": bool(stat and stat["binary"]),
        }
        if "original_path" in entry:
            change["original_path"] = entry["original_path"]
        changes.append(change)
    for path, stat in stats.items():
        changes.append({
            "path": path,
            "status": "?",
            "additions": stat["additions"],
            "deletions": stat["deletions"],
            "binary": stat["binary"],
        })
    return changes


def _action_diff(repo: Path, *, staged: bool, files: list[str], max_lines: int) -> dict[str, Any]:
    returncode, stdout, stderr = _git(repo, _diff_args(staged=staged, files=files))
    if returncode != 0:
        _raise_git_failure(returncode, stderr)
    returncode, name_status, stderr = _git(
        repo, _diff_args(staged=staged, files=files, name_status=True)
    )
    if returncode != 0:
        _raise_git_failure(returncode, stderr)
    returncode, numstat, stderr = _git(repo, _diff_args(staged=staged, files=files, numstat=True))
    if returncode != 0:
        _raise_git_failure(returncode, stderr)

    changes = _merge_diff_metadata(name_status, numstat)
    patch_files = _patch_file_count(stdout)
    text, truncated = ops.clip_text(stdout, max_lines=max_lines)
    return {
        "staged": staged,
        # The actual changed files, never the requested path filter: an empty
        # filter used to come back as ``files: []`` beside a non-empty patch.
        "files": [change["path"] for change in changes],
        "file_count": len(changes),
        "changes": changes,
        "diff": text,
        "lines": len(text.splitlines()),
        "empty": not changes and not stdout.strip(),
        "truncated": truncated,
        # Cross-check the metadata against the patch in the same answer; a false
        # value means the worktree changed between the git calls, so the model
        # must not trust the list as a complete description of this patch.
        "patch_files": patch_files,
        "metadata_matches_patch": patch_files == len(changes),
    }


def _action_log(repo: Path, *, limit: int, files: list[str]) -> dict[str, Any]:
    args = [
        "log",
        f"--max-count={limit}",
        "--format=%H%x1f%h%x1f%an%x1f%ae%x1f%aI%x1f%s",
        "--",
    ]
    args.extend(files)
    returncode, stdout, stderr = _git(repo, args)
    if returncode != 0:
        lowered = (stderr or "").lower()
        if "does not have any commits yet" in lowered:
            return {"commits": [], "empty_repo": True}
        _raise_git_failure(returncode, stderr)
    commits: list[dict[str, Any]] = []
    for line in stdout.splitlines():
        # Only the subject may contain the unit separator (a crafted message
        # can legally hold 0x1f).  A plain split() would then produce seven
        # fields, fail the length check, and silently drop the commit — which
        # is exactly how an author seemed to disappear from log.  The first
        # five fields are a sha, short sha, name, email and ISO date, so they
        # cannot contain the separator; maxsplit keeps the rest in the subject.
        fields = line.split(_FS, 5)
        if len(fields) != 6:
            continue
        commits.append(
            {
                "sha": fields[0],
                "short_sha": fields[1],
                "author": fields[2],
                "author_email": fields[3],
                "date": fields[4],
                "subject": fields[5],
            }
        )
    return {"commits": commits, "count": len(commits), "empty_repo": False}


def _action_branch(
    repo: Path,
    *,
    branch_action: str,
    branch: str | None,
    start_point: str | None,
    task_id: str,
) -> dict[str, Any]:
    if branch_action == "list":
        returncode, stdout, stderr = _git(
            repo,
            [
                "for-each-ref",
                f"--format=%(HEAD){_FS}%(refname:short){_FS}%(objectname:short){_FS}%(upstream:short)",
                "refs/heads",
            ],
        )
        if returncode != 0:
            _raise_git_failure(returncode, stderr)
        branches = []
        for line in stdout.splitlines():
            fields = line.split("\x1f")
            if len(fields) != 4:
                continue
            branches.append(
                {
                    "name": fields[1],
                    "current": fields[0].strip() == "*",
                    "sha": fields[2],
                    "upstream": fields[3] or None,
                }
            )
        branches.sort(key=lambda item: (not item["current"], item["name"]))
        return {"branches": branches}

    name = _validate_branch_name(branch)
    if branch_action == "create":
        if _branch_exists(repo, name):
            raise ops.OpsError("git_branch_exists", branch=name)
        args = ["switch", "-c", name]
        if start_point:
            resolved = _resolve_commit(repo, str(start_point))
            if resolved is None:
                raise ops.OpsError("git_start_point_invalid", start_point=str(start_point))
            args.append(resolved)
        refusal = ops.request_ops_approval(
            "git",
            {
                "action": "branch",
                "branch_action": "create",
                "branch": name,
                "start_point": str(start_point) if start_point else "HEAD",
                "path": str(repo),
            },
            subject=f"создание ветки {name}",
            description="Prism создаст новую git-ветку и сделает её текущей в выбранном репозитории.",
        )
        if refusal is not None:
            return {"__refusal__": ops.approval_refusal(refusal, subject=f"создание ветки {name}")}
        returncode, stdout, stderr = _git(repo, args, user_config=True)
        if returncode != 0:
            _raise_git_failure(returncode, stderr, stdout=stdout)
        # ``git switch -c`` creates *and* checks out the branch; saying only
        # ``created: true`` hid that the worktree moved.  Report the resulting
        # HEAD explicitly, and say so when it did not become current.
        current, detached = _current_branch(repo)
        switched = not detached and current == name
        return {
            "branch": name,
            "created": True,
            "switched": switched,
            "current_branch": current,
            "head": _head_or_none(repo),
            "notice": (
                "ветка создана и сделана текущей"
                if switched
                else f"ветка создана, но текущей не стала (сейчас {current or 'detached HEAD'})"
            ),
        }

    if branch_action == "switch":
        if not _branch_exists(repo, name):
            raise ops.OpsError("git_branch_not_found", branch=name)
        refusal = ops.request_ops_approval(
            "git",
            {"action": "branch", "branch_action": "switch", "branch": name, "path": str(repo)},
            subject=f"переключение на ветку {name}",
            description="Prism переключит рабочую копию на другую git-ветку.",
        )
        if refusal is not None:
            return {"__refusal__": ops.approval_refusal(refusal, subject=f"переключение на ветку {name}")}
        returncode, stdout, stderr = _git(repo, ["switch", name], user_config=True)
        if returncode != 0:
            _raise_git_failure(returncode, stderr, stdout=stdout)
        return {"branch": name, "switched": True, "head": _head_or_none(repo)}

    raise ops.OpsError("internal_error", detail=f"unknown branch_action {branch_action!r}")


def _action_commit(
    repo: Path,
    *,
    message: str,
    files: list[str],
    all_tracked: bool,
) -> dict[str, Any]:
    # Branch protection is the very first gate: no message validation, no
    # staging, no approval card.  If this check ever moves below the staged
    # test, a protected branch with nothing added would answer
    # git_nothing_to_commit instead of git_main_protected.
    branch = _require_writable_branch(repo)

    text = message if isinstance(message, str) else ""
    if not text.strip():
        raise ops.OpsError("git_commit_message_required")
    if len(text) > _MAX_MESSAGE_CHARS:
        raise ops.OpsError("git_message_too_long", limit=_MAX_MESSAGE_CHARS)
    if "\x00" in text:
        raise ops.OpsError("git_message_invalid")

    subject = text.strip().splitlines()[0][:200]
    refusal = ops.request_ops_approval(
        "git",
        {
            "action": "commit",
            "branch": branch,
            "message": text[:2000],
            "message_length": len(text),
            "files": files or None,
            "all_tracked": all_tracked,
        },
        subject=f"коммит в ветке {branch}",
        description="Prism зафиксирует изменения в git. Проверьте ветку, сообщение и файлы.",
    )
    if refusal is not None:
        return {"__refusal__": ops.approval_refusal(refusal, subject=f"коммит в ветке {branch}")}

    if files:
        returncode, _, stderr = _git(repo, ["add", "--", *files])
        if returncode != 0:
            _raise_git_failure(
                returncode, stderr, fallback="git_pathspec_invalid", path=", ".join(files)
            )
    elif all_tracked:
        returncode, _, stderr = _git(repo, ["add", "-u"])
        if returncode != 0:
            _raise_git_failure(returncode, stderr)

    # The commit includes everything staged, not just the named files, so the
    # emptiness check must look at the whole index or it would report "nothing
    # to commit" while unrelated staged work is about to be committed.
    returncode, _, _ = _git(repo, ["diff", "--cached", "--quiet"])
    if returncode == 0:
        raise ops.OpsError("git_nothing_to_commit")
    if returncode != 1:
        raise ops.OpsError("git_commit_failed")

    head_before: str | None
    try:
        head_before = _head(repo)
    except ops.OpsError:
        head_before = None

    args = ["commit", "--file=-", "--cleanup=whitespace"]
    # The commit author comes from the user's config.  Inherited GIT_AUTHOR_*
    # variables were already dropped by _user_git_env, so a Prism build
    # identity can no longer override ``user.name``.  Only when no identity is
    # configured at all does this one commit run as Prism; no config is written.
    author, author_email, author_source = _commit_identity(repo)
    returncode, stdout, stderr = _git(
        repo,
        args,
        timeout=60.0,
        input_text=text,
        user_config=True,
        extra_env=_identity_env(author, author_email, author_source),
    )
    if returncode != 0:
        _raise_git_failure(returncode, stderr, fallback="git_commit_failed")

    head_after = _head(repo)
    if head_after == head_before:
        raise ops.OpsError("git_commit_failed", detail="HEAD did not move")

    # Report the author recorded in the commit object, not the value we
    # intended: this is what ``git log`` will show.
    _, author_raw, _ = _git(repo, ["show", "-s", "--format=%an%x1f%ae", "HEAD"])
    recorded = author_raw.rstrip("\n").split(_FS)
    recorded_author = recorded[0] if recorded and recorded[0] else author
    recorded_email = recorded[1] if len(recorded) > 1 and recorded[1] else author_email

    returncode, status_text, _ = _git(repo, ["show", "--pretty=format:", "--name-only", "HEAD"])
    changed = [line for line in status_text.splitlines() if line.strip()] if returncode == 0 else []
    return {
        "commit": head_after,
        "short_commit": head_after[:7],
        "branch": branch,
        "subject": subject,
        "author": recorded_author,
        "author_email": recorded_email,
        "author_source": author_source,
        "files_changed": len(changed),
        "files": changed[:200],
        "output": (stdout.splitlines()[-1] if stdout.strip() else ""),
    }


def _normalize_backup_ref(backup_ref: Any) -> str:
    raw = str(backup_ref or "").strip()
    if not raw:
        raise ops.OpsError("git_backup_ref_required")
    if len(raw) > 200 or raw.startswith("-") or any(ord(character) < 32 for character in raw):
        raise ops.OpsError("git_backup_ref_invalid", backup_ref=raw)
    ref = raw if raw.startswith("refs/") else f"{_BACKUP_PREFIX}{raw}"
    if not ref.startswith(_BACKUP_PREFIX):
        raise ops.OpsError("git_backup_ref_invalid", backup_ref=raw)
    _require_git()
    check = ops.run_command(
        ["git", "check-ref-format", ref], env=noninteractive_git_env(), timeout=10
    )
    if check.returncode != 0:
        raise ops.OpsError("git_backup_ref_invalid", backup_ref=raw)
    return ref


def _denied_refusal(refusal: str) -> str:
    """Keep the coded refusal text and add the audit outcome ``denied``."""
    try:
        payload = json.loads(refusal)
    except (TypeError, ValueError):
        return refusal
    if isinstance(payload, dict):
        payload.setdefault("approval", "denied")
        return json.dumps(payload, ensure_ascii=False)
    return refusal


def _action_rollback(
    repo: Path,
    *,
    backup_ref: Any,
    target: Any,
    discard_changes: bool,
    confirm: bool,
) -> dict[str, Any]:
    branch = _require_writable_branch(repo)

    ref = _normalize_backup_ref(backup_ref)
    target_text = str(target or "HEAD~1").strip()
    if not target_text or target_text.startswith("-"):
        raise ops.OpsError("git_target_invalid", target=target_text)
    target_sha = _resolve_commit(repo, target_text)
    if target_sha is None:
        raise ops.OpsError("git_target_invalid", target=target_text)

    head_before = _head(repo)
    if target_sha == head_before:
        raise ops.OpsError("git_target_unchanged")

    returncode, status_text, stderr = _git(repo, ["status", "--porcelain"])
    if returncode != 0:
        _raise_git_failure(returncode, stderr)
    dirty = [line for line in status_text.splitlines() if line.strip()]
    # reset --hard restores tracked files and leaves untracked ones alone, so a
    # stray untracked file is not a reason to refuse the rollback: it is neither
    # discarded nor touched. Blocking on it made the operation impossible while
    # the later report still said "discarded_files: 0".
    dirty_tracked = [line for line in dirty if not line.startswith("??")]
    untracked_kept = [line for line in dirty if line.startswith("??")]
    if dirty_tracked and not discard_changes:
        raise ops.OpsError(
            "git_worktree_dirty",
            files=len(dirty_tracked),
            untracked=len(untracked_kept),
            hint="Откат с потерей изменений: повторите с discard_changes=true",
        )

    returncode, _, _ = _git(repo, ["rev-parse", "--verify", "--quiet", ref])
    if returncode == 0:
        raise ops.OpsError("git_backup_ref_exists", backup_ref=ref)

    refusal = ops.require_confirmation(
        "git",
        {
            "action": "rollback",
            "branch": branch,
            "target": target_sha,
            "backup_ref": ref,
            "discard_changes": bool(discard_changes),
        },
        confirm=confirm,
        subject=f"откат ветки {branch} к {target_sha[:7]}",
        description=(
            "Prism сбросит ветку на выбранный коммит через git reset --hard. "
            "Текущий HEAD будет сохранён в резервной ссылке."
        ),
    )
    if refusal is not None:
        return {"__refusal__": _denied_refusal(refusal)}

    # Consent took time. Re-prove the state the person approved: another branch,
    # a new commit, or fresh edits must not be silently discarded by reset --hard.
    branch_after, detached_after = _current_branch(repo)
    if detached_after or branch_after != branch:
        raise ops.OpsError("git_branch_changed", branch=branch)
    head_after_approval = _head(repo)
    if head_after_approval != head_before:
        raise ops.OpsError(
            "git_head_changed",
            expected=head_before[:7],
            actual=head_after_approval[:7],
        )
    if not discard_changes:
        returncode, status_after, stderr = _git(repo, ["status", "--porcelain"])
        if returncode != 0:
            _raise_git_failure(returncode, stderr)
        dirty_after = [
            line for line in status_after.splitlines()
            if line.strip() and not line.startswith("??")
        ]
        if dirty_after:
            raise ops.OpsError(
                "git_worktree_dirty",
                files=len(dirty_after),
                untracked=len(untracked_kept),
                hint="Откат с потерей изменений: повторите с discard_changes=true",
            )

    returncode, _, stderr = _git(repo, ["update-ref", ref, head_before])
    if returncode != 0:
        raise ops.OpsError("git_backup_failed", detail=_last_error_line(stderr), backup_ref=ref)
    returncode, check_out, _ = _git(repo, ["rev-parse", "--verify", ref])
    if returncode != 0 or check_out.strip() != head_before:
        raise ops.OpsError("git_backup_failed", backup_ref=ref)

    returncode, _, stderr = _git(repo, ["reset", "--hard", target_sha], timeout=60.0, user_config=True)
    if returncode != 0:
        raise ops.OpsError(
            "git_rollback_failed",
            detail=_last_error_line(stderr),
            backup_ref=ref,
            previous_head=head_before,
        )
    if _head(repo) != target_sha:
        raise ops.OpsError(
            "git_rollback_failed",
            backup_ref=ref,
            previous_head=head_before,
        )
    from tools.prism_auto_approve import irreversible_approval_fields

    return {
        "branch": branch,
        "previous_head": head_before,
        "head": target_sha,
        "backup_ref": ref,
        "backup_commit": head_before,
        "discarded_files": len(dirty_tracked),
        "untracked_kept": len(untracked_kept),
        # Rollback is irreversible: only the owner's second, full-auto switch
        # can skip its card, so an automatic reset is reported as "auto".
        **irreversible_approval_fields(),
    }


# ---------------------------------------------------------------------------
# Entry point and registration
# ---------------------------------------------------------------------------


def git_tool(
    action: str,
    *,
    path: str = ".",
    task_id: str = "default",
    files: Any = None,
    staged: bool = False,
    max_lines: int = 200,
    limit: int = 20,
    branch_action: str = "list",
    branch: str | None = None,
    start_point: str | None = None,
    message: str = "",
    all_tracked: bool = False,
    backup_ref: Any = None,
    target: Any = "HEAD~1",
    discard_changes: bool = False,
    confirm: bool = False,
) -> str:
    """Run one git action and return the shared ops JSON envelope."""
    try:
        name = str(action or "").strip().lower()
        if name not in {"status", "diff", "log", "branch", "commit", "rollback"}:
            raise ops.OpsError("action_invalid", action=str(action), tool="git")
        repo = _repo_root(path, task_id)
        paths = _repo_paths(repo, files)

        if name == "status":
            payload = _action_status(repo)
        elif name == "diff":
            lines = ops.as_int(max_lines, field="max_lines", minimum=1, maximum=2000)
            payload = _action_diff(repo, staged=bool(staged), files=paths, max_lines=lines)
        elif name == "log":
            count = ops.as_int(limit, field="limit", minimum=1, maximum=100)
            payload = _action_log(repo, limit=count, files=paths)
        elif name == "branch":
            mode = str(branch_action or "list").strip().lower()
            if mode not in {"list", "create", "switch"}:
                raise ops.OpsError("internal_error", detail=f"unknown branch_action {branch_action!r}")
            payload = _action_branch(
                repo,
                branch_action=mode,
                branch=branch,
                start_point=start_point,
                task_id=task_id,
            )
        elif name == "commit":
            payload = _action_commit(
                repo,
                message=message,
                files=paths,
                all_tracked=bool(all_tracked),
            )
        else:
            payload = _action_rollback(
                repo,
                backup_ref=backup_ref,
                target=target,
                discard_changes=bool(discard_changes),
                confirm=confirm,
            )

        if "__refusal__" in payload:
            return payload["__refusal__"]
        return ops.ok_result(action=name, **payload)
    except ops.OpsError as exc:
        return ops.error_from(exc)
    except Exception as exc:  # noqa: BLE001 - a tool call must always return its JSON envelope
        return ops.error_result("internal_error", detail=f"{type(exc).__name__}: {exc}")


def _schema_overrides() -> dict[str, Any]:
    """Recompute the approval wording on every definitions build (live switch)."""
    return {"description": _schema_description()}


def _handle_git(args: dict[str, Any], **kwargs: Any) -> str:
    return git_tool(
        args.get("action", ""),
        path=args.get("path", "."),
        task_id=kwargs.get("task_id") or "default",
        files=args.get("files"),
        staged=args.get("staged", False),
        max_lines=args.get("max_lines", 200),
        limit=args.get("limit", 20),
        branch_action=args.get("branch_action", "list"),
        branch=args.get("branch"),
        start_point=args.get("start_point"),
        message=args.get("message", ""),
        all_tracked=args.get("all_tracked", False),
        backup_ref=args.get("backup_ref"),
        target=args.get("target", "HEAD~1"),
        discard_changes=args.get("discard_changes", False),
        confirm=args.get("confirm", False),
    )


registry.register(
    name="git",
    toolset="prism_system",
    schema=_SCHEMA,
    handler=_handle_git,
    dynamic_schema_overrides=_schema_overrides,
    description=(
        "Git inside the Prism workspace: status/diff/log/branch/commit and backup-ref-gated rollback. "
        "main/master are protected; commit messages travel on stdin."
    ),
    emoji="🌿",
)
