from __future__ import annotations

import pytest

from prism_core.contracts import AccessDecision, ApprovalPolicy, Capability, ValidationError


def test_approval_policy_cannot_lower_global_safety_floor() -> None:
    with pytest.raises(ValidationError):
        ApprovalPolicy(decisions={Capability.FILE_DELETE: AccessDecision.ALLOW})


def test_document_write_approval_cannot_be_lowered() -> None:
    with pytest.raises(ValidationError):
        ApprovalPolicy(decisions={Capability.DOCUMENT_WRITE: AccessDecision.ALLOW})
