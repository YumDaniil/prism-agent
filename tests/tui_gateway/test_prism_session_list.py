"""Core session-store contracts used by the Flutter chat history client.

The Flutter sidebar reads `session.list`, resumes/history-reads a stored chat,
renames through `session.title` / `prism.session.title`, and deletes through
`session.delete`. These tests exercise the real SessionDB (in a temp home) so a
field rename or an over-eager filter cannot silently empty the sidebar.
"""

from __future__ import annotations

import time
from contextlib import nullcontext

import pytest

import tui_gateway.server as srv


@pytest.fixture
def store(tmp_path, monkeypatch):
    home = tmp_path / "hermes-home"
    home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.setenv("PRISM_HOME", str(home))
    from hermes_state import SessionDB

    db = SessionDB(db_path=home / "state.db")
    try:
        yield db
    finally:
        db.close()


def _seed(db, session_id: str = "s1", title: str = "Сборка") -> float:
    db.create_session(session_id, "prism")
    last_timestamp = time.time() - 60
    db.append_message(session_id, "user", "Почему падает CI?", timestamp=last_timestamp - 5)
    db.append_message(session_id, "assistant", "Причина — часовой пояс.", timestamp=last_timestamp)
    db.set_session_title(session_id, title)
    return last_timestamp


def test_session_list_exposes_recency_for_sidebar_grouping(store, monkeypatch):
    last_timestamp = _seed(store)
    monkeypatch.setattr(srv, "_get_db", lambda: store)

    envelope = srv._methods["session.list"](1, {"limit": 20})

    assert "error" not in envelope
    rows = envelope["result"]["sessions"]
    assert len(rows) == 1
    row = rows[0]
    assert row["id"] == "s1"
    assert row["title"] == "Сборка"
    assert row["preview"] == "Почему падает CI?"
    assert row["message_count"] == 2
    assert row["last_active"] == pytest.approx(last_timestamp)
    assert row["last_active"] > 0


def test_session_delete_removes_the_stored_row(store, monkeypatch):
    _seed(store)
    monkeypatch.setattr(srv, "_sessions", {})
    monkeypatch.setattr(
        srv, "_profile_db", lambda _params, writer=False: nullcontext(store)
    )

    envelope = srv._methods["session.delete"](2, {"session_id": "s1"})

    assert envelope["result"] == {"deleted": "s1"}
    assert store.get_session("s1") is None


def test_session_delete_refuses_a_live_session(store, monkeypatch):
    _seed(store)
    live = {"runtime-1": {"session_key": "s1"}}
    monkeypatch.setattr(srv, "_sessions", live)
    monkeypatch.setattr(
        srv, "_profile_db", lambda _params, writer=False: nullcontext(store)
    )

    envelope = srv._methods["session.delete"](3, {"session_id": "s1"})

    assert envelope["error"]["code"] == 4023
    assert store.get_session("s1") is not None


def test_prism_session_title_renames_a_closed_chat(store, monkeypatch):
    _seed(store, title="Старое имя")
    monkeypatch.setattr(
        srv, "_profile_db", lambda _params, writer=False: nullcontext(store)
    )
    from prism_cli.main import register_prism_gateway_handlers

    register_prism_gateway_handlers(srv)

    envelope = srv._methods["prism.session.title"](
        4, {"session_id": "s1", "title": "Новое имя"}
    )

    assert envelope["result"]["title"] == "Новое имя"
    assert store.get_session_title("s1") == "Новое имя"

