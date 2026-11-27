"""Private-beta Prism entrypoint: apply app-owned config, then start the shared Gateway."""

from __future__ import annotations

import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Mapping, Sequence

from prism_cli.private_beta_providers import apply_private_beta_provider_overlay

FAILED_CLOSED_MESSAGE = "Prism private-beta runtime configuration failed closed."
FAILURE_REASON_TEMPLATE = "Reason: {reason}"
REDACTED_VALUE = "[REDACTED]"

# The app-owned runtime home (and therefore the journal directory) is described by
# the same environment variables the launcher sets for the private-beta bundle.
_RUNTIME_HOME_ENVIRONMENT_NAMES = (
    "PRISM_PRIVATE_BETA_RUNTIME_HOME",
    "PRISM_HOME",
    "HERMES_HOME",
)

_BEARER_PATTERN = re.compile(r"(?i)\b(?:bearer)(\s+)[^\s,;\"']+")
_KEY_PREFIX_PATTERN = re.compile(r"(?i)\b(?:sk|pk|rk)-[A-Za-z0-9._~+/=-]{4,}")
_LONG_TOKEN_PATTERN = re.compile(
    r"(?<![A-Za-z0-9._~+=_-])[A-Za-z0-9._~+=_-]{40,}(?![A-Za-z0-9._~+=_-])"
)


def redact_secrets(text: str) -> str:
    """Mask credentials in a failure description before it reaches stderr or the journal."""
    masked = _BEARER_PATTERN.sub(lambda match: f"Bearer{match.group(1)}{REDACTED_VALUE}", text)
    masked = _KEY_PREFIX_PATTERN.sub(REDACTED_VALUE, masked)
    masked = _LONG_TOKEN_PATTERN.sub(REDACTED_VALUE, masked)
    return masked


def describe_failure(error: BaseException) -> str:
    """Render ``TypeName: message`` with secrets masked; the type is always reported."""
    name = type(error).__name__
    detail = str(error).strip()
    return redact_secrets(f"{name}: {detail}" if detail else name)


def private_beta_log_path(environ: Mapping[str, str] | None = None) -> Path | None:
    """Return ``<runtime home>/logs/core.log``; ``None`` when no runtime home is known."""
    source = os.environ if environ is None else environ
    for name in _RUNTIME_HOME_ENVIRONMENT_NAMES:
        value = (source.get(name) or "").strip()
        if value:
            return Path(value).expanduser() / "logs" / "core.log"
    return None


def _append_core_log(lines: Sequence[str], environ: Mapping[str, str] | None = None) -> bool:
    """Append the failure lines to the Core journal in one atomic write.

    The app and the Python child share ``core.log``; opening with ``O_APPEND``
    and issuing a single ``write`` per record keeps a failure record from
    landing in the middle of a JSON frame another thread is emitting.
    """
    path = private_beta_log_path(environ)
    if path is None:
        return False
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
        payload = "".join(f"[{stamp}] {line}\n" for line in lines).encode("utf-8", "replace")
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        try:
            view = memoryview(payload)
            while view:
                written = os.write(descriptor, view)
                if written <= 0:
                    return False
                view = view[written:]
        finally:
            os.close(descriptor)
    except OSError:
        return False
    return True


def main() -> int:
    from prism_cli.journal import install_journal_streams

    # First, before any module captures sys.stdout (the stdio JSON transport
    # binds it at import): one atomic line writer for the shared Core journal.
    install_journal_streams()
    # Acquire before the provider overlay: two Cores must never race the same
    # config.json / private-beta-providers.json write. prism_cli.main reuses it.
    guard_home = (
        os.environ.get("PRISM_PRIVATE_BETA_RUNTIME_HOME")
        or os.environ.get("PRISM_HOME")
        or ""
    ).strip()
    if guard_home:
        from prism_cli.runtime_singleton import CoreAlreadyRunning, install_core_guard

        try:
            install_core_guard(guard_home)
        except CoreAlreadyRunning as error:
            print(str(error), file=sys.stderr, flush=True)
            return 75
        except OSError as error:
            print(f"Prism Core: cannot acquire the runtime lock: {error}", file=sys.stderr, flush=True)
            return 78
    try:
        apply_private_beta_provider_overlay()
    except Exception as error:
        lines = (
            FAILED_CLOSED_MESSAGE,
            FAILURE_REASON_TEMPLATE.format(reason=describe_failure(error)),
        )
        for line in lines:
            print(line, file=sys.stderr)
        _append_core_log(lines)
        return 78

    from prism_cli.main import main as prism_main

    result = prism_main()
    return int(result or 0)


if __name__ == "__main__":
    raise SystemExit(main())
