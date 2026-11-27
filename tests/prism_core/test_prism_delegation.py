"""Prism delegation boundary: which modes may spawn subagents and how many.

The delegation tool is Hermes' ``delegate_task``; Prism exposes it through its own
``prism_delegate`` toolset so the grant is visible in ``prism.capabilities.list``
and can be switched off per mode in the app. Limits are deployment ceilings:
two parallel children, one level of nesting.
"""

from __future__ import annotations

import pytest

from prism_core.contracts import Capability
from prism_modes.registry import PRODUCTION_MODE_REGISTRY


def test_universal_and_coder_allow_delegation() -> None:
    for mode in ("universal", "coder"):
        definition = PRODUCTION_MODE_REGISTRY.get(mode)
        assert Capability.DELEGATE in definition.allowed_capabilities
        assert definition.approval_policy.decisions[Capability.DELEGATE].value == "allow"


def test_modes_without_a_delegation_grant_stay_without_it() -> None:
    for mode in ("research", "automation", "documents"):
        definition = PRODUCTION_MODE_REGISTRY.get(mode)
        assert Capability.DELEGATE not in definition.allowed_capabilities
        assert Capability.DELEGATE not in definition.approval_policy.decisions


def test_delegate_capability_maps_to_the_prism_delegate_toolset() -> None:
    from prism_core.adapters.hermes_compat import _capabilities_to_toolsets

    toolsets = _capabilities_to_toolsets(frozenset({Capability.DELEGATE}), False, False)
    assert "prism_delegate" in toolsets

    # Idempotent: a second turn must not duplicate the toolset.
    again = _capabilities_to_toolsets(frozenset({Capability.DELEGATE, Capability.FILE_READ}), False, False)
    assert again.count("prism_delegate") == 1


def test_prism_delegate_toolset_resolves_to_delegate_task() -> None:
    from prism_core.adapters.hermes_compat import _capabilities_to_toolsets
    from toolsets import resolve_toolset

    _capabilities_to_toolsets(frozenset({Capability.DELEGATE}), False, False)
    assert resolve_toolset("prism_delegate", include_registry=False) == ["delegate_task"]


def test_without_the_grant_no_delegation_toolset_is_exposed() -> None:
    from prism_core.adapters.hermes_compat import _capabilities_to_toolsets

    toolsets = _capabilities_to_toolsets(frozenset({Capability.FILE_READ}), False, False)
    assert "prism_delegate" not in toolsets
    assert "delegation" not in toolsets


def test_concurrency_ceiling_caps_the_config_value(monkeypatch) -> None:
    from tools import delegate_tool_config

    monkeypatch.setattr(delegate_tool_config, "_cfg", lambda: {"max_concurrent_children": 10})
    monkeypatch.setenv("PRISM_DELEGATION_MAX_CONCURRENT", "2")
    assert delegate_tool_config._get_max_concurrent_children() == 2


def test_concurrency_ceiling_never_raises_a_smaller_config(monkeypatch) -> None:
    from tools import delegate_tool_config

    monkeypatch.setattr(delegate_tool_config, "_cfg", lambda: {"max_concurrent_children": 1})
    monkeypatch.setenv("PRISM_DELEGATION_MAX_CONCURRENT", "2")
    assert delegate_tool_config._get_max_concurrent_children() == 1


def test_depth_ceiling_caps_the_config_value(monkeypatch) -> None:
    from tools import delegate_tool_config

    monkeypatch.setattr(delegate_tool_config, "_cfg", lambda: {"max_spawn_depth": 5})
    monkeypatch.setenv("PRISM_DELEGATION_MAX_DEPTH", "1")
    assert delegate_tool_config._get_max_spawn_depth() == 1


def test_invalid_ceiling_is_ignored(monkeypatch) -> None:
    from tools import delegate_tool_config

    monkeypatch.setattr(delegate_tool_config, "_cfg", lambda: {})
    monkeypatch.setenv("PRISM_DELEGATION_MAX_DEPTH", "not-a-number")
    assert delegate_tool_config._get_max_spawn_depth() == 1


@pytest.mark.parametrize("env_value", ["0", "-3"])
def test_non_positive_ceiling_is_floored_to_one(monkeypatch, env_value: str) -> None:
    from tools import delegate_tool_config

    monkeypatch.setattr(delegate_tool_config, "_cfg", lambda: {"max_concurrent_children": 10})
    monkeypatch.setenv("PRISM_DELEGATION_MAX_CONCURRENT", env_value)
    assert delegate_tool_config._get_max_concurrent_children() == 1
