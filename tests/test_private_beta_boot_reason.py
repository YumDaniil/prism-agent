"""Failure reporting for the private-beta entrypoint (reason, masking, Core journal)."""

from __future__ import annotations

from pathlib import Path

import pytest

from prism_cli import private_beta_boot

RUNTIME_HOME_VARIABLES = (
    "PRISM_PRIVATE_BETA_RUNTIME_HOME",
    "PRISM_HOME",
    "HERMES_HOME",
)


@pytest.fixture(autouse=True)
def _isolate_runtime_environment(monkeypatch) -> None:
    """Keep every test away from the operator's real runtime home."""
    for name in RUNTIME_HOME_VARIABLES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.delenv("PRISM_PRIVATE_BETA_BUILD", raising=False)
    monkeypatch.delenv("PRISM_PRIVATE_BETA_PROVIDER_CONFIG", raising=False)


def _fail_with(monkeypatch, error: Exception) -> None:
    def _raise() -> None:
        raise error

    monkeypatch.setattr(private_beta_boot, "apply_private_beta_provider_overlay", _raise)


@pytest.mark.parametrize("prefix", ["sk", "pk", "rk"])
def test_masks_provider_key_prefixes(prefix: str) -> None:
    secret = f"{prefix}-proj-AbCdEf123456789"

    masked = private_beta_boot.redact_secrets(f"credential {secret} rejected")

    assert secret not in masked
    assert private_beta_boot.REDACTED_VALUE in masked


def test_masks_bearer_credentials() -> None:
    masked = private_beta_boot.redact_secrets("Authorization: Bearer abc123def456xyz")

    assert "abc123def456xyz" not in masked
    assert "Bearer [REDACTED]" in masked


def test_masks_tokens_of_forty_characters_or_more() -> None:
    long_token = "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8S9t0"

    masked = private_beta_boot.redact_secrets(f"token {long_token} leaked")

    assert len(long_token) == 40
    assert long_token not in masked
    assert masked == "token [REDACTED] leaked"


def test_keeps_short_text_readable() -> None:
    text = "Private-beta runtime flag is required (PRISM_PRIVATE_BETA_BUILD)."

    assert private_beta_boot.redact_secrets(text) == text


def test_describe_failure_reports_type_and_masks_secret() -> None:
    error = RuntimeError("request failed for sk-live-SECRETVALUE123 with token sk-ant-9999")

    described = private_beta_boot.describe_failure(error)

    assert described.startswith("RuntimeError: request failed")
    assert "sk-live-SECRETVALUE123" not in described
    assert "sk-ant-9999" not in described


def test_main_prints_the_failure_type_and_reason(monkeypatch, capsys) -> None:
    _fail_with(monkeypatch, RuntimeError("Private-beta runtime flag is required"))

    exit_code = private_beta_boot.main()

    stderr = capsys.readouterr().err
    assert exit_code == 78
    assert private_beta_boot.FAILED_CLOSED_MESSAGE in stderr
    assert "Reason: RuntimeError: Private-beta runtime flag is required" in stderr


def test_main_masks_a_secret_carried_by_the_failure(monkeypatch, capsys) -> None:
    _fail_with(
        monkeypatch,
        RuntimeError("bad credential sk-live-0123456789abcdef and Bearer tok-abcdef123456"),
    )

    private_beta_boot.main()

    stderr = capsys.readouterr().err
    assert "sk-live-0123456789abcdef" not in stderr
    assert "tok-abcdef123456" not in stderr
    assert private_beta_boot.REDACTED_VALUE in stderr


def test_main_writes_the_reason_to_the_core_journal(monkeypatch, tmp_path, capsys) -> None:
    runtime_home = tmp_path / "runtime-home"
    monkeypatch.setenv("PRISM_PRIVATE_BETA_RUNTIME_HOME", str(runtime_home))
    _fail_with(monkeypatch, ValueError("All private-beta runtime home paths must be set"))

    exit_code = private_beta_boot.main()

    journal = runtime_home / "logs" / "core.log"
    assert exit_code == 78
    assert journal.is_file()
    written = journal.read_text(encoding="utf-8")
    assert private_beta_boot.FAILED_CLOSED_MESSAGE in written
    assert "ValueError: All private-beta runtime home paths must be set" in written
    assert private_beta_boot.FAILED_CLOSED_MESSAGE in capsys.readouterr().err


def test_core_journal_masks_the_secret_it_records(monkeypatch, tmp_path) -> None:
    runtime_home = tmp_path / "runtime-home"
    monkeypatch.setenv("PRISM_HOME", str(runtime_home))
    monkeypatch.setenv("HERMES_HOME", str(runtime_home))
    _fail_with(monkeypatch, RuntimeError("provider key sk-live-abcdef0123456789 is invalid"))

    private_beta_boot.main()

    written = (runtime_home / "logs" / "core.log").read_text(encoding="utf-8")
    assert "sk-live-abcdef0123456789" not in written
    assert "[REDACTED]" in written


def test_main_reports_stderr_only_without_a_runtime_home(monkeypatch, tmp_path, capsys) -> None:
    monkeypatch.chdir(tmp_path)
    _fail_with(monkeypatch, RuntimeError("Private-beta runtime flag is required"))

    assert private_beta_boot.private_beta_log_path() is None
    assert private_beta_boot.main() == 78

    assert "Reason: RuntimeError: Private-beta runtime flag is required" in capsys.readouterr().err
    assert not (tmp_path / "logs").exists()


def test_the_real_overlay_failure_is_reported_with_its_reason(capsys) -> None:
    exit_code = private_beta_boot.main()

    stderr = capsys.readouterr().err
    assert exit_code == 78
    assert "Reason: RuntimeError: Private-beta runtime flag is required" in stderr


def test_journal_path_uses_the_runtime_home_variables() -> None:
    path = private_beta_boot.private_beta_log_path({"PRISM_HOME": "/tmp/prism-home"})

    assert path == Path("/tmp/prism-home/logs/core.log")
