"""Prism's Keychain secret store: set/get/list/delete through macOS ``security``.

Security model:

* every value lives in the login Keychain as a generic-password item under the
  ``prism.secret.<name>`` service, account ``prism-agent``; the tool never
  writes a value to a file, a log, or an error message;
* the value is passed to ``security`` as argv (the CLI has no stdin mode) and is
  scrubbed from any captured stderr before an error is returned, so it cannot
  leak through the tool result; it is never included in the approval-card
  arguments (the card sees ``***`` and the length);
* ``get`` returns the value only with ``confirm=true``; ``set``/``delete`` also
  require ``confirm=true`` plus a live Prism approval card;
* codes: ``keychain_denied`` when macOS refuses Keychain access, when the
  person cancels the macOS consent dialog (``User canceled`` /
  ``SecKeychainItemCreateFromContent``), when the Keychain search list itself
  is broken, when the probe prints error text, when there is no login Keychain,
  or when ``security show-keychain-info`` cannot read it; ``not_found`` for a
  missing item; ``security_unavailable`` when the CLI is absent;
  ``keychain_dialog_pending`` when a visible ``SecurityAgent`` window waits
  for an answer (press Always Allow/Allow, or Cancel); and ``command_timeout``
  only when a real Keychain call hangs past its deadline (30 s for ``set`` so
  the macOS dialog can be answered; 8 s for ``get``/``list``/``delete`` so a
  read never blocks on a sheet the probe could not see) *and* the follow-up
  probe is healthy;
* every action first runs a read-only preflight with a short
  :data:`KEYCHAIN_PROBE_TIMEOUT`: ``security list-keychains`` must exit 0, keep
  stderr empty, print only paths, include a login Keychain, and
  ``security show-keychain-info <login>`` must confirm it is readable.  A
  broken search list makes item calls block until the subprocess deadline, so
  the probe turns that into an immediate ``keychain_denied`` with the
  underlying reason instead of a 30 s wait.  ``list`` runs that probe before it
  reads its metadata index, so an empty or missing index can never be reported
  as a healthy, empty store;
* before any item call the tool looks for a *visible* ``SecurityAgent`` window
  (Core Graphics window list, no Accessibility permission needed).  A window
  is the only reliable proof that a modal Keychain dialog is waiting: the
  ``SecurityAgent`` process can stay resident after its window is gone, and
  gating on the process alone used to keep every action blocked until the
  agent was killed.  When a window is up, ``set`` returns
  ``keychain_dialog_pending`` before the approval card and before any
  ``security`` item call, so it never stacks a second dialog on top; ``list``,
  ``get`` and ``delete`` answer with the same code immediately instead of
  waiting for the subprocess deadline.  The error text names the window, the
  buttons («Всегда разрешать» / «Разрешить», «Отменить») and what to do;
* every item call names the login Keychain as its last positional argument.
  Without it ``security add-generic-password`` writes to
  ``security default-keychain``, which can be a stale temporary Keychain (for
  example ``/private/tmp/prism-live.keychain-db``); macOS then opens a
  ``SecurityAgent`` password sheet for a Keychain nobody can unlock and the
  sheet outlives the killed ``security`` process.  Naming the login Keychain
  keeps the write on a Keychain that is already unlocked and readable;
* items are created by ``/usr/bin/security`` (not by ``SecItemAdd``), so the
  item ACL trusts the stable Apple-signed CLI rather than Prism's ad-hoc
  signature.  ``-U`` updates in place; a rebuilt ad-hoc Prism therefore does
  not invalidate the ACL on every launch;
* after any ``command_timeout`` the preflight is re-run: a timeout caused by a
  Keychain that is now provably broken is reported as ``keychain_denied`` with
  the probe's detail (or ``keychain_dialog_pending``), never as a bare
  timeout.

The Keychain API cannot enumerate items by service prefix.  ``list`` therefore
reads a small metadata index (names, service, timestamps — never values) that
the tool maintains under the Prism runtime directory, and confirms each entry
with ``security find-generic-password`` (attributes only, no ``-w``).
"""

from __future__ import annotations

import ctypes
import ctypes.util
import json
import os
import re
import shutil
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from tools import prism_ops_common as ops
from tools.registry import registry

COMMAND_TIMEOUT = 30.0
#: Read-only and delete calls never need the full 30 s dialog budget: they
#: either answer in well under a second or the Keychain is held by a sheet.
#: The cap keeps ``list``/``get``/``delete`` from blocking when the window
#: probe cannot see the sheet (headless session, foreign Space, older macOS).
READ_TIMEOUT = 8.0
KEYCHAIN_PROBE_TIMEOUT = 3.0
#: A SecurityAgent process older than this is treated as a stuck modal agent,
#: not one still being launched for a call in flight.
SECURITY_AGENT_MIN_AGE = 5.0
#: ``ps`` is a diagnostic, never a gate of its own; keep it on a short leash.
PROCESS_PROBE_TIMEOUT = 2.0
_MAX_LIST = 200
_DEFAULT_LIST = 50
_MAX_VALUE = 8192
_SERVICE_PREFIX = "prism.secret."
_ACCOUNT = "prism-agent"
_INDEX_VERSION = 1

_NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")

_MESSAGES: dict[str, str] = {
    "security_unavailable": (
        "Системная утилита security не найдена: хранилище секретов доступно только в macOS"
    ),
    "secret_action_invalid": (
        "Неизвестное действие «{action}» для secret_control. Доступны: set, get, list, delete."
    ),
    "secret_name_required": "Укажите имя секрета (name), например openai_api_key",
    "secret_name_invalid": (
        "Недопустимое имя секрета: {name}. Разрешены буквы, цифры, точка, дефис и "
        "подчёркивание; имя не может начинаться с дефиса."
    ),
    "secret_value_required": "Для сохранения секрета нужно непустое значение value",
    "secret_value_invalid": "Значение секрета не может содержать нулевой символ",
    "secret_value_too_long": "Значение секрета длиннее {limit} символов; сократите его",
    "secret_store_failed": "Не удалось сохранить секрет «{name}»: {detail}",
    "not_found": "Секрет «{name}» не найден в связке ключей",
    "keychain_denied": (
        "Связка ключей macOS недоступна или не разрешает доступ: проверьте, что "
        "связка ключей входа открыта и Prism разрешён доступ к ней, и повторите"
    ),
    "keychain_dialog_pending": (
        "Связка ключей macOS ждёт ответа в системном окне SecurityAgent. Оно открыто поверх "
        "всех окон, обычно по центру экрана, с иконкой замка и заголовком вида «… хочет "
        "использовать связку ключей …». Нажмите в этом окне «Всегда разрешать» (Always "
        "Allow), а если такой кнопки нет — «Разрешить» (Allow). Если окно просит пароль "
        "связки ключей, введите пароль учётной записи Mac и нажмите «OK»; если пароль "
        "неизвестен, нажмите «Отменить» (Cancel). Закройте окно и повторите операцию — "
        "Prism не создаёт новый запрос, пока оно открыто."
    ),
    "keychain_error": "Утилита security завершилась с ошибкой (код {returncode}): {detail}",
}
ops.OPS_MESSAGES.update(_MESSAGES)

_SCHEMA = {
    "name": "secret_control",
    "description": (
        "Store and read API keys, tokens and other secrets in the macOS Keychain through the "
        "system security CLI. set writes or replaces one secret (confirm=true + Prism approval "
        "card) with security add-generic-password -U pinned to the login Keychain; get returns "
        "its value only with confirm=true; list returns names, service and timestamps (never "
        "values); delete removes one secret (confirm=true + approval card). Values are never "
        "logged. Every action runs a read-only preflight first: security list-keychains must "
        "return a non-empty, clean search list that includes the login Keychain, and security "
        "show-keychain-info must read it. Otherwise the call returns keychain_denied "
        "immediately (list never reports an empty store in that case, even with an empty or "
        "missing index). A visible SecurityAgent sheet is detected from the window list before "
        "any item call or approval card: set refuses without creating a second dialog, and "
        "list/get/delete fail fast with keychain_dialog_pending instead of blocking. The error "
        "names the window and the buttons (Always Allow / Allow, Cancel). not_found for a "
        "missing item, security_unavailable when the CLI is absent. After a timed-out item "
        "call the preflight is re-run: a bad probe becomes keychain_denied with its detail; "
        "command_timeout is returned only for a genuine hang on a healthy Keychain. A "
        "cancelled macOS dialog (User canceled) is keychain_denied."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["set", "get", "list", "delete"],
                "description": "Operation to run.",
            },
            "name": {
                "type": "string",
                "description": (
                    "Secret name, e.g. openai_api_key (letters, digits, '.', '_', '-'). "
                    "Stored under the prism.secret.<name> Keychain service."
                ),
            },
            "value": {
                "type": "string",
                "description": "set: the secret value. It is never echoed back by set or list.",
            },
            "limit": {
                "type": "integer",
                "minimum": 1,
                "maximum": _MAX_LIST,
                "default": _DEFAULT_LIST,
                "description": "list: maximum entries returned.",
            },
            "confirm": {
                "type": "boolean",
                "default": False,
                "description": (
                    "get: must be true to return the value. set/delete: must be true; the Prism "
                    "approval card is the second gate."
                ),
            },
        },
        "required": ["action"],
        "additionalProperties": False,
    },
}


def _service_for(name: str) -> str:
    return f"{_SERVICE_PREFIX}{name}"


def _validate_name(value: Any) -> str:
    name = str(value or "").strip()
    if not name:
        raise ops.OpsError("secret_name_required")
    if not _NAME_RE.fullmatch(name):
        raise ops.OpsError("secret_name_invalid", name=name[:200])
    return name


def _security_binary() -> str:
    path = shutil.which("security")
    if not path:
        raise ops.OpsError("security_unavailable")
    return path


def _parse_elapsed(text: str) -> float | None:
    """Parse a ``ps`` elapsed time (``[[DD-]hh:]mm:ss``) into seconds."""
    raw = text.strip()
    if not raw:
        return None
    days = 0
    if "-" in raw:
        day_text, raw = raw.split("-", 1)
        if not day_text.isdigit():
            return None
        days = int(day_text)
    parts = raw.split(":")
    if not 2 <= len(parts) <= 3 or not all(part.isdigit() for part in parts):
        return None
    numbers = [int(part) for part in parts]
    if len(numbers) == 2:
        hours, minutes, seconds = 0, numbers[0], numbers[1]
    else:
        hours, minutes, seconds = numbers
    return days * 86400 + hours * 3600 + minutes * 60 + seconds


def _security_agent_processes() -> list[tuple[int, int]]:
    """Return ``(pid, age_seconds)`` for stuck ``SecurityAgent`` processes.

    macOS owns the Keychain consent window in ``SecurityAgent``.  While that
    window waits for an answer every ``security`` item call blocks, which is
    exactly the state that used to surface as a bare 30-second
    ``command_timeout``.  Detection is best effort: if ``ps`` is missing, fails
    or prints something unexpected, the caller must fall back to the probe's
    own verdict instead of inventing a denial.
    """
    binary = shutil.which("ps") or "/bin/ps"
    try:
        result = ops.run_command(
            [binary, "-axo", "pid=,etime=,comm="], timeout=PROCESS_PROBE_TIMEOUT
        )
    except (ops.OpsError, OSError):
        return []
    if result.returncode != 0:
        return []
    found: list[tuple[int, int]] = []
    for line in (result.stdout or "").splitlines():
        fields = line.split(None, 2)
        if len(fields) != 3:
            continue
        pid_text, elapsed_text, command = fields
        if command.rstrip("/").rsplit("/", 1)[-1] != "SecurityAgent":
            continue
        age = _parse_elapsed(elapsed_text)
        if age is None or age < SECURITY_AGENT_MIN_AGE:
            continue
        try:
            found.append((int(pid_text), int(age)))
        except ValueError:
            continue
    return found


def _dialog_pending(agents: list[tuple[int, int]], *, context: str) -> ops.OpsError:
    pids = ", ".join(f"{pid} ({age} с)" for pid, age in agents[:4])
    return ops.OpsError(
        "keychain_dialog_pending",
        detail=f"{context}; SecurityAgent ждёт ответа: pid {pids}",
    )


def _window_dialog_pending(
    windows: list[dict[str, Any]], *, context: str
) -> ops.OpsError:
    def label(value: Any) -> str:
        if isinstance(value, float) and value.is_integer():
            return str(int(value))
        return str(value)

    described = ", ".join(
        f"окно #{label(window.get('number'))} (pid {label(window.get('pid'))})"
        for window in windows[:4]
    )
    return ops.OpsError(
        "keychain_dialog_pending",
        detail=f"{context}; SecurityAgent показывает модальное окно: {described}",
    )


# ── Core Graphics window probe ──────────────────────────────────────────────
#
# A process check alone is not proof of a dialog: SecurityAgent stays resident
# between prompts (and may keep running after its window is dismissed), so
# gating on it blocked every secret action until the agent was killed.  A
# visible window owned by SecurityAgent is the actual modal Keychain sheet.
# CGWindowListCopyWindowInfo needs no Accessibility or Screen Recording grant
# for owner/layer metadata, and it also sees windows on other Spaces.

_CG_READY = False
_CG_LIB: Any = None
_CG_CF: Any = None
_CG_KEYS: dict[str, Any] = {}
_SECURITY_AGENT_OWNERS = {"SecurityAgent", "SecurityAgentHelper"}


def _cg_load() -> bool:
    """Load CoreGraphics/CoreFoundation once; False when unavailable."""
    global _CG_READY, _CG_LIB, _CG_CF
    if _CG_READY:
        return _CG_LIB is not None
    _CG_READY = True
    if sys.platform != "darwin":
        return False
    try:
        library = ctypes.cdll.LoadLibrary(ctypes.util.find_library("CoreGraphics"))
        foundation = ctypes.cdll.LoadLibrary(ctypes.util.find_library("CoreFoundation"))
    except (OSError, TypeError):
        return False

    library.CGWindowListCopyWindowInfo.argtypes = [ctypes.c_uint32, ctypes.c_uint32]
    library.CGWindowListCopyWindowInfo.restype = ctypes.c_void_p
    foundation.CFArrayGetCount.argtypes = [ctypes.c_void_p]
    foundation.CFArrayGetCount.restype = ctypes.c_long
    foundation.CFArrayGetValueAtIndex.argtypes = [ctypes.c_void_p, ctypes.c_long]
    foundation.CFArrayGetValueAtIndex.restype = ctypes.c_void_p
    foundation.CFDictionaryGetValue.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    foundation.CFDictionaryGetValue.restype = ctypes.c_void_p
    foundation.CFStringCreateWithCString.argtypes = [
        ctypes.c_void_p,
        ctypes.c_char_p,
        ctypes.c_uint32,
    ]
    foundation.CFStringCreateWithCString.restype = ctypes.c_void_p
    foundation.CFStringGetCString.argtypes = [
        ctypes.c_void_p,
        ctypes.c_char_p,
        ctypes.c_long,
        ctypes.c_uint32,
    ]
    foundation.CFStringGetCString.restype = ctypes.c_bool
    foundation.CFNumberGetValue.argtypes = [
        ctypes.c_void_p,
        ctypes.c_int,
        ctypes.c_void_p,
    ]
    foundation.CFNumberGetValue.restype = ctypes.c_bool
    foundation.CFRelease.argtypes = [ctypes.c_void_p]

    encoding = 0x08000100  # kCFStringEncodingUTF8
    for name in (
        "kCGWindowOwnerName",
        "kCGWindowName",
        "kCGWindowLayer",
        "kCGWindowOwnerPID",
        "kCGWindowNumber",
    ):
        _CG_KEYS[name] = foundation.CFStringCreateWithCString(
            None, name.encode("utf-8"), encoding
        )
    _CG_LIB = library
    _CG_CF = foundation
    return True


def _cg_string(value: Any) -> str | None:
    if not value:
        return None
    buffer = ctypes.create_string_buffer(1024)
    if _CG_CF.CFStringGetCString(value, buffer, 1024, 0x08000100):
        return buffer.value.decode("utf-8", "replace")
    return None


def _cg_number(value: Any) -> float | None:
    if not value:
        return None
    number = ctypes.c_double()
    # kCFNumberDoubleType = 13; window ids/pid/layer are small enough to be
    # exact in a double.
    if _CG_CF.CFNumberGetValue(value, 13, ctypes.byref(number)):
        return number.value
    return None


def _cg_windows() -> list[dict[str, Any]]:
    """Return every window as ``{owner, title, layer, pid, number}``.

    ``kCGWindowListOptionAll`` includes windows on other Spaces, because a
    modal Keychain sheet on another Space still blocks every item call.
    Any failure is an empty list: detection is a fast gate, never a new
    failure mode.
    """
    if not _cg_load():
        return []
    try:
        array = _CG_LIB.CGWindowListCopyWindowInfo(16, 0)  # all, no desktop bits
        if not array:
            return []
        try:
            count = _CG_CF.CFArrayGetCount(array)
            windows: list[dict[str, Any]] = []
            for index in range(count):
                entry = _CG_CF.CFArrayGetValueAtIndex(array, index)
                if not entry:
                    continue
                windows.append({
                    "owner": _cg_string(
                        _CG_CF.CFDictionaryGetValue(
                            entry, _CG_KEYS["kCGWindowOwnerName"]
                        )
                    ),
                    "title": _cg_string(
                        _CG_CF.CFDictionaryGetValue(entry, _CG_KEYS["kCGWindowName"])
                    ),
                    "layer": _cg_number(
                        _CG_CF.CFDictionaryGetValue(entry, _CG_KEYS["kCGWindowLayer"])
                    ),
                    "pid": _cg_number(
                        _CG_CF.CFDictionaryGetValue(
                            entry, _CG_KEYS["kCGWindowOwnerPID"]
                        )
                    ),
                    "number": _cg_number(
                        _CG_CF.CFDictionaryGetValue(entry, _CG_KEYS["kCGWindowNumber"])
                    ),
                })
            return windows
        finally:
            _CG_CF.CFRelease(array)
    except Exception:  # noqa: BLE001 - the probe must never break a secret action
        return []


def _security_agent_dialogs() -> list[dict[str, Any]]:
    """Visible modal windows currently shown by ``SecurityAgent``.

    A normal app window never appears under this owner and the agent's layer
    is non-zero, so any window it owns is a Keychain sheet waiting for an
    answer.
    """
    dialogs: list[dict[str, Any]] = []
    for window in _cg_windows():
        if window.get("owner") not in _SECURITY_AGENT_OWNERS:
            continue
        layer = window.get("layer")
        if layer is not None and layer < 1:
            continue
        dialogs.append(window)
    return dialogs


def _assert_no_dialog(context: str) -> None:
    """Refuse before an item call while a SecurityAgent sheet is waiting.

    Called before the preflight, before the approval card and again right
    before an item call, so a stale sheet can never make Prism stack a second
    dialog on top of it.
    """
    windows = _security_agent_dialogs()
    if windows:
        raise _window_dialog_pending(windows, context=context)


def _probe_failed(prefix: str, exc: ops.OpsError) -> ops.OpsError:
    """Translate a failed probe subprocess into its user-facing code."""
    if exc.code == "command_timeout":
        windows = _security_agent_dialogs()
        if windows:
            return _window_dialog_pending(
                windows,
                context=f"{prefix} не ответила за {KEYCHAIN_PROBE_TIMEOUT:g} с",
            )
        agents = _security_agent_processes()
        if agents:
            return _dialog_pending(
                agents,
                context=f"{prefix} не ответила за {KEYCHAIN_PROBE_TIMEOUT:g} с",
            )
        return ops.OpsError(
            "keychain_denied",
            detail=(
                f"{prefix} не ответила за {KEYCHAIN_PROBE_TIMEOUT:g} с; "
                "связка ключей не отвечает"
            ),
        )
    return ops.OpsError(
        "keychain_denied",
        detail=f"{prefix} не выполнилась ({exc.code}): {exc.detail or exc}",
    )


def _non_path_line(stdout: str | None) -> str | None:
    """Return the first ``list-keychains`` stdout line that is not a path.

    ``security`` can exit 0 while printing a diagnostic (for example
    ``SecKeychainCopySearchList: invalid`` or a localized warning).  A real
    search list contains only quoted absolute paths, so any other line means
    the probe must not be trusted.
    """
    for raw in (stdout or "").splitlines():
        line = raw.strip().strip('"').strip()
        if line and not line.startswith(("/", "~/")):
            return line
    return None


def _login_keychain(paths: list[str]) -> str | None:
    for path in paths:
        name = path.rstrip("/").rsplit("/", 1)[-1]
        if name in {"login.keychain-db", "login.keychain"}:
            return path
    return None


def _check_login_keychain(binary: str, path: str) -> None:
    """Prove the login Keychain is readable, not merely listed.

    ``show-keychain-info`` is read-only and bounded by the same 3 s probe
    deadline.  A missing file, a locked Keychain that refuses interaction, or
    error text with exit 0 all become ``keychain_denied``; SecurityAgent still
    holding the dialog becomes ``keychain_dialog_pending``.
    """
    prefix = f"security show-keychain-info {path}"
    try:
        result = ops.run_command(
            [binary, "show-keychain-info", path], timeout=KEYCHAIN_PROBE_TIMEOUT
        )
    except ops.OpsError as exc:
        raise _probe_failed(prefix, exc) from None
    except OSError as exc:
        raise ops.OpsError(
            "keychain_denied",
            detail=f"{prefix}: {type(exc).__name__}: {exc}",
        ) from None
    text = _output(result)
    if result.returncode != 0:
        raise ops.OpsError(
            "keychain_denied",
            detail=f"{prefix}: код {result.returncode}"
            + (f"; {text[:300]}" if text else ""),
        )
    # ``security show-keychain-info`` prints its one-line answer to stdout on
    # older macOS and to stderr on macOS 26+, so accept either stream — but
    # accept exactly one well-formed line and nothing else.  Any warning or
    # error text next to it still means the probe cannot be trusted.
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        raise ops.OpsError("keychain_denied", detail=f"{prefix}: пустой ответ security")
    if len(lines) != 1 or not lines[0].casefold().startswith('keychain "'):
        raise ops.OpsError(
            "keychain_denied",
            detail=f"{prefix}: неожиданный ответ security: {text[:300]}",
        )
    if path.casefold() not in lines[0].casefold():
        raise ops.OpsError(
            "keychain_denied",
            detail=f"{prefix}: ответ не содержит путь связки ключей входа: {lines[0][:300]}",
        )


def _run_security(
    argv: list[str], *, keychain: str | None = None, read_only: bool = False
):
    """Run one ``security`` item command, optionally pinned to a Keychain.

    ``security add-generic-password`` writes to ``security default-keychain``
    unless a Keychain path is the last positional argument.  The default can
    be a stale temporary Keychain whose password sheet nobody can answer, so
    every caller that knows the login path passes it here.  The path is
    appended inside the call expression so a timed-out frame never keeps a
    second copy of an argv that may contain the secret.

    ``read_only`` caps the deadline at :data:`READ_TIMEOUT`: a read or delete
    either answers at once or the Keychain is held by a modal sheet, and
    waiting the full dialog budget would block ``list``/``get``/``delete``.
    ``set`` keeps :data:`COMMAND_TIMEOUT` because a person may legitimately
    need time to answer a login-Keychain password prompt.
    """
    timeout = min(COMMAND_TIMEOUT, READ_TIMEOUT) if read_only else COMMAND_TIMEOUT
    try:
        return ops.run_command(
            [_security_binary(), *argv, *([keychain] if keychain else [])],
            timeout=timeout,
        )
    except ops.OpsError as exc:
        if exc.code != "command_timeout":
            raise
        # The timed-out argv may carry a secret value.  Drop every link that
        # could echo it — the chained TimeoutExpired, its traceback frames
        # (whose locals hold argv) and the implicit context — before any other
        # call can inspect the exception.
        exc.__traceback__ = None
        exc.__cause__ = None
        exc.__context__ = None
        operation = argv[0] if argv else "security"
        del argv
        _raise_after_item_timeout(operation, timeout)


def _raise_after_item_timeout(operation: str, timeout: float = COMMAND_TIMEOUT) -> None:
    """Re-probe after a timed-out item call and return the truthful code.

    A wait only deserves ``command_timeout`` when the Keychain is otherwise
    healthy.  When the follow-up preflight fails, the timeout was a symptom:
    report ``keychain_denied`` with the probe's detail, or
    ``keychain_dialog_pending`` when SecurityAgent is stuck.
    """
    windows = _security_agent_dialogs()
    if windows:
        raise _window_dialog_pending(
            windows,
            context=f"security {operation} не ответила за {timeout:g} с",
        )
    agents = _security_agent_processes()
    if agents:
        raise _dialog_pending(
            agents,
            context=f"security {operation} не ответила за {timeout:g} с",
        )
    try:
        _ensure_keychain()
    except ops.OpsError as probe:
        if probe.code in {"keychain_dialog_pending", "security_unavailable"}:
            raise probe from None
        detail = (
            f"security {operation} не ответила за {timeout:g} с, "
            f"а проверка связки ключей не прошла: {probe.detail or probe.code}"
        )
        raise ops.OpsError("keychain_denied", detail=detail) from None
    raise ops.OpsError("command_timeout", seconds=int(timeout)) from None


def _keychain_paths(stdout: str | None) -> list[str]:
    """Parse ``security list-keychains`` output into paths (quotes removed)."""
    paths: list[str] = []
    for line in (stdout or "").splitlines():
        cleaned = line.strip().strip('"').strip()
        if cleaned:
            paths.append(cleaned)
    return paths


class _KeychainSearchList(list[str]):
    """The search list plus the login path the probe proved readable.

    A ``list`` subclass keeps every existing caller and equality test working
    while giving item calls the exact Keychain to target.
    """

    login: str

    def __init__(self, paths: list[str], login: str) -> None:
        super().__init__(paths)
        self.login = login


def _login_of(search: Any) -> str | None:
    """Extract the login path from a probe result, tolerating test stubs."""
    login = getattr(search, "login", None)
    if isinstance(login, str) and login:
        return login
    if isinstance(search, list):
        return _login_keychain(search)
    return None


def _ensure_keychain() -> list[str]:
    """Probe that macOS can actually read its Keychains; return the search list.

    ``security`` resolves the search list before it parses an item request, so a
    broken list (``SecKeychainCopySearchList: invalid``) makes every
    add/find/delete call block until the subprocess deadline.  This read-only
    preflight gives the real reason immediately instead of a 30-second wait
    followed by a generic timeout.

    Every failure becomes ``keychain_denied`` (the missing CLI keeps its own
    ``security_unavailable`` code) and a visible ``SecurityAgent`` sheet
    becomes ``keychain_dialog_pending``.  Exit code 0 alone is not proof: an
    empty stdout, a diagnostic line in stdout, any stderr output from
    ``list-keychains``, a search list without the login Keychain, or a failing
    ``show-keychain-info`` on it all mean the store cannot be trusted.  It must
    never be possible for ``list``
    to answer ``{"ok": true, "total": 0}`` because the probe was skipped or
    half-accepted.
    """
    binary = _security_binary()
    # A visible sheet already owns the Keychain: every item call would block
    # until the subprocess deadline, so refuse before running anything else and
    # before an approval card can promise an operation that cannot happen.
    _assert_no_dialog("preflight: связка ключей занята диалогом")
    try:
        result = ops.run_command(
            [binary, "list-keychains"], timeout=KEYCHAIN_PROBE_TIMEOUT
        )
    except ops.OpsError as exc:
        raise _probe_failed("security list-keychains", exc) from None
    except OSError as exc:
        raise ops.OpsError(
            "keychain_denied",
            detail=f"security list-keychains: {type(exc).__name__}: {exc}",
        ) from None
    if result.returncode != 0:
        detail = _output(result)[:400]
        raise ops.OpsError(
            "keychain_denied",
            detail=detail
            or f"security list-keychains завершилась с кодом {result.returncode}",
        )
    stderr = (result.stderr or "").strip()
    if stderr:
        # rc=0 with an error on stderr is exactly the half-broken answer the
        # previous probe accepted.
        raise ops.OpsError(
            "keychain_denied",
            detail=f"security list-keychains: {stderr[:400]}",
        )
    bad_line = _non_path_line(result.stdout)
    if bad_line:
        raise ops.OpsError(
            "keychain_denied",
            detail=f"security list-keychains вернула текст ошибки: {bad_line[:400]}",
        )
    paths = _keychain_paths(result.stdout)
    if not paths:
        raise ops.OpsError(
            "keychain_denied",
            detail="security list-keychains вернула пустой список связок ключей",
        )
    login = _login_keychain(paths)
    if login is None:
        raise ops.OpsError(
            "keychain_denied",
            detail=(
                "в списке поиска нет связки ключей входа (login.keychain-db): "
                + "; ".join(paths)[:300]
            ),
        )
    _check_login_keychain(binary, login)
    return _KeychainSearchList(paths, login)


def _output(result: Any) -> str:
    return ((result.stdout or "") + "\n" + (result.stderr or "")).strip()


def _scrub(text: str, secret: str | None) -> str:
    """Remove an exact secret value from text that is about to be returned."""
    if secret and secret in text:
        return text.replace(secret, "***")
    return text


def _failure(result: Any, *, name: str, secret: str | None = None) -> None:
    """Raise the most specific coded error for a failed security call."""
    text = _output(result)
    detail = _scrub(text, secret)[:400]
    lowered = text.casefold()
    if result.returncode == 44 or "could not be found" in lowered:
        raise ops.OpsError("not_found", name=name)
    if any(
        marker in lowered
        for marker in (
            # A cancelled macOS consent dialog.  It arrives as
            # "SecKeychainItemCreateFromContent (<default>): User canceled the
            # operation." with exit status 128 — it is a denial, never a
            # timeout, and the text must stay in `detail`.
            "user canceled",
            "user cancelled",
            "seckeychainitemcreatefromcontent",
            "user interaction is not allowed",
            "authorization denied",
            "authorization was denied",
            "access denied",
            "not permitted",
            "permission denied",
            "errsecinteractionnotallowed",
            "-25308",
            "-128",
        )
    ):
        raise ops.OpsError("keychain_denied", detail=detail or None)
    if result.returncode == 128:
        # security exits 128 for errSecUserCanceled even when the dialog text
        # is localized or empty; still a denial, still not a timeout.
        raise ops.OpsError(
            "keychain_denied",
            detail=detail
            or "security завершилась с кодом 128 (отмена или нет доступа)",
        )
    raise ops.OpsError(
        "keychain_error",
        returncode=result.returncode,
        detail=detail or "пустой ответ security",
    )


def _present(name: str, *, keychain: str | None = None) -> bool:
    """True when the Keychain item exists; attributes only, never the value."""
    _assert_no_dialog("find: связка ключей занята диалогом")
    result = _run_security(
        ["find-generic-password", "-s", _service_for(name), "-a", _ACCOUNT],
        keychain=keychain,
        read_only=True,
    )
    if result.returncode == 0:
        return True
    lowered = _output(result).casefold()
    if result.returncode == 44 or "could not be found" in lowered:
        return False
    _failure(result, name=name)
    return False


def _read_value(name: str, *, keychain: str | None = None) -> str:
    _assert_no_dialog("find: связка ключей занята диалогом")
    result = _run_security(
        ["find-generic-password", "-s", _service_for(name), "-a", _ACCOUNT, "-w"],
        keychain=keychain,
        read_only=True,
    )
    if result.returncode != 0:
        _failure(result, name=name)
    value = result.stdout or ""
    # ``security -w`` terminates the value with one newline; strip exactly that
    # one so a password that legitimately ends with a newline keeps its bytes.
    if value.endswith("\n"):
        value = value[:-1]
    if value.endswith("\r"):
        value = value[:-1]
    return value


def _index_path() -> Path:
    """Where the name-only registry lives (never a secret value).

    ``PRISM_SECRETS_INDEX`` overrides the location for tests or a portable run;
    otherwise it follows ``PRISM_HOME`` and falls back to Application Support.
    """
    override = os.environ.get("PRISM_SECRETS_INDEX", "").strip()
    if override:
        return Path(override).expanduser()
    try:
        from prism_paths import get_prism_paths

        return get_prism_paths().root / "secrets" / "index.json"
    except Exception:  # noqa: BLE001 - PRISM_HOME is optional outside the app
        return (
            Path.home()
            / "Library"
            / "Application Support"
            / "Prism"
            / "secrets"
            / "index.json"
        )


def _load_index() -> dict[str, Any]:
    try:
        data = json.loads(_index_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"version": _INDEX_VERSION, "items": {}}
    if not isinstance(data, dict) or not isinstance(data.get("items"), dict):
        return {"version": _INDEX_VERSION, "items": {}}
    items = {
        str(name): meta
        for name, meta in data["items"].items()
        if isinstance(meta, dict)
    }
    return {"version": _INDEX_VERSION, "items": items}


def _save_index(data: dict[str, Any]) -> bool:
    """Atomically replace the registry; a failure must not fail a stored secret."""
    path = _index_path()
    temporary: str | None = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(path.parent, 0o700)
        except OSError:
            pass
        descriptor, temporary = tempfile.mkstemp(
            dir=str(path.parent), prefix=".secrets-", suffix=".json"
        )
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2, sort_keys=True)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary, 0o600)
        os.replace(temporary, path)
        temporary = None
        return True
    except OSError:
        return False
    finally:
        if temporary:
            try:
                os.unlink(temporary)
            except OSError:
                pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _set_secret(name: str, value: Any, confirm: Any) -> dict[str, Any]:
    if not isinstance(value, str) or value == "":
        raise ops.OpsError("secret_value_required")
    if "\x00" in value:
        raise ops.OpsError("secret_value_invalid")
    if len(value) > _MAX_VALUE:
        raise ops.OpsError("secret_value_too_long", limit=_MAX_VALUE)
    if confirm is not True:
        # The cheap gate comes first: a missing confirm never reaches the Keychain.
        return {
            "__refusal__": ops.error_result(
                "confirmation_required", subject=f"сохранение секрета {name}"
            )
        }
    service = _service_for(name)
    # Probe before the approval card: do not ask the person to consent to an
    # operation the Keychain cannot serve, and do not stack a second
    # SecurityAgent sheet on top of one that is already waiting.
    search = _ensure_keychain()
    login = _login_of(search)
    existed = name in _load_index()["items"]
    refusal = ops.require_confirmation(
        "secret_control",
        {
            "action": "set",
            "name": name,
            "service": service,
            # The real value must never reach the approval card, an audit log
            # or a transcript of the decision.
            "value": "***",
            "length": len(value),
        },
        confirm=confirm,
        subject=f"сохранение секрета {name}",
        description=(
            "Значение будет записано в связку ключей macOS под службой "
            f"{service}. В журнал и карточку подтверждения оно не попадает."
        ),
    )
    if refusal is not None:
        return {"__refusal__": refusal}
    # The approval card can stay open for minutes; a sheet may have appeared
    # while the person was reading it.  Refuse without starting a write.
    _assert_no_dialog("set: связка ключей занята диалогом")

    try:
        result = _run_security(
            ["add-generic-password", "-U", "-a", _ACCOUNT, "-s", service, "-w", value],
            keychain=login,
        )
    except ops.OpsError as exc:
        if exc.code == "command_timeout":
            # The timed-out argv carried the value.  Drop every link that could
            # echo it — the chained TimeoutExpired, its traceback frames (whose
            # locals hold argv) and the implicit context — so neither a
            # traceback nor a crash reporter can recover it.
            exc.__traceback__ = None
            exc.__cause__ = None
            exc.__context__ = None
            raise ops.OpsError(
                "command_timeout", seconds=int(COMMAND_TIMEOUT)
            ) from None
        raise
    if result.returncode != 0:
        _failure(result, name=name, secret=value)
    if not _present(name, keychain=login):
        raise ops.OpsError(
            "secret_store_failed",
            name=name,
            detail="элемент не найден в связке ключей сразу после записи",
        )

    data = _load_index()
    meta = data["items"].get(name) or {}
    data["items"][name] = {
        "service": service,
        "created_at": meta.get("created_at") or _now(),
        "updated_at": _now(),
    }
    saved = _save_index(data)
    payload: dict[str, Any] = {
        "action": "set",
        "name": name,
        "service": service,
        "created": not existed,
        "updated": existed,
        "length": len(value),
    }
    if login:
        payload["keychain"] = login
    if not saved:
        payload["warning"] = (
            "Секрет записан в связку ключей, но список секретов Prism обновить не удалось; "
            "get по имени продолжает работать."
        )
    return payload


def _get_secret(name: str, confirm: Any) -> dict[str, Any]:
    if confirm is not True:
        raise ops.OpsError("confirmation_required", subject=f"чтение секрета {name}")
    search = _ensure_keychain()
    login = _login_of(search)
    value = _read_value(name, keychain=login)
    payload: dict[str, Any] = {
        "action": "get",
        "name": name,
        "service": _service_for(name),
        "value": value,
        "length": len(value),
    }
    if login:
        payload["keychain"] = login
    return payload


def _list_secrets(limit: int) -> dict[str, Any]:
    # INVARIANT: probe the Keychain before reading the metadata index, always.
    # `list` is the one answer that can be mistaken for a healthy empty store
    # ({"ok": true, "total": 0}), so an unreachable Keychain, an empty search
    # list, or any other probe failure must raise keychain_denied here — with a
    # missing, empty, unreadable or corrupt index alike.  Do not move this call
    # below `_load_index()` and do not make it conditional.
    search = _ensure_keychain()
    login = _login_of(search)
    entries = sorted(_load_index()["items"].items())
    total = len(entries)
    items: list[dict[str, Any]] = []
    for name, meta in entries[:limit]:
        items.append({
            "name": name,
            "service": meta.get("service") or _service_for(name),
            "created_at": meta.get("created_at"),
            "updated_at": meta.get("updated_at"),
            "present": _present(name, keychain=login),
        })
    return {
        "total": total,
        "returned": len(items),
        "truncated": total > len(items),
        "items": items,
    }


def _drop_from_index(name: str) -> bool:
    data = _load_index()
    if name not in data["items"]:
        return True
    data["items"].pop(name, None)
    return _save_index(data)


def _delete_secret(name: str, confirm: Any) -> dict[str, Any]:
    service = _service_for(name)
    if confirm is not True:
        return {
            "__refusal__": ops.error_result(
                "confirmation_required", subject=f"удаление секрета {name}"
            )
        }
    search = _ensure_keychain()
    login = _login_of(search)
    refusal = ops.require_confirmation(
        "secret_control",
        {"action": "delete", "name": name, "service": service},
        confirm=confirm,
        subject=f"удаление секрета {name}",
        description="Элемент будет удалён из связки ключей macOS без возможности восстановления.",
    )
    if refusal is not None:
        return {"__refusal__": refusal}
    _assert_no_dialog("delete: связка ключей занята диалогом")

    result = _run_security(
        ["delete-generic-password", "-s", service, "-a", _ACCOUNT],
        keychain=login,
        read_only=True,
    )
    if result.returncode != 0:
        try:
            _failure(result, name=name)
        except ops.OpsError as exc:
            # A stale registry entry must not survive a confirmed delete just
            # because the Keychain item was already gone.
            if exc.code == "not_found":
                _drop_from_index(name)
            raise
    saved = _drop_from_index(name)
    payload: dict[str, Any] = {
        "action": "delete",
        "name": name,
        "service": service,
        "deleted": True,
    }
    if login:
        payload["keychain"] = login
    if not saved:
        payload["warning"] = (
            "Секрет удалён, но список секретов Prism обновить не удалось."
        )
    return payload


def secret_control_tool(
    action: str,
    *,
    name: Any = "",
    value: Any = None,
    confirm: Any = False,
    limit: Any = _DEFAULT_LIST,
) -> str:
    """Run one secret action and return the shared ops JSON envelope."""
    try:
        verb = str(action or "").strip().lower()
        if verb == "list":
            count = ops.as_int(limit, field="limit", minimum=1, maximum=_MAX_LIST)
            return ops.ok_result(action="list", **_list_secrets(count))
        if verb not in {"set", "get", "delete"}:
            raise ops.OpsError("secret_action_invalid", action=str(action))
        target = _validate_name(name)
        if verb == "set":
            payload = _set_secret(target, value, confirm)
        elif verb == "get":
            payload = _get_secret(target, confirm)
        else:
            payload = _delete_secret(target, confirm)
        if "__refusal__" in payload:
            return payload["__refusal__"]
        return ops.ok_result(**payload)
    except ops.OpsError as exc:
        return ops.error_from(exc)
    except Exception as exc:  # noqa: BLE001 - a tool call must always return its JSON envelope
        detail = f"{type(exc).__name__}: {exc}"
        # Last-resort guard: an unexpected exception must not echo the value.
        secret = value if isinstance(value, str) else None
        return ops.error_result("internal_error", detail=_scrub(detail, secret))


def _handle_secret_control(args: dict[str, Any], **_: Any) -> str:
    return secret_control_tool(
        args.get("action", ""),
        name=args.get("name", ""),
        value=args.get("value"),
        confirm=args.get("confirm", False),
        limit=args.get("limit", _DEFAULT_LIST),
    )


registry.register(
    name="secret_control",
    toolset="prism_system",
    schema=_SCHEMA,
    handler=_handle_secret_control,
    description=(
        "Set, get, list or delete one macOS Keychain secret through security; values are never "
        "logged, get needs confirm=true, set/delete need confirm=true plus an approval card."
    ),
    emoji="🔐",
)
