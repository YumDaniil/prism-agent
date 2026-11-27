"""Provider-neutral local Documents mode.

The first Documents slice is deliberately deterministic and local-only. It
never imports a provider, Hermes runtime, browser, MCP, or network client.
Supported formats are validated by their actual content: UTF-8 text/Markdown
and JSON. Other formats fail explicitly instead of being accepted by suffix.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
import hashlib
import json
import os
from pathlib import Path
from typing import Any

from .contracts import Capability, ModeId, ModeResult, ResultStatus
from .tools import CapabilityState, PolicyToolExecutor, ToolResult
from .workspace import (
    read_workspace_bytes,
    validate_workspace,
    workspace_file_exists,
    workspace_path,
    write_workspace_bytes,
)


def _production_mode_registry() -> Any:
    from prism_modes import PRODUCTION_MODE_REGISTRY
    return PRODUCTION_MODE_REGISTRY


MAX_DOCUMENT_BYTES = 4 * 1024 * 1024


class DocumentValidationError(ValueError):
    """Raised when a document request or artifact is unsafe or invalid."""


class DocumentFormat(StrEnum):
    TEXT = "text"
    MARKDOWN = "markdown"
    JSON = "json"


class DocumentOperation(StrEnum):
    INSPECT = "inspect"
    CREATE = "create"
    CONVERT = "convert"


_SUFFIX_FORMATS = {
    ".txt": DocumentFormat.TEXT,
    ".text": DocumentFormat.TEXT,
    ".md": DocumentFormat.MARKDOWN,
    ".markdown": DocumentFormat.MARKDOWN,
    ".json": DocumentFormat.JSON,
}
_SENSITIVE_NAMES = frozenset({".env", ".env.local", ".envrc", "credentials.json", "secrets.json"})
_SENSITIVE_PARTS = ("token", "secret", "password", "credential", "api_key", "apikey", "private_key")


@dataclass(frozen=True)
class DocumentArtifact:
    path: str
    format: DocumentFormat
    size_bytes: int
    sha256: str
    content: str = field(repr=False, default="")

    def metadata(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "format": self.format.value,
            "size_bytes": self.size_bytes,
            "sha256": self.sha256,
        }


@dataclass(frozen=True)
class DocumentConversionPreview:
    """Validated conversion output shown before a write approval is requested."""

    source: DocumentArtifact
    output_path: str
    document_format: DocumentFormat
    content: str = field(repr=False)


@dataclass(frozen=True)
class DocumentsResponse:
    result: ModeResult
    artifact: DocumentArtifact | None = None

    def __getattr__(self, name: str) -> Any:
        return getattr(self.result, name)


class DocumentsService:
    """Approval-first local document artifact service."""

    mode_id = ModeId.DOCUMENTS
    mode_version = "1.0.0"
    state_namespace = "mode/documents"

    def inspect(self, *, workspace: str | Path, input_path: str) -> DocumentsResponse:
        root = self._workspace(workspace)
        artifact = self._read_artifact(root, input_path)
        receipt = self._receipt(DocumentOperation.INSPECT, artifact)
        return self._success(
            "Document inspected and format-validated.",
            artifact=artifact,
            receipt=receipt,
        )

    def create(
        self,
        *,
        workspace: str | Path,
        output_path: str,
        content: str,
        document_format: str | DocumentFormat | None = None,
        approved: bool | None = None,
        allow_overwrite: bool = False,
    ) -> DocumentsResponse:
        root = self._workspace(workspace)
        target = self._target(root, output_path, allow_missing=True)
        fmt = self._format_for(target, document_format)
        self._validate_content(content, fmt)
        return self._write_with_policy(
            root=root,
            target=target,
            content=content,
            document_format=fmt,
            operation=DocumentOperation.CREATE,
            approved=approved,
            allow_overwrite=allow_overwrite,
        )

    def convert(
        self,
        *,
        workspace: str | Path,
        input_path: str,
        output_path: str,
        document_format: str | DocumentFormat | None = None,
        approved: bool | None = None,
        expected_input_sha256: str | None = None,
        allow_overwrite: bool = False,
    ) -> DocumentsResponse:
        root = self._workspace(workspace)
        source = self._read_artifact(root, input_path)
        if expected_input_sha256 is not None and source.sha256 != expected_input_sha256:
            raise DocumentValidationError("input_changed_since_preview")
        target = self._target(root, output_path, allow_missing=True)
        if target == self._target(root, input_path, allow_missing=False):
            raise DocumentValidationError("input_and_output_must_differ")
        fmt = self._format_for(target, document_format)
        content = self._convert_content(source, fmt)
        self._validate_content(content, fmt)
        return self._write_with_policy(
            root=root,
            target=target,
            content=content,
            document_format=fmt,
            operation=DocumentOperation.CONVERT,
            approved=approved,
            allow_overwrite=allow_overwrite,
            source=source,
        )

    def preview_convert(
        self,
        *,
        workspace: str | Path,
        input_path: str,
        output_path: str,
        document_format: str | DocumentFormat | None = None,
    ) -> DocumentConversionPreview:
        """Validate and materialize exact conversion output without writing it."""
        root = self._workspace(workspace)
        source = self._read_artifact(root, input_path)
        target = self._target(root, output_path, allow_missing=True)
        if target == self._target(root, input_path, allow_missing=False):
            raise DocumentValidationError("input_and_output_must_differ")
        fmt = self._format_for(target, document_format)
        content = self._convert_content(source, fmt)
        self._validate_content(content, fmt)
        return DocumentConversionPreview(
            source=source,
            output_path=target.relative_to(root).as_posix(),
            document_format=fmt,
            content=content,
        )

    @staticmethod
    def _workspace(value: str | Path) -> Path:
        try:
            return validate_workspace(value)
        except (OSError, ValueError) as exc:
            raise DocumentValidationError("invalid_workspace") from exc

    @staticmethod
    def _target(root: Path, value: str, *, allow_missing: bool) -> Path:
        if not isinstance(value, str) or not value.strip() or "\x00" in value:
            raise DocumentValidationError("invalid_workspace_path")
        try:
            path = workspace_path(root, value)
        except (OSError, ValueError) as exc:
            raise DocumentValidationError("invalid_workspace_path") from exc
        if DocumentsService._is_sensitive(path):
            raise DocumentValidationError("sensitive_path_denied")
        try:
            exists = workspace_file_exists(root, value)
        except (OSError, ValueError) as exc:
            raise DocumentValidationError("invalid_workspace_path") from exc
        if not allow_missing and not exists:
            raise DocumentValidationError("invalid_workspace_path")
        return path

    @staticmethod
    def _is_sensitive(path: Path) -> bool:
        name = path.name.lower()
        return name in _SENSITIVE_NAMES or any(part in name for part in _SENSITIVE_PARTS)

    @staticmethod
    def _format_for(path: Path, value: str | DocumentFormat | None) -> DocumentFormat:
        suffix_format = _SUFFIX_FORMATS.get(path.suffix.lower())
        if value is None:
            if suffix_format is None:
                raise DocumentValidationError("unsupported_format")
            return suffix_format
        try:
            document_format = DocumentFormat(value)
        except (TypeError, ValueError) as exc:
            raise DocumentValidationError("unsupported_format") from exc
        if suffix_format is None:
            raise DocumentValidationError("unsupported_format")
        if suffix_format is not document_format:
            raise DocumentValidationError("format_extension_mismatch")
        return document_format

    @staticmethod
    def _validate_content(content: str, document_format: DocumentFormat) -> None:
        if not isinstance(content, str) or "\x00" in content:
            raise DocumentValidationError("invalid_document_content")
        if len(content.encode("utf-8")) > MAX_DOCUMENT_BYTES:
            raise DocumentValidationError("document_too_large")
        if document_format is DocumentFormat.JSON:
            try:
                json.loads(content)
            except json.JSONDecodeError as exc:
                raise DocumentValidationError("invalid_json") from exc

    def _read_artifact(self, root: Path, input_path: str) -> DocumentArtifact:
        path = self._target(root, input_path, allow_missing=False)
        try:
            raw, size = read_workspace_bytes(
                root, input_path, max_bytes=MAX_DOCUMENT_BYTES,
            )
            if size > MAX_DOCUMENT_BYTES or len(raw) > MAX_DOCUMENT_BYTES:
                raise DocumentValidationError("document_too_large")
            content = raw.decode("utf-8")
        except DocumentValidationError:
            raise
        except (OSError, UnicodeError, ValueError) as exc:
            raise DocumentValidationError("invalid_document_read") from exc
        document_format = self._format_for(path, None)
        self._validate_content(content, document_format)
        return DocumentArtifact(
            path=str(path.relative_to(root)),
            format=document_format,
            size_bytes=size,
            sha256=hashlib.sha256(content.encode("utf-8")).hexdigest(),
            content=content,
        )

    @staticmethod
    def _convert_content(source: DocumentArtifact, target: DocumentFormat) -> str:
        if source.format is target:
            return source.content
        if source.format is DocumentFormat.JSON:
            value = json.loads(source.content)
            if target in {DocumentFormat.TEXT, DocumentFormat.MARKDOWN}:
                return json.dumps(value, ensure_ascii=False, indent=2) + "\n"
        if target is DocumentFormat.JSON:
            return json.dumps({"text": source.content}, ensure_ascii=False, indent=2) + "\n"
        return source.content

    def _write_with_policy(
        self,
        *,
        root: Path,
        target: Path,
        content: str,
        document_format: DocumentFormat,
        operation: DocumentOperation,
        approved: bool | None,
        allow_overwrite: bool,
        source: DocumentArtifact | None = None,
    ) -> DocumentsResponse:
        relative = str(target.relative_to(root))
        try:
            overwritten = workspace_file_exists(root, relative)
        except (OSError, ValueError) as exc:
            raise DocumentValidationError("invalid_workspace_path") from exc
        if overwritten and not allow_overwrite:
            if approved is None:
                return self._pending(relative, operation)
            if approved is False:
                return self._denied(relative, operation, cancelled=True)
            raise DocumentValidationError("overwrite_not_allowed")
        captured: dict[str, DocumentArtifact] = {}

        def write_handler(request: Any) -> ToolResult:
            del request
            captured["artifact"] = self._write_artifact(
                target, root, content, document_format, allow_overwrite=allow_overwrite,
            )
            return ToolResult.success(
                "document_written",
                audit={"path": relative, "bytes": str(captured["artifact"].size_bytes)},
            )

        approval = (lambda _resolution: approved) if approved is not None else (lambda _resolution: None)
        outcome = PolicyToolExecutor(
            _production_mode_registry(),
            write_handler,
            approval=approval,
        ).execute(ModeId.DOCUMENTS, Capability.FILE_WRITE, {"target": relative})
        if outcome.state is CapabilityState.PENDING:
            return self._pending(relative, operation)
        if outcome.state is not CapabilityState.ALLOW:
            return self._denied(relative, operation, cancelled=approved is False)
        artifact = captured["artifact"]
        receipt = self._receipt(operation, artifact, source=source, overwritten=overwritten)
        return self._success(
            "Document created and verified by readback." if operation is DocumentOperation.CREATE else "Document converted and verified by readback.",
            artifact=artifact,
            receipt=receipt,
            changed_files=(relative,),
        )

    @staticmethod
    def _write_artifact(
        target: Path,
        root: Path,
        content: str,
        document_format: DocumentFormat,
        *,
        allow_overwrite: bool = False,
    ) -> DocumentArtifact:
        relative = target.relative_to(root).as_posix()
        try:
            readback_bytes = write_workspace_bytes(
                root,
                relative,
                content.encode("utf-8"),
                overwrite=allow_overwrite,
            )
        except FileExistsError as exc:
            raise DocumentValidationError("overwrite_not_allowed") from exc
        except (OSError, ValueError) as exc:
            raise DocumentValidationError("document_write_failed") from exc
        readback = readback_bytes.decode("utf-8")
        if readback != content:
            raise DocumentValidationError("document_readback_mismatch")
        return DocumentArtifact(
            path=relative,
            format=document_format,
            size_bytes=len(readback_bytes),
            sha256=hashlib.sha256(readback_bytes).hexdigest(),
            content=readback,
        )

    @staticmethod
    def _receipt(
        operation: DocumentOperation,
        artifact: DocumentArtifact,
        *,
        source: DocumentArtifact | None = None,
        overwritten: bool = False,
    ) -> str:
        payload: dict[str, Any] = {
            "artifact": "prism-documents-receipt-v1",
            "operation": operation.value,
            "output": artifact.metadata(),
            "verification": "verified",
            "overwritten": overwritten,
            "credentials_used": False,
            "external_mcp": False,
        }
        if source is not None:
            payload["input"] = source.metadata()
        return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))

    def _success(
        self,
        answer: str,
        *,
        artifact: DocumentArtifact | None,
        receipt: str,
        changed_files: tuple[str, ...] = (),
    ) -> DocumentsResponse:
        result = ModeResult(
            status=ResultStatus.SUCCESS,
            final_answer=answer,
            mode_id=ModeId.DOCUMENTS,
            mode_version=self.mode_version,
            changed_files=changed_files,
            verification_status="verified",
            receipt=receipt,
        )
        return DocumentsResponse(result=result, artifact=artifact)

    @staticmethod
    def _pending(relative: str, operation: DocumentOperation) -> DocumentsResponse:
        result = ModeResult(
            status=ResultStatus.PENDING_APPROVAL,
            final_answer=f"Document {operation.value} requires explicit file-write approval.",
            mode_id=ModeId.DOCUMENTS,
            mode_version="1.0.0",
            pending_approvals=(f"write:{relative}",),
            verification_status="not_run",
        )
        return DocumentsResponse(result=result)

    @staticmethod
    def _denied(relative: str, operation: DocumentOperation, *, cancelled: bool) -> DocumentsResponse:
        result = ModeResult(
            status=ResultStatus.FAILED,
            final_answer=f"Document {operation.value} was {'cancelled' if cancelled else 'denied'}.",
            mode_id=ModeId.DOCUMENTS,
            mode_version="1.0.0",
            errors=("cancelled" if cancelled else "write_denied",),
            verification_status="not_run",
        )
        return DocumentsResponse(result=result)


__all__ = [
    "DocumentArtifact",
    "DocumentConversionPreview",
    "DocumentFormat",
    "DocumentOperation",
    "DocumentValidationError",
    "DocumentsResponse",
    "DocumentsService",
    "MAX_DOCUMENT_BYTES",
]
