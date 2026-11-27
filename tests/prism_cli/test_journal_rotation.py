"""Bounded Core journal: rotate oversized logs and keep only the last N archives."""

from __future__ import annotations

from pathlib import Path

import pytest

from prism_cli.journal import DEFAULT_CORE_LOG_BACKUPS, rotate_journal


def _journal(tmp_path: Path, size: int = 0) -> Path:
    path = tmp_path / "core.log"
    path.write_text("x" * size, encoding="utf-8")
    return path


def test_oversized_journal_rotates_and_keeps_requested_backups(tmp_path):
    path = _journal(tmp_path, 2048)
    (tmp_path / "core.log.1").write_text("one", encoding="utf-8")
    (tmp_path / "core.log.2").write_text("two", encoding="utf-8")
    (tmp_path / "core.log.3").write_text("three", encoding="utf-8")

    touched = rotate_journal(path, max_bytes=1024, backups=3)

    assert touched
    assert not path.exists()
    assert (tmp_path / "core.log.1").read_text(encoding="utf-8") == "x" * 2048
    assert (tmp_path / "core.log.2").read_text(encoding="utf-8") == "one"
    assert (tmp_path / "core.log.3").read_text(encoding="utf-8") == "two"
    assert not (tmp_path / "core.log.4").exists()


def test_journal_under_limit_is_left_alone(tmp_path):
    path = _journal(tmp_path, 128)
    assert rotate_journal(path, max_bytes=1024, backups=3) == []
    assert path.read_text(encoding="utf-8") == "x" * 128


def test_zero_backups_disables_rotation(tmp_path):
    path = _journal(tmp_path, 4096)
    assert rotate_journal(path, max_bytes=1024, backups=0) == []
    assert path.exists()


def test_missing_file_is_a_noop(tmp_path):
    assert rotate_journal(tmp_path / "core.log", max_bytes=1, backups=1) == []


def test_symlink_is_not_rotated(tmp_path):
    target = tmp_path / "real.log"
    target.write_text("payload", encoding="utf-8")
    link = tmp_path / "core.log"
    try:
        link.symlink_to(target)
    except OSError:
        pytest.skip("symlinks unavailable")
    assert rotate_journal(link, max_bytes=1, backups=1) == []
    assert target.read_text(encoding="utf-8") == "payload"


def test_default_backup_count_is_bounded():
    assert 1 <= DEFAULT_CORE_LOG_BACKUPS <= 10
