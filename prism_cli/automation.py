"""Technical, approval-first CLI for the Prism Automation mode."""
from __future__ import annotations

import json
import os
import signal
import sys
import threading
from pathlib import Path
from typing import Any, Mapping, cast

from prism_core.automation import (
    AutomationPlan,
    AutomationResult,
    AutomationRunner,
)


def parser():
    import argparse

    root = argparse.ArgumentParser(prog="prism automation", description="Approval-first local Automation contract.")
    root.add_argument("--output", choices=("json", "text"), default="json", help="Output format")
    actions = root.add_subparsers(dest="action", required=True)

    plan = actions.add_parser("plan", help="Create and persist a read-only normalized plan")
    plan.add_argument("--workspace", required=True)
    plan.add_argument("--request", required=True)
    source = plan.add_mutually_exclusive_group(required=True)
    source.add_argument("--action-json", help="One JSON action object")
    source.add_argument("--action-file", help="JSON file containing one action or an action list")
    plan.add_argument("--read-scope", action="store_true")
    plan.add_argument("--output", choices=("json", "text"), default="json")

    for name, help_text in (("preview", "Preview a plan without executing it"), ("pending", "Show exact pending approvals")):
        command = actions.add_parser(name, help=help_text)
        command.add_argument("--plan-file", required=True)
        command.add_argument("--output", choices=("json", "text"), default="json")

    approve = actions.add_parser("approve", help="Record an explicit approve or deny decision")
    approve.add_argument("--plan-file", required=True)
    approve.add_argument("--action-id", action="append", required=True)
    approve.add_argument("--decision", choices=("approve", "deny"), required=True)
    approve.add_argument("--output", choices=("json", "text"), default="json")

    execute = actions.add_parser("execute", help="Execute only an exact approved plan")
    execute.add_argument("--plan-file", required=True)
    execute.add_argument("--approval-file", required=True)
    execute.add_argument("--cancel", action="store_true")
    execute.add_argument("--retry-attempts", type=int, default=0)
    execute.add_argument("--rollback", action="store_true")
    execute.add_argument("--output", choices=("json", "text"), default="json")

    report = actions.add_parser("report", help="Render a previously recorded receipt/report")
    report.add_argument("--receipt-file", required=True)
    report.add_argument("--output", choices=("json", "text"), default="json")
    return root


def _home() -> Path:
    value = os.environ.get("PRISM_HOME", "").strip()
    if not value:
        raise ValueError("PRISM_HOME is required")
    home = Path(value).expanduser().resolve()
    home.mkdir(parents=True, exist_ok=True)
    return home


def _json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, sort_keys=True, indent=2) + "\n", encoding="utf-8")


def _read(path: str | Path) -> dict[str, Any]:
    try:
        value = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"invalid JSON artifact: {path}") from exc
    if not isinstance(value, dict):
        raise ValueError("artifact root must be an object")
    return value


def _plan_payload(plan: AutomationPlan, request: str) -> dict[str, Any]:
    return {
        "artifact": "prism-automation-plan-v1",
        "request": request,
        "owner": plan.owner,
        "workspace": plan.workspace,
        "read_scope": plan.read_scope,
        "plan_hash": plan.plan_hash,
        "snapshot": plan.snapshot,
        "actions": [action.canonical() for action in plan.actions],
    }


def _load_plan(path: str | Path) -> tuple[AutomationPlan, dict[str, Any]]:
    payload = _read(path)
    if payload.get("artifact") != "prism-automation-plan-v1":
        raise ValueError("unsupported or invalid automation plan")
    plan = AutomationPlan.create(
        owner=str(payload.get("owner", "")),
        workspace=str(payload.get("workspace", "")),
        actions=payload.get("actions", []),
        read_scope=bool(payload.get("read_scope", False)),
    )
    if payload.get("plan_hash") != plan.plan_hash:
        raise ValueError("plan hash does not match plan contents")
    return plan, payload


def _result_payload(result: AutomationResult, *, route: str = "offline-local") -> dict[str, Any]:
    receipt = result.receipt
    return {
        "status": result.automation_status.value,
        "result_status": result.status.value,
        "plan_hash": result.plan_hash,
        "approval": result.approval.value,
        "verification": result.verification.value,
        "recovery": result.recovery.value,
        "executed_action_ids": list(result.executed_action_ids),
        "pending_action_ids": list(result.pending_action_ids),
        "completed_action_ids": list(result.completed_action_ids),
        "skipped_action_ids": list(result.skipped_action_ids),
        "failed_action_ids": list(result.failed_action_ids),
        "remaining_action_ids": list(result.remaining_action_ids),
        "evidence": list(result.evidence),
        "receipt": receipt.canonical() if receipt else None,
        "route": route,
        "tool_calls": [],
        "changed_files": list(result.executed_action_ids),
        "credentials_used": False,
        "external_mcp": False,
    }


def _render(payload: dict[str, Any], output: str) -> None:
    if output == "json":
        print(json.dumps(payload, sort_keys=True))
        return
    for key, value in payload.items():
        if isinstance(value, list):
            value = ", ".join(str(item) for item in value) or "-"
        print(f"{key}: {value}")


def _exit_code(status: str) -> int:
    return {"success": 0, "preview": 3, "pending_approval": 3, "cancelled": 130, "partial": 5,
            "failed": 4, "not_verified": 4, "denied": 4}.get(status, 4)


def _run_plan(args, home: Path) -> tuple[dict[str, Any], int]:
    try:
        raw = _read(args.action_file) if args.action_file else json.loads(args.action_json)
        if isinstance(raw, dict):
            actions = cast(list[Mapping[str, Any]], [raw])
        elif isinstance(raw, list) and all(isinstance(item, dict) for item in raw):
            actions = cast(list[Mapping[str, Any]], raw)
        else:
            raise ValueError("action JSON must be an object or list of objects")
        plan = AutomationPlan.create(owner="prism-cli", workspace=args.workspace, actions=actions, read_scope=args.read_scope)
    except (ValueError, TypeError, OSError) as exc:
        raise ValueError(f"invalid plan: {exc}") from exc
    payload = _plan_payload(plan, args.request)
    path = home / "automation" / "plans" / f"{plan.plan_hash}.json"
    _json(path, payload)
    payload.update({"status": "planned", "approval_required": any(action.kind.value != "file_read" for action in plan.actions), "plan_file": str(path)})
    return payload, 0


def _run_preview(args, *, pending_only: bool) -> tuple[dict[str, Any], int]:
    plan, _ = _load_plan(args.plan_file)
    result = AutomationRunner().preview(plan)
    if pending_only:
        pending = [{"action_id": action.id, "plan_hash": plan.plan_hash, "action_hash": action.action_hash,
                    "preview": dict(action.preview)} for action in plan.actions if action.id in result.pending_action_ids]
        payload = {"status": "pending_approval" if pending else "ready", "plan_hash": plan.plan_hash, "pending": pending,
                   "credentials_used": False, "external_mcp": False}
    else:
        payload = _result_payload(result)
        payload["preview"] = [dict(item) for item in result.preview]
    return payload, _exit_code(payload["status"])


def _run_approve(args, home: Path) -> tuple[dict[str, Any], int]:
    plan, _ = _load_plan(args.plan_file)
    known = {action.id: action for action in plan.actions}
    if any(action_id not in known for action_id in args.action_id):
        raise ValueError("approval action id is not in the exact plan")
    decisions = {action_id: args.decision for action_id in args.action_id}
    path = home / "automation" / "approvals" / f"{plan.plan_hash}.json"
    _json(path, {"artifact": "prism-automation-approval-v1", "plan_hash": plan.plan_hash, "decisions": decisions})
    payload = {"status": "approved" if args.decision == "approve" else "denied", "plan_hash": plan.plan_hash,
               "action_ids": list(args.action_id), "approval_file": str(path), "credentials_used": False, "external_mcp": False}
    return payload, 0 if args.decision == "approve" else 3


def _run_execute(args, home: Path) -> tuple[dict[str, Any], int]:
    plan, _ = _load_plan(args.plan_file)
    approval = _read(args.approval_file)
    if approval.get("artifact") != "prism-automation-approval-v1" or approval.get("plan_hash") != plan.plan_hash:
        raise ValueError("approval is not bound to the exact plan")
    decisions = approval.get("decisions")
    if not isinstance(decisions, dict):
        raise ValueError("invalid approval decisions")
    plan_action_ids = {action.id for action in plan.actions}
    if not set(decisions).issubset(plan_action_ids):
        raise ValueError("approval contains an action outside the exact plan")
    if any(value != "approve" for value in decisions.values()):
        payload = {"status": "denied", "result_status": "failed", "plan_hash": plan.plan_hash, "approval": "denied",
                   "verification": "not_run", "recovery": "not_needed", "executed_action_ids": [],
                   "pending_action_ids": [], "completed_action_ids": [], "skipped_action_ids": [action.id for action in plan.actions],
                   "failed_action_ids": [], "remaining_action_ids": [action.id for action in plan.actions], "evidence": [],
                   "receipt": None, "route": "offline-local", "tool_calls": [], "changed_files": [],
                   "credentials_used": False, "external_mcp": False}
        return payload, 4
    approvals = {action.id: plan.approval_binding(action.id) for action in plan.actions if decisions.get(action.id) == "approve"}
    cancellation = threading.Event()
    previous = {}
    def cancel(_signum, _frame):
        cancellation.set()
    for signum in (signal.SIGINT, signal.SIGTERM):
        previous[signum] = signal.getsignal(signum)
        signal.signal(signum, cancel)
    try:
        result = AutomationRunner().execute(plan, approvals=approvals, cancel=args.cancel, cancellation=cancellation,
                                            retry_attempts=args.retry_attempts, rollback=args.rollback)
    finally:
        for signum, handler in previous.items():
            signal.signal(signum, handler)
    payload = _result_payload(result)
    report_path = home / "automation" / "receipts" / f"{plan.plan_hash}.json"
    payload["receipt_file"] = str(report_path)
    _json(report_path, payload)
    return payload, _exit_code(payload["status"])


def run(argv: list[str]) -> int:
    args = parser().parse_args(argv)
    home = _home()
    if args.action == "plan":
        payload, code = _run_plan(args, home)
    elif args.action == "preview":
        payload, code = _run_preview(args, pending_only=False)
    elif args.action == "pending":
        payload, code = _run_preview(args, pending_only=True)
    elif args.action == "approve":
        payload, code = _run_approve(args, home)
    elif args.action == "execute":
        payload, code = _run_execute(args, home)
    else:
        payload = _read(args.receipt_file)
        code = _exit_code(str(payload.get("status", "failed")))
    _render(payload, args.output)
    return code


__all__ = ["run"]
