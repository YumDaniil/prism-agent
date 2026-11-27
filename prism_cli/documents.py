"""Local, provider-neutral Documents CLI."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any

from prism_core.documents import DocumentFormat, DocumentValidationError, DocumentsResponse, DocumentsService


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="prism documents", description="Approval-first local document artifacts.")
    root.add_argument("--output", choices=("json", "text"), default="json")
    actions = root.add_subparsers(dest="action", required=True)

    inspect = actions.add_parser("inspect", help="Read and validate one local document")
    inspect.add_argument("--workspace", required=True)
    inspect.add_argument("--input", required=True)

    create = actions.add_parser("create", help="Create one validated local document")
    create.add_argument("--workspace", required=True)
    create.add_argument("--output-path", required=True)
    create.add_argument("--content", required=True)
    create.add_argument("--format", choices=tuple(item.value for item in DocumentFormat))
    create.add_argument("--approve", action="store_true")

    convert = actions.add_parser("convert", help="Convert between supported local text formats")
    convert.add_argument("--workspace", required=True)
    convert.add_argument("--input", required=True)
    convert.add_argument("--output-path", required=True)
    convert.add_argument("--format", choices=tuple(item.value for item in DocumentFormat))
    convert.add_argument("--approve", action="store_true")
    return root


def _payload(response: DocumentsResponse, *, operation: str) -> dict[str, Any]:
    result = response.result
    payload: dict[str, Any] = {
        "mode": "documents",
        "operation": operation,
        "status": result.status.value,
        "result_status": result.status.value,
        "final_answer": result.final_answer,
        "changed_files": list(result.changed_files),
        "pending_approvals": list(result.pending_approvals),
        "errors": list(result.errors),
        "verification": result.verification_status,
        "receipt": json.loads(result.receipt) if result.receipt else None,
        "credentials_used": False,
        "external_mcp": False,
        "artifact": response.artifact.metadata() if response.artifact else None,
    }
    return payload


def _render(payload: dict[str, Any], output: str) -> None:
    if output == "json":
        print(json.dumps(payload, ensure_ascii=False, sort_keys=True))
        return
    print(f"status: {payload['status']}")
    print(f"operation: {payload['operation']}")
    print(f"verification: {payload['verification']}")
    print(f"changed_files: {', '.join(payload['changed_files']) or '-'}")
    print(f"pending_approvals: {', '.join(payload['pending_approvals']) or '-'}")
    print(f"answer: {payload['final_answer']}")


def _exit_code(status: str) -> int:
    return {
        "success": 0,
        "pending_approval": 3,
        "failed": 4,
        "not_verified": 4,
    }.get(status, 4)


def _home() -> Path:
    value = os.environ.get("PRISM_HOME", "").strip()
    if not value:
        raise ValueError("PRISM_HOME is required")
    home = Path(value).expanduser().resolve()
    home.mkdir(parents=True, exist_ok=True)
    return home


def run(argv: list[str]) -> int:
    args = parser().parse_args(argv)
    _home()
    service = DocumentsService()
    if args.action == "inspect":
        response = service.inspect(workspace=args.workspace, input_path=args.input)
    elif args.action == "create":
        response = service.create(
            workspace=args.workspace,
            output_path=args.output_path,
            content=args.content,
            document_format=args.format,
            approved=True if args.approve else None,
        )
    else:
        response = service.convert(
            workspace=args.workspace,
            input_path=args.input,
            output_path=args.output_path,
            document_format=args.format,
            approved=True if args.approve else None,
        )
    payload = _payload(response, operation=args.action)
    _render(payload, args.output)
    return _exit_code(payload["status"])


__all__ = ["parser", "run"]
