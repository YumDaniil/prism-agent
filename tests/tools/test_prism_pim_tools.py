"""Apple Notes and Calendar tools: protocol, limits, approvals, permissions, discovery."""

from __future__ import annotations

import json
import subprocess
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

import tools.prism_pim_tools as pim
from tools.registry import registry
from tools.tool_search_catalog import build_catalog, search_catalog
from toolsets import resolve_toolset

US = "\x1f"
#: Original probe, saved before the autouse fixture replaces the module attribute.
_REAL_NOTES_DISPLAY_LANGUAGE = pim._notes_display_language


def payload(result: str) -> dict:
    value = json.loads(result)
    assert isinstance(value, dict)
    return value


def record(*fields: str) -> str:
    return US.join(fields)


@pytest.fixture(autouse=True)
def reset_timeout_state():
    """Timeout/Automation diagnosis is process state; every test starts clean.

    The proven set is seeded with every PIM app so the call-index assertions in
    the existing tests describe the steady state (each app already answered
    once, so no permission probe runs).  Tests for the probe clear the set
    explicitly.
    """
    pim._TIMEOUT_STATE.clear()
    pim._AUTOMATION_PROVEN.clear()
    pim._AUTOMATION_PROVEN.update(
        {pim._NOTES_APP, pim._CALENDAR_APP, pim._REMINDERS_APP, pim._CONTACTS_APP}
    )
    pim._LAUNCHED_APPS.clear()
    yield
    pim._TIMEOUT_STATE.clear()
    pim._AUTOMATION_PROVEN.clear()
    pim._LAUNCHED_APPS.clear()


@pytest.fixture(autouse=True)
def pin_notes_language(monkeypatch):
    """Pin built-in Notes folder labels to English; Russian tests override this.

    The real probe reads macOS ``AppleLocale`` first, so without the pin the
    same assertion would pass on CI (English) and fail on a Russian Mac.
    """
    monkeypatch.setattr(pim, "_notes_display_language", lambda: "en")


@pytest.fixture
def macos(monkeypatch):
    monkeypatch.setattr(pim, "is_macos", lambda: True)


@pytest.fixture
def osascript(monkeypatch, macos):
    """Replace the osascript runner; queue stdout/rc/stderr per call.

    ``open`` is faked too: a unit test must never start the real Calendar
    just because it simulates a -600.  By default both launch attempts fail.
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
        return subprocess.CompletedProcess(
            ["osascript"], state.returncode, state.stdout, state.stderr
        )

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

    monkeypatch.setattr(pim, "run_osascript", fake)
    monkeypatch.setattr(pim, "run_open", fake_open)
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
        return json.dumps({"error": "Пользователь запретил действие", "code": "approval_denied"}, ensure_ascii=False)

    monkeypatch.setattr(pim, "require_approval", deny)


# ── Notes: reads ─────────────────────────────────────────────────────────────

class TestNotesList:
    def test_returns_newest_first_and_caps_limit(self, osascript):
        osascript.stdout = "\n".join([
            record("id-1", "Старая", "2026-11-01T09:00:00", "Работа"),
            record("id-2", "Новая", "2026-11-14T21:00:00", "Личное"),
            record("id-3", "Средняя", "2026-11-07T12:00:00", "Работа"),
        ]) + "\n"

        result = payload(pim.notes_tool("list", limit=2))

        assert result["ok"] is True
        assert result["count"] == 2
        assert [note["id"] for note in result["notes"]] == ["id-2", "id-3"]
        assert result["notes"][0]["folder"] == "Личное"
        assert osascript.calls[0]["arguments"] == ["5000"]
        assert osascript.calls[0]["timeout"] == pim._OSASCRIPT_TIMEOUT == 45.0
        assert osascript.calls[0]["script"][0] == "on run argv"

    def test_empty_library_is_ok(self, osascript):
        osascript.stdout = ""
        result = payload(pim.notes_tool("list"))
        assert result == {"ok": True, "action": "list", "count": 0, "notes": []}

    def test_invalid_limit_falls_back_to_default(self, osascript):
        osascript.stdout = ""
        payload(pim.notes_tool("list", limit="junk"))
        assert osascript.calls[0]["arguments"] == ["5000"]

    def test_platform_gate_does_not_call_osascript(self, monkeypatch):
        monkeypatch.setattr(pim, "is_macos", lambda: False)
        result = payload(pim.notes_tool("list"))
        assert result["code"] == "platform_unsupported"
        assert "macOS" in result["error"]


class TestNotesSearch:
    def test_returns_snippet_and_folder(self, osascript):
        osascript.stdout = record(
            "id-9", "План", "2026-11-14T10:00:00", "Работа", "…обсудить план релиза…"
        ) + "\n"

        result = payload(pim.notes_tool("search", query="релиз", limit=5))

        assert result["ok"] is True
        assert result["query"] == "релиз"
        assert result["notes"][0]["snippet"] == "…обсудить план релиза…"
        assert osascript.calls[0]["arguments"] == ["релиз", "5"]

    def test_query_is_required(self, osascript):
        result = payload(pim.notes_tool("search", query="   "))
        assert result["code"] == "query_required"
        assert osascript.calls == []

    def test_limit_is_capped_at_search_maximum(self, osascript):
        osascript.stdout = ""
        payload(pim.notes_tool("search", query="x", limit=9999))
        assert osascript.calls[0]["arguments"] == ["x", "200"]


class TestNotesRead:
    def test_read_by_id_returns_text_and_optional_html(self, osascript):
        osascript.stdout = record(
            "OK", "id-1", "План", "2026-11-14T10:00:00", "Работа", "exact", "1",
            "Строка один\nСтрока два", "<div>Строка один</div>",
        )

        result = payload(pim.notes_tool("read", note_id="id-1", include_html=True))

        assert result["ok"] is True
        assert result["matched_by"] == "exact"
        note = result["note"]
        assert note["text"] == "Строка один\nСтрока два"
        assert note["html"] == "<div>Строка один</div>"
        assert note["match_count"] == 1
        assert note["truncated"] is False
        assert osascript.calls[0]["arguments"] == ["id-1"]

    def test_read_by_name_reports_partial_match(self, osascript):
        osascript.stdout = record(
            "OK", "id-2", "План релиза", "2026-11-14T10:00:00", "Работа", "partial", "3",
            "Текст", "<div>Текст</div>",
        )

        result = payload(pim.notes_tool("read", name="План"))

        assert result["note"]["id"] == "id-2"
        assert result["matched_by"] == "partial"
        assert result["note"]["match_count"] == 3
        assert "html" not in result["note"]

    def test_exact_match_counts_the_one_visible_note(self, osascript):
        """The 0.1.6.15 bug: one exact note reported match_count=2.

        ``every note`` at application level also sees «Recently Deleted», so a
        deleted duplicate was counted.  An exact title now always answers with
        one note and one match, consistently with ``matched_by``.
        """
        osascript.stdout = record(
            "OK", "id-1", "План", "2026-11-14T10:00:00", "Работа", "exact", "2",
            "Текст", "<div>Текст</div>",
        )

        result = payload(pim.notes_tool("read", name="План"))

        assert result["matched_by"] == "exact"
        assert result["note"]["match_count"] == 1

    def test_match_count_is_never_below_one(self, osascript):
        osascript.stdout = record(
            "OK", "id-1", "План", "2026-11-14T10:00:00", "Работа", "partial", "0", "x", "<div>x</div>"
        )

        result = payload(pim.notes_tool("read", name="План"))

        assert result["note"]["match_count"] == 1

    def test_matched_by_is_derived_when_the_script_omits_it(self, osascript):
        osascript.stdout = record(
            "OK", "id-1", "План", "2026-11-14T10:00:00", "Работа", "", "", "x", "<div>x</div>"
        )

        exact = payload(pim.notes_tool("read", name="План"))
        partial = payload(pim.notes_tool("read", name="План ра"))

        assert exact["matched_by"] == "exact"
        assert exact["note"]["match_count"] == 1
        assert partial["matched_by"] == "partial"
        assert partial["note"]["match_count"] == 1

    def test_read_requires_id_or_name(self, osascript):
        result = payload(pim.notes_tool("read"))
        assert result["code"] == "note_target_required"
        assert osascript.calls == []

    def test_read_does_not_request_approval(self, osascript, approvals):
        osascript.stdout = record(
            "OK", "id-1", "План", "2026-11-14T10:00:00", "Работа", "exact", "1", "x", "<div>x</div>",
        )
        payload(pim.notes_tool("read", note_id="id-1"))
        assert approvals == []

    def test_missing_note_is_typed(self, osascript):
        osascript.stdout = record("ERR", "note_not_found")
        result = payload(pim.notes_tool("read", note_id="missing"))
        assert result["code"] == "note_not_found"

    def test_long_text_is_truncated(self, osascript):
        osascript.stdout = record(
            "OK", "id-1", "Длинная", "2026-11-14T10:00:00", "Работа", "exact", "1",
            "x" * (pim._NOTES_BODY_LIMIT + 10), "<div/>",
        )
        result = payload(pim.notes_tool("read", note_id="id-1"))
        assert result["note"]["truncated"] is True
        assert len(result["note"]["text"]) == pim._NOTES_BODY_LIMIT


class TestNotesReadScript:
    """The AppleScript text itself is part of the contract, not just the parser.

    ``plainText`` is a case-insensitive alias of Notes' ``plaintext`` property:
    inside ``tell application "Notes"`` the old script wrote the *property*
    instead of a variable and Notes refused with -10006.  These tests pin the
    rename and prove the fix on a real AppleScript compiler.
    """

    def test_read_scripts_never_shadow_notes_properties(self):
        for script in (pim._NOTES_READ_BY_ID_SCRIPT, pim._NOTES_READ_BY_NAME_SCRIPT):
            body = "\n".join(script)
            assert "plainText" not in body
            assert "htmlText" not in body
            assert "thePlain" in body and "theHtml" in body
            # Both variables are initialised before the tell block, so the
            # compiler binds them as locals rather than as app properties.
            tell = script.index('tell application "Notes"')
            assert script.index('set thePlain to ""') < tell
            assert script.index('set theHtml to ""') < tell

    @pytest.mark.macos_only
    def test_read_scripts_compile_and_decompile_to_local_variables(self, tmp_path):
        for index, script in enumerate(
            (pim._NOTES_READ_BY_ID_SCRIPT, pim._NOTES_READ_BY_NAME_SCRIPT)
        ):
            source = tmp_path / f"notes-read-{index}.applescript"
            compiled = tmp_path / f"notes-read-{index}.scpt"
            source.write_text("\n".join(script) + "\n", encoding="utf-8")

            built = subprocess.run(
                ["osacompile", "-o", str(compiled), str(source)],
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
            assert built.returncode == 0, built.stderr

            decompiled = subprocess.run(
                ["osadecompile", str(compiled)],
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
            assert decompiled.returncode == 0, decompiled.stderr
            text = decompiled.stdout
            assert 'set thePlain to ""' in text
            assert 'set theHtml to ""' in text
            assert "set plaintext to " not in text

    def test_read_by_id_dispatches_the_id_script(self, osascript):
        osascript.stdout = record(
            "OK", "id-1", "План", "2026-11-14T10:00:00", "", "exact", "1", "x", "<div>x</div>"
        )
        payload(pim.notes_tool("read", note_id="id-1"))

        assert osascript.calls[0]["script"] == pim._NOTES_READ_BY_ID_SCRIPT

    def test_read_by_name_dispatches_the_name_script(self, osascript):
        osascript.stdout = record(
            "OK", "id-1", "План", "2026-11-14T10:00:00", "", "exact", "1", "x", "<div>x</div>"
        )
        payload(pim.notes_tool("read", name="План"))

        assert osascript.calls[0]["script"] == pim._NOTES_READ_BY_NAME_SCRIPT

    def test_read_by_name_passes_every_trash_folder_name(self, osascript):
        """The script can only skip «Recently Deleted» if it is told the names."""
        osascript.stdout = record(
            "OK", "id-1", "План", "2026-11-14T10:00:00", "", "exact", "1", "x", "<div>x</div>"
        )
        payload(pim.notes_tool("read", name="План"))

        arguments = osascript.calls[0]["arguments"]
        assert arguments[0] == "План"
        assert set(arguments[1:]) == set(pim._TRASH_FOLDER_NAMES)
        assert len(arguments) == 1 + len(pim._TRASH_FOLDER_NAMES)

    def test_read_by_id_still_passes_only_the_id(self, osascript):
        osascript.stdout = record(
            "OK", "id-1", "План", "2026-11-14T10:00:00", "", "exact", "1", "x", "<div>x</div>"
        )
        payload(pim.notes_tool("read", note_id="id-1"))

        assert osascript.calls[0]["arguments"] == ["id-1"]

    def test_name_script_drops_trash_before_it_counts(self):
        body = "\n".join(pim._NOTES_READ_BY_NAME_SCRIPT)

        assert "set trashNames to {}" in body
        assert "items 2 thru -1 of argv" in body
        # Both the exact and the partial pass filter, and the count is reported
        # only after those filters.
        assert body.count("my isTrashFolder(folderName, trashNames)") == 2
        assert body.index("my isTrashFolder(folderName, trashNames)") < body.index(
            "((count of matches) as text)"
        )

    def test_trash_filter_compares_folder_names_exactly(self):
        """``is in`` on AppleScript strings is a substring test.

        A normal folder called «Корзина идей» or «Notes Archive» must survive
        the filter, so the handler compares whole names.
        """
        body = "\n".join(pim._NOTES_READ_BY_NAME_SCRIPT)

        assert "theFolder is item i of theTrashNames" in body
        assert "folderName is not in trashNames" not in body


class TestNotesCreate:
    def test_create_passes_escaped_html_and_returns_note(self, osascript, approvals):
        osascript.stdout = record("OK", "id-7", "Покупки", "2026-11-14T12:00:00", "Личное")

        result = payload(
            pim.notes_tool("create", title="Покупки", body="Молоко <2 л>\nХлеб", folder="Личное")
        )

        assert result["ok"] is True
        assert result["created"] is True
        assert result["note"]["id"] == "id-7"
        assert result["note"]["folder"] == "Личное"
        assert approvals[0]["tool"] == "notes"
        assert approvals[0]["arguments"]["action"] == "create"
        assert osascript.calls[0]["arguments"][0] == "Покупки"
        assert osascript.calls[0]["arguments"][1] == (
            "<div>Молоко &lt;2 л&gt;<br>Хлеб</div>"
        )
        assert osascript.calls[0]["arguments"][2] == "Личное"

    def test_create_turns_literal_escape_sequences_into_paragraphs(self, osascript, approvals):
        """A double-escaped JSON body holds '\\n' as two chars; Notes showed them literally."""
        osascript.stdout = record("OK", "id-8", "Строки", "2026-11-14T12:00:00", "Заметки")

        result = payload(
            pim.notes_tool("create", title="Строки", body="Первая строка\\nВторая строка\\r\\nТретья")
        )

        assert result["ok"] is True
        html = osascript.calls[0]["arguments"][1]
        assert html == "<div>Первая строка<br>Вторая строка<br>Третья</div>"
        assert "\\n" not in html

    def test_create_keeps_literal_backslash_n_inside_multiline_code(self, osascript, approvals):
        osascript.stdout = record("OK", "id-9", "Код", "2026-11-14T12:00:00", "Заметки")

        payload(
            pim.notes_tool("create", title="Код", body="print(1)\nprint('a\\nb')")
        )

        html = osascript.calls[0]["arguments"][1]
        assert html == "<div>print(1)<br>print('a\\nb')</div>"

    def test_create_does_not_treat_a_windows_path_as_escapes(self, osascript, approvals):
        osascript.stdout = record("OK", "id-10", "Путь", "2026-11-14T12:00:00", "Заметки")

        payload(pim.notes_tool("create", title="Путь", body=r"C:\new folder\note.txt"))

        assert osascript.calls[0]["arguments"][1] == r"<div>C:\new folder\note.txt</div>"

    def test_create_requires_title(self, osascript, approvals):
        result = payload(pim.notes_tool("create", title="  ", body="x"))
        assert result["code"] == "title_required"
        assert osascript.calls == []
        assert approvals == []

    def test_create_is_blocked_before_osascript_when_denied(self, osascript, denied):
        result = payload(pim.notes_tool("create", title="Секрет", body="x"))
        assert result["code"] == "approval_denied"
        assert osascript.calls == []

    def test_unknown_folder_lists_available_folders(self, osascript, approvals):
        osascript.stdout = record("ERR", "folder_not_found", "Работа", "Личное")
        result = payload(pim.notes_tool("create", title="x", body="y", folder="Нет такой"))
        assert result["code"] == "folder_not_found"
        assert result["available_folders"] == ["Работа", "Личное"]
        # The message must quote the folder the caller asked for, not Notes' own
        # name for a folder ("Заметки" is reported by Notes as "Notes").
        assert "Нет такой" in result["error"]
        assert result["requested_folder"] == "Нет такой"

    def test_empty_folder_omits_folder_argument(self, osascript, approvals):
        osascript.stdout = record("OK", "id-1", "x", "2026-11-14T12:00:00", "Заметки")
        payload(pim.notes_tool("create", title="x", body="y"))
        assert osascript.calls[0]["arguments"][2] == ""

    def test_too_long_body_is_rejected(self, osascript, approvals):
        result = payload(pim.notes_tool("create", title="x", body="y" * (pim._NOTES_BODY_LIMIT + 1)))
        assert result["code"] == "body_too_long"
        assert osascript.calls == []


class TestNotesAppend:
    def test_append_by_id(self, osascript, approvals):
        osascript.stdout = record("OK", "id-1", "План", "2026-11-14T13:00:00", "Работа")

        result = payload(pim.notes_tool("append", note_id="id-1", text="Новый пункт"))

        assert result["ok"] is True
        assert result["appended_chars"] == len("Новый пункт")
        assert approvals[0]["arguments"]["action"] == "append"
        assert osascript.calls[0]["arguments"] == ["id-1", "<div>Новый пункт</div>"]

    def test_append_keeps_line_breaks(self, osascript, approvals):
        osascript.stdout = record("OK", "id-1", "План", "2026-11-14T13:00:00", "Работа")

        payload(pim.notes_tool("append", note_id="id-1", text="Пункт 1\\nПункт 2"))

        assert osascript.calls[0]["arguments"] == [
            "id-1", "<div>Пункт 1<br>Пункт 2</div>",
        ]

    def test_append_by_name_resolves_then_appends(self, osascript, approvals):
        osascript.responses = [
            ("id-42\n", 0, ""),
            (record("OK", "id-42", "План", "2026-11-14T13:00:00", "Работа"), 0, ""),
        ]

        result = payload(pim.notes_tool("append", name="План", text="Ещё"))

        assert result["ok"] is True
        assert len(osascript.calls) == 2
        assert osascript.calls[0]["arguments"] == ["План"]
        assert osascript.calls[1]["arguments"][0] == "id-42"

    def test_append_unknown_name_is_typed(self, osascript, approvals):
        osascript.stdout = "ERR\n"
        result = payload(pim.notes_tool("append", name="Нет", text="x"))
        assert result["code"] == "note_not_found"
        assert len(osascript.calls) == 1

    def test_append_requires_text(self, osascript, approvals):
        result = payload(pim.notes_tool("append", note_id="id-1", text="   "))
        assert result["code"] == "text_required"
        assert osascript.calls == []

    def test_append_requires_target(self, osascript, approvals):
        result = payload(pim.notes_tool("append", text="x"))
        assert result["code"] == "note_target_required"
        assert osascript.calls == []

    def test_append_is_blocked_before_osascript_when_denied(self, osascript, denied):
        result = payload(pim.notes_tool("append", note_id="id-1", text="x"))
        assert result["code"] == "approval_denied"
        assert osascript.calls == []


class TestNotesDelete:
    def test_delete_by_id_confirms_and_verifies_absence(self, osascript, approvals):
        osascript.responses = [
            (record("OK", "id-1", "План", "2026-11-14T13:00:00", "Работа"), 0, ""),
            (record("ERR", "note_not_found"), 0, ""),
        ]

        result = payload(pim.notes_tool("delete", note_id="id-1"))

        assert result == {
            "ok": True,
            "action": "delete",
            "deleted": True,
            "verified": True,
            "verified_by": "id",
            "verification": "absent",
            "note": {
                "id": "id-1",
                "name": "План",
                "modified": "2026-11-14T13:00:00",
                "folder": "Работа",
                "folder_id": None,
            },
        }
        assert osascript.calls[0]["script"] == pim._NOTES_DELETE_SCRIPT
        assert osascript.calls[0]["arguments"] == ["id-1"]
        # The result is not trusted until the note has been re-read.
        assert osascript.calls[1]["script"] == pim._NOTES_LOOKUP_SCRIPT
        assert osascript.calls[1]["arguments"] == ["id-1"]
        assert approvals[0]["tool"] == "notes"
        assert approvals[0]["arguments"] == {"action": "delete", "id": "id-1", "name": ""}
        assert "Недавно удалённые" in approvals[0]["description"]

    def test_delete_reports_the_move_to_recently_deleted(self, osascript, approvals):
        osascript.responses = [
            (record("OK", "id-1", "План", "2026-11-14T13:00:00", "Работа"), 0, ""),
            (record("OK", "id-1", "План", "2026-11-14T13:00:01", "Recently Deleted"), 0, ""),
        ]

        result = payload(pim.notes_tool("delete", note_id="id-1"))

        assert result["ok"] is True
        assert result["deleted"] is True
        assert result["verified"] is True
        assert result["verification"] == "moved_to_recently_deleted"
        assert result["note"]["folder"] == "Recently Deleted"

    def test_delete_detects_the_move_without_an_english_trash_name(self, osascript, approvals):
        # The trash folder name is localized; a folder change after delete is
        # enough to prove the note left its original folder.
        osascript.responses = [
            (record("OK", "id-1", "План", "2026-11-14T13:00:00", "Работа"), 0, ""),
            (record("OK", "id-1", "План", "2026-11-14T13:00:01", "Gelöscht"), 0, ""),
        ]

        result = payload(pim.notes_tool("delete", note_id="id-1"))

        assert result["ok"] is True
        assert result["deleted"] is True
        assert result["verification"] == "moved_to_recently_deleted"
        assert result["note"]["folder"] == "Gelöscht"

    def test_delete_that_leaves_the_note_is_not_reported_as_success(self, osascript, approvals):
        osascript.responses = [
            (record("OK", "id-1", "План", "2026-11-14T13:00:00", "Работа"), 0, ""),
            (record("OK", "id-1", "План", "2026-11-14T13:00:00", "Работа"), 0, ""),
        ]

        result = payload(pim.notes_tool("delete", note_id="id-1"))

        assert result["ok"] is False
        assert result["action"] == "delete"
        assert result["deleted"] is False
        assert result["verified"] is False
        assert result["verified_by"] == "id"
        assert result["code"] == "delete_not_confirmed"
        assert result["still_present"] is True
        assert "по-прежнему" in result["error"]
        assert "Работа" in result["error"]
        assert result["note"]["folder"] == "Работа"

    def test_delete_verification_timeout_is_reported_as_unverified(self, osascript, approvals):
        osascript.responses = [
            (record("OK", "id-1", "План", "2026-11-14T13:00:00", "Работа"), 0, ""),
            subprocess.TimeoutExpired(["osascript"], 45.0),
            subprocess.TimeoutExpired(["osascript"], 10.0),
        ]

        result = payload(pim.notes_tool("delete", note_id="id-1"))

        assert result["ok"] is False
        assert result["deleted"] is None, "an unchecked delete must not claim success"
        assert result["verified"] is False
        assert result["code"] == "delete_unverified"
        assert result["verification_error"]["code"] == "permission_pending"

    def test_delete_by_name_resolves_then_deletes_and_verifies(self, osascript, approvals):
        osascript.responses = [
            ("id-42\n", 0, ""),
            (record("OK", "id-42", "План", "2026-11-14T13:00:00", "Работа"), 0, ""),
            (record("ERR", "note_not_found"), 0, ""),
        ]

        result = payload(pim.notes_tool("delete", name="План"))

        assert result["deleted"] is True
        assert result["note"]["id"] == "id-42"
        assert len(osascript.calls) == 3
        assert osascript.calls[0]["script"] == pim._NOTES_RESOLVE_SCRIPT
        assert osascript.calls[0]["arguments"] == ["План"]
        assert osascript.calls[1]["script"] == pim._NOTES_DELETE_SCRIPT
        assert osascript.calls[1]["arguments"] == ["id-42"]
        assert osascript.calls[2]["script"] == pim._NOTES_LOOKUP_SCRIPT
        assert approvals[0]["arguments"]["id"] == "id-42"
        assert approvals[0]["arguments"]["name"] == "План"

    def test_delete_unknown_name_is_typed_before_confirmation(self, osascript, approvals):
        osascript.stdout = "ERR\n"

        result = payload(pim.notes_tool("delete", name="Нет такой"))

        assert result["code"] == "note_not_found"
        assert len(osascript.calls) == 1
        assert approvals == []

    def test_delete_missing_id_is_typed(self, osascript, approvals):
        osascript.stdout = record("ERR", "note_not_found")

        result = payload(pim.notes_tool("delete", note_id="gone"))

        assert result["code"] == "note_not_found"
        assert osascript.calls[0]["script"] == pim._NOTES_DELETE_SCRIPT

    def test_delete_requires_target(self, osascript, approvals):
        result = payload(pim.notes_tool("delete"))

        assert result["code"] == "note_target_required"
        assert osascript.calls == []
        assert approvals == []

    def test_delete_is_blocked_before_osascript_when_denied(self, osascript, denied):
        result = payload(pim.notes_tool("delete", note_id="id-1"))

        assert result["code"] == "approval_denied"
        assert osascript.calls == []


# ── Notes: purge (permanent delete from «Недавно удалённые») ──────────────────


class TestNotesPurge:
    def test_purge_without_confirm_is_refused_before_osascript(self, osascript, approvals):
        result = payload(pim.notes_tool("purge", note_id="id-1"))

        assert result["ok"] is False
        assert result["action"] == "purge"
        assert result["code"] == "confirmation_required"
        assert result["confirm"] is False
        assert "навсегда" in result["error"]
        assert result["warning"] == pim._NOTES_PURGE_WARNING
        assert osascript.calls == []
        assert approvals == []

    def test_purge_refuses_a_live_note_without_asking_for_approval(self, osascript, approvals):
        osascript.responses = [
            (record("OK", "id-1", "План", "2026-11-14T13:00:00", "Работа"), 0, ""),
        ]

        result = payload(pim.notes_tool("purge", note_id="id-1", confirm=True))

        assert result["ok"] is False
        assert result["code"] == "purge_not_in_trash"
        assert result["purged"] is False
        assert result["note"]["folder"] == "Работа"
        assert "Работа" in result["error"]
        assert len(osascript.calls) == 1
        assert osascript.calls[0]["script"] == pim._NOTES_LOOKUP_SCRIPT
        assert approvals == [], "a live note must be refused before the irreversible card"

    def test_purge_by_id_deletes_from_trash_and_verifies_absence(self, osascript, approvals):
        osascript.responses = [
            (record("OK", "id-1", "План", "2026-11-14T13:00:00", "Недавно удалённые"), 0, ""),
            (record("OK", "id-1", "План", "2026-11-14T13:00:00", "Недавно удалённые"), 0, ""),
            (record("ERR", "note_not_found"), 0, ""),
        ]

        result = payload(pim.notes_tool("purge", note_id="id-1", confirm=True))

        assert result == {
            "ok": True,
            "action": "purge",
            "purged": True,
            "verified": True,
            "verified_by": "id",
            "verification": "absent",
            "warning": pim._NOTES_PURGE_WARNING,
            "note": {
                "id": "id-1",
                "name": "План",
                "modified": "2026-11-14T13:00:00",
                "folder": "Recently Deleted",
                "folder_id": "RecentlyDeleted",
            },
        }
        assert osascript.calls[0]["script"] == pim._NOTES_LOOKUP_SCRIPT
        assert osascript.calls[1]["script"] == pim._NOTES_PURGE_SCRIPT
        assert osascript.calls[1]["arguments"] == ["id-1", *sorted(pim._TRASH_FOLDER_NAMES)]
        # The purge answer is not trusted until the id stops resolving.
        assert osascript.calls[2]["script"] == pim._NOTES_LOOKUP_SCRIPT
        assert osascript.calls[2]["arguments"] == ["id-1"]
        assert approvals[0]["tool"] == "notes"
        assert approvals[0]["arguments"] == {"action": "purge", "id": "id-1", "name": "План"}
        assert "навсегда" in approvals[0]["description"]
        assert "невозможно" in approvals[0]["description"]

    def test_purge_by_name_resolves_then_purges(self, osascript, approvals):
        osascript.responses = [
            ("id-42\n", 0, ""),
            (record("OK", "id-42", "Старая", "2026-11-01T09:00:00", "Недавно удалённые"), 0, ""),
            (record("OK", "id-42", "Старая", "2026-11-01T09:00:00", "Недавно удалённые"), 0, ""),
            (record("ERR", "note_not_found"), 0, ""),
        ]

        result = payload(pim.notes_tool("purge", name="Старая", confirm=True))

        assert result["purged"] is True
        assert result["note"]["id"] == "id-42"
        assert len(osascript.calls) == 4
        assert osascript.calls[0]["script"] == pim._NOTES_RESOLVE_SCRIPT
        assert osascript.calls[0]["arguments"] == ["Старая"]
        assert osascript.calls[2]["script"] == pim._NOTES_PURGE_SCRIPT
        assert osascript.calls[2]["arguments"][0] == "id-42"
        assert approvals[0]["arguments"] == {"action": "purge", "id": "id-42", "name": "Старая"}

    def test_purge_of_a_surviving_note_is_not_reported_as_success(self, osascript, approvals):
        osascript.responses = [
            (record("OK", "id-1", "План", "2026-11-14T13:00:00", "Недавно удалённые"), 0, ""),
            (record("OK", "id-1", "План", "2026-11-14T13:00:00", "Недавно удалённые"), 0, ""),
            (record("OK", "id-1", "План", "2026-11-14T13:00:00", "Недавно удалённые"), 0, ""),
        ]

        result = payload(pim.notes_tool("purge", note_id="id-1", confirm=True))

        assert result["ok"] is False
        assert result["purged"] is False
        assert result["verified"] is False
        assert result["code"] == "purge_not_confirmed"
        assert result["still_present"] is True
        assert "всё ещё существует" in result["error"]

    def test_purge_verification_timeout_is_unverified(self, osascript, approvals):
        osascript.responses = [
            (record("OK", "id-1", "План", "2026-11-14T13:00:00", "Недавно удалённые"), 0, ""),
            (record("OK", "id-1", "План", "2026-11-14T13:00:00", "Недавно удалённые"), 0, ""),
            subprocess.TimeoutExpired(["osascript"], 45.0),
            subprocess.TimeoutExpired(["osascript"], 10.0),
        ]

        result = payload(pim.notes_tool("purge", note_id="id-1", confirm=True))

        assert result["ok"] is False
        assert result["purged"] is None, "an unchecked purge must not claim success"
        assert result["verified"] is False
        assert result["code"] == "purge_unverified"
        assert result["verification_error"]["code"] == "permission_pending"

    def test_purge_script_refuses_a_note_restored_after_the_precheck(self, osascript, approvals):
        osascript.responses = [
            (record("OK", "id-1", "План", "2026-11-14T13:00:00", "Недавно удалённые"), 0, ""),
            (record("ERR", "note_not_in_trash", "Работа"), 0, ""),
        ]

        result = payload(pim.notes_tool("purge", note_id="id-1", confirm=True))

        assert result["ok"] is False
        assert result["purged"] is False
        assert result["code"] == "purge_not_in_trash"
        assert result["folder"] == "Работа"
        assert len(osascript.calls) == 2, "the script refused before deleting"
        assert osascript.calls[1]["script"] == pim._NOTES_PURGE_SCRIPT

    def test_purge_is_blocked_before_the_delete_when_denied(self, osascript, denied):
        osascript.responses = [
            (record("OK", "id-1", "План", "2026-11-14T13:00:00", "Недавно удалённые"), 0, ""),
        ]

        result = payload(pim.notes_tool("purge", note_id="id-1", confirm=True))

        assert result["code"] == "approval_denied"
        assert len(osascript.calls) == 1, "only the read-only pre-check may run"
        assert osascript.calls[0]["script"] == pim._NOTES_LOOKUP_SCRIPT

    def test_purge_requires_a_target(self, osascript, approvals):
        result = payload(pim.notes_tool("purge", confirm=True))

        assert result["code"] == "note_target_required"
        assert osascript.calls == []
        assert approvals == []

    def test_purge_script_rechecks_trash_and_binds_the_container(self):
        body = "\n".join(pim._NOTES_PURGE_SCRIPT)

        assert "set theContainer to container of" in body
        assert "name of container of" not in body
        assert "note_not_in_trash" in body
        assert "my isTrashFolder(folderName, trashNames)" in body
        assert body.index("isTrashFolder(folderName, trashNames)") < body.index("delete n")

    def test_handler_passes_confirm_to_purge(self, osascript, approvals):
        osascript.responses = [
            (record("OK", "id-1", "План", "2026-11-14T13:00:00", "Недавно удалённые"), 0, ""),
            (record("OK", "id-1", "План", "2026-11-14T13:00:00", "Недавно удалённые"), 0, ""),
            (record("ERR", "note_not_found"), 0, ""),
        ]

        payload(pim._handle_notes({"action": "purge", "id": "id-1", "confirm": True}))

        assert osascript.calls[1]["script"] == pim._NOTES_PURGE_SCRIPT
        assert approvals[0]["arguments"]["action"] == "purge"


# ── Notes: folder reporting ──────────────────────────────────────────────────


class TestNotesFolder:
    """`folder` is the real container name; unknown is null, never ""."""

    def test_list_reports_the_container_name(self, osascript):
        osascript.stdout = record("id-1", "План", "2026-11-14T10:00:00", "Работа") + "\n"

        note = payload(pim.notes_tool("list"))["notes"][0]

        assert note["folder"] == "Работа"
        assert "folder_error" not in note

    def test_unknown_folder_is_null_with_an_explanation(self, osascript):
        osascript.stdout = record("id-1", "Без папки", "2026-11-14T10:00:00", "") + "\n"

        note = payload(pim.notes_tool("list"))["notes"][0]

        assert note["folder"] is None
        assert note["folder"] != ""
        assert "container" in note["folder_error"]

    def test_read_reports_null_folder_with_an_explanation(self, osascript):
        osascript.stdout = record(
            "OK", "id-1", "План", "2026-11-14T10:00:00", "", "exact", "1", "x", "<div>x</div>"
        )

        note = payload(pim.notes_tool("read", note_id="id-1"))["note"]

        assert note["folder"] is None
        assert note["folder_error"]

    def test_create_reports_the_folder_it_wrote_to(self, osascript, approvals):
        osascript.stdout = record("OK", "id-7", "Покупки", "2026-11-14T12:00:00", "Личное")

        result = payload(pim.notes_tool("create", title="Покупки", body="x", folder="Личное"))

        assert result["note"]["folder"] == "Личное"

    def test_list_hides_notes_from_recently_deleted(self, osascript):
        osascript.stdout = "\n".join([
            record("id-1", "Живая", "2026-11-14T10:00:00", "Notes"),
            record("id-2", "Удалённая", "2026-11-14T11:00:00", "Recently Deleted"),
            record("id-3", "Удалённая по-русски", "2026-11-14T12:00:00", "Недавно удалённые"),
        ]) + "\n"

        result = payload(pim.notes_tool("list"))

        assert result["count"] == 1
        assert [note["id"] for note in result["notes"]] == ["id-1"]

    def test_search_hides_notes_from_recently_deleted(self, osascript):
        osascript.stdout = "\n".join([
            record("id-1", "Удалённая", "2026-11-14T11:00:00", "Recently Deleted", "текст"),
        ]) + "\n"

        result = payload(pim.notes_tool("search", query="текст"))

        assert result["count"] == 0

    def test_scripts_bind_the_container_before_reading_its_name(self):
        # `name of container of n` inline fails with -1700 (a chained specifier
        # Notes cannot coerce); binding the container to a variable works.
        for script in (
            pim._NOTES_LIST_SCRIPT,
            pim._NOTES_SEARCH_SCRIPT,
            pim._NOTES_READ_BY_ID_SCRIPT,
            pim._NOTES_READ_BY_NAME_SCRIPT,
            pim._NOTES_CREATE_SCRIPT,
            pim._NOTES_APPEND_SCRIPT,
            pim._NOTES_DELETE_SCRIPT,
            pim._NOTES_LOOKUP_SCRIPT,
            pim._NOTES_PURGE_SCRIPT,
        ):
            body = "\n".join(script)
            assert "name of container of" not in body
            assert "set theContainer to container of" in body

    @pytest.mark.macos_only
    def test_folder_scripts_compile(self, tmp_path):
        for index, script in enumerate(
            (pim._NOTES_LIST_SCRIPT, pim._NOTES_LOOKUP_SCRIPT, pim._NOTES_PURGE_SCRIPT)
        ):
            source = tmp_path / f"notes-folder-{index}.applescript"
            compiled = tmp_path / f"notes-folder-{index}.scpt"
            source.write_text("\n".join(script) + "\n", encoding="utf-8")
            built = subprocess.run(
                ["osacompile", "-o", str(compiled), str(source)],
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
            assert built.returncode == 0, built.stderr


class TestNotesFolderLocalization:
    """Built-in folder labels follow the system locale; folder_id stays machine-stable."""

    @staticmethod
    def _russian(monkeypatch):
        monkeypatch.setattr(pim, "_notes_display_language", lambda: "ru")

    def test_russian_system_localizes_notes_folder(self, osascript, monkeypatch):
        self._russian(monkeypatch)
        osascript.stdout = record("id-1", "План", "2026-11-14T10:00:00", "Notes") + "\n"

        note = payload(pim.notes_tool("list"))["notes"][0]

        assert note["folder"] == "Заметки"
        assert note["folder_id"] == "Notes"

    def test_russian_system_localizes_recently_deleted(self, osascript, monkeypatch):
        self._russian(monkeypatch)
        osascript.stdout = record(
            "OK", "id-1", "План", "2026-11-14T10:00:00", "Recently Deleted",
            "exact", "1", "x", "<div>x</div>",
        )

        note = payload(pim.notes_tool("read", note_id="id-1"))["note"]

        assert note["folder"] == "Недавно удалённые"
        assert note["folder_id"] == "RecentlyDeleted"

    def test_english_system_keeps_machine_names(self, osascript, monkeypatch):
        monkeypatch.setattr(pim, "_notes_display_language", lambda: "en")
        osascript.stdout = record("id-1", "План", "2026-11-14T10:00:00", "Notes") + "\n"

        note = payload(pim.notes_tool("list"))["notes"][0]

        assert note["folder"] == "Notes"
        assert note["folder_id"] == "Notes"

    def test_custom_folder_keeps_its_name_and_has_no_system_id(self, osascript, monkeypatch):
        self._russian(monkeypatch)
        osascript.stdout = record("id-1", "План", "2026-11-14T10:00:00", "Работа") + "\n"

        note = payload(pim.notes_tool("list"))["notes"][0]

        assert note["folder"] == "Работа"
        assert note["folder_id"] is None

    def test_trash_is_filtered_by_folder_id_not_by_display_label(self, osascript, monkeypatch):
        """A Russian label must not hide a live note, and a raw English trash name must be hidden."""
        self._russian(monkeypatch)
        osascript.stdout = "\n".join([
            record("id-1", "Живая", "2026-11-14T10:00:00", "Notes"),
            record("id-2", "Удалённая", "2026-11-14T11:00:00", "Recently Deleted"),
        ]) + "\n"

        result = payload(pim.notes_tool("list"))

        assert result["count"] == 1
        assert result["notes"][0]["id"] == "id-1"
        assert result["notes"][0]["folder"] == "Заметки"

    def test_delete_reports_localized_folder_and_machine_id(self, osascript, approvals, monkeypatch):
        self._russian(monkeypatch)
        osascript.responses = [
            (record("OK", "id-1", "План", "2026-11-14T13:00:00", "Работа"), 0, ""),
            (record("OK", "id-1", "План", "2026-11-14T13:00:01", "Recently Deleted"), 0, ""),
        ]

        result = payload(pim.notes_tool("delete", note_id="id-1"))

        assert result["ok"] is True
        assert result["verification"] == "moved_to_recently_deleted"
        assert result["note"]["folder"] == "Недавно удалённые"
        assert result["note"]["folder_id"] == "RecentlyDeleted"

    def test_probe_reads_macos_apple_locale(self, monkeypatch):
        """A Finder-launched Prism has no LANG; the macOS preference must be used."""
        monkeypatch.setattr(pim, "_NOTES_DISPLAY_LANGUAGE", None)
        calls = []

        def fake_run(args, **kwargs):
            calls.append(list(args))
            return subprocess.CompletedProcess(args, 0, "ru_RU\n", "")

        monkeypatch.setattr(pim.subprocess, "run", fake_run)

        assert _REAL_NOTES_DISPLAY_LANGUAGE() == "ru"
        assert calls[0][-1] == "AppleLocale"


# ── unified envelope ─────────────────────────────────────────────────────────


class TestPimEnvelope:
    """Every PIM result carries ``ok`` and ``action``; errors add code/error."""

    @pytest.mark.parametrize(
        "tool,kwargs,action,code",
        [
            ("calendar", {"action": "list", "start": "2026-11-15", "end": "2026-11-14"}, "list", "date_range_invalid"),
            ("calendar", {"action": "create", "title": "x", "start": "2026-11-14T10:00"}, "create", "calendar_required"),
            ("calendar", {"action": "create", "title": " ", "start": "2026-11-14T10:00", "calendar": "Работа"}, "create", "title_required"),
            ("calendar", {"action": "erase"}, "erase", "action_invalid"),
            ("reminders", {"action": "create", "title": "  "}, "create", "title_required"),
            ("reminders", {"action": "create", "title": "x", "priority": 99}, "create", "priority_invalid"),
            ("reminders", {"action": "complete"}, "complete", "reminder_target_required"),
            ("reminders", {"action": "erase"}, "erase", "action_invalid"),
            ("notes", {"action": "read"}, "read", "note_target_required"),
            ("notes", {"action": "purge"}, "purge", "note_target_required"),
            ("notes", {"action": "erase"}, "erase", "action_invalid"),
        ],
    )
    def test_errors_use_ok_false_with_the_requested_action(self, osascript, tool, kwargs, action, code):
        function = {
            "calendar": pim.calendar_tool,
            "reminders": pim.reminders_tool,
            "notes": pim.notes_tool,
        }[tool]

        result = payload(function(**kwargs))

        assert result["ok"] is False
        assert result["action"] == action
        assert result["code"] == code
        assert result["error"]
        assert osascript.calls == []

    @pytest.mark.parametrize("tool,kwargs,action", [
        ("calendar", {"action": "list", "start": "2026-11-14", "end": "2026-11-15"}, "list"),
        ("reminders", {"action": "list"}, "list"),
        ("notes", {"action": "list"}, "list"),
    ])
    def test_success_uses_ok_true_with_the_requested_action(self, osascript, tool, kwargs, action):
        osascript.stdout = ""
        function = {
            "calendar": pim.calendar_tool,
            "reminders": pim.reminders_tool,
            "notes": pim.notes_tool,
        }[tool]

        result = payload(function(**kwargs))

        assert result["ok"] is True
        assert result["action"] == action

    def test_permission_pending_has_the_envelope_too(self, osascript):
        osascript.exc = subprocess.TimeoutExpired(["osascript"], 45.0)
        result = payload(pim.reminders_tool("list"))
        assert result["ok"] is False
        assert result["action"] == "list"
        assert result["code"] == "permission_pending"

    def test_denied_approval_is_wrapped(self, osascript, denied):
        result = payload(
            pim.calendar_tool("create", title="x", start="2026-11-14T10:00", calendar="Работа")
        )
        assert result["ok"] is False
        assert result["action"] == "create"
        assert result["code"] == "approval_denied"
        assert osascript.calls == []


# ── Calendar ─────────────────────────────────────────────────────────────────

class TestCalendarList:
    def test_lists_and_sorts_events(self, osascript):
        osascript.stdout = "\n".join([
            record("Работа", "Поздняя", "2026-11-14T18:00:00", "2026-11-14T19:00:00", "uid-2"),
            record("Личное", "Ранняя", "2026-11-14T09:00:00", "2026-11-14T10:00:00", "uid-1"),
        ]) + "\n"

        result = payload(
            pim.calendar_tool("list", start="2026-11-14T00:00", end="2026-11-15T00:00", limit=10)
        )

        assert result["ok"] is True
        assert result["count"] == 2
        assert [event["summary"] for event in result["events"]] == ["Ранняя", "Поздняя"]
        assert result["events"][0]["calendar"] == "Личное"
        assert osascript.calls[0]["arguments"] == [
            "2026-11-14T00:00", "2026-11-15T00:00", "", "10",
        ]

    def test_default_range_is_today_plus_seven_days(self, osascript):
        osascript.stdout = ""
        before = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
        result = payload(pim.calendar_tool("list"))
        arguments = osascript.calls[0]["arguments"]
        assert arguments[0] == before.strftime("%Y-%m-%dT%H:%M")
        assert arguments[1] == (before + timedelta(days=7)).strftime("%Y-%m-%dT%H:%M")
        assert result["start"] == arguments[0]

    def test_explicit_calendar_filter_is_passed(self, osascript):
        osascript.stdout = ""
        payload(pim.calendar_tool("list", start="2026-11-14", end="2026-11-15", calendar="Работа"))
        assert osascript.calls[0]["arguments"][2] == "Работа"

    def test_list_does_not_request_approval(self, osascript, approvals):
        osascript.stdout = ""
        payload(pim.calendar_tool("list", start="2026-11-14", end="2026-11-15"))
        assert approvals == []

    def test_reversed_range_is_rejected(self, osascript):
        result = payload(pim.calendar_tool("list", start="2026-11-15", end="2026-11-14"))
        assert result["code"] == "date_range_invalid"
        assert osascript.calls == []

    def test_too_long_range_is_rejected(self, osascript):
        result = payload(pim.calendar_tool("list", start="2026-01-01", end="2027-06-01"))
        assert result["code"] == "date_range_too_long"
        assert osascript.calls == []

    def test_invalid_date_has_actionable_message(self, osascript):
        result = payload(pim.calendar_tool("list", start="завтра"))
        assert result["code"] == "datetime_invalid"
        assert "2026-11-14T10:00" in result["error"]

    def test_unknown_calendar_lists_available_calendars(self, osascript):
        osascript.stdout = record("ERR", "calendar_not_found", "Работа", "Личное")
        result = payload(pim.calendar_tool("list", calendar="Нет", start="2026-11-14", end="2026-11-15"))
        assert result["code"] == "calendar_not_found"
        assert result["available_calendars"] == ["Работа", "Личное"]


class TestCalendarCreate:
    def test_create_event_with_all_fields(self, osascript, approvals):
        osascript.stdout = record(
            "OK", "uid-new", "Созвон", "2026-11-14T10:00:00", "2026-11-14T11:00:00"
        )

        result = payload(
            pim.calendar_tool(
                "create",
                title="Созвон",
                start="2026-11-14T10:00",
                end="2026-11-14T11:00",
                calendar="Работа",
                notes="Обсудить релиз",
                location="Zoom",
            )
        )

        assert result["ok"] is True
        assert result["created"] is True
        assert result["event"]["uid"] == "uid-new"
        assert result["event"]["calendar"] == "Работа"
        assert approvals[0]["tool"] == "calendar"
        assert osascript.calls[0]["arguments"] == [
            "Работа", "Созвон", "2026-11-14T10:00", "2026-11-14T11:00",
            "Обсудить релиз", "Zoom", "0",
        ]

    def test_end_defaults_to_one_hour(self, osascript, approvals):
        osascript.stdout = record("OK", "uid", "x", "2026-11-14T10:00:00", "2026-11-14T11:00:00")
        payload(pim.calendar_tool("create", title="x", start="2026-11-14T10:00", calendar="Работа"))
        assert osascript.calls[0]["arguments"][3] == "2026-11-14T11:00"

    def test_all_day_flag_is_passed(self, osascript, approvals):
        osascript.stdout = record("OK", "uid", "x", "2026-11-14T00:00:00", "2026-11-15T00:00:00")
        payload(
            pim.calendar_tool(
                "create", title="x", start="2026-11-14", end="2026-11-15",
                calendar="Работа", all_day=True,
            )
        )
        assert osascript.calls[0]["arguments"][6] == "1"

    def test_all_day_without_end_spans_one_day(self, osascript, approvals):
        osascript.stdout = record("OK", "uid", "x", "2026-11-14T00:00:00", "2026-11-15T00:00:00")
        payload(pim.calendar_tool("create", title="x", start="2026-11-14", calendar="Работа", all_day=True))
        assert osascript.calls[0]["arguments"][3] == "2026-11-15T00:00"

    def test_calendar_is_required(self, osascript, approvals):
        result = payload(pim.calendar_tool("create", title="x", start="2026-11-14T10:00"))
        assert result["code"] == "calendar_required"
        assert osascript.calls == []
        assert approvals == []

    def test_title_is_required(self, osascript, approvals):
        result = payload(pim.calendar_tool("create", title=" ", start="2026-11-14T10:00", calendar="Работа"))
        assert result["code"] == "title_required"
        assert osascript.calls == []

    def test_reversed_times_are_rejected(self, osascript, approvals):
        result = payload(
            pim.calendar_tool(
                "create", title="x", start="2026-11-14T11:00", end="2026-11-14T10:00", calendar="Работа",
            )
        )
        assert result["code"] == "date_range_invalid"
        assert osascript.calls == []

    def test_denied_does_not_touch_calendar(self, osascript, denied):
        result = payload(
            pim.calendar_tool(
                "create", title="x", start="2026-11-14T10:00", calendar="Работа",
            )
        )
        assert result["code"] == "approval_denied"
        assert osascript.calls == []

    def test_read_only_calendar_is_typed(self, osascript, approvals):
        osascript.stdout = record("ERR", "calendar_read_only", "Праздники")
        result = payload(
            pim.calendar_tool(
                "create", title="x", start="2026-11-14T10:00", calendar="Праздники",
            )
        )
        assert result["code"] == "calendar_read_only"
        assert "Праздники" in result["error"]

    def test_unknown_calendar_lists_names(self, osascript, approvals):
        osascript.stdout = record("ERR", "calendar_not_found", "Работа")
        result = payload(
            pim.calendar_tool("create", title="x", start="2026-11-14T10:00", calendar="Нет")
        )
        assert result["code"] == "calendar_not_found"
        assert result["available_calendars"] == ["Работа"]


class TestCalendarCreateCannotHost:
    """A calendar that cannot store an event gets a typed, actionable answer.

    «Запланированные напоминания» reports ``writable: true`` (so the old
    pre-check passed) and then fails on ``make new event`` with -1700
    («Не удается превратить id of wrev/wres в Unicode text»).
    """

    @pytest.fixture
    def launchable_calendar(self, tmp_path, monkeypatch):
        bundle = tmp_path / "Calendar.app"
        executable = bundle / "Contents" / "MacOS" / "Calendar"
        executable.parent.mkdir(parents=True)
        executable.write_text("#!/bin/sh\n", encoding="utf-8")
        executable.chmod(0o755)
        monkeypatch.setitem(pim._APP_BUNDLES, "Calendar", (str(bundle),))
        return bundle

    @pytest.mark.parametrize(
        ("stderr", "number", "raw_marker"),
        [
            (
                "execution error: Не удается превратить id of «class wrev» id "
                "\"13EA1141\" of «class wres» id \"DB0843D8\" of application "
                "\"Calendar\" в тип Unicode text. (-1700)",
                "-1700",
                "wrev",
            ),
            (
                "execution error: Calendar got an error: AppleEvent handler failed. (-10006)",
                "-10006",
                "-10006",
            ),
            ("execution error: Программа не работает. (-600)", "-600", "-600"),
        ],
    )
    def test_event_creation_refusal_is_typed_with_a_calendar_hint(
        self, osascript, approvals, launchable_calendar, stderr, number, raw_marker
    ):
        osascript.returncode = 1
        osascript.stderr = stderr
        if number == "-600":
            # -600 now first goes through the launch recovery: let the app
            # answer the readiness probe, then let the retried create fail with
            # the same refusal this test is about.
            osascript.responses = [
                ("", 1, stderr),
                ("", 0, ""),
                ("", 1, stderr),
            ]
            osascript.open_responses = [(0, "")]

        result = payload(
            pim.calendar_tool(
                "create",
                title="Созвон",
                start="2026-11-20T10:00",
                calendar="Запланированные напоминания",
            )
        )

        assert result["ok"] is False
        assert result["action"] == "create"
        assert result["code"] == "calendar_cannot_host_events"
        assert result["calendar"] == "Запланированные напоминания"
        assert result["reason"] == "unsupported"
        assert number in result["error"]
        assert "не может хранить события" in result["error"]
        assert "другой календарь" in result["hint"]
        # The raw AppleScript text is kept as detail, not shown as the error.
        assert "wrev" not in result["error"]
        assert raw_marker in result["detail"]
        assert approvals, "the confirmation happened before the failed write"

    def test_cannot_host_error_offers_only_selectable_calendars(self, osascript, approvals):
        inventory = "\n".join(
            [
                record("Домашний", "true"),
                record("Рабочий", "true"),
                record("Запланированные напоминания", "true"),
                record("Дни рождения", "false"),
                record("Праздники России", "false"),
            ]
        )
        osascript.responses = [
            ("", 1, "execution error: Не удается превратить id of «class wrev» в тип text. (-1700)"),
            (inventory + "\n", 0, ""),
        ]

        result = payload(
            pim.calendar_tool(
                "create",
                title="x",
                start="2026-11-20T10:00",
                calendar="Запланированные напоминания",
            )
        )

        assert result["code"] == "calendar_cannot_host_events"
        assert result["calendar_inventory_checked"] is True
        assert result["available_calendars"] == ["Домашний", "Рабочий"]
        blocked = {item["name"]: item for item in result["blocked_calendars"]}
        assert blocked["Запланированные напоминания"] == {
            "name": "Запланированные напоминания",
            "reason": "unsupported",
            "writable": True,
        }
        assert blocked["Дни рождения"]["reason"] == "read_only"
        assert blocked["Праздники России"]["reason"] == "read_only"
        assert osascript.calls[1]["script"] == pim._CALENDAR_INVENTORY_SCRIPT
        assert osascript.calls[1]["arguments"] == []

    def test_unknown_calendar_builds_a_filtered_choice_list(self, osascript, approvals):
        inventory = "\n".join(
            [
                record("Домашний", "true"),
                record("Запланированные напоминания", "true"),
                record("Дни рождения", "false"),
            ]
        )
        osascript.responses = [
            (
                record(
                    "ERR",
                    "calendar_not_found",
                    "Домашний",
                    "Запланированные напоминания",
                    "Дни рождения",
                )
                + "\n",
                0,
                "",
            ),
            (inventory + "\n", 0, ""),
        ]

        result = payload(
            pim.calendar_tool("create", title="x", start="2026-11-20T10:00", calendar="Нет")
        )

        assert result["code"] == "calendar_not_found"
        assert "«Нет» не найден" in result["error"]
        assert result["calendar_inventory_checked"] is True
        assert result["available_calendars"] == ["Домашний"]
        assert {item["name"]: item["reason"] for item in result["blocked_calendars"]} == {
            "Запланированные напоминания": "unsupported",
            "Дни рождения": "read_only",
        }

    def test_unknown_calendar_falls_back_when_inventory_is_unreadable(self, osascript, approvals):
        names = record("ERR", "calendar_not_found", "Домашний", "Рабочий") + "\n"
        osascript.responses = [(names, 0, ""), (names, 0, "")]

        result = payload(
            pim.calendar_tool("create", title="x", start="2026-11-20T10:00", calendar="Нет")
        )

        assert result["code"] == "calendar_not_found"
        assert result["calendar_inventory_checked"] is False
        assert result["available_calendars"] == ["Домашний", "Рабочий"]
        assert result["blocked_calendars"] == []

    def test_an_unrelated_osascript_error_is_not_mislabeled(self, osascript, approvals):
        osascript.returncode = 1
        osascript.stderr = "execution error: Calendar got an error: boom (-2700)"

        result = payload(
            pim.calendar_tool(
                "create", title="x", start="2026-11-20T10:00", calendar="Работа"
            )
        )

        assert result["code"] == "osascript_failed"
        assert "boom" in result["error"]

    def test_inventory_script_is_read_only(self):
        script = "\n".join(pim._CALENDAR_INVENTORY_SCRIPT)
        assert "writable of c" in script
        assert "make new" not in script
        assert "delete" not in script
        assert "set d to character id 31" in script

    @pytest.mark.parametrize(
        ("name", "writable", "reason"),
        [
            ("Домашний", True, ""),
            ("Запланированные напоминания", True, "unsupported"),
            ("  запланированные   напоминания ", True, "unsupported"),
            ("Scheduled Reminders", True, "unsupported"),
            ("SCHEDULED REMINDERS", True, "unsupported"),
            ("Дни рождения", False, "read_only"),
            ("Праздники России", False, "read_only"),
        ],
    )
    def test_blocked_reason(self, name, writable, reason):
        assert pim._calendar_blocked_reason(name, writable) == reason


# ── Calendar: delete ─────────────────────────────────────────────────────────


class TestCalendarDelete:
    def test_delete_by_id_confirms_and_verifies_absence(self, osascript, approvals):
        osascript.responses = [
            (record("Работа", "Созвон", "2026-11-14T10:00:00", "2026-11-14T11:00:00", "uid-1"), 0, ""),
            (record("OK", "uid-1", "Созвон", "2026-11-14T10:00:00", "2026-11-14T11:00:00", "Работа"), 0, ""),
            (record("ERR", "calendar_event_not_found"), 0, ""),
        ]

        result = payload(pim.calendar_tool("delete", event_id="uid-1"))

        assert result == {
            "ok": True,
            "action": "delete",
            "deleted": True,
            "verified": True,
            "verified_by": "uid",
            "verification": "absent",
            "event": {
                "calendar": "Работа",
                "summary": "Созвон",
                "start": "2026-11-14T10:00:00",
                "end": "2026-11-14T11:00:00",
                "uid": "uid-1",
            },
        }
        assert osascript.calls[0]["script"] == pim._CALENDAR_RESOLVE_SCRIPT
        assert osascript.calls[0]["arguments"] == ["uid-1", "", "", "", ""]
        assert osascript.calls[1]["script"] == pim._CALENDAR_DELETE_SCRIPT
        assert osascript.calls[1]["arguments"] == ["uid-1", "Работа"]
        # The delete answer is not trusted until the uid is looked up again.
        assert osascript.calls[2]["script"] == pim._CALENDAR_LOOKUP_SCRIPT
        assert osascript.calls[2]["arguments"] == ["uid-1", "Работа"]
        assert approvals == [
            {
                "tool": "calendar",
                "arguments": {
                    "action": "delete",
                    "id": "uid-1",
                    "title": "Созвон",
                    "calendar": "Работа",
                    "start": "2026-11-14T10:00:00",
                    "end": "2026-11-14T11:00:00",
                },
                "description": (
                    "Удалить событие «Созвон» (Работа, 2026-11-14T10:00:00)."
                ),
            }
        ]

    @pytest.mark.parametrize(
        "start,window_end",
        [
            ("2026-11-17", "2026-11-18T00:00"),
            ("2026-11-17T12:00", "2026-11-17T12:01"),
            ("17.11.2026 12:00", "2026-11-17T12:01"),
        ],
    )
    def test_delete_by_title_and_date_bounds_the_match(self, osascript, approvals, start, window_end):
        osascript.responses = [
            (record("Домашний", "Уборка", "2026-11-17T12:00:00", "2026-11-17T13:00:00", "uid-2"), 0, ""),
            (record("OK", "uid-2", "Уборка", "2026-11-17T12:00:00", "2026-11-17T13:00:00", "Домашний"), 0, ""),
            (record("ERR", "calendar_event_not_found"), 0, ""),
        ]

        result = payload(pim.calendar_tool("delete", title="Уборка", start=start))

        assert result["deleted"] is True
        resolve_args = osascript.calls[0]["arguments"]
        assert resolve_args[0] == ""
        assert resolve_args[1] == "Уборка"
        assert resolve_args[3] == window_end
        assert osascript.calls[1]["arguments"] == ["uid-2", "Домашний"]
        assert approvals[0]["arguments"]["start"] == "2026-11-17T12:00:00"

    def test_two_same_named_events_are_refused_with_candidates(self, osascript, approvals):
        osascript.stdout = "\n".join(
            [
                record("Работа", "Созвон", "2026-11-14T10:00:00", "2026-11-14T11:00:00", "uid-a"),
                record("Личное", "Созвон", "2026-11-14T10:00:00", "2026-11-14T11:00:00", "uid-b"),
            ]
        )

        result = payload(
            pim.calendar_tool("delete", title="Созвон", start="2026-11-14T10:00")
        )

        assert result["ok"] is False
        assert result["code"] == "calendar_event_ambiguous"
        assert "Уточните календарь" in result["error"]
        assert [item["uid"] for item in result["candidates"]] == ["uid-a", "uid-b"]
        assert len(osascript.calls) == 1, "nothing may be deleted on an ambiguous match"
        assert approvals == []

    def test_delete_that_leaves_the_event_is_not_reported_as_success(self, osascript, approvals):
        osascript.responses = [
            (record("Работа", "Созвон", "2026-11-14T10:00:00", "2026-11-14T11:00:00", "uid-1"), 0, ""),
            (record("OK", "uid-1", "Созвон", "2026-11-14T10:00:00", "2026-11-14T11:00:00", "Работа"), 0, ""),
            (record("OK", "Работа", "Созвон", "2026-11-14T10:00:00", "2026-11-14T11:00:00", "uid-1"), 0, ""),
        ]

        result = payload(pim.calendar_tool("delete", event_id="uid-1"))

        assert result["ok"] is False
        assert result["action"] == "delete"
        assert result["deleted"] is False
        assert result["verified"] is False
        assert result["verified_by"] == "uid"
        assert result["code"] == "delete_not_confirmed"
        assert result["still_present"] is True
        assert "по-прежнему существует" in result["error"]
        assert "Работа" in result["error"]
        assert result["event"]["calendar"] == "Работа"

    def test_verification_timeout_is_delete_unverified(self, osascript, approvals):
        osascript.responses = [
            (record("Работа", "Созвон", "2026-11-14T10:00:00", "2026-11-14T11:00:00", "uid-1"), 0, ""),
            (record("OK", "uid-1", "Созвон", "2026-11-14T10:00:00", "2026-11-14T11:00:00", "Работа"), 0, ""),
            subprocess.TimeoutExpired(["osascript"], 45.0),
            subprocess.TimeoutExpired(["osascript"], 10.0),
        ]

        result = payload(pim.calendar_tool("delete", event_id="uid-1"))

        assert result["ok"] is False
        assert result["deleted"] is None, "an unchecked delete must not claim success"
        assert result["verified"] is False
        assert result["code"] == "delete_unverified"
        assert result["verification_error"]["code"] == "permission_pending"

    def test_missing_id_is_typed_before_confirmation(self, osascript, approvals):
        osascript.stdout = ""

        result = payload(pim.calendar_tool("delete", event_id="gone"))

        assert result["code"] == "calendar_event_not_found"
        assert len(osascript.calls) == 1
        assert approvals == []

    def test_delete_requires_a_target(self, osascript, approvals):
        result = payload(pim.calendar_tool("delete"))

        assert result["code"] == "calendar_event_target_required"
        assert osascript.calls == []
        assert approvals == []

    def test_delete_by_title_requires_a_date(self, osascript, approvals):
        result = payload(pim.calendar_tool("delete", title="Созвон"))

        assert result["code"] == "calendar_event_date_required"
        assert osascript.calls == []
        assert approvals == []

    def test_denied_delete_does_not_touch_calendar(self, osascript, denied):
        osascript.responses = [
            (record("Работа", "Созвон", "2026-11-14T10:00:00", "2026-11-14T11:00:00", "uid-1"), 0, ""),
        ]

        result = payload(pim.calendar_tool("delete", event_id="uid-1"))

        assert result["code"] == "approval_denied"
        assert len(osascript.calls) == 1, "only the read-only resolve may run"
        assert osascript.calls[0]["script"] == pim._CALENDAR_RESOLVE_SCRIPT

    def test_read_only_calendar_is_reported_by_the_delete_script(self, osascript, approvals):
        osascript.responses = [
            (record("Работа", "Созвон", "2026-11-14T10:00:00", "2026-11-14T11:00:00", "uid-1"), 0, ""),
            (record("ERR", "calendar_read_only", "Работа"), 0, ""),
        ]

        result = payload(pim.calendar_tool("delete", event_id="uid-1"))

        assert result["code"] == "calendar_read_only"
        assert "Работа" in result["error"]

    def test_unknown_calendar_filter_lists_names(self, osascript, approvals):
        osascript.stdout = record("ERR", "calendar_not_found", "Работа", "Личное")

        result = payload(pim.calendar_tool("delete", event_id="uid-1", calendar="Нет"))

        assert result["code"] == "calendar_not_found"
        assert result["available_calendars"] == ["Работа", "Личное"]
        assert approvals == []

    def test_handler_passes_the_event_id(self, osascript, approvals):
        osascript.responses = [
            (record("Работа", "Созвон", "2026-11-14T10:00:00", "2026-11-14T11:00:00", "uid-1"), 0, ""),
            (record("OK", "uid-1", "Созвон", "2026-11-14T10:00:00", "2026-11-14T11:00:00", "Работа"), 0, ""),
            (record("ERR", "calendar_event_not_found"), 0, ""),
        ]

        payload(pim._handle_calendar({"action": "delete", "id": "uid-1"}))

        assert osascript.calls[0]["arguments"][0] == "uid-1"

    @pytest.mark.macos_only
    def test_delete_scripts_compile(self, tmp_path):
        for index, script in enumerate(
            (
                pim._CALENDAR_RESOLVE_SCRIPT,
                pim._CALENDAR_DELETE_SCRIPT,
                pim._CALENDAR_LOOKUP_SCRIPT,
            )
        ):
            source = tmp_path / f"calendar-delete-{index}.applescript"
            compiled = tmp_path / f"calendar-delete-{index}.scpt"
            source.write_text("\n".join(script) + "\n", encoding="utf-8")

            built = subprocess.run(
                ["osacompile", "-o", str(compiled), str(source)],
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
            assert built.returncode == 0, built.stderr


# ── osascript failure mapping ────────────────────────────────────────────────

class TestOsascriptFailures:
    @pytest.mark.parametrize("tool,args,app", [
        ("notes", {"action": "list"}, "Notes"),
        ("calendar", {"action": "list"}, "Calendar"),
    ])
    def test_two_timeouts_are_permission_pending_with_retry(self, osascript, tool, args, app):
        osascript.exc = subprocess.TimeoutExpired(cmd=["osascript"], timeout=45)
        function = pim.notes_tool if tool == "notes" else pim.calendar_tool
        result = payload(function(**args))
        assert result["ok"] is False
        assert result["action"] == "list"
        assert result["code"] == "permission_pending"
        assert result["app"] == app
        assert result["timeout_seconds"] == 45
        assert "45" in result["error"]
        assert "10" in result["error"]
        assert "Автоматизация" in result["instruction"]
        assert result["retry"] is True
        assert result["retry_label"] == "Повторить"
        assert result["diagnosis"] == "permission_dialog_pending"
        assert [call["timeout"] for call in osascript.calls] == [45.0, 10.0]

    def test_repeat_timeout_is_the_distinct_osascript_timeout(self, osascript):
        osascript.exc = subprocess.TimeoutExpired(cmd=["osascript"], timeout=45)

        first = payload(pim.calendar_tool("list"))
        second = payload(pim.calendar_tool("list"))

        assert first["code"] == "permission_pending"
        assert second["code"] == "osascript_timeout"
        assert second["diagnosis"] == "apple_event_hung"
        assert "повторно" in second["error"]
        assert second["retry"] is True

    def test_any_response_resets_the_timeout_diagnosis(self, osascript):
        osascript.exc = subprocess.TimeoutExpired(cmd=["osascript"], timeout=45)
        assert payload(pim.notes_tool("list"))["code"] == "permission_pending"

        osascript.exc = None
        osascript.stdout = ""
        assert payload(pim.notes_tool("list"))["ok"] is True

        osascript.exc = subprocess.TimeoutExpired(cmd=["osascript"], timeout=45)
        assert payload(pim.notes_tool("list"))["code"] == "permission_pending"

    def test_timeout_reports_the_configured_bound(self, osascript):
        assert pim._OSASCRIPT_TIMEOUT == 45.0
        osascript.exc = subprocess.TimeoutExpired(cmd=["osascript"], timeout=45)
        result = payload(pim.notes_tool("list"))
        assert osascript.calls[0]["timeout"] == 45.0
        assert result["timeout_seconds"] == 45

    @pytest.mark.parametrize("stderr", [
        "execution error: Not authorized to send Apple events to Notes. (-1743)",
        "execution error: Не разрешено отправлять события Apple в Notes. (-1743)",
        "execution error: Operation not permitted (-10004)",
    ])
    def test_permission_refusal_is_typed_with_instruction(self, osascript, stderr):
        osascript.returncode = 1
        osascript.stderr = stderr
        result = payload(pim.notes_tool("list"))
        assert result["ok"] is False
        assert result["action"] == "list"
        assert result["code"] == "permission_denied"
        assert result["app"] == "Notes"
        assert "Автоматизация" in result["instruction"]
        assert "Notes" in result["instruction"]
        assert "Конфиденциальность" in result["error"]

    def test_calendar_permission_names_calendar(self, osascript):
        osascript.returncode = 1
        osascript.stderr = "execution error: Not authorized to send Apple events to Calendar. (-1743)"
        result = payload(pim.calendar_tool("list"))
        assert result["code"] == "permission_denied"
        assert result["app"] == "Calendar"
        assert "Календар" in result["instruction"]

    def test_permission_on_write_is_still_reported_after_approval(self, osascript, approvals):
        osascript.returncode = 1
        osascript.stderr = "Not authorized to send Apple events to Notes. (-1743)"
        result = payload(pim.notes_tool("create", title="x", body="y"))
        assert result["code"] == "permission_denied"
        assert approvals, "approval happens before the OS call"

    def test_generic_osascript_error_keeps_detail(self, osascript):
        osascript.returncode = 1
        osascript.stderr = "execution error: Notes got an error: boom (-2700)"
        result = payload(pim.notes_tool("list"))
        assert result["code"] == "osascript_failed"
        assert "boom" in result["error"]

    def test_missing_osascript_binary_is_typed(self, osascript):
        osascript.exc = FileNotFoundError("osascript")
        result = payload(pim.notes_tool("list"))
        assert result["code"] == "osascript_missing"

    def test_invalid_action(self, osascript):
        result = payload(pim.notes_tool("erase"))
        assert result["code"] == "action_invalid"
        assert "list" in result["error"]
        assert osascript.calls == []


class TestTimeoutAutomaticRetry:
    """0.1.7.15: the first real call is retried before any permission answer.

    The reported failure: the first calendar list and contacts list after a
    launch sat behind the 45-second bound and answered ``permission_pending``
    although the Automation grant was given; the next request answered
    instantly.  A read is now repeated once with a 10-second bound and that
    answer is returned; only a second timeout is a permission diagnosis.
    """

    def test_calendar_list_timeout_is_retried_and_returns_data(self, osascript):
        osascript.responses = [
            subprocess.TimeoutExpired(["osascript"], 45.0),
            (
                record("Работа", "Созвон", "2026-11-14T10:00:00", "2026-11-14T11:00:00", "uid-1"),
                0,
                "",
            ),
        ]

        result = payload(
            pim.calendar_tool("list", start="2026-11-14T00:00", end="2026-11-15T00:00")
        )

        assert result["ok"] is True
        assert result["count"] == 1
        assert result["events"][0]["summary"] == "Созвон"
        assert [call["timeout"] for call in osascript.calls] == [45.0, 10.0]
        assert osascript.calls[0]["script"] == osascript.calls[1]["script"]
        assert "Calendar" in pim._AUTOMATION_PROVEN
        assert "Calendar" not in pim._TIMEOUT_STATE, "the answered retry resets the diagnosis"

    def test_calendar_two_timeouts_are_permission_pending(self, osascript):
        osascript.responses = [
            subprocess.TimeoutExpired(["osascript"], 45.0),
            subprocess.TimeoutExpired(["osascript"], 10.0),
        ]

        result = payload(
            pim.calendar_tool("list", start="2026-11-14T00:00", end="2026-11-15T00:00")
        )

        assert result["code"] == "permission_pending"
        assert [call["timeout"] for call in osascript.calls] == [45.0, 10.0]
        assert "автоматический повтор" in result["error"]

    def test_note_create_is_not_repeated_after_a_timeout(self, osascript, approvals):
        osascript.exc = subprocess.TimeoutExpired(["osascript"], 45.0)

        result = payload(pim.notes_tool("create", title="x", body="y"))

        assert result["code"] == "permission_pending"
        # A timed-out write may already have been applied; a second create
        # would duplicate the note, so only the read path retries.
        assert [call["timeout"] for call in osascript.calls] == [45.0]
        assert "не повторялась автоматически" in result["error"]


class TestAutomationPermissionProbe:
    """A missing Automation grant is reported in seconds, not after 45 s.

    The real failure this covers: Calendar/Reminders silently swallow an Apple
    event when their Automation checkbox is off, while Notes/Contacts answer in
    milliseconds.  A short probe plus a live proof probe turns that 45-second
    silence into ``automation_permission_required`` with the exact settings
    path, and no restart advice.
    """

    @pytest.fixture(autouse=True)
    def unproven(self):
        pim._AUTOMATION_PROVEN.clear()

    @pytest.fixture
    def probe(self, monkeypatch, macos):
        """osascript fake keyed by app, separating the 3-line probe from scripts."""
        state = SimpleNamespace(calls=[], probe={}, real={})

        def app_of(script):
            for line in script:
                if line.startswith('tell application "'):
                    return line.split('"')[1]
            return ""

        def fake(script, arguments, *, timeout=10.0):
            app = app_of(script)
            is_probe = len(script) == 3 and script[1].endswith("to return name")
            state.calls.append({"app": app, "probe": is_probe, "timeout": timeout})
            answer = (state.probe if is_probe else state.real).get(app, "ok")
            if isinstance(answer, list):
                answer = answer.pop(0) if answer else "ok"
            if answer == "timeout":
                raise subprocess.TimeoutExpired(cmd=["osascript"], timeout=timeout)
            if isinstance(answer, tuple) and answer[0] == "error":
                return subprocess.CompletedProcess(["osascript"], 1, "", answer[1])
            stdout = answer[1] if isinstance(answer, tuple) else ""
            return subprocess.CompletedProcess(["osascript"], 0, stdout, "")

        monkeypatch.setattr(pim, "run_osascript", fake)
        return state

    def test_calendar_silence_is_permission_required_with_proof_and_url(self, probe):
        probe.probe = {"Calendar": "timeout", "Notes": "ok", "Contacts": "ok"}

        result = payload(pim.calendar_tool("list"))

        assert result["ok"] is False
        assert result["code"] == "automation_permission_required"
        assert result["app"] == "Calendar"
        assert result["settings_url"] == (
            "x-apple.systempreferences:com.apple.preference.security?Privacy_Automation"
        )
        assert result["working_apps"] == ["Notes"]
        assert "Notes отвечает" in result["proof"]
        assert (
            "Системные настройки → Конфиденциальность → Автоматизация → Prism → "
            "галки Calendar/Reminders"
        ) in result["instruction"]
        assert result["restart_required"] is False
        assert result["probe_timeout_seconds"] == 5.0
        assert result["retry_timeout_seconds"] == 8.0
        assert result["probe_budget_seconds"] == 15.0
        assert result["retry"] is True and result["retry_label"] == "Повторить"
        assert result["diagnosis"] == "automation_permission_missing"
        text = (result["error"] + result["hint"] + result["instruction"]).lower()
        assert "перезапус" not in text, "a missing grant must not be answered with a restart"
        # 5 s fast probe + one 8 s cold-start retry + one 1.5 s proof probe:
        # the typed answer stays under the 15-second first-call budget and the
        # 45-second calendar script is never started.
        assert [call["timeout"] for call in probe.calls] == [5.0, 8.0, 1.5]
        assert sum(call["timeout"] for call in probe.calls) <= 15.0
        assert not any(call["app"] == "Calendar" and not call["probe"] for call in probe.calls)

    def test_reminders_silence_uses_the_same_fast_path(self, probe):
        probe.probe = {"Reminders": "timeout", "Notes": "ok", "Contacts": "ok"}

        result = payload(pim.reminders_tool("list"))

        assert result["code"] == "automation_permission_required"
        assert result["app"] == "Reminders"
        assert "галки Calendar/Reminders" in result["instruction"]
        assert result["settings_url"].endswith("?Privacy_Automation")

    def test_a_granted_probe_runs_the_real_script_and_is_cached(self, probe):
        probe.real = {"Calendar": ("ok", "")}

        first = payload(pim.calendar_tool("list"))
        second = payload(pim.calendar_tool("list"))

        assert first["ok"] is True and second["ok"] is True
        assert [call["probe"] for call in probe.calls] == [True, False, False]
        assert "Calendar" in pim._AUTOMATION_PROVEN

    def test_cold_start_retry_answers_and_the_next_call_skips_the_probe(self, probe):
        """0.1.7.8: the first call after launch misses the 5 s probe but the
        8 s retry catches the app while macOS finishes starting it."""
        probe.probe = {"Calendar": ["timeout", "ok"]}
        probe.real = {"Calendar": ("ok", "")}

        first = payload(pim.calendar_tool("list"))
        second = payload(pim.calendar_tool("list"))

        assert first["ok"] is True and second["ok"] is True
        assert [(call["probe"], call["timeout"]) for call in probe.calls] == [
            (True, 5.0),
            (True, 8.0),
            (False, 45.0),
            (False, 45.0),
        ]
        assert "Calendar" in pim._AUTOMATION_PROVEN

    def test_timeout_after_a_granted_probe_is_permission_pending_after_the_retry(self, probe):
        probe.probe = {"Calendar": "ok"}
        probe.real = {"Calendar": "timeout"}

        result = payload(pim.calendar_tool("list"))

        assert result["code"] == "permission_pending"
        assert result["settings_url"].endswith("?Privacy_Automation")
        # One long bound plus the automatic 10-second repeat: two timeouts
        # before the permission answer, never a single one.
        assert [call["timeout"] for call in probe.calls] == [5.0, 45.0, 10.0]
        assert "автоматический повтор" in result["error"]

    def test_two_silences_without_proof_return_the_typed_error(self, probe):
        """0.1.7.8: both probes silent = missing grant, never a 45-second wait."""
        probe.probe = {"Calendar": "timeout", "Notes": "timeout", "Contacts": "timeout"}
        probe.real = {"Calendar": "timeout"}

        result = payload(pim.calendar_tool("list"))

        assert result["code"] == "automation_permission_required"
        assert result["working_apps"] == []
        assert "Другие приложения сейчас не ответили" in result["proof"]
        assert [call["timeout"] for call in probe.calls] == [5.0, 8.0, 1.5]
        assert sum(call["timeout"] for call in probe.calls) < 15.0
        assert not any(call["app"] == "Calendar" and not call["probe"] for call in probe.calls)

    def test_probe_refusal_is_the_same_typed_answer(self, probe):
        probe.probe = {
            "Calendar": (
                "error",
                "execution error: Not authorized to send Apple events to Calendar. (-1743)",
            ),
            "Notes": "ok",
            "Contacts": "ok",
        }

        result = payload(pim.calendar_tool("list"))

        assert result["code"] == "automation_permission_required"
        assert "-1743" in result["detail"]
        assert result["working_apps"] == ["Notes", "Contacts"]
        assert probe.calls[-1]["probe"] is True  # the real calendar script never ran

    def test_probe_launch_failure_keeps_the_real_script_diagnosis(self, probe):
        """A -600 on the probe is not a permission answer; the real diagnosis wins."""
        probe.probe = {"Calendar": ("error", "execution error: Программа не работает. (-600)")}
        probe.real = {"Calendar": ("error", "execution error: Программа не работает. (-600)")}

        result = payload(pim.calendar_tool("list"))

        assert result["code"] == "calendar_app_unavailable"
        assert "-600" in result["error"]
        assert "Автоматизация" not in result["error"]

    def test_permission_denied_also_carries_the_settings_url(self, osascript):
        # Already proven earlier in the process: no probe, the real script's
        # -1743 stays ``permission_denied`` but still carries the settings URL.
        pim._AUTOMATION_PROVEN.add(pim._NOTES_APP)
        osascript.returncode = 1
        osascript.stderr = "Not authorized to send Apple events to Notes. (-1743)"

        result = payload(pim.notes_tool("list"))

        assert result["code"] == "permission_denied"
        assert result["settings_url"] == (
            "x-apple.systempreferences:com.apple.preference.security?Privacy_Automation"
        )


class TestCalendarAppUnavailable:
    """``-600`` means Calendar.app did not launch, not that automation was refused."""

    @pytest.fixture
    def calendar_bundle(self, tmp_path, monkeypatch):
        bundle = tmp_path / "Calendar.app"
        executable = bundle / "Contents" / "MacOS" / "Calendar"
        executable.parent.mkdir(parents=True)
        executable.write_text("#!/bin/sh\n", encoding="utf-8")
        executable.chmod(0o755)
        monkeypatch.setitem(pim._APP_BUNDLES, "Calendar", (str(bundle),))
        return bundle

    def test_minus_600_has_calendar_code_diagnosis_and_hint(
        self, osascript, calendar_bundle
    ):
        osascript.returncode = 1
        osascript.stderr = "execution error: Программа не работает. (-600)"

        result = payload(pim.calendar_tool("list"))

        assert result["code"] == "calendar_app_unavailable"
        assert result["app"] == "Calendar"
        assert "не запускается" in result["error"]
        assert "-600" in result["error"]
        assert result["diagnosis"] in result["error"]
        assert result["app_path"] == str(calendar_bundle)
        assert result["executable_present"] is True
        assert result["executable_runnable"] is True
        assert result["launch_services_code"] == ""
        assert "LaunchServices" in result["hint"]
        assert "lsregister" in result["hint"]

    def test_launch_services_code_is_named_when_reported(
        self, osascript, calendar_bundle
    ):
        osascript.returncode = 1
        osascript.stderr = (
            "execution error: Программа не работает. (-600) "
            "kLSNoExecutableErr (-10827)"
        )

        result = payload(pim.calendar_tool("list"))

        assert result["code"] == "calendar_app_unavailable"
        assert result["launch_services_code"] == "kLSNoExecutableErr (-10827)"
        assert "kLSNoExecutableErr (-10827)" in result["diagnosis"]
        assert "kLSNoExecutableErr (-10827)" in result["error"]

    def test_numeric_launch_services_code_alone_is_recognized(
        self, osascript, calendar_bundle
    ):
        osascript.returncode = 1
        osascript.stderr = "execution error: Calendar failed (-10827)"

        result = payload(pim.calendar_tool("list"))

        assert result["code"] == "calendar_app_unavailable"
        assert result["launch_services_code"] == "kLSNoExecutableErr (-10827)"

    def test_missing_bundle_is_explained_and_not_blamed_on_permissions(
        self, osascript, tmp_path, monkeypatch
    ):
        missing = tmp_path / "Gone.app"
        monkeypatch.setitem(pim._APP_BUNDLES, "Calendar", (str(missing),))
        osascript.returncode = 1
        osascript.stderr = "execution error: Программа не работает. (-600)"

        result = payload(pim.calendar_tool("list"))

        assert result["code"] == "calendar_app_unavailable"
        assert result["app_path"] == ""
        assert result["executable_present"] is False
        assert "не найден" in result["diagnosis"]
        assert "Восстановите" in result["hint"]
        assert "Автоматизация" not in result["error"]
        assert "Конфиденциальность" not in result["error"]

    def test_bundle_without_executable_is_called_damaged(
        self, osascript, tmp_path, monkeypatch
    ):
        bundle = tmp_path / "Calendar.app"
        (bundle / "Contents" / "MacOS").mkdir(parents=True)
        monkeypatch.setitem(pim._APP_BUNDLES, "Calendar", (str(bundle),))
        osascript.returncode = 1
        osascript.stderr = "execution error: Программа не работает. (-600)"

        result = payload(pim.calendar_tool("list"))

        assert result["code"] == "calendar_app_unavailable"
        assert result["executable_present"] is False
        assert "исполняемый файл" in result["diagnosis"]
        assert "повреждено" in result["hint"]
        assert "lsregister" not in result["hint"]

    def test_create_reinterprets_minus_600_for_a_launchable_calendar(
        self, osascript, approvals, calendar_bundle
    ):
        """-600 on create is Calendar refusing the event, not a dead app.

        The bundle exists and its executable is runnable, so the launch
        diagnosis cannot explain -600; the actionable answer is "this calendar
        cannot host events". A genuinely missing bundle keeps the app code in
        the next test.
        """
        osascript.returncode = 1
        osascript.stderr = "execution error: Программа не работает. (-600)"
        # The launch recovers (Calendar answers the readiness probe), but the
        # retried create still gets -600: this calendar cannot host events.
        osascript.responses = [
            ("", 1, "execution error: Программа не работает. (-600)"),
            ("", 0, ""),
            ("", 1, "execution error: Программа не работает. (-600)"),
        ]
        osascript.open_responses = [(0, "")]

        result = payload(
            pim.calendar_tool(
                "create", title="x", start="2026-11-14T10:00", calendar="Работа"
            )
        )

        assert result["code"] == "calendar_cannot_host_events"
        assert result["calendar"] == "Работа"
        assert approvals, "approval happens before the OS call"
        assert result["launch_attempts"][0]["answered"] is True

    def test_create_keeps_the_app_code_when_both_launches_fail(
        self, osascript, approvals, calendar_bundle
    ):
        """Two failed launches are an app problem, not a calendar refusal."""
        osascript.returncode = 1
        osascript.stderr = "execution error: Программа не работает. (-600)"

        result = payload(
            pim.calendar_tool(
                "create", title="x", start="2026-11-14T10:00", calendar="Работа"
            )
        )

        assert result["code"] == "calendar_app_unavailable"
        assert result["launch_attempt_count"] == 2
        assert all(a["answered"] is False for a in result["launch_attempts"])

    def test_create_with_missing_bundle_keeps_the_app_code(
        self, osascript, approvals, tmp_path, monkeypatch
    ):
        missing = tmp_path / "Gone.app"
        monkeypatch.setitem(pim._APP_BUNDLES, "Calendar", (str(missing),))
        osascript.returncode = 1
        osascript.stderr = "execution error: Программа не работает. (-600)"

        result = payload(
            pim.calendar_tool(
                "create", title="x", start="2026-11-14T10:00", calendar="Работа"
            )
        )

        assert result["code"] == "calendar_app_unavailable"
        assert result["executable_present"] is False

    def test_notes_keeps_the_generic_app_unavailable_code(
        self, osascript, tmp_path, monkeypatch
    ):
        bundle = tmp_path / "Notes.app"
        executable = bundle / "Contents" / "MacOS" / "Notes"
        executable.parent.mkdir(parents=True)
        executable.write_text("#!/bin/sh\n", encoding="utf-8")
        executable.chmod(0o755)
        monkeypatch.setitem(pim._APP_BUNDLES, "Notes", (str(bundle),))
        osascript.returncode = 1
        osascript.stderr = "execution error: Application isn't running. (-600)"

        result = payload(pim.notes_tool("list"))

        assert result["code"] == "app_unavailable"
        assert result["app"] == "Notes"
        assert result["diagnosis"]
        assert result["hint"]


class TestAppLaunchRecovery:
    """0.1.7.12: a cold launch is retried before ``app_unavailable`` is returned.

    The reported failure: the first PIM call after launch got -600 («Программа
    не работает»), while ``open -a Contacts`` said "Unable to find application
    named".  The recovery uses the bundle id first and the absolute bundle path
    second, waits up to eight seconds for each, and retries the real script
    once when the app answers.
    """

    def test_minus_600_launches_by_bundle_id_then_retries(self, osascript):
        osascript.responses = [
            ("", 1, "execution error: Программа не работает. (-600)"),
            ("", 0, ""),  # launch readiness probe
            (record("id-1", "Событие", "2026-11-17T10:00:00", "2026-11-17T11:00:00", "uid-1") + "\n", 0, ""),
        ]
        osascript.open_responses = [(0, "")]

        result = payload(pim.calendar_tool("list", start="2026-11-17", end="2026-11-18"))

        assert result["ok"] is True, result
        assert result["count"] == 1
        assert osascript.open_calls == [
            {"arguments": ["-b", "com.apple.iCal"], "timeout": pim._OPEN_TIMEOUT}
        ]
        assert pim._OPEN_TIMEOUT == 8.0
        # First real script, one readiness probe, one retried real script.
        assert [call["timeout"] for call in osascript.calls] == [45.0, 8.0, 45.0]
        assert osascript.calls[1]["script"] == pim.automation_probe_script("Calendar")
        assert "Calendar" in pim._LAUNCHED_APPS

    @pytest.mark.parametrize(
        ("app", "bundle_id"),
        [
            (pim._NOTES_APP, "com.apple.Notes"),
            (pim._CALENDAR_APP, "com.apple.iCal"),
            (pim._REMINDERS_APP, "com.apple.reminders"),
            (pim._CONTACTS_APP, "com.apple.AddressBook"),
        ],
    )
    def test_every_app_uses_its_own_bundle_id(self, osascript, app, bundle_id):
        osascript.responses = [("", 0, "")]
        osascript.open_responses = [(0, "")]

        launch = pim.ensure_app_launched(app)

        assert launch.launched is True and launch.cached is False
        assert osascript.open_calls[0]["arguments"] == ["-b", bundle_id]

    def test_bundle_id_failure_falls_back_to_the_bundle_path(
        self, osascript, tmp_path, monkeypatch
    ):
        bundle = tmp_path / "Calendar.app"
        executable = bundle / "Contents" / "MacOS" / "Calendar"
        executable.parent.mkdir(parents=True)
        executable.write_text("#!/bin/sh\n", encoding="utf-8")
        executable.chmod(0o755)
        monkeypatch.setitem(pim._APP_BUNDLES, "Calendar", (str(bundle),))
        osascript.responses = [
            ("", 1, "execution error: Программа не работает. (-600)"),
            ("", 0, ""),  # path launch readiness probe
            ("", 0, ""),
            (record("id-1", "Событие", "2026-11-17T10:00:00", "2026-11-17T11:00:00", "uid-1") + "\n", 0, ""),
        ]
        osascript.open_responses = [(1, "Unable to find application named"), (0, "")]

        result = payload(pim.calendar_tool("list", start="2026-11-17", end="2026-11-18"))

        assert result["ok"] is True
        assert [call["arguments"] for call in osascript.open_calls] == [
            ["-b", "com.apple.iCal"],
            [str(bundle)],
        ]
        assert osascript.open_calls[1]["timeout"] == 8.0

    def test_two_failed_launches_return_app_unavailable_with_attempts(
        self, osascript, tmp_path, monkeypatch
    ):
        bundle = tmp_path / "Calendar.app"
        executable = bundle / "Contents" / "MacOS" / "Calendar"
        executable.parent.mkdir(parents=True)
        executable.write_text("#!/bin/sh\n", encoding="utf-8")
        executable.chmod(0o755)
        monkeypatch.setitem(pim._APP_BUNDLES, "Calendar", (str(bundle),))
        osascript.returncode = 1
        osascript.stderr = "execution error: Программа не работает. (-600)"

        result = payload(pim.calendar_tool("list", start="2026-11-17", end="2026-11-18"))

        assert result["code"] == "calendar_app_unavailable"
        assert result["launch_attempt_count"] == 2
        assert [a["method"] for a in result["launch_attempts"]] == ["bundle_id", "path"]
        assert [a["target"] for a in result["launch_attempts"]] == ["com.apple.iCal", str(bundle)]
        assert all(a["answered"] is False for a in result["launch_attempts"])
        assert all(a["returncode"] == 1 for a in result["launch_attempts"])
        assert all(a["wait_timeout_seconds"] == 8.0 for a in result["launch_attempts"])
        assert result["launch_cached"] is False
        assert "Попытки запуска" in result["launch_summary"]
        assert "lsregister" in result["hint"]
        # The real script ran once; no readiness probe was made because both
        # `open` calls failed before the wait.
        assert [call["timeout"] for call in osascript.calls] == [45.0]

    @pytest.mark.parametrize(
        "stderr",
        [
            "execution error: Calendar failed (-10827)",
            "execution error: Calendar got an error: OSAUndefinedVariable (-2753)",
            "execution error: Application isn't running. (-600)",
        ],
    )
    def test_all_three_codes_enter_the_recovery(self, osascript, stderr):
        osascript.responses = [("", 1, stderr), ("", 0, ""), ("", 0, "")]
        osascript.open_responses = [(0, "")]

        result = payload(pim.calendar_tool("list", start="2026-11-17", end="2026-11-18"))

        assert result["ok"] is True
        assert len(osascript.open_calls) == 1

    def test_readiness_probe_timeout_moves_to_the_path_attempt(
        self, osascript, tmp_path, monkeypatch
    ):
        bundle = tmp_path / "Calendar.app"
        executable = bundle / "Contents" / "MacOS" / "Calendar"
        executable.parent.mkdir(parents=True)
        executable.write_text("#!/bin/sh\n", encoding="utf-8")
        executable.chmod(0o755)
        monkeypatch.setitem(pim._APP_BUNDLES, "Calendar", (str(bundle),))
        osascript.responses = [
            ("", 1, "execution error: Программа не работает. (-600)"),
            subprocess.TimeoutExpired(["osascript"], 8.0),
            ("", 0, ""),
            ("", 0, ""),
        ]
        osascript.open_responses = [(0, ""), (0, "")]

        result = payload(pim.calendar_tool("list", start="2026-11-17", end="2026-11-18"))

        assert result["ok"] is True
        assert [call["arguments"] for call in osascript.open_calls] == [
            ["-b", "com.apple.iCal"],
            [str(bundle)],
        ]

    def test_open_timeout_is_recorded_and_the_path_is_still_tried(
        self, osascript, tmp_path, monkeypatch
    ):
        bundle = tmp_path / "Calendar.app"
        executable = bundle / "Contents" / "MacOS" / "Calendar"
        executable.parent.mkdir(parents=True)
        executable.write_text("#!/bin/sh\n", encoding="utf-8")
        executable.chmod(0o755)
        monkeypatch.setitem(pim._APP_BUNDLES, "Calendar", (str(bundle),))
        osascript.responses = [
            ("", 1, "execution error: Программа не работает. (-600)"),
            ("", 0, ""),
            ("", 0, ""),
        ]
        osascript.open_responses = [
            subprocess.TimeoutExpired(["open"], 8.0),
            (0, ""),
        ]

        result = payload(pim.calendar_tool("list", start="2026-11-17", end="2026-11-18"))

        assert result["ok"] is True
        assert len(osascript.open_calls) == 2

    def test_both_failed_launches_include_an_open_timeout(self, osascript):
        osascript.returncode = 1
        osascript.stderr = "execution error: Программа не работает. (-600)"
        osascript.open_exc = subprocess.TimeoutExpired(["open"], 8.0)

        result = payload(pim.notes_tool("list"))

        assert result["code"] == "app_unavailable"
        assert len(result["launch_attempts"]) == 2
        assert all("open не ответил" in a["error"] for a in result["launch_attempts"])
        assert result["launch_attempts"][0]["returncode"] is None

    def test_cached_success_skips_open_and_is_reported_on_a_repeat_failure(self, osascript):
        osascript.responses = [
            ("", 1, "execution error: Программа не работает. (-600)"),
            ("", 0, ""),
            ("", 0, ""),
            ("", 1, "execution error: Программа не работает. (-600)"),
            ("", 1, "execution error: Программа не работает. (-600)"),
        ]
        osascript.open_responses = [(0, "")]

        first = payload(pim.calendar_tool("list", start="2026-11-17", end="2026-11-18"))
        second = payload(pim.calendar_tool("list", start="2026-11-17", end="2026-11-18"))

        assert first["ok"] is True
        assert second["code"] == "calendar_app_unavailable"
        assert second["launch_cached"] is True
        assert second["launch_attempts"] == []
        assert len(osascript.open_calls) == 1
        assert "уже было успешно запущено" in second["launch_summary"]

    def test_cached_launch_is_answered_without_any_work(self, osascript):
        osascript.responses = [("", 0, "")]
        osascript.open_responses = [(0, "")]
        first = pim.ensure_app_launched("Notes")
        second = pim.ensure_app_launched("Notes")

        assert first.launched is True and first.cached is False
        assert second.launched is True and second.cached is True
        assert second.attempts == ()
        assert len(osascript.open_calls) == 1

    def test_launch_wait_is_bounded_at_eight_seconds(self):
        assert pim._APP_LAUNCH_WAIT == 8.0
        assert pim._OPEN_TIMEOUT == 8.0


class TestOsascriptCommandShape:
    def test_runner_uses_argv_no_shell_and_ten_second_timeout(self, monkeypatch):
        seen = {}

        def fake_run(command, **kwargs):
            seen["command"] = command
            seen["kwargs"] = kwargs
            return subprocess.CompletedProcess(command, 0, "ok\n", "")

        monkeypatch.setattr("tools.prism_daily_common.subprocess.run", fake_run)

        pim.run_osascript(["on run argv", "return item 1 of argv"], ["--looks-like-a-flag"])

        command = seen["command"]
        assert command[0] == "osascript"
        assert command[1] == "-e"
        assert command[-2:] == ["--", "--looks-like-a-flag"]
        assert "shell" not in seen["kwargs"]
        assert seen["kwargs"]["timeout"] == 10.0
        assert seen["kwargs"]["capture_output"] is True


# ── registration, toolsets and tool_search ───────────────────────────────────

class TestRegistryDispatch:
    def test_notes_list_is_wired_through_the_registry(self, osascript):
        osascript.stdout = ""
        result = payload(registry.dispatch("notes", {"action": "list"}))
        assert result["ok"] is True
        assert result["count"] == 0

    def test_notes_handler_maps_the_id_argument(self, osascript):
        osascript.stdout = record(
            "OK", "id-1", "План", "2026-11-14T10:00:00", "Работа", "exact", "1", "x", "<div>x</div>",
        )
        result = payload(registry.dispatch("notes", {"action": "read", "id": "id-1"}))
        assert result["note"]["id"] == "id-1"

    def test_calendar_list_is_wired_through_the_registry(self, osascript):
        osascript.stdout = ""
        result = payload(registry.dispatch(
            "calendar", {"action": "list", "start": "2026-11-14", "end": "2026-11-15"},
        ))
        assert result["ok"] is True
        assert result["count"] == 0


class TestRegistration:
    def test_tools_are_registered_in_the_pim_toolset(self):
        for name in ("notes", "calendar", "reminders"):
            entry = registry.get_entry(name)
            assert entry is not None, f"{name} is not registered"
            assert entry.toolset == "prism_pim_tools"
            assert entry.schema["name"] == name
            assert entry.schema["description"]

    def test_module_is_auto_discovered(self):
        from tools.registry import discover_builtin_tools

        assert "tools.prism_pim_tools" in set(discover_builtin_tools())

    def test_toolset_resolves_and_rides_with_prism_system(self):
        # The PIM toolset is allowed to grow (reminders joined in 0.1.6.11);
        # notes and calendar must stay in it and in the system toolset.
        assert {"notes", "calendar"}.issubset(set(resolve_toolset("prism_pim_tools")))
        assert {"notes", "calendar"}.issubset(set(resolve_toolset("prism_system")))

    def test_schemas_are_closed_objects_with_action_enums(self):
        definitions = {
            entry["function"]["name"]: entry["function"]
            for entry in registry.get_definitions({"notes", "calendar", "reminders"})
        }
        assert definitions["notes"]["parameters"]["properties"]["action"]["enum"] == [
            "list", "search", "read", "create", "append", "delete", "purge",
        ]
        assert definitions["calendar"]["parameters"]["properties"]["action"]["enum"] == [
            "list", "create", "delete",
        ]
        assert definitions["reminders"]["parameters"]["properties"]["action"]["enum"] == [
            "list", "create", "complete", "delete",
        ]
        for name, function in definitions.items():
            assert function["parameters"]["type"] == "object", name
            assert function["parameters"].get("additionalProperties") is False, name
            assert function["parameters"]["required"] == ["action"], name

    def test_write_schemas_document_confirmation(self):
        definitions = {
            entry["function"]["name"]: entry["function"]
            for entry in registry.get_definitions({"notes", "calendar", "reminders"})
        }
        assert "confirmation" in definitions["notes"]["description"].lower()
        assert "confirmation" in definitions["calendar"]["description"].lower()
        assert "confirmation" in definitions["reminders"]["description"].lower()


@pytest.fixture(scope="module")
def catalog():
    # Build over the real registered catalog (not a hand-picked handful): the
    # bridge ranks our tools against every other built-in, and a tiny corpus
    # changes the rarest-token gate enough to produce misleading rankings.
    from tools.registry import discover_builtin_tools

    discover_builtin_tools()
    names = set(registry.get_all_tool_names())
    names.update({"notes", "calendar", "weather", "clipboard", "timer", "search_files", "memory"})
    return build_catalog(registry.get_definitions(names))


class TestToolSearchDiscovery:
    @pytest.mark.parametrize("query,expected", [
        ("заметки", "notes"),
        ("заметка", "notes"),
        ("создать заметку", "notes"),
        ("найти заметку", "notes"),
        ("дописать в заметку", "notes"),
        ("календарь", "calendar"),
        ("календаре", "calendar"),
        ("событие", "calendar"),
        ("события на неделю", "calendar"),
        ("встреча", "calendar"),
        ("запланировать встречу", "calendar"),
        ("расписание", "calendar"),
        ("notes", "notes"),
        ("calendar events", "calendar"),
    ])
    def test_russian_and_english_queries_reach_the_tool(self, catalog, query, expected):
        hits = [entry.name for entry in search_catalog(catalog, query, limit=5)]
        assert hits, f"query {query!r} returned nothing"
        assert hits[0] == expected, hits

    def test_bridge_dispatch_finds_both_tools(self):
        from tools.tool_search import dispatch_tool_search

        result = json.loads(dispatch_tool_search(
            {"queries": ["заметки", "события"], "limit": 3},
            current_tool_defs=registry.get_definitions({"notes", "calendar", "weather"}),
        ))
        assert [group["matches"][0] for group in result["results"]] == ["notes", "calendar"]
        assert result["tools"]["calendar"]["source_name"] == "prism_pim_tools"
