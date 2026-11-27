"""Prism runtime namespace.

This module is deliberately stdlib-only.  The executable sets ``PRISM_HOME``
for a run; all mutable Prism data then lives below that directory.  Hermes
compatibility code may continue to call its existing home helpers, but those
helpers are redirected to this namespace when ``PRISM_HOME`` is present.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


PRISM_HOME_ENV = "PRISM_HOME"


def get_prism_home() -> Path:
    """Return the explicitly configured Prism runtime root.

    Prism intentionally has no silent fallback to ``~/.hermes``.  A missing
    value is an execution/configuration error rather than a cross-product
    state leak.
    """
    value = os.environ.get(PRISM_HOME_ENV, "").strip()
    if not value:
        raise RuntimeError("PRISM_HOME must be set for Prism runtime commands")
    return Path(value).expanduser()


@dataclass(frozen=True)
class PrismPaths:
    """Central mapping for Prism's mutable runtime namespace."""

    root: Path

    @property
    def config(self) -> Path:
        return self.root / "config.yaml"

    @property
    def env(self) -> Path:
        return self.root / ".env"

    @property
    def state_db(self) -> Path:
        return self.root / "state.db"

    @property
    def sessions(self) -> Path:
        return self.root / "sessions"

    @property
    def logs(self) -> Path:
        return self.root / "logs"

    @property
    def memory(self) -> Path:
        # Hermes' built-in memory implementation calls this directory
        # ``memories``; preserve that consumer-facing contract.
        return self.root / "memories"

    @property
    def skills(self) -> Path:
        return self.root / "skills"

    @property
    def plugins(self) -> Path:
        return self.root / "plugins"

    @property
    def mcp(self) -> Path:
        return self.root / "mcp"

    @property
    def auth(self) -> Path:
        # Hermes-compatible auth consumers use a single JSON store at the
        # runtime root; the root is still Prism-owned when PRISM_HOME is set.
        return self.root / "auth.json"

    @property
    def cache(self) -> Path:
        return self.root / "cache"


def get_prism_paths() -> PrismPaths:
    """Resolve all Prism runtime paths at call time."""
    return PrismPaths(get_prism_home())