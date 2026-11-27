"""Route chain between a saved key, ``prism.settings.get`` and the catalog.

Stabilization №8. The complaint: after saving a CommandCode key the UI kept
painting ``zai`` / ``z-ai/glm-5.3`` and the key looked lost after a models
refresh. These tests pin the whole core chain:

* ``prism.provider.save_key {activate: true}`` → the very next
  ``prism.settings.get`` reports that provider, its key and its model;
* a catalog refresh cannot roll the route back to the previous default;
* a provider without a key is never reported as an authenticated route;
* switching between two keyed providers keeps both credentials;
* a catalog outage keeps the route, the key AND the already pinned model.
"""

from __future__ import annotations

import os

import pytest
import yaml

import tui_gateway.server as server
from hermes_cli import models as hermes_models
from prism_cli.main import register_prism_gateway_handlers

register_prism_gateway_handlers(server)

COMMANDCODE_KEY = "COMMANDCODE_API_KEY"
ZAI_KEY = "ZAI_API_KEY"
CREDENTIAL_VARS = ("GLM_API_KEY", ZAI_KEY, "Z_AI_API_KEY", COMMANDCODE_KEY)
COMMANDCODE_MODELS = ["deepseek/deepseek-v4.1-flash", "deepseek/deepseek-v4-pro"]
ZAI_MODELS = ["glm-5.2", "glm-5.3"]
ROUTE_ENV = ("PRISM_MODEL_PROVIDER", "PRISM_MODEL_NAME", "PRISM_PRIVATE_BETA_ACTIVE_PROVIDER")


@pytest.fixture(autouse=True)
def _restore_route_environment():
    """`_prism_apply_runtime_route` writes os.environ directly; restore it."""
    before = {name: os.environ.get(name) for name in ROUTE_ENV}
    yield
    for name, value in before.items():
        if value is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = value


def _reset_cfg_cache() -> None:
    server._cfg_cache = None
    server._cfg_sig = None
    server._cfg_path = None


def _use_profile(tmp_path, monkeypatch, config: dict | None = None) -> None:
    (tmp_path / "config.yaml").write_text(yaml.safe_dump(config or {}), encoding="utf-8")
    monkeypatch.setattr(server, "_hermes_home", tmp_path)
    for name in (*CREDENTIAL_VARS, *ROUTE_ENV):
        monkeypatch.delenv(name, raising=False)
    _reset_cfg_cache()


class _Catalog:
    """A switchable provider catalog: healthy, empty or raising."""

    def __init__(self) -> None:
        self.mode = "healthy"

    def ids(self, provider: str) -> list[str]:
        if self.mode == "down":
            raise RuntimeError("catalog endpoint is down")
        if self.mode == "empty":
            return []
        return list(COMMANDCODE_MODELS if provider == "commandcode" else ZAI_MODELS)


def _install_providers(monkeypatch, catalog: _Catalog, *, known=("zai", "commandcode")) -> None:
    """Real credential lookup + a scripted model catalog.

    Rows are derived from the same env/.env read the handler uses, so a saved
    key becomes visible exactly as it does in production.
    """
    labels = {"zai": "Z.AI / GLM", "commandcode": "CommandCode"}
    envs = {"zai": ZAI_KEY, "commandcode": COMMANDCODE_KEY}

    def rows():
        from hermes_cli.config import load_env

        disk = load_env()
        return [
            {
                "id": provider,
                "label": labels[provider],
                "authenticated": bool(
                    (os.environ.get(envs[provider]) or disk.get(envs[provider]) or "").strip()
                ),
            }
            for provider in known
        ]

    monkeypatch.setattr(hermes_models, "list_available_providers", rows)
    monkeypatch.setattr("hermes_cli.config.is_managed", lambda: False)
    monkeypatch.setattr(
        hermes_models,
        "cached_provider_model_ids",
        lambda provider, force_refresh=False: catalog.ids(provider),
    )

    import prism_cli.private_beta_providers as private_beta

    monkeypatch.setattr(private_beta, "private_beta_direct_model_catalog", lambda provider: [])


def _settings() -> dict:
    return server._methods["prism.settings.get"]("rid-settings", {})["result"]


def _route() -> dict:
    return server._methods["prism.route.get"]("rid-route", {})["result"]


def _save_key(provider: str, key: str, **extra) -> dict:
    params = {"provider": provider, "api_key": key, "activate": True, **extra}
    return server._methods["prism.provider.save_key"]("rid-save", params)["result"]


def _catalog(refresh: bool = True) -> dict:
    return server._methods["prism.model.catalog"]("rid-catalog", {"refresh": refresh})["result"]


def test_saved_key_is_the_next_settings_answer_and_survives_a_refresh(tmp_path, monkeypatch):
    _use_profile(tmp_path, monkeypatch, {"model": {"default": "glm-5.3", "provider": "zai"}})
    catalog = _Catalog()
    _install_providers(monkeypatch, catalog)

    saved = _save_key("commandcode", "cc-key-12345678")
    assert saved["saved"] is True
    assert saved["route"]["provider"] == "commandcode"
    assert saved["route"]["model"] == COMMANDCODE_MODELS[0]
    assert saved["route"]["authenticated"] is True

    # The very next settings answer, with no other call in between.
    settings = _settings()
    assert settings["route"]["provider"] == "commandcode"
    assert settings["route"]["model"] == COMMANDCODE_MODELS[0]
    assert settings["route"]["authenticated"] is True
    assert settings["route"]["key_hint"] == saved["route"]["key_hint"]
    assert settings["current"] == {
        "provider": "commandcode",
        "model": COMMANDCODE_MODELS[0],
        "reasoning_level": settings["route"]["reasoning_level"],
    }
    row = next(item for item in settings["providers"] if item["id"] == "commandcode")
    assert row["authenticated"] is True
    assert row["key_hint"] == settings["route"]["key_hint"]

    # One config write carries both the runtime knobs and Prism's own pair.
    saved_cfg = yaml.safe_load((tmp_path / "config.yaml").read_text(encoding="utf-8"))
    assert saved_cfg["model"] == {
        "default": COMMANDCODE_MODELS[0],
        "provider": "commandcode",
    }
    assert saved_cfg["prism"]["route"]["provider"] == "commandcode"
    assert saved_cfg["prism"]["route"]["model"] == COMMANDCODE_MODELS[0]

    # A models refresh answers the same route: no rollback to the old default.
    refreshed = _catalog(refresh=True)
    assert refreshed["route"]["provider"] == "commandcode"
    assert refreshed["route"]["model"] == COMMANDCODE_MODELS[0]
    assert refreshed["route"]["authenticated"] is True
    assert refreshed["route"]["key_hint"] == saved["route"]["key_hint"]

    after = _settings()
    assert after["route"]["provider"] == "commandcode"
    assert after["route"]["model"] == COMMANDCODE_MODELS[0]
    assert after["route"]["authenticated"] is True
    assert after["current"]["provider"] == "commandcode"

    about = server._methods["prism.about.get"]("rid-about", {})["result"]
    assert about["provider"] == "commandcode"
    assert about["model"] == COMMANDCODE_MODELS[0]


def test_provider_without_a_key_is_never_a_live_route(tmp_path, monkeypatch):
    _use_profile(tmp_path, monkeypatch, {"model": {"default": "glm-5.3", "provider": "zai"}})
    catalog = _Catalog()
    _install_providers(monkeypatch, catalog)

    settings = _settings()
    route = settings["route"]

    # The configured default may stay visible for context, but only as an
    # explicitly unauthenticated pair — never as something a turn can use.
    assert route["provider"] in {"", "zai"}
    assert route["authenticated"] is False
    assert route["authenticated_reported"] is True
    assert route["key_hint"] == ""
    assert settings["current"]["provider"] in {"", "zai"}
    assert all(not row["authenticated"] for row in settings["providers"])
    assert server._prism_execution_selection(route) is None

    refreshed = _catalog(refresh=True)
    assert refreshed["route"]["authenticated"] is False
    assert refreshed["route"]["key_hint"] == ""
    assert server._prism_execution_selection(refreshed["route"]) is None


def test_switching_between_two_keys_keeps_both_credentials(tmp_path, monkeypatch):
    _use_profile(tmp_path, monkeypatch, {"model": {"default": "glm-5.3", "provider": "zai"}})
    catalog = _Catalog()
    _install_providers(monkeypatch, catalog)

    first = _save_key("commandcode", "cc-key-12345678")
    assert first["route"]["provider"] == "commandcode"
    cc_hint = first["route"]["key_hint"]

    second = _save_key("zai", "zai-key-abcdefgh")
    assert second["route"]["provider"] == "zai"
    assert second["route"]["model"] == ZAI_MODELS[0]
    assert second["route"]["authenticated"] is True

    switched = _settings()
    rows = {row["id"]: row for row in switched["providers"]}
    assert switched["route"]["provider"] == "zai"
    assert rows["zai"]["authenticated"] is True
    assert rows["commandcode"]["authenticated"] is True
    assert rows["commandcode"]["key_hint"] == cc_hint

    # The first credential is still on disk, not just in the process env.
    from hermes_cli.config import load_env

    disk = load_env()
    assert disk.get(COMMANDCODE_KEY) == "cc-key-12345678"
    # zai's registry entry names GLM_API_KEY first; either spelling is the same
    # credential slot.
    assert (disk.get("GLM_API_KEY") or disk.get(ZAI_KEY)) == "zai-key-abcdefgh"

    # And the reverse switch lands on the first provider with its own model.
    back = _save_key("commandcode", "cc-key-12345678")
    assert back["route"]["provider"] == "commandcode"
    assert back["route"]["model"] == COMMANDCODE_MODELS[0]
    assert back["route"]["key_hint"] == cc_hint

    final = _settings()
    final_rows = {row["id"]: row for row in final["providers"]}
    assert final["route"]["provider"] == "commandcode"
    assert final_rows["zai"]["authenticated"] is True
    assert final_rows["commandcode"]["authenticated"] is True


def test_a_catalog_outage_keeps_the_route_and_the_key(tmp_path, monkeypatch):
    _use_profile(tmp_path, monkeypatch, {"model": {"default": "glm-5.3", "provider": "zai"}})
    catalog = _Catalog()
    _install_providers(monkeypatch, catalog)

    saved = _save_key("commandcode", "cc-key-12345678")
    hint = saved["route"]["key_hint"]

    # Models cannot be listed any more; the route must not fall back to zai.
    catalog.mode = "down"
    response = server._methods["prism.model.catalog"]("rid-catalog", {"refresh": True})
    if "result" in response:
        assert response["result"]["route"]["provider"] == "commandcode"
        assert response["result"]["route"]["authenticated"] is True
    else:
        # A real listing failure is reported honestly; it must not be turned
        # into a different route.
        assert response["error"]["code"] == 5033

    route = _route()
    assert route["provider"] == "commandcode"
    assert route["authenticated"] is True
    assert route["key_hint"] == hint

    # The settings window asks for the provider it just saved; that answer
    # still carries the route and the key even with an empty catalog.
    picked = server._methods["prism.model.catalog"](
        "rid-picked", {"refresh": True, "provider": "commandcode"}
    )["result"]
    assert picked["route"]["provider"] == "commandcode"
    assert picked["route"]["authenticated"] is True
    assert picked["route"]["key_hint"] == hint
    assert picked["authenticated"] is True
    assert picked["key_hint"] == hint

    settings = _settings()
    assert settings["route"]["provider"] == "commandcode"
    assert settings["route"]["authenticated"] is True
    assert settings["route"]["key_hint"] == hint
    row = next(item for item in settings["providers"] if item["id"] == "commandcode")
    assert row["authenticated"] is True

    # Saving the same key again while the catalog is down must not erase the
    # model already pinned for this provider.
    resaved = _save_key("commandcode", "cc-key-12345678")
    assert resaved["route"]["provider"] == "commandcode"
    assert resaved["route"]["authenticated"] is True
    assert resaved["route"]["model"] == COMMANDCODE_MODELS[0]
    after = _settings()
    assert after["route"]["model"] == COMMANDCODE_MODELS[0]
    assert after["route"]["authenticated"] is True
    assert after["route"]["key_hint"] == hint


def test_an_empty_catalog_does_not_discard_a_working_route(tmp_path, monkeypatch):
    _use_profile(tmp_path, monkeypatch, {"model": {"default": "glm-5.2", "provider": "zai"}})
    catalog = _Catalog()
    _install_providers(monkeypatch, catalog)

    _save_key("commandcode", "cc-key-12345678")
    catalog.mode = "empty"

    refreshed = _catalog(refresh=True)
    assert refreshed["route"]["provider"] == "commandcode"
    assert refreshed["route"]["authenticated"] is True
    settings = _settings()
    assert settings["route"]["provider"] == "commandcode"
    assert settings["route"]["model"] == COMMANDCODE_MODELS[0]
    assert settings["route"]["authenticated"] is True


def test_a_keyed_provider_missing_from_the_provider_list_keeps_the_route(tmp_path, monkeypatch):
    """`list_available_providers` is not the credential store.

    A route saved for a provider this list omits used to be skipped as
    "keyless" and the old default was painted instead — the key looked lost.
    """
    _use_profile(
        tmp_path,
        monkeypatch,
        {"prism": {"route": {"provider": "commandcode", "model": COMMANDCODE_MODELS[0]}}},
    )
    monkeypatch.setattr(
        hermes_models,
        "list_available_providers",
        lambda: [{"id": "zai", "label": "Z.AI / GLM", "authenticated": False}],
    )
    monkeypatch.setattr("hermes_cli.config.is_managed", lambda: False)
    monkeypatch.setattr("hermes_cli.config.load_env", lambda: {})
    monkeypatch.setattr(
        hermes_models,
        "cached_provider_model_ids",
        lambda provider, force_refresh=False: list(COMMANDCODE_MODELS)
        if provider == "commandcode"
        else list(ZAI_MODELS),
    )
    monkeypatch.setenv(COMMANDCODE_KEY, "cc-key-9999")

    settings = _settings()
    assert settings["route"]["provider"] == "commandcode"
    assert settings["route"]["authenticated"] is True
    assert settings["route"]["model"] == COMMANDCODE_MODELS[0]
    assert settings["route"]["key_hint"].endswith("9999")

    refreshed = _catalog(refresh=True)
    assert refreshed["route"]["provider"] == "commandcode"
    assert refreshed["route"]["authenticated"] is True
