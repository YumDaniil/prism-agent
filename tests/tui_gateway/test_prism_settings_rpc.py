"""Profile settings and provider-key RPCs behind the Flutter settings window.

The key rules these tests pin: a saved key never comes back on the wire, only a
last-four mask; limits are stored in the profile's config.yaml and read back
with the same ranges; unknown or out-of-range values are refused instead of
being silently coerced.
"""

from __future__ import annotations

import contextlib
import json
from pathlib import Path

import yaml

import tui_gateway.server as server
from hermes_cli import models as hermes_models
from hermes_cli.auth import PROVIDER_REGISTRY, ProviderConfig
from prism_cli.main import register_prism_gateway_handlers
from tui_gateway.contracts import METHODS
from tui_gateway.contracts.registry import validate_params

register_prism_gateway_handlers(server)

REPO = Path(__file__).resolve().parents[2]
_SETTINGS_FIXTURE = (
    REPO
    / "apps"
    / "flutter"
    / "prism_agent"
    / "test"
    / "fixtures"
    / "prism_settings_params.json"
)

_TEST_ENV = "PRISM_TEST_PROVIDER_KEY"
_TEST_SECRET = "[REDACTED]"


def _reset_cfg_cache() -> None:
    server._cfg_cache = None
    server._cfg_sig = None
    server._cfg_path = None


def _use_profile(tmp_path, monkeypatch, config: dict | None = None) -> None:
    (tmp_path / "config.yaml").write_text(
        yaml.safe_dump(config or {}), encoding="utf-8"
    )
    monkeypatch.setattr(server, "_hermes_home", tmp_path)
    _reset_cfg_cache()


def _fake_provider(monkeypatch) -> None:
    monkeypatch.setitem(
        PROVIDER_REGISTRY,
        "prism-test",
        ProviderConfig(
            "prism-test",
            "Prism Test",
            "api_key",
            api_key_env_vars=(_TEST_ENV,),
        ),
    )
    monkeypatch.setattr(
        hermes_models,
        "list_available_providers",
        lambda: [
            {"id": "prism-test", "label": "Prism Test", "authenticated": False},
        ],
    )
    monkeypatch.setattr("hermes_cli.config.is_managed", lambda: False)


def test_settings_get_reports_defaults_and_masks_the_key(monkeypatch):
    monkeypatch.setenv(_TEST_ENV, _TEST_SECRET)
    _fake_provider(monkeypatch)
    monkeypatch.setattr(server, "_resolve_model", lambda: "test/model-a")
    monkeypatch.setattr(
        server,
        "_load_cfg",
        lambda: {
            "model": {"default": "test/model-a", "provider": "prism-test"},
            "prism": {"settings": {"max_tool_steps": 8, "notify_threshold_seconds": 45}},
        },
    )

    payload = server._methods["prism.settings.get"]("rid-settings", {})["result"]

    assert payload["settings"]["launch_open_command_center"] is False
    assert payload["settings"]["refresh_catalog_on_launch"] is False
    assert payload["settings"]["max_tool_steps"] == 8
    assert payload["settings"]["max_response_tokens"] is None
    assert payload["settings"]["notify_threshold_seconds"] == 45
    assert payload["settings"]["show_tool_messages"] is True
    assert payload["settings"]["show_live_response"] is True
    assert payload["current"] == {
        "provider": "prism-test",
        "model": "test/model-a",
        "reasoning_level": "medium",
    }
    row = payload["providers"][0]
    assert row["authenticated"] is True
    assert row["key_hint"].startswith("••••")
    assert row["key_hint"].endswith("ED]")
    assert row["can_save_key"] is True
    assert _TEST_SECRET not in json.dumps(payload)


def test_settings_get_masks_a_short_key_entirely(monkeypatch):
    monkeypatch.setenv(_TEST_ENV, "short")
    _fake_provider(monkeypatch)
    monkeypatch.setattr(server, "_resolve_model", lambda: "test/model-a")
    monkeypatch.setattr(server, "_load_cfg", lambda: {})

    payload = server._methods["prism.settings.get"]("rid-settings", {})["result"]

    assert payload["providers"][0]["key_hint"] == "••••"
    assert "short" not in json.dumps(payload)


def test_flutter_settings_payload_passes_the_4000_gate():
    payload = json.loads(_SETTINGS_FIXTURE.read_text(encoding="utf-8"))["params"]
    assert "prism.settings.set" in METHODS
    params, problem = validate_params(METHODS["prism.settings.set"], payload)
    assert problem is None, problem
    assert params == payload


def test_settings_set_persists_to_the_profile_and_merges_partial_updates(
    tmp_path, monkeypatch
):
    _use_profile(tmp_path, monkeypatch)

    response = server._methods["prism.settings.set"](
        "rid-set",
        {
            "launch_open_command_center": True,
            "refresh_catalog_on_launch": True,
            "max_tool_steps": 16,
            "max_response_tokens": 2048,
            "notify_threshold_seconds": 60,
            "show_tool_messages": False,
            "show_live_response": False,
        },
    )

    settings = response["result"]["settings"]
    assert settings["launch_open_command_center"] is True
    assert settings["max_tool_steps"] == 16
    assert settings["max_response_tokens"] == 2048
    assert settings["notify_threshold_seconds"] == 60
    assert settings["show_tool_messages"] is False
    assert settings["show_live_response"] is False

    server._methods["prism.settings.set"]("rid-set", {"max_tool_steps": None})
    saved = yaml.safe_load((tmp_path / "config.yaml").read_text(encoding="utf-8"))
    assert saved["prism"]["settings"]["max_tool_steps"] is None
    assert saved["prism"]["settings"]["show_tool_messages"] is False
    assert saved["prism"]["settings"]["show_live_response"] is False
    assert saved["prism"]["settings"]["max_response_tokens"] == 2048
    assert saved["prism"]["settings"]["notify_threshold_seconds"] == 60


def test_settings_set_refuses_out_of_range_and_non_boolean_values(
    tmp_path, monkeypatch
):
    _use_profile(tmp_path, monkeypatch)
    before = (tmp_path / "config.yaml").read_text(encoding="utf-8")

    too_many = server._methods["prism.settings.set"](
        "rid-set", {"max_tool_steps": 101}
    )
    wrong_type = server._methods["prism.settings.set"](
        "rid-set", {"launch_open_command_center": "yes"}
    )
    no_notify = server._methods["prism.settings.set"](
        "rid-set", {"notify_threshold_seconds": None}
    )

    assert too_many["error"]["code"] == 4002
    assert wrong_type["error"]["code"] == 4002
    assert no_notify["error"]["code"] == 4002
    assert (tmp_path / "config.yaml").read_text(encoding="utf-8") == before


def test_provider_save_key_returns_only_the_mask(monkeypatch):
    monkeypatch.setenv(_TEST_ENV, "")
    _fake_provider(monkeypatch)
    saved: list[tuple[str, str]] = []

    def fake_save(env_var: str, value: str) -> dict:
        saved.append((env_var, value))
        return {"ok": True, "key": env_var}

    monkeypatch.setattr(
        "hermes_cli.credential_lifecycle.save_provider_env_credential", fake_save
    )
    monkeypatch.setattr(
        hermes_models,
        "list_available_providers",
        lambda: [
            {"id": "prism-test", "label": "Prism Test", "authenticated": True},
        ],
    )

    response = server._methods["prism.provider.save_key"](
        "rid-key", {"provider": "prism-test", "api_key": _TEST_SECRET}
    )

    assert saved == [(_TEST_ENV, _TEST_SECRET)]
    result = response["result"]
    assert result["saved"] is True
    assert result["provider"]["authenticated"] is True
    assert result["provider"]["key_hint"].startswith("••••")
    assert result["provider"]["key_hint"].endswith("ED]")
    assert _TEST_SECRET not in json.dumps(result)
    monkeypatch.delenv(_TEST_ENV, raising=False)


def test_provider_save_key_rejects_oauth_and_unknown_providers(monkeypatch):
    _fake_provider(monkeypatch)
    monkeypatch.setitem(
        PROVIDER_REGISTRY,
        "prism-oauth",
        ProviderConfig("prism-oauth", "Prism OAuth", "oauth_external"),
    )

    oauth = server._methods["prism.provider.save_key"](
        "rid-key", {"provider": "prism-oauth", "api_key": "x"}
    )
    unknown = server._methods["prism.provider.save_key"](
        "rid-key", {"provider": "not-a-provider", "api_key": "x"}
    )
    empty = server._methods["prism.provider.save_key"](
        "rid-key", {"provider": "prism-test", "api_key": "   "}
    )

    assert oauth["error"]["code"] == 4003
    assert unknown["error"]["code"] == 4002
    assert empty["error"]["code"] == 4001


def test_display_settings_default_to_the_documented_values(tmp_path, monkeypatch):
    _use_profile(tmp_path, monkeypatch)
    monkeypatch.setattr(server, "_resolve_model", lambda: "test/model-a")

    payload = server._methods["prism.settings.get"]("rid-display", {})["result"]

    assert payload["settings"]["show_message_timestamps"] is True
    assert payload["settings"]["compact_messages"] is False
    assert payload["settings"]["auto_scroll_to_latest"] is True
    assert payload["settings"]["message_font_size"] == 13


def test_display_settings_persist_and_validate_ranges(tmp_path, monkeypatch):
    _use_profile(tmp_path, monkeypatch)

    response = server._methods["prism.settings.set"](
        "rid-display",
        {
            "show_message_timestamps": False,
            "compact_messages": True,
            "auto_scroll_to_latest": False,
            "message_font_size": 17,
        },
    )

    settings = response["result"]["settings"]
    assert settings["show_message_timestamps"] is False
    assert settings["compact_messages"] is True
    assert settings["auto_scroll_to_latest"] is False
    assert settings["message_font_size"] == 17

    saved = yaml.safe_load((tmp_path / "config.yaml").read_text(encoding="utf-8"))
    assert saved["prism"]["settings"]["compact_messages"] is True
    assert saved["prism"]["settings"]["message_font_size"] == 17

    too_large = server._methods["prism.settings.set"](
        "rid-display", {"message_font_size": 19}
    )
    wrong_type = server._methods["prism.settings.set"](
        "rid-display", {"compact_messages": "yes"}
    )
    null_size = server._methods["prism.settings.set"](
        "rid-display", {"message_font_size": None}
    )

    assert too_large["error"]["code"] == 4002
    assert wrong_type["error"]["code"] == 4002
    assert null_size["error"]["code"] == 4002


def test_about_get_reports_the_serving_core_and_profile(tmp_path, monkeypatch):
    _use_profile(tmp_path, monkeypatch)
    monkeypatch.setattr(server, "_resolve_model", lambda: "test/model-a")
    monkeypatch.setattr(
        server, "_configured_model_provider", lambda model: "prism-test"
    )
    monkeypatch.setattr(server, "_reasoning_level_value", lambda params: "medium")

    payload = server._methods["prism.about.get"]("rid-about", {})["result"]

    assert payload["app"] == "Prism Core"
    assert payload["version"]
    assert payload["profile_home"] == str(tmp_path)
    assert payload["provider"] == "prism-test"
    assert payload["model"] == "test/model-a"
    assert payload["reasoning_level"] == "medium"
    assert "api_key" not in json.dumps(payload).lower()
    assert _TEST_SECRET not in json.dumps(payload)


class _UsageStore:
    """Minimal SessionDB surface used by ``prism.usage.get``."""

    def __init__(self, row):
        self._row = row

    def _read_one(self, _sql, _params=()):
        return self._row


def test_usage_get_maps_the_profile_totals(monkeypatch):
    # sessions, requests, input, output, cost, priced-session count
    store = _UsageStore((4, 12, 1000, 500, 0.42, 2))
    monkeypatch.setattr(
        server, "_profile_db", lambda params=None, writer=False: _usage_db(store)
    )

    payload = server._methods["prism.usage.get"]("rid-usage", {})["result"]

    assert payload["available"] is True
    assert payload["scope"] == "profile"
    assert payload["source"] == "profile_store"
    assert payload["sessions"] == 4
    assert payload["requests"] == 12
    assert payload["input_tokens"] == 1000
    assert payload["output_tokens"] == 500
    assert payload["total_tokens"] == 1500
    assert payload["estimated_cost_usd"] == 0.42
    assert payload["cost_status"] == "recorded"
    assert payload["reason"] == ""


def test_usage_get_is_honest_when_the_store_is_unavailable(monkeypatch):
    monkeypatch.setattr(
        server,
        "_profile_db",
        lambda params=None, writer=False: _usage_db(None),
    )

    payload = server._methods["prism.usage.get"]("rid-usage", {})["result"]

    assert payload["available"] is False
    assert payload["source"] == "unavailable"
    assert payload["reason"] == "state_store_unavailable"
    assert payload["requests"] == 0
    assert payload["total_tokens"] == 0


def test_usage_get_does_not_chart_an_empty_store_as_measured_usage(
    tmp_path, monkeypatch
):
    _use_profile(tmp_path, monkeypatch)

    payload = server._methods["prism.usage.get"]("rid-usage", {})["result"]

    assert payload["requests"] == 0
    assert payload["total_tokens"] == 0
    assert payload["available"] is False
    assert payload["reason"] in {"no_sessions", "no_usage"}


def test_rpc_list_returns_only_registered_prism_methods():
    payload = server._methods["prism.rpc.list"]("rid-rpc", {})["result"]

    names = payload["methods"]
    assert names == sorted(names)
    assert payload["count"] == len(names)
    assert "prism.usage.get" in names
    assert "prism.settings.get" in names
    assert "prism.about.get" in names
    assert all(name.startswith("prism.") for name in names)


@contextlib.contextmanager
def _usage_db(store):
    yield store

