"""session_search must run inside a tool_call batch instead of hitting the agent-loop stub."""

from __future__ import annotations

import json

from tools.tool_search import dispatch_local_batch, resolve_underlying_call

_IDS = dict(task_id="task", session_id="session", tool_call_id="call", turn_id="", api_request_id="")


def _batch(calls):
    return json.loads(
        dispatch_local_batch(
            calls,
            _IDS,
            user_task=None,
            enabled_tools=None,
            middleware_trace=[],
            enabled_toolsets=None,
            disabled_toolsets=None,
        )
    )


def test_session_search_in_a_batch_is_not_refused_by_the_agent_loop_stub(monkeypatch):
    import model_tools
    import tools.session_search_tool as session_search_tool

    seen = {}

    def fake_session_search(**_kwargs):
        seen["called"] = True
        return json.dumps({"success": True, "mode": "discover", "results": []})

    def fake_other(name, arguments, **_kwargs):
        return json.dumps({"ok": True, "tool": name, "arguments": arguments})

    monkeypatch.setattr(session_search_tool, "session_search", fake_session_search)
    monkeypatch.setattr(model_tools, "handle_function_call", fake_other)

    payload = _batch([
        {"name": "session_search", "arguments": {"query": "release notes"}},
        {"name": "web_search", "arguments": {"query": "prism"}},
    ])

    assert seen.get("called") is True
    assert payload["total_count"] == 2
    assert payload["error_count"] == 0
    session_entry = payload["results"][0]
    assert session_entry["name"] == "session_search"
    assert session_entry["response"]["success"] is True
    assert "agent loop" not in json.dumps(payload).lower()
    assert payload["results"][1]["response"]["tool"] == "web_search"


def test_single_session_search_keeps_the_agent_loop_unwrap_path():
    """A single bridge call still unwraps to the real tool so the agent loop runs it inline."""
    name, args, error = resolve_underlying_call({
        "calls": [{"name": "session_search", "arguments": {"query": "hello"}}],
    })

    assert error is None
    assert name == "session_search"
    assert args == {"query": "hello"}
