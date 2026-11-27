"""Единый каталог ошибок файловых инструментов Prism.

Каждый файловый инструмент возвращает JSON с двумя полями:

* ``code`` — стабильный машинный код, по которому агент выбирает реакцию;
* ``error`` — русский текст для пользователя, без английских вставок.

Коды и шаблоны собраны в одном месте, чтобы ``list_directory``,
``read_workspace_file``, ``write_workspace_file``, ``edit_file``,
``multi_edit`` и ``delete_file`` не расходились по языку и форме.
Таблица сообщений: ``docs/testing/0.1.5.13-messages.md``.
"""

from __future__ import annotations

from typing import Any


#: code -> русский шаблон.  Плейсхолдеры заполняются из полей результата.
FILE_TOOL_MESSAGES: dict[str, str] = {
    # Рабочая папка и путь
    "workspace_unavailable": "Рабочая папка Prism не выбрана; файловая операция недоступна",
    "workspace_invalid": "Рабочая папка Prism недоступна: не удалось открыть каталог",
    "workspace_not_directory": "Рабочая папка Prism указывает не на каталог",
    "workspace_scope_required": "Для рабочей папки Prism нужен непустой идентификатор задачи",
    "path_required": "Укажите путь",
    "content_required": "Параметр content должен быть строкой текста",
    "path_outside_workspace": "Путь вне разрешённой области: {path}",
    "path_invalid": "Не удалось разобрать путь: {path}",
    "path_not_found": "Путь не существует: {path}",
    "path_resolve_failed": "Не удалось безопасно разобрать путь: {path}",
    # Каталог
    "not_a_directory": "Это файл, а не папка: {path}",
    "directory_unreadable": "Не удалось прочитать папку: {path}",
    "sort_invalid": "Неизвестный порядок сортировки: {sort}; допустимы name, date, size",
    # Файл
    "file_not_found": "Файл не найден: {path}",
    "not_a_file": "Это не обычный файл: {path}",
    "file_too_large_read": "Файл больше предела чтения ({limit} байт)",
    "file_too_large_edit": "Файл больше предела редактирования ({limit} байт)",
    "content_too_large": "Содержимое больше предела записи ({limit} байт)",
    "edited_content_too_large": "Изменённое содержимое превысит предел {limit} байт",
    "encoding_not_utf8": "Файл не является текстом UTF-8",
    "nul_bytes": "Символ NUL недопустим в текстовых файлах",
    "parent_missing": "Родительская папка должна уже существовать внутри выбранной рабочей папки",
    "directory_write_disabled": "Записывать можно только в обычный файл; изменение папок отключено",
    "directory_edit_disabled": "Редактировать можно только обычный файл; изменение папок отключено",
    "directory_delete_disabled": "Удалять можно только обычные файлы; удаление папок отключено",
    # Символические ссылки
    "symlink_read_refused": "Символические ссылки нельзя читать через локальные инструменты Prism",
    "symlink_write_refused": "Символические ссылки нельзя изменять через локальные инструменты Prism",
    "symlink_delete_refused": "Удалять символические ссылки запрещено",
    # Правки
    "old_string_required": "Параметр old_string должен быть непустой строкой",
    "new_string_required": "Параметр new_string должен быть строкой",
    "old_string_not_found": "Фрагмент old_string не найден в {path}",
    "old_string_not_unique": (
        "Фрагмент old_string встречается {times} в {path}; "
        "он должен встречаться ровно один раз"
    ),
    "edits_required": "Параметр edits должен быть непустым списком объектов old_string/new_string",
    "edits_too_many": "За один вызов multi_edit можно передать не более {limit} правок",
    "edit_item_invalid": "Правка №{index}: нужны поля old_string и new_string",
    # Подтверждение и гонки файла
    "file_changed": "Файл изменился во время подтверждения; ничего не записано",
    "file_changed_deleted": "Файл изменился во время подтверждения; ничего не удалено",
    "file_appeared": "Во время подтверждения появился другой файл; ничего не записано",
    "path_changed": "Путь изменился во время подтверждения; ничего не записано",
    "approval_denied": "Пользователь отклонил изменение файла; ничего не изменено",
    "approval_unavailable": "Изменение файла заблокировано: инфраструктура подтверждений Prism недоступна",
    "approval_wrong_surface": "Изменение файла заблокировано: файловые операции доступны только в сеансе Prism",
    "approval_not_delivered": "Подтверждение не доставлено; изменение файла не выполнено",
    "preview_unavailable": "Изменение файла заблокировано: не удалось безопасно подготовить предпросмотр",
    "approval_failed": "Изменение файла заблокировано: не удалось завершить подтверждение",
    "approval_timeout": "Пользователь не ответил вовремя; действие отменено, изменений нет",
    # Провалы ввода-вывода
    "read_failed": "Не удалось прочитать файл: {path}",
    "write_failed": "Не удалось записать файл: {path}",
    "edit_failed": "Не удалось изменить файл: {path}",
    "delete_failed": "Не удалось удалить файл: {path}",
    "file_operation_failed": "Не удалось выполнить файловую операцию",
}


def russian_plural(count: int, one: str, few: str, many: str) -> str:
    """Pick the Russian form for *count* (1 раз, 2-4 раза, 5+ раз).

    The 11-14 range is the exception that makes the naive ``count % 10``
    rule wrong: 11, 12, 13 and 14 take the same form as 5.
    """
    number = abs(int(count))
    if number % 10 == 1 and number % 100 != 11:
        return one
    if 2 <= number % 10 <= 4 and not 12 <= number % 100 <= 14:
        return few
    return many


def times_ru(count: int) -> str:
    """``2 раза`` / ``5 раз`` / ``11 раз`` / ``21 раз`` for an occurrence count."""
    number = abs(int(count))
    return f"{number} {russian_plural(number, 'раз', 'раза', 'раз')}"


def file_error_text(code: str, **params: Any) -> str:
    """Render one Russian message; unknown codes degrade without leaking English."""
    template = FILE_TOOL_MESSAGES.get(code, FILE_TOOL_MESSAGES["file_operation_failed"])
    try:
        return template.format(**params)
    except (KeyError, IndexError, ValueError):
        return template


class FileToolError(PermissionError):
    """A file-tool failure carrying its stable machine code.

    Subclasses ``PermissionError`` so existing callers that catch
    ``OSError``/``PermissionError`` keep failing closed.
    """

    def __init__(self, code: str, message: str | None = None, **params: Any) -> None:
        self.code = code
        self.params = dict(params)
        super().__init__(message or file_error_text(code, **params))


def error_code(exc: BaseException | str, fallback: str) -> str:
    """The stable code attached to *exc*, or *fallback* for a plain OSError/string."""
    code = getattr(exc, "code", None)
    return code if isinstance(code, str) and code else fallback


__all__ = [
    "FILE_TOOL_MESSAGES",
    "FileToolError",
    "error_code",
    "file_error_text",
    "russian_plural",
    "times_ru",
]
