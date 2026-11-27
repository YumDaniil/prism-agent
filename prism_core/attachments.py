"""Validate composer attachments and build provider-facing content blocks.

A native client may send bounded inline bytes or a local file path with its
metadata. Paths are read and bounded here, on the core's side, and the bytes are
never replaced by a URL or a filename. Only images and UTF-8 text documents are
accepted, matching the macOS and Flutter pickers.
"""
from __future__ import annotations

import base64
import binascii
import os
import re
import stat as stat_module
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import PurePath
from typing import Any, Sequence

MAX_ATTACHMENTS = 8
MAX_IMAGE_BYTES = 8 * 1024 * 1024
MAX_TEXT_BYTES = 2 * 1024 * 1024
MAX_TOTAL_BYTES = 16 * 1024 * 1024

_IMAGE_MIME_BY_EXTENSION = {
    ".png": ("image/png", b"\x89PNG\r\n\x1a\n"),
    ".jpg": ("image/jpeg", b"\xff\xd8\xff"),
    ".jpeg": ("image/jpeg", b"\xff\xd8\xff"),
    ".gif": ("image/gif", (b"GIF87a", b"GIF89a")),
    ".webp": ("image/webp", None),
}
_TEXT_EXTENSIONS = frozenset({
    ".txt", ".md", ".csv", ".json", ".html", ".htm", ".xml",
    ".yaml", ".yml", ".toml", ".ini", ".log", ".py", ".swift",
    ".js", ".jsx", ".ts", ".tsx", ".c", ".h", ".cc", ".cpp",
    ".hpp", ".rs", ".go", ".java", ".kt", ".sh", ".sql", ".css",
})
_FILENAME_RE = re.compile(r"^[^/\\\x00]{1,160}$")
_ATTACHMENT_KEYS = frozenset({"filename", "mime_type", "data_base64", "path", "size"})


class AttachmentValidationError(ValueError):
    """Safe, stable error code for an attachment rejected before model execution."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class PrismAttachment:
    """Provider-neutral attachment content after strict Gateway validation."""

    filename: str
    mime_type: str
    data: bytes

    def __post_init__(self) -> None:
        _validate_decoded_attachment(self.filename, self.mime_type, self.data)


def _validate_filename(value: Any) -> tuple[str, str]:
    if not isinstance(value, str) or not _FILENAME_RE.fullmatch(value):
        raise AttachmentValidationError("invalid_attachment")
    if value in {".", ".."} or PurePath(value).name != value:
        raise AttachmentValidationError("invalid_attachment")
    return value, PurePath(value).suffix.lower()


def _mime_for_extension(extension: str) -> str:
    image_info = _IMAGE_MIME_BY_EXTENSION.get(extension)
    if image_info is not None:
        return image_info[0]
    if extension in _TEXT_EXTENSIONS:
        return "text/plain"
    raise AttachmentValidationError("unsupported_attachment_format")


def _read_path_payload(item: Mapping[str, Any]) -> tuple[str, str, str, bytes]:
    """Read one path-based attachment with the same bounds as inline bytes.

    The gateway is a local process and the native clients already choose paths
    through ``NSOpenPanel``; this still refuses relative paths, directories and
    files whose declared name does not match the path, and never reads more than
    one byte past the per-file limit.
    """
    path_value = item.get("path")
    if (
        not isinstance(path_value, str)
        or not path_value
        or "\x00" in path_value
        or not os.path.isabs(path_value)
    ):
        raise AttachmentValidationError("invalid_attachment")

    filename, extension = _validate_filename(item.get("filename"))
    if filename != PurePath(path_value).name:
        raise AttachmentValidationError("invalid_attachment")

    expected_mime = _mime_for_extension(extension)
    mime_type = item.get("mime_type")
    if not isinstance(mime_type, str) or mime_type != expected_mime:
        raise AttachmentValidationError("unsupported_attachment_format")

    reported_size = item.get("size")
    if reported_size is not None and (
        isinstance(reported_size, bool)
        or not isinstance(reported_size, int)
        or reported_size <= 0
    ):
        raise AttachmentValidationError("invalid_attachment")

    per_file_limit = (
        MAX_IMAGE_BYTES if extension in _IMAGE_MIME_BY_EXTENSION else MAX_TEXT_BYTES
    )
    try:
        file_info = os.stat(path_value)
    except OSError:
        raise AttachmentValidationError("invalid_attachment") from None
    if not stat_module.S_ISREG(file_info.st_mode):
        raise AttachmentValidationError("invalid_attachment")
    if file_info.st_size > per_file_limit:
        raise AttachmentValidationError("attachment_too_large")
    try:
        with open(path_value, "rb") as handle:
            raw = handle.read(per_file_limit + 1)
    except OSError:
        raise AttachmentValidationError("invalid_attachment") from None
    if not raw:
        raise AttachmentValidationError("invalid_attachment")
    if len(raw) > per_file_limit:
        raise AttachmentValidationError("attachment_too_large")
    return filename, extension, expected_mime, raw


def _decode_payload(item: Any) -> tuple[str, str, str, bytes]:
    if (
        not isinstance(item, Mapping)
        or not item
        or not set(item) <= _ATTACHMENT_KEYS
    ):
        raise AttachmentValidationError("invalid_attachment")
    path = item.get("path")
    if path is not None:
        if item.get("data_base64") is not None:
            raise AttachmentValidationError("invalid_attachment")
        return _read_path_payload(item)

    filename, extension = _validate_filename(item.get("filename"))
    mime_type = item.get("mime_type")
    encoded = item.get("data_base64")
    if not isinstance(mime_type, str) or not isinstance(encoded, str) or not encoded:
        raise AttachmentValidationError("invalid_attachment")
    if len(encoded) > ((MAX_IMAGE_BYTES + 2) // 3) * 4:
        raise AttachmentValidationError("attachment_too_large")
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError):
        raise AttachmentValidationError("invalid_attachment") from None
    if not raw:
        raise AttachmentValidationError("invalid_attachment")
    if len(raw) > MAX_IMAGE_BYTES:
        raise AttachmentValidationError("attachment_too_large")
    return filename, extension, mime_type, raw


def _is_signature(raw: bytes, expected: bytes | tuple[bytes, ...] | None) -> bool:
    if expected is None:  # WebP: RIFF container with WEBP form type.
        return len(raw) >= 12 and raw[:4] == b"RIFF" and raw[8:12] == b"WEBP"
    signatures = expected if isinstance(expected, tuple) else (expected,)
    return any(raw.startswith(signature) for signature in signatures)


def _validate_decoded_attachment(filename: Any, mime_type: Any, raw: Any) -> None:
    filename, extension = _validate_filename(filename)
    if not isinstance(mime_type, str) or not isinstance(raw, bytes) or not raw:
        raise AttachmentValidationError("invalid_attachment")
    if len(raw) > MAX_IMAGE_BYTES:
        raise AttachmentValidationError("attachment_too_large")

    image_info = _IMAGE_MIME_BY_EXTENSION.get(extension)
    if image_info is not None:
        expected_mime, signature = image_info
        if mime_type != expected_mime or not _is_signature(raw, signature):
            raise AttachmentValidationError("unsupported_attachment_format")
        return
    if extension not in _TEXT_EXTENSIONS or mime_type != "text/plain":
        raise AttachmentValidationError("unsupported_attachment_format")
    if len(raw) > MAX_TEXT_BYTES:
        raise AttachmentValidationError("attachment_too_large")
    try:
        text = raw.decode("utf-8-sig", errors="strict")
    except UnicodeDecodeError:
        raise AttachmentValidationError("unsupported_attachment_format") from None
    if "\x00" in text:
        raise AttachmentValidationError("unsupported_attachment_format")


def parse_attachment_payloads(attachments: Any = None) -> tuple[PrismAttachment, ...]:
    """Validate the JSON-RPC attachment list and read bounded file bytes.

    Each entry is either inline ``{filename, mime_type, data_base64}`` or a
    local ``{path, filename, size, mime_type}``. Paths are read here and never
    forwarded to a provider as a URL.
    """
    if attachments is None or attachments == []:
        return ()
    if not isinstance(attachments, list) or len(attachments) > MAX_ATTACHMENTS:
        raise AttachmentValidationError("invalid_attachment")
    total_bytes = 0
    parsed: list[PrismAttachment] = []
    for item in attachments:
        filename, extension, mime_type, raw = _decode_payload(item)
        total_bytes += len(raw)
        if total_bytes > MAX_TOTAL_BYTES:
            raise AttachmentValidationError("attachment_too_large")
        _validate_decoded_attachment(filename, mime_type, raw)
        parsed.append(PrismAttachment(filename, mime_type, raw))
    return tuple(parsed)


def build_provider_content(
    user_input: str, attachments: Sequence[PrismAttachment] = (),
) -> str | list[dict[str, Any]]:
    """Build provider-native multimodal parts from validated bytes, never file refs."""
    if not attachments:
        return user_input
    if len(attachments) > MAX_ATTACHMENTS:
        raise AttachmentValidationError("invalid_attachment")

    parts: list[dict[str, Any]] = []
    total_bytes = 0
    if user_input.strip():
        parts.append({"type": "text", "text": user_input})

    for attachment in attachments:
        if not isinstance(attachment, PrismAttachment):
            raise AttachmentValidationError("invalid_attachment")
        filename = attachment.filename
        extension = PurePath(filename).suffix.lower()
        mime_type = attachment.mime_type
        raw = attachment.data
        _validate_decoded_attachment(filename, mime_type, raw)
        total_bytes += len(raw)
        if total_bytes > MAX_TOTAL_BYTES:
            raise AttachmentValidationError("attachment_too_large")
        image_info = _IMAGE_MIME_BY_EXTENSION.get(extension)
        if image_info is not None:
            expected_mime, signature = image_info
            encoded = base64.b64encode(raw).decode("ascii")
            parts.append({"type": "text", "text": f"[Image attachment: {filename}]"})
            parts.append({
                "type": "image_url",
                "image_url": {"url": f"data:{expected_mime};base64,{encoded}"},
            })
            continue

        text = raw.decode("utf-8-sig", errors="strict")
        parts.append({
            "type": "text",
            "text": f"[Text attachment: {filename}]\n{text}",
        })

    return parts


__all__ = [
    "AttachmentValidationError",
    "PrismAttachment",
    "MAX_ATTACHMENTS",
    "MAX_IMAGE_BYTES",
    "MAX_TEXT_BYTES",
    "MAX_TOTAL_BYTES",
    "build_provider_content",
    "parse_attachment_payloads",
]
