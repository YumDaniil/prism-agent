"""`prism.search.messages`: the sidebar's read-only message search.

What these tests pin: the handler reads stored message text through
``SessionDB.search_messages`` (FTS5 plus its own sanitizer), returns the chat
title and a marked-up snippet, never exposes worker/archived chats, and cannot
be talked into wildcard or operator semantics by special characters.
"""

from __future__ import annotations

from contextlib import contextmanager, nullcontext
from pathlib import Path

import pytest

import tui_gateway.server as server
from hermes_state import SessionDB
from prism_cli.main import register_prism_gateway_handlers

register_prism_gateway_handlers(server)


@pytest.fixture()
def store(tmp_path: Path, monkeypatch):
    db = SessionDB(db_path=tmp_path / "state.db")
    opened: list[bool] = []

    @contextmanager
    def profile_db(_params, writer=False):
        opened.append(writer)
        yield db

    monkeypatch.setattr(server, "_profile_db", profile_db)
    try:
        yield db
    finally:
        db.close()


def _session(db: SessionDB, session_id: str, title: str, *, source: str = "prism", archived: int = 0):
    db.create_session(session_id, source=source, model="test/model")
    db.set_session_title(session_id, title)
    if archived:
        db._write_sql("UPDATE sessions SET archived = 1 WHERE id = ?", (session_id,))
    return session_id


def _call(**params):
    return server._methods["prism.search.messages"]("rid-search", params)


def test_message_hits_carry_chat_title_snippet_and_highlight_ranges(store):
    _session(store, "chat-1", "Настройка поиска")
    store.append_message("chat-1", "user", "Где искать по сообщениям?")
    store.append_message("chat-1", "assistant", "Поиск ищет по тексту сообщений.")

    payload = _call(query="поиск")["result"]

    assert payload["query"] == "поиск"
    assert payload["limit"] == 50
    assert payload["count"] == 1
    assert payload["has_more"] is False
    hit = payload["results"][0]
    assert hit["session_id"] == "chat-1"
    assert hit["session_title"] == "Настройка поиска"
    assert hit["role"] == "assistant"
    assert hit["message_id"] > 0
    assert hit["snippet"] == "Поиск ищет по тексту сообщений."
    assert hit["highlights"] == [{"start": 0, "end": 5}]
    assert ">>>" not in hit["snippet"] and "<<<" not in hit["snippet"]
    assert hit["timestamp"] is not None

    # The payload must keep matching the generated wire contract.
    from tui_gateway.contracts import METHODS

    METHODS["prism.search.messages"].result.model_validate(payload)


def test_title_match_alone_is_not_a_message_hit(store):
    _session(store, "chat-1", "Поиск по названию")
    store.append_message("chat-1", "user", "Совсем другой текст.")

    payload = _call(query="названию")["result"]

    # The sidebar filters titles locally; this RPC answers for message text only.
    assert payload["results"] == []


def test_short_query_is_rejected_before_touching_the_store(store):
    response = _call(query="я")

    assert response["error"]["code"] == 4002
    assert "2" in response["error"]["message"]


def test_limit_is_capped_at_fifty_and_has_more_is_honest(store):
    _session(store, "chat-1", "Длинный чат")
    for index in range(60):
        store.append_message("chat-1", "user", f"повторяющийся фрагмент {index}")

    capped = _call(query="повторяющийся", limit=500)["result"]
    small = _call(query="повторяющийся", limit=3)["result"]

    assert capped["limit"] == 50
    assert capped["count"] == 50
    assert capped["has_more"] is True
    assert small["limit"] == 3
    assert small["count"] == 3
    assert small["has_more"] is True


@pytest.mark.parametrize("query", ["100%", "under_score", '"x', "**", "OR", "();--", "%%", "__"])
def test_special_characters_are_literals_and_never_match_everything(store, query):
    _session(store, "chat-1", "Спецсимволы")
    store.append_message("chat-1", "user", "Обычный текст без совпадений.")

    response = _call(query=query)

    assert "error" not in response, f"{query!r} must not break the query"
    assert response["result"]["results"] == []


def test_percent_is_a_literal_and_finds_the_literal_text(store):
    _session(store, "chat-1", "Проценты")
    store.append_message("chat-1", "assistant", "Скидка 100% на первый месяц.")

    payload = _call(query="100%")["result"]

    assert payload["count"] == 1
    assert "100%" in payload["results"][0]["snippet"]


def test_archived_and_worker_chats_are_not_exposed(store):
    _session(store, "archived-1", "Архив", archived=1)
    _session(store, "worker-1", "Воркер", source="kanban")
    _session(store, "visible-1", "Живой")
    for session_id in ("archived-1", "worker-1", "visible-1"):
        store.append_message(session_id, "user", "редкиймаркер в этом чате")

    payload = _call(query="редкиймаркер")["result"]

    assert [hit["session_id"] for hit in payload["results"]] == ["visible-1"]


def test_reads_do_not_ask_for_a_writer(store):
    _session(store, "chat-1", "Чтение")
    store.append_message("chat-1", "user", "только чтение")

    assert _call(query="чтение")["result"]["count"] == 1


def test_the_requested_profile_store_is_the_only_one_opened(tmp_path, monkeypatch):
    """A search never falls back to the launch profile's state.db."""
    db = SessionDB(db_path=tmp_path / "other-profile.db")
    _session(db, "chat-1", "Другой профиль")
    db.append_message("chat-1", "user", "изолированныймаркер")
    seen: list[str | None] = []

    def profile_db(params, writer=False):
        seen.append(params.get("profile"))
        return nullcontext(db)

    monkeypatch.setattr(server, "_profile_db", profile_db)
    try:
        payload = _call(query="изолированныймаркер", profile="other")["result"]
    finally:
        db.close()

    assert seen == ["other"]
    assert [hit["session_id"] for hit in payload["results"]] == ["chat-1"]


# ── 0.1.10.63: chat titles beyond the loaded list ────────────────────────────
# The sidebar matches titles it already holds in Dart and asks this RPC for the
# rest. It used to have no way to reach them: only message text was searched, an
# FTS5 index built over the stored transcript, so a Russian title whose chat had
# no matching message looked like "nothing found".


def _sessions_call(**params):
    return server._methods["prism.search.sessions"]("rid-sessions", params)


def test_russian_title_is_found_case_insensitively(store):
    _session(store, "chat-1", "Поиск по истории сообщений")
    _session(store, "chat-2", "Отчёт по релизу")
    _session(store, "chat-3", "ПОИСК в архиве")  # stored upper-case

    for query in ("поиск", "ПОИСК", "Поиск", "истории"):
        payload = _sessions_call(query=query)["result"]
        assert "chat-2" not in [hit["session_id"] for hit in payload["results"]], query
        assert "chat-1" in [hit["session_id"] for hit in payload["results"]], query

    upper = _sessions_call(query="поиск")["result"]
    assert {hit["session_id"] for hit in upper["results"]} == {"chat-1", "chat-3"}
    assert upper["query"] == "поиск"


def test_yo_and_ye_are_one_letter(store):
    _session(store, "chat-1", "Ёлка и подъезд")

    assert [hit["session_id"] for hit in _sessions_call(query="елка")["result"]["results"]] == ["chat-1"]
    assert [hit["session_id"] for hit in _sessions_call(query="ёлка")["result"]["results"]] == ["chat-1"]
    assert [hit["session_id"] for hit in _sessions_call(query="ЕЛКА")["result"]["results"]] == ["chat-1"]


def test_title_hits_carry_the_chat_row_fields(store):
    _session(store, "chat-1", "Планер на неделю")

    payload = _sessions_call(query="планер")["result"]

    assert payload["count"] == 1
    assert payload["has_more"] is False
    hit = payload["results"][0]
    assert hit["session_id"] == "chat-1"
    assert hit["title"] == "Планер на неделю"
    assert hit["last_active"] > 0
    assert hit["source"] == "prism"

    from tui_gateway.contracts import METHODS

    METHODS["prism.search.sessions"].result.model_validate(payload)


def test_archived_and_worker_titles_are_not_exposed(store):
    _session(store, "archived-1", "Поиск в старом чате", archived=1)
    _session(store, "worker-1", "Поиск воркера", source="kanban")
    _session(store, "visible-1", "Поиск в живом чате")

    payload = _sessions_call(query="поиск")["result"]

    assert [hit["session_id"] for hit in payload["results"]] == ["visible-1"]


def test_sessions_search_rejects_short_and_empty_queries(store):
    for query in ("", "   ", "я"):
        response = _sessions_call(query=query)
        assert response["error"]["code"] == 4002, query
    assert _sessions_call()["error"]["code"] == 4002


def test_sessions_search_limit_is_honest(store):
    for index in range(5):
        _session(store, f"chat-{index}", f"Поиск номер {index}")

    payload = _sessions_call(query="поиск", limit=2)["result"]

    assert payload["limit"] == 2
    assert payload["count"] == 2
    assert payload["has_more"] is True


def test_message_search_keeps_russian_terms(store):
    """The message path (FTS5 + LIKE fallback) must not lose a Cyrillic query.

    This is the store-level half of the report: with the chat title out of reach
    the client showed nothing; the message index itself answers Cyrillic, and
    the router only reaches it when the folded query is still non-empty.
    """
    _session(store, "chat-1", "Без совпадения в названии")
    store.append_message("chat-1", "user", "Проверь подключение к серверу после сбоя")
    store.append_message("chat-1", "assistant", "Подключение восстановлено за 40 секунд.")

    for query in ("подключение", "ПОДКЛЮЧЕНИЕ", "Подключение"):
        payload = _call(query=query)["result"]
        assert payload["count"] == 2, query
        assert all("одключени" in hit["snippet"].lower() for hit in payload["results"])
