import json

from tools.memory_tool_store import MemoryStore
from tools import memory_tool
from tools.prism_memory_write_tool import prism_memory_write_tool


def test_memory_write_changes_profile_only_after_one_time_approval(monkeypatch, tmp_path):
    monkeypatch.setattr(memory_tool, "get_memory_dir", lambda: tmp_path / "memories")
    store = MemoryStore()
    store.load_from_disk()
    approvals = []
    monkeypatch.setattr(
        "tools.prism_memory_write_tool.request_prism_action_approval",
        lambda name, args, **kwargs: approvals.append((name, args, kwargs)) or None,
    )

    result = json.loads(prism_memory_write_tool(
        action="add", target="memory", content="Prism test note", store=store,
        session_id="runtime-session",
    ))

    assert result["success"] is True
    assert len(approvals) == 1
    assert approvals[0][0] == "prism_memory_write"
    assert "Prism test note" in approvals[0][1]["content"]
    refreshed = MemoryStore()
    refreshed.load_from_disk()
    assert refreshed.memory_entries == ["Prism test note"]


def test_denied_memory_write_does_not_change_disk(monkeypatch, tmp_path):
    monkeypatch.setattr(memory_tool, "get_memory_dir", lambda: tmp_path / "memories")
    store = MemoryStore()
    store.load_from_disk()
    monkeypatch.setattr(
        "tools.prism_memory_write_tool.request_prism_action_approval",
        lambda *_args, **_kwargs: "BLOCKED: denied",
    )

    result = json.loads(prism_memory_write_tool(
        action="add", target="memory", content="must not persist", store=store,
        session_id="runtime-session",
    ))

    assert result["success"] is False
    assert store.memory_entries == []
    assert not (tmp_path / "memories" / "MEMORY.md").exists()


def test_memory_write_aborts_if_memory_changes_while_approval_is_pending(monkeypatch, tmp_path):
    monkeypatch.setattr(memory_tool, "get_memory_dir", lambda: tmp_path / "memories")
    store = MemoryStore()
    store.load_from_disk()

    def concurrent_update(*_args, **_kwargs):
        concurrent = MemoryStore()
        concurrent.load_from_disk()
        concurrent.add("memory", "added elsewhere")
        return None

    monkeypatch.setattr(
        "tools.prism_memory_write_tool.request_prism_action_approval", concurrent_update
    )

    result = json.loads(prism_memory_write_tool(
        action="add", target="memory", content="stale approval", store=store,
        session_id="runtime-session",
    ))

    assert result["success"] is False
    assert "changed while approval was pending" in result["error"]
    refreshed = MemoryStore()
    refreshed.load_from_disk()
    assert refreshed.memory_entries == ["added elsewhere"]


def _approve_all(monkeypatch):
    approvals = []
    monkeypatch.setattr(
        "tools.prism_memory_write_tool.request_prism_action_approval",
        lambda name, args, **kwargs: approvals.append((name, args, kwargs)) or None,
    )
    return approvals


def test_batch_remove_of_last_entry_behaves_like_single_remove(monkeypatch, tmp_path):
    monkeypatch.setattr(memory_tool, "get_memory_dir", lambda: tmp_path / "memories")
    store = MemoryStore()
    store.load_from_disk()
    store.add("memory", "only entry")
    approvals = _approve_all(monkeypatch)

    result = json.loads(prism_memory_write_tool(
        operations=[{"action": "remove", "old_text": "only entry"}],
        target="memory", store=store, session_id="runtime-session",
    ))

    assert result["success"] is True, result
    assert len(approvals) == 1
    refreshed = MemoryStore()
    refreshed.load_from_disk()
    assert refreshed.memory_entries == []


def test_batch_remove_is_limited_to_five_entries(monkeypatch, tmp_path):
    monkeypatch.setattr(memory_tool, "get_memory_dir", lambda: tmp_path / "memories")
    store = MemoryStore()
    store.load_from_disk()
    for index in range(6):
        store.add("memory", f"entry {index}")
    approvals = _approve_all(monkeypatch)

    result = json.loads(prism_memory_write_tool(
        operations=[{"action": "remove", "old_text": f"entry {index}"} for index in range(6)],
        target="memory", store=store, session_id="runtime-session",
    ))

    assert result["success"] is False
    assert "at most 5" in result["error"]
    assert approvals == []
    refreshed = MemoryStore()
    refreshed.load_from_disk()
    assert len(refreshed.memory_entries) == 6


def test_multi_op_batch_cannot_empty_a_non_empty_store(monkeypatch, tmp_path):
    monkeypatch.setattr(memory_tool, "get_memory_dir", lambda: tmp_path / "memories")
    store = MemoryStore()
    store.load_from_disk()
    store.add("memory", "first")
    store.add("memory", "second")

    result = json.loads(prism_memory_write_tool(
        operations=[
            {"action": "remove", "old_text": "first"},
            {"action": "remove", "old_text": "second"},
        ],
        target="memory", store=store, session_id="runtime-session",
    ))

    assert result["success"] is False
    assert "Refusing to empty memory" in result["error"]
    refreshed = MemoryStore()
    refreshed.load_from_disk()
    assert refreshed.memory_entries == ["first", "second"]


def test_batch_remove_requires_exact_old_text(monkeypatch, tmp_path):
    monkeypatch.setattr(memory_tool, "get_memory_dir", lambda: tmp_path / "memories")
    store = MemoryStore()
    store.load_from_disk()
    store.add("memory", "keep me")

    result = json.loads(prism_memory_write_tool(
        operations=[{"action": "remove"}],
        target="memory", store=store, session_id="runtime-session",
    ))

    assert result["success"] is False
    assert "old_text" in result["error"]
