"""Prism usage snapshots expose local session counters without account-credit lookups."""

from collections.abc import Callable
from typing import Any, cast
from uuid import uuid4


def test_prism_usage_snapshot_returns_only_local_session_counters(monkeypatch):
    from prism_cli.main import register_prism_gateway_handlers
    from tui_gateway import server

    register_prism_gateway_handlers(server)
    runtime_id = f"prism-usage-{uuid4().hex}"
    stored_id = f"stored-{uuid4().hex}"
    session = {"session_key": stored_id, "agent": object()}
    monkeypatch.setitem(server._sessions, runtime_id, session)
    monkeypatch.setattr(
        server,
        "_session_usage_snapshot",
        lambda current: {
            "model": "gpt-6-luna",
            "input": 120,
            "output": 30,
            "cache_read": 40,
            "cache_write": 8,
            "reasoning": 9,
            "prompt": 129,
            "completion": 30,
            "total": 159,
            "calls": 2,
            "credits_lines": ["do not expose account credits"],
            "dev_credits_spent_micros": 12345,
            "api_key": "must never escape",
        },
    )
    handler = cast(
        Callable[[int, dict[str, Any]], dict[str, Any]],
        server._methods.get("prism.usage.snapshot"),
    )

    assert callable(handler), "Prism must register its local-only usage RPC"
    response = handler(7, {"runtime_session_id": runtime_id, "session_id": stored_id})

    assert "error" not in response
    assert response["result"] == {
        "source": "local_runtime",
        "scope": "session",
        "available": True,
        "model": "gpt-6-luna",
        "input_tokens": 120,
        "output_tokens": 30,
        "cache_read_tokens": 40,
        "cache_write_tokens": 8,
        "reasoning_tokens": 9,
        "prompt_tokens": 129,
        "completion_tokens": 30,
        "total_tokens": 159,
        "api_calls": 2,
        # Always present in the current contract, even for an unpriced session.
        "estimated_cost_usd": 0.0,
        "cost_status": "",
        "cost_source": "",
    }


def test_prism_usage_snapshot_rejects_a_mismatched_stored_session(monkeypatch):
    from prism_cli.main import register_prism_gateway_handlers
    from tui_gateway import server

    register_prism_gateway_handlers(server)
    runtime_id = f"prism-usage-{uuid4().hex}"
    session = {"session_key": "stored-correct", "agent": object()}
    monkeypatch.setitem(server._sessions, runtime_id, session)
    calls = []
    monkeypatch.setattr(
        server, "_session_usage_snapshot", lambda current: calls.append(current) or {}
    )
    handler = cast(
        Callable[[int, dict[str, Any]], dict[str, Any]],
        server._methods.get("prism.usage.snapshot"),
    )

    assert callable(handler), "Prism must register its local-only usage RPC"
    response = handler(
        8, {"runtime_session_id": runtime_id, "session_id": "stored-other"}
    )

    assert response["error"]["code"] == 4002
    assert calls == []


def test_stored_session_usage_reads_cache_counters_from_the_usage_rows(monkeypatch):
    import contextlib

    from tui_gateway import server

    class _Store:
        def _read_one(self, sql, _params=()):
            if "SELECT model, cost_status" in sql:
                return {
                    "model": "model-a",
                    "cost_status": "estimated",
                    "cost_source": "provider_rate",
                }
            return {
                "calls": 3,
                "input_tokens": 100,
                "output_tokens": 20,
                "cache_read_tokens": 40,
                "cache_write_tokens": 8,
                "reasoning_tokens": 5,
                "estimated_cost_usd": 0.12,
            }

    @contextlib.contextmanager
    def _db(_session):
        yield _Store()

    monkeypatch.setattr(server, "_session_db", _db)

    usage = server._stored_session_usage({"session_key": "stored-1"})

    assert usage["cache_read"] == 40
    assert usage["cache_write"] == 8
    assert usage["input"] == 100
    assert usage["output"] == 20
    # prompt = input + cache read + cache write, as the live counter path.
    assert usage["prompt"] == 148
    assert usage["total"] == 168
