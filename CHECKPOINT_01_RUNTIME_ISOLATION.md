# Checkpoint 01 — runtime isolation

Verdict: PASS WITH NOTES for runtime isolation foundation.

Scope completed:

- Added `prism_paths.py` as a stdlib-only centralized Prism path layer.
- `PRISM_HOME` is required by the Prism path API and has no silent fallback to `~/.hermes`.
- Existing Hermes-compatible consumers resolve their home through the explicit Prism namespace when `PRISM_HOME` is set; the process-local compatibility bridge keeps direct legacy `HERMES_HOME` reads on the same root.
- No agent-loop, mode, Plan, recovery, branding, package publication, external MCP, or credential migration changes were made.

Runtime mapping:

- config: `$PRISM_HOME/config.yaml`
- secrets: `$PRISM_HOME/.env`
- state: `$PRISM_HOME/state.db`
- sessions: `$PRISM_HOME/sessions/`
- logs: `$PRISM_HOME/logs/`
- memory: `$PRISM_HOME/memories/`
- skills: `$PRISM_HOME/skills/`
- plugins: `$PRISM_HOME/plugins/`
- MCP: `mcp_servers` in `$PRISM_HOME/config.yaml`, with Prism-owned MCP data rooted at `$PRISM_HOME/mcp/`
- auth: `$PRISM_HOME/auth.json`
- cache: `$PRISM_HOME/cache/`

Commands and actual results:

- `python -m py_compile prism_paths.py hermes_constants.py scripts/check_prism_runtime_isolation.py` — exit 0.
- `PYTHONPATH=. PYTHONNOUSERSITE=1 python scripts/check_prism_runtime_isolation.py` — exit 0.
  - two temporary Prism homes: help exit codes A=0, B=0;
  - `--version` exit code 0;
  - both homes produced the same isolated file set: `SOUL.md`, `logs/agent.log`, `logs/errors.log`;
  - Hermes state-bearing paths unchanged: `True`;
  - missing `PRISM_HOME` fails closed in the path API.
- `scripts/run_tests.sh --help` — exit 1.
  - exact blocker: `no virtualenv with pytest found ...`;
  - the Hermes venv was skipped because pytest is absent;
  - no pytest test result is claimed.
- `git status --short --branch` — exit 69.
  - exact blocker: Xcode license agreements are not accepted;
  - Git clean/dirty state is not asserted.
- Control-file byte comparisons against `/Users/YumDaniil/.hermes/hermes-agent` — exit 0 for every compared file: `LICENSE`, `README.md`, `pyproject.toml`, `run_agent.py`, `agent/conversation_loop.py`, `agent/turn_context.py`, `tools/registry.py`, `tools/approval.py`, `hermes_state.py`.

Upstream safety:

- Upstream was read-only and no command targeted it for modification.
- No secrets, auth stores, state databases, transcripts, logs, or personal memory were copied.

Known limitations:

- Git status/diff remains unverified because of the existing Xcode license blocker.
- Pytest-dependent behavioral tests remain unexecuted because pytest is unavailable.
- The existing Hermes-compatible auth filename remains `auth.json`; the new namespace is provided by `PRISM_HOME`, not by copying or migrating credentials.
