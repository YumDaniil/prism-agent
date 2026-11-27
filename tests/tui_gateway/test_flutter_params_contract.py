"""Shape-lock the payloads the Flutter client sends for the four methods that
regressed in 0.1.10 (``docs/design/contract-audit-0.1.10.md``).

The Dart call sites are the source of these literals:

* ``lib/core/tool_catalog.dart`` — ``tools.list`` with no ``include_disabled``;
* ``lib/core/settings_controller.dart`` — ``prism.provider.save_key`` with
  ``activate``/``model`` and ``prism.model.catalog`` with ``provider``;
* ``lib/core/chat_controller.dart`` — ``prism.route.get`` with
  ``include_models`` and ``prism.search.messages`` with ``query``/``limit``.

``Params`` is ``extra="forbid"``: a schema that loses one of these fields
answers 4000 before the handler runs. This test fails on the Core side instead.
"""

from __future__ import annotations

import pytest

from tui_gateway.contracts import METHODS
from tui_gateway.contracts.registry import validate_params


@pytest.mark.parametrize(
    ("method", "payload"),
    [
        ("tools.list", {}),
        (
            "prism.provider.save_key",
            {
                "provider": "commandcode",
                "api_key": "test-key",
                "activate": True,
                "model": "deepseek-v4.1-flash",
            },
        ),
        (
            "prism.model.catalog",
            {"refresh": True, "provider": "commandcode"},
        ),
        ("prism.route.get", {"include_models": True}),
        (
            "prism.search.messages",
            {"query": "ab", "limit": 50},
        ),
        ("prism.diagnostics.errors", {"period": "day"}),
        ("prism.diagnostics.check", {}),
    ],
)
def test_the_flutter_payload_passes_the_real_schema(method: str, payload: dict) -> None:
    assert method in METHODS
    params, problem = validate_params(METHODS[method], payload)
    assert problem is None, problem
    assert params == payload


def test_tools_list_still_rejects_the_retired_include_disabled() -> None:
    _, problem = validate_params(METHODS["tools.list"], {"include_disabled": True})
    assert problem is not None
    assert problem.startswith("invalid params for tools.list: include_disabled:")


def test_save_key_keeps_the_activation_fields_the_handler_reads() -> None:
    fields = METHODS["prism.provider.save_key"].params.model_fields
    assert {"provider", "api_key", "activate", "model"} <= set(fields)


def test_model_catalog_keeps_the_provider_branch() -> None:
    fields = METHODS["prism.model.catalog"].params.model_fields
    assert "provider" in fields
