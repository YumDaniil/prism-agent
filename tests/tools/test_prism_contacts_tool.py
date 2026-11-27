"""Apple Contacts tool: protocol, limits, permissions, registry and tool_search."""

from __future__ import annotations

import json
import subprocess
from types import SimpleNamespace

import pytest

import tools.prism_contacts_tool as contacts
import tools.prism_pim_tools as pim
from tools.registry import registry
from tools.tool_search_catalog import _RU_ALIASES, build_catalog, search_catalog
from toolsets import resolve_toolset

US = "\x1f"
RS = "\x1e"


def payload(result: str) -> dict:
    value = json.loads(result)
    assert isinstance(value, dict)
    return value


def record(*fields: str) -> str:
    return US.join(fields)


def person(pid: str, name: str, org: str = "", phones: tuple[str, ...] = (), emails: tuple[str, ...] = ()) -> str:
    return record(
        pid,
        name,
        org,
        "".join(phone + RS for phone in phones),
        "".join(email + RS for email in emails),
    )


@pytest.fixture(autouse=True)
def reset_timeout_state():
    """Timeout/Automation diagnosis is process state; every test starts clean.

    Contacts is seeded as already proven so the call-index assertions in the
    existing tests describe the steady state (the app answered once, so no
    permission probe runs).  The cold-start tests clear the set explicitly.
    """
    contacts._TIMEOUT_STATE.clear()
    pim._AUTOMATION_PROVEN.clear()
    pim._AUTOMATION_PROVEN.add(contacts._CONTACTS_APP)
    pim._LAUNCHED_APPS.clear()
    yield
    contacts._TIMEOUT_STATE.clear()
    pim._AUTOMATION_PROVEN.clear()
    pim._LAUNCHED_APPS.clear()


@pytest.fixture
def macos(monkeypatch):
    monkeypatch.setattr(contacts, "is_macos", lambda: True)


@pytest.fixture
def osascript(monkeypatch, macos):
    """Replace the osascript runner; queue stdout/rc/stderr per call.

    ``open`` is faked too: a unit test must never start the real Contacts
    just because it simulates a -600.  By default both launch attempts fail
    with the same error the reported cold start produced.
    """
    state = SimpleNamespace(
        calls=[],
        responses=[],
        stdout="",
        stderr="",
        returncode=0,
        exc=None,
        open_calls=[],
        open_responses=[],
        open_returncode=1,
        open_stderr="Unable to find application named",
        open_exc=None,
    )

    def fake(script, arguments, *, timeout=10.0):
        state.calls.append({"script": list(script), "arguments": list(arguments), "timeout": timeout})
        if state.exc is not None:
            raise state.exc
        if state.responses:
            item = state.responses.pop(0)
            if isinstance(item, BaseException):
                raise item
            stdout, returncode, stderr = item
            return subprocess.CompletedProcess(["osascript"], returncode, stdout, stderr)
        return subprocess.CompletedProcess(["osascript"], state.returncode, state.stdout, state.stderr)

    def fake_open(arguments, *, timeout=pim._OPEN_TIMEOUT):
        state.open_calls.append({"arguments": list(arguments), "timeout": timeout})
        if state.open_exc is not None:
            raise state.open_exc
        if state.open_responses:
            item = state.open_responses.pop(0)
            if isinstance(item, BaseException):
                raise item
            returncode, stderr = item
            return subprocess.CompletedProcess(["open"], returncode, "", stderr)
        return subprocess.CompletedProcess(
            ["open"], state.open_returncode, "", state.open_stderr
        )

    monkeypatch.setattr(contacts, "run_osascript", fake)
    # The shared Automation probe lives in prism_pim_tools and calls its own
    # runner reference; both must see the same fake.
    monkeypatch.setattr(pim, "run_osascript", fake)
    monkeypatch.setattr(pim, "run_open", fake_open)
    return state


# ── list ─────────────────────────────────────────────────────────────────────

class TestList:
    def test_sorts_by_name_and_caps_the_limit(self, osascript):
        osascript.stdout = "\n".join([
            person("id-1", "Яна", "ООО Ромашка", ("+7 999 000-00-01",), ("yana@example.com",)),
            person("id-2", "Алина", "", ("8 (918) 218-89-15",)),
            person("id-3", "Борис", "Фирма", (), ("b@example.com", "b2@example.com")),
        ]) + "\n"

        result = payload(contacts.contacts_tool("list", limit=2))

        assert result["ok"] is True
        assert result["action"] == "list"
        assert result["count"] == 2
        assert [item["name"] for item in result["contacts"]] == ["Алина", "Борис"]
        assert result["contacts"][0]["phones"] == ["8 (918) 218-89-15"]
        assert result["contacts"][1]["emails"] == ["b@example.com", "b2@example.com"]
        assert osascript.calls[0]["arguments"] == ["2"]
        assert osascript.calls[0]["timeout"] == contacts._OSASCRIPT_TIMEOUT == 45.0
        assert osascript.calls[0]["script"][0] == "on run argv"

    def test_empty_address_book_is_ok(self, osascript):
        result = payload(contacts.contacts_tool("list"))
        assert result == {"ok": True, "action": "list", "count": 0, "contacts": []}

    def test_invalid_limit_uses_the_default(self, osascript):
        payload(contacts.contacts_tool("list", limit="junk"))
        assert osascript.calls[0]["arguments"] == ["20"]

    def test_limit_is_capped_at_the_maximum(self, osascript):
        payload(contacts.contacts_tool("list", limit=9999))
        assert osascript.calls[0]["arguments"] == ["200"]

    def test_platform_gate_does_not_call_osascript(self, monkeypatch):
        monkeypatch.setattr(contacts, "is_macos", lambda: False)
        result = payload(contacts.contacts_tool("list"))
        assert result["code"] == "platform_unsupported"
        assert "macOS" in result["error"]


# ── search ───────────────────────────────────────────────────────────────────

class TestSearch:
    def test_returns_phones_emails_and_organization(self, osascript):
        osascript.stdout = person(
            "id-9", "Иван Петров", "Acme", ("+7 999 111-22-33", "+7 999 111-22-44"), ("ivan@acme.dev",)
        ) + "\n"

        result = payload(contacts.contacts_tool("search", query="  Иван  ", limit=5))

        assert result["ok"] is True
        assert result["query"] == "Иван"
        assert result["contacts"][0] == {
            "id": "id-9",
            "name": "Иван Петров",
            "organization": "Acme",
            "phones": ["+7 999 111-22-33", "+7 999 111-22-44"],
            "emails": ["ivan@acme.dev"],
        }
        assert osascript.calls[0]["arguments"][0] == "5"
        assert "Иван" in osascript.calls[0]["arguments"]

    def test_query_is_required(self, osascript):
        result = payload(contacts.contacts_tool("search", query="   "))
        assert result["code"] == "query_required"
        assert osascript.calls == []

    def test_query_length_is_bounded(self, osascript):
        result = payload(contacts.contacts_tool("search", query="x" * 301))
        assert result["code"] == "query_too_long"
        assert osascript.calls == []

    def test_digit_only_query_asks_for_the_normalizing_scan(self, osascript):
        osascript.stdout = person("id-1", "Алина", "", ("8 (918) 218-89-15",)) + "\n"

        result = payload(contacts.contacts_tool("search", query="89182188915"))

        assert result["ok"] is True
        assert osascript.calls[0]["arguments"][:3] == ["20", "1", "89182188915"]

    def test_formatted_phone_passes_both_forms(self, osascript):
        osascript.stdout = ""
        payload(contacts.contacts_tool("search", query="8 (918) 218-89-15"))

        arguments = osascript.calls[0]["arguments"]
        assert arguments[1] == "1"
        assert arguments[2] == "89182188915"
        assert "8 (918) 218-89-15" in arguments[3:]
        assert "79182188915" in arguments[3:]

    def test_name_query_does_not_enable_the_scan(self, osascript):
        osascript.stdout = ""
        payload(contacts.contacts_tool("search", query="Алина"))
        assert osascript.calls[0]["arguments"][:3] == ["20", "0", ""]

    def test_search_limit_is_capped(self, osascript):
        osascript.stdout = ""
        payload(contacts.contacts_tool("search", query="x", limit=9999))
        assert osascript.calls[0]["arguments"][0] == "200"

    def test_query_never_reaches_the_script_text(self, osascript):
        osascript.stdout = ""
        contacts.contacts_tool("search", query='"; do shell script "touch /tmp/pwned"')
        script_text = "\n".join(osascript.calls[0]["script"])
        assert "do shell script" not in script_text
        assert "/tmp/pwned" not in script_text


# ── get ──────────────────────────────────────────────────────────────────────

class TestGet:
    def test_get_by_id(self, osascript):
        osascript.stdout = "OK" + US + person("id-1", "Алина", "", ("8 (918) 218-89-15",), ("a@example.com",))

        result = payload(contacts.contacts_tool("get", contact_id=" id-1 "))

        assert result["ok"] is True
        assert result["contact"]["id"] == "id-1"
        assert result["contact"]["phones"] == ["8 (918) 218-89-15"]
        assert osascript.calls[0]["arguments"] == ["id-1", ""]

    def test_get_by_exact_name(self, osascript):
        osascript.stdout = "OK" + US + person("id-2", "Мама", "Семья")

        result = payload(contacts.contacts_tool("get", name="Мама"))

        assert result["contact"]["organization"] == "Семья"
        assert osascript.calls[0]["arguments"] == ["", "Мама"]

    def test_get_requires_id_or_name(self, osascript):
        result = payload(contacts.contacts_tool("get", contact_id="  ", name=""))
        assert result["code"] == "name_required"
        assert osascript.calls == []

    def test_not_found_record_is_typed(self, osascript):
        osascript.stdout = "ERR" + US + "contact_not_found"

        result = payload(contacts.contacts_tool("get", name="Никто"))

        assert result["code"] == "contact_not_found"
        assert "не найден" in result["error"].lower()

    def test_unexpected_output_is_reported(self, osascript):
        osascript.stdout = "garbage"

        result = payload(contacts.contacts_tool("get", name="Никто"))

        assert result["code"] == "osascript_failed"

    def test_overlong_id_is_rejected(self, osascript):
        result = payload(contacts.contacts_tool("get", contact_id="x" * 301))
        assert result["code"] == "id_too_long"
        assert osascript.calls == []


# ── failures ─────────────────────────────────────────────────────────────────

class TestOsascriptFailures:
    def test_permission_denied_carries_the_settings_instruction(self, osascript):
        osascript.responses = [("", 1, "Not authorized to send Apple events to Contacts. (-1743)")]

        result = payload(contacts.contacts_tool("list"))

        assert result["ok"] is False
        assert result["action"] == "list"
        assert result["code"] == "permission_denied"
        assert result["app"] == "Contacts"
        assert "Автоматизация" in result["instruction"]
        assert "Контакты" in result["error"]
        assert "-1743" in result["detail"]

    @pytest.mark.parametrize("stderr", [
        "execution error: Contacts got an error: Not permitted. (-1744)",
        "Contacts got an error: User consent required. (-10004)",
    ])
    def test_other_tcc_codes_are_permission_denied(self, osascript, stderr):
        osascript.responses = [("", 1, stderr)]
        assert payload(contacts.contacts_tool("list"))["code"] == "permission_denied"

    def test_two_timeouts_are_permission_pending_with_retry(self, osascript):
        osascript.exc = subprocess.TimeoutExpired(["osascript"], 45.0)

        result = payload(contacts.contacts_tool("list"))

        assert result["ok"] is False
        assert result["action"] == "list"
        assert result["code"] == "permission_pending"
        assert result["app"] == "Contacts"
        assert result["timeout_seconds"] == 45
        assert "45" in result["error"] and "10" in result["error"]
        assert "Автоматизация" in result["instruction"]
        assert "Контакты" in result["error"]
        assert result["retry"] is True
        assert result["retry_label"] == "Повторить"
        assert result["diagnosis"] == "permission_dialog_pending"
        assert [call["timeout"] for call in osascript.calls] == [45.0, 10.0]

    def test_list_timeout_is_retried_once_and_returns_data(self, osascript):
        osascript.responses = [
            subprocess.TimeoutExpired(["osascript"], 45.0),
            (person("id-1", "Алина"), 0, ""),
        ]

        result = payload(contacts.contacts_tool("list"))

        assert result["ok"] is True
        assert result["count"] == 1
        assert result["contacts"][0]["name"] == "Алина"
        assert [call["timeout"] for call in osascript.calls] == [45.0, 10.0]
        assert osascript.calls[0]["script"] == osascript.calls[1]["script"]
        assert contacts._CONTACTS_APP in pim._AUTOMATION_PROVEN

    def test_two_timeouts_are_permission_pending_after_the_retry(self, osascript):
        osascript.responses = [
            subprocess.TimeoutExpired(["osascript"], 45.0),
            subprocess.TimeoutExpired(["osascript"], 10.0),
        ]

        result = payload(contacts.contacts_tool("list"))

        assert result["code"] == "permission_pending"
        assert [call["timeout"] for call in osascript.calls] == [45.0, 10.0]
        assert "автоматический повтор" in result["error"]

    def test_second_timeout_is_the_distinct_osascript_timeout(self, osascript):
        osascript.exc = subprocess.TimeoutExpired(["osascript"], 45.0)

        first = payload(contacts.contacts_tool("list"))
        second = payload(contacts.contacts_tool("list"))

        assert first["code"] == "permission_pending"
        assert second["code"] == "osascript_timeout"
        assert second["diagnosis"] == "apple_event_hung"

    def test_missing_osascript(self, osascript):
        osascript.exc = FileNotFoundError("osascript")
        assert payload(contacts.contacts_tool("list"))["code"] == "osascript_missing"

    def test_generic_script_failure_keeps_the_detail(self, osascript):
        osascript.responses = [("", 1, "Contacts got an error: AppleEvent timed out.")]

        result = payload(contacts.contacts_tool("list"))

        assert result["code"] == "osascript_failed"
        assert "AppleEvent timed out" in result["error"]

    def test_missing_application_is_typed(self, osascript):
        osascript.responses = [("", 1, "Can't get application \"Contacts\". (-10814)")]
        assert payload(contacts.contacts_tool("list"))["code"] == "app_unavailable"


class TestAutomationProbe:
    """0.1.7.8: a cold Contacts launch must not become a 45-second silence.

    The reported failure: the first contacts search after launch returned
    permission_pending after 45 s while the Automation grant was already
    given; the repeat answered instantly.  The fast probe missed the cold
    launch and the code fell through to the real 45-second script.
    """

    @pytest.fixture(autouse=True)
    def unproven(self):
        pim._AUTOMATION_PROVEN.clear()

    def test_cold_start_retry_answers_then_the_next_call_skips_the_probe(self, osascript):
        osascript.responses = [
            subprocess.TimeoutExpired(["osascript"], 5.0),
            ("", 0, ""),
            (person("id-9", "Иван Петров", "", ("+7 999 111-22-33",)), 0, ""),
            (person("id-9", "Иван Петров", "", ("+7 999 111-22-33",)), 0, ""),
        ]

        first = payload(contacts.contacts_tool("search", query="Иван"))
        second = payload(contacts.contacts_tool("search", query="Иван"))

        assert first["ok"] is True and first["count"] == 1
        assert second["ok"] is True and second["count"] == 1
        assert [call["timeout"] for call in osascript.calls] == [5.0, 8.0, 45.0, 45.0]
        assert osascript.calls[0]["script"] == pim.automation_probe_script("Contacts")
        assert osascript.calls[1]["script"] == pim.automation_probe_script("Contacts")
        assert osascript.calls[2]["script"] == contacts._CONTACTS_SEARCH_SCRIPT
        assert osascript.calls[3]["script"] == contacts._CONTACTS_SEARCH_SCRIPT
        assert "Contacts" in pim._AUTOMATION_PROVEN

    def test_a_normal_probe_answers_and_is_cached(self, osascript):
        osascript.responses = [
            ("", 0, ""),
            (person("id-1", "Алина"), 0, ""),
            (person("id-1", "Алина"), 0, ""),
        ]

        first = payload(contacts.contacts_tool("list"))
        second = payload(contacts.contacts_tool("list"))

        assert first["ok"] is True and second["ok"] is True
        assert [call["timeout"] for call in osascript.calls] == [5.0, 45.0, 45.0]
        assert osascript.calls[0]["script"] == pim.automation_probe_script("Contacts")

    def test_two_silent_probes_return_the_typed_error_within_budget(self, osascript):
        osascript.responses = [
            subprocess.TimeoutExpired(["osascript"], 5.0),
            subprocess.TimeoutExpired(["osascript"], 8.0),
            ("", 0, ""),  # Notes answers: proof the Prism client is allowed
        ]

        result = payload(contacts.contacts_tool("search", query="Иван"))

        assert result["ok"] is False
        assert result["action"] == "search"
        assert result["code"] == "automation_permission_required"
        assert result["app"] == "Contacts"
        assert result["settings_url"] == (
            "x-apple.systempreferences:com.apple.preference.security?Privacy_Automation"
        )
        assert result["working_apps"] == ["Notes"]
        assert result["probe_timeout_seconds"] == 5.0
        assert result["retry_timeout_seconds"] == 8.0
        assert result["probe_budget_seconds"] == 15.0
        assert result["diagnosis"] == "automation_permission_missing"
        assert result["retry"] is True and result["retry_label"] == "Повторить"
        # 5 s fast probe + one 8 s retry + one 1.5 s proof probe: the typed
        # answer is ready in 14.5 s and the real 45-second search never starts.
        assert [call["timeout"] for call in osascript.calls] == [5.0, 8.0, 1.5]
        assert sum(call["timeout"] for call in osascript.calls) < 15.0
        assert osascript.calls[-1]["script"] == pim.automation_probe_script("Notes")
        assert all(
            call["script"] != contacts._CONTACTS_SEARCH_SCRIPT for call in osascript.calls
        )

    def test_two_silent_probes_without_proof_still_stop_before_45_seconds(self, osascript):
        osascript.responses = [
            subprocess.TimeoutExpired(["osascript"], 5.0),
            subprocess.TimeoutExpired(["osascript"], 8.0),
            subprocess.TimeoutExpired(["osascript"], 1.5),
        ]

        result = payload(contacts.contacts_tool("list"))

        assert result["code"] == "automation_permission_required"
        assert result["working_apps"] == []
        assert "Другие приложения сейчас не ответили" in result["proof"]
        assert [call["timeout"] for call in osascript.calls] == [5.0, 8.0, 1.5]
        assert all(
            call["script"] != contacts._CONTACTS_LIST_SCRIPT for call in osascript.calls
        )

    def test_probe_refusal_is_the_same_typed_answer(self, osascript):
        osascript.responses = [
            ("", 1, "Not authorized to send Apple events to Contacts. (-1743)"),
            ("", 0, ""),  # Notes answers
        ]

        result = payload(contacts.contacts_tool("list"))

        assert result["code"] == "automation_permission_required"
        assert "-1743" in result["detail"]
        assert result["working_apps"] == ["Notes"]
        assert [call["timeout"] for call in osascript.calls] == [5.0, 1.5]
        assert "Contacts" not in pim._AUTOMATION_PROVEN
        assert all(
            call["script"] != contacts._CONTACTS_LIST_SCRIPT for call in osascript.calls
        )

    def test_probe_app_error_keeps_the_real_script_diagnosis(self, osascript):
        """A -10814 on the probe is not a permission answer and is not retried."""
        osascript.responses = [
            ("", 1, "Can't get application \"Contacts\". (-10814)"),
            ("", 1, "Can't get application \"Contacts\". (-10814)"),
        ]

        result = payload(contacts.contacts_tool("list"))

        assert result["code"] == "app_unavailable"
        assert "-10814" in result["error"]
        assert "Автоматизация" not in result["error"]
        assert [call["timeout"] for call in osascript.calls] == [5.0, 45.0]


class TestAppLaunchRecovery:
    """0.1.7.12: a cold Contacts launch is retried before ``app_unavailable``.

    ``open -a Contacts`` failed with "Unable to find application named" even
    though the app was on disk; the bundle id ``com.apple.AddressBook`` and the
    absolute ``/System/Applications/Contacts.app`` path are the two fallbacks.
    """

    @pytest.fixture
    def contacts_bundle(self, tmp_path, monkeypatch):
        bundle = tmp_path / "Contacts.app"
        executable = bundle / "Contents" / "MacOS" / "Contacts"
        executable.parent.mkdir(parents=True)
        executable.write_text("#!/bin/sh\n", encoding="utf-8")
        executable.chmod(0o755)
        monkeypatch.setitem(pim._APP_BUNDLES, "Contacts", (str(bundle),))
        return bundle

    def test_minus_600_launches_by_bundle_id_then_retries(self, osascript):
        osascript.responses = [
            ("", 1, "execution error: Программа не работает. (-600)"),
            ("", 0, ""),  # readiness probe
            (person("id-1", "Алина"), 0, ""),
        ]
        osascript.open_responses = [(0, "")]

        result = payload(contacts.contacts_tool("list"))

        assert result["ok"] is True
        assert result["count"] == 1
        assert osascript.open_calls == [
            {"arguments": ["-b", "com.apple.AddressBook"], "timeout": pim._OPEN_TIMEOUT}
        ]
        assert [call["timeout"] for call in osascript.calls] == [45.0, 8.0, 45.0]
        assert osascript.calls[1]["script"] == pim.automation_probe_script("Contacts")
        assert "Contacts" in pim._LAUNCHED_APPS

    def test_bundle_id_failure_falls_back_to_the_bundle_path(
        self, osascript, contacts_bundle
    ):
        osascript.responses = [
            ("", 1, "execution error: Программа не работает. (-600)"),
            ("", 0, ""),
            (person("id-1", "Алина"), 0, ""),
        ]
        osascript.open_responses = [(1, "Unable to find application named"), (0, "")]

        result = payload(contacts.contacts_tool("list"))

        assert result["ok"] is True
        assert [call["arguments"] for call in osascript.open_calls] == [
            ["-b", "com.apple.AddressBook"],
            [str(contacts_bundle)],
        ]

    def test_two_failed_launches_return_attempts_and_lsregister(
        self, osascript, contacts_bundle
    ):
        osascript.returncode = 1
        osascript.stderr = "execution error: Программа не работает. (-600)"

        result = payload(contacts.contacts_tool("list"))

        assert result["code"] == "app_unavailable"
        assert result["app"] == "Contacts"
        assert result["launch_attempt_count"] == 2
        assert [a["method"] for a in result["launch_attempts"]] == ["bundle_id", "path"]
        assert [a["target"] for a in result["launch_attempts"]] == [
            "com.apple.AddressBook",
            str(contacts_bundle),
        ]
        assert all(a["answered"] is False for a in result["launch_attempts"])
        assert all(a["wait_timeout_seconds"] == 8.0 for a in result["launch_attempts"])
        assert result["launch_cached"] is False
        assert "Попытки запуска" in result["launch_summary"]
        assert "lsregister" in result["hint"]
        assert "Автоматизация" not in result["error"]
        # Only the real Contacts script ran: both `open` calls failed before
        # a readiness probe could start.
        assert [call["timeout"] for call in osascript.calls] == [45.0]

    @pytest.mark.parametrize(
        "stderr",
        [
            "Can't get application \"Contacts\". (-10827)",
            "Contacts got an error: OSAUndefinedVariable (-2753)",
        ],
    )
    def test_other_launch_codes_enter_the_recovery(self, osascript, stderr):
        osascript.responses = [("", 1, stderr), ("", 0, ""), (person("id-1", "Алина"), 0, "")]
        osascript.open_responses = [(0, "")]

        result = payload(contacts.contacts_tool("list"))

        assert result["ok"] is True
        assert len(osascript.open_calls) == 1

    def test_successful_launch_is_cached_for_the_process(self, osascript):
        osascript.responses = [
            ("", 1, "execution error: Программа не работает. (-600)"),
            ("", 0, ""),
            (person("id-1", "Алина"), 0, ""),
            ("", 1, "execution error: Программа не работает. (-600)"),
            ("", 1, "execution error: Программа не работает. (-600)"),
        ]
        osascript.open_responses = [(0, "")]

        first = payload(contacts.contacts_tool("list"))
        second = payload(contacts.contacts_tool("list"))

        assert first["ok"] is True
        assert second["code"] == "app_unavailable"
        assert second["launch_cached"] is True
        assert second["launch_attempts"] == []
        assert len(osascript.open_calls) == 1

    def test_open_timeout_still_tries_the_path(self, osascript, contacts_bundle):
        osascript.responses = [
            ("", 1, "execution error: Программа не работает. (-600)"),
            ("", 0, ""),
            (person("id-1", "Алина"), 0, ""),
        ]
        osascript.open_responses = [subprocess.TimeoutExpired(["open"], 8.0), (0, "")]

        result = payload(contacts.contacts_tool("list"))

        assert result["ok"] is True
        assert len(osascript.open_calls) == 2


# ── parsing ──────────────────────────────────────────────────────────────────

class TestParsing:
    def test_crlf_and_empty_multi_values(self, osascript):
        osascript.stdout = (
            person("id-1", "Первый", "", ()) + "\r\n"
            + record("id-2", "Второй", "Org", RS + "+7 1" + RS + RS, "") + "\r\n"
        )

        result = payload(contacts.contacts_tool("list"))

        assert result["count"] == 2
        by_name = {item["name"]: item for item in result["contacts"]}
        assert by_name["Второй"]["phones"] == ["+7 1"]
        assert by_name["Второй"]["emails"] == []

    def test_short_records_are_padded(self, osascript):
        osascript.stdout = record("id-1", "Только имя") + "\n"
        result = payload(contacts.contacts_tool("list"))
        assert result["contacts"][0]["organization"] == ""
        assert result["contacts"][0]["phones"] == []


# ── unified envelope ─────────────────────────────────────────────────────────


class TestEnvelope:
    """Contacts shares {ok, action, code?, error?, ...} with the other PIM tools."""

    @pytest.mark.parametrize(
        "kwargs,action,code",
        [
            ({"action": "search", "query": "  "}, "search", "query_required"),
            ({"action": "get"}, "get", "name_required"),
            ({"action": "get", "contact_id": "x" * 301}, "get", "id_too_long"),
            ({"action": "erase"}, "erase", "action_invalid"),
        ],
    )
    def test_errors_carry_ok_and_action(self, osascript, kwargs, action, code):
        result = payload(contacts.contacts_tool(**kwargs))
        assert result["ok"] is False
        assert result["action"] == action
        assert result["code"] == code
        assert result["error"]
        assert osascript.calls == []

    def test_generic_failure_carries_ok_and_action(self, osascript):
        osascript.responses = [("", 1, "Contacts got an error: boom (-2700)")]
        result = payload(contacts.contacts_tool("search", query="Иван"))
        assert result["ok"] is False
        assert result["action"] == "search"
        assert result["code"] == "osascript_failed"

    def test_success_carries_ok_and_action(self, osascript):
        osascript.stdout = ""
        result = payload(contacts.contacts_tool("list"))
        assert result["ok"] is True
        assert result["action"] == "list"


# ── registration and discovery ───────────────────────────────────────────────

class TestRegistration:
    def test_tool_is_registered_in_the_pim_toolset(self):
        entry = registry.get_entry("contacts")

        assert entry is not None
        assert entry.toolset == "prism_pim_tools"
        assert entry.schema["name"] == "contacts"
        assert entry.schema["description"]

    def test_module_is_auto_discovered(self):
        from tools.registry import discover_builtin_tools

        assert "tools.prism_contacts_tool" in set(discover_builtin_tools())

    def test_toolset_resolves_and_rides_with_prism_system(self):
        assert "contacts" in set(resolve_toolset("prism_pim_tools"))
        assert "contacts" in set(resolve_toolset("prism_system"))

    def test_schema_is_a_closed_object_with_action_enum(self):
        function = registry.get_definitions({"contacts"}).pop()["function"]
        parameters = function["parameters"]

        assert parameters["type"] == "object"
        assert parameters.get("additionalProperties") is False
        assert parameters["required"] == ["action"]
        assert parameters["properties"]["action"]["enum"] == ["search", "list", "get"]
        assert parameters["properties"]["limit"]["maximum"] == contacts._SEARCH_LIMIT

    def test_description_documents_permissions_and_read_only(self):
        description = registry.get_entry("contacts").schema["description"].lower()
        assert "permission_denied" in description
        assert "automation_permission_required" in description
        assert "eight-second retry" in description
        assert "45 seconds" in description
        assert "permission_pending" in description
        assert "never creates" in description

    def test_russian_aliases_cover_contacts(self):
        assert _RU_ALIASES["контакты"] == "contacts"
        assert _RU_ALIASES["телефон"] == "phone"
        assert _RU_ALIASES["почта"] == "email"
        assert _RU_ALIASES["организация"] == "organization"


@pytest.fixture(scope="module")
def catalog():
    from tools.registry import discover_builtin_tools

    discover_builtin_tools()
    names = set(registry.get_all_tool_names())
    names.update({"contacts", "notes", "calendar", "reminders", "weather", "search_files"})
    return build_catalog(registry.get_definitions(names))


class TestToolSearchDiscovery:
    @pytest.mark.parametrize("query,expected", [
        ("контакты", "contacts"),
        ("контакт", "contacts"),
        ("найти контакт по имени", "contacts"),
        ("телефон", "contacts"),
        ("телефон контакта", "contacts"),
        ("почта контакта", "contacts"),
        ("email контакта", "contacts"),
        ("организация контакта", "contacts"),
        ("записная книжка", "contacts"),
        ("contacts", "contacts"),
    ])
    def test_russian_and_english_queries_reach_the_tool(self, catalog, query, expected):
        hits = [entry.name for entry in search_catalog(catalog, query, limit=5)]
        assert hits, f"query {query!r} returned nothing"
        assert hits[0] == expected, hits

    def test_bridge_dispatch_finds_contacts(self):
        from tools.tool_search import dispatch_tool_search

        result = json.loads(dispatch_tool_search(
            {"queries": ["контакты", "телефон"], "limit": 3},
            current_tool_defs=registry.get_definitions({"contacts", "notes", "calendar"}),
        ))

        assert [group["matches"][0] for group in result["results"]] == ["contacts", "contacts"]
        assert result["tools"]["contacts"]["source_name"] == "prism_pim_tools"
