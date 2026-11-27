from __future__ import annotations

from dataclasses import replace
from types import MappingProxyType

import pytest

from prism_core.contracts import (
    AccessDecision,
    ApprovalPolicy,
    Capability,
    GenerationSettings,
    MemoryPolicy,
    ModeDefinition,
    ModeId,
    ModeRequest,
    ModeResult,
    REASONING_LEVEL_INPUTS,
    REASONING_LEVELS,
    ResultStatus,
    ValidationError,
    normalize_reasoning_level,
)


def make_definition(mode_id: ModeId = ModeId.UNIVERSAL) -> ModeDefinition:
    return ModeDefinition(
        id=mode_id,
        label=mode_id.label,
        description="Contract test mode",
        version="1.0.0",
        system_prompt_fragment="test mode fragment",
        allowed_capabilities=frozenset({Capability.FILE_READ}),
        approval_policy=ApprovalPolicy(
            decisions={Capability.FILE_READ: AccessDecision.ALLOW},
        ),
        memory_policy=MemoryPolicy(read=True, write=False, provenance_required=False),
        state_namespace=f"mode/{mode_id.value}",
        input_contract={"user_input": "string"},
        output_contract={"final_answer": "string"},
        supports_plan=True,
        supports_mode_switch=True,
        acceptance_requirements=("offline contract test",),
    )


def test_mode_id_accepts_only_stable_lowercase_values() -> None:
    assert tuple(item.value for item in ModeId) == (
        "universal",
        "coder",
        "research",
        "automation",
        "documents",
    )
    with pytest.raises(ValidationError):
        ModeId.from_value("unknown")


def test_coder_product_label_changes_without_changing_stable_id_or_legacy_input() -> None:
    assert ModeId.CODER.value == "coder"
    assert ModeId.CODER.label == "Coder Mini"

    legacy_definition = replace(make_definition(ModeId.CODER), label="Coder")

    assert legacy_definition.id is ModeId.CODER
    assert legacy_definition.label == "Coder Mini"


def test_mode_definition_is_immutable_and_normalizes_collections() -> None:
    definition = make_definition()
    assert isinstance(definition.allowed_capabilities, frozenset)
    assert isinstance(definition.input_contract, MappingProxyType)
    with pytest.raises(AttributeError):
        definition.label = "Changed"
    with pytest.raises(TypeError):
        definition.input_contract["new"] = "value"


def test_request_cannot_grant_capability_not_in_definition() -> None:
    request = ModeRequest(
        user_input="read this",
        mode_id=ModeId.UNIVERSAL,
        workspace_context={"root": "/tmp/workspace"},
        session_id="session-1",
        requested_capabilities=frozenset({Capability.FILE_WRITE}),
    )
    with pytest.raises(ValidationError):
        request.validate_against(make_definition())


def test_result_preserves_mode_metadata_and_verification_status() -> None:
    result = ModeResult(
        status=ResultStatus.NOT_VERIFIED,
        final_answer="Action requires verification",
        mode_id=ModeId.UNIVERSAL,
        mode_version="1.0.0",
        verification_status="not_verified",
        errors=("verification missing",),
    )
    assert result.mode_id is ModeId.UNIVERSAL
    assert result.status is ResultStatus.NOT_VERIFIED


@pytest.mark.parametrize("level", ["off", "low", "medium", "high", "xhigh", "max"])
def test_generation_settings_accept_every_applied_reasoning_level(level: str) -> None:
    assert GenerationSettings(reasoning_effort=level).reasoning_effort == level
    assert GenerationSettings.from_mapping({"reasoning_effort": level}).reasoning_effort == level


def test_generation_settings_normalize_the_ultra_alias_to_max() -> None:
    assert GenerationSettings(reasoning_effort="ultra").reasoning_effort == "max"
    assert GenerationSettings.from_mapping({"reasoning_effort": "ultra"}).reasoning_effort == "max"
    assert normalize_reasoning_level("ultra") == "max"
    # "auto" is a sentinel, not a level: it stays untouched.
    assert GenerationSettings().reasoning_effort == "auto"


def test_reasoning_vocabulary_is_identical_in_both_directions() -> None:
    assert REASONING_LEVELS == ("off", "low", "medium", "high", "xhigh", "max")
    assert REASONING_LEVEL_INPUTS == REASONING_LEVELS + ("ultra",)
    assert normalize_reasoning_level(None) is None
    for level in REASONING_LEVELS:
        assert normalize_reasoning_level(level) == level
    with pytest.raises(ValidationError):
        normalize_reasoning_level("extreme")
    with pytest.raises(ValidationError):
        normalize_reasoning_level(3)


def test_generation_settings_reject_an_unknown_reasoning_level() -> None:
    with pytest.raises(ValidationError):
        GenerationSettings(reasoning_effort="extreme")
    with pytest.raises(ValidationError):
        GenerationSettings(reasoning_effort="")


def test_mode_result_reports_the_normalized_applied_level() -> None:
    result = ModeResult(
        status=ResultStatus.SUCCESS,
        final_answer="done",
        mode_id=ModeId.UNIVERSAL,
        mode_version="1.0.0",
        reasoning_level="ultra",
        reasoning_level_status="applied",
    )

    assert result.reasoning_level == "max"
    with pytest.raises(ValidationError):
        ModeResult(
            status=ResultStatus.SUCCESS,
            final_answer="done",
            mode_id=ModeId.UNIVERSAL,
            mode_version="1.0.0",
            reasoning_level="extreme",
            reasoning_level_status="applied",
        )
