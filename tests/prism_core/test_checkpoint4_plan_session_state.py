from __future__ import annotations

import json
from dataclasses import dataclass, field

import pytest

from prism_core.contracts import Capability, ModeId, ResultStatus
from prism_core.plan import PlanPhase, PrismPlan
from prism_core.session import PrismSessionAdapter, PrismSessionMetadata


@dataclass
class FakeSessionDB:
    rows: dict[str, dict] = field(default_factory=dict)

    def create_session(self, session_id: str, source: str, **kwargs) -> str:
        self.rows.setdefault(session_id, {"id": session_id, "source": source, **kwargs})
        return session_id

    def get_session(self, session_id: str):
        return self.rows.get(session_id)

    def update_session_meta(self, session_id: str, model_config_json: str, model=None) -> None:
        self.rows[session_id]["model_config"] = model_config_json


def make_adapter(db=None):
    return PrismSessionAdapter(db or FakeSessionDB(), prism_home="/tmp/prism-home")


def test_plan_contains_lifecycle_metadata_and_draft_inspect_are_side_effect_free():
    adapter = make_adapter()
    plan = PrismPlan.draft(
        mode_id=ModeId.UNIVERSAL,
        mode_version="1.0",
        owner="user-1",
        requested_capabilities=(Capability.FILE_WRITE,),
        target_metadata={"root": "/tmp/target"},
    )

    assert plan.plan_id
    assert plan.phase is PlanPhase.DRAFT
    assert plan.inspect().phase is PlanPhase.INSPECT
    assert plan.inspect().side_effects == ()
    assert plan.phase is PlanPhase.DRAFT


def test_side_effect_without_approval_is_pending_and_never_runs():
    plan = PrismPlan.draft(
        mode_id=ModeId.UNIVERSAL, mode_version="1.0", owner="u",
        requested_capabilities=(Capability.FILE_WRITE,), target_metadata={}
    ).inspect()
    ran = []

    outcome = plan.execute(lambda: ran.append("ran"), approved=False)

    assert outcome.status is ResultStatus.PENDING_APPROVAL
    assert ran == []
    assert outcome.next_action == "approve"


def test_failed_verification_and_missing_receipt_are_not_success():
    plan = PrismPlan.draft(
        mode_id=ModeId.UNIVERSAL, mode_version="1.0", owner="u",
        requested_capabilities=(Capability.FILE_WRITE,), target_metadata={}
    ).inspect().approve()
    executed = plan.execute(lambda: {"changed_files": ("a.txt",), "tool_summary": ("write",)})

    failed = executed.verify(receipt="r-1", evidence=("diff",), passed=False)
    assert failed.status is ResultStatus.FAILED
    missing = executed.verify(receipt=None, evidence=(), passed=True)
    assert missing.status is ResultStatus.NOT_VERIFIED


def test_success_report_has_evidence_receipt_files_tools_and_next_action():
    plan = PrismPlan.draft(
        mode_id=ModeId.UNIVERSAL, mode_version="1.0", owner="u",
        requested_capabilities=(Capability.FILE_WRITE,), target_metadata={}
    ).inspect().approve()
    executed = plan.execute(lambda: {"changed_files": ("a.txt",), "tool_summary": ("write",)})
    reported = executed.verify(receipt="r-1", evidence=("diff",), passed=True).report("review")

    assert reported.status is ResultStatus.SUCCESS
    assert reported.evidence == ("diff",)
    assert reported.receipt == "r-1"
    assert reported.changed_files == ("a.txt",)
    assert reported.tool_summary == ("write",)
    assert reported.next_action == "review"


def test_session_metadata_is_namespaced_and_does_not_store_credentials():
    db = FakeSessionDB()
    adapter = PrismSessionAdapter(db, prism_home="/tmp/prism-a")
    adapter.ensure_session("s1", PrismSessionMetadata("universal", "1.0", "turn-1"))
    adapter.save_mode_state("s1", {"checkpoint": "p1", "token": "must-not-persist"})

    row = db.rows["s1"]
    assert "credentials" not in row
    assert "must-not-persist" not in row["model_config"]
    assert adapter.load_mode_state("s1") == {"checkpoint": "p1"}


def test_session_public_state_redacts_common_credential_key_variants():
    db = FakeSessionDB()
    adapter = PrismSessionAdapter(db, prism_home="/tmp/prism-a")
    secrets = ("access-canary", "client-canary", "auth-canary", "refresh-canary", "key-canary")
    adapter.save_mode_state("s1", {
        "access_token": secrets[0],
        "client_secret": secrets[1],
        "Authorization": f"Bearer {secrets[2]}",
        "nested": {
            "refresh-token": secrets[3],
            "apiKey": secrets[4],
            "visible": "keep-me",
        },
    })

    rendered = db.rows["s1"]["model_config"]
    assert all(secret not in rendered for secret in secrets)
    assert adapter.load_mode_state("s1") == {"nested": {"visible": "keep-me"}}


def test_session_public_state_redacts_access_key_spellings_and_embedded_credentials():
    db = FakeSessionDB()
    adapter = PrismSessionAdapter(db, prism_home="/tmp/prism-a")
    secrets = (
        "snake-access-key-canary",
        "camel-access-key-canary",
        "dash-access-key-canary",
        "embedded-access-key-canary",
        "bearer-access-key-canary",
        "serialized-access-key-canary",
    )

    adapter.save_mode_state("s1", {
        "access_key": secrets[0],
        "accessKey": secrets[1],
        "access-key": secrets[2],
        "log": f"request failed: accessKey={secrets[3]}",
        "diagnostic": f"upstream replied Authorization: Bearer {secrets[4]}",
        "serialized": f'{{"accessKey":"{secrets[5]}","note":"keep-serialized"}}',
        "benign": "keep-benign",
        "key": "keep-benign-key",
        "metadata": {"key": "keep-nested-key"},
    })

    persisted = db.rows["s1"]["model_config"]
    public = adapter.load_mode_state("s1")
    leaked = [index for index, secret in enumerate(secrets) if secret in persisted]
    assert not leaked, f"raw canaries persisted at indexes {leaked}"
    assert all(secret not in repr(public) for secret in secrets)
    assert public["benign"] == "keep-benign"
    assert public["key"] == "keep-benign-key"
    assert public["metadata"] == {"key": "keep-nested-key"}
    assert public["log"] == "request failed: accessKey=[REDACTED]"
    assert public["diagnostic"] == "upstream replied Authorization: [REDACTED]"
    assert public["serialized"] == '{"note":"keep-serialized"}'


@pytest.mark.parametrize("scheme", ("Negotiate", "Digest", "CustomScheme"))
def test_session_redacts_arbitrary_authorization_schemes(scheme):
    db = FakeSessionDB()
    adapter = PrismSessionAdapter(db, prism_home="/tmp/prism-a")
    secret = "authorization-canary"
    adapter.save_mode_state("s1", {
        "diagnostic": f"Authorization: {scheme} {secret}"
    })

    persisted = db.rows["s1"]["model_config"]
    assert secret not in persisted
    assert adapter.load_mode_state("s1")["diagnostic"] == "Authorization: [REDACTED]"


def test_session_preserves_already_redacted_authorization_value():
    adapter = make_adapter()
    adapter.save_mode_state("s1", {"diagnostic": "Authorization: ***"})

    assert adapter.load_mode_state("s1")["diagnostic"] == "Authorization: ***"


def test_session_round_trip_keeps_benign_author_and_oauth_provider_keys():
    db = FakeSessionDB()
    adapter = PrismSessionAdapter(db, prism_home="/tmp/prism-a")
    adapter.save_mode_state("s1", {
        "author": "researcher",
        "oauth_provider": "northstar",
        "access_token": "credential-canary",
        "apiKey": "credential-canary",
    })

    assert "credential-canary" not in db.rows["s1"]["model_config"]
    assert adapter.load_mode_state("s1") == {
        "author": "researcher",
        "oauth_provider": "northstar",
    }

    adapter.record_mode_switch("s1", from_mode="research", to_mode="coder", turn_id="turn-next")
    assert adapter.load_mode_state("s1")["author"] == "researcher"
    assert adapter.load_mode_state("s1")["oauth_provider"] == "northstar"


@pytest.mark.parametrize("layout", ("namespaced", "legacy"))
def test_legacy_session_reads_are_sanitized_and_updates_do_not_repersist_canaries(layout):
    db = FakeSessionDB()
    adapter = PrismSessionAdapter(db, prism_home="/tmp/prism-a")
    secrets = (
        "legacy-access-key-canary",
        "legacy-inline-key-canary",
        "legacy-serialized-key-canary",
        "legacy-switch-secret-canary",
    )
    namespace = {
        "home": "/tmp/prism-a",
        "mode_state": {
            "accessKey": secrets[0],
            "diagnostic": f"migration recorded access_key={secrets[1]}",
            "serialized": f'{{"apiKey":"{secrets[2]}","note":"keep-legacy-json"}}',
            "visible": "keep-legacy-state",
        },
        "mode_switches": [
            {"client_secret": secrets[3], "to": "research", "turn_id": "keep-turn"}
        ],
    }
    config = (
        {"prism_namespaces": {"/tmp/prism-a": namespace}, "prism": namespace}
        if layout == "namespaced"
        else {"prism": namespace}
    )
    db.rows[layout] = {"id": layout, "source": "legacy", "model_config": json.dumps(config)}

    internal = adapter._read(layout)
    public = adapter.load_mode_state(layout)
    assert all(secret not in repr(internal) for secret in secrets)
    assert all(secret not in repr(public) for secret in secrets)
    assert internal["mode_state"]["visible"] == "keep-legacy-state"
    assert public["visible"] == "keep-legacy-state"
    assert public["mode_switches"] == [{"to": "research", "turn_id": "keep-turn"}]
    assert public["serialized"] == '{"note":"keep-legacy-json"}'

    adapter.record_mode_switch(
        layout, from_mode="research", to_mode="coder", turn_id="turn-next"
    )
    persisted = db.rows[layout]["model_config"]
    assert all(secret not in persisted for secret in secrets)


def test_two_homes_do_not_share_state_and_mode_switch_is_turn_boundary_audited():
    a, b = FakeSessionDB(), FakeSessionDB()
    first = PrismSessionAdapter(a, prism_home="/tmp/a")
    second = PrismSessionAdapter(b, prism_home="/tmp/b")
    first.save_mode_state("s1", {"value": "a"})
    assert second.load_mode_state("s1") is None

    first.record_mode_switch("s1", from_mode="universal", to_mode="coder", turn_id="turn-2")
    assert first.load_mode_state("s1")["mode_switches"] == [
        {"from": "universal", "to": "coder", "turn_id": "turn-2"}
    ]
