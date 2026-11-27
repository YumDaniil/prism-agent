"""The provider config payload and the model-selection RPC for the Flutter client.

`config.get key=provider` is the handshake the Flutter shell uses to paint its
model chip.  These tests pin the additive fields (model catalog + reasoning
level) and the honest empty catalog, plus the write path behind a chip pick.
"""

from __future__ import annotations

import yaml

import tui_gateway.server as server
from hermes_cli import models as hermes_models
from prism_cli.main import register_prism_gateway_handlers

register_prism_gateway_handlers(server)


def _config_provider() -> dict:
    return server._methods["config.get"]("rid-config", {"key": "provider"})["result"]


def _reset_cfg_cache() -> None:
    server._cfg_cache = None
    server._cfg_sig = None
    server._cfg_path = None


def test_provider_config_reports_model_catalog_and_reasoning_level(monkeypatch):
    monkeypatch.setattr(server, "_resolve_model", lambda: "test/model-a")
    monkeypatch.setattr(
        server,
        "_load_cfg",
        lambda: {
            "model": {"default": "test/model-a", "provider": "test"},
            "agent": {"reasoning_effort": "high"},
        },
    )
    monkeypatch.setattr(
        hermes_models,
        "list_available_providers",
        lambda: [{"id": "test", "label": "Test", "aliases": [], "authenticated": True}],
    )
    monkeypatch.setattr(
        hermes_models,
        "cached_provider_model_ids",
        lambda provider: ["model-a", "model-b"] if provider == "test" else [],
    )

    payload = _config_provider()

    assert payload["model"] == "test/model-a"
    assert payload["model_label"] == "test/model-a"
    assert payload["provider"] == "test"
    assert payload["reasoning_level"] == "high"
    assert payload["models"] == [
        {"id": "model-a", "label": "model-a"},
        {"id": "model-b", "label": "model-b"},
    ]
    assert payload["model_count"] == 2
    assert payload["providers"][0]["id"] == "test"


def test_provider_config_returns_empty_catalog_without_inventing_a_count(monkeypatch):
    monkeypatch.setattr(server, "_resolve_model", lambda: "test/model-a")
    monkeypatch.setattr(
        server,
        "_load_cfg",
        lambda: {"model": {"default": "test/model-a", "provider": "test"}},
    )
    monkeypatch.setattr(hermes_models, "list_available_providers", lambda: [])

    def unavailable(provider):
        raise RuntimeError("catalog endpoint is offline")

    monkeypatch.setattr(hermes_models, "cached_provider_model_ids", unavailable)

    payload = _config_provider()

    assert payload["model"] == "test/model-a"
    assert payload["models"] == []
    assert payload["model_count"] == 0
    assert payload["reasoning_level"] == "medium"


def test_provider_config_turns_a_missing_model_into_an_unknown_provider(monkeypatch):
    monkeypatch.setattr(server, "_resolve_model", lambda: "")
    monkeypatch.setattr(server, "_load_cfg", lambda: {})
    monkeypatch.setattr(hermes_models, "list_available_providers", lambda: [])
    monkeypatch.setattr(
        hermes_models,
        "cached_provider_model_ids",
        lambda provider: (_ for _ in ()).throw(AssertionError("must not probe unknown")),
    )

    payload = _config_provider()

    assert payload["provider"] == "unknown"
    assert payload["models"] == []
    assert payload["model_count"] == 0


def test_model_select_persists_the_choice_in_the_profile_config(tmp_path, monkeypatch):
    (tmp_path / "config.yaml").write_text(
        yaml.safe_dump({"model": {"default": "old/model", "provider": "old"}}),
        encoding="utf-8",
    )
    monkeypatch.setattr(server, "_hermes_home", tmp_path)
    _reset_cfg_cache()
    monkeypatch.setattr(
        hermes_models,
        "cached_provider_model_ids",
        lambda provider: ["model-b", "model-c"] if provider == "new" else [],
    )

    response = server._methods["prism.model.select"](
        "rid-select", {"provider": "new", "model": "model-b"}
    )

    result = response["result"]
    assert result["value"] == "model-b"
    assert result["model"] == "model-b"
    assert result["provider"] == "new"
    assert result["model_count"] == 2
    saved = yaml.safe_load((tmp_path / "config.yaml").read_text(encoding="utf-8"))
    assert saved["model"] == {"default": "model-b", "provider": "new"}


def test_model_select_refuses_a_model_outside_the_catalog(tmp_path, monkeypatch):
    (tmp_path / "config.yaml").write_text(
        yaml.safe_dump({"model": {"default": "old/model", "provider": "old"}}),
        encoding="utf-8",
    )
    monkeypatch.setattr(server, "_hermes_home", tmp_path)
    _reset_cfg_cache()
    monkeypatch.setattr(hermes_models, "cached_provider_model_ids", lambda provider: ["model-b"])

    response = server._methods["prism.model.select"](
        "rid-select", {"provider": "new", "model": "not-in-catalog"}
    )

    assert response["error"]["code"] == 4002
    saved = yaml.safe_load((tmp_path / "config.yaml").read_text(encoding="utf-8"))
    assert saved["model"] == {"default": "old/model", "provider": "old"}
