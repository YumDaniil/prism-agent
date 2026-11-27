import json

from tools.memory_tool_store import MemoryStore
from tools.prism_memory_read_tool import prism_memory_read_tool


def test_memory_read_returns_only_matching_entries_from_selected_target():
    store = MemoryStore()
    store.memory_entries = ["Python notes", "Gardening notes", "Python testing"]
    store.user_entries = ["User likes Python"]

    result = json.loads(prism_memory_read_tool(target="memory", query="python", limit=1, store=store))

    assert result == {
        "success": True,
        "target": "memory",
        "query": "python",
        "entries": ["Python notes"],
        "count": 1,
    }


def test_memory_read_refuses_disabled_or_unknown_targets():
    store = MemoryStore(memory_enabled=False)

    disabled = json.loads(prism_memory_read_tool(target="memory", store=store))
    invalid = json.loads(prism_memory_read_tool(target="secrets", store=store))

    assert disabled["success"] is False
    assert "disabled" in disabled["error"]
    assert invalid["success"] is False
    assert "Invalid memory target" in invalid["error"]


def test_memory_read_is_registered_in_its_read_only_toolset():
    from tools.registry import registry

    assert registry.get_toolset_for_tool("prism_memory_read") == "prism_memory_read"
    assert registry.get_tool_names_for_toolset("prism_memory_read") == ["prism_memory_read"]
