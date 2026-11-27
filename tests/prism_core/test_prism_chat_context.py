"""Regression coverage for Prism chat continuity across per-turn agents.

Prism builds a fresh ``AIAgent`` for every ``prism.execute`` turn.  Before the
fix the provider received only the newest user message, so from the second
message on the model had no idea what the visible chat contained.  These tests
drive the real adapter against a local OpenAI-compatible stub and inspect the
exact ``messages`` array on the wire.
"""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest

import prism_core.adapters.hermes_compat as hermes_compat
from prism_core.adapters.hermes_compat import (
    HermesExecutionRequest,
    HermesRuntimeExecutionBackend,
    _load_persisted_conversation,
    _without_replayed_prompt,
)


class _StubProvider(BaseHTTPRequestHandler):
    """OpenAI-compatible localhost stub: records requests, answers with SSE."""

    requests: list[dict] = []

    def log_message(self, *_args):  # keep pytest output clean
        pass

    def _write_json(self, payload: dict) -> None:
        body = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.rstrip("/").endswith("/models"):
            self._write_json({"object": "list", "data": [
                {"id": "fixture-model", "object": "model", "context_length": 1_000_000},
            ]})
            return
        self._write_json({"error": "not found"})

    def do_POST(self):
        payload = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode())
        self.requests.append(payload)
        reply = f"reply-{len(self.requests)}"
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()

        def chunk(delta: dict, finish: str | None = None) -> None:
            data = {
                "id": f"chatcmpl-{len(self.requests)}", "object": "chat.completion.chunk",
                "created": 0, "model": "fixture-model",
                "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
            }
            self.wfile.write(f"data: {json.dumps(data)}\n\n".encode())

        chunk({"role": "assistant", "content": reply})
        chunk({}, "stop")
        usage = {"choices": [], "usage": {
            "prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12,
        }}
        self.wfile.write(f"data: {json.dumps(usage)}\n\n".encode())
        self.wfile.write(b"data: [DONE]\n\n")
        self.wfile.flush()


@pytest.fixture()
def stub_provider(monkeypatch):
    import hermes_cli.config as config_module
    import hermes_cli.oneshot as oneshot_module
    import hermes_cli.runtime_provider as provider_module
    import agent.title_generator as title_generator

    _StubProvider.requests = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), _StubProvider)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{server.server_address[1]}/v1"

    monkeypatch.setattr(config_module, "load_config", lambda: {})
    monkeypatch.setattr(title_generator, "_auto_title_enabled", lambda: False)
    monkeypatch.setattr(
        oneshot_module, "_resolve_model_and_provider",
        lambda *_args, **_kwargs: SimpleNamespace(provider="custom", model="fixture-model"),
    )
    monkeypatch.setattr(
        provider_module, "resolve_runtime_provider",
        lambda **_kwargs: {
            "provider": "custom", "requested_provider": "custom",
            "api_mode": "chat_completions", "api_key": "sk-offline",
            "base_url": base_url,
        },
    )
    monkeypatch.setattr(hermes_compat, "_resolve_prism_model_route", lambda *_a, **_k: None)
    try:
        yield base_url
    finally:
        server.shutdown()
        thread.join(timeout=5)


def _make_db(tmp_path: Path):
    from hermes_state import SessionDB
    return SessionDB(db_path=tmp_path / "state.db")


def _messages(payload: dict) -> list[tuple[str, object]]:
    return [(str(m.get("role")), m.get("content")) for m in (payload.get("messages") or [])]


def test_second_turn_sends_the_entire_visible_chat(stub_provider, tmp_path):
    db = _make_db(tmp_path)
    session_id = "prism-continuity"
    db.create_session(session_id, source="prism")
    backend = HermesRuntimeExecutionBackend()

    def turn(text: str):
        before = len(_StubProvider.requests)
        response = backend.execute(HermesExecutionRequest(
            user_input=text,
            session_id=session_id,
            workspace_context={"_session_db": db},
            mode_id="universal",
            mode_version="1.0.0",
            system_prompt_fragment="",
        ))
        assert len(_StubProvider.requests) == before + 1, "stub did not receive exactly one request"
        return response, _StubProvider.requests[before]

    first, first_wire = turn("Меня зовут Даня.")
    first_messages = _messages(first_wire)
    assert [role for role, _ in first_messages] == ["system", "user"]
    assert first_messages[1][1] == "Меня зовут Даня."

    second, second_wire = turn("Как меня зовут?")
    second_messages = _messages(second_wire)
    assert [role for role, _ in second_messages] == ["system", "user", "assistant", "user"]
    assert second_messages[1][1] == "Меня зовут Даня."
    assert second_messages[2][1] == first.answer
    assert second_messages[3][1] == "Как меня зовут?"

    third, third_wire = turn("Что я сказал первым сообщением?")
    third_messages = _messages(third_wire)
    assert [role for role, _ in third_messages] == [
        "system", "user", "assistant", "user", "assistant", "user",
    ]
    assert third_messages[1][1] == "Меня зовут Даня."
    assert third_messages[2][1] == first.answer
    assert third_messages[3][1] == "Как меня зовут?"
    assert third_messages[4][1] == second.answer
    assert third_messages[5][1] == "Что я сказал первым сообщением?"

    # Short chat is far below the 1M-window trigger: no handoff summary may appear.
    assert not any("[CONTEXT COMPACTION" in str(content) for _, content in third_messages)

    # Identity is stable across turns: three exchanges live in one durable session,
    # not three throwaway sessions created per message.
    durable = db.get_messages_as_conversation(session_id)
    assert [row["role"] for row in durable] == [
        "user", "assistant", "user", "assistant", "user", "assistant",
    ]
    assert len(db.get_messages(session_id)) == 6

    db.close()


def test_long_chat_is_not_truncated_to_the_protected_tail(stub_provider, tmp_path):
    """30 short rows are above the 24-row preflight gate, but far below the token
    threshold: the whole transcript must still reach the provider."""
    db = _make_db(tmp_path)
    session_id = "prism-long-short-chat"
    db.create_session(session_id, source="prism")
    seeded = []
    for index in range(15):
        seeded.append({"role": "user", "content": f"question {index}"})
        seeded.append({"role": "assistant", "content": f"answer {index}"})
    db.append_messages_batch(session_id, seeded)

    backend = HermesRuntimeExecutionBackend()
    backend.execute(HermesExecutionRequest(
        user_input="latest question",
        session_id=session_id,
        workspace_context={"_session_db": db},
        mode_id="universal",
        mode_version="1.0.0",
        system_prompt_fragment="",
    ))

    wire = _StubProvider.requests[-1]
    messages = _messages(wire)
    assert len(messages) == 1 + len(seeded) + 1
    assert messages[1][1] == "question 0"
    assert messages[-2][1] == "answer 14"
    assert messages[-1][1] == "latest question"
    assert not any("[CONTEXT COMPACTION" in str(content) for _, content in messages)
    db.close()


def test_fresh_chat_does_not_inherit_another_sessions_summary(stub_provider, tmp_path):
    db = _make_db(tmp_path)
    other = "prism-other-session"
    db.create_session(other, source="prism")
    db.append_messages_batch(other, [
        {"role": "user", "content": "old chat question"},
        {"role": "assistant", "content": "[CONTEXT COMPACTION — REFERENCE ONLY] old summary"},
    ])
    fresh = "prism-fresh-session"
    db.create_session(fresh, source="prism")

    backend = HermesRuntimeExecutionBackend()
    backend.execute(HermesExecutionRequest(
        user_input="first message in a new chat",
        session_id=fresh,
        workspace_context={"_session_db": db},
        mode_id="universal",
        mode_version="1.0.0",
        system_prompt_fragment="",
    ))

    wire = _StubProvider.requests[-1]
    messages = _messages(wire)
    assert [role for role, _ in messages] == ["system", "user"]
    assert messages[-1][1] == "first message in a new chat"
    assert all("old summary" not in str(content) and "old chat question" not in str(content)
               for _, content in messages)
    db.close()


def test_compaction_only_considers_messages_above_the_protected_tail():
    from agent.context_compressor import ContextCompressor
    from agent.turn_context import _should_run_preflight_estimate

    compressor = ContextCompressor(
        model="fixture-model", config_context_length=1_000_000,
        provider="custom", base_url="http://127.0.0.1:9/v1",
    )
    assert compressor.context_length == 1_000_000
    assert compressor.threshold_tokens == 500_000
    assert compressor.should_compress(10_000) is False
    assert compressor.should_compress(500_036) is True
    # A handful of chat rows can never reach the row-count gate; the char estimate
    # for two short messages is nowhere near the threshold either.
    short_chat = [
        {"role": "user", "content": "hello"},
        {"role": "assistant", "content": "hi"},
        {"role": "user", "content": "how are you?"},
    ]
    assert _should_run_preflight_estimate(
        short_chat, compressor.protect_first_n, compressor.protect_last_n, compressor.threshold_tokens,
    ) is False


def test_unknown_model_window_is_a_conservative_fallback_not_a_tiny_one():
    from agent.model_metadata import DEFAULT_FALLBACK_CONTEXT, get_model_context_length

    # An unknown model with no endpoint metadata must not collapse to a tiny window
    # that makes the first real chat turn look over-budget.
    resolved = get_model_context_length(
        "totally-unknown-model-xyz", base_url="", provider="custom", api_key="",
    )
    assert resolved == DEFAULT_FALLBACK_CONTEXT == 256_000


def test_replayed_prompt_row_is_not_sent_twice():
    history = [
        {"role": "user", "content": "earlier"},
        {"role": "assistant", "content": "answer"},
        {"role": "user", "content": "same prompt"},
    ]
    assert _without_replayed_prompt(history, "same prompt") == history[:2]
    assert _without_replayed_prompt(history, "different prompt") == history
    assert _without_replayed_prompt(history, "") == history


def test_persisted_history_loader_is_scoped_to_one_session(tmp_path):
    db = _make_db(tmp_path)
    db.create_session("wanted", source="prism")
    db.append_messages_batch("wanted", [
        {"role": "user", "content": "wanted question"},
        {"role": "assistant", "content": "wanted answer"},
    ])
    db.create_session("unwanted", source="prism")
    db.append_messages_batch("unwanted", [
        {"role": "user", "content": "unwanted question"},
    ])

    loaded = _load_persisted_conversation(db, "wanted")
    assert [m["content"] for m in loaded] == ["wanted question", "wanted answer"]
    assert _load_persisted_conversation(db, "missing") == []
    assert _load_persisted_conversation(None, "wanted") is None
    db.close()
