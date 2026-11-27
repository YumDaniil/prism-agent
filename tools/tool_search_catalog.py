"""Deferred-tool catalog for tool search: BM25 retrieval over deferrable tool
defs plus the budgeted, byte-stable catalog listing embedded in the bridge."""

from __future__ import annotations

import functools
import math
import re
import threading
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

import snowballstemmer

# Reserved bridge names: a user/plugin/MCP tool may not take them (registry override
# protection rejects such registrations).
TOOL_SEARCH_NAME = "tool_search"
TOOL_DESCRIBE_NAME = "tool_describe"
TOOL_CALL_NAME = "tool_call"
BRIDGE_TOOL_NAMES = frozenset({TOOL_SEARCH_NAME, TOOL_DESCRIBE_NAME, TOOL_CALL_NAME})
# Chars-per-token rule of thumb; 4.0 slightly underestimates (fewer false activations).
CHARS_PER_TOKEN = 4.0


@dataclass
class CatalogEntry:
    """One deferrable tool, in a form the bridge tools can search and serve."""

    name: str
    description: str
    schema: Dict[str, Any]  # the full {"type":"function", "function": {...}} entry
    source: str  # "mcp" | "plugin" | "other"
    source_name: str  # toolset name, e.g. "mcp-github" or "kanban"
    _tokens: List[str] = field(default_factory=list)  # pre-tokenized for BM25
    # True when the tool is already visible in the session's model-facing tool
    # list; search still finds it, but tool_call is not needed to invoke it.
    direct: bool = False


_TOKEN_RE = re.compile(r"[A-Za-z0-9\u0400-\u04FF]+")
_thread_local = threading.local()

# Russian capability words mapped to the English term that appears in tool names
# and descriptions.  The catalog is English by design (schemas, code, logs), but
# the person typing a tool_search query may be Russian; without this map every
# Russian word became an "unknown intent" token and the query returned nothing.
_RU_ALIASES: Dict[str, str] = {
    "гит": "git", "гита": "git", "гите": "git",
    "репо": "repo", "репозиторий": "repo", "репозитория": "repo",
    "репозитории": "repo", "репозиториев": "repo",
    "ветка": "branch", "ветки": "branch", "ветку": "branch",
    "веток": "branch", "ветвь": "branch",
    "коммит": "commit", "коммита": "commit", "коммиты": "commit",
    "коммитов": "commit", "коммиту": "commit",
    "откат": "rollback", "отката": "rollback", "откатить": "rollback",
    "откати": "rollback", "откатывать": "rollback",
    "дифф": "diff", "разница": "diff", "различия": "diff",
    "изменения": "changes", "изменений": "changes",
    "лог": "log", "логи": "log", "логов": "log", "история": "log",
    "процесс": "process", "процесса": "process", "процессы": "process",
    "процессов": "process", "процессу": "process", "проц": "process",
    "пид": "pid", "пида": "pid",
    "убить": "kill", "убей": "kill", "завершить": "kill", "заверши": "kill",
    "завершай": "kill", "остановить": "kill", "останови": "kill",
    "порт": "port", "порта": "port", "порты": "port", "портов": "port",
    "порту": "port",
    "слушает": "listen", "слушают": "listen", "слушающий": "listen",
    "слушающих": "listen", "слушать": "listen",
    "снимок": "snapshot", "снимка": "snapshot", "снимки": "snapshot",
    "снимков": "snapshot",
    "статус": "status", "статуса": "status", "состояние": "status",
    "состояния": "status",
    "диск": "disk", "диска": "disk", "диски": "disk", "дисков": "disk",
    "память": "memory", "памяти": "memory", "озу": "memory",
    "сеть": "network", "сети": "network", "сетью": "network",
    "температура": "temperature", "температуры": "temperature",
    "температуру": "temperature", "температур": "temperature",
    "процессор": "cpu", "процессора": "cpu", "процессоры": "cpu",
    "загрузка": "load", "загрузки": "load", "загрузку": "load",
    "нагрузка": "load", "нагрузки": "load", "нагрузку": "load",
    "система": "system", "системы": "system", "систему": "system",
    "систем": "system", "системой": "system",
    # Web tools (0.1.6.1)
    "веб": "web", "сайт": "site", "сайта": "site", "сайте": "site",
    "ссылка": "url", "ссылку": "url", "ссылки": "url", "урл": "url",
    "запрос": "request", "запроса": "request", "запросы": "request",
    "запросить": "request", "запроси": "request",
    "скачать": "download", "скачай": "download", "скачивание": "download",
    "скачивания": "download", "загрузить": "download", "загрузи": "download",
    "файл": "file", "файла": "file", "файлы": "file", "файлов": "file",
    "файлу": "file", "файле": "file", "файлам": "file", "файлами": "file",
    "файлах": "file",
    "парсить": "parse", "распарсить": "parse", "разобрать": "parse",
    "разбери": "parse", "извлечь": "extract", "извлеки": "extract",
    "лента": "feed", "ленты": "feed", "ленту": "feed", "ленте": "feed",
    "новости": "news", "новостей": "news", "новость": "news", "новостями": "news",
    "подписка": "feed", "подписки": "feed", "подписку": "feed",
    "проверить": "check", "проверь": "check", "проверка": "check",
    "доступность": "status", "доступен": "status", "доступна": "status",
    # Everyday tools (0.1.6.1)
    "буфер": "clipboard", "буфера": "clipboard", "обмена": "clipboard",
    "обмен": "clipboard", "вставить": "paste", "вставь": "paste",
    "скопировать": "copy", "скопируй": "copy",
    "уведомление": "notify", "уведомления": "notify", "уведомлению": "notify",
    "уведомить": "notify", "оповестить": "notify", "напомнить": "reminder",
    "погода": "weather", "погоды": "weather", "погоду": "weather",
    "погоде": "weather", "прогноз": "forecast", "прогноза": "forecast",
    "прогнозу": "forecast", "прогнозы": "forecast",
    "таймер": "timer", "таймера": "timer", "таймеры": "timer",
    "таймеров": "timer", "напоминание": "reminder", "напоминания": "reminder",
    "конвертировать": "convert", "конвертируй": "convert", "перевести": "convert",
    "переведи": "convert", "единицы": "units", "единиц": "units",
    "единица": "units", "единицу": "units",
    "пароль": "password", "пароля": "password", "пароли": "password",
    "паролей": "password", "паролю": "password", "сгенерировать": "generate",
    "сгенерируй": "generate", "придумать": "generate",
    "город": "city", "города": "city", "городе": "city", "городе": "city",
    "координаты": "coordinates", "широта": "latitude", "долгота": "longitude",
    # Documents and data (0.1.6.1)
    "документ": "document", "документа": "document", "документы": "document",
    "документов": "document", "документе": "document",
    "пдф": "pdf", "пдфка": "pdf", "пдфки": "pdf",
    "ворд": "docx", "ворда": "docx", "ворде": "docx",
    "эксель": "xlsx", "экселя": "xlsx", "экселе": "xlsx",
    # Presentations (0.1.6.15): pptx_read / pptx_write.
    "презентация": "presentation", "презентации": "presentation",
    "презентацию": "presentation", "презентацией": "presentation",
    "презентаций": "presentation", "презентациям": "presentation",
    "слайд": "slide", "слайда": "slide", "слайды": "slide",
    "слайдов": "slide", "слайде": "slide", "слайду": "slide",
    "слайдом": "slide", "слайдах": "slide",
    "пауэрпоинт": "powerpoint", "пауэрпоинта": "powerpoint",
    "пауэрпоинте": "powerpoint", "поверпоинт": "powerpoint",
    "ппт": "pptx", "пптх": "pptx",
    # Office review and slide editing (0.1.6.16): docx_review / pptx_edit.
    "комментарий": "comment", "комментария": "comment", "комментарию": "comment",
    "комментарии": "comment", "комментариев": "comment", "комментариям": "comment",
    "комментариями": "comment", "комментариях": "comment",
    "рецензия": "review", "рецензии": "review", "рецензию": "review",
    "рецензирование": "review", "рецензирования": "review", "рецензированию": "review",
    "правка": "tracked", "правки": "tracked", "правок": "tracked", "правку": "tracked",
    "правкам": "tracked", "правками": "tracked", "правках": "tracked",
    "исправление": "tracked", "исправления": "tracked", "исправлений": "tracked",
    "исправлению": "tracked",
    "автор": "author", "автора": "author", "автору": "author", "автором": "author",
    "авторы": "author", "авторов": "author", "авторам": "author",
    "добавить": "add", "добавь": "add", "добавьте": "add", "дополнить": "add", "дополни": "add",
    "заметка": "notes", "заметки": "notes", "заметок": "notes",
    "заметку": "notes", "заметками": "notes",
    "таблица": "table", "таблицы": "table", "таблицу": "table",
    "таблиц": "table", "таблице": "table",
    "архив": "archive", "архива": "archive", "архивы": "archive",
    "архивов": "archive", "архиве": "archive",
    "распаковать": "extract", "распакуй": "extract", "распаковка": "extract",
    "распакует": "extract",
    "заархивировать": "archive", "заархивируй": "archive", "сжать": "archive",
    "сожми": "archive", "упаковать": "archive", "упакуй": "archive",
    "база": "database", "базы": "database", "базу": "database",
    "базе": "database", "баз": "database", "бд": "database",
    "сравнить": "compare", "сравни": "compare", "сравнение": "compare",
    "сравнения": "compare", "сравнивать": "compare",
    "прочитать": "read", "прочитай": "read", "прочти": "read",
    "создать": "create", "создай": "create", "сделать": "create", "сделай": "create",
    "склеить": "merge", "склей": "merge", "объединить": "merge",
    "разделить": "split", "раздели": "split", "разбить": "split",
    # Media editing (0.1.6.7): video_edit / audio_edit.
    "видео": "video", "видеофайл": "video", "видеофайла": "video",
    "ролик": "video", "ролика": "video", "клип": "video", "клипа": "video",
    "фильм": "video", "фильма": "video", "фильме": "video",
    "аудио": "audio", "аудиофайл": "audio", "аудиофайла": "audio",
    "звук": "audio", "звука": "audio", "звуке": "audio", "звуки": "audio",
    "дорожка": "track", "дорожки": "track", "дорожку": "track",
    "музыка": "audio", "музыку": "audio", "музыки": "audio",
    "обрезать": "trim", "обрежь": "trim", "обрезание": "trim",
    "отрезать": "trim", "отрежь": "trim", "трим": "trim",
    "склейка": "merge", "склейку": "merge", "склейки": "merge",
    "соединить": "merge", "соедини": "merge", "соединение": "merge",
    "ускорить": "speed", "ускори": "speed", "ускорение": "speed",
    "замедлить": "slow", "замедли": "slow", "замедление": "slow",
    "скорость": "speed", "скорости": "speed",
    "кадрировать": "crop", "кадрируй": "crop", "кадрирование": "crop",
    "повернуть": "rotate", "поверни": "rotate", "поворот": "rotate",
    "развернуть": "rotate", "разверни": "rotate",
    "гиф": "gif", "гифка": "gif", "гифку": "gif", "гифки": "gif",
    "текст": "text", "текста": "text", "текстом": "text",
    "надпись": "text", "подпись": "text",
    "наложить": "overlay", "наложи": "overlay", "накладывать": "overlay",
    "встроить": "embed", "встрой": "embed", "встроенные": "embed",
    "убрать": "remove", "убери": "remove", "удалить": "remove",
    "удали": "remove", "удалите": "remove", "удалять": "remove", "удаляй": "remove",
    "удаление": "remove", "удаления": "remove", "удалению": "remove", "удалением": "remove",
    "сохранить": "save", "сохрани": "save", "сохраните": "save", "сохранять": "save",
    "сохранение": "save", "сохранения": "save", "сохранению": "save", "сохранением": "save",
    "субтитры": "subtitles", "субтитров": "subtitles", "субтитрами": "subtitles",
    "титры": "subtitles", "титров": "subtitles",
    "громкость": "volume", "громкости": "volume", "громче": "volume", "тише": "volume",
    "нормализовать": "normalize", "нормализация": "normalize", "нормализуй": "normalize",
    "выровнять": "normalize", "выровняй": "normalize",
    "затухание": "fade", "затухания": "fade", "фейд": "fade", "плавно": "fade",
    "шум": "noise", "шума": "noise", "шумоподавление": "denoise",
    "шумоподавления": "denoise", "очистить": "denoise", "очистка": "denoise",
    "перекодировать": "convert", "перекодируй": "convert", "перекодировка": "convert",
    "вытащить": "extract", "вытащи": "extract",
    "длительность": "duration", "секунды": "seconds",
    # Image editing (0.1.6.8): image_edit.
    "изображение": "image", "изображения": "image", "изображению": "image",
    "изображением": "image", "изображений": "image", "изображениях": "image",
    "картинка": "image", "картинки": "image", "картинку": "image",
    "картинке": "image", "картинок": "image", "картинками": "image",
    "фото": "image", "фотография": "image", "фотографии": "image",
    "фотографию": "image", "фотографий": "image", "фотку": "image",
    "фотки": "image", "фоток": "image",
    "ресайз": "resize", "ресайзить": "resize", "масштаб": "resize",
    "масштабировать": "resize", "масштабируй": "resize",
    "уменьшить": "resize", "уменьши": "resize", "увеличить": "resize",
    "увеличь": "resize", "изменить": "edit", "размер": "resize",
    "размера": "resize", "размеры": "resize", "размеру": "resize",
    "метаданные": "metadata", "метаданных": "metadata", "метаданным": "metadata",
    "метаданными": "metadata", "эксиф": "metadata", "exif": "metadata",
    "качество": "quality",
    "обрезка": "crop", "обрезку": "crop", "обрезки": "crop",
    # Network diagnostics and crawling (0.1.6.8): dns_lookup / web_crawl.
    "днс": "dns", "домен": "domain", "домена": "domain", "домену": "domain",
    "домены": "domain", "доменов": "domain", "доменное": "domain",
    "айпи": "ip", "адрес": "address", "адреса": "address", "адресу": "address",
    "адресов": "address", "адресами": "address",
    "резолв": "resolve", "резолвить": "resolve", "резолвинг": "resolve",
    "разрешение": "resolve", "разрешения": "resolve", "разрешить": "resolve",
    "разреши": "resolve",
    "имя": "host", "хост": "host",
    "хоста": "host", "хосту": "host", "хосте": "host", "хостов": "host",
    "обход": "crawl", "обходу": "crawl", "обхода": "crawl", "обойти": "crawl",
    "обходить": "crawl", "краулер": "crawler", "краулера": "crawler",
    "паук": "crawler", "паука": "crawler", "спайдер": "crawler",
    "просканировать": "crawl", "просканируй": "crawl", "сканировать": "crawl",
    "сканируй": "crawl",
    "страница": "page", "страницы": "page", "страниц": "page",
    "страницу": "page", "странице": "page", "страницам": "page",
    # Pagination walking (0.1.6.11): web_paginate.
    "пагинация": "pagination", "пагинации": "pagination", "пагинацию": "pagination",
    "пагинацией": "pagination", "пагинатор": "pager", "пагинаторы": "pager",
    "постранично": "pagination", "постраничный": "pagination", "постраничная": "pagination",
    "постраничное": "pagination", "постраничного": "pagination", "постраничной": "pagination",
    "постраничным": "pagination", "постраничном": "pagination",
    "листать": "paginate", "листаю": "paginate", "листай": "paginate",
    "полистать": "paginate", "пролистать": "paginate", "пролистай": "paginate",
    "перелистнуть": "paginate", "перелистни": "paginate", "перелистывать": "paginate",
    "следующая": "next", "следующую": "next", "следующей": "next", "следующее": "next",
    "следующий": "next", "следующих": "next",
    "далее": "next", "дальше": "next", "вперёд": "next", "вперед": "next",
    "разбивка": "pagination", "разбивки": "pagination", "разбивку": "pagination",
    "номер": "number", "номера": "number", "номеру": "number", "номером": "number",
    "каталог": "catalog", "каталога": "catalog", "каталоге": "catalog",
    "каталогу": "catalog", "каталоги": "catalog", "каталогов": "catalog",
    "каталогом": "catalog", "каталогам": "catalog",
    # File search (0.1.6.9): search_files.
    "поиск": "search", "поиска": "search", "поиску": "search", "поиске": "search",
    "поиском": "search", "искать": "search", "ищи": "search", "ищем": "search",
    "найти": "search", "найди": "search", "найдите": "search", "нахождение": "search",
    "содержимое": "content", "содержимого": "content", "содержимому": "content",
    "содержимым": "content", "содержимом": "content",
    "строка": "line", "строки": "line", "строку": "line", "строк": "line",
    "строкам": "line", "строчках": "line",
    "совпадение": "match", "совпадения": "match", "совпадений": "match",
    "совпадению": "match", "совпадениям": "match",
    "регулярка": "regex", "регулярки": "regex", "регэксп": "regex", "regexp": "regex",
    "регулярное": "regex", "регулярные": "regex", "регулярным": "regex",
    "выражение": "regex", "выражения": "regex", "выражению": "regex",
    "выражением": "regex", "выражении": "regex",
    "шаблон": "pattern", "шаблона": "pattern", "шаблону": "pattern",
    "маска": "glob", "маски": "glob", "маску": "glob", "маской": "glob",
    "маске": "glob", "маскам": "glob", "масками": "glob",
    "контекст": "context", "контекста": "context", "контексту": "context",
    "счёт": "count", "счет": "count", "количество": "count", "количества": "count",
    "имени": "name", "именем": "name", "название": "name", "названия": "name",
    "названию": "name", "названием": "name",
    "бинарные": "binary", "бинарных": "binary", "бинарным": "binary",
    "рекурсивно": "recursive", "рекурсивный": "recursive", "подпапках": "recursive",
    # Screen capture (0.1.6.9): screenshot_capture.
    "скриншот": "screenshot", "скриншота": "screenshot", "скриншоту": "screenshot",
    "скриншоты": "screenshot", "скриншотов": "screenshot", "скриншотами": "screenshot",
    "скрин": "screenshot", "скрина": "screenshot", "скринить": "screenshot",
    "скринь": "screenshot", "скриншотить": "screenshot",
    "экран": "screen", "экрана": "screen", "экране": "screen", "экрану": "screen",
    "экраны": "screen", "экранов": "screen", "экранами": "screen",
    "дисплей": "display", "дисплея": "display", "дисплее": "display",
    "монитор": "monitor", "монитора": "monitor", "мониторе": "monitor",
    "окно": "window", "окна": "window", "окну": "window", "окном": "window",
    "окон": "window", "окнами": "window",
    "захват": "capture", "захвата": "capture", "захвату": "capture",
    "захватить": "capture", "захвати": "capture", "захватывать": "capture",
    "снять": "capture", "сними": "capture", "снимать": "capture",
    "запись": "recording", "записи": "recording", "записью": "recording",
    # Personal information tools (0.1.6.10): notes / calendar.
    "заметка": "note", "заметки": "note", "заметок": "note", "заметке": "note",
    "заметку": "note", "заметкам": "note", "заметками": "note", "заметках": "note",
    "блокнот": "notes", "блокнота": "notes", "блокноте": "notes",
    "ежедневник": "notes", "ежедневника": "notes", "ежедневнике": "notes",
    "книжка": "notes", "книжки": "notes", "книжку": "notes",
    "календарь": "calendar", "календаря": "calendar", "календарю": "calendar",
    "календаре": "calendar", "календари": "calendar", "календарей": "calendar",
    "календарям": "calendar", "календарями": "calendar",
    "событие": "event", "события": "event", "событий": "event", "событию": "event",
    "событием": "event", "событии": "event", "событиям": "event", "событиями": "event",
    "встреча": "event", "встречи": "event", "встречу": "event", "встреч": "event",
    "встрече": "event", "встречей": "event", "встречам": "event",
    "мероприятие": "event", "мероприятия": "event", "мероприятий": "event",
    "мероприятию": "event", "мероприятиям": "event",
    "расписание": "calendar", "расписания": "calendar", "расписанию": "calendar",
    "расписании": "calendar", "расписанием": "calendar",
    "запланировать": "schedule", "запланируй": "schedule", "запланировал": "schedule",
    "дописать": "append", "допиши": "append", "дописывать": "append",
    "период": "range", "периода": "range", "периоде": "range", "промежуток": "range",
    "неделя": "range", "неделю": "range", "недели": "range", "недель": "range",
    "неделе": "range", "месяц": "range", "месяца": "range", "месяцев": "range",
    # Reminders (0.1.6.11): reminders.
    "напоминаний": "reminder", "напоминанию": "reminder", "напоминанием": "reminder",
    "напоминаниями": "reminder", "напоминаниях": "reminder", "напоминалка": "reminder",
    "напоминалки": "reminder", "напоминалку": "reminder", "напомни": "reminder",
    "напоминать": "reminder", "выполненное": "completed", "выполненные": "completed",
    "выполненным": "completed", "выполнено": "completed",
    "отметить": "complete",
    "отмечу": "complete", "отметь": "complete",
    # Contacts (0.1.6.12): contacts.
    "контакт": "contacts", "контакта": "contacts", "контакту": "contacts",
    "контакте": "contacts", "контакты": "contacts", "контактов": "contacts",
    "контактам": "contacts", "контактами": "contacts", "контактах": "contacts",
    "телефон": "phone", "телефона": "phone", "телефону": "phone",
    "телефоне": "phone", "телефоны": "phone", "телефонов": "phone",
    "телефонам": "phone", "телефонами": "phone", "телефонах": "phone",
    "мобильный": "phone", "мобильного": "phone", "мобильном": "phone",
    "мобильные": "phone", "сотовый": "phone", "сотового": "phone",
    "почта": "email", "почты": "email", "почту": "email", "почте": "email",
    "почтой": "email", "имейл": "email", "имейла": "email", "емейл": "email",
    "электронная": "email", "электронной": "email",
    "организация": "organization", "организации": "organization",
    "организацию": "organization", "организацией": "organization",
    "компания": "organization", "компании": "organization",
    "компанию": "organization", "компанией": "organization",
    "фирма": "organization", "фирмы": "organization", "фирму": "organization",
    "записная": "contacts", "записной": "contacts", "записную": "contacts",
    # Maps and routing (0.1.6.12): maps.
    "карта": "map", "карты": "map", "карте": "map", "карту": "map",
    "картой": "map", "картам": "map", "картами": "map", "картах": "map",
    "карт": "map",
    "геокод": "geocode", "геокода": "geocode", "геокодинг": "geocode",
    "геокодинга": "geocode", "геокодирование": "geocode",
    "геокодирования": "geocode", "геокодировать": "geocode",
    "геокодируй": "geocode",
    "маршрут": "route", "маршрута": "route", "маршруту": "route",
    "маршруте": "route", "маршруты": "route", "маршрутов": "route",
    "маршрутам": "route", "маршрутами": "route", "маршрутах": "route",
    "проложить": "route", "проложи": "route", "прокладывать": "route",
    "проехать": "route", "проеду": "route", "пройти": "route",
    "доехать": "route", "доеду": "route", "добраться": "route", "ехать": "route",
    "пешком": "walk", "пеший": "walk", "пешая": "walk", "пешее": "walk",
    "пешеходный": "walk", "пешеходная": "walk",
    "машина": "car", "машине": "car", "машину": "car", "авто": "car",
    "автомобиль": "car", "автомобиле": "car", "автомобилем": "car",
    "велосипед": "bike", "велосипеде": "bike", "велик": "bike", "велике": "bike",
    "велопуть": "bike", "веломаршрут": "bike",
    "дорога": "route", "дороги": "route", "дорогу": "route", "дороге": "route",
    "расстояние": "distance", "расстояния": "distance", "расстоянию": "distance",
    "навигация": "route", "навигации": "route",
    "навигатор": "route", "навигатора": "route",
    "локация": "location", "локации": "location", "локацию": "location",
    "местоположение": "location", "местоположения": "location",
    "обратный": "reverse", "обратная": "reverse", "обратное": "reverse",
    "обратного": "reverse", "обратную": "reverse",
    # Mail (0.1.6.13): mail.
    "письмо": "mail", "письма": "mail", "письму": "mail", "письмом": "mail",
    "письме": "mail", "писем": "mail", "письмам": "mail", "письмами": "mail",
    "письмах": "mail", "мейл": "mail", "мейла": "mail", "мейлу": "mail",
    "ящик": "mailbox", "ящика": "mailbox", "ящике": "mailbox", "ящику": "mailbox",
    "входящие": "inbox", "входящих": "inbox", "входящим": "inbox",
    "входящими": "inbox", "входящую": "inbox",
    "непрочитанное": "unread", "непрочитанные": "unread",
    "непрочитанных": "unread", "непрочитанным": "unread",
    "непрочитанными": "unread", "непрочитанная": "unread",
    "отправленные": "sent", "отправленных": "sent", "отправленное": "sent",
    "вложение": "attachment", "вложения": "attachment", "вложений": "attachment",
    "вложению": "attachment", "вложением": "attachment", "вложениями": "attachment",
    "вложениях": "attachment", "прикреплённый": "attachment",
    "прикрепленный": "attachment", "прикреплённые": "attachment",
    "отправитель": "sender", "отправителя": "sender", "отправителю": "sender",
    "отправителем": "sender", "отправители": "sender",
    "получатель": "recipient", "получателя": "recipient", "получателю": "recipient",
    "получателем": "recipient", "получатели": "recipient",
    "отправить": "send", "отправь": "send", "отправлять": "send",
    "отправка": "send", "отправки": "send", "отправке": "send",
    "отправкой": "send", "переслать": "send", "перешли": "send",
    "тема": "subject", "тему": "subject", "теме": "subject", "темы": "subject",
    "темой": "subject", "темах": "subject", "темам": "subject",
    # Page monitoring (0.1.6.13): web_monitor.
    "мониторинг": "monitor", "мониторинга": "monitor", "мониторингу": "monitor",
    "мониторингом": "monitor", "мониторить": "monitor", "мониторю": "monitor",
    "мониторь": "monitor", "мониторим": "monitor",
    "отслеживание": "monitor", "отслеживания": "monitor",
    "отслеживанию": "monitor", "отслеживанием": "monitor",
    "отслеживать": "monitor", "отслеживай": "monitor", "отслеживаю": "monitor",
    "отследить": "monitor", "отследи": "monitor", "отслеживает": "monitor",
    "следить": "monitor", "следи": "monitor", "слежу": "monitor",
    "изменение": "changes", "изменению": "changes", "изменением": "changes",
    "изменении": "changes",
    "изменилось": "changed", "изменился": "changed", "изменилась": "changed",
    "изменились": "changed", "изменится": "changed",
    "добавилось": "added", "добавились": "added", "добавлено": "added",
    "добавилась": "added", "появилось": "added", "появились": "added",
    "удалено": "removed", "удалилось": "removed", "удалились": "removed",
    "пропало": "removed", "пропали": "removed", "исчезло": "removed",
    "исчезли": "removed",
    # Launchd services (0.1.6.11): service_control.
    "служба": "service", "службы": "service", "службу": "service", "служб": "service",
    "службам": "service", "службами": "service", "службах": "service",
    "сервис": "service", "сервиса": "service", "сервисы": "service",
    "сервисов": "service", "сервису": "service",
    "демон": "daemon", "демона": "daemon", "демоны": "daemon", "демонов": "daemon",
    "агент": "agent", "агента": "agent", "агенты": "agent", "агентов": "agent",
    "автозапуск": "launchd", "автозапуска": "launchd", "автозагрузка": "launchd",
    "автозагрузки": "launchd", "лэйбл": "label", "лейбл": "label", "метка": "label",
    "метки": "label", "метку": "label", "запущенные": "running", "запущенная": "running",
    "работающие": "running", "активные": "running",
    # Package managers (0.1.6.11): package_control.
    "пакет": "package", "пакета": "package", "пакеты": "package", "пакетов": "package",
    "пакету": "package", "пакетам": "package", "пакетами": "package", "пакетах": "package",
    "менеджер": "manager", "менеджера": "manager", "менеджеры": "manager",
    "обновление": "update", "обновления": "update", "обновлений": "update",
    "обновлению": "update", "обновлением": "update", "обновить": "update",
    "обнови": "update", "обновлять": "update", "апдейт": "update",
    "версия": "version", "версии": "version", "версий": "version", "версию": "version",
    "устарел": "outdated", "устарела": "outdated", "устарели": "outdated",
    "устаревший": "outdated", "устаревшие": "outdated", "устаревших": "outdated",
    "установить": "install", "установи": "install", "установка": "install",
    "установки": "install", "установлен": "installed", "установлены": "installed",
    "установленных": "installed", "установленные": "installed",
    "пакетный": "package", "пакетного": "package",
    # Backups and SSH (0.1.6.12): backup_control / ssh_control.
    "бэкап": "backup", "бекап": "backup", "бэкапа": "backup", "бэкапу": "backup",
    "бэкапом": "backup", "бэкапы": "backup", "бэкапов": "backup", "бэкапам": "backup",
    "резервная": "backup", "резервной": "backup", "резервную": "backup",
    "резервный": "backup", "резервного": "backup", "резервному": "backup",
    "резервные": "backup", "резервных": "backup",
    "резервирование": "backup", "резервирования": "backup", "резервированию": "backup",
    "копия": "backup", "копию": "backup", "копии": "backup", "копий": "backup",
    "копиям": "backup", "копиями": "backup", "копиях": "backup",
    "восстановить": "restore", "восстанови": "restore", "восстановите": "restore",
    "восстановление": "restore", "восстановления": "restore", "восстановлению": "restore",
    "восстановлением": "restore", "восстановит": "restore", "восстанавливать": "restore",
    "манифест": "manifest", "манифеста": "manifest", "манифесте": "manifest",
    "манифестом": "manifest", "манифесту": "manifest",
    "хеш": "hash", "хэш": "hash", "хеша": "hash", "хэша": "hash", "хеши": "hash",
    "хэши": "hash", "хешей": "hash", "хэшей": "hash", "хешем": "hash",
    "контрольная": "checksum", "контрольной": "checksum", "контрольную": "checksum",
    "папка": "folder", "папки": "folder", "папку": "folder", "папок": "folder",
    "папке": "folder", "папкам": "folder", "папками": "folder", "папках": "folder",
    "директория": "folder", "директории": "folder", "директорию": "folder",
    "сервер": "server", "сервера": "server", "серверу": "server", "сервере": "server",
    "сервером": "server", "серверы": "server", "серверов": "server", "серверам": "server",
    "удалённый": "remote", "удаленный": "remote", "удалённая": "remote",
    "удаленная": "remote", "удалённую": "remote", "удаленную": "remote",
    "удалённом": "remote", "удаленном": "remote", "удалённо": "remote",
    "удаленно": "remote", "удалённые": "remote", "удаленные": "remote",
    "подключиться": "ssh", "подключись": "ssh", "подключитесь": "ssh",
    "подключение": "ssh", "подключения": "ssh", "подключению": "ssh",
    "подключаться": "ssh", "подключайся": "ssh",
    "выполнить": "run", "выполни": "run", "выполните": "run", "выполняй": "run",
    "команда": "command", "команды": "command", "команду": "command",
    "командой": "command", "команде": "command", "команд": "command",
    "командам": "command", "командами": "command",
    "проект": "folder", "проекта": "folder", "проекту": "folder",
    "проекте": "folder", "проекты": "folder", "проектов": "folder",
    # Docker and Keychain secrets (0.1.6.13): docker_control / secret_control.
    "докер": "docker", "докера": "docker", "докеру": "docker", "докере": "docker",
    "докером": "docker", "докеры": "docker", "докеров": "docker",
    "контейнер": "container", "контейнера": "container", "контейнеру": "container",
    "контейнером": "container", "контейнере": "container", "контейнеры": "container",
    "контейнеров": "container", "контейнерам": "container", "контейнерами": "container",
    "контейнерах": "container",
    "образ": "image", "образа": "image", "образу": "image", "образом": "image",
    "образе": "image", "образы": "image", "образов": "image", "образам": "image",
    "образами": "image", "образах": "image",
    "перезапуск": "restart", "перезапуска": "restart", "перезапуску": "restart",
    "перезапустить": "restart", "перезапусти": "restart", "перезапустите": "restart",
    "перезапускать": "restart", "перезапускай": "restart",
    "журнал": "log", "журнала": "log", "журналу": "log", "журнале": "log",
    "журналы": "log", "журналов": "log", "журналам": "log", "журналами": "log",
    "секрет": "secret", "секрета": "secret", "секрету": "secret", "секретом": "secret",
    "секрете": "secret", "секреты": "secret", "секретов": "secret", "секретам": "secret",
    "секретами": "secret", "секретах": "secret", "секретный": "secret",
    "секретная": "secret", "секретное": "secret", "секретные": "secret",
    "ключница": "keychain", "ключницы": "keychain", "ключницу": "keychain",
    "ключнице": "keychain", "ключницей": "keychain",
    "связка": "keychain", "связки": "keychain", "связку": "keychain",
    "связке": "keychain", "связкой": "keychain",
    "токен": "token", "токена": "token", "токену": "token", "токеном": "token",
    "токене": "token", "токены": "token", "токенов": "token", "токенам": "token",
    "токенами": "token", "токенах": "token",
    # OCR and background removal (0.1.6.17): pdf_ocr / image_remove_background.
    # "текст" and "документ" already exist above and stay generic; these forms
    # name the act of reading pixels, which is what the tool actually does.
    "распознать": "ocr", "распознай": "ocr", "распознавать": "ocr",
    "распознавание": "ocr", "распознавания": "ocr", "распознаванию": "ocr",
    "распознаванием": "ocr", "распознавании": "ocr",
    "оцифровать": "ocr", "оцифруй": "ocr", "оцифровка": "ocr", "оцифровки": "ocr",
    "распознанный": "ocr", "распознанного": "ocr",
    "скан": "ocr", "скана": "ocr", "скану": "ocr", "скане": "ocr",
    "сканы": "ocr", "сканов": "ocr", "сканам": "ocr", "сканами": "ocr",
    "фон": "background", "фона": "background", "фону": "background",
    "фоне": "background", "фоном": "background", "фоны": "background",
    "фонов": "background", "фонам": "background", "фонами": "background",
    "фонах": "background",
    "прозрачность": "transparency", "прозрачности": "transparency",
    "прозрачностью": "transparency", "прозрачный": "transparent",
    "прозрачная": "transparent", "прозрачное": "transparent",
    "прозрачные": "transparent", "прозрачным": "transparent",
    "вырезать": "cutout", "вырежи": "cutout", "вырезание": "cutout",
    "вырезания": "cutout", "вырезанию": "cutout", "вырезанием": "cutout",
    "объект": "subject", "объекта": "subject", "объекту": "subject",
    "объектом": "subject", "объекте": "subject", "объекты": "subject",
    "объектов": "subject",
    # Speech, subtitles, upscale, PDF forms, on-device translation (0.1.7.3).
    "речь": "speech", "речи": "speech", "речью": "speech",
    "транскрипт": "transcript", "транскрипта": "transcript",
    "транскрипция": "transcription", "транскрипции": "transcription",
    "аудио": "audio", "аудиофайл": "audio", "аудиозапись": "audio",
    "субтитры": "subtitle", "субтитров": "subtitle", "субтитрам": "subtitle",
    "субтитрами": "subtitle", "субтитр": "subtitle", "srt": "subtitle",
    "vtt": "subtitle", "дорожка": "track",
    "увеличить": "upscale", "увеличь": "upscale", "увеличение": "upscale",
    "увеличения": "upscale", "апскейл": "upscale", "разрешение": "resolution",
    "форма": "form", "формы": "form", "форму": "form", "форме": "form",
    "поля": "field", "поле": "field", "полей": "field", "заполнить": "fill",
    "заполни": "fill", "заполнение": "fill", "анкета": "form",
    "перевод": "translate", "перевода": "translate", "перевести": "convert",
    "переведи": "translate", "переводчик": "translate", "переводе": "translate",
    "язык": "language", "языка": "language", "языке": "language",
}


@functools.lru_cache(maxsize=16384)
def _stem(token: str) -> str:
    """Stem one token, memoized across stateless catalog rebuilds. Snowball stemmers carry
    mutable parsing state and bridge dispatch runs on parallel tool-call threads, so the
    stemmer is one-per-thread, created lazily."""
    if getattr(_thread_local, "stemmer", None) is None:
        _thread_local.stemmer = snowballstemmer.stemmer("english")
    return _thread_local.stemmer.stemWord(token)


def _tokenize(text: str) -> List[str]:
    """Lowercase alphanumeric tokens (Latin + Cyrillic), Snowball-stemmed (English); shared
    by the index and query paths so "issues" matches ``create_issue``.  Russian words pass
    through :data:`_RU_ALIASES` first so a Russian query reaches the English tool text."""
    if not text:
        return []
    return [_stem(_RU_ALIASES.get(token.lower(), token.lower())) for token in _TOKEN_RE.findall(text)]


# Curated capability vocabulary.  Tool names use terse verbs and nouns ("list_disks",
# "read_workspace_file"); users ask for the same capability in their own words ("check
# disk usage", "show disk space").  Each group is one meaning, so expanding BOTH the
# catalog and the query with its members lets a semantic paraphrase reach the tool
# without a per-tool keyword table.  Groups stay small and concrete: a broad group
# would add noise to BM25 and blur the rarest-token gate.
_SYNONYM_GROUPS: tuple[frozenset[str], ...] = (
    frozenset({"check", "list", "show", "view", "inspect", "display", "enumerate"}),
    frozenset({"disk", "storage", "volume", "space", "capacity", "drive", "mount"}),
    frozenset({"usage", "used", "free", "available", "remaining"}),
    frozenset({"search", "find", "query", "lookup", "locate"}),
    frozenset({"read", "open", "cat", "view"}),
    # "edit" is deliberately NOT a member: merging it with create/save made
    # every *_edit tool match "create ..." queries and outrank the real creator
    # (observed: "создать заметку" surfaced pptx_edit above notes).
    frozenset({"write", "save", "create", "store"}),
    frozenset({"delete", "remove", "erase"}),
    frozenset({"status", "state", "health", "info", "information"}),
    frozenset({"run", "execute", "launch", "start"}),
    frozenset({"delegate", "spawn", "subagent"}),
    frozenset({"send", "post", "deliver", "message"}),
    frozenset({"image", "picture", "photo"}),
    frozenset({"memory", "ram"}),
    frozenset({"cpu", "processor", "core"}),
    frozenset({"network", "net", "connection", "internet"}),
    frozenset({"file", "document", "folder", "directory"}),
    # Office/data format vocabulary: users ask for "Excel"/"Word"/"zip", while the
    # tool names/descriptions carry xlsx/docx/archive.  Kept format-scoped so a
    # spreadsheet query never surfaces a Word reader.
    frozenset({"docx", "word"}),
    frozenset({"xlsx", "excel", "spreadsheet", "workbook"}),
    frozenset({"pptx", "powerpoint", "presentation", "slide", "slides", "deck"}),
    # Document review vocabulary (0.1.6.16): docx_review reads comments and
    # tracked changes, pptx_edit adds a slide.  Kept separate from the diff
    # group so "changes" in a review query never pulls file_diff.
    frozenset({"comment", "comments", "annotation", "review", "feedback"}),
    frozenset({"tracked", "revision", "redline", "markup"}),
    # Slide insertion (0.1.6.16): pptx_edit.  "add"/"insert"/"append" are one
    # capability word; without the group a plain "add slide" query ranked the
    # reader first because the reader mentions slides more often.
    frozenset({"add", "insert", "append", "attach"}),
    frozenset({"archive", "zip", "tar", "7z"}),
    frozenset({"sqlite", "database", "db"}),
    frozenset({"csv", "tsv", "tabular"}),
    # Operations vocabulary: git history, process control, listening sockets, and
    # machine metrics.  Kept separate so "port" never pulls in a browser tool and
    # "kill" never matches a generic stop/close action.
    frozenset({"git", "repo", "repository", "vcs"}),
    frozenset({"commit", "commits", "revision"}),
    frozenset({"branch", "branches", "checkout", "switch"}),
    frozenset({"diff", "delta", "changes"}),
    frozenset({"rollback", "revert", "undo", "reset"}),
    frozenset({"process", "processes", "daemon", "executable"}),
    frozenset({"pid", "process", "processes"}),
    frozenset({"kill", "terminate", "signal"}),
    frozenset({"port", "ports", "socket", "sockets", "listen", "listening"}),
    frozenset({"snapshot", "overview", "metrics", "monitor"}),
    frozenset({"temperature", "thermal", "sensor", "sensors"}),
    frozenset({"memory", "ram", "swap"}),
    frozenset({"load", "utilization", "busy"}),
    # Web vocabulary (0.1.6.1): request/download/parse/status/feed.
    frozenset({"web", "http", "url", "site", "website"}),
    frozenset({"request", "fetch", "query"}),
    frozenset({"download", "fetch", "save", "file"}),
    frozenset({"parse", "extract", "scrape", "html", "json"}),
    frozenset({"feed", "rss", "atom", "news"}),
    # Pagination vocabulary (0.1.6.11): web_paginate.  Kept narrow so "next"
    # never pulls a chat or scheduler tool, and "number" does not become a
    # generic numeric query.
    frozenset({"pagination", "paginate", "pager", "paging", "paged"}),
    frozenset({"next", "following", "forward"}),
    # Everyday vocabulary (0.1.6.1): clipboard/notification/weather/timer/units/password.
    frozenset({"clipboard", "paste", "copy"}),
    frozenset({"notify", "notification", "alert"}),
    frozenset({"weather", "forecast", "temperature"}),
    frozenset({"timer", "countdown", "alarm"}),
    frozenset({"convert", "conversion", "units"}),
    frozenset({"password", "passphrase", "generate"}),
    frozenset({"city", "location", "place", "coordinates"}),
    # Media vocabulary (0.1.6.7): video_edit / audio_edit.  Kept domain-scoped so
    # "cut" never reaches a document splitter and "track" never reaches a log tool.
    frozenset({"video", "movie", "clip", "footage"}),
    frozenset({"audio", "sound", "track", "music"}),
    frozenset({"trim", "cut", "shorten"}),
    frozenset({"concat", "merge", "join", "combine", "append"}),
    frozenset({"speed", "speedup", "slowmo", "tempo"}),
    frozenset({"crop", "framing"}),
    frozenset({"rotate", "rotation", "turn"}),
    frozenset({"gif", "animation"}),
    frozenset({"subtitle", "subtitles", "srt", "vtt"}),
    frozenset({"volume", "gain", "normalize", "loudnorm", "loudness"}),
    frozenset({"fade", "fadein", "fadeout"}),
    frozenset({"denoise", "noise", "cleanup"}),
    frozenset({"text", "caption", "title", "overlay", "drawtext"}),
    # Image and network vocabulary (0.1.6.8): image_edit / dns_lookup / web_crawl.
    # Kept domain-scoped: "scale" must not pull a spreadsheet tool, and "resolve"
    # must not pull a conflict-resolution helper.
    frozenset({"resize", "scale", "resample", "thumbnail"}),
    frozenset({"metadata", "exif", "iptc", "xmp"}),
    frozenset({"dns", "resolve", "resolver", "nameserver"}),
    frozenset({"ip", "ipv4", "ipv6", "address"}),
    frozenset({"hostname", "host", "domain"}),
    frozenset({"crawl", "spider", "crawler", "walk", "traverse"}),
    # Reminders, launchd services and package managers (0.1.6.11).  Kept
    # domain-scoped: "service" must not pull a web service, "package" must not
    # pull a document archive, and "update" must not pull a git commit.
    frozenset({"service", "services", "daemon", "launchd", "job"}),
    frozenset({"package", "packages", "formula", "cask", "dependency"}),
    frozenset({"outdated", "update", "upgrade", "available"}),
    frozenset({"install", "installation", "setup"}),
    # Backups and SSH (0.1.6.12).  "backup" stays separate from the generic
    # archive/zip/tar group: otherwise every archive tool matched a backup
    # query and outranked the verified-backup tool.  "restore" stays separate
    # from git's rollback, and "ssh" is not merged with the generic "host" group.
    frozenset({"backup", "backups", "dump"}),
    frozenset({"restore", "recover", "unpack"}),
    frozenset({"manifest", "checksum", "hash", "sha256"}),
    frozenset({"folder", "directory", "dir"}),
    frozenset({"ssh", "sshd", "remote"}),
    # Maps and routing (0.1.6.12): maps.  Kept domain-scoped: "address" stays
    # with the DNS group above, and "route" must not reach a network route.
    frozenset({"map", "maps", "geocode", "geocoding"}),
    frozenset({"route", "routes", "routing", "directions", "waypoint"}),
    # OCR and background removal (0.1.6.17): pdf_ocr / image_remove_background.
    # "recognize" must not be merged with the generic "read" group, or every
    # document reader would answer a screenshot-OCR query.
    frozenset({"ocr", "recognize", "recognition", "recognizer"}),
    frozenset({"background", "backdrop", "transparent", "transparency", "cutout"}),
    # Docker and Keychain secrets (0.1.6.13): docker_control / secret_control.
    # Kept away from the image-editing group so "image" still means a picture,
    # and away from the password-generator group so "secret" names Keychain
    # storage rather than password generation.
    frozenset({"docker", "container", "containers", "dockerd"}),
    frozenset({"secret", "secrets", "keychain", "credential", "credentials", "token"}),
    # Mail and page monitoring (0.1.6.13).  "mail" stays apart from the generic
    # "message" vocabulary so a chat-message query never reaches the mailbox;
    # "monitor" joins watch/track/observe without the generic "check" group.
    frozenset({"mail", "email", "imap", "smtp"}),
    frozenset({"monitor", "watch", "track", "observe"}),
)


@functools.lru_cache(maxsize=1)
def _synonyms_by_term() -> Dict[str, Tuple[str, ...]]:
    """Stemmed term -> the other members of every group it belongs to."""
    mapping: Dict[str, Tuple[str, ...]] = {}
    for group in _SYNONYM_GROUPS:
        stemmed = tuple(sorted({_stem(term) for term in group}))
        for term in stemmed:
            mapping[term] = tuple(item for item in stemmed if item != term)
    return mapping


# Function words carry no capability.  They are ignored when a query also names
# something concrete; treating them as missing intent words would reject "how much
# storage is free" before the disk tool could answer it.
_STOPWORD_WORDS = frozenset({
    "a", "an", "the", "of", "for", "to", "in", "on", "at", "by", "with", "and", "or",
    "is", "are", "be", "been", "do", "does", "did", "this", "that", "these", "those",
    "it", "its", "my", "me", "i", "you", "your", "we", "our", "how", "much", "many",
    "what", "which", "who", "when", "where", "why", "from", "as", "need", "needs",
    "want", "wants", "please", "can", "could", "should", "would", "some", "any", "all",
    "about", "into", "over", "under", "up", "down", "out", "there", "here",
})

# Russian question/function words.  They carry no capability, and without them a
# natural Russian query ("какой порт слушает") would be rejected by the
# unknown-intent gate before the aliases above could resolve it.
_RU_STOPWORD_WORDS = frozenset({
    "какой", "какая", "какие", "каком", "каких", "какую",
    "что", "где", "как", "куда", "когда", "почему", "зачем",
    "покажи", "показать", "покажите", "список", "перечисли", "перечислить",
    "мне", "мой", "моя", "мои", "наш", "наша",
    "на", "в", "во", "с", "со", "и", "или", "для", "по", "у", "о", "об",
    "от", "до", "из", "к", "ко", "не", "ни", "же", "бы", "чтобы", "если", "за",
    "это", "этот", "эта", "эти", "есть", "ли", "сейчас",
    "текущий", "текущая", "текущее", "текущие", "все", "всех", "весь",
    "работает", "работают", "запущен", "запущены", "запущено",
    "открой", "дай", "нужно", "нужен", "нужна", "можно",
    "то", "так", "там", "тут", "который", "которая", "которые",
    "сколько", "кто", "чем", "чего", "этому", "этого",
})
_STOPWORD_WORDS = _STOPWORD_WORDS | _RU_STOPWORD_WORDS


@functools.lru_cache(maxsize=1)
def _stopwords() -> frozenset[str]:
    return frozenset(_stem(word) for word in _STOPWORD_WORDS)


def _keyword_text(name: str) -> str:
    """Synonym words implied by the tool's own name (``list_disks`` -> check/storage/...)."""
    mapping = _synonyms_by_term()
    extra: List[str] = []
    for word in re.sub(r"[_.:-]", " ", name).split():
        for synonym in mapping.get(_stem(word.lower()), ()):
            if synonym not in extra:
                extra.append(synonym)
    return " ".join(extra)


def _expand_tokens(tokens: List[str]) -> List[str]:
    """Query tokens plus the curated synonyms of each, order-preserving and deduped."""
    mapping = _synonyms_by_term()
    expanded = list(tokens)
    for token in tokens:
        for synonym in mapping.get(token, ()):
            if synonym not in expanded:
                expanded.append(synonym)
    return expanded


def _fn(td: Dict[str, Any]) -> Dict[str, Any]:
    """The ``function`` block of a tool-def (``{}`` when absent/None)."""
    return td.get("function") or {}


def _registry_entry(name: str) -> Any:
    """Registry entry for ``name``; None when unregistered OR the registry raises (lookup
    failures must never fail a bridge call). Lazy import: tests patch the registry."""
    try:
        from tools.registry import registry
        return registry.get_entry(name)
    except Exception:
        return None


def _registry_toolset(name: str) -> Optional[str]:
    """Toolset of a registered tool; None when unregistered or malformed (no str toolset)."""
    toolset = getattr(_registry_entry(name), "toolset", None)
    return toolset if isinstance(toolset, str) else None


def _entry_search_text(td: Dict[str, Any], source_label: str = "") -> str:
    """Search-text blob: split name words + curated name keywords + source label +
    description + top-level parameter names (schema bodies are noise with no recall gain).
    The ``mcp__`` prefix is dropped — it is in every MCP document, so its IDF is ~0. The
    source label lets a service-name query ("linear") reach a tool whose own name omits
    the vendor; the keyword expansion makes "check disk usage" reach ``list_disks``."""
    fn = _fn(td)
    name = fn.get("name", "")
    if name.startswith("mcp__"):
        name = name[len("mcp__"):]
    name_words = re.sub(r"[_.:-]", " ", name)
    extra = source_label if source_label and source_label not in name_words.split() else ""
    keywords = _keyword_text(name)
    param_names = " ".join(((fn.get("parameters") or {}).get("properties") or {}).keys())
    return f"{name_words} {keywords} {extra} {fn.get('description', '') or ''} {param_names}"


def _classify_source(name: str) -> Tuple[str, str]:
    """Return (source_kind, source_name) for a registered tool name."""
    toolset = _registry_toolset(name)
    if toolset is None:
        return ("other", "")
    return ("mcp" if toolset.startswith("mcp-") else "plugin", toolset)


def build_catalog(tool_defs: List[Dict[str, Any]]) -> List[CatalogEntry]:
    """Build the deferred-tool catalog from the deferrable subset of tool-defs."""
    catalog: List[CatalogEntry] = []
    for td in tool_defs:
        fn = _fn(td)
        name = fn.get("name", "")
        if not name:
            continue
        source, source_name = _classify_source(name)
        # Index the human-facing label ("linear", not "mcp-linear").
        source_label = _listing_group_label(source_name) if source_name else ""
        catalog.append(CatalogEntry(
            name=name, description=fn.get("description", "") or "", schema=td, source=source,
            source_name=source_name, _tokens=_tokenize(_entry_search_text(td, source_label))))
    return catalog


def _bm25_score(query_tokens: List[str], doc_tokens: List[str], doc_lengths: List[int],
                avg_dl: float, doc_freq: Dict[str, int], n_docs: int, k1: float = 1.5,
                b: float = 0.75) -> float:
    """Standard BM25 for one query against one document (inlined; the catalog is bounded —
    typically < 500 tools — so a dependency is not worth it)."""
    score = 0.0
    dl = len(doc_tokens)
    doc_tf = Counter(doc_tokens)
    for q in query_tokens:
        df, tf = doc_freq.get(q, 0), doc_tf.get(q, 0)
        if df and tf:
            idf = math.log(1 + (n_docs - df + 0.5) / (df + 0.5))
            score += idf * tf * (k1 + 1) / (tf + k1 * (1 - b + b * dl / max(avg_dl, 1.0)))
    return score


_CorpusStats = Tuple[List[int], float, Dict[str, int], int]  # doc_lengths, avg_dl, df, n_docs


def _corpus_stats(catalog: List[CatalogEntry]) -> _CorpusStats:
    """Compute the BM25 statistics shared by every query over a catalog."""
    doc_lengths = [len(entry._tokens) for entry in catalog]
    avg_dl = sum(doc_lengths) / max(len(doc_lengths), 1)
    doc_freq = Counter(tok for entry in catalog for tok in set(entry._tokens))
    return doc_lengths, avg_dl, dict(doc_freq), len(catalog)


def _gate_token(query_tokens: List[str], doc_freq: Dict[str, int], n_docs: int) -> Optional[str]:
    """The query token with the highest IDF: the word that names the intent. ``send``,
    ``read``, ``create`` sit in dozens of tool documents and separate nothing; ``gmail``,
    ``github``, ``incident`` sit in a few and separate everything. A document without this
    token answered a different question, however many common tokens it shares.

    Tokens absent from the whole catalog are ignored: a word nobody's tool carries (the
    ``check`` in "check disk usage") must not become the gate and reject every document.
    """
    present = [token for token in query_tokens if doc_freq.get(token, 0) > 0]
    if not present:
        return None
    # Function words are never the intent: in "video to gif" the rare token "to"
    # would otherwise become the gate and admit a track-conversion tool that only
    # shares the preposition.  Prefer content words; fall back when none exist.
    content = [token for token in present if token not in _stopwords()]
    present = content or present

    def _idf(token: str) -> float:
        df = doc_freq.get(token, 0)
        return math.log(1 + (n_docs - df + 0.5) / (df + 0.5))
    return max(present, key=_idf)


# Relevance floor. The rarest-token gate stops queries whose intent word no tool carries; it
# does not stop a long hunt whose every word exists SOMEWHERE in the catalog while no single
# tool carries more than one of them (observed: "run shell command execute code python" -> a
# workflow-rerun tool sharing only "run"; the model read "results exist" as "it is in here"
# and re-searched 216 times). A document must also match MIN_QUERY_TERM_COVERAGE of the
# query's ANSWERABLE terms (present in at least one document) before it is offered. Coverage
# only engages from MIN_ANSWERABLE_TERMS_FOR_COVERAGE terms up: short queries ("list issues")
# legitimately differ from a tool by a word, and are where a coverage rule costs real recall.
MIN_QUERY_TERM_COVERAGE = 0.5
MIN_ANSWERABLE_TERMS_FOR_COVERAGE = 4


def _required_term_coverage(answerable_term_count: int) -> int:
    """How many of a query's ANSWERABLE unique terms a document must match to be offered:
    one below the engagement floor, else at least half, rounded up."""
    if answerable_term_count < MIN_ANSWERABLE_TERMS_FOR_COVERAGE:
        return 1
    return math.ceil(answerable_term_count * MIN_QUERY_TERM_COVERAGE)


def search_catalog(catalog: List[CatalogEntry], query: str, limit: int = 5, *,
                   corpus_stats: Optional[_CorpusStats] = None) -> List[CatalogEntry]:
    """Top-``limit`` catalog entries for ``query`` by BM25 (exact name match ranks first).

    Admission is by the query's rarest token (:func:`_gate_token`), not by ``score > 0``:
    BM25 is additive over the tokens a document shares with the query, so on a large catalog
    ``score > 0`` admits one-token matches and fills every slot with them (measured: "send
    gmail email" returned 5 incident tools that only shared ``email``). A missing capability
    word gates the query to nothing; a missing generic verb or function word is ignored so
    "check disk usage" can still reach ``list_disks``. When no usable token exists the
    result is empty and the caller's hint tells the model to retry.
    Long queries additionally need :func:`_required_term_coverage` of their answerable terms."""
    if not catalog or limit <= 0:
        return []
    exact_name = query.strip().lower()
    exact_hits = [entry for entry in catalog if entry.name.lower() == exact_name]
    if exact_hits:
        return exact_hits[:limit]
    original_tokens = _tokenize(query)
    if not original_tokens:
        return []
    corpus_stats = corpus_stats or _corpus_stats(catalog)
    doc_freq = corpus_stats[2]
    # A word that is neither a known capability term nor a function word, and that no
    # document carries, names something this catalog does not have ("gmail" when no mail
    # tool is loaded). Return nothing instead of offering a tool that merely shares
    # "post"/"message" — the empty-group hint tells the model to retry.
    known_vocabulary = _synonyms_by_term()
    missing_intent = [
        token for token in original_tokens
        if doc_freq.get(token, 0) == 0
        and token not in known_vocabulary
        and token not in _stopwords()
        and not token.isdigit()  # a port/number is a value, not an unknown capability
    ]
    if missing_intent:
        return []
    # Name-first resolution: when a tool's own name carries every query word,
    # that is the capability being asked for, and description-only matches
    # (e.g. session_search's "read old sessions ... or a file") are noise.
    # "read file" -> read_workspace_file only; "execute code" -> execute_code.
    def _name_tokens(entry: CatalogEntry) -> set[str]:
        return set(_tokenize(re.sub(r"[_.:-]", " ", entry.name)))

    content_tokens = [token for token in original_tokens if token not in _stopwords()] or original_tokens
    name_hits = [entry for entry in catalog if all(t in _name_tokens(entry) for t in content_tokens)]
    if name_hits:
        scored_names = sorted(
            ((_bm25_score(original_tokens, entry._tokens, *corpus_stats), entry) for entry in name_hits),
            key=lambda pair: pair[0], reverse=True,
        )
        return [entry for _, entry in scored_names[:limit]]
    # Score with the curated synonyms, but prefer the user's own words for the intent
    # gate and the coverage floor: a synonym may widen recall, never redefine the ask.
    query_tokens = _expand_tokens(original_tokens)
    answerable = {token for token in original_tokens if doc_freq.get(token, 0) > 0}
    coverage_terms = answerable or {
        token for token in query_tokens if doc_freq.get(token, 0) > 0
    }
    gate_pool = [token for token in original_tokens if doc_freq.get(token, 0) > 0]
    if not gate_pool:
        gate_pool = [token for token in query_tokens if doc_freq.get(token, 0) > 0]
    gate = _gate_token(gate_pool, doc_freq, corpus_stats[3])
    if gate is None:
        return []
    required_terms = _required_term_coverage(len(coverage_terms))

    def _admitted(entry: CatalogEntry) -> bool:
        """Carries the intent word AND enough of the answerable terms."""
        tokens = set(entry._tokens)
        return gate in tokens and sum(1 for t in coverage_terms if t in tokens) >= required_terms

    scored = [
        (_bm25_score(query_tokens, entry._tokens, *corpus_stats), entry)
        for entry in catalog if _admitted(entry)]
    scored.sort(key=lambda x: x[0], reverse=True)
    return [e for _, e in scored[:limit]]


# Sentence end: ., !, ? followed by whitespace/EOS, not inside e.g./i.e./etc.
_SENTENCE_END_RE = re.compile(r"(?<!\be\.g)(?<!\bi\.e)(?<!\betc)[.!?](?=\s|$)")


def _short_desc(description: str, max_chars: int = 60) -> str:
    """First sentence of a tool description, clipped to ``max_chars`` on a word boundary.
    ``e.g.``/``i.e.``/``etc.`` do not end a sentence; whitespace normalization and the regex
    search stay linear-time on hostile input."""
    text = " ".join((description or "").split())
    m = _SENTENCE_END_RE.search(text)
    text = text[:m.end()] if m else text
    if len(text) <= max_chars:
        return text
    clipped = text[:max_chars]
    clipped = clipped.rsplit(" ", 1)[0] if " " in clipped else clipped
    return clipped.rstrip(",;: ") + "…"


def _listing_group_label(source_name: str) -> str:
    """Human-facing group heading for a toolset, e.g. ``mcp-github`` -> ``github``."""
    label = source_name or "other"
    return label[4:] if label.startswith("mcp-") else label


def build_catalog_listing_with_form(
    deferrable: List[Dict[str, Any]], *, max_tokens: int = 4000) -> Tuple[Optional[str], str]:
    """Render the deferred-catalog manifest: ``- name: short desc`` lines grouped per source.
    Returns ``(text, form)``; form is ``"full"``, ``"names"``, ``"mixed"`` (oversized servers
    collapsed to a name + count line), ``"groups"`` (every server summarized) or ``"none"``
    (over budget even summarized -> text is None). Ordering is deterministic (sorted groups
    and tools) so the block is byte-stable — the request prefix stays cacheable. Degradation
    is PER SERVER, largest first: one huge server must not cost a small one its listing."""
    groups: Dict[str, List[Tuple[str, str]]] = {}
    for td in deferrable:
        fn = _fn(td)
        name = fn.get("name", "")
        if name:
            # _classify_source gives ("other", "") when unregistered; the label of "" is "other".
            label = _listing_group_label(_classify_source(name)[1])
            groups.setdefault(label, []).append((name, _short_desc(fn.get("description", ""))))
    if not groups:
        return None, "none"

    def render_group(label: str, mode: str) -> str:
        """Render one server's block. mode: 'full' | 'names' | 'summary'."""
        tools = sorted(groups[label])
        if mode == "summary":
            return (f"{label} ({len(tools)} tools — names not listed; "
                    f"discover via `{TOOL_SEARCH_NAME}`)")
        lines = [f"{label} tools ({len(tools)}):"]
        if mode == "full":
            lines.extend(f"- {name}: {desc}" if desc else f"- {name}" for name, desc in tools)
        else:
            lines.append(", ".join(name for name, _ in tools))
        return "\n".join(lines)

    header = ("Deferred tool catalog (call schemas via "
              f"`{TOOL_DESCRIBE_NAME}`, invoke via `{TOOL_CALL_NAME}`):")

    def assemble_if_fits(modes: Dict[str, str]) -> Optional[str]:
        text = "\n".join([header] + [render_group(lbl, modes[lbl]) for lbl in sorted(groups)])
        return text if math.ceil(len(text) / CHARS_PER_TOKEN) <= max_tokens else None

    for mode in ("full", "names"):  # 1. everything full; 2. everything names-only
        modes = {lbl: mode for lbl in groups}
        text = assemble_if_fits(modes)
        if text is not None:
            return text, mode
    # 3. Collapse the LARGEST rendered groups first (deterministic: size then label).
    for lbl in sorted(groups, key=lambda lbl: (-len(render_group(lbl, "names")), lbl)):
        modes[lbl] = "summary"
        text = assemble_if_fits(modes)
        if text is not None:
            return text, "groups" if all(m == "summary" for m in modes.values()) else "mixed"
    return None, "none"
