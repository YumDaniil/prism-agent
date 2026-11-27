"""Prism workspace-selection policy.

Prism's default working folder is the filesystem root (``/``): the desktop app
is launched from Finder/launchd, and the user asked for a ready-to-use device
scope instead of a folder picker.  A turn without an explicit folder therefore
gets ``/``; an explicit folder is still honoured when it exists.  Only an
unusable value (empty, unresolvable) is refused as a *workspace*, never as a
reason to hide the file/terminal tools.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Mapping

WORKSPACE_REQUIRED = "workspace_required"
WORKSPACE_INVALID = "workspace_invalid"
WORKSPACE_UNAVAILABLE = "workspace_unavailable"

#: The whole disk is the default Prism workspace.
DEFAULT_PRISM_WORKSPACE_ROOT = "/"

# Modes whose whole purpose is working inside a folder.  A turn in one of
# these modes without a folder cannot do anything useful, so it must fail
# with an instruction instead of running text-only.
_WORKSPACE_DEFINING_MODES = frozenset({"coder", "documents"})

_FORBIDDEN_ROOT_ERROR = (
    "Рабочая папка недоступна: выберите существующий каталог."
)
_REQUIRED_ERROR = (
    "Сначала выберите рабочую папку: этот режим работает только внутри выбранного "
    "каталога. Нажмите на папку в шапке чата, выберите проект и повторите запрос."
)
_UNAVAILABLE_ERROR = (
    "Выбранная рабочая папка сейчас недоступна. Проверьте, что диск подключён, "
    "и выберите папку заново."
)


def _resolved(path: str | Path) -> Path | None:
    try:
        return Path(path).expanduser().resolve(strict=False)
    except (OSError, RuntimeError, ValueError):
        return None


def is_forbidden_workspace_root(path: str | Path | None) -> bool:
    """True only for a value that cannot serve as a workspace at all.

    ``/`` and the home directory are legitimate Prism scopes (``/`` is the
    default).  The name is kept for compatibility with callers that use it to
    fail closed on a missing/unresolvable path.
    """
    if path is None or not str(path).strip():
        return True
    resolved = _resolved(path)
    if resolved is None:
        return True
    try:
        return not resolved.is_dir()
    except OSError:
        return True


def mode_requires_workspace(mode_id: str | None) -> bool:
    return str(mode_id or "").strip().lower() in _WORKSPACE_DEFINING_MODES


def display_path(root: str | Path, target: str | Path) -> str:
    """Absolute, slash-led path for a file-tool result or approval card.

    ``Path.relative_to("/")`` strips the leading slash, so a tool running in
    the default whole-disk scope answered ``Users/…`` instead of ``/Users/…``.
    A relative answer is not only ambiguous but also not reusable: the file
    tools anchor a relative input at the user's home folder, not at the
    workspace root, so feeding the answer back could resolve somewhere else.
    Return the absolute path in every scope; *root* stays part of the one
    shared signature and anchors a non-absolute *target*.
    """
    target_path = Path(target)
    if not target_path.is_absolute():
        target_path = Path(root) / target_path
    return str(target_path)


def normalize_workspace_root(value: Any) -> str | None:
    """Return an absolute, existing, allowed folder or None.

    The caller decides what "None" means; this helper never substitutes a
    default, which is the entire point of the policy.
    """
    if not isinstance(value, (str, os.PathLike)):
        return None
    raw = str(value).strip()
    if not raw or "\x00" in raw:
        return None
    resolved = _resolved(raw)
    if resolved is None or is_forbidden_workspace_root(resolved):
        return None
    try:
        if not resolved.is_dir():
            return None
    except OSError:
        return None
    return str(resolved)


def workspace_refusal(mode_id: str | None, code: str = WORKSPACE_REQUIRED) -> dict:
    """Turn-shaped refusal: a clear instruction, never a silent whole-disk run."""
    message = {
        WORKSPACE_INVALID: _FORBIDDEN_ROOT_ERROR,
        WORKSPACE_UNAVAILABLE: _UNAVAILABLE_ERROR,
    }.get(code, _REQUIRED_ERROR)
    return {
        "status": "failed",
        "final_answer": message,
        "errors": [code],
        "workspace_required": True,
        "mode_id": str(mode_id or ""),
    }


def format_wait_duration(timeout_seconds: float) -> str:
    """Render a confirmation window the way the product copy names it.

    Whole minutes use the minute form (``180`` -> ``3 минут``); anything else
    stays in seconds so an overridden diagnostic window is still truthful.
    """
    seconds = int(round(max(1.0, float(timeout_seconds))))
    if seconds >= 60 and seconds % 60 == 0:
        return f"{seconds // 60} минут"
    return f"{seconds} секунд"


def approval_denial_message(noun: str, timeout_seconds: float) -> str:
    """The one model-facing outcome for a confirmation nobody answered.

    ``noun`` is accepted so existing callers keep working, but the text is
    deliberately uniform: the model must report a cancelled action and no
    changes, never imply a partial run.
    """
    del noun
    return (
        f"Пользователь не ответил в течение {format_wait_duration(timeout_seconds)}. "
        "Действие отменено, изменений нет"
    )


def resolve_workspace_context(context: Mapping[str, Any] | None) -> tuple[str | None, str | None]:
    """``(root, error_code)`` for an incoming Prism request's workspace mapping.

    ``workspace_root`` may be absent (default whole-disk scope) — ``(None, None)``.
    A present but unusable value is ``(None, WORKSPACE_INVALID)``; callers
    default to ``DEFAULT_PRISM_WORKSPACE_ROOT`` instead of refusing the turn.
    """
    if not isinstance(context, Mapping):
        return None, None
    raw = context.get("workspace_root")
    if raw is None or not str(raw).strip():
        return None, None
    root = normalize_workspace_root(raw)
    if root is None:
        return None, WORKSPACE_INVALID
    return root, None


__all__ = [
    "DEFAULT_PRISM_WORKSPACE_ROOT",
    "WORKSPACE_INVALID",
    "WORKSPACE_REQUIRED",
    "WORKSPACE_UNAVAILABLE",
    "approval_denial_message",
    "display_path",
    "format_wait_duration",
    "is_forbidden_workspace_root",
    "mode_requires_workspace",
    "normalize_workspace_root",
    "resolve_workspace_context",
    "workspace_refusal",
]
