"""One coherent provider+model route behind the Flutter settings and header.

The regression these tests pin: a saved CommandCode key used to leave the
``model:`` block on the previous provider, so the header, composer and settings
kept painting ``zai``. Saving a key now activates the provider, and every
surface reads the same ``prism.route.get`` answer.
"""

from __future__ import annotations

import yaml

import tui_gateway.server as server
from hermes_cli import models as hermes_models
from prism_cli.main import register_prism_gateway_handlers

register_prism_gateway_handlers(server)

COMMANDCODE_KEY = "COMMANDCODE_API_KEY"
ZAI_KEYS = ("GLM_API_KEY", "ZAI_API_KEY", "Z_AI_API_KEY")
COMMANDCODE_MODELS = ["deepseek/deepseek-v4.1-flash", "deepseek/deepseek-v4-pro"]
ZAI_MODELS = ["glm-5.2", "glm-5.3"]


def _reset_cfg_cache() -> None:
    server._cfg_cache = None
    server._cfg_sig = None
    server._cfg_path = None


def _use_profile(tmp_path, monkeypatch, config: dict | None = None) -> None:
    (tmp_path / "config.yaml").write_text(yaml.safe_dump(config or {}), encoding="utf-8")
    monkeypatch.setattr(server, "_hermes_home", tmp_path)
    _reset_cfg_cache()


def _providers(monkeypatch, *, zai: bool, commandcode: bool, catalog=None) -> None:
    rows = [
        {"id": "zai", "label": "Z.AI / GLM", "authenticated": zai},
        {"id": "commandcode", "label": "CommandCode", "authenticated": commandcode},
    ]
    monkeypatch.setattr(hermes_models, "list_available_providers", lambda: rows)
    monkeypatch.setattr("hermes_cli.config.load_env", lambda: {})
    monkeypatch.setattr("hermes_cli.config.is_managed", lambda: False)
    for name in (*ZAI_KEYS, COMMANDCODE_KEY):
        monkeypatch.delenv(name, raising=False)
    if zai:
        monkeypatch.setenv("ZAI_API_KEY", "[REDACTED]")
    if commandcode:
        monkeypatch.setenv(COMMANDCODE_KEY, "[REDACTED]")

    ids = catalog or {
        "zai": ZAI_MODELS,
        "commandcode": COMMANDCODE_MODELS,
    }

    def model_ids(provider, force_refresh=False):
        return list(ids.get(provider, []))

    monkeypatch.setattr(hermes_models, "cached_provider_model_ids", model_ids)


def _route() -> dict:
    return server._methods["prism.route.get"]("rid-route", {})["result"]


def test_save_key_activates_the_provider_and_writes_one_pair(tmp_path, monkeypatch):
    _use_profile(tmp_path, monkeypatch, {
        "model": {"default": "glm-5.2", "provider": "zai"},
    })
    _providers(monkeypatch, zai=True, commandcode=False)

    response = server._methods["prism.provider.save_key"](
        "rid-key",
        {
            "provider": "commandcode",
            "api_key": "[REDACTED]",
            "activate": True,
        },
    )

    result = response["result"]
    assert result["saved"] is True
    assert result["route"]["provider"] == "commandcode"
    assert result["route"]["model"] == COMMANDCODE_MODELS[0]
    assert result["route"]["source"] == "selected"
    saved = yaml.safe_load((tmp_path / "config.yaml").read_text(encoding="utf-8"))
    assert saved["model"] == {
        "default": COMMANDCODE_MODELS[0],
        "provider": "commandcode",
    }
    assert saved["prism"]["route"]["provider"] == "commandcode"
    assert saved["prism"]["route"]["model"] == COMMANDCODE_MODELS[0]


def test_model_select_does_not_reset_the_provider(tmp_path, monkeypatch):
    _use_profile(tmp_path, monkeypatch, {
        "model": {"default": "glm-5.2", "provider": "zai"},
    })
    _providers(monkeypatch, zai=True, commandcode=True)

    response = server._methods["prism.model.select"](
        "rid-select", {"provider": "commandcode", "model": COMMANDCODE_MODELS[1]}
    )

    result = response["result"]
    assert result["provider"] == "commandcode"
    assert result["model"] == COMMANDCODE_MODELS[1]
    assert _route()["provider"] == "commandcode"
    assert _route()["model"] == COMMANDCODE_MODELS[1]
    saved = yaml.safe_load((tmp_path / "config.yaml").read_text(encoding="utf-8"))
    assert saved["model"]["provider"] == "commandcode"
    assert saved["model"]["default"] == COMMANDCODE_MODELS[1]


def test_restart_restores_the_persisted_pair(tmp_path, monkeypatch):
    _use_profile(tmp_path, monkeypatch, {
        "model": {"default": "glm-5.2", "provider": "zai"},
        "prism": {"route": {"provider": "commandcode", "model": COMMANDCODE_MODELS[0]}},
    })
    _providers(monkeypatch, zai=True, commandcode=True)

    # A fresh process: no in-memory cache from the write.
    _reset_cfg_cache()
    route = _route()

    assert route["provider"] == "commandcode"
    assert route["model"] == COMMANDCODE_MODELS[0]
    assert route["source"] == "selected"


def test_two_keys_prioritise_the_last_explicit_selection(tmp_path, monkeypatch):
    _use_profile(tmp_path, monkeypatch, {
        "model": {"default": "glm-5.2", "provider": "zai"},
        "prism": {"route": {"provider": "commandcode", "model": COMMANDCODE_MODELS[0]}},
    })
    _providers(monkeypatch, zai=True, commandcode=True)

    assert _route()["provider"] == "commandcode"

    server._methods["prism.model.select"](
        "rid-select", {"provider": "zai", "model": "glm-5.3"}
    )
    assert _route()["provider"] == "zai"
    assert _route()["model"] == "glm-5.3"


def test_a_keyless_pin_does_not_shadow_the_keyed_provider(tmp_path, monkeypatch):
    # This is the complaint's shape: config still points at zai, but only the
    # CommandCode key exists.
    _use_profile(tmp_path, monkeypatch, {
        "model": {"default": "glm-5.2", "provider": "zai"},
    })
    _providers(monkeypatch, zai=False, commandcode=True)

    route = _route()
    assert route["provider"] == "commandcode"
    assert route["authenticated"] is True
    assert route["source"] == "credential"


def test_route_get_and_config_get_report_the_same_pair(tmp_path, monkeypatch):
    _use_profile(tmp_path, monkeypatch, {
        "model": {"default": "glm-5.2", "provider": "zai"},
        "prism": {"route": {"provider": "commandcode", "model": COMMANDCODE_MODELS[0]}},
    })
    _providers(monkeypatch, zai=True, commandcode=True)

    route = _route()
    config = server._methods["config.get"]("rid-config", {"key": "provider"})["result"]
    settings = server._methods["prism.settings.get"]("rid-settings", {})["result"]

    assert (config["provider"], config["model"]) == (route["provider"], route["model"])
    assert settings["current"] == {
        "provider": route["provider"],
        "model": route["model"],
        "reasoning_level": route["reasoning_level"],
    }
    assert settings["route"]["provider"] == route["provider"]
    assert config["route"]["model"] == route["model"]


def test_execution_selection_is_exactly_the_displayed_route(tmp_path, monkeypatch):
    _use_profile(tmp_path, monkeypatch, {
        "prism": {"route": {"provider": "commandcode", "model": COMMANDCODE_MODELS[0]}},
    })
    _providers(monkeypatch, zai=False, commandcode=True)

    route = _route()
    selection = server._prism_execution_selection(route)

    assert selection == {"provider": route["provider"], "model": route["model"]}


class _Profile:
    base_url = "https://example.invalid/v1"
    models_url = ""
    auth_type = "api_key"

    def __init__(self, models):
        self._models = models

    def fetch_models(self, *, api_key=None, base_url=None, timeout=8.0):
        return self._models


def test_provider_check_uses_a_real_catalog_probe(tmp_path, monkeypatch):
    _use_profile(tmp_path, monkeypatch, {})
    _providers(monkeypatch, zai=False, commandcode=True)
    monkeypatch.setattr(server, "_prism_provider_can_check", lambda provider: True)
    monkeypatch.setattr("providers.get_provider_profile", lambda provider: _Profile(COMMANDCODE_MODELS))

    ok = server._methods["prism.provider.check"](
        "rid-check", {"provider": "commandcode"}
    )["result"]
    assert ok["status"] == "ok"
    assert ok["models"] == len(COMMANDCODE_MODELS)

    monkeypatch.setattr("providers.get_provider_profile", lambda provider: _Profile(None))
    failed = server._methods["prism.provider.check"](
        "rid-check", {"provider": "commandcode"}
    )["result"]
    assert failed["status"] == "unreachable"


def test_provider_check_is_honest_without_a_key_or_a_probe(tmp_path, monkeypatch):
    _use_profile(tmp_path, monkeypatch, {})
    _providers(monkeypatch, zai=False, commandcode=False)

    no_key = server._methods["prism.provider.check"](
        "rid-check", {"provider": "commandcode"}
    )["result"]
    assert no_key["status"] in {"no_key", "unsupported"}

    monkeypatch.setattr(server, "_prism_provider_can_check", lambda provider: False)
    unsupported = server._methods["prism.provider.check"](
        "rid-check", {"provider": "commandcode", "api_key": "[REDACTED]"}
    )["result"]
    assert unsupported["status"] == "unsupported"
