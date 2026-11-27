"""0.1.7.4: every automatic approval explains where the decision came from.

The user saw ``approval="auto"`` on irreversible actions (``delete_file``, a
git rollback, a Notes purge) and could not tell whether the owner's setting, a
test harness, or a policy had skipped the card.  These tests pin the three
sources, their human-readable Russian reasons, the settings list, and the fact
that the decision itself did not change.
"""

from __future__ import annotations

import json
from contextlib import contextmanager

import pytest

from gateway import session_context
from tools import approval
from tools.approval_context import reset_current_session_key, set_current_session_key
from tools.prism_action_approval import (
    PrismApprovalOutcome,
    request_prism_action_approval_outcome,
)
from tools.prism_auto_approve import (
    APPROVAL_REASON_POLICY,
    APPROVAL_REASON_TEST_MODE,
    APPROVAL_REASON_TEST_MODE_IRREVERSIBLE,
    APPROVAL_REASON_USER_SETTING,
    APPROVAL_REASON_USER_SETTING_IRREVERSIBLE,
    APPROVAL_SOURCE_POLICY,
    APPROVAL_SOURCE_TEST_MODE,
    APPROVAL_SOURCE_USER_SETTING,
    auto_approval_journal,
    auto_approval_result_fields,
    auto_approval_settings_payload,
    auto_approve_if_enabled,
    format_auto_approval_settings,
    irreversible_approval_source,
    policy_approval_fields,
    reset_auto_approval_state,
    set_auto_approve_all_actions,
    set_auto_approve_irreversible_actions,
)


@pytest.fixture(autouse=True)
def _clean_auto_state(monkeypatch, tmp_path):
    monkeypatch.setenv("PRISM_HOME", str(tmp_path / "runtime"))
    monkeypatch.setenv("PRISM_APPROVAL_TIMEOUT_SECONDS", "5")
    reset_auto_approval_state()
    yield
    reset_auto_approval_state()


@contextmanager
def prism_session(session_key="prism-source-session", *, decision="once", runtime_id="prism-source-runtime"):
    payloads = []

    def notify(payload):
        payloads.append(dict(payload))
        if decision is not None:
            approval.resolve_gateway_approval(
                session_key, decision, request_id=payload.get("request_id")
            )

    approval.register_gateway_notify(session_key, notify)
    platform_token = session_context._SESSION_PLATFORM.set("prism")
    key_token = session_context._SESSION_KEY.set(session_key)
    ui_token = session_context._SESSION_UI_SESSION_ID.set(runtime_id)
    approval_token = set_current_session_key(session_key)
    try:
        yield runtime_id, payloads
    finally:
        reset_current_session_key(approval_token)
        session_context._SESSION_UI_SESSION_ID.reset(ui_token)
        session_context._SESSION_KEY.reset(key_token)
        session_context._SESSION_PLATFORM.reset(platform_token)
        approval.unregister_gateway_notify(session_key)


# ---------------------------------------------------------------------------
# The three sources
# ---------------------------------------------------------------------------


def test_user_setting_source_names_the_owner_switch():
    set_auto_approve_all_actions(True, irreversible=True, source="prism-ui")

    assert auto_approve_if_enabled(
        "delete_file", surface="prism-file", arguments={"path": "/tmp/gone.txt"}
    ) is True

    assert auto_approval_result_fields("delete_file") == {
        "approval_source": APPROVAL_SOURCE_USER_SETTING,
        "approval_reason": APPROVAL_REASON_USER_SETTING_IRREVERSIBLE,
    }
    entry = auto_approval_journal()[-1]
    assert entry["approval_source"] == APPROVAL_SOURCE_USER_SETTING
    assert entry["approval_reason"] == APPROVAL_REASON_USER_SETTING_IRREVERSIBLE


def test_user_setting_reason_for_a_reversible_action_does_not_mention_irreversible():
    set_auto_approve_all_actions(True, source="prism-ui")

    assert auto_approve_if_enabled(
        "write_workspace_file", surface="prism-file", arguments={"path": "/tmp/a.txt"}
    ) is True
    assert auto_approval_result_fields("write_workspace_file") == {
        "approval_source": APPROVAL_SOURCE_USER_SETTING,
        "approval_reason": APPROVAL_REASON_USER_SETTING,
    }


def test_test_mode_source_is_attributed_to_the_harness_not_the_owner():
    set_auto_approve_all_actions(True, irreversible=True, source="test")

    assert auto_approve_if_enabled(
        "git_rollback", surface="prism-git", arguments={"action": "rollback"}
    ) is True
    assert auto_approval_result_fields("git_rollback") == {
        "approval_source": APPROVAL_SOURCE_TEST_MODE,
        "approval_reason": APPROVAL_REASON_TEST_MODE_IRREVERSIBLE,
    }
    assert auto_approval_journal()[-1]["approval_source"] == APPROVAL_SOURCE_TEST_MODE


def test_test_mode_reason_for_a_reversible_action():
    set_auto_approve_all_actions(True, source="selftest")

    assert auto_approve_if_enabled("prism_browser_navigate", surface="prism-browser") is True
    assert auto_approval_result_fields("prism_browser_navigate") == {
        "approval_source": APPROVAL_SOURCE_TEST_MODE,
        "approval_reason": APPROVAL_REASON_TEST_MODE,
    }


def test_policy_source_is_a_label_and_cannot_bypass_the_switches():
    # With both switches off the decision stays a refusal ...
    assert auto_approve_if_enabled(
        "delete_file", arguments={"path": "/tmp/x"}, surface="prism-file"
    ) is False
    # ... and the policy label is produced by a caller that already allowed the
    # action through its own rule.  It must not touch either switch or journal.
    assert policy_approval_fields() == {
        "approval_source": APPROVAL_SOURCE_POLICY,
        "approval_reason": APPROVAL_REASON_POLICY,
    }
    assert policy_approval_fields("команда только читает данные") == {
        "approval_source": APPROVAL_SOURCE_POLICY,
        "approval_reason": "команда только читает данные",
    }
    payload = auto_approval_settings_payload()
    assert payload["auto_approve_all"] is False
    assert payload["auto_approve_irreversible"] is False
    assert auto_approval_journal() == []
    assert auto_approval_result_fields("delete_file") == {}


# ---------------------------------------------------------------------------
# The seam carries the source and stays backward compatible
# ---------------------------------------------------------------------------


def test_outcome_carries_source_and_still_unpacks_as_a_two_tuple():
    set_auto_approve_all_actions(True, irreversible=True, source="prism-ui")

    with prism_session() as (runtime_id, payloads):
        outcome = request_prism_action_approval_outcome(
            "delete_file", {"path": "/tmp/gone.txt"}, session_id=runtime_id
        )

    error, auto_approved = outcome
    assert error is None
    assert auto_approved is True
    assert isinstance(outcome, tuple) and len(outcome) == 2
    assert outcome.approval_source == APPROVAL_SOURCE_USER_SETTING
    assert outcome.approval_reason == APPROVAL_REASON_USER_SETTING_IRREVERSIBLE
    assert outcome.as_result_fields() == {
        "approval_source": APPROVAL_SOURCE_USER_SETTING,
        "approval_reason": APPROVAL_REASON_USER_SETTING_IRREVERSIBLE,
    }
    assert payloads == []  # no card was shown


def test_card_approval_has_no_auto_source_even_if_full_auto_turns_on_mid_action():
    # The owner had only the master switch on, so this delete needed the card.
    set_auto_approve_all_actions(True, source="prism-ui")

    with prism_session(decision="once") as (runtime_id, payloads):
        outcome = request_prism_action_approval_outcome(
            "delete_file", {"path": "/tmp/gone.txt"}, session_id=runtime_id
        )
        assert len(payloads) == 1
        assert outcome.approval_source is None
        # The second switch is flipped while the approved action is running.
        # The old code then reported the *result* as "auto" just because both
        # switches were on, even though a person had pressed "once".
        set_auto_approve_all_actions(True, irreversible=True, source="prism-ui")
        assert irreversible_approval_source() == "user_once"

    assert outcome.as_result_fields() == {}


def test_a_stale_auto_allow_does_not_label_a_later_card_approval():
    set_auto_approve_all_actions(True, source="prism-ui")  # reversible only
    assert auto_approve_if_enabled(
        "write_workspace_file", surface="prism-file", arguments={"path": "/tmp/a.txt"}
    ) is True

    with prism_session(decision="once") as (runtime_id, _payloads):
        outcome = request_prism_action_approval_outcome(
            "delete_file", {"path": "/tmp/x"}, session_id=runtime_id
        )
        assert irreversible_approval_source() == "user_once"

    assert outcome.approval_source is None
    assert auto_approval_result_fields("delete_file") == {}
    # The ledger keeps only the latest decision: the earlier write's allow was
    # replaced by this card decision, so it cannot label anything either.
    assert auto_approval_result_fields("write_workspace_file") == {}


def test_result_fields_do_not_cross_tools():
    set_auto_approve_all_actions(True, source="prism-ui")
    auto_approve_if_enabled("write_file", arguments={"path": "/tmp/a"})

    assert auto_approval_result_fields("write_file")["approval_source"] == (
        APPROVAL_SOURCE_USER_SETTING
    )
    assert auto_approval_result_fields("delete_file") == {}
    assert irreversible_approval_source("write_file") == "auto"
    assert irreversible_approval_source("delete_file") == "user_once"


# ---------------------------------------------------------------------------
# The decision itself is unchanged
# ---------------------------------------------------------------------------


def test_master_switch_alone_still_refuses_an_irreversible_action():
    set_auto_approve_all_actions(True, source="prism-ui")

    assert auto_approve_if_enabled(
        "delete_file", surface="prism-file", arguments={"path": "/tmp/x"}
    ) is False
    assert auto_approval_result_fields("delete_file") == {}
    assert auto_approval_journal() == []


# ---------------------------------------------------------------------------
# Settings list
# ---------------------------------------------------------------------------


def test_settings_payload_shows_both_flags_and_the_matching_source():
    payload = auto_approval_settings_payload()
    assert payload["auto_approve_all"] is False
    assert payload["auto_approve_irreversible"] is False
    assert payload["approval_source"] is None

    set_auto_approve_all_actions(True, irreversible=True, source="prism-ui")
    payload = auto_approval_settings_payload()
    assert payload == {
        "auto_approve_all": True,
        "auto_approve_irreversible": True,
        "enabled": True,
        "irreversible": True,
        "scope": "all_actions",
        "approval_source": APPROVAL_SOURCE_USER_SETTING,
        "approval_reason": APPROVAL_REASON_USER_SETTING_IRREVERSIBLE,
    }

    set_auto_approve_irreversible_actions(False, source="prism-ui")
    payload = auto_approval_settings_payload()
    assert payload["auto_approve_all"] is True
    assert payload["auto_approve_irreversible"] is False
    assert payload["approval_reason"] == APPROVAL_REASON_USER_SETTING


def test_settings_payload_marks_a_test_harness():
    set_auto_approve_all_actions(True, irreversible=True, source="test")
    payload = auto_approval_settings_payload()

    assert payload["auto_approve_all"] is True
    assert payload["auto_approve_irreversible"] is True
    assert payload["approval_source"] == APPROVAL_SOURCE_TEST_MODE
    assert payload["approval_reason"] == APPROVAL_REASON_TEST_MODE_IRREVERSIBLE


def test_settings_text_names_both_exact_flags():
    text = format_auto_approval_settings()
    assert "auto_approve_all" in text
    assert "auto_approve_irreversible" in text
    assert "выключено" in text

    set_auto_approve_all_actions(True, irreversible=True, source="prism-ui")
    text = format_auto_approval_settings()
    assert "auto_approve_all): включено" in text
    assert "auto_approve_irreversible): включено" in text
    assert "полное автоодобрение необратимых действий" in text


# ---------------------------------------------------------------------------
# Real flow: the source survives until the tool result is built
# ---------------------------------------------------------------------------


def test_delete_file_real_flow_exposes_the_source_after_the_action(tmp_path, monkeypatch):
    from tools.prism_local_tools import delete_file_tool
    from tools.prism_workspace import clear_workspace_scope, register_workspace_scope

    root = tmp_path / "source-delete"
    root.mkdir()
    target = root / "gone.txt"
    target.write_text("delete me", encoding="utf-8")
    task_id = "source-delete"
    register_workspace_scope(task_id, root)
    set_auto_approve_all_actions(True, irreversible=True, source="prism-ui")
    try:
        with prism_session() as (_runtime_id, payloads):
            result = json.loads(delete_file_tool(str(target), task_id=task_id))
            fields = auto_approval_result_fields("delete_file")
            legacy = irreversible_approval_source()
    finally:
        clear_workspace_scope(task_id)

    assert result["deleted"] is True
    assert payloads == []
    assert legacy == "auto"
    assert fields == {
        "approval_source": APPROVAL_SOURCE_USER_SETTING,
        "approval_reason": APPROVAL_REASON_USER_SETTING_IRREVERSIBLE,
    }
    assert not target.exists()


def test_outcome_result_fields_are_json_serializable():
    outcome = PrismApprovalOutcome(
        None,
        True,
        source=APPROVAL_SOURCE_TEST_MODE,
        reason=APPROVAL_REASON_TEST_MODE,
    )
    assert json.loads(json.dumps(outcome.as_result_fields())) == {
        "approval_source": "test_mode",
        "approval_reason": APPROVAL_REASON_TEST_MODE,
    }
