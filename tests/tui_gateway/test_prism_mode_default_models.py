"""Per-mode default models: the RPC, its storage and its refusals.

The settings window needs a default model for each of the five Prism Core
modes. Core stores it under ``prism.mode_default_models`` in the profile's
config.yaml and answers ``prism.mode.default_model.get/set``; these tests pin
the wire shape, the merge with unrelated settings, and the checks that keep a
dead route out of the file.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

import tui_gateway.server as server
from prism_cli.main import register_prism_gateway_handlers
from tui_gateway.contracts import METHODS
from tui_gateway.contracts.registry import validate_params

register_prism_gateway_handlers(server)


def _reset_cfg_cache() -> None:
    server._cfg_cache = None
    server._cfg_sig = None
    server._cfg_path = None


def _use_profile(tmp_path: Path, monkeypatch, config: dict | None = None) -> None:
    (tmp_path / "config.yaml").write_text(
        yaml.safe_dump(config or {}), encoding="utf-8"
    )
    monkeypatch.setattr(server, "_hermes_home", tmp_path)
    _reset_cfg_cache()


def _get() -> dict:
    response = server._methods["prism.mode.default_model.get"]("rid-get", {})
    assert "error" not in response, response
    return response["result"]


def _set(**params) -> dict:
    return server._methods["prism.mode.default_model.set"]("rid-set", params)


def test_get_returns_an_empty_map_on_a_fresh_profile(tmp_path, monkeypatch):
    _use_profile(tmp_path, monkeypatch)

    assert _get() == {"models": {}}


def test_set_round_trips_through_config_yaml_and_keeps_other_settings(
    tmp_path, monkeypatch
):
    _use_profile(
        tmp_path,
        monkeypatch,
        {
            "prism": {
                "settings": {"max_tool_steps": 8},
                "route": {"provider": "prism-test", "model": "model-a"},
            }
        },
    )
    monkeypatch.setattr(server, "_prism_provider_model_ids", lambda provider: ["model-a", "model-b"])

    response = _set(mode_id="coder", provider="Prism-Test", model="model-b")
    assert "error" not in response, response
    result = response["result"]
    assert result["mode_id"] == "coder"
    assert result["provider"] == "prism-test"
    assert result["model"] == "model-b"
    assert result["models"]["coder"] == {
        "provider": "prism-test",
        "model": "model-b",
    }

    saved = yaml.safe_load((tmp_path / "config.yaml").read_text(encoding="utf-8"))
    assert saved["prism"]["mode_default_models"]["coder"] == {
        "provider": "prism-test",
        "model": "model-b",
    }
    # The unrelated settings and the route survive the round-trip untouched.
    assert saved["prism"]["settings"]["max_tool_steps"] == 8
    assert saved["prism"]["route"]["model"] == "model-a"
    assert _get()["models"]["coder"]["model"] == "model-b"

    # A second mode is added without dropping the first.
    _set(mode_id="research", provider="prism-test", model="model-a")
    models = _get()["models"]
    assert set(models) == {"coder", "research"}
    assert models["research"]["model"] == "model-a"


def test_set_without_provider_and_model_clears_the_entry(tmp_path, monkeypatch):
    _use_profile(tmp_path, monkeypatch)
    monkeypatch.setattr(server, "_prism_provider_model_ids", lambda provider: ["model-a"])

    _set(mode_id="coder", provider="prism-test", model="model-a")
    _set(mode_id="research", provider="prism-test", model="model-a")
    response = _set(mode_id="coder")
    assert "error" not in response, response
    assert response["result"]["models"] == {
        "research": {"provider": "prism-test", "model": "model-a"}
    }

    saved = yaml.safe_load((tmp_path / "config.yaml").read_text(encoding="utf-8"))
    assert "coder" not in saved["prism"]["mode_default_models"]
    assert "research" in saved["prism"]["mode_default_models"]


def test_unknown_mode_is_refused_before_anything_is_written(tmp_path, monkeypatch):
    _use_profile(tmp_path, monkeypatch)

    response = _set(mode_id="coder-max", provider="prism-test", model="model-a")
    assert response["error"]["code"] == 4002
    assert "unknown Prism mode" in response["error"]["message"]
    assert _get() == {"models": {}}


def test_provider_and_model_must_be_set_together(tmp_path, monkeypatch):
    _use_profile(tmp_path, monkeypatch)

    only_provider = _set(mode_id="coder", provider="prism-test")
    assert only_provider["error"]["code"] == 4002
    assert "together" in only_provider["error"]["message"]

    only_model = _set(mode_id="coder", model="model-a")
    assert only_model["error"]["code"] == 4002


def test_a_model_outside_the_provider_catalog_is_refused(tmp_path, monkeypatch):
    _use_profile(tmp_path, monkeypatch)
    monkeypatch.setattr(server, "_prism_provider_model_ids", lambda provider: ["model-a"])

    response = _set(mode_id="coder", provider="prism-test", model="gone")
    assert response["error"]["code"] == 4002
    assert "not in the" in response["error"]["message"]
    # Nothing was written, so a later get cannot report a phantom default.
    assert _get() == {"models": {}}


def test_malformed_rows_are_ignored_not_trusted(tmp_path, monkeypatch):
    _use_profile(
        tmp_path,
        monkeypatch,
        {
            "prism": {
                "mode_default_models": {
                    "coder": {"provider": "", "model": "model-a"},
                    "research": {"provider": "prism-test"},
                    "automation": "not-a-map",
                    "documents": {"provider": "prism-test", "model": "model-a"},
                }
            }
        },
    )

    assert _get()["models"] == {
        "documents": {"provider": "prism-test", "model": "model-a"}
    }


def test_the_methods_are_in_the_contract():
    params, problem = validate_params(
        METHODS["prism.mode.default_model.set"],
        {"mode_id": "coder", "provider": "prism-test", "model": "model-a"},
    )
    assert problem is None, problem
    assert params["mode_id"] == "coder"

    params, problem = validate_params(METHODS["prism.mode.default_model.set"], {"mode_id": "coder"})
    assert problem is None, problem
    assert params == {"mode_id": "coder"}

    _, problem = validate_params(
        METHODS["prism.mode.default_model.set"],
        {"mode_id": "coder", "unexpected": True},
    )
    assert problem is not None

    payload = {
        "models": {"coder": {"provider": "prism-test", "model": "model-a"}},
        "mode_id": "coder",
        "provider": "prism-test",
        "model": "model-a",
    }
    METHODS["prism.mode.default_model.set"].result.model_validate(payload)


@pytest.mark.parametrize("mode_id", ["universal", "coder", "research", "automation", "documents"])
def test_every_production_mode_accepts_a_default(tmp_path, monkeypatch, mode_id):
    _use_profile(tmp_path, monkeypatch)
    monkeypatch.setattr(server, "_prism_provider_model_ids", lambda provider: ["model-a"])

    response = _set(mode_id=mode_id, provider="prism-test", model="model-a")
    assert "error" not in response, response
    assert _get()["models"][mode_id]["model"] == "model-a"
