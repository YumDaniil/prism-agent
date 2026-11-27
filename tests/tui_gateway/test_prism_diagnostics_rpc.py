"""«Диагностика»: the profile error journal and the local-only health check.

The rules these tests pin:

* the journal is read from ``<profile>/logs/`` — nothing invents a record, and a
  missing log directory stays missing;
* only failures become records, the newest is first, one answer holds at most
  200, and the three periods filter by the line's own timestamp;
* a session id in the log tag becomes the chat title when ``state.db`` knows it;
* key-shaped text never leaves the core, and the check never asks a model.
"""

from __future__ import annotations

import json
import os
import sqlite3
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from pydantic import ValidationError

import tui_gateway.server as server
from prism_cli.main import register_prism_gateway_handlers
from tui_gateway import prism_diagnostics as diagnostics
from tui_gateway.contracts import METHODS
from tui_gateway.contracts.prism import (
    PrismDiagnosticsErrorsParams,
    PrismDiagnosticsPeriod,
)

register_prism_gateway_handlers(server)

NOW = datetime(2026, 11, 20, 12, 0, 0).timestamp()


def _stamp(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%d %H:%M:%S") + ",000"


def _at(seconds_ago: float) -> str:
    return _stamp(datetime.fromtimestamp(NOW - seconds_ago))


def _line(
    when: str,
    message: str,
    *,
    level: str = "ERROR",
    session: str = "sess-1",
    logger: str = "agent.conversation_loop",
) -> str:
    tag = f" [{session}]" if session else ""
    return f"{when} {level}{tag} {logger}: {message}"


def _write_log(home: Path, lines: list[str], name: str = "errors.log") -> Path:
    log_dir = home / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    path = log_dir / name
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _reset_cfg_cache() -> None:
    server._cfg_cache = None
    server._cfg_sig = None
    server._cfg_path = None


def _use_profile(tmp_path, monkeypatch) -> Path:
    (tmp_path / "config.yaml").write_text("", encoding="utf-8")
    monkeypatch.setattr(server, "_hermes_home", tmp_path)
    _reset_cfg_cache()
    return tmp_path


def _errors(**params):
    return server._methods["prism.diagnostics.errors"]("rid-errors", params)["result"]


def _check(**params):
    return server._methods["prism.diagnostics.check"]("rid-check", params)["result"]


def _provider_rows(authenticated: bool) -> list[dict]:
    return [
        {
            "id": "prism-test",
            "label": "Prism Test",
            "authenticated": authenticated,
            "key_hint": "•••• 1234" if authenticated else "",
            "can_save_key": True,
            "can_check": True,
        }
    ]


# ── Contract ─────────────────────────────────────────────────────────────────────────────────


def test_contract_declares_both_methods_and_three_periods():
    assert "prism.diagnostics.errors" in METHODS
    assert "prism.diagnostics.check" in METHODS
    assert PrismDiagnosticsErrorsParams().period.value == "all"
    assert [value.value for value in PrismDiagnosticsPeriod] == ["all", "day", "week"]
    with pytest.raises(ValidationError):
        PrismDiagnosticsErrorsParams(period="month")


def test_catalog_has_twelve_distinct_codes():
    assert len(diagnostics.ERROR_CODES) == 12
    assert len(set(diagnostics.ERROR_CODES)) == 12
    assert diagnostics.ERROR_CODES == (
        "unauthorized",
        "forbidden",
        "not_found",
        "rate_limit",
        "server_error",
        "timeout",
        "network",
        "missing_key",
        "keychain",
        "core",
        "file_access",
        "catalog",
    )


# ── Journal ──────────────────────────────────────────────────────────────────────────────────


def test_missing_log_directory_is_empty_and_stays_missing(tmp_path):
    home = tmp_path / "profile"
    home.mkdir()

    assert diagnostics.read_errors(home / "logs") == []
    assert not (home / "logs").exists()


def test_only_failures_become_records_and_rotations_are_read(tmp_path):
    log_dir = tmp_path / "logs"
    log_dir.mkdir()
    (log_dir / "errors.log").write_text(
        "\n".join(
            [
                _line(_at(60), "started the turn", level="INFO"),
                _line(_at(30), "provider answered", level="WARNING"),
                _line(_at(10), "LLM call failed: 429 too many requests"),
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    (log_dir / "errors.log.1").write_text(
        _line(_at(3600), "LLM call failed: 401 invalid api key") + "\n",
        encoding="utf-8",
    )

    records = diagnostics.read_errors(log_dir, now=NOW)

    assert [row["message"] for row in records] == [
        "LLM call failed: 429 too many requests",
        "LLM call failed: 401 invalid api key",
    ]
    assert [row["code"] for row in records] == ["rate_limit", "unauthorized"]


def test_duplicate_lines_across_files_are_reported_once(tmp_path):
    log_dir = tmp_path / "logs"
    log_dir.mkdir()
    line = _line(_at(5), "LLM call failed: 502 bad gateway")
    (log_dir / "errors.log").write_text(line + "\n", encoding="utf-8")
    (log_dir / "core.log").write_text(line + "\n", encoding="utf-8")

    assert len(diagnostics.read_errors(log_dir, now=NOW)) == 1


def test_newest_first_and_capped_at_two_hundred(tmp_path):
    log_dir = tmp_path / "logs"
    log_dir.mkdir()
    lines = [
        _line(_at(index * 10), f"LLM call failed: 500 boom {index}")
        for index in range(250)
    ]
    (log_dir / "errors.log").write_text("\n".join(lines) + "\n", encoding="utf-8")

    records = diagnostics.read_errors(log_dir, now=NOW)

    assert len(records) == diagnostics.MAX_ERRORS == 200
    assert records[0]["message"].endswith("boom 0")
    assert records[-1]["message"].endswith("boom 199")
    times = [row["time"] for row in records]
    assert times == sorted(times, reverse=True)


def test_periods_filter_by_the_line_timestamp(tmp_path):
    log_dir = tmp_path / "logs"
    log_dir.mkdir()
    (log_dir / "errors.log").write_text(
        "\n".join(
            [
                _line(_at(2 * 3600), "LLM call failed: 500 two hours ago"),
                _line(_at(3 * 24 * 3600), "LLM call failed: 500 three days ago"),
                _line(_at(10 * 24 * 3600), "LLM call failed: 500 ten days ago"),
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    day = diagnostics.read_errors(log_dir, period="day", now=NOW)
    week = diagnostics.read_errors(log_dir, period="week", now=NOW)
    everything = diagnostics.read_errors(log_dir, period="all", now=NOW)

    assert [len(day), len(week), len(everything)] == [1, 2, 3]
    assert "two hours ago" in day[0]["message"]
    assert "ten days ago" in everything[-1]["message"]


def test_verbose_log_lines_keep_their_level_and_drop_info(tmp_path):
    log_dir = tmp_path / "logs"
    log_dir.mkdir()
    (log_dir / "errors.log").write_text(
        "2026-11-20 11:59:00,000 - agent.conversation_loop - INFO [sess-1] - "
        "finished with 0 errors\n"
        "2026-11-20 11:59:30,000 - agent.conversation_loop - ERROR [sess-1] - "
        "LLM call failed: 429 rate limit\n",
        encoding="utf-8",
    )

    records = diagnostics.read_errors(log_dir, now=NOW)

    assert len(records) == 1
    assert records[0]["message"] == "LLM call failed: 429 rate limit"
    assert records[0]["chat"] == "sess-1"
    assert records[0]["code"] == "rate_limit"


def test_period_boundaries_are_inclusive(tmp_path):
    log_dir = tmp_path / "logs"
    log_dir.mkdir()
    lines = [
        _line(_at(day), f"LLM call failed: 500 {name}")
        for name, day in (
            ("day-edge", 24 * 3600),
            ("day-out", 24 * 3600 + 1),
            ("week-edge", 7 * 24 * 3600),
            ("week-out", 7 * 24 * 3600 + 1),
        )
    ]
    (log_dir / "errors.log").write_text("\n".join(lines) + "\n", encoding="utf-8")

    day_names = [row["message"].rsplit(" ", 1)[-1] for row in diagnostics.read_errors(
        log_dir, period="day", now=NOW
    )]
    week_names = [row["message"].rsplit(" ", 1)[-1] for row in diagnostics.read_errors(
        log_dir, period="week", now=NOW
    )]

    assert day_names == ["day-edge"]
    assert week_names == ["day-edge", "day-out", "week-edge"]


@pytest.mark.skipif(not hasattr(time, "tzset"), reason="tzset is POSIX-only")
def test_offset_timestamps_do_not_shift_with_the_process_timezone(tmp_path, monkeypatch):
    log_dir = tmp_path / "logs"
    log_dir.mkdir()
    (log_dir / "core.log").write_text(
        "[2026-11-20T09:00:00Z] ERROR boom\n"
        "[2026-11-20T12:00:00+03:00] ERROR boom-two\n",
        encoding="utf-8",
    )
    previous = os.environ.get("TZ")
    try:
        monkeypatch.setenv("TZ", "UTC")
        time.tzset()
        utc = [row["time"] for row in diagnostics.read_errors(log_dir, now=NOW)]
        monkeypatch.setenv("TZ", "Europe/Moscow")
        time.tzset()
        moscow = [row["time"] for row in diagnostics.read_errors(log_dir, now=NOW)]
    finally:
        if previous is None:
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = previous
        time.tzset()

    assert utc == moscow
    assert utc == [
        datetime(2026, 11, 20, 9, 0, 0, tzinfo=timezone.utc).timestamp(),
        datetime(2026, 11, 20, 9, 0, 0, tzinfo=timezone.utc).timestamp(),
    ]


def test_unknown_period_is_refused(tmp_path):
    with pytest.raises(ValueError):
        diagnostics.read_errors(tmp_path, period="month")


def test_empty_and_missing_log_files_are_an_honest_empty_list(tmp_path):
    log_dir = tmp_path / "logs"
    log_dir.mkdir()
    (log_dir / "errors.log").write_text("", encoding="utf-8")
    (log_dir / "core.log").write_text("\n\n", encoding="utf-8")

    assert diagnostics.read_errors(log_dir, now=NOW) == []


def test_a_corrupt_line_does_not_hide_the_rest_of_the_file(tmp_path):
    log_dir = tmp_path / "logs"
    log_dir.mkdir()
    good = _line(_at(5), "LLM call failed: 502 bad gateway")
    (log_dir / "errors.log").write_bytes(
        b"\xff\xfe broken \x80 line\n" + good.encode("utf-8") + b"\n"
    )

    records = diagnostics.read_errors(log_dir, now=NOW)

    assert [row["message"] for row in records] == ["LLM call failed: 502 bad gateway"]
    assert records[0]["code"] == "server_error"


def test_core_log_lines_from_both_writers_are_records(tmp_path):
    """The two real core.log formats, not just the Hermes errors.log one."""
    log_dir = tmp_path / "logs"
    log_dir.mkdir()
    (log_dir / "core.log").write_text(
        "[Prism.app] 2026-11-20 12:34:56.789 launch: Core failed to start: exit 1\n"
        "[2026-11-20T12:34:56+03:00] Private beta launch failed: Provider overlay\n",
        encoding="utf-8",
    )

    records = diagnostics.read_errors(log_dir, now=NOW)
    by_message = {row["message"]: row for row in records}

    assert [row["code"] for row in records] == ["core", "core"]
    assert [row["chat"] for row in records] == ["", ""]
    assert set(by_message) == {
        "Private beta launch failed: Provider overlay",
        "Core failed to start: exit 1",
    }
    # 12:34:56+03:00 is 09:34:56 UTC; the app line is local wall clock.
    assert by_message["Private beta launch failed: Provider overlay"]["time"] == datetime(
        2026, 11, 20, 9, 34, 56, tzinfo=timezone.utc
    ).timestamp()


def test_lines_without_a_timestamp_are_not_given_an_invented_time(tmp_path):
    log_dir = tmp_path / "logs"
    log_dir.mkdir()
    (log_dir / "core.log").write_text(
        "Traceback (most recent call last):\n"
        "  File \"x.py\", line 1, in <module>\n"
        "provider activation failed | stage=core-restart | reason=timeout\n",
        encoding="utf-8",
    )

    assert diagnostics.read_errors(log_dir, now=NOW) == []


def test_rotation_order_is_the_suffix_not_the_mtime(tmp_path):
    log_dir = tmp_path / "logs"
    log_dir.mkdir()
    for name, seconds in (
        ("errors.log", 60),
        ("errors.log.1", 3600),
        ("errors.log.2", 7200),
    ):
        (log_dir / name).write_text(
            _line(_at(seconds), f"LLM call failed: 500 {name}") + "\n",
            encoding="utf-8",
        )
    # Deliberately make the oldest rotation look freshly touched.
    stamp = time.time() + 10
    os.utime(log_dir / "errors.log.2", (stamp, stamp))

    records = diagnostics.read_errors(log_dir, now=NOW)

    assert [row["message"].rsplit(" ", 1)[-1] for row in records] == [
        "errors.log",
        "errors.log.1",
        "errors.log.2",
    ]


def test_unrelated_backup_names_are_ignored(tmp_path):
    log_dir = tmp_path / "logs"
    log_dir.mkdir()
    (log_dir / "errors.log").write_text("", encoding="utf-8")
    (log_dir / "errors.log.bak").write_text(
        _line(_at(60), "LLM call failed: 401 invalid api key") + "\n",
        encoding="utf-8",
    )
    (log_dir / "core.log.gz").write_bytes(b"\x1f\x8b not really gzip")

    assert diagnostics.read_errors(log_dir, now=NOW) == []


@pytest.mark.skipif(sys.platform == "win32", reason="symlink creation needs a privilege on Windows")
def test_a_symlinked_log_is_not_followed(tmp_path):
    log_dir = tmp_path / "logs"
    log_dir.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_text(
        _line(_at(60), "LLM call failed: 401 invalid api key") + "\n",
        encoding="utf-8",
    )
    (log_dir / "errors.log").symlink_to(outside)

    assert diagnostics.read_errors(log_dir, now=NOW) == []


def test_an_oversized_file_is_read_from_its_tail_only(tmp_path):
    log_dir = tmp_path / "logs"
    log_dir.mkdir()
    path = log_dir / "core.log"
    first = _line(_at(30), "LLM call failed: 500 first-record")
    tail = _line(_at(5), "LLM call failed: 429 last-record")
    filler = "".join(
        _line(_at(6), "started the turn " + "x" * 80) + "\n"
        for _ in range(diagnostics._MAX_TOTAL_LINES)
    )
    path.write_text(
        first + "\n" + filler + "z" * (diagnostics._MAX_FILE_BYTES + 1024) + "\n" + tail + "\n",
        encoding="utf-8",
    )
    assert path.stat().st_size > diagnostics._MAX_FILE_BYTES

    read = diagnostics._read_lines(path)
    records = diagnostics.read_errors(log_dir, now=NOW)

    assert len(read) < 100
    assert [row["message"] for row in records] == ["LLM call failed: 429 last-record"]


def test_a_multi_megabyte_single_line_is_truncated(tmp_path):
    log_dir = tmp_path / "logs"
    log_dir.mkdir()
    (log_dir / "errors.log").write_text(
        _line(_at(5), "LLM call failed: 500 " + "x" * 20_000) + "\n",
        encoding="utf-8",
    )

    record = diagnostics.read_errors(log_dir, now=NOW)[0]

    assert len(record["message"]) <= diagnostics._MAX_MESSAGE_CHARS + 1
    assert record["message"].endswith("…")
    assert record["code"] == "server_error"


@pytest.mark.parametrize(
    ("secret", "fragments"),
    [
        (
            "sk-proj-AbCdEf0123456789GhIjKlMn",
            ("sk-proj", "AbCdEf0123456789"),
        ),
        (
            "Bearer eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjMifQ.c2lnbmF0dXJl+/==",
            ("eyJhbGci", "c2lnbmF0dXJl"),
        ),
        (
            "api_key=4f9a2b7c8d1e6f3a",
            ("4f9a2b7c8d1e6f3a",),
        ),
        (
            "Authorization: Basic dXNlcjpwYXNzd29yZA==",
            ("dXNlcjpwYXNz", "Basic"),
        ),
        (
            "imaps://ivan.petrov@example.com:hunter2@imap.yandex.ru:993",
            ("ivan.petrov", "hunter2", "example.com"),
        ),
        (
            "mail from ivan.petrov@example.ru failed",
            ("ivan.petrov", "example.ru"),
        ),
        (
            "AIzaSyB1234567890abcdefghijklmnopqrstu",
            ("AIzaSyB", "abcdefghijklmnop"),
        ),
        (
            "ghp_0123456789abcdefghijklmnopqrstuvwxyz",
            ("ghp_", "0123456789abcdef"),
        ),
        (
            "token=0123456789abcdef0123456789abcdef",
            ("0123456789abcdef",),
        ),
        (
            "password=hunter2",
            ("hunter2",),
        ),
        (
            "imap_password=abc",
            ("abc",),
        ),
    ],
)
def test_redaction_removes_every_secret_shape(secret, fragments):
    cleaned = diagnostics.redact(f"LLM call failed: {secret}")

    for fragment in fragments:
        assert fragment not in cleaned
    assert "<скрыто>" in cleaned


def test_message_is_redacted_before_it_leaves_the_core(tmp_path):
    log_dir = tmp_path / "logs"
    log_dir.mkdir()
    (log_dir / "errors.log").write_text(
        _line(_at(5), "LLM call failed: 401 invalid api key, sent sk-live-abcdefgh123456")
        + "\n",
        encoding="utf-8",
    )

    record = diagnostics.read_errors(log_dir, now=NOW)[0]

    assert "sk-live" not in record["message"]
    assert "abcdefgh123456" not in record["message"]
    assert "<скрыто>" in record["message"]
    assert record["code"] == "unauthorized"


def test_codes_cover_the_catalog_on_real_failure_texts():
    cases = {
        "OpenAI API error 401: Incorrect API key provided": "unauthorized",
        "403 Forbidden: access denied by the security policy": "forbidden",
        "404 Not Found: no such model 'gpt-9'": "not_found",
        "Error code: 429 - rate limit reached for requests": "rate_limit",
        "HTTP/1.1 503 Service Unavailable": "server_error",
        "Request timed out after 30s": "timeout",
        "[Errno 61] Connection refused": "network",
        "The selected private-beta provider has no app-owned credential": "missing_key",
        "Провайдер opencode-go не имеет сохранённого ключа "
        "(the selected Prism provider has no saved key: add it in Settings)": "missing_key",
        "Keychain write failed: SecItemAdd returned -34018": "keychain",
        "Prism Core did not start within 12 s": "core",
        "PermissionError: [Errno 13] Permission denied: '/tmp/x'": "file_access",
        "Model catalog request failed: models unavailable": "catalog",
    }
    assert {message: diagnostics.classify(message) for message in cases} == cases


@pytest.mark.parametrize(
    "message",
    [
        "uploaded 500 MB in 2 s",
        "processed 4010 rows",
        "version 1.500.2 is installed",
        "wrote 502 bytes to /tmp/out",
        "error code 1234",
        "everything finished normally",
        "model gpt-5 answered in 401 ms",
    ],
)
def test_unknown_or_numeric_text_gets_no_false_code(message):
    assert diagnostics.classify(message) == ""


# ── Journal RPC ─────────────────────────────────────────────────────────────────────────────


def test_rpc_resolves_the_session_id_to_a_chat_title(tmp_path, monkeypatch):
    home = _use_profile(tmp_path, monkeypatch)
    _write_log(
        home,
        [
            _line(_at(30), "LLM call failed: 500 boom", session="stored-1"),
            _line(_at(60), "LLM call failed: 500 other", session="gone-2"),
        ],
    )
    connection = sqlite3.connect(home / "state.db")
    try:
        connection.execute("CREATE TABLE sessions (id TEXT PRIMARY KEY, title TEXT)")
        connection.execute("INSERT INTO sessions VALUES ('stored-1', 'Ремонт кухни')")
        connection.commit()
    finally:
        connection.close()

    payload = _errors(period="all")

    assert payload["count"] == 2
    assert [row["chat"] for row in payload["errors"]] == ["Ремонт кухни", "gone-2"]


def test_rpc_without_a_state_store_keeps_the_session_id(tmp_path, monkeypatch):
    home = _use_profile(tmp_path, monkeypatch)
    _write_log(home, [_line(_at(60), "LLM call failed: 500 boom", session="stored-1")])

    payload = _errors()

    assert payload["errors"][0]["chat"] == "stored-1"
    assert not (home / "state.db").exists()


def test_rpc_refuses_an_unknown_period(tmp_path, monkeypatch):
    _use_profile(tmp_path, monkeypatch)

    answer = server._methods["prism.diagnostics.errors"]("rid", {"period": "month"})

    assert answer["error"]["code"] == 4002


def test_rpc_returns_the_documented_record_shape(tmp_path, monkeypatch):
    home = _use_profile(tmp_path, monkeypatch)
    _write_log(home, [_line(_at(5), "LLM call failed: 429 rate limit")])

    row = _errors()["errors"][0]

    assert set(row) == {"time", "chat", "message", "code"}
    assert isinstance(row["time"], float)
    assert row["code"] == "rate_limit"


def test_rpc_payload_carries_no_secret_from_message_or_chat_title(tmp_path, monkeypatch):
    home = _use_profile(tmp_path, monkeypatch)
    key = "sk-proj-AbCdEf0123456789GhIjKlMn"
    _write_log(
        home,
        [
            _line(
                _at(30),
                f"LLM call failed: 401 invalid api key {key}; "
                "imaps://ivan.petrov@example.com:hunter2@imap.yandex.ru:993",
                session="stored-1",
            )
        ],
    )
    connection = sqlite3.connect(home / "state.db")
    try:
        connection.execute("CREATE TABLE sessions (id TEXT PRIMARY KEY, title TEXT)")
        connection.execute(
            "INSERT INTO sessions VALUES ('stored-1', ?)",
            (f"Чат с ключом {key}",),
        )
        connection.commit()
    finally:
        connection.close()

    payload = _errors()
    dumped = json.dumps(payload, ensure_ascii=False)

    assert key not in dumped
    assert "ivan.petrov" not in dumped
    assert "hunter2" not in dumped
    assert "example.com" not in dumped
    assert "<скрыто>" in dumped
    assert payload["errors"][0]["code"] == "unauthorized"


# ── «Проверить всё» ─────────────────────────────────────────────────────────────────────────


def test_check_passes_when_core_folder_and_key_are_healthy(tmp_path, monkeypatch):
    home = _use_profile(tmp_path, monkeypatch)
    monkeypatch.setattr(server, "_prism_provider_rows", lambda: _provider_rows(True))
    monkeypatch.setattr(server, "_resolve_model", lambda: "")

    payload = _check()

    assert payload["ok"] is True
    assert payload["passed"] == payload["total"] == 3
    assert [item["id"] for item in payload["items"]] == [
        "core",
        "data_folder",
        "provider_key",
    ]
    assert all(item["ok"] for item in payload["items"])
    assert payload["items"][1]["detail"] == str(home)
    assert not (home / ".prism-diagnostics-write-probe").exists()


def test_check_reports_the_missing_provider_key(tmp_path, monkeypatch):
    _use_profile(tmp_path, monkeypatch)
    monkeypatch.setattr(server, "_prism_provider_rows", lambda: _provider_rows(False))
    monkeypatch.setattr(server, "_resolve_model", lambda: "")

    payload = _check()

    assert payload["ok"] is False
    assert payload["passed"] == 2
    key = payload["items"][2]
    assert key["id"] == "provider_key"
    assert key["ok"] is False
    assert "не выбран" in key["detail"]


def test_check_reports_an_authenticated_route_without_its_key(tmp_path, monkeypatch):
    _use_profile(tmp_path, monkeypatch)
    monkeypatch.setattr(server, "_prism_provider_rows", lambda: _provider_rows(True))
    monkeypatch.setattr(server, "_resolve_model", lambda: "")

    payload = _check()

    key = payload["items"][2]
    assert key["ok"] is True
    assert "Prism Test" in key["detail"]
    dumped = json.dumps(payload, ensure_ascii=False)
    assert "••••" not in dumped
    assert "sk-" not in dumped


def test_check_fails_on_a_missing_data_folder(tmp_path):
    payload = diagnostics.build_check_report(tmp_path / "absent", provider="p", authenticated=True)

    folder = next(item for item in payload["items"] if item["id"] == "data_folder")
    assert folder["ok"] is False
    assert "не найдена" in folder["detail"]
    assert payload["ok"] is False


def test_check_reports_a_selected_provider_without_a_key(tmp_path):
    home = tmp_path / "profile"
    home.mkdir()

    payload = diagnostics.build_check_report(
        home, provider="prism-test", provider_label="Prism Test", authenticated=False
    )

    key = next(item for item in payload["items"] if item["id"] == "provider_key")
    assert key["ok"] is False
    assert "нет сохранённого ключа" in key["detail"]
    assert "Prism Test" in key["detail"]
    assert payload["passed"] == 2


@pytest.mark.skipif(
    getattr(os, "geteuid", lambda: 1)() == 0,
    reason="root ignores directory permissions",
)
def test_check_fails_on_a_read_only_data_folder(tmp_path):
    home = tmp_path / "profile"
    home.mkdir()
    home.chmod(0o500)
    try:
        payload = diagnostics.build_check_report(
            home, provider="p", authenticated=True
        )
        leftover = (home / ".prism-diagnostics-write-probe").exists()
    finally:
        home.chmod(0o700)

    folder = next(item for item in payload["items"] if item["id"] == "data_folder")
    assert folder["ok"] is False
    assert "Нет доступа на запись" in folder["detail"]
    assert payload["ok"] is False
    assert leftover is False


def test_check_fails_honestly_when_the_profile_path_is_a_file(tmp_path):
    path = tmp_path / "profile"
    path.write_text("not a folder", encoding="utf-8")

    payload = diagnostics.build_check_report(path, provider="p", authenticated=True)

    folder = next(item for item in payload["items"] if item["id"] == "data_folder")
    assert folder["ok"] is False
    assert "не является папкой" in folder["detail"]
    assert payload["passed"] == 1


def test_rpc_check_without_a_profile_directory_does_not_crash_or_create_it(
    tmp_path, monkeypatch
):
    home = tmp_path / "absent"
    monkeypatch.setattr(server, "_hermes_home", home)
    _reset_cfg_cache()

    payload = _check()

    assert payload["ok"] is False
    assert home.exists() is False
    assert [item["id"] for item in payload["items"]] == [
        "core",
        "data_folder",
        "provider_key",
    ]
    folder = payload["items"][1]
    assert folder["ok"] is False
    assert "не найдена" in folder["detail"]
    assert (home / ".prism-diagnostics-write-probe").exists() is False


def test_check_never_asks_a_model(tmp_path, monkeypatch):
    home = _use_profile(tmp_path, monkeypatch)
    monkeypatch.setattr(server, "_prism_provider_rows", lambda: _provider_rows(True))
    monkeypatch.setattr(server, "_resolve_model", lambda: "")

    def _boom(*_args, **_kwargs):
        raise AssertionError("the diagnostics check must not touch a model catalog")

    monkeypatch.setattr("prism_cli.private_beta_providers.private_beta_direct_model_catalog", _boom)

    payload = _check()

    assert payload["ok"] is True
    assert all("модель" not in item["detail"].lower() for item in payload["items"])
