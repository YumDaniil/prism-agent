"""Shared plumbing for Prism's local operations tools (git, system, processes, ports).

Every ops tool answers with one JSON shape:

* success: ``{"ok": true, ...}``
* failure: ``{"ok": false, "error": "<русский текст>", "code": "<stable code>"}``

The Russian sentence is rendered only from :data:`OPS_MESSAGES`, so a code and
its user-facing text cannot drift apart.  Machine codes stay in English because
the model branches on them; only ``error`` is user-facing.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any, Sequence

DEFAULT_TIMEOUT = 20.0
MAX_DETAIL_CHARS = 4000

#: code -> русский шаблон.  Placeholders are filled from the result fields.
OPS_MESSAGES: dict[str, str] = {
    # Общее
    "internal_error": "Внутренняя ошибка инструмента; действие не выполнено",
    "workspace_unavailable": "Рабочая папка Prism не выбрана; операция с файлами и git недоступна",
    "path_not_found": "Путь не существует: {path}",
    "path_outside_workspace": "Путь вне разрешённой области: {path}",
    "command_not_found": "Команда не найдена на этом компьютере: {command}",
    "command_timeout": "Команда не завершилась за {seconds} с; действие прервано",
    "command_failed": "Команда завершилась с ошибкой (код {returncode})",
    "permission_denied": "Недостаточно прав для выполнения операции",
    "field_invalid": "Параметр {field} должен быть целым числом от {minimum} до {maximum}",
    "action_invalid": "Неизвестное действие «{action}» для инструмента {tool}",
    "psutil_unavailable": (
        "Модуль psutil не установлен; системные метрики и управление процессами недоступны"
    ),
    # Подтверждение
    "confirmation_required": (
        "Опасная операция «{subject}» требует подтверждения: проверьте последствия "
        "и повторите вызов с confirm=true"
    ),
    "approval_wrong_surface": (
        "Операция «{subject}» доступна только в сеансе Prism с окном подтверждений; "
        "ничего не выполнено"
    ),
    "approval_denied": "Пользователь отклонил операцию «{subject}»; ничего не выполнено",
    "approval_not_delivered": "Подтверждение для «{subject}» не доставлено; ничего не выполнено",
    "approval_timeout": "Пользователь не ответил вовремя; операция «{subject}» отменена",
    "approval_unavailable": "Подтверждение для «{subject}» недоступно; ничего не выполнено",
    # Git
    "git_unavailable": "Git не найден на этом компьютере; операция недоступна",
    "git_not_a_repository": "В папке «{path}» нет git-репозитория",
    "git_repo_outside_workspace": "Репозиторий находится вне выбранной рабочей папки Prism",
    "git_main_protected": (
        "Ветка {branch} защищена: прямые коммиты и откаты в неё запрещены. "
        "Создайте рабочую ветку действием branch"
    ),
    "git_detached_head": "Отсоединённый HEAD: сначала переключитесь на именованную ветку",
    "git_commit_message_required": "Для коммита нужно непустое сообщение",
    "git_message_too_long": "Сообщение коммита длиннее {limit} символов; сократите его",
    "git_message_invalid": "Сообщение коммита содержит недопустимый нулевой символ",
    "git_nothing_to_commit": (
        "Нет подготовленных изменений: передайте files или all_tracked=true, "
        "либо подготовьте файлы через git add в терминале"
    ),
    "git_commit_failed": "Git не создал коммит; изменения в репозитории не зафиксированы",
    "git_identity_missing": (
        "В git не настроены имя и почта автора: задайте user.name и user.email "
        "в конфигурации репозитория или пользователя"
    ),
    "git_branch_invalid": "Недопустимое имя ветки: {branch}",
    "git_branch_exists": "Ветка уже существует: {branch}",
    "git_branch_not_found": "Ветка не найдена: {branch}",
    "git_start_point_invalid": "Начальная точка ветки не найдена: {start_point}",
    "git_pathspec_invalid": "Путь вне репозитория или недопустимый путь: {path}",
    "git_files_too_many": "За один коммит можно указать не более {limit} файлов",
    "git_backup_ref_required": (
        "Откат разрешён только с резервной ссылкой backup_ref: она сохранит текущий HEAD"
    ),
    "git_backup_ref_invalid": "Недопустимое имя резервной ссылки: {backup_ref}",
    "git_backup_ref_exists": "Резервная ссылка уже существует и не будет перезаписана: {backup_ref}",
    "git_backup_failed": "Не удалось создать резервную ссылку; откат не выполнен",
    "git_target_invalid": "Цель отката не найдена или не является коммитом: {target}",
    "git_target_unchanged": "Цель отката совпадает с текущим HEAD; ничего не изменено",
    "git_branch_changed": (
        "Ветка изменилась во время подтверждения (ожидалась {branch}); откат отменён"
    ),
    "git_head_changed": (
        "HEAD изменился во время подтверждения (был {expected}, стал {actual}); откат отменён"
    ),
    "git_worktree_dirty": (
        "В рабочей копии есть незафиксированные изменения, которые операция перезапишет. "
        "Зафиксируйте или спрячьте их (git stash) и повторите"
    ),
    "git_rollback_failed": (
        "Откат не выполнен; резервная ссылка {backup_ref} сохранена, HEAD не изменён"
    ),
    "git_command_failed": "Git завершился с ошибкой: {detail}",
    # Процессы
    "pid_invalid": "PID должен быть целым положительным числом",
    "pid_not_found": "Процесс с PID {pid} не найден",
    "pid_reused": "PID {pid} уже принадлежит другому процессу; сигнал не отправлен",
    "process_kill_forbidden": (
        "Завершать процесс {pid} запрещено: это системный, родительский или собственный процесс Prism"
    ),
    "process_other_user": (
        "Процесс {pid} принадлежит другому пользователю ({username}); "
        "завершение не выполнено"
    ),
    "process_name_mismatch": (
        "Процесс {pid} называется «{actual}», а не «{expected}»; сигнал не отправлен"
    ),
    "process_signal_invalid": "Недопустимый сигнал: {signal}; используйте TERM или KILL",
    "kill_failed": "Не удалось завершить процесс {pid}",
    # Порты
    "lsof_unavailable": "lsof не найден на этом компьютере; список портов недоступен",
    "port_invalid": "Порт должен быть целым числом от 1 до 65535",
    "protocol_invalid": "Протокол должен быть tcp, udp или all",
    "port_query_failed": "Не удалось получить список портов через lsof: {detail}",
    "port_filter_invalid": "Не удалось разобрать вывод lsof",
}


def ops_error_text(code: str, **params: Any) -> str:
    """Render one Russian message; unknown codes still return Russian text."""
    template = OPS_MESSAGES.get(code, OPS_MESSAGES["internal_error"])
    try:
        return template.format(**params)
    except (KeyError, IndexError, ValueError):
        return template


class OpsError(Exception):
    """A tool failure carrying its stable machine code and message parameters."""

    def __init__(self, code: str, *, detail: str | None = None, **params: Any) -> None:
        self.code = code
        self.params = dict(params)
        self.detail = detail
        super().__init__(ops_error_text(code, **params))


def _bounded_detail(detail: str | None) -> str | None:
    if detail is None:
        return None
    text = str(detail).strip()
    if not text:
        return None
    return text if len(text) <= MAX_DETAIL_CHARS else text[:MAX_DETAIL_CHARS] + "…"


def error_result(code: str, *, detail: str | None = None, **fields: Any) -> str:
    """One error shape for every ops tool: Russian text + machine code."""
    bounded = _bounded_detail(detail)
    payload: dict[str, Any] = {
        "ok": False,
        "error": ops_error_text(code, detail=bounded or "", **fields),
        "code": code,
    }
    if bounded:
        payload["detail"] = bounded
    for key, value in fields.items():
        payload.setdefault(key, value)
    return json.dumps(payload, ensure_ascii=False)


def error_from(exc: OpsError, **extra: Any) -> str:
    """Serialize an :class:`OpsError`, preserving an optional remediation field."""
    payload = dict(exc.params)
    payload.update(extra)
    return error_result(exc.code, detail=exc.detail, **payload)


def ok_result(**payload: Any) -> str:
    return json.dumps({"ok": True, **payload}, ensure_ascii=False)


def round_number(value: Any, digits: int = 1) -> Any:
    """Round a real number for display; pass through None/bools unchanged."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return value
    return round(value, digits)


def run_command(
    argv: Sequence[str],
    *,
    cwd: str | Path | None = None,
    timeout: float = DEFAULT_TIMEOUT,
    input_text: str | None = None,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run one argv list without a shell; stdin is used only for an explicit payload.

    ``shell=False`` is the whole injection boundary: every value (branch names,
    paths, commit messages) stays a single argument.  A timeout kills the child
    and reports a Russian error instead of returning a half-finished operation.
    """
    try:
        return subprocess.run(
            list(argv),
            cwd=str(cwd) if cwd is not None else None,
            input=input_text,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            env=env,
            check=False,
        )
    except FileNotFoundError as exc:
        raise OpsError("command_not_found", command=str(argv[0])) from exc
    except subprocess.TimeoutExpired as exc:
        raise OpsError("command_timeout", seconds=int(timeout)) from exc
    except PermissionError as exc:
        raise OpsError("permission_denied", detail=str(exc)) from exc


def resolve_scope_path(path: str | Path, task_id: str) -> Path:
    """Resolve a path through the Prism workspace grant, refusing escapes."""
    from prism_core.file_tool_errors import error_code
    from tools.prism_workspace import resolve_workspace_path, workspace_scope_root

    if workspace_scope_root(task_id) is None:
        raise OpsError("workspace_unavailable")
    raw = str(path or ".").strip() or "."
    try:
        resolved = resolve_workspace_path(raw, task_id)
    except PermissionError as exc:
        raise OpsError(error_code(exc, "path_outside_workspace"), detail=str(exc), path=raw) from exc
    if not resolved.exists():
        raise OpsError("path_not_found", path=raw)
    return resolved


def as_int(value: Any, *, field: str, minimum: int, maximum: int, code: str = "field_invalid") -> int:
    """Accept a real integer (never bool, never a float/string) inside a range."""
    if isinstance(value, bool) or not isinstance(value, int) or not minimum <= value <= maximum:
        raise OpsError(code, field=field, minimum=minimum, maximum=maximum)
    return value


def clip_text(text: str, *, max_lines: int, max_chars: int = 200_000) -> tuple[str, bool]:
    """Bound a command's output by lines and characters; report whether it was cut."""
    lines = text.splitlines()
    truncated = len(lines) > max_lines
    clipped = "\n".join(lines[:max_lines])
    if len(clipped) > max_chars:
        clipped = clipped[:max_chars]
        truncated = True
    return clipped, truncated


def request_ops_approval(
    tool_name: str,
    arguments: dict[str, Any],
    *,
    subject: str,
    description: str | None = None,
) -> str | None:
    """Ask the live Prism window for one-time consent; a seam tests can replace.

    The import stays local: importing the approval stack at tool-discovery time
    would pull the gateway into every CLI process that merely lists tools.
    """
    from tools.prism_action_approval import request_prism_action_approval

    return request_prism_action_approval(
        tool_name, arguments, subject=subject, description=description
    )


def approval_refusal(raw: str, *, subject: str) -> str:
    """Translate the approval layer's English refusal into a coded Russian error."""
    text = str(raw or "")
    if "requires an active Prism session" in text:
        code = "approval_wrong_surface"
    elif "Подтверждение не доставлено" in text:
        code = "approval_not_delivered"
    elif "не ответил" in text:
        code = "approval_timeout"
    elif "запретил" in text:
        code = "approval_denied"
    else:
        code = "approval_unavailable"
    return error_result(code, detail=text, subject=subject)


def require_confirmation(
    tool_name: str,
    arguments: dict[str, Any],
    *,
    confirm: Any,
    subject: str,
    description: str | None = None,
) -> str | None:
    """Two gates for a destructive call: explicit ``confirm`` then the Prism card.

    Returns ``None`` only when both are satisfied.  The first gate is cheap and
    catches an accidental call; the second is the person's actual consent.  A
    missing window fails closed, so a headless run can never kill or roll back.
    """
    if confirm is not True:
        return error_result("confirmation_required", subject=subject)
    raw = request_ops_approval(tool_name, arguments, subject=subject, description=description)
    if raw is None:
        return None
    return approval_refusal(raw, subject=subject)
