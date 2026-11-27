Checkpoint 2 receipt — bounded Automation executor

Status: SUCCESS

Scope

- Changed only Automation core and Automation tests.
- No UI, Research, Coder Max, Documents, TickTick, publish, push, external MCP, OpenRouter, or OpenCode Go work was performed.
- No live provider route was used. The executor is deterministic/local and policy-bound.

Implemented

- Normalized AutomationPlan steps with canonical workspace targets, typed capability, risk, preconditions, exact preview, timeout, and verification expectation.
- Added dry_run alias for preview. Preview returns the exact normalized action previews and performs no filesystem or command operation.
- ApprovalBinding remains exact to plan_hash, action_id, and action_hash, which includes action parameters and normalized metadata.
- File write, delete, and terminal execute remain behind the global Prism approval floor and the Automation mode policy.
- Read actions require explicit plan read_scope=True; otherwise they remain pending and do not execute.
- Local file read/write/delete and argv-only command execution are deterministic and bounded. Command stdout/stderr and exit code are captured in evidence; timeout is bounded per action to 0 < timeout_seconds <= 60.
- Workspace paths resolve against the canonical workspace root and reject absolute paths, traversal, NUL bytes, missing delete/read targets, and symlink escapes.
- Success is returned only after the action-specific verification expectation passes. Write verification performs a readback; delete verifies absence; commands require exit code 0.
- Successful receipts have deterministic canonical serialization and include plan hash, action ids, approval, verification, recovery, and evidence.

Verification and real exit codes

1. scripts/run_tests.sh tests/prism_core/test_automation_checkpoint2.py tests/prism_core/test_automation_checkpoint1.py tests/prism_core/test_automation_contracts.py
   Exit code: 0
   Result: 3 files, 21 tests passed, 0 failed.

2. scripts/run_tests.sh tests/prism_core/
   Exit code: 0
   Result: 24 files, 143 tests passed, 0 failed.

3. python -m compileall -q prism_core tests/prism_core
   Exit code: 0
   Result: bytecode compilation completed without errors.

Coverage added in tests/prism_core/test_automation_checkpoint2.py

- normalized plan metadata and exact preview
- preview/dry-run no mutation
- approved write with readback seam
- deterministic receipt
- denied write/delete/command paths
- approval mismatch after plan mutation
- workspace escape and malformed action rejection
- command timeout and captured failure
- explicit read scope
- no external write without approval

Known limitations

- Approval persistence and a user-facing Automation CLI are not part of this checkpoint; callers must supply the exact in-memory ApprovalBinding for each step.
- The local executor captures bounded text output in receipt evidence but does not persist receipts to a durable database.
- External adapters remain an explicit typed injection seam; no external adapter was configured or invoked here.
- Repository git status/diff could not be collected because macOS reported the Xcode license agreement blocker (exit code 69 for git invocation in this environment).
