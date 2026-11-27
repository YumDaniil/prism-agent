# Prism runtime isolation

Prism uses the explicit `PRISM_HOME` environment variable as its mutable runtime root. The native macOS app defaults to `~/Library/Application Support/Prism Agent/Runtime`; an explicit `PRISM_HOME` overrides that location. Keep this root outside `~/.hermes`: inherited auth resolution can treat a runtime nested under `~/.hermes` as a profile and consult the global `~/.hermes/auth.json` fallback. With an external root, Prism authentication resolves to `$PRISM_HOME/auth.json` without that global fallback.

The existing Hermes-compatible path consumers are redirected through `hermes_constants.get_hermes_home()` when `PRISM_HOME` is set. A compatibility bridge mirrors the value to `HERMES_HOME` inside the Prism process because a small number of legacy subprocess/plugin consumers read that variable directly. If both variables are supplied, `PRISM_HOME` wins.

Path mapping:

| Resource | Prism path |
|---|---|
| configuration | `$PRISM_HOME/config.yaml` |
| secrets only | `$PRISM_HOME/.env` |
| session state database | `$PRISM_HOME/state.db` |
| session transcripts/routing | `$PRISM_HOME/sessions/` |
| logs | `$PRISM_HOME/logs/` |
| built-in memory | `$PRISM_HOME/memories/` |
| user skills | `$PRISM_HOME/skills/` |
| user plugins | `$PRISM_HOME/plugins/` |
| MCP configuration/registry namespace | `$PRISM_HOME/config.yaml` (`mcp_servers`) plus `$PRISM_HOME/mcp/` for Prism-owned MCP data |
| authentication | `$PRISM_HOME/auth.json` |
| caches | `$PRISM_HOME/cache/` |

Bundled source skills and plugins remain read-only code under the Prism checkout. User-installed skills and plugins are resolved under the runtime home above. No credentials, auth stores, state databases, transcripts, logs, or personal memory are copied from Hermes.

This checkpoint only establishes runtime path isolation. It does not add Prism modes, a new agent loop, a Plan/recovery framework, branding, or package publication.
