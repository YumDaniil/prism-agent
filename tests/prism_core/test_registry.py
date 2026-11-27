from __future__ import annotations

import pytest

from prism_core.contracts import ModeId, UnknownModeError, ValidationError
from prism_core.registry import ModeRegistry
from tests.prism_core.test_contracts import make_definition


def test_registry_is_stable_and_rejects_unknown_ids() -> None:
    registry = ModeRegistry((make_definition(ModeId.CODER), make_definition()))
    assert registry.ids() == (ModeId.CODER, ModeId.UNIVERSAL)
    assert registry.get("coder").label == "Coder Mini"
    with pytest.raises(UnknownModeError):
        registry.get("not-a-mode")


def test_registry_rejects_duplicate_ids_and_duplicate_labels() -> None:
    with pytest.raises(ValidationError):
        ModeRegistry((make_definition(), make_definition()))


def test_registry_does_not_fallback_unknown_request_to_universal() -> None:
    registry = ModeRegistry((make_definition(),))
    with pytest.raises(UnknownModeError):
        registry.resolve_request("missing", "hello", {}, "session-1")
