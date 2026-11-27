"""Shared helpers for Prism's everyday tools (clipboard, notifications, timers)."""

from __future__ import annotations

import json
import subprocess
import sys
from typing import Any


DAILY_MESSAGES: dict[str, str] = {
    "action_invalid": "Неизвестное действие: {action}",
    "text_required": "Укажите текст",
    "text_too_large": "Текст больше допустимого размера ({limit} символов)",
    "platform_unsupported": "Инструмент доступен только в macOS",
    "clipboard_read_failed": "Не удалось прочитать буфер обмена: {detail}",
    "clipboard_write_failed": "Не удалось записать в буфер обмена: {detail}",
    "clipboard_empty": "Буфер обмена пуст",
    "notify_title_required": "Укажите заголовок уведомления",
    "notify_message_required": "Укажите текст уведомления",
    "notify_failed": "Не удалось показать уведомление: {detail}",
    "notify_too_long": "Уведомление слишком длинное: заголовок до {title_limit}, текст до {message_limit} символов",
    "location_required": "Укажите город или координаты (latitude и longitude)",
    "location_not_found": "Населенный пункт не найден: {location}",
    "coordinates_invalid": "Координаты должны быть числами: широта от -90 до 90, долгота от -180 до 180",
    "weather_unavailable": "Сервис погоды недоступен: {detail}",
    "weather_bad_response": "Сервис погоды вернул неожиданный ответ",
    "weather_all_failed": "Не удалось получить погоду: ни один источник не ответил. Попытки: {attempts_text}. {hint}",
    "days_invalid": "Число дней прогноза должно быть от 1 до 7",
    "units_invalid": "Единицы должны быть metric или imperial",
    "timer_not_found": "Таймер не найден: {id}",
    "timer_ambiguous": "Под идентификатор {id} подходят несколько таймеров; укажите полный id",
    "timer_duration_required": "Укажите длительность, например 10m, 1h30m или seconds=90",
    "timer_duration_invalid": "Не удалось разобрать длительность: {duration}",
    "timer_duration_range": "Длительность должна быть от 1 секунды до 30 дней",
    "timer_label_too_long": "Название таймера длиннее {limit} символов",
    "timer_store_failed": "Не удалось сохранить таймеры: {detail}",
    "timer_limit": "Слишком много активных таймеров (не больше {limit})",
    "unit_required": "Укажите единицы from_unit и to_unit",
    "unit_unknown": "Неизвестная единица: {unit}",
    "units_incompatible": "Нельзя перевести {from_unit} в {to_unit}: разные величины ({from_category} и {to_category})",
    "value_invalid": "Значение должно быть числом",
    "password_length_invalid": "Длина пароля должна быть от {minimum} до {maximum}",
    "password_count_invalid": "Количество паролей должно быть от 1 до {maximum}",
    "password_classes_required": "Выберите хотя бы один класс символов",
    "approval_denied": "Пользователь запретил действие; ничего не изменено",
    "approval_timeout": "Пользователь не ответил вовремя; действие отменено",
    "approval_not_delivered": "Подтверждение не доставлено; действие не выполнено",
    "approval_unavailable": "Действие заблокировано: подтверждение Prism недоступно",
}


class DailyToolError(Exception):
    """Everyday-tool failure with a stable code and Russian message."""

    def __init__(self, code: str, **params: Any) -> None:
        self.code = code
        self.params = params
        super().__init__(daily_error_text(code, **params))


def daily_error_text(code: str, **params: Any) -> str:
    template = DAILY_MESSAGES.get(code, "Не удалось выполнить действие")
    try:
        return template.format(**params)
    except (KeyError, IndexError, ValueError):
        return template


def json_error(code: str, *, detail: str | None = None, **extra: Any) -> str:
    params = dict(extra)
    if detail:
        params.setdefault("detail", detail)
    return json.dumps(
        {"error": daily_error_text(code, **params), "code": code, **extra},
        ensure_ascii=False,
    )


def error_from_exception(exc: BaseException, fallback: str) -> str:
    if isinstance(exc, DailyToolError):
        return json_error(exc.code, **exc.params)
    return json_error(fallback, detail=str(exc) or exc.__class__.__name__)


def approval_error(blocked: str) -> str:
    text = str(blocked or "")
    if "запретил" in text or "denied" in text.lower():
        return json_error("approval_denied")
    if "не ответил" in text or "timed out" in text.lower():
        return json_error("approval_timeout")
    if "не доставлено" in text:
        return json_error("approval_not_delivered")
    return json_error("approval_unavailable")


def require_approval(tool_name: str, arguments: dict[str, Any], description: str) -> str | None:
    """One-time Prism confirmation; returns the JSON error or None."""
    try:
        from tools.prism_action_approval import request_prism_action_approval
    except Exception:
        return json_error("approval_unavailable")
    try:
        blocked = request_prism_action_approval(tool_name, arguments, description=description)
    except Exception:
        return json_error("approval_unavailable")
    return approval_error(blocked) if blocked else None


def is_macos() -> bool:
    return sys.platform == "darwin"


def run_osascript(script_lines: list[str], arguments: list[str], *, timeout: float = 10.0) -> subprocess.CompletedProcess[str]:
    """Run AppleScript with argv-passed values (no interpolation, no shell)."""
    command = ["osascript"]
    for line in script_lines:
        command.extend(["-e", line])
    command.append("--")
    command.extend(arguments)
    return subprocess.run(
        command,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


_NOTIFICATION_SCRIPT = [
    "on run argv",
    "set theTitle to item 1 of argv",
    "set theMessage to item 2 of argv",
    "set theSubtitle to item 3 of argv",
    "set theSound to item 4 of argv",
    'if theSound is "" then',
    "display notification theMessage with title theTitle subtitle theSubtitle",
    "else",
    "display notification theMessage with title theTitle subtitle theSubtitle sound name theSound",
    "end if",
    "end run",
]


def deliver_notification(title: str, message: str, subtitle: str = "", sound: str = "") -> None:
    """Best-effort macOS notification used by the notify tool and fired timers."""
    if not is_macos():
        raise DailyToolError("platform_unsupported")
    result = run_osascript(
        _NOTIFICATION_SCRIPT, [title, message, subtitle, sound], timeout=10.0
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip() or f"код {result.returncode}"
        raise DailyToolError("notify_failed", detail=detail[:500])
