"""Shared envelope, validation, and approval plumbing for the Prism ops tools."""

from __future__ import annotations

import json
import re
import sys

import pytest

from tools import prism_ops_common as ops

CYRILLIC = re.compile(r"[А-Яа-яЁё]")


def payload(result: str) -> dict:
    value = json.loads(result)
    assert isinstance(value, dict)
    return value


def test_error_result_carries_russian_text_and_stable_code():
    data = payload(ops.error_result("git_not_a_repository", path="/tmp/x"))
    assert data["ok"] is False
    assert data["code"] == "git_not_a_repository"
    assert CYRILLIC.search(data["error"])
    assert "/tmp/x" in data["error"]


def test_unknown_error_code_still_returns_russian_internal_error():
    data = payload(ops.error_result("no_such_code"))
    assert data["code"] == "no_such_code"
    assert CYRILLIC.search(data["error"])


def test_error_result_bounds_detail_and_keeps_extra_fields():
    data = payload(ops.error_result("git_command_failed", detail="x" * 10_000, branch="work"))
    assert data["branch"] == "work"
    assert len(data["detail"]) <= ops.MAX_DETAIL_CHARS + 1


def test_ops_error_message_is_rendered_from_the_code():
    exc = ops.OpsError("git_main_protected", branch="main")
    assert exc.code == "git_main_protected"
    assert "main" in str(exc)
    assert CYRILLIC.search(str(exc))


@pytest.mark.parametrize("value", [True, False, 1.5, "3", None, 0, 11])
def test_as_int_rejects_bools_floats_strings_and_out_of_range(value):
    with pytest.raises(ops.OpsError) as caught:
        ops.as_int(value, field="limit", minimum=1, maximum=10)
    assert caught.value.code == "field_invalid"


def test_as_int_accepts_a_real_integer_inside_the_range():
    assert ops.as_int(5, field="limit", minimum=1, maximum=10) == 5


def test_clip_text_reports_truncation():
    text, truncated = ops.clip_text("\n".join(str(i) for i in range(10)), max_lines=3)
    assert truncated is True
    assert text.splitlines() == ["0", "1", "2"]

    text, truncated = ops.clip_text("a\nb", max_lines=5)
    assert truncated is False
    assert text == "a\nb"


def test_clip_text_bounds_characters_too():
    text, truncated = ops.clip_text("x" * 50, max_lines=10, max_chars=10)
    assert truncated is True
    assert text == "x" * 10


def test_run_command_missing_binary_is_a_coded_russian_error():
    with pytest.raises(ops.OpsError) as caught:
        ops.run_command(["prism-command-that-does-not-exist-42"])
    assert caught.value.code == "command_not_found"
    assert CYRILLIC.search(str(caught.value))


def test_run_command_timeout_is_a_coded_russian_error():
    with pytest.raises(ops.OpsError) as caught:
        ops.run_command(
            [sys.executable, "-c", "import time; time.sleep(2)"], timeout=0.2
        )
    assert caught.value.code == "command_timeout"
    assert "не завершилась" in str(caught.value)


def test_confirmation_requires_the_exact_boolean_true(monkeypatch):
    calls: list[tuple] = []
    monkeypatch.setattr(ops, "request_ops_approval", lambda *a, **k: calls.append(a))

    for value in (False, None, "true", 1):
        result = ops.require_confirmation(
            "process_control", {"action": "kill"}, confirm=value, subject="тест"
        )
        assert payload(result)["code"] == "confirmation_required"
    assert calls == []


def test_confirmation_surfaces_approval_refusal_with_russian_code(monkeypatch):
    monkeypatch.setattr(
        ops, "request_ops_approval", lambda *a, **k: "Пользователь запретил действие"
    )
    result = ops.require_confirmation(
        "process_control", {"action": "kill"}, confirm=True, subject="тест"
    )
    data = payload(result)
    assert data["code"] == "approval_denied"
    assert CYRILLIC.search(data["error"])


def test_confirmation_returns_none_only_after_approval(monkeypatch):
    monkeypatch.setattr(ops, "request_ops_approval", lambda *a, **k: None)
    assert ops.require_confirmation("git", {}, confirm=True, subject="тест") is None


def test_approval_refusal_maps_a_missing_prism_window_to_a_russian_code():
    result = ops.approval_refusal(
        "BLOCKED: this action requires an active Prism session", subject="тест"
    )
    data = payload(result)
    assert data["code"] == "approval_wrong_surface"
    assert CYRILLIC.search(data["error"])


def test_resolve_scope_path_requires_a_workspace_and_refuses_escape(tmp_path):
    with pytest.raises(ops.OpsError) as caught:
        ops.resolve_scope_path(".", "no-such-task")
    assert caught.value.code == "workspace_unavailable"

    from tools.prism_workspace import clear_workspace_scope, register_workspace_scope

    scope = tmp_path / "scope"
    scope.mkdir()
    register_workspace_scope("ops-common", scope)
    try:
        assert ops.resolve_scope_path(".", "ops-common") == scope
        with pytest.raises(ops.OpsError) as caught:
            ops.resolve_scope_path(tmp_path / "outside", "ops-common")
        assert caught.value.code == "path_outside_workspace"

        with pytest.raises(ops.OpsError) as caught:
            ops.resolve_scope_path("missing.txt", "ops-common")
        assert caught.value.code == "path_not_found"
    finally:
        clear_workspace_scope("ops-common")
