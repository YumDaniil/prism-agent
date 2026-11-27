"""User prices and the «Расход» limit stored in the profile settings.

The Flutter section computes money from these two per-million rates, so the
wire must round-trip them exactly, reject nonsense instead of coercing it, and
never let an unrelated settings write drop the list.
"""

from __future__ import annotations

import contextlib

import yaml

import tui_gateway.server as server
from prism_cli.main import register_prism_gateway_handlers

register_prism_gateway_handlers(server)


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


def _prices() -> list[dict]:
    return [
        {
            "provider": "anthropic",
            "model": "claude-sonnet-4.5",
            "input_per_million_usd": 3.0,
            "output_per_million_usd": 15.0,
        },
        {
            "provider": "deepseek",
            "model": "deepseek-v4",
            "input_per_million_usd": 0.28,
            "output_per_million_usd": 0.42,
        },
    ]


def test_prices_start_empty_and_round_trip_through_config(tmp_path, monkeypatch):
    _use_profile(tmp_path, monkeypatch)

    empty = server._methods["prism.usage.prices.get"]("rid-prices", {})["result"]
    assert empty == {"prices": []}

    response = server._methods["prism.usage.prices.set"](
        "rid-prices", {"prices": _prices()}
    )
    assert "error" not in response
    assert response["result"]["prices"] == _prices()

    saved = yaml.safe_load((tmp_path / "config.yaml").read_text(encoding="utf-8"))
    assert saved["prism"]["settings"]["usage_prices"] == _prices()

    _reset_cfg_cache()
    reread = server._methods["prism.usage.prices.get"]("rid-prices", {})["result"]
    assert reread["prices"] == _prices()

    cleared = server._methods["prism.usage.prices.set"]("rid-prices", {"prices": []})
    assert cleared["result"]["prices"] == []
    saved = yaml.safe_load((tmp_path / "config.yaml").read_text(encoding="utf-8"))
    assert "usage_prices" not in saved["prism"]["settings"]


def test_prices_reject_invalid_rows_without_writing(tmp_path, monkeypatch):
    _use_profile(
        tmp_path,
        monkeypatch,
        {"prism": {"settings": {"usage_prices": _prices()}}},
    )
    before = (tmp_path / "config.yaml").read_text(encoding="utf-8")

    negative = server._methods["prism.usage.prices.set"](
        "rid-prices",
        {
            "prices": [
                {
                    "provider": "p",
                    "model": "m",
                    "input_per_million_usd": -1,
                    "output_per_million_usd": 1,
                }
            ]
        },
    )
    missing_model = server._methods["prism.usage.prices.set"](
        "rid-prices",
        {
            "prices": [
                {
                    "provider": "p",
                    "model": " ",
                    "input_per_million_usd": 1,
                    "output_per_million_usd": 1,
                }
            ]
        },
    )
    duplicate = server._methods["prism.usage.prices.set"](
        "rid-prices",
        {"prices": [_prices()[0], dict(_prices()[0])]},
    )
    not_a_list = server._methods["prism.usage.prices.set"](
        "rid-prices", {"prices": {"provider": "p"}}
    )

    for response in (negative, missing_model, duplicate, not_a_list):
        assert response["error"]["code"] == 4002
    assert (tmp_path / "config.yaml").read_text(encoding="utf-8") == before


def test_an_unrelated_settings_write_keeps_prices_and_the_limit(tmp_path, monkeypatch):
    _use_profile(tmp_path, monkeypatch)

    server._methods["prism.usage.prices.set"]("rid-prices", {"prices": _prices()})
    server._methods["prism.settings.set"](
        "rid-settings",
        {"usage_limit_usd": 5.5, "usage_warning_enabled": False},
    )
    server._methods["prism.settings.set"]("rid-settings", {"message_font_size": 16})

    settings = server._methods["prism.settings.get"](
        "rid-settings", {"include_providers": False}
    )["result"]["settings"]
    assert settings["usage_limit_usd"] == 5.5
    assert settings["usage_warning_enabled"] is False
    assert settings["message_font_size"] == 16
    prices = server._methods["prism.usage.prices.get"]("rid-prices", {})["result"]
    assert prices["prices"] == _prices()


def test_clearing_the_limit_and_rejecting_a_negative_one(tmp_path, monkeypatch):
    _use_profile(tmp_path, monkeypatch)

    saved = server._methods["prism.settings.set"](
        "rid-settings", {"usage_limit_usd": 12}
    )
    assert saved["result"]["settings"]["usage_limit_usd"] == 12.0

    negative = server._methods["prism.settings.set"](
        "rid-settings", {"usage_limit_usd": -0.01}
    )
    assert negative["error"]["code"] == 4002

    cleared = server._methods["prism.settings.set"](
        "rid-settings", {"usage_limit_usd": None}
    )
    assert cleared["result"]["settings"]["usage_limit_usd"] is None
    stored = yaml.safe_load((tmp_path / "config.yaml").read_text(encoding="utf-8"))
    assert stored["prism"]["settings"]["usage_limit_usd"] is None


class _UsageStore:
    """SessionDB surface with per-model rows."""

    def _read_one(self, _sql, _params=()):
        return (1, 4, 1000, 200, 0.12, 1)

    def _read_all(self, _sql, _params=()):
        return [
            {
                "provider": "anthropic",
                "model": "claude-sonnet-4.5",
                "requests": 3,
                "input_tokens": 900,
                "output_tokens": 150,
            },
            {
                "provider": "",
                "model": "local-model",
                "requests": 1,
                "input_tokens": 100,
                "output_tokens": 50,
            },
        ]


@contextlib.contextmanager
def _fake_db(store):
    yield store


def test_usage_get_lists_the_models_that_were_billed(monkeypatch):
    monkeypatch.setattr(
        server,
        "_profile_db",
        lambda params=None, writer=False: _fake_db(_UsageStore()),
    )

    payload = server._methods["prism.usage.get"]("rid-usage", {})["result"]

    assert payload["models"] == [
        {
            "provider": "anthropic",
            "model": "claude-sonnet-4.5",
            "requests": 3,
            "input_tokens": 900,
            "output_tokens": 150,
        },
        {
            "provider": "",
            "model": "local-model",
            "requests": 1,
            "input_tokens": 100,
            "output_tokens": 50,
        },
    ]
    # The totals are still the profile row, not a sum invented from models.
    assert payload["requests"] == 4
    assert payload["total_tokens"] == 1200


def test_prices_accept_zero_and_large_amounts_but_reject_junk_with_a_reason(
    tmp_path, monkeypatch
):
    _use_profile(tmp_path, monkeypatch)
    handler = server._methods["prism.usage.prices.set"]

    accepted = handler(
        "rid-prices",
        {
            "prices": [
                {
                    "provider": "free",
                    "model": "zero",
                    "input_per_million_usd": 0,
                    "output_per_million_usd": 0.0,
                },
                {
                    "provider": "priced",
                    "model": "big",
                    "input_per_million_usd": 1000,
                    "output_per_million_usd": 3.5,
                },
            ]
        },
    )
    assert "error" not in accepted
    assert accepted["result"]["prices"][1]["input_per_million_usd"] == 1000.0
    assert accepted["result"]["prices"][1]["output_per_million_usd"] == 3.5

    bad_values = [
        None,
        "",
        "3.5",
        "3,5",
        -0.01,
        float("nan"),
        float("inf"),
        1_000_001,
        10**400,
    ]
    for bad in bad_values:
        response = handler(
            "rid-prices",
            {
                "prices": [
                    {
                        "provider": "p",
                        "model": "m",
                        "input_per_million_usd": bad,
                        "output_per_million_usd": 1,
                    }
                ]
            },
        )
        assert response["error"]["code"] == 4002, bad
        message = response["error"]["message"]
        assert "0" in message and "1000000" in message, (bad, message)
        assert "prices[0]" in message

    # Every rejected write left the accepted list intact.
    reread = server._methods["prism.usage.prices.get"]("rid-prices", {})["result"]
    assert reread["prices"] == accepted["result"]["prices"]


def test_limit_accepts_zero_and_large_values_and_rejects_unbounded_numbers(
    tmp_path, monkeypatch
):
    _use_profile(tmp_path, monkeypatch)
    handler = server._methods["prism.settings.set"]

    zero = handler("rid-settings", {"usage_limit_usd": 0})
    assert zero["result"]["settings"]["usage_limit_usd"] == 0.0

    large = handler("rid-settings", {"usage_limit_usd": 1000})
    assert large["result"]["settings"]["usage_limit_usd"] == 1000.0

    for bad in (-0.01, 1_000_001, 10**400, "5", float("nan")):
        response = handler("rid-settings", {"usage_limit_usd": bad})
        assert response["error"]["code"] == 4002, bad
        assert "0 to 1000000" in response["error"]["message"]

    # The rejected writes did not clear the stored limit.
    settings = server._methods["prism.settings.get"](
        "rid-settings", {"include_providers": False}
    )["result"]["settings"]
    assert settings["usage_limit_usd"] == 1000.0


def test_prices_contract_rejects_an_unknown_field():
    from tui_gateway.contracts import METHODS
    from tui_gateway.contracts.registry import validate_params

    _, problem = validate_params(
        METHODS["prism.usage.prices.set"],
        {"prices": [], "currency": "EUR"},
    )
    assert problem is not None
    assert "currency" in problem
