from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Iterator

import pytest

from prism_core.adapters.hermes_compat import (
    HermesCompatibilityAdapter,
    HermesExecutionRequest,
    HermesExecutionResponse,
    HermesModelGateway,
)
from prism_core.attachments import (
    AttachmentValidationError,
    MAX_ATTACHMENTS,
    MAX_IMAGE_BYTES,
    MAX_TEXT_BYTES,
    PrismAttachment,
    parse_attachment_payloads,
)
from prism_core.contracts import ModeId
from prism_core.registry import ModeRegistry
from tests.prism_core.test_contracts import make_definition
from tui_gateway.contracts.prism import PrismAttachmentParams

PNG_HEADER = b"\x89PNG\r\n\x1a\n"


def _png(tmp_path, name: str = "diagram.png") -> tuple[Any, bytes]:
    path = tmp_path / name
    data = PNG_HEADER + b"fixture-image-content"
    path.write_bytes(data)
    return path, data


def _payload(path, data: bytes | None = None) -> dict[str, Any]:
    if data is not None:
        size = len(data)
    else:
        size = path.stat().st_size if path.exists() else 1
    return {
        "path": str(path),
        "filename": path.name,
        "size": size,
        "mime_type": "image/png" if path.suffix == ".png" else "text/plain",
    }


def test_path_attachment_is_read_and_kept_as_validated_bytes(tmp_path) -> None:
    path, data = _png(tmp_path)

    parsed = parse_attachment_payloads([_payload(path, data)])

    assert parsed == (PrismAttachment("diagram.png", "image/png", data),)


def test_text_path_attachment_is_read_as_utf8(tmp_path) -> None:
    path = tmp_path / "notes.md"
    body = "Привет, Prism\n".encode()
    path.write_bytes(body)

    parsed = parse_attachment_payloads([_payload(path, body)])

    assert parsed[0].filename == "notes.md"
    assert parsed[0].mime_type == "text/plain"
    assert parsed[0].data == body


def test_missing_or_directory_path_is_rejected(tmp_path) -> None:
    with pytest.raises(AttachmentValidationError, match="invalid_attachment"):
        parse_attachment_payloads([_payload(tmp_path / "gone.png")])

    directory = tmp_path / "folder.png"
    directory.mkdir()
    with pytest.raises(AttachmentValidationError, match="invalid_attachment"):
        parse_attachment_payloads([_payload(directory)])


def test_path_payload_refuses_a_relabelled_file_or_wrong_mime(tmp_path) -> None:
    path, data = _png(tmp_path)

    renamed = _payload(path, data)
    renamed["filename"] = "other.png"
    with pytest.raises(AttachmentValidationError, match="invalid_attachment"):
        parse_attachment_payloads([renamed])

    wrong_mime = _payload(path, data)
    wrong_mime["mime_type"] = "image/jpeg"
    with pytest.raises(AttachmentValidationError, match="unsupported_attachment_format"):
        parse_attachment_payloads([wrong_mime])


def test_path_payload_enforces_per_file_and_count_limits(tmp_path) -> None:
    oversized = tmp_path / "big.txt"
    oversized.write_bytes(b"x" * (MAX_TEXT_BYTES + 1))
    with pytest.raises(AttachmentValidationError, match="attachment_too_large"):
        parse_attachment_payloads([_payload(oversized)])

    files = []
    for index in range(MAX_ATTACHMENTS + 1):
        item = tmp_path / f"note-{index}.txt"
        item.write_text("x", encoding="utf-8")
        files.append(_payload(item))
    with pytest.raises(AttachmentValidationError, match="invalid_attachment"):
        parse_attachment_payloads(files)


def test_path_payload_cannot_exceed_image_limit(tmp_path) -> None:
    path = tmp_path / "wide.png"
    path.write_bytes(PNG_HEADER + b"x" * MAX_IMAGE_BYTES)

    with pytest.raises(AttachmentValidationError, match="attachment_too_large"):
        parse_attachment_payloads([_payload(path)])


def test_contract_accepts_path_metadata_without_inline_bytes() -> None:
    params = PrismAttachmentParams(
        filename="diagram.png",
        mime_type="image/png",
        path="/tmp/diagram.png",
        size=42,
    )

    assert params.data_base64 is None
    assert params.path == "/tmp/diagram.png"
    assert params.size == 42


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


def test_gateway_delivers_path_attachment_to_the_execution_request(tmp_path) -> None:
    path, data = _png(tmp_path)
    backend = RecordingBackend()
    gateway = HermesModelGateway(
        HermesCompatibilityAdapter(ModeRegistry((make_definition(),)), backend)
    )

    result = gateway.complete({
        "mode": ModeId.UNIVERSAL.value,
        "input": "Describe this picture.",
        "session_id": "path-attachment-fixture",
        "attachments": [_payload(path, data)],
    })

    assert result.status.value == "success"
    assert len(backend.calls) == 1
    attachment = backend.calls[0].attachments[0]
    assert attachment.filename == "diagram.png"
    assert attachment.mime_type == "image/png"
    assert attachment.data == data
