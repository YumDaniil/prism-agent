"""Apple Reminders tool: protocol, due-date rules, approvals and discovery.

``osascript`` is replaced by a queued fake (the same seam the Notes/Calendar
tests use), so no real Apple event is ever sent from the test suite.
"""

from __future__ import annotations

import json
import subprocess
from types import SimpleNamespace

import pytest

import tools.prism_pim_tools as pim
from tools.registry import registry
from tools.tool_search_catalog import build_catalog, search_catalog
from toolsets import resolve_toolset

US = "\x1f"


def payload(result: str) -> dict:
    value = json.loads(result)
    assert isinstance(value, dict)
    return value


def record(*fields: str) -> str:
    return US.join(fields)


@pytest.fixture(autouse=True)
def reset_timeout_state():
    """Timeout/Automation diagnosis is process state; every test starts clean.

    The proven set is seeded so the queued fake is never consumed by the
    first-use permission probe; the probe has its own tests in
    ``test_prism_pim_tools.py``.
    """
    pim._TIMEOUT_STATE.clear()
    pim._AUTOMATION_PROVEN.update(
        {pim._NOTES_APP, pim._CALENDAR_APP, pim._REMINDERS_APP}
    )
    yield
    pim._TIMEOUT_STATE.clear()
    pim._AUTOMATION_PROVEN.clear()


@pytest.fixture
def macos(monkeypatch):
    monkeypatch.setattr(pim, "is_macos", lambda: True)


@pytest.fixture
def osascript(monkeypatch, macos):
    state = SimpleNamespace(calls=[], responses=[], stdout="", stderr="", returncode=0, exc=None)

    def fake(script, arguments, *, timeout=10.0):
        state.calls.append(
            {"script": list(script), "arguments": list(arguments), "timeout": timeout}
        )
        if state.exc is not None:
            raise state.exc
        if state.responses:
            item = state.responses.pop(0)
            if isinstance(item, BaseException):
                raise item
            stdout, returncode, stderr = item
            return subprocess.CompletedProcess(["osascript"], returncode, stdout, stderr)
        return subprocess.CompletedProcess(
            ["osascript"], state.returncode, state.stdout, state.stderr
        )

    monkeypatch.setattr(pim, "run_osascript", fake)
    return state


@pytest.fixture
def approvals(monkeypatch):
    calls = []

    def approve(tool_name, arguments, description):
        calls.append({"tool": tool_name, "arguments": arguments, "description": description})
        return None

    monkeypatch.setattr(pim, "require_approval", approve)
    return calls


@pytest.fixture
def denied(monkeypatch):
    def deny(*_args, **_kwargs):
        return json.dumps(
            {"error": "Пользователь запретил действие", "code": "approval_denied"},
            ensure_ascii=False,
        )

    monkeypatch.setattr(pim, "require_approval", deny)


# ── list ─────────────────────────────────────────────────────────────────────


class TestRemindersList:
    def test_sorts_by_due_and_puts_undated_last(self, osascript):
        osascript.stdout = "\n".join(
            [
                record("r-3", "Без даты", "Личное", "", "false", "0"),
                record("r-1", "Позже", "Работа", "2026-11-16T10:00:00", "false", "5"),
                record("r-2", "Раньше", "Работа", "2026-11-15T09:00:00", "false", "0"),
            ]
        ) + "\n"

        result = payload(pim.reminders_tool("list", limit=10))

        assert result["ok"] is True
        assert result["count"] == 3
        assert [item["name"] for item in result["reminders"]] == ["Раньше", "Позже", "Без даты"]
        assert result["reminders"][0]["priority"] == 0
        assert result["reminders"][1]["priority"] == 5
        assert result["reminders"][1]["completed"] is False
        assert osascript.calls[0]["arguments"] == ["", "10", "0"]
        assert osascript.calls[0]["timeout"] == pim._OSASCRIPT_TIMEOUT == 45.0

    def test_include_completed_is_passed(self, osascript):
        osascript.stdout = record("r-1", "Старое", "Личное", "", "true", "0") + "\n"
        result = payload(pim.reminders_tool("list", include_completed=True))
        assert result["include_completed"] is True
        assert result["reminders"][0]["completed"] is True
        assert osascript.calls[0]["arguments"][2] == "1"

    def test_list_scopes_to_one_list(self, osascript):
        osascript.stdout = ""
        payload(pim.reminders_tool("list", list_name="Работа"))
        assert osascript.calls[0]["arguments"][0] == "Работа"

    def test_invalid_limit_falls_back_to_default(self, osascript):
        osascript.stdout = ""
        payload(pim.reminders_tool("list", limit="junk"))
        assert osascript.calls[0]["arguments"][1] == str(pim._REMINDER_LIST_DEFAULT)

    def test_limit_is_capped(self, osascript):
        osascript.stdout = ""
        payload(pim.reminders_tool("list", limit=9999))
        assert osascript.calls[0]["arguments"][1] == str(pim._REMINDER_LIST_LIMIT)

    def test_unknown_list_reports_available_lists(self, osascript):
        osascript.stdout = record("ERR", "list_not_found", "Работа", "Личное")
        result = payload(pim.reminders_tool("list", list_name="Нет"))
        assert result["code"] == "reminder_list_not_found"
        assert result["available_lists"] == ["Работа", "Личное"]

    def test_platform_gate_does_not_call_osascript(self, monkeypatch):
        monkeypatch.setattr(pim, "is_macos", lambda: False)
        result = payload(pim.reminders_tool("list"))
        assert result["code"] == "platform_unsupported"


# ── create ───────────────────────────────────────────────────────────────────


class TestRemindersCreate:
    def test_create_date_only_defaults_to_nine_and_is_reported(self, osascript, approvals):
        osascript.stdout = record(
            "OK", "r-1", "Купить хлеб", "Личное", "2026-11-15T09:00:00", "false", "0"
        )

        result = payload(
            pim.reminders_tool("create", title="Купить хлеб", due="2026-11-15", list_name="Личное")
        )

        assert result["ok"] is True
        assert result["created"] is True
        assert result["due_default_time"] == "09:00"
        assert result["reminder"]["date_only_due"] is True
        assert result["reminder"]["due"] == "2026-11-15T09:00:00"
        assert approvals[0]["tool"] == "reminders"
        assert approvals[0]["arguments"]["action"] == "create"
        assert approvals[0]["arguments"]["due"] == "2026-11-15T09:00"
        assert osascript.calls[0]["arguments"] == [
            "Купить хлеб", "", "Личное", "2026-11-15T09:00", "0",
        ]

    def test_create_with_time_keeps_it(self, osascript, approvals):
        osascript.stdout = record(
            "OK", "r-1", "Созвон", "Работа", "2026-11-15T14:30:00", "false", "1"
        )
        result = payload(
            pim.reminders_tool(
                "create", title="Созвон", due="15.11.2026 14:30", priority=1, body="Zoom"
            )
        )
        assert result["due_default_time"] is None
        assert result["reminder"]["date_only_due"] is False
        assert osascript.calls[0]["arguments"] == [
            "Созвон", "Zoom", "", "2026-11-15T14:30", "1",
        ]

    def test_create_without_due_sends_empty_date(self, osascript, approvals):
        osascript.stdout = record("OK", "r-1", "Идея", "Личное", "", "false", "0")
        result = payload(pim.reminders_tool("create", title="Идея"))
        assert result["reminder"]["due"] == ""
        assert osascript.calls[0]["arguments"][3] == ""

    def test_create_requires_title(self, osascript, approvals):
        result = payload(pim.reminders_tool("create", title="   "))
        assert result["code"] == "title_required"
        assert osascript.calls == []
        assert approvals == []

    @pytest.mark.parametrize("priority", [10, -1, True, "5"])
    def test_create_rejects_an_invalid_priority(self, osascript, approvals, priority):
        result = payload(pim.reminders_tool("create", title="x", priority=priority))
        assert result["code"] == "priority_invalid"
        assert osascript.calls == []

    def test_create_with_an_unparseable_date_is_typed(self, osascript, approvals):
        result = payload(pim.reminders_tool("create", title="x", due="завтра"))
        assert result["code"] == "datetime_invalid"
        assert osascript.calls == []

    def test_create_is_blocked_before_osascript_when_denied(self, osascript, denied):
        result = payload(pim.reminders_tool("create", title="Секрет"))
        assert result["code"] == "approval_denied"
        assert osascript.calls == []

    def test_create_reports_an_unknown_list(self, osascript, approvals):
        osascript.stdout = record("ERR", "list_not_found", "Личное")
        result = payload(pim.reminders_tool("create", title="x", list_name="Нет"))
        assert result["code"] == "reminder_list_not_found"
        assert result["available_lists"] == ["Личное"]

    def test_create_too_long_body_is_rejected(self, osascript, approvals):
        result = payload(
            pim.reminders_tool("create", title="x", body="y" * (pim._REMINDER_BODY_LIMIT + 1))
        )
        assert result["code"] == "body_too_long"
        assert osascript.calls == []


# ── complete ─────────────────────────────────────────────────────────────────


class TestRemindersComplete:
    def test_complete_by_id_marks_it_and_reports_prior_state(self, osascript, approvals):
        osascript.stdout = record("OK", "r-1", "Купить хлеб", "Личное", "false")

        result = payload(pim.reminders_tool("complete", reminder_id="r-1"))

        assert result["ok"] is True
        assert result["completed"] is True
        assert result["already_completed"] is False
        assert result["reminder"]["list"] == "Личное"
        assert approvals[0]["arguments"]["action"] == "complete"
        assert osascript.calls[0]["arguments"] == ["r-1"]

    def test_complete_by_name_resolves_then_completes(self, osascript, approvals):
        osascript.responses = [
            (record("r-9", "Позвонить", "Работа", "false", "0") + "\n", 0, ""),
            (record("OK", "r-9", "Позвонить", "Работа", "false"), 0, ""),
        ]

        result = payload(pim.reminders_tool("complete", name="Позвонить"))

        assert result["ok"] is True
        assert len(osascript.calls) == 2
        assert osascript.calls[0]["arguments"] == ["Позвонить", ""]
        assert osascript.calls[1]["arguments"] == ["r-9"]
        assert approvals[0]["arguments"]["name"] == "Позвонить"
        assert approvals[0]["arguments"]["list"] == "Работа"

    def test_complete_an_already_completed_reminder_is_honest(self, osascript, approvals):
        osascript.stdout = record("OK", "r-1", "Старое", "Личное", "true")
        result = payload(pim.reminders_tool("complete", reminder_id="r-1"))
        assert result["already_completed"] is True
        assert result["completed"] is True

    def test_complete_requires_a_target(self, osascript, approvals):
        result = payload(pim.reminders_tool("complete"))
        assert result["code"] == "reminder_target_required"
        assert osascript.calls == []

    def test_complete_unknown_name_is_typed_without_approval(self, osascript, approvals):
        osascript.stdout = record("ERR", "reminder_not_found")
        result = payload(pim.reminders_tool("complete", name="Нет такого"))
        assert result["code"] == "reminder_not_found"
        assert len(osascript.calls) == 1
        assert approvals == []

    def test_complete_unknown_id_is_typed(self, osascript, approvals):
        osascript.stdout = record("ERR", "reminder_not_found")
        result = payload(pim.reminders_tool("complete", reminder_id="missing"))
        assert result["code"] == "reminder_not_found"

    def test_complete_is_blocked_before_osascript_when_denied(self, osascript, denied):
        result = payload(pim.reminders_tool("complete", reminder_id="r-1"))
        assert result["code"] == "approval_denied"
        assert osascript.calls == []


# ── Reminders: delete ────────────────────────────────────────────────────────


class TestRemindersDelete:
    def test_delete_by_id_confirms_and_verifies_absence(self, osascript, approvals):
        osascript.responses = [
            (record("OK", "id-1", "Тестовое", "Напоминания", "false"), 0, ""),
            (record("ERR", "reminder_not_found"), 0, ""),
        ]

        result = payload(pim.reminders_tool("delete", reminder_id="id-1"))

        assert result == {
            "ok": True,
            "action": "delete",
            "deleted": True,
            "verified": True,
            "verified_by": "id",
            "verification": "absent",
            "reminder": {
                "id": "id-1",
                "name": "Тестовое",
                "list": "Напоминания",
                "completed": False,
            },
        }
        assert osascript.calls[0]["script"] == pim._REMINDERS_DELETE_SCRIPT
        assert osascript.calls[0]["arguments"] == ["id-1"]
        # The delete answer is not trusted until the id stops resolving.
        assert osascript.calls[1]["script"] == pim._REMINDERS_LOOKUP_SCRIPT
        assert osascript.calls[1]["arguments"] == ["id-1"]
        assert approvals[0]["tool"] == "reminders"
        assert approvals[0]["arguments"] == {
            "action": "delete",
            "id": "id-1",
            "name": "",
            "list": "",
            "completed": None,
        }
        assert "навсегда" in approvals[0]["description"]
        assert "нельзя" in approvals[0]["description"]

    def test_delete_by_name_resolves_then_deletes(self, osascript, approvals):
        osascript.responses = [
            (record("id-42", "Тестовое", "Напоминания", "true", "0") + "\n", 0, ""),
            (record("OK", "id-42", "Тестовое", "Напоминания", "true"), 0, ""),
            (record("ERR", "reminder_not_found"), 0, ""),
        ]

        result = payload(pim.reminders_tool("delete", name="Тестовое"))

        assert result["deleted"] is True
        assert result["reminder"]["id"] == "id-42"
        assert result["reminder"]["completed"] is True
        assert len(osascript.calls) == 3
        assert osascript.calls[0]["script"] == pim._REMINDERS_RESOLVE_SCRIPT
        assert osascript.calls[0]["arguments"] == ["Тестовое", ""]
        assert osascript.calls[1]["script"] == pim._REMINDERS_DELETE_SCRIPT
        assert osascript.calls[1]["arguments"] == ["id-42"]
        assert approvals[0]["arguments"]["name"] == "Тестовое"
        assert approvals[0]["arguments"]["list"] == "Напоминания"
        assert approvals[0]["arguments"]["completed"] is True

    def test_delete_that_leaves_the_reminder_is_not_reported_as_success(self, osascript, approvals):
        osascript.responses = [
            (record("OK", "id-1", "Тестовое", "Напоминания", "false"), 0, ""),
            (record("OK", "id-1", "Тестовое", "Напоминания", "false"), 0, ""),
        ]

        result = payload(pim.reminders_tool("delete", reminder_id="id-1"))

        assert result["ok"] is False
        assert result["deleted"] is False
        assert result["verified"] is False
        assert result["code"] == "delete_not_confirmed"
        assert result["still_present"] is True
        assert "всё ещё существует" in result["error"]
        assert result["reminder"]["list"] == "Напоминания"

    def test_delete_verification_timeout_is_unverified(self, osascript, approvals):
        osascript.responses = [
            (record("OK", "id-1", "Тестовое", "Напоминания", "false"), 0, ""),
            subprocess.TimeoutExpired(["osascript"], 45.0),
        ]

        result = payload(pim.reminders_tool("delete", reminder_id="id-1"))

        assert result["ok"] is False
        assert result["deleted"] is None, "an unchecked delete must not claim success"
        assert result["verified"] is False
        assert result["code"] == "delete_unverified"
        assert result["verification_error"]["code"] == "permission_pending"

    def test_delete_unknown_name_is_typed_before_confirmation(self, osascript, approvals):
        osascript.stdout = record("ERR", "reminder_not_found")

        result = payload(pim.reminders_tool("delete", name="Нет такого"))

        assert result["code"] == "reminder_not_found"
        assert len(osascript.calls) == 1
        assert approvals == []

    def test_delete_requires_a_target(self, osascript, approvals):
        result = payload(pim.reminders_tool("delete"))

        assert result["code"] == "reminder_target_required"
        assert osascript.calls == []
        assert approvals == []

    def test_delete_is_blocked_before_osascript_when_denied(self, osascript, denied):
        result = payload(pim.reminders_tool("delete", reminder_id="id-1"))

        assert result["code"] == "approval_denied"
        assert osascript.calls == []

    def test_handler_passes_the_reminder_id(self, osascript, approvals):
        osascript.responses = [
            (record("OK", "id-1", "Тестовое", "Напоминания", "false"), 0, ""),
            (record("ERR", "reminder_not_found"), 0, ""),
        ]

        payload(pim._handle_reminders({"action": "delete", "id": "id-1"}))

        assert osascript.calls[0]["arguments"] == ["id-1"]

    def test_delete_script_deletes_and_lookup_does_not(self):
        delete_body = "\n".join(pim._REMINDERS_DELETE_SCRIPT)
        lookup_body = "\n".join(pim._REMINDERS_LOOKUP_SCRIPT)

        assert "delete r" in delete_body
        assert "delete r" not in lookup_body
        assert "set theContainer to container of" in delete_body
        assert "name of container of" not in delete_body
        assert "set theContainer to container of" in lookup_body

    @pytest.mark.macos_only
    def test_delete_scripts_compile(self, tmp_path):
        for index, script in enumerate(
            (pim._REMINDERS_DELETE_SCRIPT, pim._REMINDERS_LOOKUP_SCRIPT)
        ):
            source = tmp_path / f"reminders-delete-{index}.applescript"
            compiled = tmp_path / f"reminders-delete-{index}.scpt"
            source.write_text("\n".join(script) + "\n", encoding="utf-8")

            built = subprocess.run(
                ["osacompile", "-o", str(compiled), str(source)],
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
            assert built.returncode == 0, built.stderr


# ── osascript failures ───────────────────────────────────────────────────────


class TestRemindersFailures:
    def test_permission_refusal_names_reminders_and_automation(self, osascript):
        osascript.returncode = 1
        osascript.stderr = "execution error: Not authorized to send Apple events to Reminders. (-1743)"
        result = payload(pim.reminders_tool("list"))
        assert result["code"] == "permission_denied"
        assert result["app"] == "Reminders"
        assert "Напоминаниями" in result["instruction"]
        assert "Автоматизация" in result["error"]

    def test_first_timeout_is_permission_pending_with_retry(self, osascript):
        osascript.exc = subprocess.TimeoutExpired(cmd=["osascript"], timeout=45)
        result = payload(pim.reminders_tool("list"))
        assert result["ok"] is False
        assert result["action"] == "list"
        assert result["code"] == "permission_pending"
        assert result["app"] == "Reminders"
        assert result["timeout_seconds"] == 45
        assert "Напоминаниями" in result["instruction"]
        assert result["retry"] is True
        assert result["retry_label"] == "Повторить"
        assert result["retryable"] is True
        assert result["diagnosis"] == "permission_dialog_pending"

    def test_second_timeout_is_the_distinct_osascript_timeout(self, osascript):
        osascript.exc = subprocess.TimeoutExpired(cmd=["osascript"], timeout=45)

        first = payload(pim.reminders_tool("list"))
        second = payload(pim.reminders_tool("list"))

        assert first["code"] == "permission_pending"
        assert second["code"] == "osascript_timeout"
        assert second["diagnosis"] == "apple_event_hung"
        assert "повторно" in second["error"]

    def test_invalid_action(self, osascript):
        result = payload(pim.reminders_tool("erase"))
        assert result["code"] == "action_invalid"
        assert "complete" in result["error"]
        assert "delete" in result["error"]
        assert osascript.calls == []

    def test_bad_create_output_is_typed(self, osascript, approvals):
        osascript.stdout = "мусор"
        result = payload(pim.reminders_tool("create", title="x"))
        assert result["code"] in {"script_failed", "reminder_bad_output"}


# ── unified envelope ─────────────────────────────────────────────────────────


class TestRemindersEnvelope:
    """Reminders shares the PIM envelope: {ok, action, code?, error?, ...}."""

    @pytest.mark.parametrize(
        "kwargs,action,code",
        [
            ({"action": "create", "title": "  "}, "create", "title_required"),
            ({"action": "create", "title": "x", "priority": 10}, "create", "priority_invalid"),
            ({"action": "create", "title": "x", "due": "завтра"}, "create", "datetime_invalid"),
            ({"action": "complete"}, "complete", "reminder_target_required"),
            ({"action": "delete"}, "delete", "reminder_target_required"),
        ],
    )
    def test_validation_errors_carry_ok_and_action(self, osascript, kwargs, action, code):
        result = payload(pim.reminders_tool(**kwargs))
        assert result["ok"] is False
        assert result["action"] == action
        assert result["code"] == code
        assert result["error"]
        assert osascript.calls == []

    def test_permission_refusal_carries_ok_and_action(self, osascript):
        osascript.returncode = 1
        osascript.stderr = "execution error: Not authorized to send Apple events to Reminders. (-1743)"

        result = payload(pim.reminders_tool("list"))

        assert result["ok"] is False
        assert result["action"] == "list"
        assert result["code"] == "permission_denied"

    def test_generic_failure_carries_ok_and_action(self, osascript):
        osascript.returncode = 1
        osascript.stderr = "execution error: Reminders got an error: boom (-2700)"

        result = payload(pim.reminders_tool("list"))

        assert result["ok"] is False
        assert result["action"] == "list"
        assert result["code"] == "osascript_failed"

    def test_success_carries_ok_and_action(self, osascript):
        osascript.stdout = ""
        result = payload(pim.reminders_tool("list"))
        assert result["ok"] is True
        assert result["action"] == "list"


# ── registry, toolset and tool_search ────────────────────────────────────────


class TestRemindersRegistration:
    def test_registered_in_the_pim_toolset(self):
        entry = registry.get_entry("reminders")
        assert entry is not None
        assert entry.toolset == "prism_pim_tools"
        assert entry.schema["parameters"]["properties"]["action"]["enum"] == [
            "list", "create", "complete", "delete",
        ]

    def test_registry_dispatch_maps_arguments(self, osascript):
        osascript.stdout = ""
        result = payload(
            registry.dispatch(
                "reminders", {"action": "list", "list": "Работа", "limit": 7}
            )
        )
        assert result["ok"] is True
        assert osascript.calls[0]["arguments"][:2] == ["Работа", "7"]

    def test_toolset_contains_reminders(self):
        assert "reminders" in set(resolve_toolset("prism_pim_tools"))
        assert "reminders" in set(resolve_toolset("prism_system"))


@pytest.fixture(scope="module")
def catalog():
    from tools.registry import discover_builtin_tools

    discover_builtin_tools()
    names = set(registry.get_all_tool_names())
    names.update({"reminders", "notes", "calendar", "timer"})
    return build_catalog(registry.get_definitions(names))


class TestRemindersDiscovery:
    @pytest.mark.parametrize(
        "query",
        [
            "напоминания",
            "список напоминаний",
            "создать напоминание",
            "напоминалку",
            "отметить напоминание выполненным",
            "удалить напоминание",
            "reminders list",
        ],
    )
    def test_queries_reach_the_tool(self, catalog, query):
        hits = [entry.name for entry in search_catalog(catalog, query, limit=5)]
        assert hits, f"query {query!r} returned nothing"
        assert hits[0] == "reminders", hits
