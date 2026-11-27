# Prism identity and attribution — checkpoint 02

Status: provisional technical identity only.

## Identity decision

| Field | Provisional value | Collision/compatibility note |
|---|---|---|
| Distribution/package | `prism-agent` | Not published, reserved, or legally cleared; external collisions are known. |
| Import namespace | `prism_cli` | Only the launcher namespace is Prism-specific for now. |
| CLI | `prism` | Requires `PRISM_HOME`; it does not reuse the Hermes executable name. |
| Version | `0.1.0` | Prism version; output identifies the compatibility base as Hermes Agent `0.21.3`. |
| Runtime identity | `PRISM_HOME` | Prism-owned config/state/session/log/cache paths are selected by the prior checkpoint. |
| Process label | `prism` where supported | The core still contains Hermes technical names. |

The name Prism and the provisional package namespace have not undergone trademark,
registry, or namespace clearance. No legal conclusion is made.

## Attribution and licensing

Prism is an independent project based on Hermes Agent by Nous Research. Prism does
not claim to be an official Hermes or Nous Research product, and does not claim
affiliation, endorsement, or sponsorship. The complete root `LICENSE` is retained
verbatim, including `Copyright (c) 2025 Nous Research`, the copyright notice, and
the MIT permission notice. Full dependency and optional-component license
inventory remains incomplete and must be reviewed before redistribution.

## Deliberate migration limitation

Internal Hermes-compatible modules (`hermes_cli`, `hermes_constants`, `hermes_state`,
`agent`, and related imports) were not mechanically renamed. They are load-bearing
compatibility names; renaming them now would create import and plugin breakage risk.
Their presence is technical attribution/compatibility, not an official-project claim.
Some translated or optional upstream documentation may still contain original
Hermes instructions; the root README and this document are the authoritative Prism
identity documentation until those surfaces are migrated deliberately.

## Safe launch contract

```text
PRISM_HOME=/path/to/prism-home PYTHONPATH=/path/to/Prism python -m prism_cli.main --help
PRISM_HOME=/path/to/prism-home PYTHONPATH=/path/to/Prism python -m prism_cli.main --version
```

The launcher fails closed when `PRISM_HOME` is absent. Version output does not run
an update check or contact a provider. No provider turn, network dependency install,
publication, `git push`, domain creation, or package namespace reservation is part
of this checkpoint.
