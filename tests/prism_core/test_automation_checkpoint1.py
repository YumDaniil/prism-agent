from __future__ import annotations

from pathlib import Path

from prism_core.automation import AutomationPlan, AutomationRunner, ActionKind
from prism_core.contracts import Capability, ResultStatus


def test_minimal_automation_preview_is_stable_and_side_effect_free(tmp_path: Path) -> None:
    target = tmp_path / "note.txt"
    plan = AutomationPlan.create(
        owner="test",
        workspace=tmp_path,
        actions=(
            {
                "id": "write-note",
                "kind": ActionKind.FILE_WRITE,
                "target": "note.txt",
                "content": "hello",
                "capability": Capability.FILE_WRITE,
            },
        ),
    )

    result = AutomationRunner().preview(plan)

    assert result.status is ResultStatus.PENDING_APPROVAL
    assert result.plan_hash == plan.plan_hash
    assert not target.exists()
