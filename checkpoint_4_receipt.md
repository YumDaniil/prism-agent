Checkpoint 4 receipt — Automation CLI/E2E and harmless live smoke

Status: VERIFIED

Scope
- Automation only. No UI, Research redesign, Coder Max, Documents, TickTick, publish, push, external MCP, OpenRouter, OpenCode Go, or --yolo.
- Upstream Hermes code was not modified.
- Source CLI entrypoint is `python -m prism_cli.main automation` and requires an explicit `PRISM_HOME`.

Implemented
- `prism_cli/automation.py`
  - Explicit subcommands: `plan`, `preview`, `pending`, `approve`, `execute`, `report`.
  - JSON is the safe default output; `--output text` is supported on every command.
  - `plan` normalizes and persists an exact plan artifact under `$PRISM_HOME/automation/plans/` and performs no workspace action.
  - `preview` and `pending` never execute actions. `pending` exposes plan hash, action hash, action id, and exact preview.
  - `approve` requires explicit action ids and an explicit `approve` or `deny` decision.
  - `execute` requires a separate approval artifact whose plan hash matches exactly; it rejects unknown action ids and denied decisions.
  - No implicit execution, external write, or hidden approval exists.
  - Receipts/reports are written only after the explicit execute command under `$PRISM_HOME/automation/receipts/`.
  - Metadata is explicit and secret-free: route, tool_calls, changed_files, credentials_used, and external_mcp.
  - Exit codes: 0 success, 2 invalid CLI/plan/artifact, 3 pending approval, 4 denied/failed/not verified, 5 partial, 130 cancelled.
- `prism_cli/main.py`
  - Dispatches the technical `automation` entrypoint before the Hermes-compatible command path.
- `tests/prism_core/test_automation_cli_checkpoint4.py`
  - Covers JSON/text output, invalid plan, denied approval, exact approved execution, receipt/report, CLI failure and verification-failure paths, timeout, cancellation, partial execution, source CLI from outside checkout, and two isolated PRISM_HOME homes.

Verification commands and exact results
1. `./scripts/run_tests.sh tests/prism_core/test_automation_cli_checkpoint4.py -q`
   Exit code: 0
   Result: 5 passed, 0 failed.
2. `./scripts/run_tests.sh tests/prism_core/test_automation_cli_checkpoint4.py tests/prism_core/test_checkpoint3_automation.py tests/prism_core/test_automation_checkpoint2.py tests/prism_core/test_automation_contracts.py tests/prism_core/test_automation_checkpoint1.py -q`
   Exit code: 0
   Result: 39 passed, 0 failed.
3. `./scripts/run_tests.sh tests/prism_core/ -q`
   Exit code: 0
   Result: 26 files, 161 tests passed, 0 failed.
4. `python -m compileall -q prism_cli prism_core tests/prism_core/test_automation_cli_checkpoint4.py`
   Exit code: 0.
5. Import coverage exercised by the targeted and full `tests/prism_core/` runs; no import failures.
6. Secret scan over the modified CLI, test, and dispatch files using credential-shaped patterns (`sk-*`, API-key/password/token assignments).
   Result: 0 matches.

Harmless live provider smoke — separate from offline fixture evidence
- Path: existing Prism Hermes-compatible `HermesModelGateway` / `HermesRuntimeExecutionBackend` path, not the offline Automation runner.
- Route: `openai-codex/gpt-5.6-luna`.
- Request: no-tool Automation-mode request asking for the literal `LIVE_SMOKE_OK`.
- Status: success; response was `LIVE_SMOKE_OK`.
- Tool calls: []
- Changed files: []
- Profile files changed: []
- `credentials_used`: true (configured provider credential was consumed; no credential value was recorded).
- `external_mcp`: false.
- Workspace was a disposable temporary directory; no browser, MCP, connector, or write-capable toolset was enabled.

Environment note
- The standard test runner and compile step emit the pre-existing macOS Xcode license warning during setup. It did not alter the recorded exit codes.
- Git status/diff remains unavailable in this environment because every git invocation is blocked by the unresolved Xcode license agreement (exit code 69). No commit, push, or publication was attempted.
