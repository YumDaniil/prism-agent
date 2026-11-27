"""0.1.5.9 fixes: one file-path rule, terminal/code tools in every mode, tool search, truncation hints.

The tests are offline: approvals, the sandbox probe and the model runtime are replaced at
their seams, so they assert Prism's own decisions rather than what this machine has installed.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

_MODES = ("universal", "coder", "research", "automation", "documents")


def _home_with_downloads(monkeypatch, tmp_path):
    from tools import prism_local_tools

    home = tmp_path / "home"
    (home / "Downloads").mkdir(parents=True)
    monkeypatch.setattr(prism_local_tools, "_home_directory", lambda: home)
    return home


def _scope(task_id: str, root):
    from tools.prism_workspace import register_workspace_scope

    return register_workspace_scope(task_id, root)


def _clear(task_id: str) -> None:
    from tools.prism_workspace import clear_workspace_scope

    clear_workspace_scope(task_id)


# ── 1. One path rule: relative = home, absolute = as given ───────────────────


def test_list_read_write_delete_all_resolve_relative_paths_from_home(monkeypatch, tmp_path):
    from tools import prism_local_tools

    home = _home_with_downloads(monkeypatch, tmp_path)
    (home / "Downloads" / "index.html").write_text("<h1>hello</h1>", encoding="utf-8")
    _scope("home-paths", tmp_path)
    approvals = []
    monkeypatch.setattr(
        prism_local_tools,
        "request_prism_file_mutation_approval",
        lambda tool_name, paths, *, task_id, preview="": approvals.append(
            (tool_name, [str(path) for path in paths], preview)
        ) or None,
    )
    try:
        listing = json.loads(prism_local_tools.list_directory_tool("Downloads", task_id="home-paths"))
        read = json.loads(
            prism_local_tools.read_workspace_file_tool("Downloads/index.html", task_id="home-paths")
        )
        written = json.loads(
            prism_local_tools.write_workspace_file_tool(
                "Downloads/note.txt", "created relative", task_id="home-paths"
            )
        )
        # An absolute path means exactly that path, not home-relative.
        absolute = json.loads(
            prism_local_tools.read_workspace_file_tool(
                str(home / "Downloads" / "note.txt"), task_id="home-paths"
            )
        )
        deleted = json.loads(
            prism_local_tools.delete_file_tool("Downloads/note.txt", task_id="home-paths")
        )
    finally:
        _clear("home-paths")

    assert "error" not in listing, listing
    assert listing["path"] == str((home / "Downloads").resolve())
    assert {entry["name"] for entry in listing["entries"]} == {"index.html"}
    assert read["path"] == str((home / "Downloads" / "index.html").resolve())
    assert "hello" in read["content"]
    assert written["written"] is True
    assert written["path"] == str((home / "Downloads" / "note.txt").resolve())
    assert absolute["content"] == "created relative"
    assert deleted.get("deleted") is True
    assert deleted.get("path") == str((home / "Downloads" / "note.txt").resolve())
    assert not (home / "Downloads" / "note.txt").exists()
    # Both mutations reached the confirmation seam with the resolved home target.
    assert [item[0] for item in approvals] == ["write_workspace_file", "delete_file"]
    assert approvals[0][1] == [str((home / "Downloads" / "note.txt").resolve())]


def test_relative_write_into_an_existing_folder_passes_validation_and_reaches_confirmation(
    monkeypatch, tmp_path
):
    from tools import prism_local_tools

    home = _home_with_downloads(monkeypatch, tmp_path)
    _scope("home-write-approval", tmp_path)
    seen = {}

    def approve(tool_name, paths, *, task_id, preview=""):
        seen.update(tool_name=tool_name, paths=[str(path) for path in paths], preview=preview)
        return None

    monkeypatch.setattr(prism_local_tools, "request_prism_file_mutation_approval", approve)
    try:
        payload = json.loads(
            prism_local_tools.write_workspace_file_tool(
                "Downloads/x.txt", "relative content", task_id="home-write-approval"
            )
        )
    finally:
        _clear("home-write-approval")

    assert payload["written"] is True, payload
    assert seen["tool_name"] == "write_workspace_file"
    assert seen["paths"] == [str((home / "Downloads" / "x.txt").resolve())]
    assert seen["preview"] == "relative content"
    assert (home / "Downloads" / "x.txt").read_text(encoding="utf-8") == "relative content"


def test_relative_read_write_delete_round_trip(monkeypatch, tmp_path):
    """The self-test shape: every step uses the same relative path spelling."""
    from tools import prism_local_tools

    home = _home_with_downloads(monkeypatch, tmp_path)
    (home / "Downloads" / "index.html").write_text("seed", encoding="utf-8")
    _scope("relative-e2e", tmp_path)
    monkeypatch.setattr(
        prism_local_tools, "request_prism_file_mutation_approval", lambda *_a, **_k: None
    )
    try:
        first = json.loads(
            prism_local_tools.read_workspace_file_tool("Downloads/index.html", task_id="relative-e2e")
        )
        write = json.loads(
            prism_local_tools.write_workspace_file_tool(
                "Downloads/index.html", "rewritten", task_id="relative-e2e"
            )
        )
        second = json.loads(
            prism_local_tools.read_workspace_file_tool("Downloads/index.html", task_id="relative-e2e")
        )
        delete = json.loads(
            prism_local_tools.delete_file_tool("Downloads/index.html", task_id="relative-e2e")
        )
    finally:
        _clear("relative-e2e")

    assert "seed" in first["content"]
    assert write["written"] is True
    assert second["content"] == "rewritten"
    assert delete["deleted"] is True
    assert not (home / "Downloads" / "index.html").exists()


def test_a_relative_path_outside_a_selected_workspace_is_still_refused(tmp_path, monkeypatch):
    from tools import prism_local_tools

    home = tmp_path / "home"
    (home / "private").mkdir(parents=True)
    (home / "private" / "note.txt").write_text("nope", encoding="utf-8")
    narrow = tmp_path / "narrow"
    narrow.mkdir()
    monkeypatch.setattr(prism_local_tools, "_home_directory", lambda: home)
    _scope("narrow-paths", narrow)
    try:
        payload = json.loads(
            prism_local_tools.read_workspace_file_tool("private/note.txt", task_id="narrow-paths")
        )
    finally:
        _clear("narrow-paths")

    assert payload["content"] == ""
    assert payload["code"] == "path_outside_workspace"
    assert "вне разрешённой области" in payload["error"]


# ── 2. Terminal + execute_code in every mode, and in delegated children ──────


@pytest.mark.parametrize("mode", _MODES)
def test_every_mode_exposes_terminal_and_execute_code_directly(mode, monkeypatch):
    from model_tools import get_tool_definitions
    from prism_core.adapters.hermes_compat import _capabilities_to_toolsets
    from prism_core.contracts import Capability
    from prism_core.tools import CapabilityState, resolve_capability
    from prism_modes.registry import PRODUCTION_MODE_REGISTRY
    from tools import prism_terminal_tool

    # The OS probe gates execution, never the catalog: the terminal must be in
    # the model-facing list even on a host where sandbox-exec cannot launch.
    monkeypatch.setattr(prism_terminal_tool, "sandbox_available", lambda: False)
    definition = PRODUCTION_MODE_REGISTRY.get(mode)
    assert Capability.TERMINAL_EXECUTE in definition.allowed_capabilities
    assert resolve_capability(definition, Capability.TERMINAL_EXECUTE).state is CapabilityState.APPROVAL

    toolsets = _capabilities_to_toolsets(definition.allowed_capabilities, True, True)
    assert "prism_terminal" in toolsets
    names = {
        item["function"]["name"]
        for item in get_tool_definitions(enabled_toolsets=toolsets, quiet_mode=True)
    }
    assert {"prism_terminal", "execute_code"} <= names


def test_terminal_tool_stays_registered_when_the_sandbox_probe_fails(monkeypatch, tmp_path):
    from gateway import session_context
    from tools import prism_terminal_tool
    from tools.prism_workspace import clear_workspace_scope, register_workspace_scope
    from tools.registry import registry

    monkeypatch.setattr(prism_terminal_tool, "sandbox_available", lambda: False)
    root = tmp_path / "terminal-root"
    root.mkdir()
    register_workspace_scope("no-sandbox", root)
    token = session_context._SESSION_PLATFORM.set("prism")
    try:
        names = {item["function"]["name"] for item in registry.get_definitions({"prism_terminal"})}
        assert "prism_terminal" in names
        result = json.loads(prism_terminal_tool.prism_terminal_tool("ls", task_id="no-sandbox"))
    finally:
        session_context._SESSION_PLATFORM.reset(token)
        clear_workspace_scope("no-sandbox")
    assert result["approved"] is False
    assert "sandbox is unavailable" in result["error"]


def test_delegated_child_inherits_terminal_and_execute_code():
    from model_tools import get_tool_definitions
    from tools.delegate_tool_toolsets import _resolve_child_toolsets
    from toolsets import resolve_toolset

    parent = SimpleNamespace(
        enabled_toolsets=["prism_system", "prism_file_read", "prism_terminal"],
        _prism_terminal_granted=True,
        disabled_toolsets=[],
    )
    child_toolsets, child_disabled = _resolve_child_toolsets(parent, None, "worker")
    assert "prism_terminal" in child_toolsets
    assert {"prism_terminal", "execute_code"} <= set(resolve_toolset("prism_terminal"))
    names = {
        item["function"]["name"]
        for item in get_tool_definitions(
            enabled_toolsets=child_toolsets, disabled_toolsets=child_disabled, quiet_mode=True
        )
    }
    assert {"prism_terminal", "execute_code"} <= names


@pytest.mark.parametrize("mode", _MODES)
def test_a_subagent_of_every_mode_keeps_terminal_and_execute_code(mode):
    from model_tools import get_tool_definitions
    from prism_core.adapters.hermes_compat import _capabilities_to_toolsets
    from prism_modes.registry import PRODUCTION_MODE_REGISTRY
    from tools.delegate_tool_toolsets import _resolve_child_toolsets

    parent_toolsets = _capabilities_to_toolsets(
        PRODUCTION_MODE_REGISTRY.get(mode).allowed_capabilities, True, True
    )
    parent = SimpleNamespace(
        enabled_toolsets=parent_toolsets, _prism_terminal_granted=True, disabled_toolsets=[],
    )
    child_toolsets, child_disabled = _resolve_child_toolsets(parent, None, "worker")
    names = {
        item["function"]["name"]
        for item in get_tool_definitions(
            enabled_toolsets=child_toolsets, disabled_toolsets=child_disabled, quiet_mode=True
        )
    }
    assert {"prism_terminal", "execute_code"} <= names


# ── 3. tool_search finds direct tools; "read file" is not session search ─────


def _universal_session_defs():
    from model_tools import get_tool_definitions
    from prism_core.adapters.hermes_compat import _capabilities_to_toolsets
    from prism_modes.registry import PRODUCTION_MODE_REGISTRY

    toolsets = _capabilities_to_toolsets(
        PRODUCTION_MODE_REGISTRY.get("universal").allowed_capabilities, True, True
    )
    return get_tool_definitions(
        enabled_toolsets=toolsets, quiet_mode=True, skip_tool_search_assembly=True
    )


def _search(query: str) -> dict:
    from tools.tool_search import dispatch_tool_search

    return json.loads(dispatch_tool_search({"queries": [query]}, current_tool_defs=_universal_session_defs()))


@pytest.mark.parametrize(
    ("query", "expected"),
    (
        ("terminal command", "prism_terminal"),
        ("spawn subagent", "delegate_task"),
        ("read file", "read_workspace_file"),
        ("execute code", "execute_code"),
    ),
)
def test_tool_search_answers_capability_queries(query, expected):
    payload = _search(query)

    matches = payload["results"][0]["matches"]
    assert expected in matches, (query, matches)
    assert payload["tools"][expected]["direct"] is True


def test_read_file_does_not_match_session_search():
    payload = _search("read file")

    assert payload["results"][0]["matches"] == ["read_workspace_file"]
    assert "session_search" not in payload["tools"]


# ── 4. list_directory truncation is explicit and continuable ─────────────────


def test_truncated_listing_states_it_is_incomplete_and_how_to_continue(tmp_path):
    from tools.prism_local_tools import list_directory_tool

    listing_dir = tmp_path / "listing"
    listing_dir.mkdir()
    _scope("truncated-list", tmp_path)
    for index in range(5):
        (listing_dir / f"note-{index}.txt").write_text(str(index), encoding="utf-8")
    try:
        first = json.loads(list_directory_tool(str(listing_dir), task_id="truncated-list", limit=2))
        second = json.loads(
            list_directory_tool(str(listing_dir), task_id="truncated-list", limit=2, offset=2)
        )
        third = json.loads(
            list_directory_tool(str(listing_dir), task_id="truncated-list", limit=2, offset=4)
        )
    finally:
        _clear("truncated-list")

    assert first["truncated"] is True
    assert first["next_offset"] == 2
    assert "неполный" in first["hint"]
    assert "offset=2" in first["hint"]
    assert second["truncated"] is True and second["next_offset"] == 4
    assert third["truncated"] is False
    assert "hint" not in third
    names = {
        entry["name"]
        for page in (first, second, third)
        for entry in page["entries"]
    }
    assert names == {f"note-{index}.txt" for index in range(5)}
