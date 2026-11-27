from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def invoke(home: Path, *args: str, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["PRISM_HOME"] = str(home)
    env["PYTHONPATH"] = str(ROOT)
    return subprocess.run(
        [sys.executable, "-m", "prism_cli.main", "automation", *args],
        cwd=cwd or ROOT,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )


def write_action(target: str = "note.txt", content: str = "hello", action_id: str = "write") -> str:
    return json.dumps({
        "id": action_id,
        "kind": "file_write",
        "target": target,
        "content": content,
        "capability": "file_write",
    })


def create_plan(home: Path, workspace: Path, action_json: str) -> dict:
    result = invoke(home, "plan", "--workspace", str(workspace), "--request", "test", "--action-json", action_json)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def approve(home: Path, plan: dict, *action_ids: str) -> str:
    result = invoke(home, "approve", "--plan-file", plan["plan_file"], *sum((["--action-id", item] for item in action_ids), []), "--decision", "approve")
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)["approval_file"]


def test_help_and_plan_preview_are_safe_and_support_json_and_text(tmp_path: Path):
    home = tmp_path / "home"
    help_result = invoke(home, "--help")
    assert help_result.returncode == 0
    assert all(word in help_result.stdout for word in ("plan", "preview", "pending", "approve", "execute", "report"))

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    planned = invoke(home, "plan", "--workspace", str(workspace), "--request", "write a note", "--action-json", write_action(), "--output", "json")
    assert planned.returncode == 0, planned.stderr
    plan = json.loads(planned.stdout)
    plan_file = Path(plan["plan_file"])
    assert plan["status"] == "planned"
    assert plan["approval_required"] is True
    assert not (workspace / "note.txt").exists()

    preview = invoke(home, "preview", "--plan-file", str(plan_file), "--output", "text")
    assert preview.returncode == 3
    assert "pending_approval" in preview.stdout
    assert not (workspace / "note.txt").exists()


def test_pending_is_exact_and_denied_approval_cannot_execute(tmp_path: Path):
    home = tmp_path / "home"
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    planned = create_plan(home, workspace, write_action())
    plan_file = Path(planned["plan_file"])

    pending = invoke(home, "pending", "--plan-file", str(plan_file), "--output", "json")
    assert pending.returncode == 3
    pending_data = json.loads(pending.stdout)
    assert pending_data["pending"][0]["action_id"] == "write"
    assert pending_data["pending"][0]["plan_hash"] == planned["plan_hash"]

    denied = invoke(home, "approve", "--plan-file", str(plan_file), "--action-id", "unknown", "--decision", "deny")
    assert denied.returncode == 2
    assert not (workspace / "note.txt").exists()


def test_exact_approved_plan_executes_and_returns_receipt_report(tmp_path: Path):
    home = tmp_path / "home"
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    planned = create_plan(home, workspace, write_action())
    approval_file = approve(home, planned, "write")

    executed = invoke(home, "execute", "--plan-file", planned["plan_file"], "--approval-file", approval_file, "--output", "json")
    assert executed.returncode == 0, executed.stderr
    receipt = json.loads(executed.stdout)
    assert receipt["status"] == "success"
    assert receipt["verification"] == "verified"
    assert receipt["credentials_used"] is False
    assert receipt["external_mcp"] is False
    assert (workspace / "note.txt").read_text() == "hello"

    report = invoke(home, "report", "--receipt-file", receipt["receipt_file"], "--output", "text")
    assert report.returncode == 0
    assert "success" in report.stdout


def test_invalid_plan_verification_timeout_cancellation_and_partial_are_non_success(tmp_path: Path):
    home = tmp_path / "home"
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    invalid = invoke(home, "plan", "--workspace", str(workspace), "--request", "bad", "--action-json", "{}")
    assert invalid.returncode == 2

    bad_action = json.dumps({"id": "run", "kind": "command", "target": "python", "command": [sys.executable, "-c", "raise SystemExit(4)"], "capability": "terminal_execute"})
    failed_plan = create_plan(home, workspace, bad_action)
    failed = invoke(home, "execute", "--plan-file", failed_plan["plan_file"], "--approval-file", approve(home, failed_plan, "run"), "--output", "json")
    assert failed.returncode == 4
    assert json.loads(failed.stdout)["status"] == "failed"

    timeout_action = json.dumps({"id": "sleep", "kind": "command", "target": "python", "command": [sys.executable, "-c", "import time; time.sleep(1)"], "timeout_seconds": 0.01, "capability": "terminal_execute"})
    timeout_plan = create_plan(home, workspace, timeout_action)
    timeout = invoke(home, "execute", "--plan-file", timeout_plan["plan_file"], "--approval-file", approve(home, timeout_plan, "sleep"), "--output", "json")
    assert timeout.returncode == 4
    assert "timeout" in json.loads(timeout.stdout)["evidence"]

    cancelled_plan = create_plan(home, workspace, write_action("cancelled.txt"))
    cancelled = invoke(home, "execute", "--plan-file", cancelled_plan["plan_file"], "--approval-file", approve(home, cancelled_plan, "write"), "--cancel", "--output", "json")
    assert cancelled.returncode == 130
    assert json.loads(cancelled.stdout)["status"] == "cancelled"
    assert not (workspace / "cancelled.txt").exists()

    second = json.dumps([json.loads(write_action()), json.loads(write_action("second.txt", "two", "second"))])
    partial_plan = create_plan(home, workspace, second)
    partial = invoke(home, "execute", "--plan-file", partial_plan["plan_file"], "--approval-file", approve(home, partial_plan, "write"), "--output", "json")
    partial_data = json.loads(partial.stdout)
    assert partial.returncode == 3
    assert partial_data["executed_action_ids"] == ["write"]
    assert partial_data["remaining_action_ids"] == ["second"]


def test_two_homes_and_source_cli_outside_checkout_are_isolated(tmp_path: Path):
    home_a, home_b = tmp_path / "a", tmp_path / "b"
    workspace_a, workspace_b = tmp_path / "wa", tmp_path / "wb"
    workspace_a.mkdir(); workspace_b.mkdir()
    for home, workspace in ((home_a, workspace_a), (home_b, workspace_b)):
        result = invoke(home, "plan", "--workspace", str(workspace), "--request", "write", "--action-json", write_action(), cwd=tmp_path)
        assert result.returncode == 0, result.stderr
    assert sorted(p.name for p in (home_a / "automation" / "plans").iterdir())
    assert sorted(p.name for p in (home_b / "automation" / "plans").iterdir())
    assert not (home_a / "automation" / "plans").samefile(home_b / "automation" / "plans")
    assert not (ROOT / "automation").exists()
