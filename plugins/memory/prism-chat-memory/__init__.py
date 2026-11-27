"""Prism chat memory — a self-contained MemoryProvider.

Every completed turn is stored as a compact SQLite record, and the next turn is prefixed
with relevant fragments from the current and past sessions (BM25 via FTS5, LIKE fallback).
Pre-compression checkpoints keep a session's essentials across context compaction.

Storage lives only in ``<hermes_home>/prism_chat_memory.db``; no network access is used.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from agent.memory_provider import MemoryProvider, RecallStatus
from tools.registry import tool_error

from .retrieval import (
    RecallBlock,
    RecallCache,
    cache_key,
    dedupe_hits,
    format_checkpoint_block,
    format_date,
    format_recall_block,
)
from .store import (
    DB_FILENAME,
    ChatMemoryStore,
    clip_text,
    redact_secrets,
)

logger = logging.getLogger(__name__)

PROVIDER_NAME = "prism-chat-memory"
SYSTEM_PROMPT_BLOCK = (
    "Память чата включена: фрагменты этого и прошлых разговоров подмешиваются автоматически. "
    "Инструмент chat_memory ищет, показывает, закрепляет и удаляет записи."
)
CHECKPOINT_MAX_CHARS = 1500
CHECKPOINT_TURNS = 20
CHECKPOINT_MESSAGE_CHARS = 200

CHAT_MEMORY_SCHEMA: Dict[str, Any] = {
    "name": "chat_memory",
    "description": (
        "Память текущего и прошлых чатов Prism. Actions: search — найти сохранённые фрагменты; "
        "list — показать последние записи; forget — удалить запись или всю историю текущего чата "
        "(только с confirm=true); pin — закрепить запись, чтобы её не вытесняло автоочищение."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["search", "list", "forget", "pin"],
                "description": "Действие с памятью чата.",
            },
            "query": {"type": "string", "description": "Поисковый запрос для action=search."},
            "limit": {"type": "integer", "description": "Сколько записей вернуть (по умолчанию 5)."},
            "session_only": {
                "type": "boolean",
                "description": "Для action=list: только текущий чат.",
            },
            "id": {"type": "integer", "description": "ID записи для action=forget/pin."},
            "all_for_session": {
                "type": "boolean",
                "description": "Для action=forget: удалить все записи текущего чата.",
            },
            "confirm": {
                "type": "boolean",
                "description": "Обязательное подтверждение для action=forget.",
            },
        },
        "required": ["action"],
    },
}


def _message_text(message: Any) -> str:
    """Plain text of an OpenAI-style message (string or block-list content)."""
    if not isinstance(message, dict):
        return ""
    content = message.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: List[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict):
                text = block.get("text")
                if isinstance(text, str) and text.strip():
                    parts.append(text)
        return "\n".join(parts)
    if isinstance(content, dict):
        text = content.get("text")
        return text if isinstance(text, str) else ""
    return ""


def _first_line(text: Any) -> str:
    body = str(text or "").strip()
    if not body:
        return ""
    first = body.split("\n", 1)[0].strip()
    return first or body


def build_checkpoint_text(messages: List[Dict[str, Any]], *, turns: int = CHECKPOINT_TURNS,
                          per_message: int = CHECKPOINT_MESSAGE_CHARS) -> str:
    """Checkpoint body: the last ``turns`` user messages plus the first line of each reply."""
    collected: List[List[str]] = []
    for message in messages or []:
        if not isinstance(message, dict):
            continue
        role = message.get("role")
        text = redact_secrets(_message_text(message))
        if not text.strip():
            continue
        if role == "user":
            collected.append([clip_text(text, per_message), ""])
        elif role == "assistant" and collected and not collected[-1][1]:
            collected[-1][1] = clip_text(_first_line(text), per_message)
    collected = collected[-turns:]
    if not collected:
        return ""
    lines = [f"Контрольная точка чата ({time.strftime('%Y-%m-%d')}):"]
    for user_text, assistant_text in collected:
        lines.append(f"Пользователь: {user_text}")
        if assistant_text:
            lines.append(f"Ассистент: {assistant_text}")
    return "\n".join(lines)


def clip_for_prompt(text: str, limit: int = CHECKPOINT_MAX_CHARS) -> str:
    """Keep a checkpoint's header and its newest tail within ``limit`` characters."""
    if len(text) <= limit:
        return text
    head, _, rest = text.partition("\n")
    keep = limit - len(head) - 3  # header + "\n…\n"
    if not rest or keep <= 0:
        return clip_text(text, limit)
    return head + "\n…\n" + rest[-keep:]


def _as_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on", "да"}
    return bool(value)


def _as_int(value: Any, default: int, minimum: int, maximum: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        number = default
    return max(minimum, min(maximum, number))


class PrismChatMemoryProvider(MemoryProvider):
    """Automatic per-turn capture with cross-session recall of the Prism chat."""

    def __init__(self) -> None:
        self._session_id = ""
        self._hermes_home: Optional[Path] = None
        self._store: Optional[ChatMemoryStore] = None
        self._cache = RecallCache()
        self._last_status: Optional[RecallStatus] = None
        self._last_counts: Dict[str, int] = {}
        self._lock = threading.RLock()

    @property
    def name(self) -> str:
        return PROVIDER_NAME

    # -- Availability / lifecycle -------------------------------------------

    def _resolve_home(self) -> Optional[Path]:
        if self._hermes_home is not None:
            return self._hermes_home
        try:
            from hermes_constants import get_hermes_home

            return Path(get_hermes_home()).expanduser()
        except Exception:
            raw = os.environ.get("HERMES_HOME", "").strip()
            return Path(raw).expanduser() if raw else None

    def is_available(self) -> bool:
        """True when the profile home exists and is writable; never touches the network."""
        home = self._resolve_home()
        if home is None:
            return False
        try:
            return home.is_dir() and os.access(home, os.W_OK)
        except OSError:
            return False

    def initialize(self, session_id: str, **kwargs) -> None:
        """Bind a session/profile; idempotent, and the database file is created lazily."""
        raw_home = kwargs.get("hermes_home")
        home = Path(str(raw_home)).expanduser() if raw_home else self._resolve_home()
        with self._lock:
            same_home = (
                home is not None
                and self._hermes_home is not None
                and self._same_path(home, self._hermes_home)
            )
            if not same_home and self._store is not None:
                self._close_store_locked()
            self._hermes_home = home
            self._session_id = str(session_id or "")
            self._cache.clear()
            self._last_status = None
            self._last_counts = {}

    @staticmethod
    def _same_path(left: Path, right: Path) -> bool:
        try:
            return os.path.normpath(os.path.abspath(str(left))) == os.path.normpath(os.path.abspath(str(right)))
        except OSError:
            return False

    @property
    def db_path(self) -> Optional[Path]:
        """Absolute database path for diagnostics; None until the home is known."""
        with self._lock:
            return None if self._hermes_home is None else self._hermes_home / DB_FILENAME

    def _get_store(self) -> Optional[ChatMemoryStore]:
        with self._lock:
            if self._store is None:
                if self._hermes_home is None:
                    self._hermes_home = self._resolve_home()
                if self._hermes_home is None:
                    return None
                self._store = ChatMemoryStore(self._hermes_home / DB_FILENAME)
            return self._store

    def shutdown(self) -> None:
        with self._lock:
            self._close_store_locked()
            self._cache.clear()
            self._last_status = None
            self._last_counts = {}

    def on_session_switch(self, new_session_id: str, *, parent_session_id: str = "",
                          reset: bool = False, rewound: bool = False, **kwargs) -> None:
        """Rebind the provider after /new, /resume or a compression-driven id change."""
        try:
            with self._lock:
                if new_session_id:
                    self._session_id = str(new_session_id)
                self._cache.clear()
                self._last_status = None
                self._last_counts = {}
        except Exception as exc:  # pragma: no cover - must never break a session switch
            logger.debug("prism-chat-memory on_session_switch failed: %s", exc)

    def _close_store_locked(self) -> None:
        if self._store is not None:
            try:
                self._store.close()
            except Exception as exc:  # pragma: no cover - close must stay quiet
                logger.debug("prism-chat-memory store close failed: %s", exc)
        self._store = None

    # -- Prompt / turn hooks -------------------------------------------------

    def system_prompt_block(self) -> str:
        return SYSTEM_PROMPT_BLOCK

    def sync_turn(self, user_content: str, assistant_content: str, *, session_id: str = "",
                  messages: Optional[List[Dict[str, Any]]] = None,
                  turn_author: Optional[Dict[str, Any]] = None) -> None:
        """Persist a compact turn record; any memory failure stays out of the conversation."""
        try:
            store = self._get_store()
            sid = str(session_id or self._session_id or "")
            if store is None or not sid:
                return
            store.save_turn(user_content, assistant_content, session_id=sid)
            self._cache.invalidate_session(sid)
        except Exception as exc:
            logger.debug("prism-chat-memory sync_turn failed: %s", exc)

    def on_pre_compress(self, messages: List[Dict[str, Any]]) -> str:
        """Durably checkpoint the tail of the transcript before compression."""
        try:
            if not messages:
                return ""
            store = self._get_store()
            sid = self._session_id
            if store is None or not sid:
                return ""
            text = build_checkpoint_text(messages)
            if not text:
                return ""
            store.add_entry(text, session_id=sid, kind="checkpoint", role="system")
            self._cache.invalidate_session(sid)
            return clip_for_prompt(text)
        except Exception as exc:
            logger.debug("prism-chat-memory on_pre_compress failed: %s", exc)
            return ""

    # -- Recall --------------------------------------------------------------

    def prefetch(self, query: str, *, session_id: str = "") -> str:
        """Relevant memories for the next turn, capped at ~1200 characters."""
        sid = str(session_id or self._session_id or "")
        cleaned = (query or "").strip()
        with self._lock:
            self._last_status = None
            self._last_counts = {}
        try:
            store = self._get_store()
            if store is None:
                return ""
            key = cache_key(sid, cleaned)
            cached = self._cache.get(key)
            if cached is not None:
                self._publish_status(cached)
                return cached.text

            if cleaned:
                # Fetch a few extra candidates so similarity de-duplication cannot starve the block.
                own = store.search(cleaned, limit=5, session_id=sid) if sid else store.search(cleaned, limit=5)
                other = store.search(cleaned, limit=5, exclude_session=sid) if sid else []
                own, other = dedupe_hits(own, other)
                own, other = own[:3], other[:3]
                block = RecallBlock(format_recall_block(own, other), len(own), len(other))
            else:
                row = store.latest_checkpoint(sid) if sid else None
                text = format_checkpoint_block(row["text"]) if row else ""
                block = RecallBlock(text, 1 if text else 0, 0, checkpoint=bool(text))
        except Exception as exc:
            logger.debug("prism-chat-memory prefetch failed: %s", exc)
            return ""

        self._cache.put(key, block)
        self._publish_status(block)
        return block.text

    def _publish_status(self, block: RecallBlock) -> None:
        if not block.text:
            with self._lock:
                self._last_status = None
                self._last_counts = {}
            return
        parts: List[str] = []
        if block.session_hits:
            parts.append(f"этот чат: {block.session_hits}")
        if block.other_hits:
            parts.append(f"прошлые: {block.other_hits}")
        if block.checkpoint:
            parts.append("контрольная точка")
        label = "Память чата" + (f" ({', '.join(parts)})" if parts else "")
        with self._lock:
            self._last_status = RecallStatus(provider_label=label, count=block.count or 1)
            self._last_counts = {
                "session": block.session_hits,
                "other": block.other_hits,
                "checkpoint": int(block.checkpoint),
            }

    def recall_status(self) -> Optional[RecallStatus]:
        """Only the most recent prefetch is reported; empty recall -> None."""
        return self._last_status

    def last_recall_counts(self) -> Dict[str, int]:
        """Breakdown behind ``recall_status()`` (session / other / checkpoint)."""
        return dict(self._last_counts)

    # -- Tools ---------------------------------------------------------------

    def get_tool_schemas(self) -> List[Dict[str, Any]]:
        return [CHAT_MEMORY_SCHEMA]

    def handle_tool_call(self, tool_name: str, args: Dict[str, Any], **kwargs) -> str:
        if tool_name != "chat_memory":
            return tool_error(f"Неизвестный инструмент памяти: {tool_name}")
        try:
            return self._handle_chat_memory(args or {})
        except Exception as exc:
            logger.debug("prism-chat-memory tool failed: %s", exc)
            return tool_error(f"Ошибка памяти чата: {exc}")

    def _handle_chat_memory(self, args: Dict[str, Any]) -> str:
        action = str(args.get("action") or "").strip().lower()
        store = self._get_store()
        if store is None:
            return tool_error("Память чата недоступна: каталог профиля не найден.")

        if action == "search":
            query = str(args.get("query") or "").strip()
            if not query:
                return tool_error("Укажите query для поиска.")
            limit = _as_int(args.get("limit"), 5, 1, 50)
            rows = store.search(query, limit=limit)
            items = [self._entry_payload(row, with_session=True) for row in rows]
            return self._json({
                "results": items,
                "count": len(items),
                "message": f"Найдено записей: {len(items)}.",
            })

        if action == "list":
            limit = _as_int(args.get("limit"), 10, 1, 100)
            session_only = _as_bool(args.get("session_only", False))
            scope = self._session_id if session_only else None
            rows = store.list_entries(session_id=scope, limit=limit)
            items = [self._entry_payload(row, with_session=True) for row in rows]
            return self._json({
                "entries": items,
                "count": len(items),
                "message": f"Записей: {len(items)}.",
            })

        if action == "forget":
            entry_id = args.get("id")
            all_for_session = _as_bool(args.get("all_for_session", False))
            if entry_id is None and not all_for_session:
                return tool_error("Укажите id записи или all_for_session=true.")
            if not _as_bool(args.get("confirm", False)):
                return self._json({
                    "requires_confirmation": True,
                    "message": "Удаление требует подтверждения: повторите вызов с confirm=true.",
                })
            if all_for_session:
                if not self._session_id:
                    return tool_error("Текущий чат не инициализирован.")
                deleted = store.delete_session(self._session_id)
            else:
                deleted = 1 if store.delete_entry(int(entry_id)) else 0
            self._cache.clear()
            return self._json({"deleted": deleted, "message": f"Удалено записей: {deleted}."})

        if action == "pin":
            entry_id = args.get("id")
            if entry_id is None:
                return tool_error("Укажите id записи для закрепления.")
            numeric_id = int(entry_id)
            if not store.set_pinned(numeric_id):
                return tool_error(f"Запись с id={numeric_id} не найдена.")
            self._cache.clear()
            return self._json({"id": numeric_id, "pinned": True, "message": "Запись закреплена."})

        return tool_error(f"Неизвестное действие chat_memory: {action or '—'}")

    def _entry_payload(self, row: Dict[str, Any], *, with_session: bool = False) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "id": row["id"],
            "date": format_date(row["created_at"]),
            "kind": row["kind"],
            "text": row["text"],
            "pinned": bool(row["pinned"]),
        }
        if with_session:
            payload["session_id"] = row["session_id"]
            payload["source"] = "current" if row["session_id"] == self._session_id else "past"
        return payload

    @staticmethod
    def _json(data: Dict[str, Any]) -> str:
        return json.dumps(data, ensure_ascii=False)


def register(ctx) -> None:
    """Register the provider with the Prism plugin system."""
    ctx.register_memory_provider(PrismChatMemoryProvider())
