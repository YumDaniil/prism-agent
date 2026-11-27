"""Seed Prism's user skill library with the built-in starter pack.

Why the library was empty: the packaged app ships Python packages only, so
``<runtime home>/skills`` was created empty and ``skills_list`` correctly
reported "No skills found". The starter pack lives inside ``prism_cli`` (which
IS copied into the bundle), and is installed once per runtime home without ever
overwriting a skill the user already has.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Mapping

_BUILTIN_DIR = Path(__file__).resolve().parent / "builtin_skills"
_SKILL_FILE = "SKILL.md"
_SKIP_DIRS = frozenset({"__pycache__", ".git"})


def builtin_skills_dir() -> Path:
    return _BUILTIN_DIR


def _target_home(home: str | os.PathLike[str] | None) -> Path:
    if home is not None:
        return Path(home).expanduser()
    try:
        from hermes_constants import get_hermes_home

        return Path(get_hermes_home()).expanduser()
    except Exception:
        return Path(os.environ.get("HERMES_HOME") or Path.home() / ".hermes").expanduser()


def _copy_skill(source: Path, target: Path) -> bool:
    """Copy one skill folder without following links; False when it already exists."""
    if (target / _SKILL_FILE).exists():
        return False
    created = False
    for entry in source.rglob("*"):
        if any(part in _SKIP_DIRS for part in entry.relative_to(source).parts):
            continue
        if entry.is_symlink():
            continue
        relative = entry.relative_to(source)
        destination = target / relative
        if entry.is_dir():
            destination.mkdir(parents=True, exist_ok=True)
            continue
        if not entry.is_file():
            continue
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(entry, destination)
        created = True
    return created


def ensure_builtin_skills(
    home: str | os.PathLike[str] | None = None,
    *,
    environ: Mapping[str, str] | None = None,
) -> int:
    """Install the starter pack into ``<home>/skills``; returns the number copied.

    Only runs for a Prism process (the shared Hermes CLI owns its own library),
    and is a no-op when the pack is missing or the target already has skills.
    """
    source_env = os.environ if environ is None else environ
    if not ((source_env.get("PRISM_PRIVATE_BETA_RUNTIME_HOME") or "").strip()
            or (source_env.get("PRISM_CLI") or "").strip()):
        return 0
    if not _BUILTIN_DIR.is_dir():
        return 0
    skills_dir = _target_home(home) / "skills"
    copied = 0
    try:
        skills_dir.mkdir(parents=True, exist_ok=True)
    except OSError:
        return 0
    for skill_md in sorted(_BUILTIN_DIR.rglob(_SKILL_FILE)):
        relative = skill_md.parent.relative_to(_BUILTIN_DIR)
        try:
            if _copy_skill(skill_md.parent, skills_dir / relative):
                copied += 1
        except OSError:
            continue
    return copied


def skills_library_status(home: str | os.PathLike[str] | None = None) -> dict:
    """Diagnostics for the empty-library question: where, whether it exists, what it holds."""
    skills_dir = _target_home(home) / "skills"
    try:
        count = sum(1 for _ in skills_dir.rglob(_SKILL_FILE)) if skills_dir.is_dir() else 0
    except OSError:
        count = 0
    return {
        "path": str(skills_dir),
        "exists": skills_dir.is_dir(),
        "skills": count,
        "builtin_pack": str(_BUILTIN_DIR),
        "builtin_available": _BUILTIN_DIR.is_dir(),
    }


__all__ = ["builtin_skills_dir", "ensure_builtin_skills", "skills_library_status"]
