"""0.1.6.3: model-facing descriptions must match the live auto-approval switch.

The owner's global switch can remove every Prism confirmation card.  A tool
description that keeps promising "one-time approval" then makes the model wait
for a decision nobody is asked to make, so each surface reports the real path.
"""

from __future__ import annotations

import pytest

WITH_CONFIRMATION = "с подтверждением"
WITHOUT_CONFIRMATION = "без подтверждения (автоодобрение включено)"


@pytest.fixture(autouse=True)
def _reset_switch():
    from tools.prism_auto_approve import reset_auto_approval_state

    reset_auto_approval_state()
    yield
    reset_auto_approval_state()


def _set_auto_approval(enabled: bool) -> None:
    from tools.prism_auto_approve import set_auto_approve_all_actions

    assert set_auto_approve_all_actions(enabled, source="test") is enabled


def test_terminal_description_follows_the_switch():
    from tools import prism_terminal_tool

    manual = prism_terminal_tool._terminal_description()
    assert WITH_CONFIRMATION in manual
    assert WITHOUT_CONFIRMATION not in manual

    _set_auto_approval(True)
    automatic = prism_terminal_tool._terminal_description()
    assert WITHOUT_CONFIRMATION in automatic
    assert WITH_CONFIRMATION not in automatic
    # The rest of the contract is not conditional.
    assert "Read-only commands" in automatic
    assert "Network access is denied" in automatic


def test_terminal_registry_definition_follows_the_switch():
    import tools.prism_terminal_tool  # noqa: F401 - registers the tool
    from tools.registry import registry

    _set_auto_approval(False)
    [manual] = registry.get_definitions({"prism_terminal"})
    assert WITH_CONFIRMATION in manual["function"]["description"]

    _set_auto_approval(True)
    [automatic] = registry.get_definitions({"prism_terminal"})
    assert WITHOUT_CONFIRMATION in automatic["function"]["description"]
    assert WITH_CONFIRMATION not in automatic["function"]["description"]


def test_git_description_follows_the_switch():
    from tools import prism_ops_git

    manual = prism_ops_git._schema_description()
    assert WITH_CONFIRMATION in manual
    assert WITHOUT_CONFIRMATION not in manual

    _set_auto_approval(True)
    automatic = prism_ops_git._schema_description()
    assert WITHOUT_CONFIRMATION in automatic
    assert WITH_CONFIRMATION not in automatic
    assert "confirm=true" in automatic  # the explicit gate is not auto-approved


def test_git_registry_definition_follows_the_switch():
    import tools.prism_ops_git  # noqa: F401 - registers the tool
    from tools.registry import registry

    _set_auto_approval(True)
    [automatic] = registry.get_definitions({"git"})
    assert WITHOUT_CONFIRMATION in automatic["function"]["description"]

    _set_auto_approval(False)
    [manual] = registry.get_definitions({"git"})
    assert WITH_CONFIRMATION in manual["function"]["description"]


def test_prism_toolset_descriptions_follow_the_switch():
    from toolsets import get_toolset

    for name in ("prism_system", "prism_terminal"):
        for include_registry in (False, True):
            text = get_toolset(name, include_registry=include_registry)["description"]
            assert "{approval}" not in text
            assert WITH_CONFIRMATION in text, (name, include_registry)
            assert WITHOUT_CONFIRMATION not in text

    _set_auto_approval(True)
    for name in ("prism_system", "prism_terminal"):
        for include_registry in (False, True):
            text = get_toolset(name, include_registry=include_registry)["description"]
            assert WITHOUT_CONFIRMATION in text, (name, include_registry)
            assert WITH_CONFIRMATION not in text
