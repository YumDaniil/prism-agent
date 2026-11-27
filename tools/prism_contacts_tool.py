"""Prism contacts: read-only search and lookup through Apple Contacts.

Every request is one bounded ``osascript`` run (45 s), repeated once for ten
seconds when the first bound expires, after a first-use Automation probe.  User
values are passed as argv items, never interpolated into the script and never
through a shell, so a contact named ``"; do shell script …`` is just a string to
AppleScript.

The scripts speak a small tabular protocol on stdout: records are separated by
linefeed, fields by the ASCII unit separator (``0x1f``) and the values inside a
field (phones, emails) by the ASCII record separator (``0x1e``).  Line breaks
inside a value are flattened by AppleScript, so parsing never depends on a
locale-specific format.

Read-only: the tool has no create, edit or delete action.  A missing macOS
Automation grant is reported as ``automation_permission_required`` (two silent
probes, at most ~15 s) or ``permission_denied`` when macOS answers with a TCC
code, with the exact settings path instead of a raw AppleScript code.
"""

from __future__ import annotations

import json
import re
import subprocess
import threading
import time
from typing import Any

from tools import prism_pim_tools as pim
from tools.prism_daily_common import is_macos, run_osascript
from tools.registry import registry

_CONTACTS_APP = "Contacts"
_APP_LABEL = "Контакты"
# Contacts can block behind a TCC sheet or a syncing store; a tool call must
# never park the agent thread, so every script is bounded on purpose.  The
# bound is generous because the first Apple event may wait behind the macOS
# Automation consent dialog.
_OSASCRIPT_TIMEOUT = 45.0
#: A second timeout for Contacts inside this window is a stuck Apple event,
#: not a consent dialog the user has not answered yet.
_TIMEOUT_REPEAT_WINDOW = 900.0
_TIMEOUT_STATE: dict[str, float] = {}
_TIMEOUT_LOCK = threading.Lock()
_FIELD = "\x1f"  # ASCII unit separator
_MULTI = "\x1e"  # ASCII record separator: phones/emails inside one field

_LIST_DEFAULT = 20
_LIST_LIMIT = 200
_SEARCH_DEFAULT = 20
_SEARCH_LIMIT = 200
_QUERY_LIMIT = 300
_NAME_LIMIT = 300

_PERMISSION_INSTRUCTION = (
    "Откройте «Системные настройки» → «Конфиденциальность и безопасность» → "
    "«Автоматизация» и разрешите Prism (или терминалу, из которого он запущен) "
    "управлять Контактами. Если в разделе «Контакты» доступ для Prism выключен, "
    "включите и его. После изменения разрешения повторите запрос."
)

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


class ContactsToolError(Exception):
    """A Contacts failure with a stable machine code and Russian text."""

    def __init__(self, code: str, message: str, **extra: Any) -> None:
        self.code = code
        self.message = message
        self.extra = extra
        super().__init__(message)


def _json_error(action: str, code: str, message: str, **extra: Any) -> str:
    return json.dumps(
        {"ok": False, "action": action, "error": message, "code": code, **extra},
        ensure_ascii=False,
    )


def _error_from_exception(exc: BaseException, action: str) -> str:
    if isinstance(exc, ContactsToolError):
        return _json_error(action, exc.code, exc.message, **exc.extra)
    return _json_error(action, "contacts_failed", f"Не удалось выполнить действие: {exc}")


def _permission_message() -> str:
    return (
        f"Нет доступа к приложению «{_APP_LABEL}»: macOS не разрешила автоматизацию. "
        f"{_PERMISSION_INSTRUCTION}"
    )


def _osascript_error_detail(result: subprocess.CompletedProcess[str]) -> str:
    return (result.stderr or result.stdout or "").strip() or f"код {result.returncode}"


def _timeout_error() -> ContactsToolError:
    """Diagnose two consecutive Contacts timeouts: pending sheet vs hung event.

    ``_run`` already repeated the read once with a short bound, so both
    timeouts happened before this answer.
    """
    now = time.monotonic()
    with _TIMEOUT_LOCK:
        previous = _TIMEOUT_STATE.get(_CONTACTS_APP)
        first_silence = previous is None or (now - previous) > _TIMEOUT_REPEAT_WINDOW
        _TIMEOUT_STATE[_CONTACTS_APP] = now
    seconds = int(_OSASCRIPT_TIMEOUT)

    if first_silence:
        return ContactsToolError(
            "permission_pending",
            (
                f"osascript не ответил за {seconds} с, и автоматический повтор за "
                f"{pim.AUTOMATIC_RETRY_TIMEOUT:g} с тоже не ответил. Похоже, macOS ждёт "
                "подтверждения Автоматизации для приложения «Контакты»: диалог разрешения мог "
                f"открыться позади других окон. {_PERMISSION_INSTRUCTION} Затем нажмите "
                "«Повторить» в Prism."
            ),
            app=_CONTACTS_APP,
            instruction=_PERMISSION_INSTRUCTION,
            hint=(
                "Проверьте, не висит ли диалог «Prism хочет управлять приложением «Контакты»», "
                "разрешите доступ в разделе «Автоматизация» и нажмите «Повторить» в Prism."
            ),
            retry=True,
            retry_label="Повторить",
            retryable=True,
            timeout_seconds=seconds,
            diagnosis="permission_dialog_pending",
        )
    return ContactsToolError(
        "osascript_timeout",
        (
            f"osascript не ответил за {seconds} с повторно. Разрешение Автоматизации уже "
            "запрашивалось ранее, поэтому это не ожидание диалога, а зависший Apple Event "
            "приложения «Контакты». Перезапустите приложение и повторите."
        ),
        app=_CONTACTS_APP,
        hint="Выйдите из «Контактов» и откройте снова; если не помогает — перезагрузите Mac.",
        retry=True,
        retry_label="Повторить",
        retryable=True,
        timeout_seconds=seconds,
        diagnosis="apple_event_hung",
    )


def _automation_error(
    working_apps: list[str], *, detail: str = "", refused: bool = False
) -> ContactsToolError:
    """Typed "no Automation grant" answer with the settings path and proof.

    ``refused`` means macOS answered with a TCC code; otherwise both probes
    stayed silent.  No restart is advised: a restart cannot grant a permission
    that was never given.
    """
    if refused:
        cause = "macOS отказала в Apple event: разрешение Automation для «Контактов» не выдано."
    else:
        cause = (
            f"Apple event к «Контактам» не ответил ни за {pim.AUTOMATION_PROBE_TIMEOUT:g} с, "
            f"ни за повторные {pim.AUTOMATION_RETRY_TIMEOUT:g} с — macOS держит его за "
            "невыданным разрешением Automation."
        )
    if working_apps:
        if len(working_apps) == 1:
            joined, verb = working_apps[0], "отвечает"
        else:
            joined = ", ".join(working_apps[:-1]) + " и " + working_apps[-1]
            verb = "отвечают"
        proof = (
            f"При этом {joined} {verb} на Apple event, значит Prism разрешено управлять "
            "другими приложениями и дело именно в разрешении для «Контактов»."
        )
    elif refused:
        proof = "Другие приложения проверить не удалось, но macOS прямо отказала в Apple event."
    else:
        proof = (
            "Другие приложения сейчас не ответили, поэтому проверьте галку Automation "
            "для «Контактов» — это самый вероятный источник тишины."
        )
    return ContactsToolError(
        "automation_permission_required",
        f"{cause} {proof} {_PERMISSION_INSTRUCTION}",
        app=_CONTACTS_APP,
        instruction=_PERMISSION_INSTRUCTION,
        settings_url=pim.AUTOMATION_SETTINGS_URL,
        working_apps=working_apps,
        proof=proof,
        hint=(
            "Включите галку «Контакты» для Prism в разделе «Автоматизация» и повторите "
            "запрос — дополнительных действий не требуется."
        ),
        diagnosis="automation_permission_missing",
        detail=(detail or "")[:500],
        retry=True,
        retry_label="Повторить",
        retryable=True,
        restart_required=False,
        probe_timeout_seconds=pim.AUTOMATION_PROBE_TIMEOUT,
        retry_timeout_seconds=pim.AUTOMATION_RETRY_TIMEOUT,
        probe_budget_seconds=pim.AUTOMATION_PROBE_BUDGET,
    )


def _ensure_automation() -> None:
    """Fail fast when Contacts probably has no Automation grant.

    The shared helper makes the fast five-second probe and one eight-second
    retry that covers a cold Contacts launch.  If the retry answers, the real
    request runs and the grant is cached; two silences return
    ``automation_permission_required`` in at most 14.5 s instead of waiting
    45 s.  A non-permission probe error (missing/damaged app) returns normally
    so the real script keeps its own diagnosis.
    """
    try:
        outcome = pim.probe_automation(_CONTACTS_APP)
    except pim.PimToolError as exc:
        code = "osascript_missing" if exc.code == "osascript_missing" else "osascript_failed"
        raise ContactsToolError(code, exc.message) from None
    if outcome.answered:
        return
    if outcome.refused:
        raise _automation_error(
            pim.working_apps_evidence(_CONTACTS_APP),
            detail=outcome.detail,
            refused=True,
        )
    if outcome.detail:
        # A non-permission probe error (missing/damaged app) is not a grant
        # answer; the real script keeps its own diagnosis.
        return
    working = pim.automation_evidence(_CONTACTS_APP, outcome.planned_seconds)
    raise _automation_error(working)


def _app_unavailable_error(detail: str, launch: pim.AppLaunch) -> ContactsToolError:
    """Terminal Contacts launch error with the two-attempt record."""
    diagnosis = pim.app_launch_diagnosis(
        _CONTACTS_APP,
        detail,
        launch_attempts=launch.attempts,
        launch_cached=launch.cached,
    )
    extras = {key: value for key, value in diagnosis.items() if key != "app"}
    return ContactsToolError(
        "app_unavailable",
        pim.app_unavailable_message(diagnosis),
        app=_CONTACTS_APP,
        detail=detail[:500],
        **extras,
    )


def _run_once(script: list[str], arguments: list[str], *, timeout: float) -> subprocess.CompletedProcess[str]:
    """One bounded Contacts run with the shared missing/failed mapping."""
    try:
        return run_osascript(script, arguments, timeout=timeout)
    except FileNotFoundError:
        raise ContactsToolError("osascript_missing", "В системе не найден osascript") from None
    except OSError as exc:
        raise ContactsToolError("osascript_failed", f"Не удалось запустить osascript: {exc}") from None


def _run(script: list[str], arguments: list[str]) -> str:
    """Run one AppleScript and return stdout; map every failure to a typed error.

    -600/-10827/-2753 means Contacts did not launch.  Before reporting it,
    Prism runs one bounded recovery: ``open -b com.apple.AddressBook`` then
    ``open /System/Applications/Contacts.app``, each followed by an
    eight-second readiness probe.  When either answers, the real script is
    retried once; only two real failures return ``app_unavailable``.

    A read that exceeds the 45-second bound is repeated once with
    ``pim.AUTOMATIC_RETRY_TIMEOUT`` (10 s).  The first Contacts read after a
    cold launch can miss the long bound while the store is still loading and
    answer instantly on the warm repeat; that success proves the grant and its
    data is returned.  Only two timeouts are reported as
    ``permission_pending``.
    """
    if not is_macos():
        raise ContactsToolError("platform_unsupported", "Инструмент доступен только в macOS")
    # First use in this process: the shared probe separates a cold launch from
    # a missing Automation grant without ever waiting 45 s for the permission
    # answer.
    if not pim.automation_is_proven(_CONTACTS_APP):
        _ensure_automation()

    launch = pim.AppLaunch(False, False, ())
    for attempt in (1, 2):
        try:
            result = _run_once(script, arguments, timeout=_OSASCRIPT_TIMEOUT)
        except subprocess.TimeoutExpired:
            try:
                result = _run_once(script, arguments, timeout=pim.AUTOMATIC_RETRY_TIMEOUT)
            except subprocess.TimeoutExpired:
                raise _timeout_error() from None
            # The warm repeat answered: the grant and the data are real.
            pim.mark_automation_proven(_CONTACTS_APP)

        with _TIMEOUT_LOCK:
            _TIMEOUT_STATE.pop(_CONTACTS_APP, None)

        if result.returncode == 0:
            # A successful real call is as good a proof of the grant as the probe.
            pim.mark_automation_proven(_CONTACTS_APP)
            return result.stdout or ""

        detail = _osascript_error_detail(result)
        lowered = detail.lower()
        if any(marker in lowered for marker in _PERMISSION_MARKERS):
            raise ContactsToolError(
                "permission_denied",
                _permission_message(),
                app=_CONTACTS_APP,
                instruction=_PERMISSION_INSTRUCTION,
                settings_url=pim.AUTOMATION_SETTINGS_URL,
                restart_required=False,
                detail=detail[:500],
            )
        if any(marker in lowered for marker in _APP_MISSING_MARKERS):
            if attempt == 1:
                launch = pim.ensure_app_launched(_CONTACTS_APP)
                if launch.launched:
                    continue
            raise _app_unavailable_error(detail, launch)
        raise ContactsToolError(
            "osascript_failed",
            f"AppleScript завершился с ошибкой: {detail[:500]}",
            app=_CONTACTS_APP,
        )
    raise ContactsToolError(  # pragma: no cover - the loop always returns or raises
        "osascript_failed",
        "AppleScript завершился без ответа",
        app=_CONTACTS_APP,
    )


def _clean_multi(value: str) -> list[str]:
    """Split one multi-value field, dropping empty entries and duplicates."""
    seen: list[str] = []
    for item in value.split(_MULTI):
        text = item.strip()
        if text and text not in seen:
            seen.append(text)
    return seen


def _parse_contacts(output: str) -> list[dict[str, Any]]:
    """Parse the linefeed/unit-separator table into contact dicts."""
    contacts: list[dict[str, Any]] = []
    for line in output.replace("\r\n", "\n").split("\n"):
        if not line.strip():
            continue
        fields = line.split(_FIELD)
        while len(fields) < 5:
            fields.append("")
        contacts.append({
            "id": fields[0].strip(),
            "name": fields[1].strip(),
            "organization": fields[2].strip(),
            "phones": _clean_multi(fields[3]),
            "emails": _clean_multi(fields[4]),
        })
    return contacts


def _sort_contacts(contacts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(
        contacts,
        key=lambda item: ((item.get("name") or item.get("organization") or "").casefold(), item.get("id") or ""),
    )


def _parse_get(output: str) -> dict[str, Any]:
    """Parse the single ``OK``/``ERR`` record returned by the get script."""
    fields = output.rstrip("\r\n").split(_FIELD) if output.strip() else []
    if len(fields) >= 2 and fields[0] == "ERR":
        raise ContactsToolError("contact_not_found", "Контакт не найден", app=_CONTACTS_APP)
    if len(fields) < 6 or fields[0] != "OK":
        raise ContactsToolError(
            "osascript_failed",
            "AppleScript вернул неожиданный ответ при чтении контакта",
            app=_CONTACTS_APP,
        )
    return {
        "id": fields[1].strip(),
        "name": fields[2].strip(),
        "organization": fields[3].strip(),
        "phones": _clean_multi(fields[4]),
        "emails": _clean_multi(fields[5]),
    }


def _limit(value: Any, *, default: int, maximum: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(1, min(number, maximum))


def _phone_variants(query: str) -> list[str]:
    """The query as typed plus a digits-only form, so ``+7 (999) 123-45-67``
    still matches a number stored as ``79991234567``.  AppleScript matches
    substrings inside the stored value; it never normalizes it."""
    variants = [query]
    digits = re.sub(r"\D", "", query)
    if len(digits) >= 3 and digits != query:
        variants.append(digits)
        if len(digits) == 11 and digits.startswith("8"):
            variants.append("7" + digits[1:])
        elif len(digits) == 11 and digits.startswith("7"):
            variants.append("8" + digits[1:])
    unique: list[str] = []
    for variant in variants:
        if variant and variant not in unique:
            unique.append(variant)
    return unique[:3]


# ── AppleScript ──────────────────────────────────────────────────────────────

# One shared record builder keeps list/search/get byte-compatible.  Values are
# flattened to one line inside AppleScript: the Python parser uses linefeed as
# the record boundary and a raw newline in a name would corrupt the table.
_CONTACTS_HELPERS = [
    "on personRecord(p, d, sep)",
    "set pid to \"\"",
    "set pname to \"\"",
    "set porg to \"\"",
    "set phonesText to \"\"",
    "set emailsText to \"\"",
    # Contacts-specific terms (organization/phones/emails) only resolve inside
    # a tell block: the handler runs outside the caller's tell, so it opens its
    # own. Without it every property read fails into the empty-string fallback.
    "tell application \"Contacts\"",
    "try",
    "set pid to id of p as text",
    "end try",
    "try",
    "set pname to name of p as text",
    "end try",
    "try",
    "set rawOrg to organization of p",
    "if rawOrg is not missing value then set porg to rawOrg as text",
    "end try",
    "try",
    "repeat with ph in phones of p",
    "set pv to my oneLine(value of ph as text)",
    "if pv is not \"\" then set phonesText to phonesText & pv & sep",
    "end repeat",
    "end try",
    "try",
    "repeat with em in emails of p",
    "set ev to my oneLine(value of em as text)",
    "if ev is not \"\" then set emailsText to emailsText & ev & sep",
    "end repeat",
    "end try",
    "end tell",
    "return pid & d & my oneLine(pname) & d & my oneLine(porg) & d & phonesText & d & emailsText",
    "end personRecord",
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

_CONTACTS_LIST_SCRIPT = [
    "on run argv",
    "set maxCount to (item 1 of argv) as integer",
    "set d to character id 31",
    "set sep to character id 30",
    "set out to \"\"",
    "set i to 0",
    "tell application \"Contacts\"",
    "repeat with p in every person",
    "if i \u2265 maxCount then exit repeat",
    "set out to out & my personRecord(p, d, sep) & linefeed",
    "set i to i + 1",
    "end repeat",
    "end tell",
    "return out",
    "end run",
] + _CONTACTS_HELPERS

# ``whose value of phones contains`` / ``emails`` are server-side filters in
# Contacts; each one is wrapped in ``try`` because an older address book can
# reject a nested-property whose clause, and losing one field's hits must not
# lose the whole search.
_CONTACTS_SEARCH_SCRIPT = [
    "on run argv",
    "set maxCount to (item 1 of argv) as integer",
    "set doScan to item 2 of argv",
    "set digitNeedle to item 3 of argv",
    "set d to character id 31",
    "set sep to character id 30",
    "set out to \"\"",
    "set i to 0",
    "set seenIds to {}",
    "set hits to {}",
    "tell application \"Contacts\"",
    "repeat with searchArg in (items 4 thru -1 of argv)",
    "set searchText to searchArg as text",
    "if searchText is not \"\" then",
    "try",
    "set hits to hits & (every person whose name contains searchText)",
    "end try",
    "try",
    "set hits to hits & (every person whose organization contains searchText)",
    "end try",
    "try",
    "set hits to hits & (every person whose value of phones contains searchText)",
    "end try",
    "try",
    "set hits to hits & (every person whose value of emails contains searchText)",
    "end try",
    "end if",
    "end repeat",
    # A number typed without separators does not occur as a substring of a
    # stored "+7 (999) 123-45-67", so the fast whose-filter misses it.  Only
    # then (and only for a digits-only query) walk a bounded prefix of the
    # address book and compare digits.
    "if (count of hits) is 0 and doScan is \"1\" and digitNeedle is not \"\" then",
    "set scanned to 0",
    "repeat with p in every person",
    "if scanned \u2265 400 then exit repeat",
    "set scanned to scanned + 1",
    "try",
    "if my phoneDigits(p) contains digitNeedle then set end of hits to p",
    "end try",
    "end repeat",
    "end if",
    "repeat with p in hits",
    "if i \u2265 maxCount then exit repeat",
    "set pid to \"\"",
    "try",
    "set pid to id of p as text",
    "end try",
    "if seenIds does not contain pid then",
    "set end of seenIds to pid",
    "set out to out & my personRecord(p, d, sep) & linefeed",
    "set i to i + 1",
    "end if",
    "end repeat",
    "end tell",
    "return out",
    "end run",
    "on phoneDigits(p)",
    "set out to \"\"",
    "tell application \"Contacts\"",
    "try",
    "repeat with ph in phones of p",
    "set out to out & my digitsOf(value of ph as text) & \"|\"",
    "end repeat",
    "end try",
    "end tell",
    "return out",
    "end phoneDigits",
    "on digitsOf(t)",
    "set out to \"\"",
    "repeat with ch in characters of t",
    "set c to ch as text",
    "if \"0123456789\" contains c then set out to out & c",
    "end repeat",
    "return out",
    "end digitsOf",
] + _CONTACTS_HELPERS

_CONTACTS_GET_SCRIPT = [
    "on run argv",
    "set theId to item 1 of argv",
    "set theName to item 2 of argv",
    "set d to character id 31",
    "set sep to character id 30",
    "set found to false",
    "set p to missing value",
    "tell application \"Contacts\"",
    "if theId is not \"\" then",
    "try",
    "set p to person id theId",
    "set found to true",
    "end try",
    "end if",
    "if not found and theName is not \"\" then",
    "try",
    "set p to first person whose name is theName",
    "set found to true",
    "end try",
    "end if",
    "if not found then return \"ERR\" & d & \"contact_not_found\"",
    "return \"OK\" & d & my personRecord(p, d, sep)",
    "end tell",
    "end run",
] + _CONTACTS_HELPERS


# ── tool ─────────────────────────────────────────────────────────────────────

def contacts_tool(
    action: str = "list",
    query: str = "",
    limit: Any = _LIST_DEFAULT,
    contact_id: str = "",
    name: str = "",
) -> str:
    """Search, list or read Apple contacts (read-only)."""
    verb = str(action or "list").strip().lower()
    try:
        if verb == "list":
            return _list_contacts(limit)
        if verb == "search":
            return _search_contacts(query, limit)
        if verb == "get":
            return _get_contact(contact_id, name)
        return _json_error(
            verb,
            "action_invalid",
            f"Неизвестное действие: {action}. Допустимо: search, list, get.",
        )
    except ContactsToolError as exc:
        return _error_from_exception(exc, verb)
    except Exception as exc:  # pragma: no cover - defensive
        return _error_from_exception(exc, verb)


def _list_contacts(limit: Any) -> str:
    count = _limit(limit, default=_LIST_DEFAULT, maximum=_LIST_LIMIT)
    output = _run(_CONTACTS_LIST_SCRIPT, [str(count)])
    contacts = _sort_contacts(_parse_contacts(output))[:count]
    return json.dumps(
        {"ok": True, "action": "list", "count": len(contacts), "contacts": contacts},
        ensure_ascii=False,
    )


def _search_contacts(query: Any, limit: Any) -> str:
    text = str(query or "").strip()
    if not text:
        return _json_error("search", "query_required", "Укажите имя, телефон или email для поиска")
    if len(text) > _QUERY_LIMIT:
        return _json_error(
            "search",
            "query_too_long",
            f"Поисковый запрос длиннее {_QUERY_LIMIT} символов",
        )
    count = _limit(limit, default=_SEARCH_DEFAULT, maximum=_SEARCH_LIMIT)
    variants = _phone_variants(text)
    digits = re.sub(r"\D", "", text)
    # Only a query with at least five digits can be missed by the substring
    # filter when the stored number uses different separators.
    scan = "1" if len(digits) >= 5 else "0"
    output = _run(
        _CONTACTS_SEARCH_SCRIPT,
        [str(count), scan, digits if scan == "1" else "", *variants],
    )
    contacts = _sort_contacts(_parse_contacts(output))[:count]
    return json.dumps(
        {"ok": True, "action": "search", "query": text, "count": len(contacts), "contacts": contacts},
        ensure_ascii=False,
    )


def _get_contact(contact_id: Any, name: Any) -> str:
    identifier = str(contact_id or "").strip()
    full_name = str(name or "").strip()
    if len(identifier) > _NAME_LIMIT:
        return _json_error("get", "id_too_long", f"Идентификатор контакта длиннее {_NAME_LIMIT} символов")
    if len(full_name) > _NAME_LIMIT:
        return _json_error("get", "name_too_long", f"Имя контакта длиннее {_NAME_LIMIT} символов")
    if not identifier and not full_name:
        return _json_error("get", "name_required", "Укажите id или точное имя контакта")
    output = _run(_CONTACTS_GET_SCRIPT, [identifier, full_name])
    contact = _parse_get(output)
    return json.dumps({"ok": True, "action": "get", "contact": contact}, ensure_ascii=False)


def _handle_contacts(args: dict[str, Any], **_: Any) -> str:
    return contacts_tool(
        action=args.get("action", "list"),
        query=args.get("query", ""),
        limit=args.get("limit", _LIST_DEFAULT),
        contact_id=args.get("id", ""),
        name=args.get("name", ""),
    )


_SCHEMA = {
    "name": "contacts",
    "description": (
        "Apple Contacts (read-only): search, find and locate contacts by name, organization, "
        "phone or email; a contact lookup returns the name, organization, phone numbers and "
        "email addresses. List contacts with a limit, or read one contact by exact id or exact "
        "full name. Listing returns at most 200 entries. Phone search matches a "
        "fragment of the stored number as typed; a digits-only number also matches formatted "
        "numbers within the first 400 contacts. macOS asks for "
        "Automation permission on first use; a refusal returns permission_denied with "
        "instructions for System Settings. If Contacts itself cannot launch "
        "(-600/-10827/-2753), Prism first tries `open -b com.apple.AddressBook` and then "
        "`open /System/Applications/Contacts.app`, waiting up to eight seconds for each, and "
        "retries once; only after both attempts fail does it return app_unavailable with "
        "launch_attempts and an lsregister hint. On first use a five-second probe checks the grant "
        "and one eight-second retry covers a cold Contacts launch; two silences return "
        "automation_permission_required within 15 seconds instead of waiting for the real "
        "script. A 45-second silence of the real script after a successful probe returns "
        "permission_pending (a consent sheet is probably waiting) and a repeat silence returns "
        "osascript_timeout. AppleScript is bounded to 45 seconds. The tool "
        "never creates, edits or deletes contacts."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["search", "list", "get"],
                "default": "list",
                "description": "search by query, list recent contacts, or get one contact.",
            },
            "query": {
                "type": "string",
                "description": "Name, organization, phone fragment or email fragment (search).",
            },
            "limit": {
                "type": "integer",
                "minimum": 1,
                "maximum": _SEARCH_LIMIT,
                "default": _LIST_DEFAULT,
                "description": "Maximum contacts to return (list/search).",
            },
            "id": {
                "type": "string",
                "description": "Exact contact id, e.g. 0A1B2C3D-…:ABPerson (get).",
            },
            "name": {
                "type": "string",
                "description": "Exact full contact name; first match wins (get).",
            },
        },
        "required": ["action"],
        "additionalProperties": False,
    },
}


registry.register(
    name="contacts",
    toolset="prism_pim_tools",
    schema=_SCHEMA,
    handler=_handle_contacts,
    description="Read Apple contacts by name, phone, email or organization.",
    emoji="👤",
)

__all__ = [
    "ContactsToolError",
    "contacts_tool",
    "_CONTACTS_GET_SCRIPT",
    "_CONTACTS_LIST_SCRIPT",
    "_CONTACTS_SEARCH_SCRIPT",
    "_SCHEMA",
]
