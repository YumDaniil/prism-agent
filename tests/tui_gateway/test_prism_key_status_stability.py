"""One stable key state across route, catalog and settings answers.

The regression: the route chose a provider from one credential scan and then
rebuilt ``authenticated``/``key_hint`` from a second scan. A models refresh (or
a settings reopen) could therefore answer "provider X, no key" while the very
next read answered "provider X, key present" — the UI blinked between «Ключ
есть» and «Ключа нет». Every answer now derives from ONE snapshot.
"""

from __future__ import annotations

import yaml

import tui_gateway.server as server
from hermes_cli import models as hermes_models
from prism_cli.main import register_prism_gateway_handlers

register_prism_gateway_handlers(server)

COMMANDCODE_KEY = "COMMANDCODE_API_KEY"
COMMANDCODE_MODELS = ["deepseek/deepseek-v4.1-flash", "deepseek/deepseek-v4-pro"]


def _reset_cfg_cache() -> None:
    server._cfg_cache = None
    server._cfg_sig = None
    server._cfg_path = None


def _use_profile(tmp_path, monkeypatch, config: dict | None = None) -> None:
    (tmp_path / "config.yaml").write_text(yaml.safe_dump(config or {}), encoding="utf-8")
    monkeypatch.setattr(server, "_hermes_home", tmp_path)
    _reset_cfg_cache()


def _commandcode_only(monkeypatch, *, authenticated: bool = True) -> None:
    """A profile where only CommandCode has a credential."""
    rows = [
        {"id": "zai", "label": "Z.AI / GLM", "authenticated": False},
        {"id": "commandcode", "label": "CommandCode", "authenticated": authenticated},
    ]
    monkeypatch.setattr(hermes_models, "list_available_providers", lambda: rows)
    monkeypatch.setattr("hermes_cli.config.is_managed", lambda: False)
    monkeypatch.setattr("hermes_cli.config.load_env", lambda: {})
    monkeypatch.delenv("ZAI_API_KEY", raising=False)
    if authenticated:
        monkeypatch.setenv(COMMANDCODE_KEY, "[REDACTED]")
    else:
        monkeypatch.delenv(COMMANDCODE_KEY, raising=False)
    monkeypatch.setattr(
        hermes_models,
        "cached_provider_model_ids",
        lambda provider, force_refresh=False: list(COMMANDCODE_MODELS)
        if provider == "commandcode"
        else [],
    )


def test_settings_get_reads_credentials_once_for_route_and_providers(tmp_path, monkeypatch):
    _use_profile(
        tmp_path,
        monkeypatch,
        {"prism": {"route": {"provider": "commandcode", "model": COMMANDCODE_MODELS[0]}}},
    )
    _commandcode_only(monkeypatch)
    calls: list[int] = []
    real_rows = server._prism_provider_rows

    def counting_rows():
        calls.append(1)
        return real_rows()

    monkeypatch.setattr(server, "_prism_provider_rows", counting_rows)

    payload = server._methods["prism.settings.get"]("rid-once", {})["result"]

    assert len(calls) == 1, "route and providers must share one credential snapshot"
    assert payload["route"]["authenticated"] is True
    assert payload["route"]["key_hint"].startswith("••••")
    row = next(item for item in payload["providers"] if item["id"] == "commandcode")
    assert row["authenticated"] is True
    assert row["key_hint"] == payload["route"]["key_hint"]


def test_route_payload_reports_the_key_of_the_row_that_chose_it(tmp_path, monkeypatch):
    _use_profile(
        tmp_path,
        monkeypatch,
        {"prism": {"route": {"provider": "commandcode", "model": COMMANDCODE_MODELS[0]}}},
    )
    _commandcode_only(monkeypatch)
    # A second, disagreeing read must not be consulted: the answer already has
    # the snapshot it chose the provider from.
    monkeypatch.setattr(
        server,
        "_prism_provider_row",
        lambda provider, *, rows=None: {
            "id": provider,
            "label": "CommandCode",
            "authenticated": False,
            "key_hint": "",
            "can_save_key": True,
        },
    )

    route = server._methods["prism.route.get"]("rid-route", {})["result"]

    assert route["provider"] == "commandcode"
    assert route["authenticated"] is True
    assert route["key_hint"].startswith("••••")


def test_catalog_refresh_never_changes_the_key_state(tmp_path, monkeypatch):
    _use_profile(
        tmp_path,
        monkeypatch,
        {"prism": {"route": {"provider": "commandcode", "model": COMMANDCODE_MODELS[0]}}},
    )
    _commandcode_only(monkeypatch)

    for index in range(3):
        catalog = server._methods["prism.model.catalog"](
            f"rid-catalog-{index}", {"refresh": True}
        )["result"]
        assert catalog["route"]["provider"] == "commandcode"
        assert catalog["route"]["authenticated"] is True
        assert catalog["route"]["key_hint"].startswith("••••")

    settings = server._methods["prism.settings.get"]("rid-after", {})["result"]
    assert settings["route"]["authenticated"] is True
    assert settings["route"]["key_hint"].startswith("••••")


def test_requested_provider_catalog_carries_the_route_and_the_hint(tmp_path, monkeypatch):
    _use_profile(
        tmp_path,
        monkeypatch,
        {"prism": {"route": {"provider": "commandcode", "model": COMMANDCODE_MODELS[0]}}},
    )
    _commandcode_only(monkeypatch)

    catalog = server._methods["prism.model.catalog"](
        "rid-picked", {"provider": "commandcode", "refresh": True}
    )["result"]

    assert catalog["providers"][0]["authenticated"] is True
    assert catalog["providers"][0]["key_hint"].startswith("••••")
    assert catalog["route"]["authenticated"] is True
    assert catalog["route"]["key_hint"].startswith("••••")
    assert catalog["route"]["provider"] == "commandcode"


def test_model_select_returns_the_whole_route_object(tmp_path, monkeypatch):
    _use_profile(
        tmp_path,
        monkeypatch,
        {"prism": {"route": {"provider": "commandcode", "model": COMMANDCODE_MODELS[0]}}},
    )
    _commandcode_only(monkeypatch)

    result = server._methods["prism.model.select"](
        "rid-select", {"provider": "commandcode", "model": COMMANDCODE_MODELS[1]}
    )["result"]

    assert result["authenticated"] is True
    assert result["route"]["authenticated"] is True
    assert result["route"]["key_hint"] == result["key_hint"]
    assert result["route"]["model"] == COMMANDCODE_MODELS[1]


def test_repeated_settings_get_does_not_reset_the_key_state(tmp_path, monkeypatch):
    _use_profile(
        tmp_path,
        monkeypatch,
        {"prism": {"route": {"provider": "commandcode", "model": COMMANDCODE_MODELS[0]}}},
    )
    _commandcode_only(monkeypatch)

    answers = [
        server._methods["prism.settings.get"](f"rid-repeat-{index}", {})["result"]
        for index in range(4)
    ]
    assert {answer["route"]["provider"] for answer in answers} == {"commandcode"}
    assert all(answer["route"]["authenticated"] for answer in answers)
    assert len({answer["route"]["key_hint"] for answer in answers}) == 1
