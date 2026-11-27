"""The reasoning level the core reports must be one the core accepts back.

Regression (0.1.10.61): `config.get reasoning` returned the raw setting, so a
profile with thinking off reported ``none`` and a profile with the ``ultra``
alias reported ``ultra``. The client sends the route's level back inside
``prism.execute``, whose schema/validator only accepts
``off|low|medium|high|xhigh|max`` (plus ``ultra`` as an input alias), so every
turn died with 4002 "reasoningLevel must be off, low, medium, high, xhigh,
max, or ultra".

These tests pin two claims:

* every reported level is inside the wire vocabulary — ``none``→``off``,
  ``ultra``→``max``, empty→``medium``, junk→``medium``;
* an ``ultra`` route works end to end: the route value passes the
  ``prism.execute`` schema and reaches the handler normalized to ``max``.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

import tui_gateway.server as server
from hermes_cli import models as hermes_models
from prism_cli.main import register_prism_gateway_handlers
from prism_core.adapters import hermes_compat
from prism_core.contracts import REASONING_LEVELS
from tui_gateway.contracts import METHODS
from tui_gateway.contracts.registry import validate_params

register_prism_gateway_handlers(server)

FIXTURE = (
    Path(__file__).resolve().parents[2]
    / "apps"
    / "flutter"
    / "prism_agent"
    / "test"
    / "fixtures"
    / "prism_execute_params.json"
)


def _reset_cfg_cache() -> None:
    server._cfg_cache = None
    server._cfg_sig = None
    server._cfg_path = None


def _use_profile(tmp_path, monkeypatch, config: dict) -> None:
    (tmp_path / "config.yaml").write_text(yaml.safe_dump(config), encoding="utf-8")
    monkeypatch.setattr(server, "_hermes_home", tmp_path)
    _reset_cfg_cache()


def _one_keyed_provider(monkeypatch) -> None:
    monkeypatch.setattr(
        hermes_models,
        "list_available_providers",
        lambda: [{"id": "commandcode", "label": "CommandCode", "authenticated": True}],
    )
    monkeypatch.setattr(
        hermes_models, "cached_provider_model_ids", lambda provider, force_refresh=False: []
    )
    monkeypatch.setattr("hermes_cli.config.load_env", lambda: {})
    monkeypatch.setattr("hermes_cli.config.is_managed", lambda: False)
    monkeypatch.delenv("COMMANDCODE_API_KEY", raising=False)
    monkeypatch.setenv("COMMANDCODE_API_KEY", "[REDACTED]")


def _profile_with_effort(tmp_path, monkeypatch, effort) -> None:
    _use_profile(
        tmp_path,
        monkeypatch,
        {
            "agent": {"reasoning_effort": effort},
            "model": {"provider": "commandcode", "default": "deepseek/deepseek-v4.1-flash"},
            "prism": {"route": {"provider": "commandcode", "model": "deepseek/deepseek-v4.1-flash"}},
        },
    )
    _one_keyed_provider(monkeypatch)


def _route_level() -> str:
    return server._methods["prism.route.get"]("rid-route", {})["result"]["reasoning_level"]


@pytest.mark.parametrize(
    ("effort", "expected"),
    [
        ("none", "off"),
        ("off", "off"),
        ("ultra", "max"),
        ("", "medium"),
        (None, "medium"),
        ("garbage", "medium"),
        (" high ", "high"),
        ("MAX", "max"),
    ],
)
def test_route_reports_a_wire_level(tmp_path, monkeypatch, effort, expected):
    _profile_with_effort(tmp_path, monkeypatch, effort)

    assert _route_level() == expected
    assert expected in REASONING_LEVELS


def test_thinking_off_reads_off_not_none(tmp_path, monkeypatch):
    """YAML `reasoning_effort: false` disables thinking; the wire says `off`."""
    _profile_with_effort(tmp_path, monkeypatch, False)

    assert server._methods["config.get"]("rid-1", {"key": "reasoning"})["result"]["value"] == "off"
    assert _route_level() == "off"


def test_every_reported_surface_agrees_with_the_route(tmp_path, monkeypatch):
    _profile_with_effort(tmp_path, monkeypatch, "ultra")

    route = server._methods["prism.route.get"]("rid-route", {})["result"]
    config = server._methods["config.get"]("rid-config", {"key": "provider"})["result"]
    settings = server._methods["prism.settings.get"]("rid-settings", {})["result"]
    about = server._methods["prism.about.get"]("rid-about", {})["result"]

    assert route["reasoning_level"] == "max"
    assert config["reasoning_level"] == "max"
    assert settings["current"]["reasoning_level"] == "max"
    assert settings["route"]["reasoning_level"] == "max"
    assert about["reasoning_level"] == "max"


def test_session_override_none_is_reported_as_off(tmp_path, monkeypatch):
    _profile_with_effort(tmp_path, monkeypatch, "high")
    monkeypatch.setitem(
        server._sessions,
        "sess-1",
        {"create_reasoning_override": {"enabled": False}, "agent": None},
    )
    try:
        assert (
            server._methods["config.get"](
                "rid-1", {"key": "reasoning", "session_id": "sess-1"}
            )["result"]["value"]
            == "off"
        )
    finally:
        server._sessions.pop("sess-1", None)


def _execute_params(level: str) -> dict:
    params = dict(json.loads(FIXTURE.read_text(encoding="utf-8"))["params"])
    params["reasoning_level"] = level
    return {key: value for key, value in params.items() if key != "action_id"}


def test_an_ultra_route_survives_the_execute_schema():
    """The reported `max` (and even a stale `ultra`) is accepted, never 4002."""
    for level in ("max", "ultra"):
        params, problem = validate_params(METHODS["prism.execute"], _execute_params(level))
        assert problem is None, problem
        assert params["reasoning_level"] == level


@pytest.mark.parametrize(
    "level",
    [
        "none",
        "auto",
        "off",
        "low",
        "medium",
        "high",
        "xhigh",
        "max",
        "ultra",
    ],
)
def test_the_execute_schema_is_the_only_wire_vocabulary(level):
    """`none` used to be reported by the core; the schema spells the 4002 gate.

    Pydantic's own refusal text is the message the user saw. The Params model
    is what documents the wire vocabulary; the runtime key check is narrower
    and lets the handler answer 4002 with `reasoningLevel ...` (next test).
    """
    from pydantic import ValidationError

    from tui_gateway.contracts.prism import PrismExecuteParams

    accepted = {"off", "low", "medium", "high", "xhigh", "max", "ultra"}
    try:
        PrismExecuteParams.model_validate(_execute_params(level))
    except ValidationError as exc:
        assert level not in accepted, exc
        # The literal member list is the vocabulary; the handler turns a bad
        # value into 4002 with the human-readable message (next test).
        assert "literal_error" in str(exc)
        for member in accepted:
            assert f"'{member}'" in str(exc)
        return
    assert level in accepted


def _execute_rpc(monkeypatch, params: dict) -> dict:
    """The real `prism.execute` handler with a backend that only records the request."""

    class RecordingBackend:
        def __init__(self) -> None:
            self.requests: list = []

        def execute(self, request, **_kwargs):
            self.requests.append(request)
            return hermes_compat.HermesExecutionResponse(answer="ok", reasoning="")

    backend = RecordingBackend()
    monkeypatch.setattr(
        hermes_compat,
        "create_hermes_execution_backend",
        lambda runtime: backend if runtime == "live" else None,
    )
    response = server._methods["prism.execute"]("rpc-wire", params)
    return response, backend


@pytest.mark.parametrize(
    ("sent", "applied"),
    [("ultra", "max"), ("max", "max"), (" high ", "high"), ("OFF", "off")],
)
def test_the_handler_answers_the_reported_vocabulary(monkeypatch, sent, applied):
    """What the core now reports is accepted and applied (the alias → `max`)."""
    params = {
        "mode_id": "universal",
        "input": "hello",
        "session_id": f"stored-wire-{sent.strip()}",
        "capabilities": [],
        "workspace": {},
        "reasoning_level": sent,
    }
    response, backend = _execute_rpc(monkeypatch, params)

    assert "error" not in response, response.get("error")
    assert response["result"]["reasoning_level"] == applied
    assert backend.requests[-1].generation_settings.reasoning_effort == applied


def test_an_unknown_level_still_answers_4002_by_name(monkeypatch):
    response, _ = _execute_rpc(
        monkeypatch,
        {
            "mode_id": "universal",
            "input": "hello",
            "session_id": "stored-wire-junk",
            "reasoning_level": "garbage",
        },
    )

    assert response["error"]["code"] == 4002
    assert "must be off, low, medium, high, xhigh, max, or ultra" in response["error"]["message"]


@pytest.mark.parametrize("legacy", ["none", "auto"])
def test_a_legacy_level_is_refused_precisely_so_the_core_must_normalize(monkeypatch, legacy):
    """The original 4002: `none` (thinking off) used to reach the handler raw.

    This is the failure the core-side fix removes; if someone stops normalizing
    in `_cfg_get_reasoning`, the user sees exactly this message again.
    """
    response, _ = _execute_rpc(
        monkeypatch,
        {
            "mode_id": "universal",
            "input": "hello",
            "session_id": f"stored-legacy-{legacy}",
            "reasoning_level": legacy,
        },
    )

    assert response["error"]["code"] == 4002
    assert response["error"]["message"] == (
        "reasoningLevel must be off, low, medium, high, xhigh, max, or ultra"
    )


def test_the_reported_level_is_accepted_back_by_the_handler(tmp_path, monkeypatch):
    """The full loop: config -> route level -> prism.execute -> applied level."""
    for effort in ("none", "ultra", "", "garbage", "low"):
        _profile_with_effort(tmp_path, monkeypatch, effort)
        reported = _route_level()
        response, backend = _execute_rpc(
            monkeypatch,
            {
                "mode_id": "universal",
                "input": "hello",
                "session_id": f"stored-loop-{effort}",
                "reasoning_level": reported,
            },
        )
        assert "error" not in response, (effort, reported, response.get("error"))
        assert backend.requests[-1].generation_settings.reasoning_effort == reported
