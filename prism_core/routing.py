"""Turn-boundary mode selection for the Prism core."""

from __future__ import annotations

from .contracts import ModeDefinition, ModeId, ModeRequest
from .registry import ModeRegistry


class ModeRouter:
    """Resolve explicit modes and apply pending switches only at turn start."""

    def __init__(self, registry: ModeRegistry) -> None:
        self._registry = registry
        self._active = registry.get(ModeId.UNIVERSAL)
        self._pending: ModeDefinition | None = None

    def resolve_mode(self, mode_id: str | ModeId | None) -> ModeDefinition:
        # None is the only value that means "use the product default".
        return self._registry.get(ModeId.UNIVERSAL if mode_id is None else mode_id)

    @property
    def active_mode(self) -> ModeDefinition:
        return self._active

    def request_switch(self, mode_id: str | ModeId) -> None:
        self._pending = self.resolve_mode(mode_id)

    def begin_turn(self) -> ModeDefinition:
        if self._pending is not None:
            self._active = self._pending
            self._pending = None
        return self._active

    def resolve_request(
        self,
        mode_id: str | ModeId | None,
        user_input: str,
        workspace_context: dict,
        session_id: str,
        *,
        requested_capabilities=frozenset(),
        plan_context=None,
    ) -> ModeRequest:
        definition = self.resolve_mode(mode_id)
        return self._registry.resolve_request(
            definition.id,
            user_input,
            workspace_context,
            session_id,
            requested_capabilities=requested_capabilities,
            plan_context=plan_context,
        )


__all__ = ["ModeRouter"]