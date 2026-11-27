"""Deterministic, explicit registry boundary for Prism modes."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from types import MappingProxyType

from .attachments import PrismAttachment
from .contracts import GenerationSettings, ModeDefinition, ModeId, ModeRequest, UnknownModeError, ValidationError


class ModeRegistry:
    """Immutable lookup surface; production callers provide an explicit table."""

    def __init__(self, definitions: Iterable[ModeDefinition]) -> None:
        ordered = tuple(definitions)
        if not ordered:
            raise ValidationError("mode registry cannot be empty")
        if any(not isinstance(item, ModeDefinition) for item in ordered):
            raise ValidationError("registry entries must be ModeDefinition instances")
        ids = tuple(item.id for item in ordered)
        labels = tuple(item.label for item in ordered)
        if len(set(ids)) != len(ids):
            raise ValidationError("mode registry contains duplicate ids")
        if len(set(labels)) != len(labels):
            raise ValidationError("mode registry contains duplicate labels")
        self._definitions = ordered
        self._by_id = MappingProxyType({item.id: item for item in ordered})

    def all(self) -> tuple[ModeDefinition, ...]:
        return self._definitions

    def ids(self) -> tuple[ModeId, ...]:
        return tuple(item.id for item in self._definitions)

    def to_dict(self) -> tuple[dict, ...]:
        """Return a deterministic, JSON-compatible public registry snapshot."""
        return tuple(
            {
                "id": definition.id.value,
                "label": definition.label,
                "description": definition.description,
                "version": definition.version,
                "state_namespace": definition.state_namespace,
                "allowed_capabilities": tuple(sorted(item.value for item in definition.allowed_capabilities)),
            }
            for definition in self._definitions
        )

    def get(self, mode_id: str | ModeId) -> ModeDefinition:
        normalized = ModeId.from_value(mode_id)
        try:
            return self._by_id[normalized]
        except KeyError as exc:
            raise UnknownModeError(f"mode is not registered: {normalized.value!r}") from exc

    def resolve_request(
        self,
        mode_id: str | ModeId,
        user_input: str,
        workspace_context: dict,
        session_id: str,
        *,
        requested_capabilities=frozenset(),
        plan_context=None,
        mode_version=None,
        generation_settings: GenerationSettings | Mapping | None = None,
        attachments: tuple[PrismAttachment, ...] = (),
        action_id: str | None = None,
    ) -> ModeRequest:
        definition = self.get(mode_id)
        request = ModeRequest(
            user_input=user_input,
            mode_id=definition.id,
            workspace_context=workspace_context,
            session_id=session_id,
            requested_capabilities=requested_capabilities,
            plan_context=plan_context,
            mode_version=mode_version,
            generation_settings=GenerationSettings.from_mapping(generation_settings),
            attachments=attachments,
            action_id=action_id,
        )
        request.validate_against(definition)
        return request


__all__ = ["ModeRegistry"]
