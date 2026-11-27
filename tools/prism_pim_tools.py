"""Prism tools for Apple Notes, Calendar and Reminders through bounded AppleScript.

All three tools speak to macOS only through ``osascript -e`` with every user
value passed as an argv item (never interpolated into the script and never
through a shell).  Read-only operations run immediately; every write asks the
Prism UI for a one-time confirmation before ``osascript`` is started.

The scripts return a small tabular protocol on stdout: records are separated by
``linefeed`` and fields by the ASCII unit separator (``0x1f``).  Values that can
contain line breaks are flattened inside AppleScript, so parsing never depends on
a locale-specific record format.

Every tool answers with one JSON envelope — ``{"ok": bool, "action": str, ...}``
on success and ``{"ok": false, "action": str, "code": str, "error": str, ...}``
on failure — and no AppleScript runs longer than 45 seconds.

A missing macOS Automation grant is detected before the real script starts: a
five-second probe followed by one eight-second retry that covers a cold app
launch.  An app that answers Apple events answers in milliseconds; two silences
mean the grant is missing, and the answer is
``automation_permission_required`` with the exact settings path, the
``settings_url``, and any app that answered right now as proof that the Prism
process itself is allowed.  The whole diagnosis is bounded at 15 seconds, so a
missing grant is never answered by the old 45-second wait.  A read that does
answer the probe but then exceeds the real 45-second bound is repeated once for
ten seconds; the warm repeat's data is returned instead of a permission answer,
and only two timeouts are reported.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from tools.prism_daily_common import is_macos, require_approval, run_osascript
from tools.registry import registry

_NOTES_APP = "Notes"
_CALENDAR_APP = "Calendar"
_REMINDERS_APP = "Reminders"
#: Only used as proof that this process may send Apple events at all (the
#: contacts tool itself lives in ``tools.prism_contacts_tool``).
_CONTACTS_APP = "Contacts"
# osascript is bounded on purpose: Notes/Calendar can block behind a permission
# sheet or a slow store, and a tool call must never park the agent thread.  The
# bound is generous (45 s) because the first Apple event to an app may sit
# behind the macOS Automation consent dialog while the user finds it.
_OSASCRIPT_TIMEOUT = 45.0
#: A second timeout for the same app inside this window is no longer diagnosed
#: as a pending consent dialog: the user already had a chance to answer it.
_TIMEOUT_REPEAT_WINDOW = 900.0
#: Fast Automation probe.  A granted app answers the smallest Apple event in
#: milliseconds; an app without the Automation grant leaves it parked behind an
#: unanswered consent sheet until the osascript bound expires.  Five seconds is
#: a reliable "no grant" signal for a warm app.
_AUTOMATION_PROBE_TIMEOUT = 5.0
#: One retry for a cold app.  Contacts launched by the first Apple event after
#: login can miss the five-second window while macOS starts it; a single
#: eight-second retry separates that launch from a missing grant without ever
#: falling through to the 45-second script.
_AUTOMATION_RETRY_TIMEOUT = 8.0
#: Hard budget for the first call's permission diagnosis (5 s + 8 s + one
#: 1.5 s proof probe).  The real 45-second script is never started when both
#: probes stay silent.
_AUTOMATION_PROBE_BUDGET = 15.0
#: Bound for the one automatic repeat of a read-only script whose first
#: 45-second bound expired.  A cold Calendar/Contacts store can miss the first
#: bound even though the Automation grant is already given; the repeat starts
#: against a warm app and normally answers in milliseconds.  Only a silent
#: repeat makes the call report ``permission_pending`` — one timeout is never
#: proof that the grant is missing.  Writes are not repeated: a timed-out
#: Apple event may already have been delivered, and a second create would
#: duplicate the note/event.
_AUTOMATIC_RETRY_TIMEOUT = 10.0
#: Bound for one live proof probe used to name the apps that answer right now.
_EVIDENCE_PROBE_TIMEOUT = 1.5
#: Below this a proof probe cannot get an answer; cached proof is used instead.
_MIN_EVIDENCE_TIMEOUT = 0.2
#: Public aliases for the Contacts tool, which shares this probe and retry.
AUTOMATION_PROBE_TIMEOUT = _AUTOMATION_PROBE_TIMEOUT
AUTOMATION_RETRY_TIMEOUT = _AUTOMATION_RETRY_TIMEOUT
AUTOMATION_PROBE_BUDGET = _AUTOMATION_PROBE_BUDGET
AUTOMATIC_RETRY_TIMEOUT = _AUTOMATIC_RETRY_TIMEOUT
EVIDENCE_PROBE_TIMEOUT = _EVIDENCE_PROBE_TIMEOUT
_AUTOMATION_SETTINGS_URL = (
    "x-apple.systempreferences:com.apple.preference.security?Privacy_Automation"
)
#: Public alias for the Contacts tool, which shares the same settings link.
AUTOMATION_SETTINGS_URL = _AUTOMATION_SETTINGS_URL
#: Exact checkbox phrase to show in every missing-Automation answer.
_AUTOMATION_CHECKBOXES = {
    _NOTES_APP: "галку Notes",
    _CALENDAR_APP: "галки Calendar/Reminders",
    _REMINDERS_APP: "галки Calendar/Reminders",
}
#: Apps that already answered an Apple event in this process.  A proven app
#: skips the probe.  A grant revoked later is still caught by the real call,
#: which macOS answers with -1743 instead of a timeout.
_AUTOMATION_PROVEN: set[str] = set()
_PROVEN_LOCK = threading.Lock()
_FIELD = "\x1f"  # ASCII unit separator

#: Folder names Notes gives to deleted notes.  ``every note`` at application
#: level includes the trash, so list/search must skip these records — otherwise
#: a note that was just deleted still looks present (the 0.1.6.13 bug).  Read
#: by name passes the same list to the AppleScript, which drops trashed notes
#: before it counts matches (the 0.1.6.16 bug: match_count=2 for one note).
_TRASH_FOLDER_NAMES = frozenset(
    {
        "recently deleted",
        "недавно удалённые",
        "недавно удаленные",
        "trash",
        "корзина",
        "удалённые",
        "удаленные",
    }
)

#: Notes names its built-in folders in English inside AppleScript even on a
#: Russian Mac (Calendar and Reminders localize their names instead), while the
#: Notes UI shows «Заметки»/«Недавно удалённые».  `folder` carries that display
#: label and `folder_id` the locale-independent machine value automation can
#: branch on.  Custom folders keep their own name and have no system id.
_NOTES_SYSTEM_FOLDER_IDS: dict[str, str] = {
    "notes": "Notes",
    "заметки": "Notes",
    **{name: "RecentlyDeleted" for name in _TRASH_FOLDER_NAMES},
}
_NOTES_SYSTEM_FOLDER_LABELS: dict[str, dict[str, str]] = {
    "Notes": {"ru": "Заметки", "en": "Notes"},
    "RecentlyDeleted": {"ru": "Недавно удалённые", "en": "Recently Deleted"},
}

#: app -> monotonic timestamp of the last osascript timeout.  Guarded because
#: tool calls can run on different threads of one Prism process.
_TIMEOUT_STATE: dict[str, float] = {}
_TIMEOUT_LOCK = threading.Lock()

_NOTES_LIST_LIMIT = 200
_NOTES_SEARCH_LIMIT = 200
_NOTES_LIST_DEFAULT = 20
_NOTES_BODY_LIMIT = 100_000
_NOTES_TITLE_LIMIT = 500
_NOTES_APPEND_LIMIT = 50_000
# A pathological library must not make one tool call scan forever; the newest
# notes are still found after Python sorts this bounded sample.
_NOTES_SCAN_LIMIT = 5_000

_CALENDAR_EVENT_LIMIT = 500
_CALENDAR_EVENT_DEFAULT = 50
_CALENDAR_TITLE_LIMIT = 500
_CALENDAR_NOTES_LIMIT = 10_000
_CALENDAR_LOCATION_LIMIT = 500
_CALENDAR_MAX_RANGE_DAYS = 366

_PERMISSION_INSTRUCTION = {
    _NOTES_APP: (
        "Откройте Системные настройки → Конфиденциальность и безопасность → Автоматизация "
        "и разрешите Prism (или терминалу, из которого он запущен) управлять Notes. "
        "После изменения разрешения повторите запрос."
    ),
    _CALENDAR_APP: (
        "Откройте Системные настройки → Конфиденциальность и безопасность → Автоматизация "
        "и разрешите Prism (или терминалу, из которого он запущен) управлять Календарём. "
        "После изменения разрешения повторите запрос."
    ),
    _REMINDERS_APP: (
        "Откройте Системные настройки → Конфиденциальность и безопасность → Автоматизация "
        "и разрешите Prism (или терминалу, из которого он запущен) управлять Напоминаниями. "
        "После изменения разрешения повторите запрос."
    ),
}

# osascript reports TCC refusals with these Apple event codes regardless of the
# UI language; the localized strings are kept as a fallback for older systems.
_PERMISSION_MARKERS = (
    "-1743",
    "-1744",
    "-10004",
    "not authorized",
    "not permitted",
    "operation not permitted",
    "not allowed to send apple events",
    "user consent",
    "не разрешено",
    "нет доступа",
    "отказано в доступе",
)
_APP_MISSING_MARKERS = (
    "-10814",
    "-10827",
    "-600",
    "-2753",
    "klsnoexecutableerr",
    "application isn’t running",
    "application isn't running",
    "can’t get application",
    "can't get application",
    "no executable",
    "программа не работает",
    "приложение не запущено",
    "не удалось найти приложение",
)

#: Bundle locations checked when macOS reports that an app is unavailable.
#: Calendar.app is the common case: a stale LaunchServices registration points
#: at a copy without its executable, so ``-600`` hides a broken app launch.
_APP_BUNDLES: dict[str, tuple[str, ...]] = {
    _CALENDAR_APP: ("/System/Applications/Calendar.app", "/Applications/Calendar.app"),
    _NOTES_APP: ("/System/Applications/Notes.app", "/Applications/Notes.app"),
    _REMINDERS_APP: ("/System/Applications/Reminders.app", "/Applications/Reminders.app"),
    _CONTACTS_APP: ("/System/Applications/Contacts.app", "/Applications/Contacts.app"),
}

#: LaunchServices bundle identifiers used by the first launch attempt.  The
#: display name is not unique ("Contacts" resolves to ``com.apple.AddressBook``),
#: and ``open -a Contacts`` is exactly what failed on the reported cold start.
_APP_BUNDLE_IDS: dict[str, str] = {
    _NOTES_APP: "com.apple.Notes",
    _CALENDAR_APP: "com.apple.iCal",
    _REMINDERS_APP: "com.apple.reminders",
    _CONTACTS_APP: "com.apple.AddressBook",
}

#: ``open`` returns as soon as LaunchServices accepts the request; the app
#: itself may need several seconds before it answers an Apple event.  One
#: probe with this bound is the "wait up to 8 s" part of a launch attempt.
_APP_LAUNCH_WAIT = 8.0
#: A broken LaunchServices can make ``open`` itself hang; bound it too.
_OPEN_TIMEOUT = 8.0
#: Apps whose launch already succeeded in this process.  A later launch request
#: is answered from here instead of running ``open`` again.
_LAUNCHED_APPS: set[str] = set()
_LAUNCH_LOCK = threading.Lock()


_LSREGISTER_PATH = (
    "/System/Library/Frameworks/CoreServices.framework/Frameworks/"
    "LaunchServices.framework/Support/lsregister"
)

#: LaunchServices codes worth naming in a diagnosis (names from LSConstants.h).
_LAUNCH_SERVICES_CODES: dict[str, int] = {
    "kLSNoExecutableErr": -10827,
    "kLSApplicationNotFoundErr": -10814,
    "kLSIncompatibleSystemVersionErr": -10825,
    "kLSIncompatibleApplicationVersionErr": -10664,
    "kLSNoLaunchPermissionErr": -10826,
    "kLSNotAnApplicationErr": -10811,
    "kLSNoRegistrationInfoErr": -10824,
    "kLSServerCommunicationErr": -10822,
}


class PimToolError(Exception):
    """A PIM failure with a stable machine code and Russian text."""

    def __init__(self, code: str, message: str, **extra: Any) -> None:
        self.code = code
        self.message = message
        self.extra = extra
        super().__init__(message)


def _json_error(action: str, code: str, message: str, **extra: Any) -> str:
    """One error envelope shared by every PIM tool.

    ``ok`` and ``action`` are always present, so a caller can branch on the
    envelope alone instead of knowing which tool produced the failure.
    """
    return json.dumps(
        {"ok": False, "action": action, "code": code, "error": message, **extra},
        ensure_ascii=False,
    )


def _error_from_exception(exc: BaseException, action: str) -> str:
    if isinstance(exc, PimToolError):
        return _json_error(action, exc.code, exc.message, **exc.extra)
    return _json_error(action, "pim_failed", f"Не удалось выполнить действие: {exc}")


def _approval_error(blocked: str, action: str) -> str:
    """Wrap the shared approval refusal into the PIM envelope.

    ``require_approval`` returns its own ``{error, code}`` JSON; without this
    merge a denied write would be the only PIM result missing ``ok``/``action``.
    """
    try:
        data = json.loads(blocked)
    except (TypeError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    payload: dict[str, Any] = {"ok": False, "action": action}
    payload.update({key: value for key, value in data.items() if key not in {"ok", "action"}})
    payload.setdefault("code", "approval_unavailable")
    payload.setdefault("error", "Действие не подтверждено")
    return json.dumps(payload, ensure_ascii=False)


def _permission_message(app: str) -> str:
    return (
        f"Нет доступа к приложению «{app}»: macOS не разрешила автоматизацию. "
        f"{_PERMISSION_INSTRUCTION[app]}"
    )


def _osascript_error_detail(result: subprocess.CompletedProcess[str]) -> str:
    return (result.stderr or result.stdout or "").strip() or f"код {result.returncode}"


def _launch_services_code(detail: str) -> str:
    """Return ``Name (-10827)`` when *detail* names a known LaunchServices code."""
    lowered = detail.casefold()
    for name, code in _LAUNCH_SERVICES_CODES.items():
        if name.casefold() in lowered or str(code) in detail:
            return f"{name} ({code})"
    return ""


def _bundle_executable(bundle: str) -> str:
    return os.path.join(
        bundle, "Contents", "MacOS", os.path.splitext(os.path.basename(bundle))[0]
    )


def _launch_target_label(attempt: dict[str, Any]) -> str:
    if attempt.get("method") == "bundle_id":
        return f"по bundle id {attempt.get('target', '')}"
    return f"по пути {attempt.get('target', '')}"


def _launch_summary(attempts: tuple[dict[str, Any], ...], *, cached: bool) -> str:
    """One sentence about what was tried before ``app_unavailable`` is returned."""
    if cached:
        return (
            "Приложение уже было успешно запущено в этом процессе, но снова не "
            "отвечает на Apple event."
        )
    if not attempts:
        return ""
    parts = []
    for attempt in attempts:
        outcome = "приложение ответило" if attempt.get("answered") else "не удалось"
        parts.append(f"{_launch_target_label(attempt)} — {outcome}")
    return "Попытки запуска: " + "; ".join(parts) + "."


def app_launch_diagnosis(
    app: str,
    detail: str,
    *,
    launch_attempts: tuple[dict[str, Any], ...] | list[dict[str, Any]] = (),
    launch_cached: bool = False,
) -> dict[str, Any]:
    """Explain why macOS could not start *app* and how to repair it.

    ``-600`` (application isn't running) means the Apple event could not be
    delivered because the app did not launch.  That is not a TCC refusal, so a
    permission instruction would send the user to the wrong settings pane.
    The bundle and its executable are checked on disk; a LaunchServices code
    is quoted only when macOS actually reported one.

    ``launch_attempts`` is the record of the two bounded ``open`` attempts, so
    the answer shows that the app was not merely reported missing: Prism tried
    the bundle id first and the bundle path second.  The lsregister command is
    only ever *named* in the hint; Prism never runs it.
    """
    attempts = tuple(launch_attempts)
    candidates = _APP_BUNDLES.get(app, ())
    bundle = next((path for path in candidates if os.path.isdir(path)), "")
    checked = bundle or (candidates[0] if candidates else "")
    executable = _bundle_executable(checked) if checked else ""
    present = bool(executable) and os.path.isfile(executable)
    runnable = present and os.access(executable, os.X_OK)
    code = _launch_services_code(detail)

    if code:
        cause = f"LaunchServices вернул {code}"
    elif "-600" in detail:
        cause = "macOS сообщает «Программа не работает» (-600)"
    else:
        cause = "система не смогла его открыть"

    if not bundle:
        state = (
            f"Файл приложения не найден по путям: {', '.join(candidates)}."
            if candidates
            else "Путь приложения неизвестен."
        )
    elif not runnable:
        state = f"В «{bundle}» отсутствует исполняемый файл «{executable}»."
    else:
        state = (
            f"Файл приложения на месте ({bundle}), исполняемый файл есть, "
            "поэтому вероятен сбой регистрации в LaunchServices."
        )
    diagnosis = f"Приложение «{app}» не запускается: {cause}. {state}"

    if not bundle:
        hint = (
            f"Приложение «{app}» отсутствует на диске. Восстановите его обновлением "
            "macOS или из резервной копии, затем откройте вручную и повторите запрос."
        )
    elif not runnable:
        hint = (
            f"В приложении «{app}» нет исполняемого файла — оно повреждено. "
            "Восстановите его обновлением macOS или из резервной копии."
        )
    else:
        bundle_id = _APP_BUNDLE_IDS.get(app)
        reopen = f"open -b {bundle_id}" if bundle_id else f"open -a {app}"
        hint = (
            "Перерегистрируйте приложение в LaunchServices (это команда-подсказка, "
            "Prism сам её не выполняет): "
            f"«{_LSREGISTER_PATH} -f {bundle}», затем откройте его вручную "
            f"({reopen}) и повторите запрос. Если не помогает — перезагрузите Mac."
        )

    return {
        "app": app,
        "app_path": bundle,
        "executable_path": executable,
        "executable_present": present,
        "executable_runnable": runnable,
        "launch_services_code": code,
        "launch_summary": _launch_summary(attempts, cached=launch_cached),
        "launch_attempts": list(attempts),
        "launch_attempt_count": len(attempts),
        "launch_cached": launch_cached,
        "diagnosis": diagnosis,
        "hint": hint,
    }


#: Backwards-compatible private name for older call sites.
_app_launch_diagnosis = app_launch_diagnosis


def app_unavailable_message(diagnosis: dict[str, Any]) -> str:
    """Join the diagnosis, the launch record and the repair hint."""
    parts = [str(diagnosis.get("diagnosis") or "")]
    summary = str(diagnosis.get("launch_summary") or "")
    if summary:
        parts.append(summary)
    parts.append(str(diagnosis.get("hint") or ""))
    return " ".join(part for part in parts if part)


def _automation_instruction(app: str) -> str:
    """Exact path to the Automation checkbox that is missing for *app*."""
    checkbox = _AUTOMATION_CHECKBOXES.get(app, app)
    return (
        "Системные настройки → Конфиденциальность → Автоматизация → Prism → "
        f"{checkbox}. "
        "В macOS 13 и новее раздел называется «Конфиденциальность и безопасность». "
        "Включите и сразу повторите запрос — изменение применяется без "
        "дополнительных действий."
    )


def _timeout_error(app: str, *, retried: bool = True) -> PimToolError:
    """Diagnose the timeout(s) that happened for *app*.

    For reads ``_run`` already repeated the script once with a short bound, so
    two timeouts happened before this diagnosis.  For a write there was exactly
    one timeout and no repeat (the Apple event may already have been applied).
    The first silence is almost always macOS waiting for the user to answer the
    Automation consent sheet (which can open behind other windows), so it is
    reported as ``permission_pending`` with a retry instruction.  A repeated
    silence inside the window means the consent sheet was already answered and
    the Apple event itself is stuck — that keeps the distinct
    ``osascript_timeout`` code so the two causes are not conflated.  Both name
    the settings path first; a restart is offered only after the checkbox has
    been verified as enabled.
    """
    now = time.monotonic()
    with _TIMEOUT_LOCK:
        previous = _TIMEOUT_STATE.get(app)
        first_silence = previous is None or (now - previous) > _TIMEOUT_REPEAT_WINDOW
        _TIMEOUT_STATE[app] = now
    seconds = int(_OSASCRIPT_TIMEOUT)

    if first_silence:
        if retried:
            cause = (
                f"osascript не ответил за {seconds} с, и автоматический повтор за "
                f"{_AUTOMATIC_RETRY_TIMEOUT:g} с тоже не ответил."
            )
        else:
            cause = (
                f"osascript не ответил за {seconds} с. Запись не повторялась автоматически: "
                "Apple event мог уже примениться, и повтор создал бы дубль."
            )
        return PimToolError(
            "permission_pending",
            (
                f"{cause} Похоже, macOS ждёт подтверждения Автоматизации для приложения "
                f"«{app}»: диалог разрешения мог открыться позади других окон. "
                f"{_PERMISSION_INSTRUCTION[app]} Затем нажмите «Повторить» в Prism."
            ),
            app=app,
            instruction=_PERMISSION_INSTRUCTION[app],
            settings_url=_AUTOMATION_SETTINGS_URL,
            restart_required=False,
            hint=(
                f"Проверьте, не висит ли диалог «Prism хочет управлять приложением «{app}»», "
                "разрешите доступ в разделе «Автоматизация» и нажмите «Повторить» в Prism. "
                "Повторный запрос после разрешения обычно завершается за секунды."
            ),
            retry=True,
            retry_label="Повторить",
            retryable=True,
            timeout_seconds=seconds,
            diagnosis="permission_dialog_pending",
        )
    return PimToolError(
        "osascript_timeout",
        (
            f"osascript не ответил за {seconds} с повторно. Если галка Automation для «{app}» "
            "не включена, macOS так и будет держать Apple event: включите её в "
            "«Системные настройки → Конфиденциальность → Автоматизация → Prism». "
            "Если галка уже стоит, значит завис Apple Event приложения «{app}»: сузьте запрос "
            "(меньше событий/заметок) или перезапустите приложение и повторите."
        ),
        app=app,
        instruction=_PERMISSION_INSTRUCTION[app],
        settings_url=_AUTOMATION_SETTINGS_URL,
        restart_required=False,
        hint=(
            f"Сначала проверьте галку Automation для «{app}» — пока она выключена, "
            "перезапуск приложения не поможет. Если галка включена, перезапустите «{app}»: "
            "зависший Apple Event переживает перезапуск клиента."
        ),
        retry=True,
        retry_label="Повторить",
        retryable=True,
        timeout_seconds=seconds,
        diagnosis="apple_event_hung",
    )


@dataclass(frozen=True)
class AutomationProbe:
    """Outcome of the bounded two-attempt Automation probe.

    ``answered`` is the only state that proves the grant.  ``refused`` means
    macOS answered with a TCC code (-1743/…); both silences leave it False.
    ``planned_seconds`` is the sum of the bounds that were actually allowed,
    so the caller can keep a live proof probe inside the first-call budget.
    """

    answered: bool
    refused: bool
    detail: str
    attempts: int
    planned_seconds: float


def automation_probe_script(app: str) -> list[str]:
    """The smallest Apple event that needs the Automation grant for *app*."""
    return ["on run argv", f'tell application "{app}" to return name', "end run"]


@dataclass(frozen=True)
class AppLaunch:
    """Outcome of the bounded ``open`` recovery for one app.

    ``cached`` means the app was already launched successfully in this process
    and ``open`` was not run again.  ``attempts`` records every attempt in
    order: bundle id first, bundle path second.
    """

    launched: bool
    cached: bool
    attempts: tuple[dict[str, Any], ...] = ()


def app_launch_path(app: str) -> str:
    """The bundle path used for the second launch attempt."""
    candidates = _APP_BUNDLES.get(app, ())
    if not candidates:
        return ""
    return next((path for path in candidates if os.path.isdir(path)), candidates[0])


def run_open(arguments: list[str], *, timeout: float = _OPEN_TIMEOUT) -> subprocess.CompletedProcess[str]:
    """Run ``open`` without a shell; values are argv items, never interpolated."""
    return subprocess.run(
        ["open", *arguments],
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def _wait_for_app(app: str, timeout: float) -> bool:
    """Wait up to *timeout* for *app* to answer the smallest Apple event."""
    try:
        result = run_osascript(automation_probe_script(app), [], timeout=timeout)
    except (subprocess.TimeoutExpired, OSError):
        return False
    if result.returncode == 0:
        mark_automation_proven(app)
        return True
    return False


def _attempt_launch(
    app: str, arguments: list[str], *, method: str, target: str
) -> dict[str, Any]:
    """One bounded ``open`` followed by one readiness probe.

    ``open`` only asks LaunchServices to start the app; the probe is what
    proves the app is usable, so a successful ``open`` with a silent app is
    still a failed attempt.
    """
    started = time.monotonic()
    attempt: dict[str, Any] = {
        "method": method,
        "target": target,
        "command": ["open", *arguments],
        "returncode": None,
        "error": "",
        "answered": False,
        "waited_seconds": 0.0,
        "wait_timeout_seconds": _APP_LAUNCH_WAIT,
    }
    try:
        result = run_open(arguments)
    except subprocess.TimeoutExpired:
        attempt["error"] = f"open не ответил за {_OPEN_TIMEOUT:g} с"
        attempt["waited_seconds"] = round(time.monotonic() - started, 3)
        return attempt
    except OSError as exc:
        attempt["error"] = f"Не удалось запустить open: {exc}"[:300]
        attempt["waited_seconds"] = round(time.monotonic() - started, 3)
        return attempt

    attempt["returncode"] = result.returncode
    attempt["error"] = (result.stderr or result.stdout or "").strip()[:300]
    if result.returncode == 0:
        attempt["answered"] = _wait_for_app(app, _APP_LAUNCH_WAIT)
        if not attempt["answered"] and not attempt["error"]:
            attempt["error"] = f"приложение не ответило за {_APP_LAUNCH_WAIT:g} с"
    attempt["waited_seconds"] = round(time.monotonic() - started, 3)
    return attempt


def ensure_app_launched(app: str) -> AppLaunch:
    """Launch *app* by bundle id, then by bundle path, at most twice.

    The reported cold start failed because ``open -a Contacts`` could not
    resolve the display name while ``osascript`` returned -600.  The bundle id
    (``com.apple.AddressBook``) and the absolute bundle path are independent
    LaunchServices lookups, so the app gets two real chances.  A successful
    launch is cached for the process; a later request does not run ``open``
    again.
    """
    with _LAUNCH_LOCK:
        if app in _LAUNCHED_APPS:
            return AppLaunch(True, True, ())

    attempts: list[dict[str, Any]] = []
    bundle_id = _APP_BUNDLE_IDS.get(app)
    if bundle_id:
        attempts.append(
            _attempt_launch(app, ["-b", bundle_id], method="bundle_id", target=bundle_id)
        )
        if attempts[-1]["answered"]:
            with _LAUNCH_LOCK:
                _LAUNCHED_APPS.add(app)
            return AppLaunch(True, False, tuple(attempts))

    path = app_launch_path(app)
    if path:
        attempts.append(_attempt_launch(app, [path], method="path", target=path))
        if attempts[-1]["answered"]:
            with _LAUNCH_LOCK:
                _LAUNCHED_APPS.add(app)
            return AppLaunch(True, False, tuple(attempts))

    return AppLaunch(False, False, tuple(attempts))


def mark_automation_proven(app: str) -> None:
    with _PROVEN_LOCK:
        _AUTOMATION_PROVEN.add(app)


def automation_is_proven(app: str) -> bool:
    with _PROVEN_LOCK:
        return app in _AUTOMATION_PROVEN


def automation_proven_apps(exclude: str = "") -> list[str]:
    """Apps that already answered an Apple event in this process."""
    with _PROVEN_LOCK:
        return [
            app
            for app in (_NOTES_APP, _CONTACTS_APP)
            if app != exclude and app in _AUTOMATION_PROVEN
        ]


def probe_automation(
    app: str,
    *,
    first_timeout: float = _AUTOMATION_PROBE_TIMEOUT,
    retry_timeout: float = _AUTOMATION_RETRY_TIMEOUT,
) -> AutomationProbe:
    """Probe *app* twice: a fast grant check and one cold-start retry.

    A granted app answers the smallest Apple event in milliseconds.  A cold
    app (Contacts right after login) may miss a five-second window while macOS
    starts it, so the silence gets exactly one retry with a longer bound
    instead of falling through to the 45-second script.  A second silence is
    the missing-grant answer; the caller reports it immediately.
    """
    planned = 0.0
    for attempt, timeout in enumerate((first_timeout, retry_timeout), start=1):
        planned += timeout
        try:
            result = run_osascript(automation_probe_script(app), [], timeout=timeout)
        except subprocess.TimeoutExpired:
            if attempt == 1:
                continue
            return AutomationProbe(False, False, "", attempt, planned)
        except FileNotFoundError:
            raise PimToolError("osascript_missing", "В системе не найден osascript") from None
        except OSError as exc:
            raise PimToolError("osascript_failed", f"Не удалось запустить osascript: {exc}") from None

        detail = "" if result.returncode == 0 else _osascript_error_detail(result)
        if result.returncode == 0:
            mark_automation_proven(app)
            return AutomationProbe(True, False, detail, attempt, planned)
        refused = any(marker in detail.lower() for marker in _PERMISSION_MARKERS)
        return AutomationProbe(False, refused, detail, attempt, planned)
    return AutomationProbe(False, False, "", 2, planned)  # pragma: no cover


def _probe_answers(app: str, timeout: float) -> bool:
    """True only when *app* actually answered an Apple event within *timeout*."""
    try:
        result = run_osascript(automation_probe_script(app), [], timeout=timeout)
    except (subprocess.TimeoutExpired, OSError):
        return False
    if result.returncode == 0:
        mark_automation_proven(app)
        return True
    return False


def remaining_evidence_timeout(planned_seconds: float) -> float:
    """Bound for a live proof probe that keeps the first call under budget."""
    return max(0.0, min(_EVIDENCE_PROBE_TIMEOUT, _AUTOMATION_PROBE_BUDGET - planned_seconds))


def working_apps_evidence(
    exclude: str, *, limit: int = 2, timeout: float = _EVIDENCE_PROBE_TIMEOUT
) -> list[str]:
    """Apps that answer Apple events right now — proof the client is allowed.

    Lists only apps that really answered: an in-process success or a short live
    probe.  A timeout or a refusal is never reported as working.  ``limit``
    keeps the proof probes inside the first-call budget: a missing grant gets
    one probe (5 + 8 + 1.5 = 14.5 s), an immediate refusal can afford two.
    """
    found = automation_proven_apps(exclude)
    attempts = 0
    for app in (_NOTES_APP, _CONTACTS_APP):
        if len(found) >= limit or attempts >= limit:
            break
        if app == exclude or app in found:
            continue
        attempts += 1
        if _probe_answers(app, timeout):
            found.append(app)
    return found[:limit]


def automation_evidence(app: str, planned_seconds: float) -> list[str]:
    """One live proof probe if the first-call budget still allows it.

    After two silent probes only ~2 s of the 15-second budget remain; one
    1.5-second probe fits, while probing a second app would exceed it.  Cached
    proof is used when even that window is gone.
    """
    timeout = remaining_evidence_timeout(planned_seconds)
    if timeout < _MIN_EVIDENCE_TIMEOUT:
        return automation_proven_apps(app)[:1]
    return working_apps_evidence(app, limit=1, timeout=timeout)


def _automation_permission_error(
    app: str, *, working_apps: list[str], detail: str = "", refused: bool = False
) -> PimToolError:
    """Typed "no Automation grant" answer with the settings path and proof.

    ``refused`` is used when macOS answered -1743 directly; otherwise the
    Apple event went silent through both probes.  ``working_apps`` is the
    evidence that the Prism process itself may send Apple events, so the
    problem is this one checkbox, not a broken client.  No restart is advised:
    a restart cannot grant the permission that was never given.
    """
    instruction = _automation_instruction(app)
    if refused:
        cause = "macOS отказала в Apple event: разрешение Automation для этого приложения не выдано."
    else:
        cause = (
            f"Apple event не ответил ни за {_AUTOMATION_PROBE_TIMEOUT:g} с, ни за повторные "
            f"{_AUTOMATION_RETRY_TIMEOUT:g} с — macOS держит его за невыданным разрешением Automation."
        )
    if working_apps:
        if len(working_apps) == 1:
            joined, verb = working_apps[0], "отвечает"
        else:
            joined = ", ".join(working_apps[:-1]) + " и " + working_apps[-1]
            verb = "отвечают"
        proof = (
            f"При этом {joined} {verb} на Apple event, значит Prism "
            "разрешено управлять другими приложениями и дело именно в разрешении "
            f"для «{app}»."
        )
    elif refused:
        proof = "Другие приложения проверить не удалось, но macOS прямо отказала в Apple event."
    else:
        proof = (
            "Другие приложения сейчас не ответили, поэтому проверьте галку Automation "
            f"для «{app}» — это самый вероятный источник тишины."
        )
    message = f"{cause} {proof} {instruction}"
    return PimToolError(
        "automation_permission_required",
        message,
        app=app,
        instruction=instruction,
        settings_url=_AUTOMATION_SETTINGS_URL,
        working_apps=working_apps,
        proof=proof,
        hint=(
            f"Включите {_AUTOMATION_CHECKBOXES.get(app, app)} для Prism в разделе "
            "«Автоматизация» и повторите запрос — этого достаточно, дополнительных "
            "действий не требуется."
        ),
        diagnosis="automation_permission_missing",
        detail=(detail or "")[:500],
        retry=True,
        retry_label="Повторить",
        retryable=True,
        restart_required=False,
        probe_timeout_seconds=_AUTOMATION_PROBE_TIMEOUT,
        retry_timeout_seconds=_AUTOMATION_RETRY_TIMEOUT,
        probe_budget_seconds=_AUTOMATION_PROBE_BUDGET,
    )


def _ensure_automation(app: str) -> None:
    """Fail fast when *app* probably has no Automation grant.

    The fast probe and its one cold-start retry own the permission diagnosis:
    two silences return ``automation_permission_required`` in at most 14.5 s
    instead of waiting 45 s for the real script.  A refusal is the same typed
    answer immediately.  A non-permission probe error (missing/damaged app)
    returns normally so the real script keeps its own diagnosis.
    """
    if automation_is_proven(app):
        return
    outcome = probe_automation(app)
    if outcome.answered:
        return
    if outcome.refused:
        raise _automation_permission_error(
            app,
            working_apps=working_apps_evidence(app),
            detail=outcome.detail,
            refused=True,
        )
    if outcome.detail:
        # A non-permission probe error (missing/damaged app) is not a grant
        # answer; the real script keeps its own diagnosis.
        return
    working = automation_evidence(app, outcome.planned_seconds)
    raise _automation_permission_error(app, working_apps=working)


def _app_unavailable_error(app: str, detail: str, launch: AppLaunch) -> PimToolError:
    """Build the terminal app-launch error with the two-attempt record."""
    diagnosis = app_launch_diagnosis(
        app,
        detail,
        launch_attempts=launch.attempts,
        launch_cached=launch.cached,
    )
    code = "calendar_app_unavailable" if app == _CALENDAR_APP else "app_unavailable"
    return PimToolError(
        code,
        app_unavailable_message(diagnosis),
        detail=detail[:500],
        **diagnosis,
    )


def _run_once(script: list[str], arguments: list[str], *, timeout: float) -> subprocess.CompletedProcess[str]:
    """One bounded ``osascript`` run with the shared missing/failed mapping.

    ``TimeoutExpired`` is deliberately not mapped here: the caller decides
    whether the bound deserves the automatic repeat or the permission
    diagnosis.
    """
    try:
        return run_osascript(script, arguments, timeout=timeout)
    except FileNotFoundError:
        raise PimToolError("osascript_missing", "В системе не найден osascript") from None
    except OSError as exc:
        raise PimToolError("osascript_failed", f"Не удалось запустить osascript: {exc}") from None


def _run(
    script: list[str], arguments: list[str], *, app: str, retry_on_timeout: bool = True
) -> str:
    """Run one AppleScript and return stdout; map every failure to a PIM error.

    A launch failure (-600/-10827/-2753) gets one bounded recovery: ``open``
    by bundle id, then by bundle path, each followed by an eight-second
    readiness probe.  When either launch answers, the real script is retried
    once; only two real failures return ``app_unavailable``.

    A read-only script that exceeds the 45-second bound is repeated once with
    ``_AUTOMATIC_RETRY_TIMEOUT`` (10 s): the first call after a cold app launch
    can miss the long bound and answer instantly on the warm repeat.  A
    successful repeat is cached as proof of the grant and its data is
    returned.  Only two timeouts reach ``_timeout_error``.  Writes pass
    ``retry_on_timeout=False`` because the timed-out Apple event may already
    have been applied.
    """
    if not is_macos():
        raise PimToolError("platform_unsupported", "Инструмент доступен только в macOS")
    # First use of an app in this process: the fast probe plus one cold-start
    # retry tells a missing Automation grant apart from a slow store before the
    # real script can sit behind the 45-second bound.
    if not automation_is_proven(app):
        _ensure_automation(app)

    launch = AppLaunch(False, False, ())
    for attempt in (1, 2):
        try:
            result = _run_once(script, arguments, timeout=_OSASCRIPT_TIMEOUT)
        except subprocess.TimeoutExpired:
            if not retry_on_timeout:
                raise _timeout_error(app, retried=False) from None
            try:
                result = _run_once(script, arguments, timeout=_AUTOMATIC_RETRY_TIMEOUT)
            except subprocess.TimeoutExpired:
                raise _timeout_error(app) from None
            # The warm repeat answered: the grant is proven and the data is
            # real, so cache it and return it instead of a permission answer.
            mark_automation_proven(app)

        # Any response (even an error) means the consent sheet is not blocking
        # the app any more; the next timeout deserves a fresh diagnosis.
        with _TIMEOUT_LOCK:
            _TIMEOUT_STATE.pop(app, None)
        detail = "" if result.returncode == 0 else _osascript_error_detail(result)
        if not any(marker in detail.lower() for marker in _PERMISSION_MARKERS):
            # A refusal is the one answer that does not prove the grant exists.
            mark_automation_proven(app)

        if result.returncode == 0:
            return result.stdout or ""

        lowered = detail.lower()
        if any(marker in lowered for marker in _PERMISSION_MARKERS):
            raise PimToolError(
                "permission_denied",
                _permission_message(app),
                app=app,
                instruction=_PERMISSION_INSTRUCTION[app],
                settings_url=_AUTOMATION_SETTINGS_URL,
                restart_required=False,
                detail=detail[:500],
            )
        if any(marker in lowered for marker in _APP_MISSING_MARKERS):
            if attempt == 1:
                # Try the bundle id and then the bundle path before giving up.
                launch = ensure_app_launched(app)
                if launch.launched:
                    continue
            raise _app_unavailable_error(app, detail, launch)
        raise PimToolError(
            "osascript_failed",
            f"AppleScript завершился с ошибкой: {detail[:500]}",
            app=app,
            detail=detail[:500],
        )
    raise PimToolError(  # pragma: no cover - the loop always returns or raises
        "osascript_failed",
        "AppleScript завершился без ответа",
        app=app,
    )


def _parse_records(output: str) -> list[list[str]]:
    """Split the linefeed/unit-separator table into field lists.

    Only ``\\n`` is a record boundary; ``str.splitlines`` would also split on
    unusual separators that can legally occur inside a note title.
    """
    records: list[list[str]] = []
    for line in output.replace("\r\n", "\n").split("\n"):
        if not line.strip():
            continue
        records.append(line.split(_FIELD))
    return records


def _status_record(output: str) -> list[str]:
    raw = output.rstrip("\r\n")
    return raw.split(_FIELD) if raw else []


def _script_error(record: list[str], app: str) -> PimToolError:
    """Turn an ``ERR`` protocol record into a typed error."""
    code = record[1] if len(record) > 1 else "script_failed"
    payload = record[2:] if len(record) > 2 else []
    if code == "permission_denied":
        return PimToolError(
            "permission_denied",
            _permission_message(app),
            app=app,
            instruction=_PERMISSION_INSTRUCTION[app],
            settings_url=_AUTOMATION_SETTINGS_URL,
            restart_required=False,
        )
    if code == "note_not_found":
        return PimToolError("note_not_found", "Заметка не найдена", app=app)
    if code == "folder_not_found":
        return PimToolError(
            "folder_not_found",
            "Папка Notes не найдена",
            app=app,
            available_folders=[name for name in payload if name],
        )
    if code == "calendar_not_found":
        return PimToolError(
            "calendar_not_found",
            "Календарь не найден",
            app=app,
            available_calendars=[name for name in payload if name],
        )
    if code == "calendar_read_only":
        return PimToolError(
            "calendar_read_only",
            f"Календарь «{payload[0] if payload else ''}» доступен только для чтения",
            app=app,
        )
    if code == "list_not_found":
        return PimToolError(
            "reminder_list_not_found",
            "Список напоминаний не найден",
            app=app,
            available_lists=[name for name in payload if name],
        )
    if code == "reminder_not_found":
        return PimToolError("reminder_not_found", "Напоминание не найдено", app=app)
    if code == "calendar_event_not_found":
        return PimToolError("calendar_event_not_found", "Событие не найдено", app=app)
    return PimToolError("script_failed", f"AppleScript вернул ошибку: {code}", app=app)


def _limit(value: Any, *, default: int, maximum: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(1, min(number, maximum))


# ── Notes AppleScript ────────────────────────────────────────────────────────

_NOTES_LIST_SCRIPT = [
    "on run argv",
    "set maxCount to (item 1 of argv) as integer",
    "set d to character id 31",
    "set out to \"\"",
    "set i to 0",
    "tell application \"Notes\"",
    "repeat with n in every note",
    "if i ≥ maxCount then exit repeat",
    "set folderName to \"\"",
    "try",
    "set theContainer to container of n",
    "set folderName to (name of theContainer) as text",
    "end try",
    "set out to out & (id of n) & d & (name of n) & d & ((modification date of n) as «class isot» as string) & d & folderName & linefeed",
    "set i to i + 1",
    "end repeat",
    "end tell",
    "return out",
    "end run",
]

_NOTES_SEARCH_SCRIPT = [
    "on run argv",
    "set q to item 1 of argv",
    "set maxCount to (item 2 of argv) as integer",
    "set d to character id 31",
    "set out to \"\"",
    "set i to 0",
    "tell application \"Notes\"",
    "set hits to every note whose body contains q",
    "repeat with n in hits",
    "if i ≥ maxCount then exit repeat",
    "set folderName to \"\"",
    "try",
    "set theContainer to container of n",
    "set folderName to (name of theContainer) as text",
    "end try",
    "set snippetText to \"\"",
    "try",
    "set snippetText to my snippet(plaintext of n, q, 240)",
    "end try",
    "set out to out & (id of n) & d & (name of n) & d & ((modification date of n) as «class isot» as string) & d & folderName & d & snippetText & linefeed",
    "set i to i + 1",
    "end repeat",
    "end tell",
    "return out",
    "end run",
    "on snippet(t, q, maxLen)",
    "if (length of t) is 0 then return \"\"",
    "if (length of t) ≤ maxLen then return my oneLine(t)",
    "set pos to 0",
    "ignoring case",
    "set pos to offset of q in t",
    "end ignoring",
    "if pos is 0 then return my oneLine(text 1 thru maxLen of t)",
    "set startPos to pos - 60",
    "if startPos < 1 then set startPos to 1",
    "set endPos to startPos + maxLen",
    "if endPos > (length of t) then set endPos to (length of t)",
    "return my oneLine(text startPos thru endPos of t)",
    "end snippet",
    "on oneLine(t)",
    "set saved to AppleScript's text item delimiters",
    "set AppleScript's text item delimiters to {linefeed, return}",
    "set parts to text items of t",
    "set AppleScript's text item delimiters to \" \"",
    "set flat to parts as text",
    "set AppleScript's text item delimiters to saved",
    "return flat",
    "end oneLine",
]

# AppleScript property names are case-insensitive, so a local variable called
# ``plainText`` (or ``htmlText``) collides with Notes' ``plaintext`` property:
# inside ``tell application "Notes"`` the compiler turns ``set plainText to ""``
# into a write to the note property and Notes refuses with -10006.  The plain
# and HTML payloads therefore live in variables named ``thePlain``/``theHtml``,
# initialised before the ``tell`` block so they can never resolve to app terms.
_NOTES_READ_BY_ID_SCRIPT = [
    "on run argv",
    "set theId to item 1 of argv",
    "set d to character id 31",
    "set thePlain to \"\"",
    "set theHtml to \"\"",
    "tell application \"Notes\"",
    "try",
    "set n to note id theId",
    "on error",
    "return \"ERR\" & d & \"note_not_found\"",
    "end try",
    "set folderName to \"\"",
    "try",
    "set theContainer to container of n",
    "set folderName to (name of theContainer) as text",
    "end try",
    "try",
    "set thePlain to plaintext of n",
    "end try",
    "try",
    "set theHtml to body of n",
    "end try",
    "return \"OK\" & d & (id of n) & d & (name of n) & d & ((modification date of n) as «class isot» as string) & d & folderName & d & \"exact\" & d & \"1\" & d & thePlain & d & theHtml",
    "end tell",
    "end run",
]

_NOTES_READ_BY_NAME_SCRIPT = [
    "on run argv",
    "set theName to item 1 of argv",
    "set d to character id 31",
    "set thePlain to \"\"",
    "set theHtml to \"\"",
    "set trashNames to {}",
    "if (count of argv) > 1 then set trashNames to items 2 thru -1 of argv",
    "tell application \"Notes\"",
    "set matches to {}",
    "set matchType to \"exact\"",
    "set candidates to every note whose name is theName",
    "repeat with candidate in candidates",
    "set theNote to contents of candidate",
    "set folderName to \"\"",
    "try",
    "set theContainer to container of theNote",
    "set folderName to (name of theContainer) as text",
    "end try",
    "if not my isTrashFolder(folderName, trashNames) then set end of matches to theNote",
    "end repeat",
    "if (count of matches) is 0 then",
    "set matchType to \"partial\"",
    "set candidates to every note whose name contains theName",
    "repeat with candidate in candidates",
    "set theNote to contents of candidate",
    "set folderName to \"\"",
    "try",
    "set theContainer to container of theNote",
    "set folderName to (name of theContainer) as text",
    "end try",
    "if not my isTrashFolder(folderName, trashNames) then set end of matches to theNote",
    "end repeat",
    "end if",
    "if (count of matches) is 0 then return \"ERR\" & d & \"note_not_found\"",
    "set n to item 1 of matches",
    "repeat with candidate in matches",
    "if (modification date of candidate) > (modification date of n) then set n to candidate",
    "end repeat",
    "set folderName to \"\"",
    "try",
    "set theContainer to container of n",
    "set folderName to (name of theContainer) as text",
    "end try",
    "try",
    "set thePlain to plaintext of n",
    "end try",
    "try",
    "set theHtml to body of n",
    "end try",
    "return \"OK\" & d & (id of n) & d & (name of n) & d & ((modification date of n) as «class isot» as string) & d & folderName & d & matchType & d & ((count of matches) as text) & d & thePlain & d & theHtml",
    "end tell",
    "end run",
    "on isTrashFolder(theFolder, theTrashNames)",
    "repeat with i from 1 to (count of theTrashNames)",
    "if theFolder is item i of theTrashNames then return true",
    "end repeat",
    "return false",
    "end isTrashFolder",
]

_NOTES_RESOLVE_SCRIPT = [
    "on run argv",
    "set theName to item 1 of argv",
    "tell application \"Notes\"",
    "set matches to every note whose name is theName",
    "if (count of matches) is 0 then set matches to every note whose name contains theName",
    "if (count of matches) is 0 then return \"ERR\"",
    "set n to item 1 of matches",
    "repeat with candidate in matches",
    "if (modification date of candidate) > (modification date of n) then set n to candidate",
    "end repeat",
    "return id of n",
    "end tell",
    "end run",
]

_NOTES_CREATE_SCRIPT = [
    "on run argv",
    "set noteTitle to item 1 of argv",
    "set noteBody to item 2 of argv",
    "set folderName to item 3 of argv",
    "set d to character id 31",
    "tell application \"Notes\"",
    "if folderName is \"\" then",
    "set targetFolder to default folder of default account",
    "else",
    "set targetFolder to missing value",
    "repeat with f in every folder",
    "if name of f is folderName then",
    "set targetFolder to f",
    "exit repeat",
    "end if",
    "end repeat",
    "if targetFolder is missing value then",
    "set names to \"\"",
    "repeat with f in every folder",
    "set names to names & (name of f) & d",
    "end repeat",
    "return \"ERR\" & d & \"folder_not_found\" & d & names",
    "end if",
    "end if",
    "set newNote to make new note at targetFolder with properties {name:noteTitle, body:noteBody}",
    "set folderLabel to \"\"",
    "try",
    "set theContainer to container of newNote",
    "set folderLabel to (name of theContainer) as text",
    "end try",
    "return \"OK\" & d & (id of newNote) & d & (name of newNote) & d & ((modification date of newNote) as «class isot» as string) & d & folderLabel",
    "end tell",
    "end run",
]

_NOTES_APPEND_SCRIPT = [
    "on run argv",
    "set theId to item 1 of argv",
    "set extraBody to item 2 of argv",
    "set d to character id 31",
    "tell application \"Notes\"",
    "try",
    "set n to note id theId",
    "on error",
    "return \"ERR\" & d & \"note_not_found\"",
    "end try",
    "set body of n to (body of n) & extraBody",
    "set folderName to \"\"",
    "try",
    "set theContainer to container of n",
    "set folderName to (name of theContainer) as text",
    "end try",
    "return \"OK\" & d & (id of n) & d & (name of n) & d & ((modification date of n) as «class isot» as string) & d & folderName",
    "end tell",
    "end run",
]

_NOTES_DELETE_SCRIPT = [
    "on run argv",
    "set theId to item 1 of argv",
    "set d to character id 31",
    "tell application \"Notes\"",
    "try",
    "set n to note id theId",
    "on error",
    "return \"ERR\" & d & \"note_not_found\"",
    "end try",
    "set noteName to name of n",
    "set folderName to \"\"",
    "try",
    "set theContainer to container of n",
    "set folderName to (name of theContainer) as text",
    "end try",
    "set modifiedAt to ((modification date of n) as «class isot» as string)",
    "delete n",
    "return \"OK\" & d & theId & d & noteName & d & modifiedAt & d & folderName",
    "end tell",
    "end run",
]

# Read-only existence check used after a delete.  It deliberately returns the
# container name: Notes moves a deleted note to the «Recently Deleted» folder
# instead of destroying it, and ``every note`` keeps reporting it, so "still
# reachable by id" alone would misreport an effective delete as a failure.
_NOTES_LOOKUP_SCRIPT = [
    "on run argv",
    "set theId to item 1 of argv",
    "set d to character id 31",
    "tell application \"Notes\"",
    "try",
    "set n to note id theId",
    "on error",
    "return \"ERR\" & d & \"note_not_found\"",
    "end try",
    "set folderName to \"\"",
    "try",
    "set theContainer to container of n",
    "set folderName to (name of theContainer) as text",
    "end try",
    "return \"OK\" & d & (id of n) & d & (name of n) & d & ((modification date of n) as «class isot» as string) & d & folderName",
    "end tell",
    "end run",
]

#: Irreversible wording shown in the confirm error, the approval card, and the
#: success payload.  Purge has no undo: Notes keeps no copy after this call.
_NOTES_PURGE_WARNING = (
    "Заметка будет удалена навсегда из папки «Недавно удалённые». "
    "Восстановить её через Notes будет невозможно."
)

# Permanently delete a note that is ALREADY in a trash folder.  Notes treats a
# second ``delete`` of a trashed note as a hard delete; deleting a live note is
# refused here so ``purge`` can never skip the recoverable «Недавно удалённые»
# step by accident.  The folder test is repeated inside the script (not only in
# Python) to close the race between the pre-check and the delete.
_NOTES_PURGE_SCRIPT = [
    "on run argv",
    "set theId to item 1 of argv",
    "set d to character id 31",
    "set trashNames to {}",
    "if (count of argv) > 1 then set trashNames to items 2 thru -1 of argv",
    "tell application \"Notes\"",
    "try",
    "set n to note id theId",
    "on error",
    "return \"ERR\" & d & \"note_not_found\"",
    "end try",
    "set folderName to \"\"",
    "try",
    "set theContainer to container of n",
    "set folderName to (name of theContainer) as text",
    "end try",
    "if not my isTrashFolder(folderName, trashNames) then return \"ERR\" & d & \"note_not_in_trash\" & d & folderName",
    "set noteName to name of n",
    "set modifiedAt to ((modification date of n) as «class isot» as string)",
    "delete n",
    "return \"OK\" & d & theId & d & noteName & d & modifiedAt & d & folderName",
    "end tell",
    "end run",
    "on isTrashFolder(theFolder, theTrashNames)",
    "repeat with i from 1 to (count of theTrashNames)",
    "if theFolder is item i of theTrashNames then return true",
    "end repeat",
    "return false",
    "end isTrashFolder",
]


def _html_escape(text: str) -> str:
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def _normalize_line_breaks(text: str) -> str:
    """Return *text* with real line breaks.

    A model often double-escapes JSON, so the body arrives as one line holding
    the two characters ``\\`` + ``n``; Notes stores that literally.  Literal
    ``\\n``/``\\r\\n``/``\\r`` are converted to real breaks — but only when the
    value has no real break yet, so a multi-line note that *quotes* a ``\\n``
    (a code sample, a regex) keeps it verbatim.
    """
    value = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
    value = value.replace("\u2028", "\n").replace("\u2029", "\n")
    if "\n" in value or "\\" not in value:
        return value
    # A Windows path ("C:\new folder", "\\server\share") also contains a
    # backslash-n; rewriting it would corrupt the path, so leave it alone.
    if re.match(r"^(?:[A-Za-z]:[\\/]|\\\\)", value):
        return value
    return (
        value.replace("\\r\\n", "\n")
        .replace("\\n", "\n")
        .replace("\\r", "\n")
    )


def _text_to_html(text: str) -> str:
    """Turn plain text into the minimal HTML Notes expects for a note body.

    Notes renders each ``<br>`` as a paragraph break, so real line breaks in
    the argument survive as separate paragraphs in the saved note.
    """
    lines = _normalize_line_breaks(text).split("\n")
    return "<div>" + "<br>".join(_html_escape(line) for line in lines) + "</div>"


_FOLDER_UNKNOWN = (
    "Notes не вернул папку заметки: AppleScript-контейнер недоступен "
    "(container name не разрешился)"
)


def _is_trash_folder(folder: str | None) -> bool:
    return bool(folder) and str(folder).strip().casefold() in _TRASH_FOLDER_NAMES


def _notes_system_folder_id(folder: str | None) -> str | None:
    """``Notes``/``RecentlyDeleted`` for a built-in container, else ``None``.

    The lookup is case-insensitive and accepts both the raw AppleScript name
    (English) and the localized Russian name, so a system that already returns
    «Недавно удалённые» maps to the same machine id.
    """
    key = str(folder or "").strip().casefold()
    return _NOTES_SYSTEM_FOLDER_IDS.get(key) if key else None


def _notes_folder_is_trash(item: dict[str, Any]) -> bool:
    """Trash test that uses the machine id first and the raw/display name as fallback."""
    return item.get("folder_id") == "RecentlyDeleted" or _is_trash_folder(item.get("folder"))


#: Language used for the two built-in Notes folder labels.  Cached because the
#: value is process-wide and probing macOS preferences costs a subprocess.
_NOTES_DISPLAY_LANGUAGE: str | None = None


def _notes_display_language() -> str:
    """``"ru"`` on a Russian macOS system, else ``"en"``.

    ``locale.getlocale()`` is not usable here: Prism is launched by Finder, so
    ``LANG``/``LC_ALL`` are unset and Python reports ``en_US`` even on a Russian
    Mac.  The macOS global preferences keep the real UI choice (``AppleLocale``,
    with ``AppleLanguages`` as a fallback); environment variables are only the
    last resort for non-macOS hosts and tests.
    """
    global _NOTES_DISPLAY_LANGUAGE
    if _NOTES_DISPLAY_LANGUAGE is not None:
        return _NOTES_DISPLAY_LANGUAGE
    raw = ""
    for args in (("defaults", "read", "-g", "AppleLocale"),
                 ("defaults", "read", "-g", "AppleLanguages")):
        try:
            result = subprocess.run(
                list(args), capture_output=True, text=True, timeout=2, check=False
            )
        except (OSError, subprocess.SubprocessError):
            continue
        if result.returncode != 0:
            continue
        if args[-1] == "AppleLanguages":
            match = re.search(r'"([^"]+)"', result.stdout)
            raw = match.group(1) if match else ""
        else:
            raw = result.stdout.strip()
        if raw:
            break
    if not raw:
        raw = next(
            (
                value.strip()
                for value in (
                    os.environ.get("LC_ALL"),
                    os.environ.get("LC_MESSAGES"),
                    os.environ.get("LANG"),
                )
                if value and value.strip()
            ),
            "",
        )
    language = "ru" if raw.replace("_", "-").lower().startswith("ru") else "en"
    _NOTES_DISPLAY_LANGUAGE = language
    return language


def _notes_folder_label(folder: str) -> tuple[str | None, str | None]:
    """``(display_name, folder_id)`` for one container name.

    Built-in folders get a localized display name plus their stable machine id;
    a custom folder keeps its own name and has no system id.  A missing folder
    stays ``None`` with both values so callers can keep reporting ``folder_error``.
    """
    raw = str(folder or "").strip()
    folder_id = _notes_system_folder_id(raw)
    if folder_id is None:
        return (raw or None), None
    language = _notes_display_language()
    labels = _NOTES_SYSTEM_FOLDER_LABELS[folder_id]
    return labels.get(language, labels["en"]), folder_id


def _notes_record(record: list[str]) -> dict[str, Any]:
    """Build one note record; an unknown folder is null, never an empty string."""
    raw_folder = record[3].strip() if len(record) > 3 and record[3] else ""
    folder, folder_id = _notes_folder_label(raw_folder)
    item: dict[str, Any] = {
        "id": record[0] if len(record) > 0 else "",
        "name": record[1] if len(record) > 1 else "",
        "modified": record[2] if len(record) > 2 else "",
        "folder": folder,
        "folder_id": folder_id,
    }
    if not raw_folder:
        item["folder_error"] = _FOLDER_UNKNOWN
    return item


def _notes_match_kind(raw: Any, *, returned_name: str, requested: str) -> str:
    """``matched_by`` that can never contradict the note actually returned.

    The AppleScript reports ``exact``/``partial``; an empty or unexpected value
    is derived from the returned title instead of being passed through.
    """
    value = str(raw or "").strip().lower()
    if value in {"exact", "partial"}:
        return value
    return (
        "exact"
        if returned_name.strip().casefold() == str(requested or "").strip().casefold()
        else "partial"
    )


def _notes_match_count(raw: Any, matched_by: str) -> int:
    """``match_count`` that always agrees with ``matched_by``.

    ``read`` returns exactly one note, and an exact title identifies that note,
    so its count is 1.  ``partial`` keeps the number of live candidates that
    shared the query.  Notes' ``every note`` also sees «Recently Deleted»; the
    AppleScript drops those folders *before* counting, so a deleted duplicate
    can no longer report 2 for one visible note (the 0.1.6.16 bug).
    """
    if matched_by == "exact":
        return 1
    return max(1, _safe_int(raw))


def _delete_result(note_id: str, pre: dict[str, Any], action: str) -> str:
    """Verify a Notes delete by re-reading the note and report only the truth.

    Notes answers ``delete`` successfully even when the note stays where it
    was, so the tool re-reads the id afterwards.  Three outcomes are possible:
    the note is gone, it sits in «Recently Deleted» (the documented behaviour),
    or it is still in a live folder — the last one is reported as a failure
    instead of a fake success.
    """
    try:
        output = _run(_NOTES_LOOKUP_SCRIPT, [note_id], app=_NOTES_APP)
    except PimToolError as exc:
        return json.dumps(
            {
                "ok": False,
                "action": action,
                "deleted": None,
                "verified": False,
                "code": "delete_unverified",
                "error": (
                    "Notes принял команду удаления, но проверить результат не удалось: "
                    f"{exc.message}"
                ),
                "verification_error": {"code": exc.code, **exc.extra},
                "note": pre,
            },
            ensure_ascii=False,
        )

    record = _status_record(output)
    if record and record[0] == "ERR" and len(record) > 1 and record[1] == "note_not_found":
        return json.dumps(
            {
                "ok": True,
                "action": action,
                "deleted": True,
                "verified": True,
                "verified_by": "id",
                "verification": "absent",
                "note": pre,
            },
            ensure_ascii=False,
        )
    if not record or record[0] != "OK" or len(record) < 5:
        return json.dumps(
            {
                "ok": False,
                "action": action,
                "deleted": None,
                "verified": False,
                "code": "delete_unverified",
                "error": "Notes вернул неожиданный ответ при проверке удаления заметки.",
                "note": pre,
            },
            ensure_ascii=False,
        )

    current = _notes_record(record[1:5])
    before = pre.get("folder")
    after = current["folder"]
    # The folder name of the trash is localized, so the primary signal is the
    # folder change: a successful ``delete`` moves the note out of the folder
    # it was in.  The known trash names cover the case where the pre-delete
    # folder could not be read.
    moved = bool(before) and bool(after) and (after != before or pre.get("folder_id") != current.get("folder_id"))
    if current.get("folder_id") == "RecentlyDeleted" or _is_trash_folder(after) or moved:
        pre["folder"] = after
        pre["folder_id"] = current.get("folder_id")
        pre.pop("folder_error", None)
        return json.dumps(
            {
                "ok": True,
                "action": action,
                "deleted": True,
                "verified": True,
                "verified_by": "id",
                "verification": "moved_to_recently_deleted",
                "note": pre,
            },
            ensure_ascii=False,
        )

    if current["folder"]:
        location = f"по-прежнему доступна в папке «{current['folder']}»"
    else:
        location = "всё ещё существует, но Notes не сообщил её папку"
    return json.dumps(
        {
            "ok": False,
            "action": action,
            "deleted": False,
            "verified": False,
            "verified_by": "id",
            "code": "delete_not_confirmed",
            "error": (
                f"Notes принял команду удаления, но заметка «{current['name']}» "
                f"{location}. Удаление не выполнено."
            ),
            "still_present": True,
            "hint": (
                "Откройте Notes и проверьте заметку вручную, затем повторите удаление. "
                "Общую или защищённую заметку Notes может не удалить, не сообщив об ошибке."
            ),
            "note": current,
        },
        ensure_ascii=False,
    )


def _purge_result(note_id: str, pre: dict[str, Any]) -> str:
    """Prove a purged note is gone; a surviving note is never called purged.

    Notes can answer ``delete`` without destroying the note, so the id is read
    again.  Only ``note_not_found`` counts as success; a note that still exists
    reports ``purge_not_confirmed`` and an unreadable answer reports
    ``purge_unverified``.
    """
    try:
        output = _run(_NOTES_LOOKUP_SCRIPT, [note_id], app=_NOTES_APP)
    except PimToolError as exc:
        return json.dumps(
            {
                "ok": False,
                "action": "purge",
                "purged": None,
                "verified": False,
                "code": "purge_unverified",
                "error": (
                    "Notes принял команду окончательного удаления, но проверить результат "
                    f"не удалось: {exc.message}"
                ),
                "verification_error": {"code": exc.code, **exc.extra},
                "note": pre,
            },
            ensure_ascii=False,
        )

    record = _status_record(output)
    if record and record[0] == "ERR" and len(record) > 1 and record[1] == "note_not_found":
        return json.dumps(
            {
                "ok": True,
                "action": "purge",
                "purged": True,
                "verified": True,
                "verified_by": "id",
                "verification": "absent",
                "warning": _NOTES_PURGE_WARNING,
                "note": pre,
            },
            ensure_ascii=False,
        )
    if not record or record[0] != "OK" or len(record) < 5:
        return json.dumps(
            {
                "ok": False,
                "action": "purge",
                "purged": None,
                "verified": False,
                "code": "purge_unverified",
                "error": "Notes вернул неожиданный ответ при проверке окончательного удаления заметки.",
                "note": pre,
            },
            ensure_ascii=False,
        )

    current = _notes_record(record[1:5])
    return json.dumps(
        {
            "ok": False,
            "action": "purge",
            "purged": False,
            "verified": False,
            "verified_by": "id",
            "code": "purge_not_confirmed",
            "error": (
                f"Notes принял команду окончательного удаления, но заметка «{current['name']}» "
                "всё ещё существует. Удаление не выполнено."
            ),
            "still_present": True,
            "hint": (
                "Откройте Notes → «Недавно удалённые» и удалите заметку вручную. "
                "Синхронизация iCloud могла вернуть заметку."
            ),
            "note": current,
        },
        ensure_ascii=False,
    )


def notes_tool(
    action: str = "list",
    *,
    limit: Any = _NOTES_LIST_DEFAULT,
    query: str = "",
    note_id: str = "",
    name: str = "",
    title: str = "",
    body: str = "",
    folder: str = "",
    text: str = "",
    include_html: bool = False,
    confirm: bool = False,
) -> str:
    """List, search, read, create, append to, delete, or purge Apple Notes entries."""
    action = str(action or "list").strip().lower()
    if action not in {"list", "search", "read", "create", "append", "delete", "purge"}:
        return _json_error(
            action,
            "action_invalid",
            "Неизвестное действие: "
            f"{action}. Доступны: list, search, read, create, append, delete, purge.",
        )
    if not is_macos():
        return _json_error(action, "platform_unsupported", "Инструмент доступен только в macOS")

    try:
        if action == "list":
            count = _limit(limit, default=_NOTES_LIST_DEFAULT, maximum=_NOTES_LIST_LIMIT)
            # Notes exposes no server-side sort: fetch a bounded sample of every
            # note (name/id/date only), sort in Python, then cut to the limit.
            output = _run(_NOTES_LIST_SCRIPT, [str(_NOTES_SCAN_LIMIT)], app=_NOTES_APP)
            records = [_notes_record(record) for record in _parse_records(output)]
            # ``every note`` at application level includes the «Recently
            # Deleted» folder.  A note deleted a second ago must not show up in
            # the ordinary list, otherwise a successful delete looks ignored.
            records = [item for item in records if not _notes_folder_is_trash(item)]
            records.sort(key=lambda item: item["modified"], reverse=True)
            records = records[:count]
            return json.dumps(
                {"ok": True, "action": "list", "count": len(records), "notes": records},
                ensure_ascii=False,
            )

        if action == "search":
            query = str(query or "").strip()
            if not query:
                return _json_error(action, "query_required", "Укажите текст для поиска в параметре query")
            count = _limit(limit, default=_NOTES_LIST_DEFAULT, maximum=_NOTES_SEARCH_LIMIT)
            output = _run(_NOTES_SEARCH_SCRIPT, [query, str(count)], app=_NOTES_APP)
            records = []
            for record in _parse_records(output):
                item = _notes_record(record)
                if _notes_folder_is_trash(item):
                    continue  # deleted notes are not search results
                item["snippet"] = record[4] if len(record) > 4 else ""
                records.append(item)
            return json.dumps(
                {
                    "ok": True,
                    "action": "search",
                    "query": query,
                    "count": len(records),
                    "notes": records,
                },
                ensure_ascii=False,
            )

        if action == "read":
            note_id = str(note_id or "").strip()
            name = str(name or "").strip()
            if not note_id and not name:
                return _json_error(action, "note_target_required", "Укажите id или name заметки")
            if note_id:
                script, arguments = _NOTES_READ_BY_ID_SCRIPT, [note_id]
            else:
                # ``every note`` at application level includes «Recently
                # Deleted»; the script drops those folders before counting, so
                # a deleted duplicate cannot turn one exact note into 2.
                script = _NOTES_READ_BY_NAME_SCRIPT
                arguments = [name, *sorted(_TRASH_FOLDER_NAMES)]
            output = _run(script, arguments, app=_NOTES_APP)
            record = _status_record(output)
            if record and record[0] == "ERR":
                raise _script_error(record, _NOTES_APP)
            if not record or record[0] != "OK" or len(record) < 9:
                raise PimToolError("notes_bad_output", "Notes вернул неожиданный ответ")
            plaintext = record[7]
            html = record[8]
            truncated = len(plaintext) > _NOTES_BODY_LIMIT
            note: dict[str, Any] = _notes_record(record[1:5])
            matched_by = _notes_match_kind(
                record[5], returned_name=str(note.get("name") or ""), requested=name or note.get("name", "")
            )
            note.update(
                {
                    "matched_by": matched_by,
                    "match_count": _notes_match_count(record[6], matched_by),
                    "text": plaintext[:_NOTES_BODY_LIMIT],
                    "truncated": truncated,
                }
            )
            if include_html:
                note["html"] = html[:_NOTES_BODY_LIMIT]
            return json.dumps(
                {"ok": True, "action": "read", "note": note, "matched_by": matched_by},
                ensure_ascii=False,
            )

        if action == "create":
            title = str(title or "").strip()
            body = _normalize_line_breaks(str(body or ""))
            folder = str(folder or "").strip()
            if not title:
                return _json_error(action, "title_required", "Укажите заголовок заметки (title)")
            if len(title) > _NOTES_TITLE_LIMIT:
                return _json_error(
                    action, "title_too_long", f"Заголовок длиннее {_NOTES_TITLE_LIMIT} символов"
                )
            if len(body) > _NOTES_BODY_LIMIT:
                return _json_error(
                    action, "body_too_long", f"Текст заметки длиннее {_NOTES_BODY_LIMIT} символов"
                )
            blocked = _require_write_approval(
                "notes",
                {
                    "action": "create",
                    "title": title,
                    "folder": folder,
                    "text_chars": len(body),
                    "body_preview": body[:300],
                },
                "Создать заметку в приложении Notes.",
            )
            if blocked:
                return _approval_error(blocked, action)
            output = _run(
                _NOTES_CREATE_SCRIPT,
                [title, _text_to_html(body), folder],
                app=_NOTES_APP,
                retry_on_timeout=False,
            )
            record = _status_record(output)
            if record and record[0] == "ERR":
                error = _script_error(record, _NOTES_APP)
                if error.code == "folder_not_found" and folder:
                    # Name the folder the caller actually asked for: Notes keeps
                    # its own names ("Заметки" is shown as "Notes" here), and the
                    # old text quoted the normalised one instead of the request.
                    error = PimToolError(
                        "folder_not_found",
                        f"Папка «{folder}» не найдена",
                        app=_NOTES_APP,
                        requested_folder=folder,
                        available_folders=error.extra.get("available_folders", []),
                    )
                raise error
            if not record or record[0] != "OK":
                raise PimToolError("notes_bad_output", "Notes не подтвердил создание заметки")
            return json.dumps(
                {
                    "ok": True,
                    "action": "create",
                    "note": _notes_record(record[1:5]),
                    "created": True,
                },
                ensure_ascii=False,
            )

        if action == "delete":
            note_id = str(note_id or "").strip()
            name = str(name or "").strip()
            if not note_id and not name:
                return _json_error(action, "note_target_required", "Укажите id или name заметки")
            # Resolve a title first so the confirmation carries the exact note
            # id; the lookup itself is read-only and shows no card.
            if not note_id:
                resolved = _run(_NOTES_RESOLVE_SCRIPT, [name], app=_NOTES_APP)
                if resolved.strip() == "ERR" or not resolved.strip():
                    raise PimToolError("note_not_found", f"Заметка не найдена: {name}", app=_NOTES_APP)
                note_id = resolved.strip().splitlines()[0]
            blocked = _require_write_approval(
                "notes",
                {"action": "delete", "id": note_id, "name": name},
                "Удалить заметку из приложения Notes. Она переместится в «Недавно удалённые».",
            )
            if blocked:
                return _approval_error(blocked, action)
            output = _run(_NOTES_DELETE_SCRIPT, [note_id], app=_NOTES_APP)
            record = _status_record(output)
            if record and record[0] == "ERR":
                raise _script_error(record, _NOTES_APP)
            if not record or record[0] != "OK":
                raise PimToolError("notes_bad_output", "Notes не подтвердил удаление заметки")
            # ``delete`` is verified, not trusted: Notes can answer OK and keep
            # the note, and a deleted note lives on in «Recently Deleted».
            return _delete_result(record[1], _notes_record(record[1:5]), action)

        if action == "purge":
            note_id = str(note_id or "").strip()
            name = str(name or "").strip()
            if not note_id and not name:
                return _json_error(action, "note_target_required", "Укажите id или name заметки")
            # Irreversible action: confirm=true is the first, explicit consent
            # gate; the Prism approval card is the second one.
            if not confirm:
                return json.dumps(
                    {
                        "ok": False,
                        "action": action,
                        "code": "confirmation_required",
                        "confirm": False,
                        "error": _NOTES_PURGE_WARNING,
                        "warning": _NOTES_PURGE_WARNING,
                        "hint": (
                            "Повторите вызов с confirm=true, только если заметка "
                            "действительно больше не нужна."
                        ),
                    },
                    ensure_ascii=False,
                )
            if not note_id:
                resolved = _run(_NOTES_RESOLVE_SCRIPT, [name], app=_NOTES_APP)
                if resolved.strip() == "ERR" or not resolved.strip():
                    raise PimToolError("note_not_found", f"Заметка не найдена: {name}", app=_NOTES_APP)
                note_id = resolved.strip().splitlines()[0]
            # Read the live container before the card.  Purge only applies to a
            # note already in «Недавно удалённые»; a live note is refused
            # without asking the person to confirm an impossible action.
            output = _run(_NOTES_LOOKUP_SCRIPT, [note_id], app=_NOTES_APP)
            record = _status_record(output)
            if record and record[0] == "ERR":
                raise _script_error(record, _NOTES_APP)
            if not record or record[0] != "OK" or len(record) < 5:
                raise PimToolError(
                    "notes_bad_output", "Notes не вернул заметку для окончательного удаления"
                )
            current = _notes_record(record[1:5])
            if not _notes_folder_is_trash(current):
                if current["folder"]:
                    location = f" (папка «{current['folder']}»)"
                else:
                    location = " (папку определить не удалось)"
                return json.dumps(
                    {
                        "ok": False,
                        "action": action,
                        "purged": False,
                        "verified": False,
                        "code": "purge_not_in_trash",
                        "error": (
                            f"Заметка «{current['name']}» не находится в папке "
                            f"«Недавно удалённые»{location}. Окончательное удаление отменено."
                        ),
                        "note": current,
                        "hint": (
                            "Сначала удалите заметку действием delete, затем повторите purge. "
                            "Живую заметку purge не удаляет, чтобы её нельзя было потерять без корзины."
                        ),
                    },
                    ensure_ascii=False,
                )
            blocked = _require_write_approval(
                "notes",
                {"action": "purge", "id": note_id, "name": name or current["name"]},
                _NOTES_PURGE_WARNING,
            )
            if blocked:
                return _approval_error(blocked, action)
            output = _run(
                _NOTES_PURGE_SCRIPT,
                [note_id, *sorted(_TRASH_FOLDER_NAMES)],
                app=_NOTES_APP,
                retry_on_timeout=False,
            )
            record = _status_record(output)
            if record and record[0] == "ERR":
                # The script re-checks the container: a note restored between
                # the pre-check and the delete is refused, not destroyed.
                if len(record) > 1 and record[1] == "note_not_in_trash":
                    folder = record[2] if len(record) > 2 else ""
                    return json.dumps(
                        {
                            "ok": False,
                            "action": action,
                            "purged": False,
                            "verified": False,
                            "code": "purge_not_in_trash",
                            "error": (
                                "Заметка больше не находится в «Недавно удалённые»"
                                + (f" (папка «{folder}»)" if folder else "")
                                + "; окончательное удаление отменено."
                            ),
                            "folder": folder,
                            "hint": "Сначала удалите заметку действием delete, затем повторите purge.",
                        },
                        ensure_ascii=False,
                    )
                raise _script_error(record, _NOTES_APP)
            if not record or record[0] != "OK" or len(record) < 5:
                raise PimToolError(
                    "notes_bad_output", "Notes не подтвердил окончательное удаление заметки"
                )
            # ``delete`` of a trashed note is the permanent step; verify it.
            return _purge_result(record[1], _notes_record(record[1:5]))

        # append
        note_id = str(note_id or "").strip()
        name = str(name or "").strip()
        text = _normalize_line_breaks(str(text or ""))
        if not note_id and not name:
            return _json_error(action, "note_target_required", "Укажите id или name заметки")
        if not text.strip():
            return _json_error(action, "text_required", "Укажите текст для добавления (text)")
        if len(text) > _NOTES_APPEND_LIMIT:
            return _json_error(
                action, "text_too_long", f"Добавляемый текст длиннее {_NOTES_APPEND_LIMIT} символов"
            )
        # Resolve a title to its id first: a read-only lookup must not consume a
        # confirmation, and the card can then show the exact note id.
        if not note_id:
            resolved = _run(_NOTES_RESOLVE_SCRIPT, [name], app=_NOTES_APP)
            if resolved.strip() == "ERR" or not resolved.strip():
                raise PimToolError("note_not_found", f"Заметка не найдена: {name}", app=_NOTES_APP)
            note_id = resolved.strip().splitlines()[0]
        blocked = _require_write_approval(
            "notes",
            {
                "action": "append",
                "id": note_id,
                "name": name,
                "text_chars": len(text),
                "text_preview": text[:300],
            },
            "Дописать текст в существующую заметку Notes.",
        )
        if blocked:
            return _approval_error(blocked, action)
        output = _run(
            _NOTES_APPEND_SCRIPT,
            [note_id, _text_to_html(text)],
            app=_NOTES_APP,
            retry_on_timeout=False,
        )
        record = _status_record(output)
        if record and record[0] == "ERR":
            raise _script_error(record, _NOTES_APP)
        if not record or record[0] != "OK":
            raise PimToolError("notes_bad_output", "Notes не подтвердил изменение заметки")
        return json.dumps(
            {
                "ok": True,
                "action": "append",
                "note": _notes_record(record[1:5]),
                "appended_chars": len(text),
            },
            ensure_ascii=False,
        )
    except PimToolError as exc:
        return _error_from_exception(exc, action)
    except Exception as exc:  # pragma: no cover - defensive: never leak a traceback to the model
        return _error_from_exception(exc, action)


def _safe_int(value: str, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


# ── Calendar AppleScript ─────────────────────────────────────────────────────

#: Calendar reports ``writable: true`` even for the Reminders-backed
#: «Запланированные напоминания» calendar, and its ``calendarIdentifier``
#: property fails with -10000 on every calendar, so a name is the only safe
#: signal macOS exposes.  These are the localized names of the service
#: calendar that only mirrors reminders and cannot store a normal event.
_CALENDAR_NO_EVENT_NAMES = frozenset(
    {
        "scheduled reminders",
        "запланированные напоминания",
        "geplante erinnerungen",
        "rappels planifiés",
        "recordatorios programados",
        "promemoria pianificati",
        "lembretes agendados",
        "geplande herinneringen",
        "zaplanowane przypomnienia",
        "заплановані нагадування",
        "予定されているリマインダー",
        "计划提醒",
        "예정된 미리 알림",
    }
)

#: Apple event failures produced when a calendar refuses to store a normal
#: event.  -1700 is the coercion failure on the new event's id («Не удается
#: превратить id of wrev/wres в Unicode text»), -10006 an Apple event handler
#: failure, and -600 the same store reporting the app operation as not running.
#: The numbers are matched as whole tokens so -6000 cannot be mistaken for -600.
_CALENDAR_CANNOT_HOST_CODE_RE = re.compile(r"-(1700|10006|600)\b")
_CALENDAR_CANNOT_HOST_MARKERS = (
    "wrev",
    "wres",
    "не удается превратить",
    "не удаётся превратить",
    "can't make",
    "can’t make",
    "apple event handler failed",
    "сбой обработчика",
)

#: Read-only inventory used to build the create-time choice list.  It never
#: writes: only ``name`` and ``writable`` are read, and a property that fails
#: is reported as ``unknown`` instead of excluding a possibly valid calendar.
_CALENDAR_INVENTORY_SCRIPT = [
    "on run argv",
    "set d to character id 31",
    "set out to \"\"",
    "tell application \"Calendar\"",
    "repeat with c in every calendar",
    "set w to \"unknown\"",
    "try",
    "set w to (writable of c) as text",
    "end try",
    "set out to out & (name of c) & d & w & linefeed",
    "end repeat",
    "end tell",
    "return out",
    "end run",
]

_CALENDAR_HELPERS = [
    "on isoToDate(t)",
    "set y to (text 1 thru 4 of t) as integer",
    "set m to (text 6 thru 7 of t) as integer",
    "set dayNum to (text 9 thru 10 of t) as integer",
    "set hh to 0",
    "set mm to 0",
    "if (length of t) ≥ 16 then",
    "set hh to (text 12 thru 13 of t) as integer",
    "set mm to (text 15 thru 16 of t) as integer",
    "end if",
    "set resultDate to current date",
    "set year of resultDate to y",
    "set day of resultDate to 1",
    "set month of resultDate to m",
    "set day of resultDate to dayNum",
    "set hours of resultDate to hh",
    "set minutes of resultDate to mm",
    "set seconds of resultDate to 0",
    "return resultDate",
    "end isoToDate",
]

_CALENDAR_LIST_SCRIPT = [
    "on run argv",
    "set startText to item 1 of argv",
    "set endText to item 2 of argv",
    "set calFilter to item 3 of argv",
    "set maxCount to (item 4 of argv) as integer",
    "set d to character id 31",
    "set sd to my isoToDate(startText)",
    "set ed to my isoToDate(endText)",
    "set out to \"\"",
    "set i to 0",
    "tell application \"Calendar\"",
    "if calFilter is not \"\" then",
    "set existsFlag to false",
    "repeat with c in every calendar",
    "if name of c is calFilter then set existsFlag to true",
    "end repeat",
    "if existsFlag is false then",
    "set names to \"\"",
    "repeat with c in every calendar",
    "set names to names & (name of c) & d",
    "end repeat",
    "return \"ERR\" & d & \"calendar_not_found\" & d & names",
    "end if",
    "end if",
    "repeat with c in every calendar",
    "if i ≥ maxCount then exit repeat",
    "if calFilter is \"\" or (name of c is calFilter) then",
    "try",
    "repeat with e in (every event of c whose start date is greater than or equal to sd and start date is less than or equal to ed)",
    "if i ≥ maxCount then exit repeat",
    "set out to out & (name of c) & d & (summary of e) & d & ((start date of e) as «class isot» as string) & d & ((end date of e) as «class isot» as string) & d & (uid of e) & linefeed",
    "set i to i + 1",
    "end repeat",
    "end try",
    "end if",
    "end repeat",
    "end tell",
    "return out",
    "end run",
] + _CALENDAR_HELPERS

_CALENDAR_CREATE_SCRIPT = [
    "on run argv",
    "set calName to item 1 of argv",
    "set summaryText to item 2 of argv",
    "set startText to item 3 of argv",
    "set endText to item 4 of argv",
    "set notesText to item 5 of argv",
    "set locationText to item 6 of argv",
    "set allDayFlag to item 7 of argv",
    "set d to character id 31",
    "set sd to my isoToDate(startText)",
    "set ed to my isoToDate(endText)",
    "tell application \"Calendar\"",
    "set targetCal to missing value",
    "repeat with c in every calendar",
    "if name of c is calName then",
    "set targetCal to c",
    "exit repeat",
    "end if",
    "end repeat",
    "if targetCal is missing value then",
    "set names to \"\"",
    "repeat with c in every calendar",
    "set names to names & (name of c) & d",
    "end repeat",
    "return \"ERR\" & d & \"calendar_not_found\" & d & names",
    "end if",
    "if not (writable of targetCal) then return \"ERR\" & d & \"calendar_read_only\" & d & calName",
    "set newEvent to make new event at end of events of targetCal with properties {summary:summaryText, start date:sd, end date:ed, description:notesText, location:locationText, allday event:(allDayFlag is \"1\")}",
    "return \"OK\" & d & (uid of newEvent) & d & (summary of newEvent) & d & ((start date of newEvent) as «class isot» as string) & d & ((end date of newEvent) as «class isot» as string)",
    "end tell",
    "end run",
] + _CALENDAR_HELPERS

#: Find events to delete.  By ``uid`` the lookup ignores dates; by title the
#: caller passes a bounded window (the whole day for a date-only argument, one
#: minute for an exact time), so a same-named event on another day is never
#: touched.  Every candidate is returned with its calendar, so the tool can
#: refuse an ambiguous match instead of guessing.
_CALENDAR_RESOLVE_SCRIPT = [
    "on run argv",
    "set theId to item 1 of argv",
    "set theTitle to item 2 of argv",
    "set startText to item 3 of argv",
    "set windowEndText to item 4 of argv",
    "set calFilter to item 5 of argv",
    "set d to character id 31",
    "set sd to missing value",
    "if startText is not \"\" then set sd to my isoToDate(startText)",
    "set ed to missing value",
    "if windowEndText is not \"\" then set ed to my isoToDate(windowEndText)",
    "set out to \"\"",
    "tell application \"Calendar\"",
    "if calFilter is not \"\" then",
    "set foundCal to false",
    "repeat with c in every calendar",
    "if name of c is calFilter then set foundCal to true",
    "end repeat",
    "if foundCal is false then",
    "set names to \"\"",
    "repeat with c in every calendar",
    "set names to names & (name of c) & d",
    "end repeat",
    "return \"ERR\" & d & \"calendar_not_found\" & d & names",
    "end if",
    "end if",
    "repeat with c in every calendar",
    "if calFilter is \"\" or (name of c is calFilter) then",
    "try",
    "if theId is not \"\" then",
    "set matches to (every event of c whose uid is theId)",
    "else",
    "set matches to (every event of c whose summary is theTitle)",
    "end if",
    "repeat with e in matches",
    "set inWindow to true",
    "if theId is \"\" then",
    "if sd is not missing value then",
    "set evStart to start date of e",
    "if evStart < sd or evStart ≥ ed then set inWindow to false",
    "end if",
    "end if",
    "if inWindow then set out to out & (name of c) & d & (summary of e) & d & ((start date of e) as «class isot» as string) & d & ((end date of e) as «class isot» as string) & d & (uid of e) & linefeed",
    "end repeat",
    "end try",
    "end if",
    "end repeat",
    "end tell",
    "return out",
    "end run",
] + _CALENDAR_HELPERS

_CALENDAR_DELETE_SCRIPT = [
    "on run argv",
    "set theId to item 1 of argv",
    "set calFilter to item 2 of argv",
    "set d to character id 31",
    "tell application \"Calendar\"",
    "if calFilter is not \"\" then",
    "set targetCal to missing value",
    "repeat with c in every calendar",
    "if name of c is calFilter then set targetCal to contents of c",
    "end repeat",
    "if targetCal is missing value then",
    "set names to \"\"",
    "repeat with c in every calendar",
    "set names to names & (name of c) & d",
    "end repeat",
    "return \"ERR\" & d & \"calendar_not_found\" & d & names",
    "end if",
    "if not (writable of targetCal) then return \"ERR\" & d & \"calendar_read_only\" & d & calFilter",
    "end if",
    "repeat with c in every calendar",
    "if calFilter is \"\" or (name of c is calFilter) then",
    "try",
    "set matches to (every event of c whose uid is theId)",
    "if (count of matches) > 0 then",
    "if not (writable of c) then return \"ERR\" & d & \"calendar_read_only\" & d & (name of c)",
    "set e to item 1 of matches",
    "set summaryText to summary of e",
    "set evStartText to (start date of e) as «class isot» as string",
    "set evEndText to (end date of e) as «class isot» as string",
    "set calName to name of c",
    "delete e",
    "return \"OK\" & d & theId & d & summaryText & d & evStartText & d & evEndText & d & calName",
    "end if",
    "end try",
    "end if",
    "end repeat",
    "end tell",
    "return \"ERR\" & d & \"calendar_event_not_found\"",
    "end run",
]

# Read-only proof after a delete: a deleted event must no longer be findable by
# its uid.  Calendar reports a successful ``delete`` even when a protected
# event survives, so the answer is never trusted alone.
_CALENDAR_LOOKUP_SCRIPT = [
    "on run argv",
    "set theId to item 1 of argv",
    "set calFilter to item 2 of argv",
    "set d to character id 31",
    "tell application \"Calendar\"",
    "repeat with c in every calendar",
    "if calFilter is \"\" or (name of c is calFilter) then",
    "try",
    "set matches to (every event of c whose uid is theId)",
    "if (count of matches) > 0 then",
    "set e to item 1 of matches",
    "return \"OK\" & d & (name of c) & d & (summary of e) & d & ((start date of e) as «class isot» as string) & d & ((end date of e) as «class isot» as string) & d & (uid of e)",
    "end if",
    "end try",
    "end if",
    "end repeat",
    "end tell",
    "return \"ERR\" & d & \"calendar_event_not_found\"",
    "end run",
]


def _parse_local_datetime(value: Any, *, end_of_day: bool = False) -> datetime:
    """Accept ISO-8601 and the common Russian ``DD.MM.YYYY HH:MM`` form."""
    text = str(value or "").strip()
    if not text:
        raise PimToolError("datetime_required", "Укажите дату и время в формате ISO, например 2026-11-14T10:00")
    normalized = text.replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError:
        for fmt in ("%d.%m.%Y %H:%M", "%d.%m.%Y", "%d.%m.%y %H:%M", "%d.%m.%y"):
            try:
                parsed = datetime.strptime(text, fmt)
                break
            except ValueError:
                continue
        else:
            raise PimToolError(
                "datetime_invalid",
                f"Не удалось разобрать дату «{text}». Используйте 2026-11-14T10:00 или 14.11.2026 10:00.",
            ) from None
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone().replace(tzinfo=None)
    if end_of_day and parsed.hour == 0 and parsed.minute == 0 and len(text) <= 10:
        parsed = parsed.replace(hour=23, minute=59)
    return parsed.replace(second=0, microsecond=0)


def _iso_minute(value: datetime) -> str:
    return value.strftime("%Y-%m-%dT%H:%M")


def _normalized_calendar_name(name: str) -> str:
    return " ".join(str(name or "").split()).casefold()


def _is_no_event_calendar(name: str) -> bool:
    """True for the known service calendars that only mirror reminders."""
    return _normalized_calendar_name(name) in _CALENDAR_NO_EVENT_NAMES


def _calendar_blocked_reason(name: str, writable: bool) -> str:
    """Why *name* must not be offered for creating an event, or ``""``.

    ``read_only`` is authoritative (Calendar reports ``writable: false``).
    ``unsupported`` covers the Reminders-backed calendar: Calendar says it is
    writable, but ``make new event`` fails afterwards, so the localized name is
    the only safe pre-check.
    """
    if not writable:
        return "read_only"
    if _is_no_event_calendar(name):
        return "unsupported"
    return ""


def _calendar_inventory() -> list[dict[str, Any]] | None:
    """Read ``name``/``writable`` for every calendar; ``None`` when unreadable.

    The call is strictly read-only and never runs during a successful create.
    ``None`` tells the caller to fall back to the names the failing script
    already returned, so a diagnostic is never lost to an inventory error.
    """
    try:
        output = _run(_CALENDAR_INVENTORY_SCRIPT, [], app=_CALENDAR_APP)
    except PimToolError:
        return None
    items: list[dict[str, Any]] = []
    for record in _parse_records(output):
        if len(record) < 2:
            return None
        flag = record[1].strip().casefold()
        if flag not in {"true", "false", "unknown"}:
            return None
        name = record[0].strip()
        if not name:
            continue
        items.append(
            {
                "name": name,
                "writable": flag != "false",
                "writable_known": flag != "unknown",
            }
        )
    return items


def _calendar_offer_for_create(fallback_names: Any = ()) -> dict[str, Any]:
    """Build the create-time calendar choice list.

    Read-only and known unsupported calendars are removed from
    ``available_calendars`` and named in ``blocked_calendars`` with a machine
    reason.  When the inventory cannot be read, the names the create script
    reported are offered unchanged (``calendar_inventory_checked: false``) —
    guessing from an unreadable state would hide valid calendars.
    """
    inventory = _calendar_inventory()
    if not inventory:
        names = []
        if isinstance(fallback_names, str):
            fallback_names = [fallback_names]
        for value in fallback_names or ():
            name = str(value or "").strip()
            if name and name not in names:
                names.append(name)
        return {
            "available_calendars": names,
            "blocked_calendars": [],
            "calendar_inventory_checked": False,
        }

    order: list[str] = []
    writable_by_name: dict[str, bool] = {}
    for item in inventory:
        name = item["name"]
        if name not in writable_by_name:
            order.append(name)
            writable_by_name[name] = False
        # The same display name can exist in two accounts; offer it if at
        # least one copy is writable.
        writable_by_name[name] = writable_by_name[name] or bool(item["writable"])

    available: list[str] = []
    blocked: list[dict[str, Any]] = []
    for name in order:
        writable = writable_by_name[name]
        reason = _calendar_blocked_reason(name, writable)
        if reason:
            blocked.append({"name": name, "reason": reason, "writable": writable})
        else:
            available.append(name)
    return {
        "available_calendars": available,
        "blocked_calendars": blocked,
        "calendar_inventory_checked": True,
    }


def _calendar_error_number(detail: str) -> str:
    match = _CALENDAR_CANNOT_HOST_CODE_RE.search(detail or "")
    return f"-{match.group(1)}" if match else ""


def _calendar_cannot_host_error(calendar_name: str, detail: str) -> PimToolError:
    """Typed answer for a calendar that refuses a normal event.

    «Запланированные напоминания» reports ``writable: true`` but fails on
    ``make new event`` with -1700 («Не удается превратить id of wrev/wres в
    Unicode text»); Birthdays, Holidays and Siri Suggestions fail the same way
    for their own reasons.  The raw AppleScript text is useless to the user, so
    it is replaced with an explanation and a concrete next step.
    """
    number = _calendar_error_number(detail)
    suffix = f" (ошибка {number})" if number else ""
    reason = "unsupported" if _is_no_event_calendar(calendar_name) else "rejected"
    offer = _calendar_offer_for_create()
    examples = [f"«{name}»" for name in offer["available_calendars"][:2]]
    if examples:
        choice = " или ".join(examples)
        hint = (
            f"Выберите другой календарь для события — например {choice}. "
            "Если нужного календаря нет, создайте его в приложении Календарь: "
            "«Файл» → «Новый календарь»."
        )
    else:
        hint = (
            "Выберите другой календарь для события. Если нужного календаря нет, "
            "создайте его в приложении Календарь: «Файл» → «Новый календарь»."
        )
    message = (
        f"Календарь «{calendar_name}» не может хранить события{suffix}. "
        "Обычно так ведут себя служебные календари — «Запланированные напоминания», "
        "«Дни рождения», «Праздники» и «Предложения Siri»: они только показывают "
        "данные из Напоминаний, Контактов или подписок и не принимают обычные события."
    )
    return PimToolError(
        "calendar_cannot_host_events",
        f"{message} {hint}",
        app=_CALENDAR_APP,
        calendar=calendar_name,
        reason=reason,
        hint=hint,
        detail=(detail or "")[:500],
        **offer,
    )


def _calendar_create_failure(exc: PimToolError, calendar_name: str) -> PimToolError:
    """Re-type a create failure without changing other Calendar paths.

    Only the create branch calls this.  A ``calendar_not_found`` answer is
    rebuilt with the filtered create-time choice list; Apple event failures
    that mean "this calendar cannot store an event" become
    ``calendar_cannot_host_events``.  A genuinely missing or damaged
    Calendar.app keeps its ``calendar_app_unavailable`` diagnosis.
    """
    if exc.code == "calendar_not_found":
        offer = _calendar_offer_for_create(exc.extra.get("available_calendars") or ())
        extras = {key: value for key, value in exc.extra.items() if key != "available_calendars"}
        extras.update(offer)
        message = f"Календарь «{calendar_name}» не найден" if calendar_name else exc.message
        return PimToolError(exc.code, message, **extras)

    if exc.code not in {"osascript_failed", "calendar_app_unavailable"}:
        return exc
    detail = str(exc.extra.get("detail") or exc.message)
    lowered = detail.casefold()
    if not (
        _CALENDAR_CANNOT_HOST_CODE_RE.search(detail)
        or any(marker in lowered for marker in _CALENDAR_CANNOT_HOST_MARKERS)
    ):
        return exc
    if exc.code == "calendar_app_unavailable":
        if not (exc.extra.get("executable_present") and exc.extra.get("executable_runnable")):
            # The bundle is missing or damaged: the launch diagnosis is the real
            # problem, and another calendar would fail the same way.
            return exc
        launch_attempts = exc.extra.get("launch_attempts") or []
        if launch_attempts and not any(
            attempt.get("answered") for attempt in launch_attempts
        ):
            # Both real launch attempts (bundle id and bundle path) failed, so
            # Calendar.app is not running at all; another calendar would fail
            # the same way.
            return exc
    converted = _calendar_cannot_host_error(calendar_name, detail)
    # Keep the launch evidence: it explains why -600 was seen at all and lets
    # the caller show that the app did answer the recovery probe.
    for key in (
        "launch_attempts",
        "launch_attempt_count",
        "launch_cached",
        "launch_summary",
    ):
        if key in exc.extra:
            converted.extra[key] = exc.extra[key]
    return converted


def _calendar_event_record(record: list[str]) -> dict[str, Any]:
    return {
        "calendar": record[0] if len(record) > 0 else "",
        "summary": record[1] if len(record) > 1 else "",
        "start": record[2] if len(record) > 2 else "",
        "end": record[3] if len(record) > 3 else "",
        "uid": record[4] if len(record) > 4 else "",
    }


def _calendar_match_window(start: Any) -> tuple[datetime, datetime]:
    """Bounded window for a title match: the whole day for a bare date.

    A title is not unique on its own, so the caller must name the date.  An
    exact time matches that minute (events created by this tool start at :00);
    a date without a time matches any start inside that calendar day.
    """
    text = str(start or "").strip()
    if not text:
        raise PimToolError(
            "calendar_event_date_required",
            "Укажите дату события (start), чтобы найти его по названию: 2026-11-17 или 17.11.2026 12:00",
        )
    start_dt = _parse_local_datetime(text)
    date_only = len(text) <= 10
    window = timedelta(days=1) if date_only else timedelta(minutes=1)
    return start_dt, start_dt + window


def _calendar_find_events(
    *,
    event_id: str,
    title: str,
    start_text: str,
    window_end_text: str,
    calendar_name: str,
) -> list[dict[str, Any]]:
    """Run the resolve script and return every matching event."""
    output = _run(
        _CALENDAR_RESOLVE_SCRIPT,
        [event_id, title, start_text, window_end_text, calendar_name],
        app=_CALENDAR_APP,
    )
    record = _status_record(output)
    if record and record[0] == "ERR":
        raise _script_error(record, _CALENDAR_APP)
    return [_calendar_event_record(item) for item in _parse_records(output)]


def _calendar_delete_result(pre: dict[str, Any], action: str) -> str:
    """Prove the event is gone before reporting a delete as successful.

    Calendar answers ``delete`` successfully even when a protected event
    survives, so the uid is looked up again.  Absence is the only success;
    presence is reported as ``delete_not_confirmed`` and an unreadable answer
    as ``delete_unverified`` — never as a fake deletion.
    """
    try:
        output = _run(
            _CALENDAR_LOOKUP_SCRIPT,
            [str(pre.get("uid") or ""), str(pre.get("calendar") or "")],
            app=_CALENDAR_APP,
        )
    except PimToolError as exc:
        return json.dumps(
            {
                "ok": False,
                "action": action,
                "deleted": None,
                "verified": False,
                "code": "delete_unverified",
                "error": (
                    "Календарь принял команду удаления, но проверить результат не удалось: "
                    f"{exc.message}"
                ),
                "verification_error": {"code": exc.code, **exc.extra},
                "event": pre,
            },
            ensure_ascii=False,
        )

    record = _status_record(output)
    if record and record[0] == "ERR" and len(record) > 1 and record[1] == "calendar_event_not_found":
        return json.dumps(
            {
                "ok": True,
                "action": action,
                "deleted": True,
                "verified": True,
                "verified_by": "uid",
                "verification": "absent",
                "event": pre,
            },
            ensure_ascii=False,
        )
    if not record or record[0] != "OK" or len(record) < 6:
        return json.dumps(
            {
                "ok": False,
                "action": action,
                "deleted": None,
                "verified": False,
                "code": "delete_unverified",
                "error": "Календарь вернул неожиданный ответ при проверке удаления события.",
                "event": pre,
            },
            ensure_ascii=False,
        )

    current = _calendar_event_record(record[1:])
    return json.dumps(
        {
            "ok": False,
            "action": action,
            "deleted": False,
            "verified": False,
            "verified_by": "uid",
            "code": "delete_not_confirmed",
            "error": (
                f"Календарь принял команду удаления, но событие «{current['summary']}» "
                f"по-прежнему существует ({current['calendar']}, {current['start']})."
            ),
            "still_present": True,
            "hint": (
                "Обновите Календарь и повторите. Событие из подписки или календаря "
                "только для чтения удалить нельзя — Prism сообщает об этом, а не "
                "выдаёт отказ за успех."
            ),
            "event": current,
        },
        ensure_ascii=False,
    )


def calendar_tool(
    action: str = "list",
    *,
    start: Any = None,
    end: Any = None,
    calendar: str = "",
    limit: Any = _CALENDAR_EVENT_DEFAULT,
    title: str = "",
    notes: str = "",
    location: str = "",
    all_day: bool = False,
    event_id: str = "",
) -> str:
    """List Calendar events, create one, or delete one confirmed event."""
    action = str(action or "list").strip().lower()
    if action not in {"list", "create", "delete"}:
        return _json_error(
            action,
            "action_invalid",
            f"Неизвестное действие: {action}. Доступны: list, create, delete.",
        )
    if not is_macos():
        return _json_error(action, "platform_unsupported", "Инструмент доступен только в macOS")

    try:
        if action == "list":
            start_dt = (
                _parse_local_datetime(start)
                if start
                else datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
            )
            end_dt = _parse_local_datetime(end, end_of_day=True) if end else start_dt + timedelta(days=7)
            if end_dt <= start_dt:
                return _json_error(action, "date_range_invalid", "Конец периода должен быть позже начала")
            if end_dt - start_dt > timedelta(days=_CALENDAR_MAX_RANGE_DAYS):
                return _json_error(
                    action,
                    "date_range_too_long",
                    f"Период больше {_CALENDAR_MAX_RANGE_DAYS} дней; сузьте диапазон",
                )
            count = _limit(limit, default=_CALENDAR_EVENT_DEFAULT, maximum=_CALENDAR_EVENT_LIMIT)
            output = _run(
                _CALENDAR_LIST_SCRIPT,
                [_iso_minute(start_dt), _iso_minute(end_dt), str(calendar or "").strip(), str(count)],
                app=_CALENDAR_APP,
            )
            record = _status_record(output)
            if record and record[0] == "ERR":
                raise _script_error(record, _CALENDAR_APP)
            events = [_calendar_event_record(item) for item in _parse_records(output)]
            events.sort(key=lambda item: item["start"])
            events = events[:count]
            return json.dumps(
                {
                    "ok": True,
                    "action": "list",
                    "start": _iso_minute(start_dt),
                    "end": _iso_minute(end_dt),
                    "count": len(events),
                    "events": events,
                },
                ensure_ascii=False,
            )

        if action == "delete":
            event_id = str(event_id or "").strip()
            title = str(title or "").strip()
            calendar_name = str(calendar or "").strip()
            if not event_id and not title:
                return _json_error(
                    action,
                    "calendar_event_target_required",
                    "Укажите id события или его название (title) вместе с датой (start)",
                )
            start_dt: datetime | None = None
            window_end_dt: datetime | None = None
            if not event_id:
                start_dt, window_end_dt = _calendar_match_window(start)
            matches = _calendar_find_events(
                event_id=event_id,
                title="" if event_id else title,
                start_text=_iso_minute(start_dt) if start_dt else "",
                window_end_text=_iso_minute(window_end_dt) if window_end_dt else "",
                calendar_name=calendar_name,
            )
            if not matches:
                if event_id:
                    raise PimToolError(
                        "calendar_event_not_found", f"Событие с id «{event_id}» не найдено"
                    )
                raise PimToolError(
                    "calendar_event_not_found",
                    f"Событие «{title}» на {_iso_minute(start_dt)} не найдено",
                )
            if len(matches) > 1:
                # Never guess between two same-named events: name the
                # candidates and ask for a calendar or a uid.
                return json.dumps(
                    {
                        "ok": False,
                        "action": action,
                        "code": "calendar_event_ambiguous",
                        "error": (
                            f"Найдено событий: {len(matches)}. Уточните календарь (calendar) "
                            "или удалите событие по id."
                        ),
                        "candidates": matches[:10],
                    },
                    ensure_ascii=False,
                )
            target = matches[0]
            blocked = _require_write_approval(
                "calendar",
                {
                    "action": "delete",
                    "id": target["uid"],
                    "title": target["summary"],
                    "calendar": target["calendar"],
                    "start": target["start"],
                    "end": target["end"],
                },
                (
                    f"Удалить событие «{target['summary']}» "
                    f"({target['calendar']}, {target['start']})."
                ),
            )
            if blocked:
                return _approval_error(blocked, action)
            output = _run(
                _CALENDAR_DELETE_SCRIPT,
                [target["uid"], target["calendar"]],
                app=_CALENDAR_APP,
                retry_on_timeout=False,
            )
            record = _status_record(output)
            if record and record[0] == "ERR":
                raise _script_error(record, _CALENDAR_APP)
            if not record or record[0] != "OK" or len(record) < 6:
                raise PimToolError(
                    "calendar_bad_output", "Календарь не подтвердил удаление события"
                )
            # The delete call is not the result: absence is re-checked by uid.
            return _calendar_delete_result(target, action)

        # create
        title = str(title or "").strip()
        calendar_name = str(calendar or "").strip()
        notes = str(notes or "")
        location = str(location or "").strip()
        if not title:
            return _json_error(action, "title_required", "Укажите заголовок события (title)")
        if len(title) > _CALENDAR_TITLE_LIMIT:
            return _json_error(action, "title_too_long", f"Заголовок длиннее {_CALENDAR_TITLE_LIMIT} символов")
        if not calendar_name:
            return _json_error(
                action,
                "calendar_required",
                "Укажите календарь (calendar). При неизвестном имени ошибка перечислит доступные календари.",
            )
        if len(notes) > _CALENDAR_NOTES_LIMIT:
            return _json_error(action, "notes_too_long", f"Заметки длиннее {_CALENDAR_NOTES_LIMIT} символов")
        if len(location) > _CALENDAR_LOCATION_LIMIT:
            return _json_error(action, "location_too_long", f"Место длиннее {_CALENDAR_LOCATION_LIMIT} символов")
        start_dt = _parse_local_datetime(start)
        if end:
            end_dt = _parse_local_datetime(end)
        elif all_day:
            end_dt = start_dt + timedelta(days=1)
        else:
            end_dt = start_dt + timedelta(hours=1)
        if end_dt <= start_dt:
            return _json_error(action, "date_range_invalid", "Конец события должен быть позже начала")
        if end_dt - start_dt > timedelta(days=366):
            return _json_error(action, "event_too_long", "Событие длиннее 366 дней")
        blocked = _require_write_approval(
            "calendar",
            {
                "action": "create",
                "title": title,
                "calendar": calendar_name,
                "start": _iso_minute(start_dt),
                "end": _iso_minute(end_dt),
                "notes_chars": len(notes),
                "notes_preview": notes[:300],
            },
            "Создать событие в приложении Календарь.",
        )
        if blocked:
            return _approval_error(blocked, action)
        try:
            output = _run(
                _CALENDAR_CREATE_SCRIPT,
                [
                    calendar_name,
                    title,
                    _iso_minute(start_dt),
                    _iso_minute(end_dt),
                    notes,
                    location,
                    "1" if all_day else "0",
                ],
                app=_CALENDAR_APP,
                retry_on_timeout=False,
            )
        except PimToolError as exc:
            raise _calendar_create_failure(exc, calendar_name) from None
        record = _status_record(output)
        if record and record[0] == "ERR":
            raise _calendar_create_failure(_script_error(record, _CALENDAR_APP), calendar_name) from None
        if not record or record[0] != "OK" or len(record) < 5:
            raise PimToolError("calendar_bad_output", "Календарь не подтвердил создание события")
        return json.dumps(
            {
                "ok": True,
                "action": "create",
                "created": True,
                "event": {
                    "uid": record[1],
                    "summary": record[2],
                    "start": record[3],
                    "end": record[4],
                    "calendar": calendar_name,
                },
            },
            ensure_ascii=False,
        )
    except PimToolError as exc:
        return _error_from_exception(exc, action)
    except Exception as exc:  # pragma: no cover - defensive
        return _error_from_exception(exc, action)


def _require_write_approval(tool_name: str, arguments: dict[str, Any], description: str) -> str | None:
    """One-time Prism confirmation for a write; runs only inside a Prism turn."""
    return require_approval(tool_name, arguments, description)


# ── Reminders AppleScript ────────────────────────────────────────────────────

_REMINDER_LIST_DEFAULT = 50
_REMINDER_LIST_LIMIT = 200
_REMINDER_TITLE_LIMIT = 500
_REMINDER_BODY_LIMIT = 10_000
#: A date without a time is a calendar day, not midnight; 09:00 is the local
#: default the tool documents and echoes back, so the reminder is not silent.
_REMINDER_DATE_ONLY_HOUR = 9

_REMINDERS_LIST_SCRIPT = [
    "on run argv",
    "set listFilter to item 1 of argv",
    "set maxCount to (item 2 of argv) as integer",
    "set includeCompleted to item 3 of argv",
    "set d to character id 31",
    "set out to \"\"",
    "set i to 0",
    "tell application \"Reminders\"",
    "if listFilter is not \"\" then",
    "set foundFlag to false",
    "repeat with l in every list",
    "if name of l is listFilter then set foundFlag to true",
    "end repeat",
    "if foundFlag is false then",
    "set names to \"\"",
    "repeat with l in every list",
    "set names to names & (name of l) & d",
    "end repeat",
    "return \"ERR\" & d & \"list_not_found\" & d & names",
    "end if",
    "end if",
    "repeat with l in every list",
    "if listFilter is \"\" or (name of l is listFilter) then",
    "if includeCompleted is \"1\" then",
    "set candidates to every reminder of l",
    "else",
    "set candidates to every reminder of l whose completed is false",
    "end if",
    "repeat with r in candidates",
    "if i ≥ maxCount then exit repeat",
    "set dueText to \"\"",
    "try",
    "set dd to due date of r",
    "if dd is not missing value then set dueText to (dd as «class isot» as string)",
    "end try",
    "set out to out & (id of r) & d & (name of r) & d & (name of l) & d & dueText & d & ((completed of r) as text) & d & ((priority of r) as text) & linefeed",
    "set i to i + 1",
    "end repeat",
    "end if",
    "if i ≥ maxCount then exit repeat",
    "end repeat",
    "end tell",
    "return out",
    "end run",
]

_REMINDERS_RESOLVE_SCRIPT = [
    "on run argv",
    "set theName to item 1 of argv",
    "set listFilter to item 2 of argv",
    "set d to character id 31",
    "tell application \"Reminders\"",
    "if listFilter is not \"\" then",
    "set foundFlag to false",
    "repeat with l in every list",
    "if name of l is listFilter then set foundFlag to true",
    "end repeat",
    "if foundFlag is false then",
    "set names to \"\"",
    "repeat with l in every list",
    "set names to names & (name of l) & d",
    "end repeat",
    "return \"ERR\" & d & \"list_not_found\" & d & names",
    "end if",
    "end if",
    "set candidates to {}",
    "repeat with l in every list",
    "if listFilter is \"\" or (name of l is listFilter) then",
    "repeat with cand in (every reminder of l whose name is theName and completed is false)",
    "set end of candidates to contents of cand",
    "end repeat",
    "end if",
    "end repeat",
    "if (count of candidates) is 0 then",
    "repeat with l in every list",
    "if listFilter is \"\" or (name of l is listFilter) then",
    "repeat with cand in (every reminder of l whose name is theName)",
    "set end of candidates to contents of cand",
    "end repeat",
    "end if",
    "end repeat",
    "end if",
    "if (count of candidates) is 0 then return \"ERR\" & d & \"reminder_not_found\"",
    "set r to item 1 of candidates",
    "set listLabel to \"\"",
    "try",
    "set theContainer to container of r",
    "set listLabel to (name of theContainer) as text",
    "end try",
    "return (id of r) & d & (name of r) & d & listLabel & d & ((completed of r) as text) & d & ((priority of r) as text)",
    "end tell",
    "end run",
]

_REMINDERS_CREATE_SCRIPT = [
    "on run argv",
    "set theName to item 1 of argv",
    "set theBody to item 2 of argv",
    "set listName to item 3 of argv",
    "set dueText to item 4 of argv",
    "set priorityText to item 5 of argv",
    "set d to character id 31",
    "set theDate to missing value",
    "if dueText is not \"\" then set theDate to my isoToDate(dueText)",
    "tell application \"Reminders\"",
    "set targetList to missing value",
    "if listName is \"\" then",
    "set targetList to default list",
    "else",
    "repeat with l in every list",
    "if name of l is listName then",
    "set targetList to contents of l",
    "exit repeat",
    "end if",
    "end repeat",
    "if targetList is missing value then",
    "set names to \"\"",
    "repeat with l in every list",
    "set names to names & (name of l) & d",
    "end repeat",
    "return \"ERR\" & d & \"list_not_found\" & d & names",
    "end if",
    "end if",
    "set newReminder to make new reminder at end of reminders of targetList with properties {name:theName}",
    "if theBody is not \"\" then set body of newReminder to theBody",
    "if theDate is not missing value then set due date of newReminder to theDate",
    "if priorityText is not \"0\" then set priority of newReminder to (priorityText as integer)",
    "set listLabel to \"\"",
    "try",
    "set theContainer to container of newReminder",
    "set listLabel to (name of theContainer) as text",
    "end try",
    "set dueOut to \"\"",
    "try",
    "set dd to due date of newReminder",
    "if dd is not missing value then set dueOut to (dd as «class isot» as string)",
    "end try",
    "return \"OK\" & d & (id of newReminder) & d & (name of newReminder) & d & listLabel & d & dueOut & d & \"false\" & d & ((priority of newReminder) as text)",
    "end tell",
    "end run",
] + _CALENDAR_HELPERS

_REMINDERS_COMPLETE_SCRIPT = [
    "on run argv",
    "set theId to item 1 of argv",
    "set d to character id 31",
    "tell application \"Reminders\"",
    "set matches to every reminder whose id is theId",
    "if (count of matches) is 0 then return \"ERR\" & d & \"reminder_not_found\"",
    "set r to item 1 of matches",
    "set wasCompleted to completed of r",
    "set listLabel to \"\"",
    "try",
    "set theContainer to container of r",
    "set listLabel to (name of theContainer) as text",
    "end try",
    "if wasCompleted is false then set completed of r to true",
    "return \"OK\" & d & (id of r) & d & (name of r) & d & listLabel & d & (wasCompleted as text)",
    "end tell",
    "end run",
]

# Reminders has no trash: ``delete`` removes the reminder for good, so the tool
# always shows the approval card first and re-reads the id afterwards.
_REMINDERS_DELETE_SCRIPT = [
    "on run argv",
    "set theId to item 1 of argv",
    "set d to character id 31",
    "tell application \"Reminders\"",
    "set matches to every reminder whose id is theId",
    "if (count of matches) is 0 then return \"ERR\" & d & \"reminder_not_found\"",
    "set r to item 1 of matches",
    "set reminderName to name of r",
    "set listLabel to \"\"",
    "try",
    "set theContainer to container of r",
    "set listLabel to (name of theContainer) as text",
    "end try",
    "set wasCompleted to completed of r",
    "delete r",
    "return \"OK\" & d & theId & d & reminderName & d & listLabel & d & (wasCompleted as text)",
    "end tell",
    "end run",
]

# Read-only proof after a delete: an id that no longer resolves is the only
# success.  A reminder that survives reports delete_not_confirmed.
_REMINDERS_LOOKUP_SCRIPT = [
    "on run argv",
    "set theId to item 1 of argv",
    "set d to character id 31",
    "tell application \"Reminders\"",
    "set matches to every reminder whose id is theId",
    "if (count of matches) is 0 then return \"ERR\" & d & \"reminder_not_found\"",
    "set r to item 1 of matches",
    "set listLabel to \"\"",
    "try",
    "set theContainer to container of r",
    "set listLabel to (name of theContainer) as text",
    "end try",
    "return \"OK\" & d & (id of r) & d & (name of r) & d & listLabel & d & ((completed of r) as text)",
    "end tell",
    "end run",
]


def _resolve_reminder(name: str, list_name: str) -> tuple[str, dict[str, Any]]:
    """Resolve a title to one reminder id; incomplete matches win when both exist."""
    output = _run(_REMINDERS_RESOLVE_SCRIPT, [name, list_name], app=_REMINDERS_APP)
    record = _status_record(output)
    if record and record[0] == "ERR":
        raise _script_error(record, _REMINDERS_APP)
    if len(record) < 3:
        raise PimToolError("reminder_not_found", f"Напоминание не найдено: {name}")
    return record[0], {
        "name": record[1],
        "list": record[2],
        "completed": record[3].strip().lower() == "true" if len(record) > 3 else False,
    }


def _reminder_delete_result(pre: dict[str, Any], action: str) -> str:
    """Report a reminder delete only after the id has stopped resolving.

    Reminders can answer ``delete`` and keep the item (for example a shared
    list the user cannot edit), so absence is checked by re-reading the id.
    """
    try:
        output = _run(_REMINDERS_LOOKUP_SCRIPT, [str(pre.get("id") or "")], app=_REMINDERS_APP)
    except PimToolError as exc:
        return json.dumps(
            {
                "ok": False,
                "action": action,
                "deleted": None,
                "verified": False,
                "code": "delete_unverified",
                "error": (
                    "Reminders принял команду удаления, но проверить результат не удалось: "
                    f"{exc.message}"
                ),
                "verification_error": {"code": exc.code, **exc.extra},
                "reminder": pre,
            },
            ensure_ascii=False,
        )

    record = _status_record(output)
    if record and record[0] == "ERR" and len(record) > 1 and record[1] == "reminder_not_found":
        return json.dumps(
            {
                "ok": True,
                "action": action,
                "deleted": True,
                "verified": True,
                "verified_by": "id",
                "verification": "absent",
                "reminder": pre,
            },
            ensure_ascii=False,
        )
    if not record or record[0] != "OK" or len(record) < 5:
        return json.dumps(
            {
                "ok": False,
                "action": action,
                "deleted": None,
                "verified": False,
                "code": "delete_unverified",
                "error": "Reminders вернул неожиданный ответ при проверке удаления напоминания.",
                "reminder": pre,
            },
            ensure_ascii=False,
        )

    current = {
        "id": record[1],
        "name": record[2],
        "list": record[3],
        "completed": record[4].strip().lower() == "true",
    }
    return json.dumps(
        {
            "ok": False,
            "action": action,
            "deleted": False,
            "verified": False,
            "verified_by": "id",
            "code": "delete_not_confirmed",
            "error": (
                f"Reminders принял команду удаления, но напоминание «{current['name']}» "
                "всё ещё существует. Удаление не выполнено."
            ),
            "still_present": True,
            "hint": (
                "Откройте Reminders и удалите напоминание вручную. Общий список "
                "или напоминание с ограниченными правами может не удаляться."
            ),
            "reminder": current,
        },
        ensure_ascii=False,
    )


def _reminder_record(record: list[str]) -> dict[str, Any]:
    return {
        "id": record[0] if len(record) > 0 else "",
        "name": record[1] if len(record) > 1 else "",
        "list": record[2] if len(record) > 2 else "",
        "due": record[3] if len(record) > 3 else "",
        "completed": (record[4].strip().lower() == "true") if len(record) > 4 else False,
        "priority": _safe_int(record[5]) if len(record) > 5 else 0,
    }


def _reminder_due(value: Any) -> tuple[str, bool]:
    """(ISO minute, date_only) for a create call; empty text means no due date."""
    text = str(value or "").strip()
    if not text:
        return "", False
    parsed = _parse_local_datetime(text)
    date_only = len(text) <= 10
    if date_only:
        parsed = parsed.replace(hour=_REMINDER_DATE_ONLY_HOUR, minute=0)
    return _iso_minute(parsed), date_only


def reminders_tool(
    action: str = "list",
    *,
    list_name: str = "",
    limit: Any = _REMINDER_LIST_DEFAULT,
    include_completed: bool = False,
    title: str = "",
    body: str = "",
    due: Any = None,
    priority: Any = 0,
    reminder_id: str = "",
    name: str = "",
) -> str:
    """List reminders, create one, mark one completed, or delete one."""
    action = str(action or "list").strip().lower()
    if action not in {"list", "create", "complete", "delete"}:
        return _json_error(
            action,
            "action_invalid",
            f"Неизвестное действие: {action}. Доступны: list, create, complete, delete.",
        )
    if not is_macos():
        return _json_error(action, "platform_unsupported", "Инструмент доступен только в macOS")

    try:
        list_name = str(list_name or "").strip()

        if action == "list":
            count = _limit(limit, default=_REMINDER_LIST_DEFAULT, maximum=_REMINDER_LIST_LIMIT)
            output = _run(
                _REMINDERS_LIST_SCRIPT,
                [list_name, str(count), "1" if include_completed else "0"],
                app=_REMINDERS_APP,
            )
            record = _status_record(output)
            if record and record[0] == "ERR":
                raise _script_error(record, _REMINDERS_APP)
            reminders = [_reminder_record(item) for item in _parse_records(output)]
            # Reminders returns list order; soonest due first reads better, while
            # items without a due date stay at the end in their original order.
            reminders.sort(key=lambda item: (item["due"] == "", item["due"]))
            return json.dumps(
                {
                    "ok": True,
                    "action": "list",
                    "count": len(reminders),
                    "include_completed": bool(include_completed),
                    "reminders": reminders,
                },
                ensure_ascii=False,
            )

        if action == "create":
            title = str(title or "").strip()
            body = str(body or "")
            if not title:
                return _json_error(action, "title_required", "Укажите название напоминания (title)")
            if len(title) > _REMINDER_TITLE_LIMIT:
                return _json_error(
                    action, "title_too_long", f"Название длиннее {_REMINDER_TITLE_LIMIT} символов"
                )
            if len(body) > _REMINDER_BODY_LIMIT:
                return _json_error(
                    action, "body_too_long", f"Заметка длиннее {_REMINDER_BODY_LIMIT} символов"
                )
            if isinstance(priority, bool) or not isinstance(priority, int) or not 0 <= priority <= 9:
                return _json_error(action, "priority_invalid", "Приоритет должен быть целым числом от 0 до 9")
            due_text, date_only = _reminder_due(due)
            blocked = _require_write_approval(
                "reminders",
                {
                    "action": "create",
                    "title": title,
                    "list": list_name,
                    "due": due_text,
                    "date_only": date_only,
                    "priority": priority,
                    "body_chars": len(body),
                    "body_preview": body[:300],
                },
                "Создать напоминание в приложении Reminders.",
            )
            if blocked:
                return _approval_error(blocked, action)
            output = _run(
                _REMINDERS_CREATE_SCRIPT,
                [title, body, list_name, due_text, str(priority)],
                app=_REMINDERS_APP,
                retry_on_timeout=False,
            )
            record = _status_record(output)
            if record and record[0] == "ERR":
                raise _script_error(record, _REMINDERS_APP)
            if not record or record[0] != "OK":
                raise PimToolError("reminder_bad_output", "Reminders не подтвердил создание напоминания")
            reminder = _reminder_record(record[1:])
            reminder["date_only_due"] = date_only
            return json.dumps(
                {
                    "ok": True,
                    "action": "create",
                    "created": True,
                    "due_default_time": f"{_REMINDER_DATE_ONLY_HOUR:02d}:00" if date_only else None,
                    "reminder": reminder,
                },
                ensure_ascii=False,
            )

        if action == "delete":
            reminder_id = str(reminder_id or "").strip()
            name = str(name or "").strip()
            if not reminder_id and not name:
                return _json_error(
                    action, "reminder_target_required", "Укажите id или name напоминания"
                )
            resolved: dict[str, Any] | None = None
            if not reminder_id:
                # Read-only resolve first, so the card names the exact reminder.
                reminder_id, resolved = _resolve_reminder(name, list_name)
            target_name = name or (resolved or {}).get("name", "")
            target_list = list_name or (resolved or {}).get("list", "")
            blocked = _require_write_approval(
                "reminders",
                {
                    "action": "delete",
                    "id": reminder_id,
                    "name": target_name,
                    "list": target_list,
                    "completed": (resolved or {}).get("completed"),
                },
                (
                    f"Удалить напоминание «{target_name or reminder_id}» навсегда. "
                    "Восстановить его будет нельзя."
                ),
            )
            if blocked:
                return _approval_error(blocked, action)
            output = _run(
                _REMINDERS_DELETE_SCRIPT,
                [reminder_id],
                app=_REMINDERS_APP,
                retry_on_timeout=False,
            )
            record = _status_record(output)
            if record and record[0] == "ERR":
                raise _script_error(record, _REMINDERS_APP)
            if not record or record[0] != "OK" or len(record) < 5:
                raise PimToolError(
                    "reminder_bad_output", "Reminders не подтвердил удаление напоминания"
                )
            pre = {
                "id": record[1],
                "name": record[2],
                "list": record[3],
                "completed": record[4].strip().lower() == "true",
            }
            # The delete answer is not trusted: the id must stop resolving.
            return _reminder_delete_result(pre, action)

        # complete
        reminder_id = str(reminder_id or "").strip()
        name = str(name or "").strip()
        if not reminder_id and not name:
            return _json_error(
                action, "reminder_target_required", "Укажите id или name напоминания"
            )
        resolved: dict[str, Any] | None = None
        if not reminder_id:
            # Resolve a title to its id first: the read is free, and the
            # confirmation card can then name the exact reminder.
            reminder_id, resolved = _resolve_reminder(name, list_name)
        blocked = _require_write_approval(
            "reminders",
            {
                "action": "complete",
                "id": reminder_id,
                "name": name or (resolved or {}).get("name", ""),
                "list": list_name or (resolved or {}).get("list", ""),
            },
            "Отметить напоминание выполненным.",
        )
        if blocked:
            return _approval_error(blocked, action)
        output = _run(
            _REMINDERS_COMPLETE_SCRIPT,
            [reminder_id],
            app=_REMINDERS_APP,
            retry_on_timeout=False,
        )
        record = _status_record(output)
        if record and record[0] == "ERR":
            raise _script_error(record, _REMINDERS_APP)
        if not record or record[0] != "OK" or len(record) < 5:
            raise PimToolError("reminder_bad_output", "Reminders не подтвердил завершение напоминания")
        already_completed = record[4].strip().lower() == "true"
        return json.dumps(
            {
                "ok": True,
                "action": "complete",
                "completed": True,
                "already_completed": already_completed,
                "reminder": {
                    "id": record[1],
                    "name": record[2],
                    "list": record[3],
                    "completed": True,
                },
            },
            ensure_ascii=False,
        )
    except PimToolError as exc:
        return _error_from_exception(exc, action)
    except Exception as exc:  # pragma: no cover - defensive
        return _error_from_exception(exc, action)



# ── registration ─────────────────────────────────────────────────────────────

def _handle_notes(args: dict[str, Any], **_: Any) -> str:
    return notes_tool(
        args.get("action", "list"),
        limit=args.get("limit", _NOTES_LIST_DEFAULT),
        query=args.get("query", ""),
        note_id=args.get("id", ""),
        name=args.get("name", ""),
        title=args.get("title", ""),
        body=args.get("body", ""),
        folder=args.get("folder", ""),
        text=args.get("text", ""),
        include_html=bool(args.get("include_html", False)),
        confirm=bool(args.get("confirm", False)),
    )


def _handle_calendar(args: dict[str, Any], **_: Any) -> str:
    return calendar_tool(
        args.get("action", "list"),
        start=args.get("start"),
        end=args.get("end"),
        calendar=args.get("calendar", ""),
        limit=args.get("limit", _CALENDAR_EVENT_DEFAULT),
        title=args.get("title", ""),
        notes=args.get("notes", ""),
        location=args.get("location", ""),
        all_day=bool(args.get("all_day", False)),
        event_id=args.get("id", ""),
    )


def _handle_reminders(args: dict[str, Any], **_: Any) -> str:
    return reminders_tool(
        args.get("action", "list"),
        list_name=args.get("list", ""),
        limit=args.get("limit", _REMINDER_LIST_DEFAULT),
        include_completed=bool(args.get("include_completed", False)),
        title=args.get("title", ""),
        body=args.get("body", ""),
        due=args.get("due"),
        priority=args.get("priority", 0),
        reminder_id=args.get("id", ""),
        name=args.get("name", ""),
    )


registry.register(
    name="notes",
    toolset="prism_pim_tools",
    schema={
        "name": "notes",
        "description": (
            "Apple Notes: list recent notes, search by text, read one note, create a note in a "
            "folder, append text, or delete a note by id/name. Listing scans at most 5000 notes "
            "and returns the newest ones; deleted notes («Недавно удалённые») are excluded from "
            "list, search and read by name. "
            "Listing, search and reading run immediately; create, "
            "append and delete require a one-time confirmation in Prism (delete moves the note "
            "to «Недавно удалённые» and is verified by re-reading the note; a note that is still "
            "present returns ok=false with code delete_not_confirmed). purge permanently removes a "
            "note already in «Недавно удалённые» and requires confirm=true plus a confirmation "
            "card; recovery is impossible. A live note is refused with purge_not_in_trash, so "
            "call delete first. Every record carries folder (localized: «Заметки» / "
            "«Недавно удалённые» on a Russian system) and folder_id (\"Notes\" / "
            "\"RecentlyDeleted\"; null for a custom folder), or folder=null with folder_error "
            "when Notes does not report it. Body "
            "and text keep real line breaks as separate paragraphs; "
            "literal \\n escapes are normalized when the value has no real line break. macOS asks "
            "for Automation permission on first use; a refusal returns permission_denied with "
            "instructions. A five-second probe plus one eight-second retry returns "
            "automation_permission_required for a missing grant; the 45-second silence stays "
            "the fallback (permission_pending, then osascript_timeout). AppleScript is bounded "
            "to 45 seconds."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["list", "search", "read", "create", "append", "delete", "purge"],
                    "default": "list",
                },
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": _NOTES_LIST_LIMIT,
                    "default": _NOTES_LIST_DEFAULT,
                    "description": "Maximum notes to return (list/search).",
                },
                "query": {"type": "string", "description": "Text to find in note titles and bodies (search)."},
                "id": {"type": "string", "description": "Exact note id, e.g. x-coredata://… (read/append/delete/purge)."},
                "name": {"type": "string", "description": "Note title; newest match wins (read/append/delete/purge)."},
                "title": {"type": "string", "description": "Title of the new note (create)."},
                "body": {"type": "string", "description": "Plain-text body of the new note; line breaks become paragraphs (create)."},
                "folder": {"type": "string", "description": "Target Notes folder; default folder when empty (create)."},
                "text": {"type": "string", "description": "Text appended as a new paragraph (append)."},
                "include_html": {"type": "boolean", "default": False, "description": "Include the raw HTML body (read)."},
                "confirm": {
                    "type": "boolean",
                    "default": False,
                    "description": (
                        "purge only: must be true. Permanently deletes a note from "
                        "«Недавно удалённые»; recovery is impossible."
                    ),
                },
            },
            "required": ["action"],
            "additionalProperties": False,
        },
    },
    handler=_handle_notes,
    emoji="📝",
)

registry.register(
    name="calendar",
    toolset="prism_pim_tools",
    schema={
        "name": "calendar",
        "description": (
            "Apple Calendar: list events that start in a date range with their calendar, start, "
            "end and uid, schedule one event with a title, start, end, calendar and notes, or "
            "delete one event by uid (id) or by exact title plus date (start, optionally "
            "calendar). "
            "Listing runs immediately; creating and deleting an event require a one-time "
            "confirmation in Prism. A delete is verified by re-reading the uid and succeeds "
            "only when the event is really gone; otherwise the answer is ok=false with "
            "delete_not_confirmed. An ambiguous title match returns calendar_event_ambiguous "
            "with candidates instead of deleting the first one. A calendar that cannot store "
            "normal events (the Reminders-backed «Запланированные напоминания», Birthdays, "
            "Holidays, Siri Suggestions) returns calendar_cannot_host_events with an "
            "explanation and another-calendar hint; available_calendars for create excludes "
            "read-only calendars and names them in blocked_calendars with a reason. macOS asks "
            "for Automation permission on first use; a refusal returns "
            "permission_denied with instructions. If Calendar.app itself cannot launch, Prism "
            "first tries `open -b com.apple.iCal` and then `open /System/Applications/Calendar.app`, "
            "waiting up to eight seconds for each, and retries once; only after both attempts "
            "fail is the code calendar_app_unavailable, with launch_attempts and a diagnosis "
            "(including a LaunchServices code when macOS reports one) and an lsregister repair "
            "hint. A five-second probe plus one eight-second retry returns "
            "automation_permission_required for a missing grant; the 45-second silence stays the "
            "fallback (permission_pending, then osascript_timeout). AppleScript is bounded to 45 "
            "seconds. Recurring series are matched by their series start date."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["list", "create", "delete"],
                    "default": "list",
                },
                "start": {
                    "type": "string",
                    "description": (
                        "Range/event start: 2026-11-14T10:00, 2026-11-14, or 14.11.2026 10:00. "
                        "For delete by title this is the event date; a bare date matches the whole day."
                    ),
                },
                "end": {
                    "type": "string",
                    "description": "Range/event end. List default: start + 7 days. Create default: start + 1 hour.",
                },
                "calendar": {"type": "string", "description": "Calendar name (required for create; narrows delete)."},
                "id": {
                    "type": "string",
                    "description": "Exact event uid (delete); when both id and title are given, id wins.",
                },
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": _CALENDAR_EVENT_LIMIT,
                    "default": _CALENDAR_EVENT_DEFAULT,
                    "description": "Maximum events to return (list).",
                },
                "title": {"type": "string", "description": "Event summary (create)."},
                "notes": {"type": "string", "description": "Event notes/description (create)."},
                "location": {"type": "string", "description": "Event location (create)."},
                "all_day": {"type": "boolean", "default": False, "description": "Create an all-day event."},
            },
            "required": ["action"],
            "additionalProperties": False,
        },
    },
    handler=_handle_calendar,
    emoji="📅",
)

registry.register(
    name="reminders",
    toolset="prism_pim_tools",
    schema={
        "name": "reminders",
        "description": (
            "Apple Reminders: list reminders (all lists or one list, completed hidden by default) "
            "with due date, priority and completion state, create a reminder with an optional due "
            "date and priority, mark one completed, or delete one by id or exact name. Listing runs "
            "immediately; create, complete and delete require a one-time confirmation in Prism. "
            "Delete is permanent (Reminders has no trash) and is verified by re-reading the id; a "
            "reminder that survives returns ok=false with delete_not_confirmed. A date without a time "
            "defaults to 09:00 local and is reported back. macOS asks for Automation permission on "
            "first use; a refusal returns permission_denied with instructions. If Reminders itself "
            "cannot launch (-600/-10827/-2753), Prism first tries `open -b com.apple.reminders` and "
            "then `open /System/Applications/Reminders.app`, waiting up to eight seconds for each, "
            "and retries once; only after both attempts fail does it return app_unavailable with "
            "launch_attempts and an lsregister hint. A five-second probe "
            "plus one eight-second retry returns automation_permission_required for a missing "
            "grant; the 45-second silence stays the fallback (permission_pending, then "
            "osascript_timeout). AppleScript is bounded to 45 seconds."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["list", "create", "complete", "delete"], "default": "list"},
                "list": {
                    "type": "string",
                    "description": "Reminders list name; all lists when empty (list/create/complete/delete).",
                },
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": _REMINDER_LIST_LIMIT,
                    "default": _REMINDER_LIST_DEFAULT,
                    "description": "Maximum reminders to return (list).",
                },
                "include_completed": {
                    "type": "boolean",
                    "default": False,
                    "description": "Include completed reminders (list).",
                },
                "title": {"type": "string", "description": "Reminder title (create)."},
                "body": {"type": "string", "description": "Notes attached to the reminder (create)."},
                "due": {
                    "type": "string",
                    "description": (
                        "Due date: 2026-11-14T10:00, 2026-11-14, or 14.11.2026 10:00 (create). "
                        "A date without time is due at 09:00 local."
                    ),
                },
                "priority": {
                    "type": "integer",
                    "minimum": 0,
                    "maximum": 9,
                    "default": 0,
                    "description": "0 none, 1–4 high, 5 medium, 6–9 low (create).",
                },
                "id": {"type": "string", "description": "Exact reminder id, e.g. x-apple-reminder://… (complete/delete)."},
                "name": {"type": "string", "description": "Exact reminder title; first open match wins (complete/delete)."},
            },
            "required": ["action"],
            "additionalProperties": False,
        },
    },
    handler=_handle_reminders,
    emoji="🔔",
)

__all__ = [
    "calendar_tool",
    "notes_tool",
    "reminders_tool",
    "PimToolError",
    # Shared with tools.prism_contacts_tool: the bounded Automation probe.
    "AutomationProbe",
    "automation_evidence",
    "automation_is_proven",
    "automation_probe_script",
    "mark_automation_proven",
    "probe_automation",
    "working_apps_evidence",
    # Shared with tools.prism_contacts_tool: app launch recovery.
    "AppLaunch",
    "app_launch_diagnosis",
    "app_unavailable_message",
    "ensure_app_launched",
    "run_open",
]
