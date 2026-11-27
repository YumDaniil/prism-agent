"""Wiring coverage for the Prism chat-memory provider in the beta bundle config."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import yaml

from prism_cli.config_migration import enable_prism_chat_memory

REPO = Path(__file__).resolve().parents[2]
BUILD_BUNDLE = REPO / "apps" / "macos" / "build_bundle.py"
PROVIDER = "prism-chat-memory"


def _bundle_builder():
    spec = importlib.util.spec_from_file_location(
        "prism_build_bundle_chat_memory", BUILD_BUNDLE
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_private_beta_default_config_enables_prism_chat_memory():
    config = yaml.safe_load(_bundle_builder().PRIVATE_BETA_DEFAULT_CONFIG)

    assert config["memory"]["provider"] == PROVIDER
    assert config["memory"]["nudge_interval"] == 10


def test_public_default_config_does_not_enable_prism_chat_memory():
    module = _bundle_builder()

    assert PROVIDER not in module.DEFAULT_CONFIG
    config = yaml.safe_load(module.DEFAULT_CONFIG)
    assert (config.get("memory") or {}).get("provider") != PROVIDER


def test_migration_adds_provider_to_empty_config(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text("", encoding="utf-8")

    assert enable_prism_chat_memory(path) is True
    assert yaml.safe_load(path.read_text(encoding="utf-8"))["memory"]["provider"] == PROVIDER


def test_migration_does_not_overwrite_another_provider(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text(
        "memory:\n  provider: honcho\n  nudge_interval: 3\n", encoding="utf-8"
    )
    before = path.read_text(encoding="utf-8")

    assert enable_prism_chat_memory(path) is False
    assert path.read_text(encoding="utf-8") == before


def test_migration_is_idempotent(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text("model:\n  provider: commandcode\n", encoding="utf-8")

    assert enable_prism_chat_memory(path) is True
    after_first = path.read_text(encoding="utf-8")
    assert enable_prism_chat_memory(path) is False
    assert path.read_text(encoding="utf-8") == after_first

    payload = yaml.safe_load(after_first)
    assert payload["memory"]["provider"] == PROVIDER
    assert payload["model"]["provider"] == "commandcode"


def test_migration_fills_existing_memory_block_without_losing_keys(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text("memory:\n  nudge_interval: 4\n  # keep this note\n", encoding="utf-8")

    assert enable_prism_chat_memory(path) is True
    payload = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert payload["memory"]["provider"] == PROVIDER
    assert payload["memory"]["nudge_interval"] == 4
    assert "# keep this note" in path.read_text(encoding="utf-8")


def test_migration_ignores_broken_yaml(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text("memory: [unclosed\n", encoding="utf-8")
    before = path.read_text(encoding="utf-8")

    assert enable_prism_chat_memory(path) is False
    assert path.read_text(encoding="utf-8") == before


def test_migration_ignores_missing_file(tmp_path):
    assert enable_prism_chat_memory(tmp_path / "absent.yaml") is False
