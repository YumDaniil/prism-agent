"""Slack platform without aiohttp: import must be clean, platform simply unavailable."""

import importlib
import sys
from pathlib import Path

import yaml


def test_adapter_imports_without_aiohttp(monkeypatch):
    """A missing aiohttp is an optional-dependency state, not a plugin load error."""
    for name in list(sys.modules):
        if name == "aiohttp" or name.startswith("plugins.platforms.slack"):
            monkeypatch.delitem(sys.modules, name, raising=False)
    monkeypatch.setitem(sys.modules, "aiohttp", None)

    adapter = importlib.import_module("plugins.platforms.slack.adapter")

    assert adapter.aiohttp is None
    assert adapter.SLACK_AVAILABLE is False
    assert adapter.slack_deps_present() is False


def test_plugin_declares_aiohttp_dependency():
    manifest_path = Path(__file__).resolve().parents[2] / "plugins/platforms/slack/plugin.yaml"
    manifest = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
    dependencies = manifest["python_dependencies"]
    assert any(dep.lower().startswith("aiohttp") for dep in dependencies)
    assert any(dep.lower().startswith("slack-bolt") for dep in dependencies)
