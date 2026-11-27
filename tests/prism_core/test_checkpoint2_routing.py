"""Checkpoint 2 routing acceptance tests, written before routing code."""

from __future__ import annotations

import pytest

from prism_core.contracts import ModeId, UnknownModeError
from prism_core.routing import ModeRouter
from prism_modes import PRODUCTION_MODE_REGISTRY


def test_registry_is_exactly_five_public_modes_and_serializable() -> None:
    assert tuple(PRODUCTION_MODE_REGISTRY.ids()) == tuple(ModeId)
    assert len(PRODUCTION_MODE_REGISTRY.all()) == 5
    payload = PRODUCTION_MODE_REGISTRY.to_dict()
    assert tuple(item["id"] for item in payload) == tuple(item.value for item in ModeId)
    assert payload[0]["version"] == "1.0.0"


def test_mode_omission_defaults_to_universal_but_invalid_explicit_mode_rejects() -> None:
    router = ModeRouter(PRODUCTION_MODE_REGISTRY)
    assert router.resolve_mode(None).id is ModeId.UNIVERSAL
    with pytest.raises(UnknownModeError):
        router.resolve_mode("not-a-mode")


def test_mode_switch_is_deferred_until_next_turn_boundary() -> None:
    router = ModeRouter(PRODUCTION_MODE_REGISTRY)
    first = router.begin_turn()
    assert first.id is ModeId.UNIVERSAL
    router.request_switch("coder")
    assert router.active_mode.id is ModeId.UNIVERSAL
    assert first.system_prompt_fragment == router.active_mode.system_prompt_fragment
    second = router.begin_turn()
    assert second.id is ModeId.CODER
    assert second.system_prompt_fragment != first.system_prompt_fragment


def test_explicit_mode_metadata_is_preserved_through_routing() -> None:
    router = ModeRouter(PRODUCTION_MODE_REGISTRY)
    request = router.resolve_request("universal", "hello", {}, "s1")
    assert request.mode_id is ModeId.UNIVERSAL
    assert router.resolve_mode(request.mode_id).version == "1.0.0"
