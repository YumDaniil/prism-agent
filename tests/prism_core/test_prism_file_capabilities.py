from prism_core.contracts import AccessDecision, Capability, ModeId
from prism_modes.registry import PRODUCTION_MODE_REGISTRY


def test_universal_file_deletion_is_available_only_behind_approval():
    definition = PRODUCTION_MODE_REGISTRY.get(ModeId.UNIVERSAL)

    assert Capability.FILE_DELETE in definition.allowed_capabilities
    assert definition.approval_policy.decisions[Capability.FILE_DELETE] is AccessDecision.APPROVAL_REQUIRED
