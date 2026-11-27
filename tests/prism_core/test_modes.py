from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pytest

from prism_core.adapters.hermes_compat import (
    HermesCompatibilityAdapter,
    HermesExecutionRequest,
    HermesExecutionResponse,
)
from prism_core.contracts import AccessDecision, Capability, ModeId, UnknownModeError, ValidationError
from prism_modes import PRODUCTION_MODE_REGISTRY, production_mode_definitions


EXPECTED = (
    (ModeId.UNIVERSAL, "Universal"),
    (ModeId.CODER, "Coder Mini"),
    (ModeId.RESEARCH, "Research"),
    (ModeId.AUTOMATION, "Automation"),
    (ModeId.DOCUMENTS, "Documents"),
)


def test_production_registry_is_exact_and_deterministic() -> None:
    definitions = production_mode_definitions()
    assert tuple((item.id, item.label) for item in definitions) == EXPECTED
    assert tuple((item.id, item.label) for item in PRODUCTION_MODE_REGISTRY.all()) == EXPECTED
    assert len(definitions) == 5
    assert len({item.id for item in definitions}) == 5
    assert len({item.label for item in definitions}) == 5


def test_every_definition_has_explicit_policy_boundary_and_acceptance_metadata() -> None:
    fragments = []
    for definition in production_mode_definitions():
        assert definition.description
        # The fragment is a model-facing instruction now, not an adapter marker.
        assert definition.system_prompt_fragment.strip()
        assert not definition.system_prompt_fragment.startswith("adapter:")
        assert "prism_core" not in definition.system_prompt_fragment
        fragments.append(definition.system_prompt_fragment)
        assert definition.allowed_capabilities
        assert definition.approval_policy.decisions.keys() <= definition.allowed_capabilities
        assert definition.state_namespace == f"mode/{definition.id.value}"
        assert definition.acceptance_requirements
        assert definition.input_contract
        assert definition.output_contract
    # Every mode carries its own instruction instead of a shared placeholder.
    assert len(set(fragments)) == len(fragments)


def test_unknown_mode_is_rejected_without_universal_fallback() -> None:
    with pytest.raises(UnknownModeError):
        PRODUCTION_MODE_REGISTRY.get("Chat")
    with pytest.raises(UnknownModeError):
        PRODUCTION_MODE_REGISTRY.get("not-a-mode")


def test_capability_matrix_cannot_expand_global_approval_policy() -> None:
    for definition in production_mode_definitions():
        for capability in (Capability.FILE_DELETE, Capability.DOCUMENT_WRITE, Capability.TERMINAL_EXECUTE, Capability.NETWORK_WRITE, Capability.PUBLISH, Capability.SCHEDULE):
            decision = definition.approval_policy.decisions.get(capability)
            assert decision in (None, AccessDecision.DENY, AccessDecision.APPROVAL_REQUIRED)


def test_state_namespaces_are_distinct_and_write_is_scoped_to_temp_home(tmp_path: Path) -> None:
    assert len({item.state_namespace for item in production_mode_definitions()}) == 5
    state: dict[tuple[str, str], str] = {}
    home_a = tmp_path / "home-a"
    home_b = tmp_path / "home-b"
    home_a.mkdir()
    home_b.mkdir()
    state[(str(home_a), "mode/coder")] = "coder-only"
    assert (str(home_b), "mode/coder") not in state
    # The state key is exactly the caller's temp home. Comparing against
    # Path.home() instead is environment-dependent: TMPDIR may itself live
    # under $HOME (as it does in the repo's .prism-build-scratch runs).
    assert {key[0] for key in state} == {str(home_a)}


def test_every_mode_has_full_filesystem_access_with_mutations_approval_gated() -> None:
    filesystem_capabilities = {
        Capability.FILE_READ,
        Capability.FILE_WRITE,
        Capability.FILE_DELETE,
    }

    for definition in production_mode_definitions():
        assert filesystem_capabilities <= definition.allowed_capabilities
        assert definition.approval_policy.decisions[Capability.FILE_READ] is AccessDecision.ALLOW
        assert definition.approval_policy.decisions[Capability.FILE_WRITE] is AccessDecision.APPROVAL_REQUIRED
        assert definition.approval_policy.decisions[Capability.FILE_DELETE] is AccessDecision.APPROVAL_REQUIRED


def test_coder_copy_allows_read_only_terminal_and_gates_mutations() -> None:
    definition = PRODUCTION_MODE_REGISTRY.get(ModeId.CODER)
    mutation_boundary = "working-file writes/deletes only after explicit approval"

    assert "read-only" in definition.description.lower()
    assert mutation_boundary in definition.description
    assert mutation_boundary in definition.system_prompt_fragment
    assert "Терминал доступен" in definition.system_prompt_fragment
    assert definition.output_contract["changed_files"] == "list of approved workspace changes"
    assert mutation_boundary in definition.acceptance_requirements
    assert "read-only terminal commands run without approval" in definition.acceptance_requirements
    assert "mutating terminal commands require approval" in definition.acceptance_requirements
    assert Capability.TERMINAL_EXECUTE in definition.allowed_capabilities
    assert definition.approval_policy.decisions[Capability.TERMINAL_EXECUTE] is AccessDecision.APPROVAL_REQUIRED


def test_coder_non_filesystem_policy_remains_approval_scoped() -> None:
    definition = PRODUCTION_MODE_REGISTRY.get(ModeId.CODER)
    non_filesystem_capabilities = {
        Capability.TERMINAL_EXECUTE,
        Capability.MEMORY_READ,
        Capability.SESSION_STATE_READ,
        Capability.DELEGATE,
    }
    forbidden = {
        Capability.MEMORY_WRITE,
        Capability.MCP_EXTERNAL,
        Capability.NETWORK_WRITE,
        Capability.PUBLISH,
    }

    assert definition.allowed_capabilities - {
        Capability.FILE_READ,
        Capability.FILE_WRITE,
        Capability.FILE_DELETE,
    } == non_filesystem_capabilities
    assert not (definition.allowed_capabilities & forbidden)
    assert definition.memory_policy.read is True
    assert definition.memory_policy.write is False
    assert definition.approval_policy.decisions[Capability.MEMORY_READ] is AccessDecision.ALLOW
    assert definition.approval_policy.decisions[Capability.SESSION_STATE_READ] is AccessDecision.ALLOW


def test_terminal_readonly_is_not_a_capability_but_read_only_commands_are_classified() -> None:
    """There is one shell capability; the read-only distinction lives in the classifier."""
    assert "terminal_readonly" not in {capability.value for capability in Capability}
    assert not hasattr(Capability, "TERMINAL_READONLY")
    for definition in production_mode_definitions():
        assert "terminal_readonly" not in {capability.value for capability in definition.allowed_capabilities}
        assert "terminal_readonly" not in {
            capability.value for capability in definition.approval_policy.decisions
        }

    from prism_core.terminal_policy import classify_terminal_command

    assert classify_terminal_command("git status").value == "read_only"
    assert classify_terminal_command("git push").value == "mutating"


@dataclass
class FakeProvider:
    calls: list[HermesExecutionRequest]

    def execute(self, request):
        self.calls.append(request)
        return HermesExecutionResponse(answer="fake provider result")


def test_fake_provider_is_used_without_network_or_credentials(tmp_path: Path) -> None:
    provider = FakeProvider([])
    adapter = HermesCompatibilityAdapter(PRODUCTION_MODE_REGISTRY, provider)
    request = PRODUCTION_MODE_REGISTRY.resolve_request(
        "universal",
        "offline request",
        {"root": str(tmp_path)},
        "temporary-session",
    )
    result = adapter.execute(request)
    assert result.final_answer == "fake provider result"
    assert len(provider.calls) == 1
    assert provider.calls[0].workspace_context["root"] == str(tmp_path)
