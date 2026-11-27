"""Mail account settings: field validation, Keychain password storage and RPC payloads.

The desktop app edits one mail account through ``prism.mail.*``.  Everything
except the password lives in ``mail.*`` in ``config.yaml``; the password lives
only in the macOS login Keychain as a generic-password item created by
``/usr/bin/security`` (the stable Apple-signed CLI, so a rebuilt ad-hoc Prism
does not invalidate the item ACL).

Secrecy contract:

* no function in this module returns the stored password;
* :func:`config_payload` only reports ``password_saved``;
* every outward-facing error goes through :class:`MailSettingsError` and never
  embeds the password;
* the password is passed to ``security`` as argv (the CLI has no stdin mode)
  and scrubbed from captured output before an error is built.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

KEYCHAIN_SERVICE = "dev.prism.agent.mail"
KEYCHAIN_ACCOUNT = "password"
DEFAULT_IMAP_PORT = 993
DEFAULT_SMTP_PORT = 465
DEFAULT_MAILBOX = "INBOX"
MAX_PASSWORD_LENGTH = 4096

MESSAGES: dict[str, str] = {
    "config_invalid": "Некорректная настройка почты «{field}»: {reason}",
    "settings_invalid": "Проверьте настройки почты: {reason}",
    "keychain_unavailable": (
        "Связка ключей недоступна: пароль почты можно сохранить только в macOS."
    ),
    "keychain_denied": (
        "macOS не разрешила доступ к Связке ключей. Разрешите доступ и повторите."
    ),
    "keychain_not_found": "Пароль почты не найден в Связке ключей.",
    "keychain_write_failed": "Не удалось сохранить пароль в Связке ключей: {detail}",
    "keychain_timeout": "Связка ключей не ответила вовремя.",
    "keychain_empty": "Пароль не может быть пустым.",
    "keychain_too_long": "Пароль длиннее {limit} символов.",
    "internal_error": "Внутренняя ошибка настроек почты; изменение не применено.",
}

HINTS: dict[str, str] = {
    "keychain_denied": (
        "Откройте «Связку ключей» (Keychain Access), разрешите доступ для Prism "
        "и повторите сохранение."
    ),
    "keychain_unavailable": (
        "Настройки почты с паролем в Связке ключей доступны в приложении Prism "
        "для macOS. В CLI используйте PRISM_MAIL_PASSWORD."
    ),
}


class MailSettingsError(Exception):
    """A typed settings failure with a stable code and no secret material."""

    def __init__(self, code: str, *, hint: str | None = None, **params: Any) -> None:
        self.code = code
        self.params = params
        self.hint = hint or HINTS.get(code)
        template = MESSAGES.get(code, MESSAGES["internal_error"])
        try:
            message = template.format(**params)
        except (KeyError, IndexError, ValueError):
            message = template
        super().__init__(message)


class MailKeychainError(MailSettingsError):
    """A Keychain failure; carries a code and a scrubbed detail."""


# ── validation ──────────────────────────────────────────────────────────────


def _clean_text(
    value: Any, field: str, *, maximum: int = 255, required: bool = True
) -> str:
    text = "" if value is None else str(value).strip()
    if not text:
        if required:
            raise MailSettingsError(
                "config_invalid", field=field, reason="поле не может быть пустым"
            )
        return ""
    if any(character in text for character in "\r\n\x00"):
        raise MailSettingsError(
            "config_invalid",
            field=field,
            reason="перевод строки или нулевой символ запрещены",
        )
    if len(text) > maximum:
        raise MailSettingsError(
            "config_invalid", field=field, reason=f"значение длиннее {maximum} символов"
        )
    return text


def _clean_host(value: Any, field: str) -> str:
    text = _clean_text(value, field, maximum=253)
    if "://" in text or "/" in text or "@" in text or any(ch.isspace() for ch in text):
        raise MailSettingsError(
            "config_invalid",
            field=field,
            reason="укажите только имя сервера, например imap.example.com",
        )
    return text


def _clean_port(value: Any, field: str, default: int) -> int:
    if value is None or str(value).strip() == "":
        return default
    if isinstance(value, bool):
        raise MailSettingsError(
            "config_invalid", field=field, reason="ожидается целое число"
        )
    try:
        port = int(str(value).strip())
    except (TypeError, ValueError) as exc:
        raise MailSettingsError(
            "config_invalid", field=field, reason="ожидается целое число"
        ) from exc
    if not 1 <= port <= 65535:
        raise MailSettingsError(
            "config_invalid", field=field, reason="порт должен быть от 1 до 65535"
        )
    return port


def _clean_mailbox(value: Any) -> str:
    text = _clean_text(value or DEFAULT_MAILBOX, "mailbox", maximum=255, required=False)
    if not text:
        return DEFAULT_MAILBOX
    if '"' in text:
        raise MailSettingsError(
            "config_invalid", field="mailbox", reason="кавычки в имени папки запрещены"
        )
    return text


def _clean_password(value: Any) -> str:
    if not isinstance(value, str):
        raise MailSettingsError("settings_invalid", reason="пароль должен быть строкой")
    if "\x00" in value:
        raise MailSettingsError(
            "settings_invalid", reason="пароль не может содержать нулевой символ"
        )
    if len(value) > MAX_PASSWORD_LENGTH:
        raise MailSettingsError("keychain_too_long", limit=MAX_PASSWORD_LENGTH)
    if not value:
        raise MailSettingsError("keychain_empty")
    return value


def normalize_settings(values: dict[str, Any]) -> dict[str, Any]:
    """Validate editable fields into the canonical ``mail.*`` mapping.

    Missing optional values fall back to the documented defaults: SMTP host is
    the IMAP host, SMTP port is 465, From is the username and the mailbox is
    INBOX.  Ports infer TLS in :mod:`tools.prism_mail_tool` (993/465 → SSL,
    143/587 → STARTTLS), so the desktop form needs no extra encryption switch.
    """
    if not isinstance(values, dict):
        raise MailSettingsError("settings_invalid", reason="ожидается объект настроек")

    host = _clean_host(values.get("host", values.get("imap_host")), "host (IMAP)")
    port = _clean_port(
        values.get("port", values.get("imap_port")), "port (IMAP)", DEFAULT_IMAP_PORT
    )
    username = _clean_text(
        values.get("username", values.get("user", values.get("login"))), "username"
    )
    smtp_host_raw = values.get("smtp_host")
    smtp_host = _clean_host(smtp_host_raw, "smtp_host") if smtp_host_raw else host
    smtp_port = _clean_port(values.get("smtp_port"), "smtp_port", DEFAULT_SMTP_PORT)
    from_raw = values.get("from", values.get("from_addr"))
    from_addr = _clean_text(from_raw, "from", maximum=320, required=False) or username
    mailbox = _clean_mailbox(values.get("mailbox"))
    return {
        "host": host,
        "port": port,
        "username": username,
        "smtp_host": smtp_host,
        "smtp_port": smtp_port,
        "from": from_addr,
        "mailbox": mailbox,
    }


def config_payload(
    section: dict[str, Any] | None, *, password_saved: bool
) -> dict[str, Any]:
    """The RPC/UI view of ``mail.*`` — every value except the password."""
    section = section if isinstance(section, dict) else {}
    host = str(section.get("host") or section.get("imap_host") or "").strip()
    username = str(
        section.get("username") or section.get("user") or section.get("login") or ""
    ).strip()
    smtp_host = str(section.get("smtp_host") or host).strip()
    from_addr = str(section.get("from") or section.get("from_addr") or username).strip()
    return {
        "host": host,
        "port": _safe_port(
            section.get("port", section.get("imap_port")), DEFAULT_IMAP_PORT
        ),
        "username": username,
        "smtp_host": smtp_host,
        "smtp_port": _safe_port(section.get("smtp_port"), DEFAULT_SMTP_PORT),
        "from": from_addr,
        "mailbox": str(section.get("mailbox") or DEFAULT_MAILBOX).strip()
        or DEFAULT_MAILBOX,
        "password_saved": bool(password_saved),
        "password_source": "keychain"
        if section.get("password_source") == "keychain"
        else "env",
        "configured": bool(host and username and password_saved),
    }


def _safe_port(value: Any, default: int) -> int:
    try:
        port = int(str(value).strip()) if value not in (None, "") else default
    except (TypeError, ValueError):
        return default
    return port if 1 <= port <= 65535 else default


# ── Keychain ────────────────────────────────────────────────────────────────


def _security_binary() -> str:
    if sys.platform != "darwin":
        raise MailKeychainError("keychain_unavailable")
    binary = shutil.which("security")
    if not binary:
        fallback = Path("/usr/bin/security")
        if fallback.exists():
            binary = str(fallback)
    if not binary:
        raise MailKeychainError("keychain_unavailable")
    return binary


def _login_keychain() -> str | None:
    """The login Keychain path, or None when it cannot be named.

    ``security add-generic-password`` without an explicit Keychain writes to
    the *default* Keychain, which can be a stale temporary one.  Naming the
    login Keychain keeps the write on a Keychain that is already unlocked.
    """
    home = Path.home()
    for name in ("login.keychain-db", "login.keychain"):
        candidate = home / "Library" / "Keychains" / name
        if candidate.exists():
            return str(candidate)
    return None


def _run_security(args: list[str], *, timeout: float) -> subprocess.CompletedProcess:
    """Run ``security`` once.  Kept module-level so tests can replace it."""
    return subprocess.run(
        [_security_binary(), *args],
        capture_output=True,
        timeout=timeout,
        check=False,
    )


def _decode(result: subprocess.CompletedProcess) -> str:
    raw = result.stderr or b""
    if isinstance(raw, str):
        return raw.strip()
    return raw.decode("utf-8", "replace").strip()


def _keychain_failure(
    result: subprocess.CompletedProcess, *, action: str
) -> MailKeychainError:
    if result.returncode == 44:  # errSecItemNotFound
        return MailKeychainError("keychain_not_found")
    detail = _decode(result)
    lowered = detail.casefold()
    if "user canceled" in lowered or "user cancelled" in lowered or "denied" in lowered:
        return MailKeychainError("keychain_denied", detail=detail[:300])
    if "could not be found" in lowered or "item not found" in lowered:
        return MailKeychainError("keychain_not_found")
    return MailKeychainError(
        "keychain_write_failed" if action == "write" else "keychain_denied",
        detail=detail[:300] or f"security завершилась с кодом {result.returncode}",
    )


def has_password(*, timeout: float = 5.0) -> bool:
    """True when the mail password item exists — attributes only, no value read."""
    args = ["find-generic-password", "-s", KEYCHAIN_SERVICE, "-a", KEYCHAIN_ACCOUNT]
    keychain = _login_keychain()
    if keychain:
        args.append(keychain)
    try:
        result = _run_security(args, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return result.returncode == 0


def load_password(*, timeout: float = 8.0) -> str | None:
    """Read the mail password from the login Keychain; None when absent."""
    args = [
        "find-generic-password",
        "-s",
        KEYCHAIN_SERVICE,
        "-a",
        KEYCHAIN_ACCOUNT,
        "-w",
    ]
    keychain = _login_keychain()
    if keychain:
        args.append(keychain)
    try:
        result = _run_security(args, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise MailKeychainError("keychain_timeout") from exc
    except OSError as exc:
        raise MailKeychainError("keychain_unavailable") from exc
    if result.returncode != 0:
        error = _keychain_failure(result, action="read")
        if error.code == "keychain_not_found":
            return None
        raise error
    output = result.stdout or b""
    if isinstance(output, bytes):
        value = output.decode("utf-8", "replace")
    else:
        value = str(output)
    # ``security -w`` appends one newline; a password itself may contain spaces
    # or trailing whitespace, so only that newline is removed.
    return value[:-1] if value.endswith("\n") else value


def save_password(password: str, *, timeout: float = 30.0) -> None:
    """Create or replace the mail password item in the login Keychain."""
    secret = _clean_password(password)
    args = [
        "add-generic-password",
        "-U",
        "-s",
        KEYCHAIN_SERVICE,
        "-a",
        KEYCHAIN_ACCOUNT,
        "-w",
        secret,
    ]
    keychain = _login_keychain()
    if keychain:
        args.append(keychain)
    try:
        result = _run_security(args, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise MailKeychainError("keychain_timeout") from exc
    except OSError as exc:
        raise MailKeychainError("keychain_unavailable") from exc
    if result.returncode != 0:
        error = _keychain_failure(result, action="write")
        raise MailKeychainError(
            error.code,
            detail=str(error.params.get("detail", "")).replace(secret, "***"),
        )


def delete_password(*, timeout: float = 8.0) -> None:
    """Remove the mail password item; a missing item is not an error."""
    args = ["delete-generic-password", "-s", KEYCHAIN_SERVICE, "-a", KEYCHAIN_ACCOUNT]
    keychain = _login_keychain()
    if keychain:
        args.append(keychain)
    try:
        result = _run_security(args, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise MailKeychainError("keychain_timeout") from exc
    except OSError as exc:
        raise MailKeychainError("keychain_unavailable") from exc
    if result.returncode not in (0, 44):
        error = _keychain_failure(result, action="delete")
        if error.code == "keychain_not_found":
            return
        raise error


__all__ = [
    "DEFAULT_IMAP_PORT",
    "DEFAULT_MAILBOX",
    "DEFAULT_SMTP_PORT",
    "KEYCHAIN_ACCOUNT",
    "KEYCHAIN_SERVICE",
    "MailKeychainError",
    "MailSettingsError",
    "config_payload",
    "delete_password",
    "has_password",
    "load_password",
    "normalize_settings",
    "save_password",
]
