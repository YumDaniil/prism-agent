"""Recall formatting, de-duplication and the 20-second prefetch cache."""

from __future__ import annotations

import hashlib
import re
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from difflib import SequenceMatcher
from typing import Any, Callable, Dict, List, Optional, Tuple

MAX_BLOCK_CHARS = 1200
ENTRY_CHARS = 180
CACHE_TTL_SECONDS = 20.0
SIMILARITY_THRESHOLD = 0.86

SESSION_HEADER = "Вспомнено из этого чата:"
OTHER_HEADER = "Из прошлых чатов:"

_WHITESPACE_RE = re.compile(r"\s+")
_WORD_RE = re.compile(r"\w+", re.UNICODE)


@dataclass(frozen=True)
class RecallBlock:
    """Rendered recall context plus the counts used for the recall indicator."""

    text: str = ""
    session_hits: int = 0
    other_hits: int = 0
    checkpoint: bool = False

    @property
    def count(self) -> int:
        return self.session_hits + self.other_hits


def format_date(created_at: Any) -> str:
    """``created_at`` epoch seconds -> local ``YYYY-MM-DD`` ("" when unparseable)."""
    try:
        return datetime.fromtimestamp(float(created_at)).strftime("%Y-%m-%d")
    except (TypeError, ValueError, OSError, OverflowError):
        return ""


def _collapse(text: Any) -> str:
    return _WHITESPACE_RE.sub(" ", str(text or "")).strip()


def _clip(text: Any, limit: int) -> str:
    body = _collapse(text)
    if limit <= 0 or len(body) <= limit:
        return body
    return body[: max(0, limit - 1)].rstrip() + "…"


def _normalized(text: Any) -> str:
    return " ".join(_WORD_RE.findall(str(text or "").lower()))[:400]


def dedupe_hits(session_hits: List[Dict[str, Any]],
                other_hits: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Drop duplicates by hash or by high text similarity, keeping session hits first."""
    kept: List[Dict[str, Any]] = []

    def keep(hit: Dict[str, Any]) -> bool:
        text = _normalized(hit.get("text", ""))
        if not text:
            return False
        digest = hit.get("hash") or ""
        for previous in kept:
            if digest and digest == (previous.get("hash") or ""):
                return False
            if SequenceMatcher(None, text, _normalized(previous.get("text", ""))).ratio() >= SIMILARITY_THRESHOLD:
                return False
        kept.append(hit)
        return True

    own = [hit for hit in session_hits if keep(hit)]
    other = [hit for hit in other_hits if keep(hit)]
    return own, other


def _entry_line(hit: Dict[str, Any]) -> str:
    text = _clip(hit.get("text", ""), ENTRY_CHARS)
    date = format_date(hit.get("created_at"))
    return f"{date} — {text}" if date else text


def _render_group(lines: List[str], budget: List[int], header: str,
                  hits: List[Dict[str, Any]]) -> None:
    if not hits:
        return

    def add(line: str) -> bool:
        cost = len(line) + (1 if lines else 0)
        if cost > budget[0]:
            return False
        lines.append(line)
        budget[0] -= cost
        return True

    if not add(header):
        return
    for hit in hits:
        if not add(_entry_line(hit)):
            return


def format_recall_block(session_hits: List[Dict[str, Any]],
                        other_hits: List[Dict[str, Any]]) -> str:
    """Render at most 3 current-session and 3 past-session hits within ~1200 characters."""
    lines: List[str] = []
    budget = [MAX_BLOCK_CHARS]
    _render_group(lines, budget, SESSION_HEADER, session_hits[:3])
    _render_group(lines, budget, OTHER_HEADER, other_hits[:3])
    return "\n".join(lines)


def format_checkpoint_block(text: Any, limit: int = MAX_BLOCK_CHARS) -> str:
    """Latest checkpoint as prompt context, keeping its header and the newest tail."""
    body = str(text or "").strip()
    if not body:
        return ""
    if len(body) <= limit:
        return body
    head, _, rest = body.partition("\n")
    keep = limit - len(head) - 3  # head + "\n…\n"
    if not rest or keep <= 0:
        return _clip(body, limit)
    return head + "\n…\n" + rest[-keep:]


def cache_key(session_id: str, query: str) -> Tuple[str, str]:
    """Cache key required by the provider contract: (session_id, sha1(query))."""
    digest = hashlib.sha1((query or "").encode("utf-8", "replace")).hexdigest()
    return (session_id or "", digest)


class RecallCache:
    """Tiny TTL cache for prefetch results; thread-safe and clock-injectable for tests."""

    def __init__(self, ttl: float = CACHE_TTL_SECONDS,
                 clock: Optional[Callable[[], float]] = None) -> None:
        self._ttl = float(ttl)
        self._clock = clock or time.monotonic
        self._items: Dict[Tuple[str, str], Tuple[float, RecallBlock]] = {}
        self._lock = threading.Lock()

    def get(self, key: Tuple[str, str]) -> Optional[RecallBlock]:
        with self._lock:
            item = self._items.get(key)
            if item is None:
                return None
            expires_at, value = item
            if expires_at <= self._clock():
                self._items.pop(key, None)
                return None
            return value

    def put(self, key: Tuple[str, str], value: RecallBlock) -> None:
        with self._lock:
            self._items[key] = (self._clock() + self._ttl, value)
            if len(self._items) > 256:
                now = self._clock()
                for stale in [k for k, (expires_at, _) in self._items.items() if expires_at <= now]:
                    self._items.pop(stale, None)

    def invalidate_session(self, session_id: str) -> None:
        with self._lock:
            for key in [k for k in self._items if k[0] == (session_id or "")]:
                self._items.pop(key, None)

    def clear(self) -> None:
        with self._lock:
            self._items.clear()
