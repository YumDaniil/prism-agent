"""Prism chat-memory provider tests (no network, temporary Hermes home per test)."""

from __future__ import annotations

import importlib
import json
import re
import sqlite3
import statistics
import time
from pathlib import Path

import pytest

PKG = "plugins.memory.prism-chat-memory"
pcm = importlib.import_module(PKG)
store_module = importlib.import_module(f"{PKG}.store")
retrieval = importlib.import_module(f"{PKG}.retrieval")

PrismChatMemoryProvider = pcm.PrismChatMemoryProvider
ChatMemoryStore = store_module.ChatMemoryStore
DB_FILENAME = store_module.DB_FILENAME

DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")


# --------------------------------------------------------------------------- helpers

def _open_db(home: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(home / DB_FILENAME)
    conn.row_factory = sqlite3.Row
    return conn


def _rows(home: Path) -> list[sqlite3.Row]:
    conn = _open_db(home)
    try:
        return conn.execute("SELECT * FROM entries ORDER BY id").fetchall()
    finally:
        conn.close()


def _count(home: Path, session_id: str | None = None) -> int:
    if not (home / DB_FILENAME).exists():
        return 0
    conn = _open_db(home)
    try:
        if session_id is None:
            return int(conn.execute("SELECT COUNT(*) FROM entries").fetchone()[0])
        return int(conn.execute(
            "SELECT COUNT(*) FROM entries WHERE session_id = ?", (session_id,)
        ).fetchone()[0])
    finally:
        conn.close()


def _turn(provider: PrismChatMemoryProvider, user: str, assistant: str,
          session_id: str = "session-a") -> None:
    provider.sync_turn(user, assistant, session_id=session_id)


@pytest.fixture
def provider(tmp_path):
    instance = PrismChatMemoryProvider()
    instance.initialize("session-a", hermes_home=str(tmp_path), platform="test",
                        agent_context="primary")
    yield instance
    instance.shutdown()


# --------------------------------------------------------------------------- contract

def test_name_schema_and_system_prompt(provider):
    assert provider.name == "prism-chat-memory"

    schemas = provider.get_tool_schemas()
    assert [schema["name"] for schema in schemas] == ["chat_memory"]
    assert schemas[0]["parameters"]["properties"]["action"]["enum"] == [
        "search", "list", "forget", "pin"
    ]

    block = provider.system_prompt_block()
    assert 0 < len(block) <= 200
    assert "chat_memory" in block


def test_initialize_is_idempotent_and_creates_db_lazily(tmp_path):
    instance = PrismChatMemoryProvider()
    instance.initialize("session-a", hermes_home=str(tmp_path))
    db_path = tmp_path / DB_FILENAME

    assert instance.db_path == db_path
    assert instance.db_path.parent == tmp_path
    assert not db_path.exists()

    first_store = instance._get_store()
    instance.initialize("session-a", hermes_home=str(tmp_path))
    assert instance._get_store() is first_store
    assert not db_path.exists(), "initialize/_get_store must not touch the database"

    _turn(instance, "Достаточно длинный пользовательский текст для записи",
          "Достаточно длинный ответ ассистента для записи")
    assert db_path.exists()
    instance.shutdown()


def test_is_available_checks_writable_home(tmp_path, monkeypatch):
    home = tmp_path / "profile"
    home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(home))
    assert PrismChatMemoryProvider().is_available() is True

    missing = tmp_path / "missing"
    monkeypatch.setenv("HERMES_HOME", str(missing))
    assert PrismChatMemoryProvider().is_available() is False

    not_a_dir = tmp_path / "regular-file"
    not_a_dir.write_text("x", encoding="utf-8")
    monkeypatch.setenv("HERMES_HOME", str(not_a_dir))
    assert PrismChatMemoryProvider().is_available() is False


# --------------------------------------------------------------------------- sync_turn

def test_sync_turn_stores_compact_single_line_record(provider, tmp_path):
    user = "Пользовательский запрос " + "очень подробные детали " * 40
    assistant = "Ответ ассистента " + "длинное объяснение " * 60
    _turn(provider, user, assistant)

    rows = _rows(tmp_path)
    assert len(rows) == 1
    row = rows[0]
    assert row["kind"] == "turn"
    assert row["session_id"] == "session-a"
    assert row["pinned"] == 0
    assert row["chars"] == len(row["text"])
    assert "\n" not in row["text"]
    assert row["text"].startswith("Пользователь: ")
    assert " | Ассистент: " in row["text"]
    assert len(row["text"]) <= 300 + 500 + 40
    assert row["text"].endswith("…")


def test_sync_turn_skips_empty_and_short_turns(provider, tmp_path):
    _turn(provider, "", "")
    _turn(provider, "привет", "ок")
    assert _count(tmp_path) == 0

    # Above the 40-character threshold is accepted.
    _turn(provider, "двадцать символов тут!", "и ещё двадцать символов")
    assert _count(tmp_path) == 1


def test_sync_turn_deduplicates_by_session_and_text(provider, tmp_path):
    for _ in range(3):
        _turn(provider, "Обсудили архитектуру плагина памяти",
              "Архитектура: store, retrieval и провайдер.")
    assert _count(tmp_path) == 1

    _turn(provider, "Обсудили архитектуру плагина памяти",
          "Архитектура: store, retrieval и провайдер.", session_id="session-b")
    assert _count(tmp_path) == 2


# --------------------------------------------------------------------------- prefetch

def test_prefetch_returns_relevant_current_session_context(provider):
    _turn(provider, "Настроили кварцевый телескоп на балконе",
          "Юстировка заняла два часа, ночь была ясной.")
    _turn(provider, "Обсудили рецепт брокколи с чесноком",
          "Запекать при двухстах градусах.")

    block = provider.prefetch("кварцевый телескоп", session_id="session-a")

    assert "Вспомнено из этого чата" in block
    assert "телескоп" in block
    assert "брокколи" not in block
    assert "Из прошлых чатов" not in block
    assert DATE_RE.search(block)
    assert len(block) <= 1200


def test_prefetch_includes_past_sessions_with_dates(provider, tmp_path):
    _turn(provider, "Обсудили встречу с инвестором Иваном в четверг",
          "Подготовить финансовую модель к среде.")
    _turn(provider, "Инвестор попросил прислать отчёт по выручке",
          "Отчёт отправим завтра утром.", session_id="session-b")

    block = provider.prefetch("инвестор", session_id="session-a")

    assert "Вспомнено из этого чата" in block
    assert "Из прошлых чатов" in block
    assert "отчёт по выручке" in block
    past_line = block.split("Из прошлых чатов", 1)[1]
    assert DATE_RE.search(past_line)


def test_prefetch_dedupes_similar_text_across_sessions(provider):
    text_user = "Настроили кварцевый телескоп на балконе вечером"
    text_assistant = "Юстировка завершена, изображение чёткое."
    _turn(provider, text_user, text_assistant, session_id="session-a")
    _turn(provider, text_user, text_assistant, session_id="session-b")

    block = provider.prefetch("кварцевый телескоп", session_id="session-a")

    assert "Вспомнено из этого чата" in block
    assert "Из прошлых чатов" not in block


def test_prefetch_empty_query_returns_latest_checkpoint(provider):
    assert provider.prefetch("", session_id="session-a") == ""

    provider.on_pre_compress([
        {"role": "user", "content": "Маркер контрольной точки: УНИКУМ-42"},
        {"role": "assistant", "content": "Принято.\nВторая строка не нужна."},
    ])

    block = provider.prefetch("", session_id="session-a")
    assert "УНИКУМ-42" in block
    assert len(block) <= 1200
    assert provider.recall_status() is not None
    assert provider.recall_status().count == 1
    assert provider.last_recall_counts()["checkpoint"] == 1


def test_prefetch_block_never_exceeds_1200_chars(provider):
    for index in range(3):
        _turn(provider, f"Сводка проекта {index}: " + "подробности " * 40,
              "Решение принято " + "детали " * 40)
        _turn(provider, f"Прошлый проект {index}: " + "контекст " * 40,
              "Итог зафиксирован " + "факты " * 40, session_id="session-b")

    block = provider.prefetch("проект", session_id="session-a")
    assert len(block) <= 1200

    synthetic = [
        {"text": f"Уникальный фрагмент номер {i} " + "данные " * 120,
         "created_at": time.time(), "hash": f"h{i}"}
        for i in range(6)
    ]
    rendered = retrieval.format_recall_block(synthetic[:3], synthetic[3:])
    assert len(rendered) <= 1200
    assert rendered.count("\n") <= 6


# --------------------------------------------------------------------------- checkpoints

def test_on_pre_compress_saves_checkpoint_and_returns_prompt_text(provider, tmp_path):
    messages = []
    for index in range(25):
        messages.append({"role": "user", "content": f"Сообщение номер {index}: детали работы"})
        messages.append({"role": "assistant", "content": f"Ответ номер {index}\nвторая строка"})

    result = provider.on_pre_compress(messages)

    assert result
    assert len(result) <= 1500
    assert "Пользователь:" in result and "Ассистент:" in result
    assert "Сообщение номер 24" in result
    assert "Сообщение номер 0" not in result
    assert "\nвторая строка" not in result.split("Ответ номер", 1)[-1]

    rows = _rows(tmp_path)
    checkpoints = [row for row in rows if row["kind"] == "checkpoint"]
    assert len(checkpoints) == 1
    assert checkpoints[0]["session_id"] == "session-a"
    assert "Сообщение номер 24" in checkpoints[0]["text"]


def test_on_pre_compress_without_messages_returns_empty(provider, tmp_path):
    assert provider.on_pre_compress([]) == ""
    assert provider.on_pre_compress([{"role": "system", "content": "нет пользователя"}]) == ""
    assert not (tmp_path / DB_FILENAME).exists()


def test_on_session_switch_rebinds_checkpoints(provider):
    provider.on_session_switch("session-b")
    provider.on_pre_compress([
        {"role": "user", "content": "Маркер после переключения сессии"},
    ])

    assert "Маркер после переключения" in provider.prefetch("", session_id="session-b")
    assert provider.prefetch("", session_id="session-a") == ""


# --------------------------------------------------------------------------- tools

def test_forget_requires_confirmation_before_deleting(provider, tmp_path):
    _turn(provider, "Первая запись для удаления", "Ответ на первую запись")
    _turn(provider, "Вторая запись для удаления", "Ответ на вторую запись")
    assert _count(tmp_path) == 2

    response = json.loads(provider.handle_tool_call(
        "chat_memory", {"action": "forget", "all_for_session": True}
    ))
    assert response["requires_confirmation"] is True
    assert _count(tmp_path) == 2

    response = json.loads(provider.handle_tool_call(
        "chat_memory", {"action": "forget", "all_for_session": True, "confirm": True}
    ))
    assert response["deleted"] == 2
    assert _count(tmp_path) == 0


def test_forget_by_id_deletes_only_that_entry(provider, tmp_path):
    _turn(provider, "Запись альфа для точечного удаления", "Ответ альфа")
    _turn(provider, "Запись бета для точечного удаления", "Ответ бета")
    rows = _rows(tmp_path)
    assert len(rows) == 2
    target = rows[0]["id"]

    response = json.loads(provider.handle_tool_call(
        "chat_memory", {"action": "forget", "id": target, "confirm": True}
    ))
    assert response["deleted"] == 1
    remaining = _rows(tmp_path)
    assert len(remaining) == 1
    assert remaining[0]["id"] != target


def test_pin_survives_the_400_entry_limit(provider, tmp_path):
    _turn(provider, "Закреплённая запись: не удалять при автоочистке",
          "Она должна пережить переполнение сессии.")
    pinned_id = _rows(tmp_path)[0]["id"]

    response = json.loads(provider.handle_tool_call(
        "chat_memory", {"action": "pin", "id": pinned_id}
    ))
    assert response["pinned"] is True

    for index in range(405):
        _turn(provider, f"Запись {index}: описание проекта и деталей",
              f"Ответ {index}: решение зафиксировано")

    rows = _rows(tmp_path)
    assert len(rows) == 400
    pinned = [row for row in rows if row["id"] == pinned_id]
    assert len(pinned) == 1
    assert pinned[0]["pinned"] == 1
    assert "Закреплённая запись" in pinned[0]["text"]


def test_tool_search_and_list_return_russian_json(provider):
    _turn(provider, "Поиск по слову телескоп в памяти чата",
          "Запись должна находиться инструментом.")

    search = json.loads(provider.handle_tool_call(
        "chat_memory", {"action": "search", "query": "телескоп", "limit": 5}
    ))
    assert search["count"] >= 1
    assert any("телескоп" in item["text"] for item in search["results"])
    assert "Найдено записей" in search["message"]

    listing = json.loads(provider.handle_tool_call(
        "chat_memory", {"action": "list", "limit": 5, "session_only": True}
    ))
    assert listing["count"] >= 1
    assert listing["entries"][0]["source"] == "current"


def test_forget_requires_a_target(provider):
    response = json.loads(provider.handle_tool_call(
        "chat_memory", {"action": "forget", "confirm": True}
    ))
    assert "error" in response
    assert "id" in response["error"]


# --------------------------------------------------------------------------- status / cache

def test_recall_status_reflects_only_the_last_prefetch(provider):
    _turn(provider, "Текущий чат: обсуждение телескопа и оптики",
          "Оптика настроена.")
    _turn(provider, "Прошлый чат: телескоп и оптика на даче",
          "Оптика проверена.", session_id="session-b")

    provider.prefetch("телескоп", session_id="session-a")
    status = provider.recall_status()
    assert status is not None
    assert status.count == 2
    assert "этот чат: 1" in status.provider_label
    assert "прошлые: 1" in status.provider_label
    assert provider.last_recall_counts() == {"session": 1, "other": 1, "checkpoint": 0}

    provider.prefetch("zzzzuniquenotfound", session_id="session-a")
    assert provider.recall_status() is None
    assert provider.last_recall_counts() == {}

    # A cache hit still republishes the last result.
    provider.prefetch("телескоп", session_id="session-a")
    assert provider.recall_status().count == 2


def test_prefetch_cache_expires_after_20_seconds(tmp_path):
    class Clock:
        def __init__(self) -> None:
            self.now = 1000.0

        def __call__(self) -> float:
            return self.now

    clock = Clock()
    first = PrismChatMemoryProvider()
    first.initialize("session-a", hermes_home=str(tmp_path))
    first._cache = retrieval.RecallCache(clock=clock)
    _turn(first, "Кварцевый телескоп стоит на балконе", "Наблюдения вечером.")

    cached_block = first.prefetch("кварцевый", session_id="session-a")
    assert "Кварцевый телескоп" in cached_block

    second = PrismChatMemoryProvider()
    second.initialize("session-b", hermes_home=str(tmp_path))
    _turn(second, "Кварцевый микроскоп купили в лабораторию",
          "Микроскоп собран и проверен.", session_id="session-b")
    second.shutdown()

    within_ttl = first.prefetch("кварцевый", session_id="session-a")
    assert "Из прошлых чатов" not in within_ttl

    clock.now += 20.5
    after_ttl = first.prefetch("кварцевый", session_id="session-a")
    assert "Из прошлых чатов" in after_ttl
    assert "микроскоп" in after_ttl
    first.shutdown()


# --------------------------------------------------------------------------- search fallbacks

def test_fts_operators_in_query_do_not_raise(provider):
    _turn(provider, "Телескоп на балконе, наблюдения за Сатурном",
          "Сатурн был виден отлично.")

    block = provider.prefetch('телескоп AND "балкон" OR NEAR(*', session_id="session-a")
    assert "телескоп" in block.lower()

    store = provider._get_store()
    assert store.search('"unbalanced ( NOT *') == []
    assert store.search("%_%") == []


def test_like_fallback_when_fts_is_unavailable(tmp_path):
    store = ChatMemoryStore(tmp_path / "like.db", enable_fts=False)
    try:
        store.add_entry("В стоге сена лежит острая иголка", session_id="s", kind="note")
        assert store.fts_enabled is False
        hits = store.search("иголка", session_id="s")
        assert len(hits) == 1
        assert "иголка" in hits[0]["text"]
        assert store.search("_", session_id="s") == []
    finally:
        store.close()


# --------------------------------------------------------------------------- resilience

def test_broken_database_does_not_break_prefetch_or_sync(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    provider = PrismChatMemoryProvider()
    provider.initialize("session-a", hermes_home=str(home))
    _turn(provider, "Достаточно длинная запись до повреждения базы",
          "Ответ ассистента до повреждения.")
    provider.shutdown()

    (home / DB_FILENAME).write_bytes(b"\x00not-a-sqlite-database" * 200)

    broken = PrismChatMemoryProvider()
    broken.initialize("session-a", hermes_home=str(home))
    assert broken.prefetch("запись", session_id="session-a") == ""
    _turn(broken, "Ещё одна достаточно длинная запись после повреждения",
          "Ответ ассистента после повреждения.")
    assert broken.on_pre_compress([
        {"role": "user", "content": "Текст после повреждения базы"},
    ]) == ""
    broken.shutdown()


def test_shutdown_closes_the_sqlite_connection(tmp_path):
    instance = PrismChatMemoryProvider()
    instance.initialize("session-a", hermes_home=str(tmp_path))
    _turn(instance, "Запись перед закрытием соединения", "Ответ перед закрытием.")
    conn = instance._store._conn
    assert conn is not None

    instance.shutdown()

    assert instance._store is None
    with pytest.raises(sqlite3.ProgrammingError):
        conn.execute("SELECT 1")


def test_missing_database_is_recreated_without_raising(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    first = PrismChatMemoryProvider()
    first.initialize("session-a", hermes_home=str(home))
    _turn(first, "Запись перед удалением файла базы", "Ответ перед удалением файла.")
    first.shutdown()

    (home / DB_FILENAME).unlink()

    second = PrismChatMemoryProvider()
    second.initialize("session-a", hermes_home=str(home))
    assert second.prefetch("запись", session_id="session-a") == ""
    _turn(second, "Запись после пересоздания базы", "Ответ после пересоздания базы.")
    assert _count(home) == 1
    second.shutdown()


def test_missing_or_unwritable_home_does_not_raise(tmp_path):
    blocker = tmp_path / "not-a-directory"
    blocker.write_text("x", encoding="utf-8")

    provider = PrismChatMemoryProvider()
    provider.initialize("session-a", hermes_home=str(blocker))
    assert provider.is_available() is False
    assert provider.prefetch("что угодно", session_id="session-a") == ""
    _turn(provider, "Достаточно длинный текст пользователя", "Достаточно длинный ответ")
    provider.shutdown()


# --------------------------------------------------------------------------- performance

def test_prefetch_is_fast_with_200_entries(provider, tmp_path):
    for index in range(200):
        _turn(provider, f"Запись {index}: проект Аврора, этап {index}, детали обсуждения",
              f"Ответ {index}: решение по этапу зафиксировано")

    assert _count(tmp_path) == 200
    provider.prefetch("прогрев", session_id="session-a")  # open connection, build schema

    timings = []
    for index in range(15):
        started = time.perf_counter()
        provider.prefetch(f"Аврора этап {index}", session_id="session-a")
        timings.append(time.perf_counter() - started)

    median = statistics.median(timings)
    print(f"\nprefetch timings: median={median * 1000:.2f}ms max={max(timings) * 1000:.2f}ms")
    assert median < 0.05, f"median prefetch {median * 1000:.1f}ms exceeds 50ms"
    assert max(timings) < 0.2, f"slowest prefetch {max(timings) * 1000:.1f}ms exceeds 200ms"


def test_secrets_never_reach_the_memory_database(provider):
    provider.sync_turn(
        "мой ключ api_key=sk-live-abcdef1234567890 и пароль password: hunter2",
        "вижу ключ sk-live-abcdef1234567890, сохранил",
        session_id="s1",
    )
    block = provider.prefetch("ключ", session_id="s1")
    assert "sk-live-abcdef1234567890" not in block
    assert "hunter2" not in block
    assert "[REDACTED]" in block

    rows = provider.handle_tool_call("chat_memory", {"action": "list", "limit": 5})
    assert "sk-live-abcdef1234567890" not in rows
    assert "hunter2" not in rows


def test_redact_secrets_leaves_ordinary_text_alone():
    import importlib.util
    from pathlib import Path

    module_path = Path(__file__).resolve().parents[2] / "plugins" / "memory" / "prism-chat-memory" / "store.py"
    spec = importlib.util.spec_from_file_location("prism_chat_memory_store", module_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    plain = "Ключевое решение: база лежит в каталоге Prism, токен не сохраняем."
    assert module.redact_secrets(plain) == plain
    assert "ak_" not in module.redact_secrets("token: ak_live_123456789012")
