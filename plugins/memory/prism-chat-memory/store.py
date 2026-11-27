"""SQLite storage for the Prism chat-memory provider.

One database per Hermes home (``prism_chat_memory.db``) holding compact turn records,
pre-compression checkpoints and notes. The connection is opened lazily so ``initialize()``
never touches the filesystem. FTS5 is used for BM25 ranking when the interpreter ships it;
otherwise every search degrades to LIKE without raising.
"""

from __future__ import annotations

import hashlib
import logging
import re
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

DB_FILENAME = "prism_chat_memory.db"
MAX_ENTRIES_PER_SESSION = 400
MIN_TURN_CHARS = 40
USER_CLIP = 300
ASSISTANT_CLIP = 500
MAX_STORED_CHARS = 10000

_SCHEMA = """
CREATE TABLE IF NOT EXISTS entries (
    id         INTEGER PRIMARY KEY,
    session_id TEXT NOT NULL,
    kind       TEXT NOT NULL CHECK(kind IN ('turn','checkpoint','note')),
    role       TEXT,
    text       TEXT NOT NULL,
    created_at REAL NOT NULL,
    hash       TEXT NOT NULL UNIQUE,
    pinned     INTEGER NOT NULL DEFAULT 0,
    chars      INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_entries_session_created ON entries(session_id, created_at);
"""

_FTS_SCHEMA = """
CREATE VIRTUAL TABLE IF NOT EXISTS entries_fts USING fts5(text);
"""

_FTS_TRIGGERS = """
CREATE TRIGGER IF NOT EXISTS entries_fts_ai AFTER INSERT ON entries BEGIN
    INSERT INTO entries_fts(rowid, text) VALUES (new.id, new.text);
END;

CREATE TRIGGER IF NOT EXISTS entries_fts_ad AFTER DELETE ON entries BEGIN
    DELETE FROM entries_fts WHERE rowid = old.id;
END;

CREATE TRIGGER IF NOT EXISTS entries_fts_au AFTER UPDATE OF text ON entries BEGIN
    UPDATE entries_fts SET text = new.text WHERE rowid = new.id;
END;
"""

_TOKEN_RE = re.compile(r"\w+", re.UNICODE)


def collapse_whitespace(text: Any) -> str:
    """Single-line form of *text* (None becomes "")."""
    return re.sub(r"\s+", " ", str(text or "")).strip()


_SECRET_ASSIGNMENT = re.compile(
    r"(?i)\b(api[_-]?key|access[_-]?key|token|secret|password|passwd|authorization)\b"
    r"\s*[:=]\s*(\"[^\"]*\"|'[^']*'|[^\s,;]+)"
)
_SECRET_BEARER = re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]{8,}")
_SECRET_PREFIX = re.compile(
    r"\b(?:sk-[A-Za-z0-9_-]{12,}|ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}"
    r"|AKIA[0-9A-Z]{16}|xox[baprs]-[A-Za-z0-9-]{10,})"
)
_REDACTED = "[REDACTED]"


def redact_secrets(text: str) -> str:
    """Strip credentials before anything reaches the memory database.

    The chat-memory store keeps excerpts of every turn, so a pasted key or
    password would otherwise live there indefinitely. This mirrors the session
    log redaction: values assigned to secret-looking keys, bearer tokens and
    well-known token prefixes are replaced, benign text is untouched.
    """
    if not text:
        return text
    cleaned = _SECRET_BEARER.sub(lambda m: f"{m.group(1)} {_REDACTED}", text)
    cleaned = _SECRET_PREFIX.sub(_REDACTED, cleaned)

    def _replace(match: re.Match[str]) -> str:
        value = match.group(2)
        if value.strip("\"'") in {_REDACTED, "***"}:
            return match.group(0)
        quote = value[0] if value[:1] in {"\"", "'"} else ""
        return f"{match.group(1)}={quote}{_REDACTED}{quote}"

    return _SECRET_ASSIGNMENT.sub(_replace, cleaned)


def clip_text(text: Any, limit: int) -> str:
    """Collapse whitespace and bound *text* to *limit* characters, marking a cut with an ellipsis."""
    body = collapse_whitespace(text)
    if limit <= 0 or len(body) <= limit:
        return body
    return body[: max(0, limit - 1)].rstrip() + "…"


def build_turn_text(user_content: Any, assistant_content: Any) -> str:
    """Compact one-line turn record: user text <=300 chars plus assistant text <=500 chars."""
    user = redact_secrets(clip_text(user_content, USER_CLIP))
    assistant = redact_secrets(clip_text(assistant_content, ASSISTANT_CLIP))
    parts = []
    if user:
        parts.append(f"Пользователь: {user}")
    if assistant:
        parts.append(f"Ассистент: {assistant}")
    return " | ".join(parts)


def entry_hash(session_id: str, text: str) -> str:
    """Stable dedupe key: sha1(session_id + text)."""
    payload = (str(session_id or "") + str(text or "")).encode("utf-8", "replace")
    return hashlib.sha1(payload).hexdigest()


def build_fts_match(query: str, max_terms: int = 12) -> str:
    """Safe FTS5 MATCH expression: quoted word tokens OR-ed together.

    User text is never spliced into the expression, so FTS operators (``AND``, ``NEAR``,
    quotes, parentheses, ``*``) cannot produce a syntax error.
    """
    seen = set()
    terms: List[str] = []
    for token in _TOKEN_RE.findall(query or ""):
        if len(token) < 2:
            continue
        lowered = token.lower()
        if lowered in seen:
            continue
        seen.add(lowered)
        terms.append(token)
        if len(terms) >= max_terms:
            break
    return " OR ".join(f'"{term}"*' if len(term) >= 3 else f'"{term}"' for term in terms)


def escape_fts_query(query: str) -> str:
    """Last-resort FTS5 literal: the whole query as one quoted phrase."""
    body = (query or "").strip()
    if not body:
        return ""
    return '"' + body.replace('"', '""') + '"'


def like_pattern(term: str) -> str:
    """Escape LIKE wildcards in *term* (use with ``ESCAPE '\\'``)."""
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _apply_wal(conn: sqlite3.Connection) -> None:
    """Prefer the repo's WAL fallback helper; keep DELETE when the filesystem refuses WAL."""
    try:
        from hermes_state_wal import apply_wal_with_fallback

        apply_wal_with_fallback(conn, db_label=f"{DB_FILENAME} (prism-chat-memory)")
        return
    except Exception as exc:  # pragma: no cover - helper is optional outside the repo
        logger.debug("WAL helper unavailable for %s: %s", DB_FILENAME, exc)
    try:
        conn.execute("PRAGMA journal_mode=WAL")
    except sqlite3.Error as exc:  # pragma: no cover - NFS/SMB/FUSE degradation
        logger.debug("WAL refused for %s: %s", DB_FILENAME, exc)


class ChatMemoryStore:
    """Lazily connected SQLite store with a short re-entrant write lock."""

    def __init__(self, db_path: "str | Path", *, timeout: float = 2.0,
                 enable_fts: Optional[bool] = None) -> None:
        self.db_path = Path(db_path).expanduser()
        self._timeout = float(timeout)
        self._force_no_fts = enable_fts is False
        self._conn: Optional[sqlite3.Connection] = None
        self._lock = threading.RLock()
        self._fts = False

    # -- Connection / schema -------------------------------------------------

    @property
    def fts_enabled(self) -> bool:
        """Whether searches use FTS5 (valid after the first connection)."""
        return self._fts

    def _connection(self) -> sqlite3.Connection:
        with self._lock:
            return self._connection_locked()

    def _connection_locked(self) -> sqlite3.Connection:
        if self._conn is None:
            self._conn = self._create_connection()
        return self._conn

    def _create_connection(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(
            str(self.db_path),
            timeout=self._timeout,
            check_same_thread=False,
            isolation_level=None,  # autocommit; explicit BEGIN IMMEDIATE for write batches
        )
        conn.row_factory = sqlite3.Row
        try:
            conn.execute(f"PRAGMA busy_timeout={int(self._timeout * 1000)}")
            _apply_wal(conn)
            self._init_schema(conn)
        except Exception:
            try:
                conn.close()
            except sqlite3.Error:
                pass
            raise
        return conn

    def _init_schema(self, conn: sqlite3.Connection) -> None:
        conn.executescript(_SCHEMA)
        self._init_fts(conn)

    def _init_fts(self, conn: sqlite3.Connection) -> None:
        if self._force_no_fts:
            self._fts = False
            return
        existing = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'entries_fts'"
        ).fetchone() is not None
        try:
            conn.execute(_FTS_SCHEMA)
            conn.executescript(_FTS_TRIGGERS)
        except sqlite3.Error as exc:
            # A Python build without FTS5 (or a read-only/legacy build) must not break the provider.
            self._fts = False
            logger.debug("FTS5 unavailable for %s; using LIKE search: %s", DB_FILENAME, exc)
            return
        self._fts = True
        if not existing:
            # The FTS table was just created for a database that may already hold rows.
            try:
                conn.execute(
                    "INSERT INTO entries_fts(rowid, text) "
                    "SELECT id, text FROM entries WHERE id NOT IN (SELECT rowid FROM entries_fts)"
                )
            except sqlite3.Error as exc:  # pragma: no cover - defensive
                logger.debug("FTS backfill failed for %s: %s", DB_FILENAME, exc)

    # -- Writes --------------------------------------------------------------

    def add_entry(self, text: str, *, session_id: str, kind: str = "note",
                  role: Optional[str] = None, pinned: bool = False) -> Optional[int]:
        """Insert one entry (deduplicated by sha1) and trim the session; returns the new id."""
        body = str(text or "").strip()
        if not body or not session_id:
            return None
        if len(body) > MAX_STORED_CHARS:
            body = body[: MAX_STORED_CHARS - 1].rstrip() + "…"
        digest = entry_hash(session_id, body)
        with self._lock:
            conn = self._connection_locked()
            new_id: Optional[int] = None
            conn.execute("BEGIN IMMEDIATE")
            try:
                cursor = conn.execute(
                    "INSERT OR IGNORE INTO entries "
                    "(session_id, kind, role, text, created_at, hash, pinned, chars) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (session_id, kind, role, body, time.time(), digest, 1 if pinned else 0, len(body)),
                )
                if cursor.rowcount > 0:
                    new_id = int(cursor.lastrowid) if cursor.lastrowid is not None else None
                    self._trim_locked(conn, session_id)
                conn.execute("COMMIT")
            except Exception:
                try:
                    conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
                raise
        return new_id

    def save_turn(self, user_content: Any, assistant_content: Any, *, session_id: str) -> Optional[int]:
        """Persist a compact turn record; empty or sub-40-character turns are skipped."""
        user = collapse_whitespace(user_content)
        assistant = collapse_whitespace(assistant_content)
        if not user and not assistant:
            return None
        if len(user) + len(assistant) < MIN_TURN_CHARS:
            return None
        text = build_turn_text(user, assistant)
        if not text:
            return None
        return self.add_entry(text, session_id=session_id, kind="turn", role="user+assistant")

    def _trim_locked(self, conn: sqlite3.Connection, session_id: str) -> None:
        """Keep at most MAX_ENTRIES_PER_SESSION rows per session, evicting oldest unpinned rows."""
        pinned = conn.execute(
            "SELECT COUNT(*) FROM entries WHERE session_id = ? AND pinned = 1", (session_id,)
        ).fetchone()[0]
        budget = max(0, MAX_ENTRIES_PER_SESSION - int(pinned))
        conn.execute(
            "DELETE FROM entries WHERE session_id = ? AND pinned = 0 AND id NOT IN ("
            " SELECT id FROM entries WHERE session_id = ? AND pinned = 0"
            " ORDER BY created_at DESC, id DESC LIMIT ?)",
            (session_id, session_id, budget),
        )

    def set_pinned(self, entry_id: int, pinned: bool = True) -> bool:
        """Pin/unpin one entry; False when the id does not exist."""
        with self._lock:
            conn = self._connection_locked()
            cursor = conn.execute(
                "UPDATE entries SET pinned = ? WHERE id = ?", (1 if pinned else 0, int(entry_id))
            )
            return cursor.rowcount > 0

    def delete_entry(self, entry_id: int) -> bool:
        """Delete one entry (FTS rows follow via trigger); False when absent."""
        with self._lock:
            conn = self._connection_locked()
            cursor = conn.execute("DELETE FROM entries WHERE id = ?", (int(entry_id),))
            return cursor.rowcount > 0

    def delete_session(self, session_id: str) -> int:
        """Delete every entry of a session, pinned rows included; returns the deleted count."""
        if not session_id:
            return 0
        with self._lock:
            conn = self._connection_locked()
            cursor = conn.execute("DELETE FROM entries WHERE session_id = ?", (session_id,))
            return int(cursor.rowcount or 0)

    # -- Reads ---------------------------------------------------------------

    def search(self, query: str, *, limit: int = 3, session_id: Optional[str] = None,
               exclude_session: Optional[str] = None) -> List[Dict[str, Any]]:
        """Best matches for *query*, BM25-ranked when FTS5 works, newest-first under LIKE."""
        body = (query or "").strip()
        if not body:
            return []
        with self._lock:
            conn = self._connection_locked()
            if self._fts:
                for expression in (build_fts_match(body), escape_fts_query(body)):
                    if not expression:
                        continue
                    try:
                        return self._search_fts(conn, expression, limit, session_id, exclude_session)
                    except sqlite3.OperationalError as exc:
                        # Malformed MATCH expression: try the escaped literal, then LIKE below.
                        logger.debug("FTS MATCH failed (%s); retrying safely", exc)
            return self._search_like(conn, body, limit, session_id, exclude_session)

    def _search_fts(self, conn: sqlite3.Connection, expression: str, limit: int,
                    session_id: Optional[str], exclude_session: Optional[str]) -> List[Dict[str, Any]]:
        where = ["entries_fts MATCH ?"]
        params: List[Any] = [expression]
        if session_id is not None:
            where.append("e.session_id = ?")
            params.append(session_id)
        if exclude_session is not None:
            where.append("e.session_id != ?")
            params.append(exclude_session)
        params.append(max(1, int(limit)))
        sql = (
            "SELECT e.*, bm25(entries_fts) AS rank FROM entries_fts "
            "JOIN entries e ON e.id = entries_fts.rowid "
            "WHERE " + " AND ".join(where) + " ORDER BY rank, e.created_at DESC LIMIT ?"
        )
        return [self._row_to_dict(row) for row in conn.execute(sql, params).fetchall()]

    def _search_like(self, conn: sqlite3.Connection, query: str, limit: int,
                     session_id: Optional[str], exclude_session: Optional[str]) -> List[Dict[str, Any]]:
        terms = [token for token in _TOKEN_RE.findall(query) if token][:10]
        if not terms:
            terms = [query]
        where = []
        params: List[Any] = []
        for term in terms:
            where.append("e.text LIKE ? ESCAPE '\\'")
            params.append(f"%{like_pattern(term)}%")
        if session_id is not None:
            where.append("e.session_id = ?")
            params.append(session_id)
        if exclude_session is not None:
            where.append("e.session_id != ?")
            params.append(exclude_session)
        params.append(max(1, int(limit)))
        sql = (
            "SELECT e.* FROM entries e WHERE " + " AND ".join(where) +
            " ORDER BY e.created_at DESC LIMIT ?"
        )
        return [self._row_to_dict(row) for row in conn.execute(sql, params).fetchall()]

    def latest_checkpoint(self, session_id: str) -> Optional[Dict[str, Any]]:
        """Most recent checkpoint of a session, or None."""
        if not session_id:
            return None
        with self._lock:
            row = self._connection_locked().execute(
                "SELECT * FROM entries WHERE session_id = ? AND kind = 'checkpoint' "
                "ORDER BY created_at DESC, id DESC LIMIT 1",
                (session_id,),
            ).fetchone()
        return self._row_to_dict(row) if row is not None else None

    def get_entry(self, entry_id: int) -> Optional[Dict[str, Any]]:
        """One entry by id, or None."""
        with self._lock:
            row = self._connection_locked().execute(
                "SELECT * FROM entries WHERE id = ?", (int(entry_id),)
            ).fetchone()
        return self._row_to_dict(row) if row is not None else None

    def list_entries(self, *, session_id: Optional[str] = None, limit: int = 10) -> List[Dict[str, Any]]:
        """Newest-first entries, optionally scoped to one session."""
        params: List[Any] = []
        where = ""
        if session_id is not None:
            where = "WHERE session_id = ? "
            params.append(session_id)
        params.append(max(1, int(limit)))
        with self._lock:
            rows = self._connection_locked().execute(
                "SELECT * FROM entries " + where + "ORDER BY created_at DESC, id DESC LIMIT ?",
                params,
            ).fetchall()
        return [self._row_to_dict(row) for row in rows]

    def count(self, session_id: Optional[str] = None) -> int:
        """Row count for a session (or the whole database)."""
        with self._lock:
            conn = self._connection_locked()
            if session_id is None:
                return int(conn.execute("SELECT COUNT(*) FROM entries").fetchone()[0])
            return int(conn.execute(
                "SELECT COUNT(*) FROM entries WHERE session_id = ?", (session_id,)
            ).fetchone()[0])

    @staticmethod
    def _row_to_dict(row: sqlite3.Row) -> Dict[str, Any]:
        return {
            "id": int(row["id"]),
            "session_id": row["session_id"],
            "kind": row["kind"],
            "role": row["role"],
            "text": row["text"],
            "created_at": float(row["created_at"]),
            "hash": row["hash"],
            "pinned": bool(row["pinned"]),
            "chars": int(row["chars"]),
        }

    # -- Lifecycle -----------------------------------------------------------

    def close(self) -> None:
        """Close the connection; idempotent and safe to call from any thread."""
        with self._lock:
            if self._conn is not None:
                try:
                    self._conn.close()
                except sqlite3.Error as exc:
                    logger.debug("Error closing %s: %s", DB_FILENAME, exc)
                finally:
                    self._conn = None

    def __enter__(self) -> "ChatMemoryStore":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()
