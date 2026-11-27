"""Deterministic per-mode action catalog for Prism clients.

The catalog is declarative data only: it never imports Hermes, a provider, or the
network.  Action ids are stable latin kebab-case tokens; user-facing text is
Russian.  Every instruction is written in the imperative and is sent to the model
as a separate control, never concatenated into the user's message.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Mapping

from .contracts import ModeId, ValidationError

_ACTION_ID_PATTERN = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_REQUIRED_TEXT_FIELDS = ("title", "hint", "instruction")


class UnknownActionError(ValidationError):
    """Raised when an action id is not part of the selected mode's catalog."""


@dataclass(frozen=True)
class ModeAction:
    """One selectable action offered to the client for a mode."""

    id: str
    title: str
    hint: str
    instruction: str

    def __post_init__(self) -> None:
        if not isinstance(self.id, str) or not _ACTION_ID_PATTERN.fullmatch(self.id):
            raise ValidationError("action id must be lowercase latin words separated by hyphens")
        for name in _REQUIRED_TEXT_FIELDS:
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValidationError(f"action {self.id!r} requires a non-empty {name}")

    def to_payload(self) -> dict[str, str]:
        """Return the wire-shaped entry; field names are part of the RPC contract."""
        return {"id": self.id, "title": self.title, "hint": self.hint, "instruction": self.instruction}


_UNIVERSAL_ACTIONS: tuple[ModeAction, ...] = (
    ModeAction(
        id="plan",
        title="План",
        hint="Разложить задачу на шаги",
        instruction=(
            "Составь пошаговый план решения задачи с явными шагами, зависимостями и критериями готовности. "
            "Не начинай выполнение, пока план не согласован."
        ),
    ),
    ModeAction(
        id="review",
        title="Разбор",
        hint="Проверить результат и риски",
        instruction=(
            "Разбери текущий результат: что сделано, где слабые места и какие риски остаются. "
            "Предложи конкретные правки вместо общих замечаний."
        ),
    ),
)

_CODER_ACTIONS: tuple[ModeAction, ...] = (
    ModeAction(
        id="plan",
        title="План работ",
        hint="Спроектировать изменения",
        instruction=(
            "Разложи изменение по файлам и проверкам, укажи порядок работ и способ отката. "
            "Не меняй код, пока план не согласован."
        ),
    ),
    ModeAction(
        id="test",
        title="Тесты",
        hint="Покрыть поведение тестами",
        instruction=(
            "Напиши или обнови тесты, которые воспроизводят требуемое поведение и падают до исправления. "
            "Покажи команду запуска и ожидаемый результат."
        ),
    ),
    ModeAction(
        id="debug",
        title="Отладка",
        hint="Найти причину ошибки",
        instruction=(
            "Найди корневую причину ошибки по коду, логам и воспроизведению, а не по внешнему симптому. "
            "Опиши доказательства и минимальный воспроизводящий случай."
        ),
    ),
    ModeAction(
        id="fix",
        title="Исправление",
        hint="Внести минимальную правку",
        instruction=(
            "Исправь дефект минимальным изменением и объясни, почему правка не ломает соседнее поведение. "
            "Приложи результат повторной проверки."
        ),
    ),
    ModeAction(
        id="explain-code",
        title="Объяснение кода",
        hint="Разобрать устройство кода",
        instruction=(
            "Объясни, как устроен указанный код: поток управления, данные и точки расширения. "
            "Опирайся на конкретные места в файлах."
        ),
    ),
)

_RESEARCH_ACTIONS: tuple[ModeAction, ...] = (
    ModeAction(
        id="sources",
        title="Источники",
        hint="Подобрать и проверить источники",
        instruction=(
            "Подбери релевантные источники и укажи для каждого автора, дату и ссылку. "
            "Отделяй первоисточники от пересказов."
        ),
    ),
    ModeAction(
        id="compare",
        title="Сравнение",
        hint="Сопоставить подходы",
        instruction=(
            "Сопоставь варианты по явным критериям и сведи различия в таблицу. "
            "Заверши выводом, какой вариант уместен при каких условиях."
        ),
    ),
    ModeAction(
        id="summarize",
        title="Конспект",
        hint="Сжать материал",
        instruction=(
            "Сожми материал до ключевых тезисов, сохранив числа, имена и оговорки. "
            "Не добавляй утверждений, которых нет в источнике."
        ),
    ),
    ModeAction(
        id="fact-check",
        title="Проверка фактов",
        hint="Проверить утверждения",
        instruction=(
            "Проверь каждое утверждение по независимым источникам и отметь подтверждённые, опровергнутые и непроверенные. "
            "Для спорных пунктов приведи обе стороны."
        ),
    ),
)

_AUTOMATION_ACTIONS: tuple[ModeAction, ...] = (
    ModeAction(
        id="scenario",
        title="Сценарий",
        hint="Собрать последовательность шагов",
        instruction=(
            "Опиши сценарий автоматизации: триггер, шаги, проверки и условия остановки. "
            "Укажи, какие шаги требуют подтверждения."
        ),
    ),
    ModeAction(
        id="check-steps",
        title="Проверка шагов",
        hint="Проверить план перед запуском",
        instruction=(
            "Проверь каждый шаг на выполнимость, обратимость и побочные эффекты. "
            "Явно перечисли шаги, которые нельзя запускать без подтверждения."
        ),
    ),
    ModeAction(
        id="run",
        title="Запуск",
        hint="Выполнить сценарий",
        instruction=(
            "Выполни согласованный сценарий шаг за шагом и фиксируй результат каждого шага. "
            "Остановись при первом расхождении с ожиданием."
        ),
    ),
    ModeAction(
        id="rollback",
        title="Откат",
        hint="Вернуть прежнее состояние",
        instruction=(
            "Откати выполненные шаги в обратном порядке и подтверди исходное состояние. "
            "Сообщи, какие шаги откатить не удалось и почему."
        ),
    ),
)

_DOCUMENTS_ACTIONS: tuple[ModeAction, ...] = (
    ModeAction(
        id="compose",
        title="Составить документ",
        hint="Собрать текст с нуля",
        instruction=(
            "Составь документ по заданной цели, структуре и тону. "
            "Сначала предложи план разделов, затем текст."
        ),
    ),
    ModeAction(
        id="shorten",
        title="Сократить",
        hint="Убрать лишнее",
        instruction=(
            "Сократи текст, сохранив факты, числа и обязательства. "
            "Покажи, что именно убрано."
        ),
    ),
    ModeAction(
        id="translate",
        title="Перевести",
        hint="Перевести с сохранением смысла",
        instruction=(
            "Переведи текст, сохранив терминологию, форматирование и имена собственные. "
            "Отметь места, где перевод неоднозначен."
        ),
    ),
    ModeAction(
        id="review",
        title="Рецензия",
        hint="Проверить документ",
        instruction=(
            "Проверь документ на ясность, противоречия и пропущенные обязательства. "
            "Дай правки по абзацам."
        ),
    ),
)

ACTIONS_BY_MODE: Mapping[ModeId, tuple[ModeAction, ...]] = MappingProxyType({
    ModeId.UNIVERSAL: _UNIVERSAL_ACTIONS,
    ModeId.CODER: _CODER_ACTIONS,
    ModeId.RESEARCH: _RESEARCH_ACTIONS,
    ModeId.AUTOMATION: _AUTOMATION_ACTIONS,
    ModeId.DOCUMENTS: _DOCUMENTS_ACTIONS,
})


def _validate_catalog() -> None:
    """Reject duplicate or missing entries at import time, not on a client request."""
    missing = set(ModeId) - set(ACTIONS_BY_MODE)
    if missing:
        raise ValidationError(f"action catalog is missing modes: {sorted(mode.value for mode in missing)}")
    for mode, actions in ACTIONS_BY_MODE.items():
        ids = [action.id for action in actions]
        if not ids:
            raise ValidationError(f"mode {mode.value!r} has no actions")
        if len(set(ids)) != len(ids):
            raise ValidationError(f"mode {mode.value!r} has duplicate action ids")


_validate_catalog()


def actions_for_mode(mode_id: str | ModeId) -> tuple[ModeAction, ...]:
    """The ordered catalog for *mode_id*; unknown modes raise ``UnknownModeError``."""
    return ACTIONS_BY_MODE[ModeId.from_value(mode_id)]


def action_catalog_payload(mode_id: str | ModeId) -> dict[str, Any]:
    """The exact ``prism.actions.catalog`` result for *mode_id*."""
    mode = ModeId.from_value(mode_id)
    return {"mode": mode.value, "actions": [action.to_payload() for action in ACTIONS_BY_MODE[mode]]}


def resolve_action(mode_id: str | ModeId, action_id: str) -> ModeAction:
    """Return the action named by *action_id* inside *mode_id*.

    A blank, unknown, or foreign action id is rejected: silently ignoring it would
    send the model a request the client did not ask for.
    """
    mode = ModeId.from_value(mode_id)
    normalized = action_id.strip() if isinstance(action_id, str) else ""
    for action in ACTIONS_BY_MODE[mode]:
        if action.id == normalized:
            return action
    raise UnknownActionError(f"action {action_id!r} is not available in mode {mode.value!r}")


__all__ = [
    "ACTIONS_BY_MODE",
    "ModeAction",
    "UnknownActionError",
    "action_catalog_payload",
    "actions_for_mode",
    "resolve_action",
]
