Checkpoint 3 receipt — verification, cancellation, retry, and recovery

Status: VERIFIED

Scope
- Changes are limited to the Prism checkout and the stage 10 artifact receipt.
- No upstream/UI/Research/Coder Max/Documents/TickTick changes.
- No OpenRouter, OpenCode Go, external MCP, publication, push, or --yolo.
- Runtime route remains openai-codex/gpt-5.6-luna where the existing CLI route is used; checkpoint 3 executor is provider-neutral and offline/local.

Implemented
- prism_core/automation.py
  - Verification mismatches remain NOT_VERIFIED and cannot create a success receipt.
  - Local file writes/deletes capture reversible state and verify rollback by readback.
  - Rollback reports rolled_back or failed; unsupported rollback is never reported as success.
  - Partial results expose completed, skipped, failed, rollback, rollback-failed, and remaining action ids.
  - threading.Event cancellation stops future actions, suppresses retry, terminates running commands, and emits a cancelled receipt.
  - SIGINT/SIGTERM-compatible cancellation is covered at the runner boundary; the CLI help source was smoke-checked without enabling unsafe modes.
  - Retry is bounded and only occurs when an adapter explicitly returns retry_safe.
  - Command execution has bounded timeout and records nonzero exit as FAILED.
  - No state file is created; execution remains mode-local and receipt evidence is sanitized to action evidence only.
- tests/prism_core/test_checkpoint3_automation.py
  - 13 deterministic tests covering verification mismatch, changed file, nonzero command, rollback success/failure, partial reporting, event cancellation, subprocess cancellation, timeout, idempotent retry, cancellation during retry, signal cancellation, no-success-after-cancel, state cleanup, and two-home isolation.

Verification commands and exact exit codes
1. ./scripts/run_tests.sh tests/prism_core/test_checkpoint3_automation.py -q
   Exit code: 0
   Result: 12 passed, 0 failed.
2. ./scripts/run_tests.sh tests/prism_core/test_checkpoint3_automation.py tests/prism_core/test_automation_checkpoint2.py tests/prism_core/test_automation_contracts.py -q
   Exit code: 0
   Result: 33 passed, 0 failed.
3. python -m compileall -q prism_core tests/prism_core/test_checkpoint3_automation.py
   Exit code: 0.
4. PRISM_HOME=/tmp/prism-checkpoint3-help python -m prism_cli.main --help >/tmp/prism-checkpoint3-help.txt && grep -q 'Prism Agent' /tmp/prism-checkpoint3-help.txt
   Exit code: 0.
   Result: source CLI help rendered and predicate matched.

Receipt state
- verified: targeted tests, regression tests, compile, and CLI help.
- not_verified: none.
- partial: none in the implementation result paths; partial execution is represented and tested.
- failed: failure/timeout/nonzero/verification-mismatch paths are represented and tested as non-success.
- cancelled: cancellation paths are represented with a cancellation receipt and no success status.
- rolled_back: successful local rollback is represented and readback-verified.

Known environment note
- The normal runner prints the pre-existing macOS Xcode license warning during setup. It did not change the recorded exit codes; all listed verification commands returned 0.
