"""Prism-local document inspection, creation, and conversion tools."""

from __future__ import annotations

import json
import logging
from typing import Any

from prism_core.contracts import ResultStatus
from prism_core.documents import DocumentValidationError, DocumentsResponse, DocumentsService
from tools.prism_workspace import workspace_scope_root
from tools.registry import registry

logger = logging.getLogger(__name__)


def request_prism_file_mutation_approval(*args: Any, **kwargs: Any) -> str | None:
    """Resolve the shared one-time Prism approval helper only when a write is requested."""
    from tools.prism_local_tools import request_prism_file_mutation_approval as request

    return request(*args, **kwargs)


def _is_prism_session() -> bool:
    try:
        from gateway.session_context import get_session_env

        return get_session_env("HERMES_SESSION_PLATFORM", "").strip().lower() == "prism"
    except Exception:
        return False


def _json(payload: dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False)


def _error(message: str, *, status: str = "failed") -> str:
    return _json({"success": False, "status": status, "error": message})


def _response_payload(response: DocumentsResponse, *, include_content: bool = False) -> str:
    result = response.result
    payload: dict[str, Any] = {
        "success": result.status is ResultStatus.SUCCESS,
        "status": result.status.value,
        "answer": result.final_answer,
        "verification_status": result.verification_status,
    }
    if response.artifact is not None:
        payload["artifact"] = response.artifact.metadata()
        if include_content:
            try:
                from agent.redact import redact_sensitive_text

                payload["content"] = redact_sensitive_text(
                    response.artifact.content, force=True, file_read=True, secret_file=True
                )
            except Exception:
                return _error("document_content_redaction_unavailable")
    if result.changed_files:
        payload["changed_files"] = list(result.changed_files)
    if result.pending_approvals:
        payload["pending_approvals"] = list(result.pending_approvals)
    if result.errors:
        payload["errors"] = list(result.errors)
    if result.receipt is not None:
        payload["receipt"] = result.receipt
    return _json(payload)


def _require_workspace(task_id: str):
    root = workspace_scope_root(task_id)
    if root is None:
        raise PermissionError("Select a Prism workspace folder before using document tools")
    return root


def _request_write_approval(path: str, *, task_id: str, preview: str) -> str | None:
    if not _is_prism_session():
        return "BLOCKED: document writes are available only through a Prism approval session"
    try:
        return request_prism_file_mutation_approval(
            "write_file", [path], task_id=task_id, preview=preview
        )
    except Exception:
        return "BLOCKED: Prism could not complete the document approval request; no file was changed"


def document_inspect_tool(path: str, *, task_id: str = "default") -> str:
    """Inspect a validated UTF-8 text, Markdown, or JSON document in the selected workspace."""
    try:
        root = _require_workspace(task_id)
        response = DocumentsService().inspect(workspace=root, input_path=path)
        return _response_payload(response, include_content=True)
    except DocumentValidationError as exc:
        return _error(str(exc))
    except (OSError, PermissionError, ValueError) as exc:
        return _error(str(exc))
    except Exception as exc:  # noqa: BLE001
        logger.warning("Prism document inspection failed (%s)", type(exc).__name__)
        return _error("document_inspection_failed")


def document_create_tool(
    output_path: str,
    content: str,
    *,
    document_format: str | None = None,
    task_id: str = "default",
) -> str:
    """Create or replace a validated local document after an exact one-time approval."""
    service = DocumentsService()
    try:
        root = _require_workspace(task_id)
        pending = service.create(
            workspace=root,
            output_path=output_path,
            content=content,
            document_format=document_format,
        )
        if pending.status is not ResultStatus.PENDING_APPROVAL:
            return _response_payload(pending)
        blocked = _request_write_approval(output_path, task_id=task_id, preview=content)
        if blocked:
            return _error(blocked, status="blocked")
        result = service.create(
            workspace=root,
            output_path=output_path,
            content=content,
            document_format=document_format,
            approved=True,
        )
        return _response_payload(result)
    except DocumentValidationError as exc:
        return _error(str(exc))
    except (OSError, PermissionError, ValueError) as exc:
        return _error(str(exc))
    except Exception as exc:  # noqa: BLE001
        logger.warning("Prism document creation failed (%s)", type(exc).__name__)
        return _error("document_creation_failed")


def document_convert_tool(
    input_path: str,
    output_path: str,
    *,
    document_format: str | None = None,
    task_id: str = "default",
) -> str:
    """Convert a supported local document after approval of the exact validated output."""
    service = DocumentsService()
    try:
        root = _require_workspace(task_id)
        preview = service.preview_convert(
            workspace=root,
            input_path=input_path,
            output_path=output_path,
            document_format=document_format,
        )
        pending = service.convert(
            workspace=root,
            input_path=input_path,
            output_path=output_path,
            document_format=document_format,
            expected_input_sha256=preview.source.sha256,
        )
        if pending.status is not ResultStatus.PENDING_APPROVAL:
            return _response_payload(pending)
        blocked = _request_write_approval(
            output_path,
            task_id=task_id,
            preview=(
                f"Convert {input_path} to {preview.output_path} "
                f"({preview.document_format.value}):\n\n{preview.content}"
            ),
        )
        if blocked:
            return _error(blocked, status="blocked")
        result = service.convert(
            workspace=root,
            input_path=input_path,
            output_path=output_path,
            document_format=document_format,
            approved=True,
            expected_input_sha256=preview.source.sha256,
        )
        return _response_payload(result)
    except DocumentValidationError as exc:
        return _error(str(exc))
    except (OSError, PermissionError, ValueError) as exc:
        return _error(str(exc))
    except Exception as exc:  # noqa: BLE001
        logger.warning("Prism document conversion failed (%s)", type(exc).__name__)
        return _error("document_conversion_failed")


def _handle_document_inspect(args: dict[str, Any], **kwargs: Any) -> str:
    return document_inspect_tool(args.get("path", ""), task_id=kwargs.get("task_id") or "default")


def _handle_document_create(args: dict[str, Any], **kwargs: Any) -> str:
    return document_create_tool(
        args.get("output_path", ""),
        args.get("content", ""),
        document_format=args.get("format"),
        task_id=kwargs.get("task_id") or "default",
    )


def _handle_document_convert(args: dict[str, Any], **kwargs: Any) -> str:
    return document_convert_tool(
        args.get("input_path", ""),
        args.get("output_path", ""),
        document_format=args.get("format"),
        task_id=kwargs.get("task_id") or "default",
    )


registry.register(
    name="document_inspect",
    toolset="prism_documents_read",
    schema={
        "name": "document_inspect",
        "description": "Read and validate a UTF-8 text, Markdown, or JSON file inside the explicitly selected Prism workspace. Credential-like values are redacted from returned content.",
        "parameters": {
            "type": "object",
            "properties": {"path": {"type": "string", "description": "Relative document path under the selected workspace."}},
            "required": ["path"],
        },
    },
    handler=_handle_document_inspect,
    emoji="📄",
)
registry.register(
    name="document_create",
    toolset="prism_documents_write",
    schema={
        "name": "document_create",
        "description": "Create or replace a UTF-8 text, Markdown, or valid JSON document inside the selected workspace. Shows a redacted content preview and requires one-time Prism approval; output is read back and verified.",
        "parameters": {
            "type": "object",
            "properties": {
                "output_path": {"type": "string", "description": "Relative output path under the selected workspace."},
                "content": {"type": "string", "description": "Document content; JSON documents must parse successfully."},
                "format": {"type": "string", "enum": ["text", "markdown", "json"]},
            },
            "required": ["output_path", "content"],
        },
    },
    handler=_handle_document_create,
    emoji="📝",
)
registry.register(
    name="document_convert",
    toolset="prism_documents_write",
    schema={
        "name": "document_convert",
        "description": "Convert a supported text, Markdown, or JSON document to a distinct output file inside the selected workspace. Requires one-time approval of the exact validated output and verifies the source has not changed since preview.",
        "parameters": {
            "type": "object",
            "properties": {
                "input_path": {"type": "string", "description": "Relative input path under the selected workspace."},
                "output_path": {"type": "string", "description": "Relative output path under the selected workspace."},
                "format": {"type": "string", "enum": ["text", "markdown", "json"]},
            },
            "required": ["input_path", "output_path"],
        },
    },
    handler=_handle_document_convert,
    emoji="🔄",
)
