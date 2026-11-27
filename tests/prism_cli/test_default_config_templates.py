"""Bundle config templates: private beta must seed the route the bundle actually enables."""

import importlib.util
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[2]
BUILD_BUNDLE = REPO / "apps/macos/build_bundle.py"


def _module():
    spec = importlib.util.spec_from_file_location("prism_build_bundle_for_test", BUILD_BUNDLE)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_private_beta_default_is_commandcode_route():
    module = _module()
    config = yaml.safe_load(module.PRIVATE_BETA_DEFAULT_CONFIG)
    assert config["model"] == {
        "provider": "commandcode",
        "default": "deepseek/deepseek-v4.1-flash",
        "api_mode": "chat_completions",
    }
    assert config["terminal"] == {"backend": "local", "cwd": "."}


def test_public_default_is_unchanged():
    module = _module()
    config = yaml.safe_load(module.DEFAULT_CONFIG)
    assert config["model"]["provider"] == "openai-codex"
    assert config["model"]["default"] == "gpt-6-luna"
