"""Per-execution Prism workspace confinement for local file tools."""

from __future__ import annotations

import threading
from pathlib import Path


class PrismWorkspaceScopeError(PermissionError):
    """A local file operation is outside the Prism filesystem root.

    Carries a stable machine code alongside the Russian user-facing message,
    so file tools can return ``{"error": …, "code": …}`` without translating
    exceptions themselves.
    """

    def __init__(self, message: str, code: str = "workspace_unavailable") -> None:
        self.code = code
        super().__init__(message)


_scopes: dict[str, Path] = {}
_scopes_lock = threading.RLock()


def register_workspace_scope(task_id: str, root: str | Path) -> Path:
    """Bind a Prism turn to its configured filesystem root."""
    key = str(task_id or "").strip()
    if not key:
        raise PrismWorkspaceScopeError(
            "Для рабочей папки Prism нужен непустой идентификатор задачи",
            "workspace_scope_required",
        )
    try:
        resolved_root = Path(root).expanduser().resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise PrismWorkspaceScopeError(
            "Рабочая папка Prism недоступна: не удалось открыть каталог",
            "workspace_invalid",
        ) from exc
    if not resolved_root.is_dir():
        raise PrismWorkspaceScopeError(
            "Рабочая папка Prism указывает не на каталог",
            "workspace_not_directory",
        )
    # ``/`` is the supported default Prism scope (whole-disk access); the grant
    # is intentionally not narrowed to a user-picked project folder.
    with _scopes_lock:
        _scopes[key] = resolved_root
    return resolved_root


def clear_workspace_scope(task_id: str) -> None:
    """Remove a task's workspace grant after execution ends."""
    with _scopes_lock:
        _scopes.pop(str(task_id or ""), None)


def workspace_scope_root(task_id: str) -> Path | None:
    """Return the configured filesystem root for a Prism turn."""
    with _scopes_lock:
        return _scopes.get(str(task_id or ""))


def inherit_workspace_scope(parent_task_id: str | None, child_task_id: str | None) -> Path | None:
    """Copy a parent turn's Prism root to a delegated child task.

    ``delegate_task`` children run under their own ``task_id`` so their file
    tools never see the parent's scope entry. Without this copy every child
    tool call fails with "Рабочая папка Prism недоступна" even though
    the parent turn has a valid root. Nested children inherit through the
    same chain because their parent's task id carries the copied entry.
    """
    key = str(child_task_id or "").strip()
    parent_key = str(parent_task_id or "").strip()
    if not key or not parent_key or key == parent_key:
        return None
    with _scopes_lock:
        root = _scopes.get(parent_key)
        if root is None:
            return None
        _scopes[key] = root
        return root


def clear_inherited_workspace_scope(child_task_id: str | None, parent_task_id: str | None) -> None:
    """Drop a child's inherited entry without touching the parent's own grant."""
    key = str(child_task_id or "").strip()
    parent_key = str(parent_task_id or "").strip()
    if not key or key == parent_key:
        return
    with _scopes_lock:
        # Child task ids are generated per delegation, so this entry can only be
        # the inherited copy; pop it even if the parent grant already ended.
        _scopes.pop(key, None)


def resolve_workspace_path(path: str | Path, task_id: str) -> Path:
    """Resolve a local path and reject traversal or symlink escapes from the configured root."""
    root = workspace_scope_root(task_id)
    if root is None:
        raise PrismWorkspaceScopeError("Рабочая папка Prism не выбрана")
    raw_path = Path(path).expanduser()
    candidate = raw_path if raw_path.is_absolute() else root / raw_path
    try:
        resolved = candidate.resolve(strict=False)
    except (OSError, RuntimeError) as exc:
        raise PrismWorkspaceScopeError(
            f"Не удалось безопасно разобрать путь: {raw_path}",
            "path_resolve_failed",
        ) from exc
    if not resolved.is_relative_to(root):
        raise PrismWorkspaceScopeError(
            f"Путь вне разрешённой области: {raw_path}",
            "path_outside_workspace",
        )
    return resolved


def is_workspace_scope_active(task_id: str) -> bool:
    return workspace_scope_root(task_id) is not None
