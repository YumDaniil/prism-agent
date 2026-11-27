"""The params the Flutter client sends must pass the gateway's 4000 gate.

0.1.10.27 sent ``provider`` (and ``model``) with every ``prism.execute`` turn.
``PrismExecuteParams`` inherits ``Params`` (``extra="forbid"``), so the gateway
answered before the handler ran::

    invalid params for prism.execute: provider: Extra inputs are not permitted

The fixture is shape-locked on the Dart side by
``apps/flutter/prism_agent/test/prism_contract_test.dart``; this test locks the
same bytes against the real Python schema, so the two sides cannot drift.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from prism_cli.main import register_prism_gateway_handlers
from tui_gateway import server
from tui_gateway.contracts import METHODS
from tui_gateway.contracts.registry import validate_params

register_prism_gateway_handlers(server)

REPO = Path(__file__).resolve().parents[2]
FIXTURE = (
    REPO
    / "apps"
    / "flutter"
    / "prism_agent"
    / "test"
    / "fixtures"
    / "prism_execute_params.json"
)


def _client_params() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))["params"]


def test_the_fixture_is_the_real_prism_execute_contract():
    assert "prism.execute" in METHODS
    params, problem = validate_params(METHODS["prism.execute"], _client_params())
    assert problem is None, problem
    assert params == _client_params()


def test_dispatch_answers_the_client_instead_of_4000(monkeypatch):
    """The real dispatch path (validate -> handler -> result check), no network."""
    monkeypatch.setitem(
        server._methods,
        "prism.execute",
        lambda rid, params: server._ok(
            rid, {"status": "success", "final_answer": "contract ok"}
        ),
    )
    response = server.handle_request(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "prism.execute",
            "params": _client_params(),
        }
    )

    assert "error" not in response, response["error"]
    assert response["result"]["status"] == "success"


@pytest.mark.parametrize("extra", ["provider", "model"])
def test_provider_and_model_are_the_keys_this_release_removes(extra):
    """Documents the root cause: either key answers 4000 before the handler."""
    params = dict(_client_params(), **{extra: "commandcode/deepseek-v4.1-flash"})
    _, problem = validate_params(METHODS["prism.execute"], params)

    assert problem is not None
    assert problem.startswith(f"invalid params for prism.execute: {extra}:")
    assert "Extra inputs are not permitted" in problem
