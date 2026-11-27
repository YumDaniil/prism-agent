from __future__ import annotations

import base64
import threading

import pytest

from prism_cli.main import register_prism_gateway_handlers
from prism_core.adapters import hermes_compat
from prism_core.attachments import PrismAttachment
from tui_gateway import server

register_prism_gateway_handlers(server)


class StreamingBackend:
    def __init__(self):
        self.calls = 0
        self.requests = []

    def execute(self, request, *, on_delta=None, on_agent=None, is_cancelled=None):
        self.calls += 1
        self.requests.append(request)
        if on_delta is not None:
            on_delta("streamed answer")
        from prism_core.adapters.hermes_compat import HermesExecutionResponse
        return HermesExecutionResponse(answer="streamed answer")

    def stream(self, request):
        raise AssertionError("the provider request must not run twice")


def test_prism_execute_emits_correlated_delta_and_returns_same_execution_result(monkeypatch):
    backend = StreamingBackend()
    emitted = []
    previous_session = server._sessions.get("runtime-stage12")
    session = {
        "session_key": "stored-stage12",
        "history_lock": threading.RLock(),
        "running": False,
    }
    with server._sessions_lock:
        server._sessions["runtime-stage12"] = session
    monkeypatch.setattr(server, "_emit", lambda name, sid, payload=None: emitted.append((name, sid, payload)) or True)
    monkeypatch.setattr(
        hermes_compat,
        "create_hermes_execution_backend",
        lambda runtime: backend if runtime == "live" else None,
    )
    try:
        response = server._methods["prism.execute"]("rpc-1", {
            "mode_id": "universal",
            "input": "hello",
            "session_id": "stored-stage12",
            "runtime_session_id": "runtime-stage12",
            "execution_id": "execution-stage12",
            "action_id": "plan",
            "capabilities": [],
            "workspace": {},
            "generation_settings": {
                "reasoning_effort": "medium",
                "max_response_tokens": 4096,
                "max_tool_steps": 9,
            },
        })
    finally:
        with server._sessions_lock:
            if previous_session is None:
                server._sessions.pop("runtime-stage12", None)
            else:
                server._sessions["runtime-stage12"] = previous_session

    assert response["result"]["status"] == "success"
    assert response["result"]["final_answer"] == "streamed answer"
    assert backend.calls == 1
    settings = backend.requests[0].generation_settings
    assert settings.reasoning_effort == "medium"
    assert settings.max_response_tokens == 4096
    assert settings.max_tool_steps == 9
    assert emitted == [
        (
            "prism.execution.delta",
            "",
            {
                "execution_id": "execution-stage12",
                "runtime_session_id": "runtime-stage12",
                "text": "streamed answer",
                "done": False,
            },
        ),
        (
            "prism.execution.delta",
            "",
            {
                "execution_id": "execution-stage12",
                "runtime_session_id": "runtime-stage12",
                "text": "",
                "done": True,
            },
        ),
    ]


def test_prism_execute_accepts_and_forwards_inline_attachment_content(monkeypatch):
    image_bytes = b"\x89PNG\r\n\x1a\nfixture-image-content"
    params = {
        "mode_id": "universal",
        "input": "Describe the fixture.",
        "session_id": "stored-attachment",
        "capabilities": [],
        "workspace": {},
        "attachments": [{
            "filename": "fixture.png",
            "mime_type": "image/png",
            "data_base64": base64.b64encode(image_bytes).decode("ascii"),
        }],
    }
    from tui_gateway.contracts.registry import METHODS

    METHODS["prism.execute"].params.model_validate(params)
    backend = StreamingBackend()
    monkeypatch.setattr(
        hermes_compat,
        "create_hermes_execution_backend",
        lambda runtime: backend if runtime == "live" else None,
    )

    response = server._methods["prism.execute"]("rpc-attachment", params)

    assert response["result"]["status"] == "success"
    assert backend.calls == 1
    assert backend.requests[0].user_input == "Describe the fixture."
    assert backend.requests[0].attachments == (
        PrismAttachment("fixture.png", "image/png", image_bytes),
    )


def test_prism_execute_reads_and_forwards_path_attachment(tmp_path, monkeypatch):
    image_bytes = b"\x89PNG\r\n\x1a\nfixture-image-content"
    image_path = tmp_path / "fixture.png"
    image_path.write_bytes(image_bytes)
    params = {
        "mode_id": "universal",
        "input": "Describe the fixture.",
        "session_id": "stored-path-attachment",
        "capabilities": [],
        "workspace": {},
        "attachments": [{
            "path": str(image_path),
            "filename": "fixture.png",
            "size": len(image_bytes),
            "mime_type": "image/png",
        }],
    }
    from tui_gateway.contracts.registry import METHODS

    METHODS["prism.execute"].params.model_validate(params)
    backend = StreamingBackend()
    monkeypatch.setattr(
        hermes_compat,
        "create_hermes_execution_backend",
        lambda runtime: backend if runtime == "live" else None,
    )

    response = server._methods["prism.execute"]("rpc-path-attachment", params)

    assert response["result"]["status"] == "success"
    assert backend.requests[0].attachments == (
        PrismAttachment("fixture.png", "image/png", image_bytes),
    )


def test_prism_execute_reports_a_missing_path_attachment_without_running_provider(
    tmp_path, monkeypatch
):
    params = {
        "mode_id": "universal",
        "input": "Describe the fixture.",
        "session_id": "stored-missing-attachment",
        "capabilities": [],
        "workspace": {},
        "attachments": [{
            "path": str(tmp_path / "gone.png"),
            "filename": "gone.png",
            "size": 1,
            "mime_type": "image/png",
        }],
    }
    backend = StreamingBackend()
    monkeypatch.setattr(
        hermes_compat,
        "create_hermes_execution_backend",
        lambda runtime: backend if runtime == "live" else None,
    )

    response = server._methods["prism.execute"]("rpc-missing-attachment", params)

    assert response["result"]["status"] == "error"
    assert response["result"]["errors"] == ["attachment_error:invalid_attachment"]
    assert backend.calls == 0


def test_prism_execute_contract_rejects_attachment_count_over_limit():
    from tui_gateway.contracts.registry import METHODS
    from prism_core.attachments import MAX_ATTACHMENTS

    attachment = {
        "filename": "note.txt",
        "mime_type": "text/plain",
        "data_base64": "eA==",
    }
    params = {
        "mode_id": "universal",
        "input": "Read the notes.",
        "session_id": "stored-attachment-limit",
        "attachments": [attachment] * (MAX_ATTACHMENTS + 1),
    }

    with pytest.raises(ValueError):
        METHODS["prism.execute"].params.model_validate(params)


def test_prism_execution_deltas_are_partial_and_end_with_one_done_marker(monkeypatch):
    class ChunkedBackend:
        def execute(self, request, *, on_delta=None, on_agent=None, is_cancelled=None):
            assert on_delta is not None
            on_delta("Первая ")
            on_delta("часть")
            from prism_core.adapters.hermes_compat import HermesExecutionResponse

            return HermesExecutionResponse(answer="Первая часть")

        def stream(self, request):
            raise AssertionError("the provider request must not run twice")

    backend = ChunkedBackend()
    emitted = []
    previous_session = server._sessions.get("runtime-chunks")
    with server._sessions_lock:
        server._sessions["runtime-chunks"] = {
            "session_key": "stored-chunks",
            "history_lock": threading.RLock(),
            "running": False,
        }
    monkeypatch.setattr(
        server, "_emit", lambda name, sid, payload=None: emitted.append((name, sid, payload)) or True
    )
    monkeypatch.setattr(
        hermes_compat,
        "create_hermes_execution_backend",
        lambda runtime: backend if runtime == "live" else None,
    )
    try:
        response = server._methods["prism.execute"]("rpc-chunks", {
            "mode_id": "universal",
            "input": "Поток",
            "session_id": "stored-chunks",
            "runtime_session_id": "runtime-chunks",
            "execution_id": "execution-chunks",
            "capabilities": [],
            "workspace": {},
        })
    finally:
        with server._sessions_lock:
            if previous_session is None:
                server._sessions.pop("runtime-chunks", None)
            else:
                server._sessions["runtime-chunks"] = previous_session

    assert response["result"]["status"] == "success"
    assert emitted == [
        (
            "prism.execution.delta",
            "",
            {
                "execution_id": "execution-chunks",
                "runtime_session_id": "runtime-chunks",
                "text": "Первая ",
                "done": False,
            },
        ),
        (
            "prism.execution.delta",
            "",
            {
                "execution_id": "execution-chunks",
                "runtime_session_id": "runtime-chunks",
                "text": "часть",
                "done": False,
            },
        ),
        (
            "prism.execution.delta",
            "",
            {
                "execution_id": "execution-chunks",
                "runtime_session_id": "runtime-chunks",
                "text": "",
                "done": True,
            },
        ),
    ]


def test_prism_execute_returns_attachment_error_without_calling_backend(monkeypatch):
    backend = StreamingBackend()
    monkeypatch.setattr(
        hermes_compat,
        "create_hermes_execution_backend",
        lambda runtime: backend if runtime == "live" else None,
    )

    response = server._methods["prism.execute"]("rpc-unsupported-attachment", {
        "mode_id": "universal",
        "input": "Read this document.",
        "session_id": "stored-unsupported-attachment",
        "capabilities": [],
        "workspace": {},
        "attachments": [{
            "filename": "document.pdf",
            "mime_type": "application/pdf",
            "data_base64": "cGRm",
        }],
    })

    assert response["result"]["status"] == "error"
    assert response["result"]["errors"] == ["attachment_error:unsupported_attachment_format"]
    assert backend.calls == 0
