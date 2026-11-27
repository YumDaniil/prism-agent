"""Chat-memory RPCs behind the Flutter command center.

The rules these tests pin: a read never creates or edits the database, the
counters describe the whole store while search filters only the page, a pin is
persisted, and a full clear is refused on the wire unless it carries an explicit
confirmation.
"""

from __future__ import annotations

import hashlib
import importlib.util
from pathlib import Path

import pytest

import tui_gateway.server as server
from prism_cli.main import register_prism_gateway_handlers

register_prism_gateway_handlers(server)

STORE_PATH = (
    Path(__file__).resolve().parents[2]
    / "plugins"
    / "memory"
    / "prism-chat-memory"
    / "store.py"
)


def _store_module():
    spec = importlib.util.spec_from_file_location("prism_chat_memory_store_test", STORE_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _use_profile(tmp_path, monkeypatch) -> Path:
    (tmp_path / "config.yaml").write_text("", encoding="utf-8")
    monkeypatch.setattr(server, "_hermes_home", tmp_path)
    server._cfg_cache = None
    server._cfg_sig = None
    server._cfg_path = None
    return tmp_path / "prism_chat_memory.db"


def _seed(db_path: Path) -> list[int]:
    store = _store_module().ChatMemoryStore(db_path)
    try:
        first = store.add_entry(
            "Пользователь: расскажи про проект Prism | Ассистент: это локальный клиент.",
            session_id="chat-1",
            kind="turn",
        )
        second = store.add_entry(
            "Пользователь: как устроена память чата? | Ассистент: записи лежат в SQLite.",
            session_id="chat-1",
            kind="turn",
            pinned=True,
        )
        third = store.add_entry(
            "Контрольная точка: обсудили поиск по словам.",
            session_id="chat-2",
            kind="checkpoint",
        )
    finally:
        store.close()
    return [first, second, third]


def _snapshot(server_module, **params):
    return server_module._methods["prism.memory.snapshot"]("rid-memory", params)["result"]


def test_snapshot_of_a_missing_database_is_empty_and_creates_nothing(
    tmp_path, monkeypatch
):
    db_path = _use_profile(tmp_path, monkeypatch)

    payload = _snapshot(server)

    assert payload["available"] is True
    assert payload["database_exists"] is False
    assert payload["total_entries"] == 0
    assert payload["session_count"] == 0
    assert payload["database_size_bytes"] == 0
    assert payload["entries"] == []
    assert payload["can_pin"] is True
    assert not db_path.exists()


def test_snapshot_reports_whole_database_counters_and_newest_first(
    tmp_path, monkeypatch
):
    db_path = _use_profile(tmp_path, monkeypatch)
    ids = _seed(db_path)

    payload = _snapshot(server)

    assert payload["available"] is True
    assert payload["database_exists"] is True
    assert payload["total_entries"] == 3
    assert payload["session_count"] == 2
    assert payload["database_size_bytes"] == db_path.stat().st_size
    assert [row["id"] for row in payload["entries"]] == [ids[2], ids[1], ids[0]]
    assert payload["entries"][0]["kind"] == "checkpoint"
    assert payload["entries"][1]["pinned"] is True
    assert payload["entries"][1]["session_id"] == "chat-1"


def test_snapshot_search_matches_words_case_insensitively(tmp_path, monkeypatch):
    db_path = _use_profile(tmp_path, monkeypatch)
    _seed(db_path)

    upper = _snapshot(server, query="ПРОЕКТ")
    lower = _snapshot(server, query="память")
    missing = _snapshot(server, query="вертолёт")

    assert [row["id"] for row in upper["entries"]] == [1]
    assert "проект" in upper["entries"][0]["text"].lower()
    assert [row["id"] for row in lower["entries"]] == [2]
    assert missing["entries"] == []
    # Counters stay database-wide under a search.
    assert upper["total_entries"] == 3
    assert upper["session_count"] == 2


def test_snapshot_does_not_modify_the_database_file(tmp_path, monkeypatch):
    db_path = _use_profile(tmp_path, monkeypatch)
    _seed(db_path)
    before = hashlib.sha256(db_path.read_bytes()).hexdigest()

    _snapshot(server, query="память")

    assert hashlib.sha256(db_path.read_bytes()).hexdigest() == before


def test_pin_and_unpin_are_persisted(tmp_path, monkeypatch):
    db_path = _use_profile(tmp_path, monkeypatch)
    _, second, _ = _seed(db_path)

    unpinned = server._methods["prism.memory.pin"](
        "rid-pin", {"id": second, "pinned": False}
    )["result"]
    assert unpinned == {"id": second, "pinned": False}
    assert _snapshot(server)["entries"][1]["pinned"] is False

    pinned = server._methods["prism.memory.pin"](
        "rid-pin", {"id": second, "pinned": True}
    )["result"]
    assert pinned == {"id": second, "pinned": True}
    assert _snapshot(server)["entries"][1]["pinned"] is True


def test_pin_unknown_entry_is_4044(tmp_path, monkeypatch):
    db_path = _use_profile(tmp_path, monkeypatch)
    _seed(db_path)

    response = server._methods["prism.memory.pin"](
        "rid-pin", {"id": 9999, "pinned": True}
    )

    assert response["error"]["code"] == 4044
    assert "not found" in response["error"]["message"]


def test_delete_one_entry_removes_only_that_row(tmp_path, monkeypatch):
    db_path = _use_profile(tmp_path, monkeypatch)
    first, second, _ = _seed(db_path)

    deleted = server._methods["prism.memory.delete"]("rid-del", {"id": second})["result"]
    again = server._methods["prism.memory.delete"]("rid-del", {"id": second})["result"]
    payload = _snapshot(server)

    assert deleted == {"deleted": True}
    assert again == {"deleted": False}
    assert payload["total_entries"] == 2
    assert [row["id"] for row in payload["entries"]] == [3, first]


def test_clear_requires_confirmation_then_removes_every_entry(tmp_path, monkeypatch):
    db_path = _use_profile(tmp_path, monkeypatch)
    _seed(db_path)

    refused = server._methods["prism.memory.clear"]("rid-clear", {})
    untouched = _snapshot(server)
    cleared = server._methods["prism.memory.clear"](
        "rid-clear", {"confirm": True}
    )["result"]
    after = _snapshot(server)

    assert refused["error"]["code"] == 4002
    assert untouched["total_entries"] == 3
    assert cleared == {"deleted": 3}
    assert after["total_entries"] == 0
    assert after["session_count"] == 0
    assert after["entries"] == []
    assert after["database_exists"] is True


def test_empty_database_file_is_an_empty_store_not_an_error(tmp_path, monkeypatch):
    db_path = _use_profile(tmp_path, monkeypatch)
    db_path.write_bytes(b"")

    payload = _snapshot(server)

    assert payload["available"] is True
    assert payload["database_exists"] is True
    assert payload["total_entries"] == 0
    assert payload["entries"] == []


def test_unreadable_database_is_reported_without_inventing_counts(
    tmp_path, monkeypatch
):
    db_path = _use_profile(tmp_path, monkeypatch)
    db_path.write_bytes(b"not a sqlite database")

    payload = _snapshot(server)

    assert payload["available"] is False
    assert payload["reason"] == "database_unreadable"
    assert payload["database_exists"] is True
    assert payload["total_entries"] == 0
    assert payload["entries"] == []


@pytest.mark.parametrize(
    "params",
    [
        {"query": 5},
        {"limit": 0},
        {"limit": 201},
        {"limit": True},
    ],
)
def test_snapshot_rejects_invalid_params(tmp_path, monkeypatch, params):
    _use_profile(tmp_path, monkeypatch)

    response = server._methods["prism.memory.snapshot"]("rid-memory", params)

    assert response["error"]["code"] == 4002


def test_rpc_list_exposes_the_memory_methods():
    payload = server._methods["prism.rpc.list"]("rid-rpc", {})["result"]

    for name in (
        "prism.memory.snapshot",
        "prism.memory.pin",
        "prism.memory.delete",
        "prism.memory.clear",
    ):
        assert name in payload["methods"]
