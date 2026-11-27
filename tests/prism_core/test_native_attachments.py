from __future__ import annotations

import base64
from dataclasses import dataclass, field
import importlib
from types import SimpleNamespace
from typing import Any, Callable, Iterator, cast

import pytest

import prism_core.adapters.hermes_compat as hermes_compat
from prism_core.adapters.hermes_compat import (
    HermesCompatibilityAdapter,
    HermesExecutionRequest,
    HermesExecutionResponse,
    HermesModelGateway,
    HermesRuntimeExecutionBackend,
)
from prism_core.attachments import (
    AttachmentValidationError,
    MAX_ATTACHMENTS,
    MAX_IMAGE_BYTES,
    MAX_TEXT_BYTES,
    MAX_TOTAL_BYTES,
    PrismAttachment,
    build_provider_content,
    parse_attachment_payloads,
)
from prism_core.contracts import GenerationSettings, ModeId
from prism_core.registry import ModeRegistry
from tests.prism_core.test_contracts import make_definition


@dataclass
class RecordingBackend:
    calls: list[HermesExecutionRequest] = field(default_factory=list)

    def execute(
        self,
        request: HermesExecutionRequest,
        *,
        on_delta: Callable[[str], None] | None = None,
        on_agent: Callable[[Any], None] | None = None,
        is_cancelled: Callable[[], bool] | None = None,
    ):
        self.calls.append(request)
        return HermesExecutionResponse(answer="offline fixture")

    def stream(self, _request: HermesExecutionRequest) -> Iterator[str]:
        return iter(("offline fixture",))


def test_gateway_delivers_inline_image_bytes_to_hermes_execution_request() -> None:
    image_bytes = b"\x89PNG\r\n\x1a\nfixture-image-content"
    encoded = base64.b64encode(image_bytes).decode("ascii")
    backend = RecordingBackend()
    gateway = HermesModelGateway(
        HermesCompatibilityAdapter(ModeRegistry((make_definition(),)), backend)
    )

    result = gateway.complete({
        "mode": ModeId.UNIVERSAL.value,
        "input": "Describe this picture.",
        "session_id": "attachment-fixture-session",
        "attachments": [{
            "filename": "fixture.png",
            "mime_type": "image/png",
            "data_base64": encoded,
        }],
    })

    assert result.status.value == "success"
    assert len(backend.calls) == 1
    assert backend.calls[0].user_input == "Describe this picture."
    assert len(backend.calls[0].attachments) == 1
    attachment = backend.calls[0].attachments[0]
    assert attachment.filename == "fixture.png"
    assert attachment.mime_type == "image/png"
    assert attachment.data == image_bytes


@pytest.mark.parametrize(
    ("payload", "error"),
    [
        ({"filename": "fixture.pdf", "mime_type": "application/pdf", "data_base64": "cGRm"},
         "attachment_error:unsupported_attachment_format"),
        ({"filename": "fixture.png", "mime_type": "image/jpeg", "data_base64": "bm90LWEtcG5n"},
         "attachment_error:unsupported_attachment_format"),
        ({"filename": "fixture.png", "mime_type": "image/png", "data_base64": "%%%"},
         "attachment_error:invalid_attachment"),
    ],
)
def test_gateway_rejects_unsupported_or_malformed_attachment_before_provider(payload, error) -> None:
    backend = RecordingBackend()
    gateway = HermesModelGateway(
        HermesCompatibilityAdapter(ModeRegistry((make_definition(),)), backend)
    )

    result = gateway.complete({
        "mode": ModeId.UNIVERSAL.value,
        "input": "Use the attachment.",
        "session_id": "invalid-attachment-fixture",
        "attachments": [payload],
    })

    assert result.status.value == "error"
    assert result.error == error
    assert backend.calls == []


def test_runtime_backend_passes_image_bytes_as_native_provider_content(monkeypatch) -> None:
    config_module = importlib.import_module("hermes_cli.config")
    oneshot_module = importlib.import_module("hermes_cli.oneshot")
    provider_module = importlib.import_module("hermes_cli.runtime_provider")
    run_agent_module = importlib.import_module("run_agent")
    image_bytes = b"\x89PNG\r\n\x1a\nprovider-image-fixture"
    captured: dict = {}

    class CapturingAgent:
        def __init__(self, **_kwargs):
            pass

        def run_conversation(self, user_input, **_kwargs):
            captured["user_input"] = user_input
            return {"final_response": "offline runtime fixture", "interrupted": False}

        def close(self):
            pass

    monkeypatch.setattr(config_module, "load_config", lambda: {})
    monkeypatch.setattr(
        oneshot_module,
        "_resolve_model_and_provider",
        lambda *_args, **_kwargs: SimpleNamespace(provider="fixture", model="fixture-model"),
    )
    monkeypatch.setattr(
        provider_module,
        "resolve_runtime_provider",
        lambda **_kwargs: {
            "provider": "fixture", "requested_provider": "fixture", "api_mode": "openai",
            "api_key": None, "base_url": "https://example.invalid",
        },
    )
    monkeypatch.setattr(run_agent_module, "AIAgent", CapturingAgent)
    monkeypatch.setattr(hermes_compat, "_resolve_prism_model_route", lambda *_args, **_kwargs: None)

    response = HermesRuntimeExecutionBackend().execute(HermesExecutionRequest(
        user_input="Describe the fixture.",
        session_id="attachment-runtime-fixture",
        workspace_context={},
        mode_id="universal",
        mode_version="1.0.0",
        system_prompt_fragment="",
        generation_settings=GenerationSettings(),
        attachments=(PrismAttachment("fixture.png", "image/png", image_bytes),),
    ))

    assert response.answer == "offline runtime fixture"
    content = captured["user_input"]
    assert isinstance(content, list)
    image_parts = [part for part in content if part.get("type") == "image_url"]
    assert len(image_parts) == 1
    expected_data = base64.b64encode(image_bytes).decode("ascii")
    assert image_parts[0]["image_url"]["url"] == f"data:image/png;base64,{expected_data}"
    assert any(part.get("type") == "text" and "Describe the fixture." in part.get("text", "") for part in content)


def test_native_attachment_bytes_survive_hermes_api_message_assembly() -> None:
    from agent.turn_context import build_api_messages

    image_bytes = b"\x89PNG\r\n\x1a\napi-assembly-fixture"
    text_bytes = b"actual document body"
    native_content = build_provider_content(
        "Compare these inputs.",
        (
            PrismAttachment("fixture.png", "image/png", image_bytes),
            PrismAttachment("notes.txt", "text/plain", text_bytes),
        ),
    )

    class MessageAssembler:
        _current_turn_timestamp = 1_000.0
        ephemeral_system_prompt = ""

        @staticmethod
        def _copy_reasoning_content_for_api(_message, _api_message):
            return None

        @staticmethod
        def _should_sanitize_tool_calls():
            return False

    api_messages, _ = build_api_messages(
        MessageAssembler(),
        [{"role": "user", "content": native_content}],
        current_turn_user_idx=0,
        ext_prefetch_cache="",
        plugin_user_context="",
        moa_config=None,
        active_system_prompt="",
    )

    provider_content = api_messages[0]["content"]
    assert isinstance(provider_content, list)
    assert any(
        part.get("type") == "image_url"
        and part.get("image_url", {}).get("url")
        == f"data:image/png;base64,{base64.b64encode(image_bytes).decode('ascii')}"
        for part in provider_content
    )
    assert any(
        part.get("type") == "text" and "actual document body" in part.get("text", "")
        for part in provider_content
    )


def test_native_attachment_content_reaches_offline_responses_request(monkeypatch) -> None:
    import importlib

    from agent.transports.codex import ResponsesApiTransport
    from agent.turn_context import build_api_messages

    config_module = importlib.import_module("hermes_cli.config")
    oneshot_module = importlib.import_module("hermes_cli.oneshot")
    provider_module = importlib.import_module("hermes_cli.runtime_provider")
    run_agent_module = importlib.import_module("run_agent")
    image_bytes = b"\x89PNG\r\n\x1a\nmodel-request-image"
    text_bytes = "actual document body — keep these exact characters".encode("utf-8")
    attachment_payloads = [
        {
            "filename": "fixture.png",
            "mime_type": "image/png",
            "data_base64": base64.b64encode(image_bytes).decode("ascii"),
        },
        {
            "filename": "notes.txt",
            "mime_type": "text/plain",
            "data_base64": base64.b64encode(text_bytes).decode("ascii"),
        },
    ]

    class CapturingResponsesEndpoint:
        def __init__(self):
            self.calls = []

        def create(self, **kwargs):
            self.calls.append(kwargs)
            return None

    endpoint = CapturingResponsesEndpoint()

    class CapturingAgent:
        _current_turn_timestamp = 1_000.0
        ephemeral_system_prompt = ""

        def __init__(self, **_kwargs):
            pass

        @staticmethod
        def _copy_reasoning_content_for_api(_message, _api_message):
            return None

        @staticmethod
        def _should_sanitize_tool_calls():
            return False

        def run_conversation(self, user_input, **_kwargs):
            api_messages, _ = build_api_messages(
                self,
                [{"role": "user", "content": user_input}],
                current_turn_user_idx=0,
                ext_prefetch_cache="",
                plugin_user_context="",
                moa_config=None,
                active_system_prompt="",
            )
            request_kwargs = ResponsesApiTransport().build_kwargs(
                model="fixture-responses-model",
                messages=api_messages,
                tools=[],
                instructions="offline fixture instructions",
                session_id="offline-model-request-session",
                is_codex_backend=True,
                base_url="https://example.invalid",
            )
            endpoint.create(**request_kwargs)
            return {"final_response": "offline model fixture", "interrupted": False}

        def close(self):
            pass

    monkeypatch.setattr(config_module, "load_config", lambda: {})
    monkeypatch.setattr(
        oneshot_module,
        "_resolve_model_and_provider",
        lambda *_args, **_kwargs: SimpleNamespace(provider="fixture", model="fixture-responses-model"),
    )
    monkeypatch.setattr(
        provider_module,
        "resolve_runtime_provider",
        lambda **_kwargs: {
            "provider": "fixture", "requested_provider": "fixture", "api_mode": "codex_responses",
            "api_key": None, "base_url": "https://example.invalid",
        },
    )
    monkeypatch.setattr(run_agent_module, "AIAgent", CapturingAgent)
    monkeypatch.setattr(hermes_compat, "_resolve_prism_model_route", lambda *_args, **_kwargs: None)

    gateway = HermesModelGateway(
        HermesCompatibilityAdapter(ModeRegistry((make_definition(),)), cast(Any, HermesRuntimeExecutionBackend()))
    )
    result = gateway.complete({
        "mode": ModeId.UNIVERSAL.value,
        "input": "Inspect both attachments.",
        "session_id": "offline-model-request-session",
        "attachments": attachment_payloads,
    })

    assert result.status.value == "success"
    assert result.text == "offline model fixture"
    assert len(endpoint.calls) == 1
    model_request = endpoint.calls[0]
    assert model_request["model"] == "fixture-responses-model"
    input_items = model_request["input"]
    user_items = [item for item in input_items if item.get("role") == "user"]
    assert len(user_items) == 1
    content_parts = user_items[0]["content"]
    assert any(
        part.get("type") == "input_image"
        and part.get("image_url") == f"data:image/png;base64,{base64.b64encode(image_bytes).decode('ascii')}"
        for part in content_parts
    )
    text_parts = [part.get("text", "") for part in content_parts if part.get("type") == "input_text"]
    assert any("Inspect both attachments." in text for text in text_parts)
    assert any("actual document body — keep these exact characters" in text for text in text_parts)


def test_provider_content_rejects_unvalidated_or_corrupt_attachment_objects() -> None:
    with pytest.raises(AttachmentValidationError, match="unsupported_attachment_format"):
        build_provider_content(
            "Describe this.",
            (PrismAttachment("fixture.png", "image/png", b"not an image"),),
        )

    with pytest.raises(AttachmentValidationError, match="unsupported_attachment_format"):
        PrismAttachment("binary.txt", "text/plain", b"text\x00binary")


def test_attachment_decoder_enforces_count_and_per_file_size_limits() -> None:
    too_many = [
        {"filename": f"note-{index}.txt", "mime_type": "text/plain", "data_base64": "eA=="}
        for index in range(MAX_ATTACHMENTS + 1)
    ]
    with pytest.raises(AttachmentValidationError, match="invalid_attachment"):
        parse_attachment_payloads(too_many)

    image_limit = ((MAX_IMAGE_BYTES + 2) // 3) * 4
    oversized_image = {
        "filename": "large.png",
        "mime_type": "image/png",
        "data_base64": "A" * (image_limit + 1),
    }
    with pytest.raises(AttachmentValidationError, match="attachment_too_large"):
        parse_attachment_payloads([oversized_image])

    oversized_text = {
        "filename": "large.txt",
        "mime_type": "text/plain",
        "data_base64": base64.b64encode(b"x" * (MAX_TEXT_BYTES + 1)).decode("ascii"),
    }
    with pytest.raises(AttachmentValidationError, match="attachment_too_large"):
        parse_attachment_payloads([oversized_text])


def test_provider_content_enforces_total_decoded_size_limit() -> None:
    image_header = b"\x89PNG\r\n\x1a\n"
    image = image_header + b"x" * (MAX_IMAGE_BYTES - len(image_header))
    attachments = tuple(
        PrismAttachment(f"image-{index}.png", "image/png", image)
        for index in range(3)
    )

    with pytest.raises(AttachmentValidationError, match="attachment_too_large"):
        build_provider_content("Compare the images.", attachments)

    assert sum(len(attachment.data) for attachment in attachments) > MAX_TOTAL_BYTES
