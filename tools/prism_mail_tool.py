"""Prism mail: IMAP read/search and SMTP send through the Python standard library.

The tool is deliberately small and explicit:

* server, login and mailbox settings come from ``mail.*`` in ``config.yaml`` or
  from ``PRISM_MAIL_*`` environment variables (environment wins);
* the password comes from the macOS Keychain when ``mail.password_source`` is
  ``keychain`` (the desktop app writes it there), otherwise from an environment
  variable (``PRISM_MAIL_PASSWORD`` by default, or the name in
  ``mail.password_env``/``PRISM_MAIL_PASSWORD_ENV``).  It is never accepted as a
  tool argument, never written to logs and never included in a result or an
  error: every error body passes through :func:`_scrub` before it leaves the
  module;
* TLS is mandatory for every non-localhost server.  ``security: none`` is
  accepted only for ``localhost``/loopback and every other attempt fails with
  ``tls_required`` and an instruction instead of sending a password in clear;
* reads are passive: the mailbox is selected ``readonly=True`` and headers/body
  are fetched with ``BODY.PEEK`` so listing or reading never sets ``\\Seen``;
* ``send`` needs ``confirm=true`` *and* a live Prism approval card.  Without
  both, no SMTP connection is opened.

Failures are ``{"ok": false, "error": <русский текст>, "code": <code>, "hint":
<что сделать>}`` with stable codes ``config_missing``, ``auth_failed``,
``connection_failed`` and ``tls_required`` for the transport contract, plus a
few narrower codes (``invalid_argument``, ``mailbox_not_found``,
``message_not_found``, ``search_failed``, ``send_failed``,
``confirmation_required`` and the shared approval codes).
"""

from __future__ import annotations

import base64
import email
import imaplib
import json
import os
import re
import smtplib
import socket
import ssl
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from email.header import decode_header
from email.message import EmailMessage, Message
from email.utils import formataddr, getaddresses, make_msgid, parseaddr, parsedate_to_datetime
from html.parser import HTMLParser
from typing import Any, Iterator, Sequence

from tools import prism_mail_settings as mail_settings
from tools.prism_daily_common import require_approval
from tools.registry import registry

DEFAULT_TIMEOUT = 20.0
MAX_TIMEOUT = 60.0
DEFAULT_LIMIT = 10
MAX_LIMIT = 50
MAX_BODY_CHARS = 100_000
MAX_SUBJECT_CHARS = 300
MAX_RECIPIENTS = 50
MAX_SEARCH_TERM_CHARS = 500
#: Body prefix inspected by the local (non-ASCII) search fallback.
SEARCH_EXCERPT_BYTES = 65_536
#: Newest messages inspected by that fallback; a mailbox is never scanned whole.
SEARCH_SCAN_LIMIT = 100

_LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1", "0.0.0.0"})
_HTML_SKIP_TAGS = frozenset({"script", "style", "noscript", "template", "svg", "head"})
_HTML_BLOCK_TAGS = frozenset({
    "address", "article", "aside", "blockquote", "br", "dd", "div", "dl", "dt",
    "fieldset", "figcaption", "figure", "footer", "form", "h1", "h2", "h3", "h4",
    "h5", "h6", "header", "hr", "li", "main", "nav", "ol", "p", "pre", "section",
    "table", "tbody", "td", "tfoot", "th", "thead", "tr", "ul",
})
_FLAG_RE = re.compile(r"FLAGS \(([^)]*)\)", re.IGNORECASE)
_SIZE_RE = re.compile(r"RFC822\.SIZE (\d+)", re.IGNORECASE)
_UID_RE = re.compile(r"^\d{1,20}$")

MESSAGES: dict[str, str] = {
    "action_invalid": (
        "Неизвестное действие «{action}». Доступны: list, search, read, send."
    ),
    "config_missing": "Почта не настроена: не задано поле «{field}».",
    "config_invalid": "Некорректная настройка почты «{field}»: {reason}",
    "keychain_denied": (
        "macOS не разрешила прочитать пароль почты из Связки ключей. "
        "Разрешите доступ и повторите."
    ),
    "keychain_unavailable": (
        "Связка ключей недоступна: пароль почты хранится в Связке ключей macOS."
    ),
    "keychain_timeout": "Связка ключей не ответила вовремя; повторите попытку.",
    "settings_invalid": "Проверьте настройки почты: {reason}",
    "invalid_argument": "{reason}",
    "timeout_invalid": "Параметр timeout должен быть числом от 1 до {maximum} секунд.",
    "limit_invalid": "Параметр limit должен быть целым числом от 1 до {maximum}.",
    "mailbox_invalid": (
        "Недопустимое имя папки: переводы строк, нулевые символы и кавычки запрещены."
    ),
    "mailbox_not_found": "Папка «{mailbox}» недоступна: сервер отклонил SELECT.",
    "uid_required": "Укажите uid письма (число из результата list или search).",
    "uid_invalid": "uid должен быть положительным целым числом.",
    "message_not_found": "Письмо с uid {uid} не найдено в папке «{mailbox}».",
    "auth_failed": (
        "Сервер отклонил вход для «{username}»: неверный логин или пароль приложения."
    ),
    "connection_failed": "Не удалось подключиться к {server}:{port}: {reason}",
    "tls_required": (
        "Защищённое соединение не установлено с {server}:{port}: {reason}"
    ),
    "search_empty": (
        "Укажите хотя бы один критерий поиска: sender, subject, text или unread=true."
    ),
    "search_failed": "Поиск не выполнен: {detail}",
    "send_recipient_missing": "Укажите хотя бы одного получателя в to.",
    "send_recipient_invalid": (
        "Некорректный адрес получателя «{address}»: ожидается name@example.com."
    ),
    "send_subject_required": "Укажите тему письма в subject.",
    "send_subject_too_long": "Тема длиннее {limit} символов.",
    "send_body_required": "Укажите текст письма в body.",
    "send_body_too_long": "Текст письма длиннее {limit} символов.",
    "header_invalid": (
        "Значение заголовка «{field}» содержит перевод строки или нулевой символ; "
        "такую подстановку в заголовки отправлять нельзя."
    ),
    "confirmation_required": (
        "Отправка письма требует подтверждения: повторите вызов с confirm=true. "
        "Будет показана карточка подтверждения Prism; без неё письмо не отправится."
    ),
    "send_failed": "Письмо не отправлено: {detail}",
    "internal_error": "Внутренняя ошибка почтового инструмента; операция не выполнена.",
}

#: Per-code repair instruction.  These strings never contain a password.
HINTS: dict[str, str] = {
    "config_missing": (
        "Задайте параметры в разделе «Почта» настроек приложения или в config.yaml "
        "(mail: host, port, username, smtp_host, smtp_port, from). В CLI можно "
        "использовать переменные PRISM_MAIL_HOST, PRISM_MAIL_PORT, "
        "PRISM_MAIL_USERNAME, PRISM_MAIL_SMTP_HOST, PRISM_MAIL_SMTP_PORT, "
        "PRISM_MAIL_FROM и пароль в ~/.hermes/.env: PRISM_MAIL_PASSWORD=..."
    ),
    "keychain_denied": (
        "Откройте «Связку ключей» (Keychain Access), разрешите доступ для Prism "
        "и повторите. Пароль можно ввести заново в разделе «Почта» настроек."
    ),
    "keychain_unavailable": (
        "Сохранение пароля в Связке ключей доступно в приложении Prism для macOS. "
        "В CLI задайте пароль в PRISM_MAIL_PASSWORD (или в ~/.hermes/.env)."
    ),
    "auth_failed": (
        "Проверьте логин и пароль приложения. При включённой двухфакторной "
        "аутентификации обычный пароль обычно запрещён — создайте пароль "
        "приложения у провайдера. Пароль задаётся только в PRISM_MAIL_PASSWORD "
        "(или ~/.hermes/.env) и не передаётся аргументом инструмента."
    ),
    "connection_failed": (
        "Проверьте host/port и сеть. Типичные порты: IMAP 993 (ssl) или 143 "
        "(starttls), SMTP 465 (ssl) или 587 (starttls)."
    ),
    "tls_required": (
        "Включите TLS: security: ssl (порты 993/465) или security: starttls "
        "(порты 143/587). Незашифрованный вход разрешён только для localhost — "
        "пароль по открытой сети не отправляется."
    ),
    "confirmation_required": (
        "confirm=true обязателен для send; дополнительно Prism покажет карточку "
        "подтверждения. Только после подтверждения открывается SMTP-соединение."
    ),
    "mailbox_not_found": (
        "Проверьте имя папки (INBOX, Sent, Archive, …). Список папок можно "
        "получить в почтовом клиенте; имена чувствительны к регистру на некоторых серверах."
    ),
}


def mail_error_text(code: str, **params: Any) -> str:
    template = MESSAGES.get(code, MESSAGES["internal_error"])
    try:
        return template.format(**params)
    except (KeyError, IndexError, ValueError):
        return template


class MailToolError(Exception):
    """Mail failure with a stable code, Russian text and optional hint."""

    def __init__(self, code: str, *, hint: str | None = None, **params: Any) -> None:
        self.code = code
        self.params = params
        self.hint = hint
        super().__init__(mail_error_text(code, **params))


def _scrub(secret: str, text: Any) -> str:
    """Remove *secret* from *text*; every outward-facing string passes here."""
    value = str(text or "")
    if secret:
        value = value.replace(secret, "***")
    return value


def error_payload(code: str, *, hint: str | None = None, **fields: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "ok": False,
        "error": mail_error_text(code, **fields),
        "code": code,
        "message": mail_error_text(code, **fields),
    }
    advice = hint or HINTS.get(code)
    if advice:
        payload["hint"] = advice
    for key, value in fields.items():
        payload.setdefault(key, value)
    return payload


def error_result(code: str, *, hint: str | None = None, **fields: Any) -> str:
    return json.dumps(error_payload(code, hint=hint, **fields), ensure_ascii=False)


# ── settings ────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class MailConfig:
    """Resolved account settings.  ``password`` is excluded from ``repr``."""

    imap_host: str
    imap_port: int
    imap_security: str
    smtp_host: str
    smtp_port: int
    smtp_security: str
    username: str
    from_addr: str
    mailbox: str
    password: str = field(repr=False)
    password_env: str = field(repr=False, default="PRISM_MAIL_PASSWORD")


def _mail_section() -> dict[str, Any]:
    """The ``mail`` mapping from config.yaml; ``{}`` when absent or unreadable."""
    try:
        from hermes_cli.config import load_config_readonly

        config = load_config_readonly()
    except Exception:
        return {}
    section = None
    if isinstance(config, dict):
        section = config.get("mail") or config.get("email")
    return section if isinstance(section, dict) else {}


def _pick(*values: Any) -> str:
    for value in values:
        if value is None:
            continue
        text = str(value).strip()
        if text:
            return text
    return ""


def _env_value(name: str) -> str:
    """Environment first, then ``~/.hermes/.env`` through the config helper."""
    value = os.environ.get(name)
    if value:
        return str(value)
    try:
        from hermes_cli.config import get_env_value

        return str(get_env_value(name) or "")
    except Exception:
        return ""


def _port(value: Any, default: int, field_name: str) -> int:
    if value is None or str(value).strip() == "":
        return default
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError) as exc:
        raise MailToolError(
            "config_invalid", field=field_name, reason="ожидается целое число"
        ) from exc
    if not 1 <= number <= 65535:
        raise MailToolError(
            "config_invalid", field=field_name, reason="порт должен быть от 1 до 65535"
        )
    return number


def _security(value: Any, port: int, *, imap: bool) -> str:
    """Normalize security: ssl | starttls | none, inferring it from the port."""
    text = str(value or "").strip().lower().replace("-", "").replace("_", "")
    aliases = {
        "ssl": "ssl", "tls": "ssl", "imaps": "ssl", "smtps": "ssl",
        "starttls": "starttls", "tlsstarttls": "starttls", "imapstarttls": "starttls",
        "none": "none", "plain": "none", "off": "none", "no": "none",
    }
    if text in aliases:
        return aliases[text]
    if text:
        raise MailToolError(
            "config_invalid",
            field="security",
            reason="допустимо ssl, starttls или none",
        )
    if imap:
        return "ssl" if port == 993 else "starttls"
    return "ssl" if port == 465 else "starttls"


def _assert_tls_allowed(host: str, security: str, port: int, *, kind: str) -> None:
    if security != "none":
        return
    if host.casefold() in _LOCAL_HOSTS:
        return
    raise MailToolError(
        "tls_required",
        server=host,
        port=port,
        reason=(
            f"для {kind} выбрано security: none, а сервер не локальный. "
            "Пароль не будет отправлен по незашифрованному каналу"
        ),
    )


def load_mail_config() -> MailConfig:
    """Resolve account settings from config.yaml and ``PRISM_MAIL_*`` env vars."""
    section = _mail_section()

    imap_host = _pick(os.environ.get("PRISM_MAIL_HOST"), section.get("host"),
                      section.get("imap_host"))
    username = _pick(os.environ.get("PRISM_MAIL_USERNAME"),
                     os.environ.get("PRISM_MAIL_USER"), section.get("username"),
                     section.get("user"), section.get("login"))
    smtp_host = _pick(os.environ.get("PRISM_MAIL_SMTP_HOST"),
                      section.get("smtp_host"), imap_host)
    from_addr = _pick(os.environ.get("PRISM_MAIL_FROM"), section.get("from"),
                      section.get("from_addr"), username)
    mailbox = _pick(os.environ.get("PRISM_MAIL_MAILBOX"), section.get("mailbox"),
                    "INBOX")

    if not imap_host:
        raise MailToolError("config_missing", field="host (IMAP)")
    if not username:
        raise MailToolError("config_missing", field="username")

    imap_security_raw = _pick(
        os.environ.get("PRISM_MAIL_SECURITY"),
        section.get("imap_security"),
        section.get("security"),
    )
    imap_default_port = (
        143
        if imap_security_raw.strip().lower() in {"starttls", "none", "plain", "off", "no"}
        else 993
    )
    imap_port = _port(
        _pick(os.environ.get("PRISM_MAIL_PORT"), section.get("imap_port"),
              section.get("port")),
        imap_default_port,
        "port",
    )
    imap_security = _security(imap_security_raw, imap_port, imap=True)
    smtp_security_raw = _pick(
        os.environ.get("PRISM_MAIL_SMTP_SECURITY"), section.get("smtp_security")
    )
    smtp_default_port = (
        25
        if smtp_security_raw.strip().lower() in {"none", "plain", "off", "no"}
        else 587
        if smtp_security_raw.strip().lower() == "starttls"
        else 465
    )
    smtp_port = _port(
        _pick(os.environ.get("PRISM_MAIL_SMTP_PORT"), section.get("smtp_port")),
        smtp_default_port,
        "smtp_port",
    )
    smtp_security = _security(smtp_security_raw, smtp_port, imap=False)
    _assert_tls_allowed(imap_host, imap_security, imap_port, kind="IMAP")
    _assert_tls_allowed(smtp_host, smtp_security, smtp_port, kind="SMTP")

    password_env = _pick(
        os.environ.get("PRISM_MAIL_PASSWORD_ENV"), section.get("password_env"),
        "PRISM_MAIL_PASSWORD",
    )
    password_source = _pick(
        os.environ.get("PRISM_MAIL_PASSWORD_SOURCE"), section.get("password_source"), "env"
    ).casefold()
    if password_source == "keychain":
        # The desktop app stores the password only in the macOS Keychain and
        # records ``password_source: keychain`` in config.yaml.  An explicit
        # environment value still wins so a CLI operator can override a stale
        # Keychain item without editing the app configuration.
        password = _env_value(password_env)
        if not password:
            try:
                password = mail_settings.load_password() or ""
            except mail_settings.MailSettingsError as exc:
                raise MailToolError(exc.code, hint=exc.hint) from exc
        if not password:
            raise MailToolError("config_missing", field="password (Связка ключей)")
    else:
        password = _env_value(password_env)
        if not password:
            raise MailToolError(
                "config_missing", field=f"password (переменная {password_env})"
            )

    return MailConfig(
        imap_host=imap_host,
        imap_port=imap_port,
        imap_security=imap_security,
        smtp_host=smtp_host,
        smtp_port=smtp_port,
        smtp_security=smtp_security,
        username=username,
        from_addr=from_addr or username,
        mailbox=mailbox,
        password=password,
        password_env=password_env,
    )


# ── argument helpers ────────────────────────────────────────────────────────


def coerce_timeout(value: Any) -> float:
    if value is None or value == "":
        return DEFAULT_TIMEOUT
    if isinstance(value, bool):
        raise MailToolError("timeout_invalid", maximum=int(MAX_TIMEOUT))
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise MailToolError("timeout_invalid", maximum=int(MAX_TIMEOUT)) from exc
    if not 1 <= number <= MAX_TIMEOUT:
        raise MailToolError("timeout_invalid", maximum=int(MAX_TIMEOUT))
    return number


def coerce_limit(value: Any, maximum: int = MAX_LIMIT) -> int:
    if value is None or value == "":
        return DEFAULT_LIMIT
    if isinstance(value, bool):
        raise MailToolError("limit_invalid", maximum=maximum)
    try:
        number = int(value)
    except (TypeError, ValueError) as exc:
        raise MailToolError("limit_invalid", maximum=maximum) from exc
    if not 1 <= number <= maximum:
        raise MailToolError("limit_invalid", maximum=maximum)
    return number


def _clean_mailbox(value: Any) -> str:
    text = str(value or "INBOX").strip() or "INBOX"
    if any(ch in text for ch in "\r\n\x00\""):
        raise MailToolError("mailbox_invalid")
    return text


def _clean_search_term(value: Any, field_name: str) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    if len(text) > MAX_SEARCH_TERM_CHARS:
        raise MailToolError(
            "invalid_argument",
            reason=f"Значение {field_name} длиннее {MAX_SEARCH_TERM_CHARS} символов.",
        )
    if any(ch in text for ch in "\r\n\x00"):
        raise MailToolError(
            "invalid_argument",
            reason=f"Значение {field_name} содержит перевод строки или нулевой символ.",
        )
    return text


def _clean_header(value: Any, field_name: str, limit: int) -> str:
    text = str(value or "").strip()
    if any(ch in text for ch in "\r\n\x00"):
        raise MailToolError("header_invalid", field=field_name)
    if len(text) > limit:
        raise MailToolError("send_subject_too_long", limit=limit)
    return text


def _recipients(value: Any, field_name: str) -> list[str]:
    """Parse and validate To/Cc/Bcc into ``Name <addr>`` strings (deduped)."""
    if value is None:
        return []
    raw_items = value if isinstance(value, (list, tuple)) else [value]
    cleaned: list[str] = []
    for raw in raw_items:
        text = str(raw or "").strip()
        if not text:
            continue
        if any(ch in text for ch in "\r\n\x00"):
            raise MailToolError("header_invalid", field=field_name)
        for name, address in getaddresses([text]):
            address = (address or "").strip()
            if not address:
                continue
            if (
                "@" not in address
                or any(ch.isspace() for ch in address)
                or any(ch in address for ch in ",;<>")
            ):
                raise MailToolError("send_recipient_invalid", address=address[:120])
            formatted = formataddr((name.strip(), address)) if name.strip() else address
            if formatted not in cleaned:
                cleaned.append(formatted)
    if len(cleaned) > MAX_RECIPIENTS:
        raise MailToolError(
            "invalid_argument",
            reason=f"Слишком много получателей: максимум {MAX_RECIPIENTS}.",
        )
    return cleaned


def _uid(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        raise MailToolError("uid_required")
    if not _UID_RE.match(text) or int(text) <= 0:
        raise MailToolError("uid_invalid")
    return text


# ── IMAP transport ──────────────────────────────────────────────────────────


def _quote_astring(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def encode_imap_mailbox(value: str) -> str:
    """Encode a mailbox name as IMAP modified UTF-7 (RFC 3501 §5.1.3).

    ASCII names pass through unchanged; a Cyrillic or other non-ASCII name is
    sent as ``&...-`` base64 chunks, which every IMAP4rev1 server understands
    without the optional UTF8=ACCEPT extension.
    """
    text = str(value or "")
    if text.isascii():
        return text
    out: list[str] = []
    index = 0
    while index < len(text):
        character = text[index]
        if character == "&":
            out.append("&-")
            index += 1
        elif ord(character) < 128:
            out.append(character)
            index += 1
        else:
            end = index
            while end < len(text) and ord(text[end]) >= 128:
                end += 1
            encoded = base64.b64encode(text[index:end].encode("utf-16-be")).decode("ascii")
            out.append("+" + encoded.rstrip("=").replace("/", ",") + "-")
            index = end
    return "".join(out)


def decode_imap_mailbox(value: str) -> str:
    """Decode an IMAP modified UTF-7 mailbox name (RFC 3501 §5.1.3)."""
    text = str(value or "")
    if "&" not in text:
        return text
    out: list[str] = []
    index = 0
    while index < len(text):
        character = text[index]
        if character != "&":
            out.append(character)
            index += 1
            continue
        end = text.find("-", index + 1)
        if end == -1:
            out.append("&")
            break
        chunk = text[index + 1:end]
        if not chunk:
            out.append("&")
        else:
            encoded = chunk.replace(",", "/")
            padding = "=" * (-len(encoded) % 4)
            try:
                out.append(base64.b64decode(encoded + padding).decode("utf-16-be"))
            except (ValueError, UnicodeDecodeError):
                out.append(text[index:end + 1])
        index = end + 1
    return "".join(out)


def _quote_bytes(value: str) -> bytes:
    data = value.encode("utf-8")
    return b'"' + data.replace(b"\\", b"\\\\").replace(b'"', b'\\"') + b'"'


def _connection_reason(exc: BaseException) -> str:
    if isinstance(exc, (socket.timeout, TimeoutError)):
        return "истекло время ожидания"
    if isinstance(exc, socket.gaierror):
        return "не удалось разрешить имя хоста"
    if isinstance(exc, ConnectionRefusedError):
        return "сервер отклонил соединение (порт закрыт?)"
    if isinstance(exc, ConnectionResetError):
        return "соединение сброшено сервером"
    if isinstance(exc, OSError) and getattr(exc, "errno", None) == 65:
        return "нет маршрута до сервера"
    detail = str(exc).strip()
    return detail or exc.__class__.__name__


def _tls_reason(exc: BaseException) -> str:
    detail = str(exc).strip()
    return detail or "сервер не принял TLS-соединение"


def _is_tls_message(text: str) -> bool:
    low = text.casefold()
    return any(
        marker in low
        for marker in ("ssl", "tls", "certificate", "unknown protocol", "wrong version")
    )


def open_imap(config: MailConfig, timeout: float) -> imaplib.IMAP4:
    """Open one IMAP connection with the configured security mode."""
    try:
        if config.imap_security == "ssl":
            return imaplib.IMAP4_SSL(
                config.imap_host, config.imap_port, timeout=timeout
            )
        connection = imaplib.IMAP4(
            config.imap_host, config.imap_port, timeout=timeout
        )
        if config.imap_security == "starttls":
            try:
                typ, _ = connection.starttls(context=ssl.create_default_context())
            except Exception:
                try:
                    connection.shutdown()
                except Exception:
                    pass
                raise
            if typ != "OK":
                try:
                    connection.shutdown()
                except Exception:
                    pass
                raise MailToolError(
                    "tls_required",
                    server=config.imap_host,
                    port=config.imap_port,
                    reason="сервер отклонил STARTTLS",
                )
        return connection
    except MailToolError:
        raise
    except (ssl.SSLError, ssl.CertificateError) as exc:
        raise MailToolError(
            "tls_required",
            server=config.imap_host,
            port=config.imap_port,
            reason=_tls_reason(exc),
        ) from exc
    except (OSError, imaplib.IMAP4.abort, imaplib.IMAP4.error) as exc:
        text = _scrub(config.password, _connection_reason(exc))
        if _is_tls_message(text):
            raise MailToolError(
                "tls_required",
                server=config.imap_host,
                port=config.imap_port,
                reason=text,
            ) from exc
        raise MailToolError(
            "connection_failed",
            server=config.imap_host,
            port=config.imap_port,
            reason=text,
        ) from exc


@contextmanager
def imap_session(config: MailConfig, timeout: float) -> Iterator[imaplib.IMAP4]:
    """Open, authenticate and always close one IMAP session."""
    connection = open_imap(config, timeout)
    try:
        try:
            typ, data = connection.login(config.username, config.password)
        except (ssl.SSLError, ssl.CertificateError) as exc:
            raise MailToolError(
                "tls_required",
                server=config.imap_host,
                port=config.imap_port,
                reason=_tls_reason(exc),
            ) from exc
        except UnicodeEncodeError as exc:
            raise MailToolError(
                "auth_failed",
                username=config.username,
                hint=(
                    "Логин или пароль содержат не-ASCII символы, которые IMAP LOGIN "
                    "не передаёт. Используйте пароль приложения из ASCII."
                ),
            ) from exc
        except imaplib.IMAP4.abort as exc:
            raise MailToolError(
                "connection_failed",
                server=config.imap_host,
                port=config.imap_port,
                reason=_scrub(config.password, _connection_reason(exc)),
            ) from exc
        except imaplib.IMAP4.error as exc:
            text = _scrub(config.password, str(exc))
            if _is_tls_message(text):
                raise MailToolError(
                    "tls_required",
                    server=config.imap_host,
                    port=config.imap_port,
                    reason=text,
                ) from exc
            raise MailToolError(
                "auth_failed", username=config.username, server=text[:300]
            ) from exc
        except OSError as exc:
            raise MailToolError(
                "connection_failed",
                server=config.imap_host,
                port=config.imap_port,
                reason=_scrub(config.password, _connection_reason(exc)),
            ) from exc
        if typ != "OK":
            raise MailToolError(
                "auth_failed",
                username=config.username,
                server=_scrub(config.password, str(data[-1] if data else ""))[:300],
            )
        yield connection
    finally:
        try:
            connection.logout()
        except Exception:
            pass


def select_mailbox(connection: imaplib.IMAP4, mailbox: str) -> str:
    """Select a mailbox read-only (a read must never change flags)."""
    typ, _ = connection.select(_quote_astring(encode_imap_mailbox(mailbox)), readonly=True)
    if typ != "OK":
        raise MailToolError("mailbox_not_found", mailbox=mailbox)
    return mailbox


def _mailbox_names(data: Sequence[Any] | None) -> list[str]:
    """Folder names from an IMAP LIST response, decoded for display."""
    names: list[str] = []
    for item in data or []:
        if isinstance(item, (bytes, bytearray)):
            text = bytes(item).decode("utf-8", "replace")
        elif isinstance(item, str):
            text = item
        else:
            continue
        match = _LIST_RESPONSE_RE.match(text.strip())
        if not match:
            continue
        name = match.group("name").strip()
        name = re.sub(r"^\{\d+\}\r?\n", "", name)
        if len(name) >= 2 and name.startswith('"') and name.endswith('"'):
            name = name[1:-1].replace('\\"', '"').replace("\\\\", "\\")
        if name:
            names.append(decode_imap_mailbox(name))
    return names


def test_mail_connection(params: dict[str, Any] | None = None) -> dict[str, Any]:
    """Check IMAP login and LIST for the given (optionally unsaved) settings.

    Returns a UI-ready mapping in every case.  The password is used only for
    ``IMAP LOGIN``; it is never echoed in the success or failure payload.
    """
    started = time.monotonic()
    params = params if isinstance(params, dict) else {}
    section = _mail_section()
    overrides = params.get("settings") if isinstance(params.get("settings"), dict) else params
    merged = dict(section)
    for key in ("host", "imap_host", "port", "imap_port", "username", "user", "login",
                "smtp_host", "smtp_port", "from", "from_addr", "mailbox"):
        if key in overrides and overrides[key] is not None:
            merged[key] = overrides[key]

    secret = ""
    try:
        normalized = mail_settings.normalize_settings(merged)
        password = params.get("password")
        if not isinstance(password, str) or not password:
            source = _pick(
                os.environ.get("PRISM_MAIL_PASSWORD_SOURCE"),
                section.get("password_source"),
                "env",
            ).casefold()
            password_env = _pick(
                os.environ.get("PRISM_MAIL_PASSWORD_ENV"),
                section.get("password_env"),
                "PRISM_MAIL_PASSWORD",
            )
            if source == "keychain" and not _env_value(password_env):
                password = mail_settings.load_password() or ""
            else:
                password = _env_value(password_env)
        if not password:
            raise MailToolError("config_missing", field="password")
        secret = password
        timeout = coerce_timeout(params.get("timeout"))
        imap_security = _security(
            _pick(section.get("imap_security"), section.get("security")),
            normalized["port"],
            imap=True,
        )
        smtp_security = _security(
            _pick(section.get("smtp_security")), normalized["smtp_port"], imap=False
        )
        config = MailConfig(
            imap_host=normalized["host"],
            imap_port=normalized["port"],
            imap_security=imap_security,
            smtp_host=normalized["smtp_host"],
            smtp_port=normalized["smtp_port"],
            smtp_security=smtp_security,
            username=normalized["username"],
            from_addr=normalized["from"],
            mailbox=normalized["mailbox"],
            password=password,
        )
        _assert_tls_allowed(config.imap_host, config.imap_security, config.imap_port, kind="IMAP")
        _assert_tls_allowed(config.smtp_host, config.smtp_security, config.smtp_port, kind="SMTP")
        with imap_session(config, timeout) as connection:
            try:
                typ, data = connection.list()
            except (imaplib.IMAP4.error, imaplib.IMAP4.abort, OSError) as exc:
                raise MailToolError(
                    "connection_failed",
                    server=config.imap_host,
                    port=config.imap_port,
                    reason=_scrub(password, _connection_reason(exc))[:300],
                ) from exc
        if typ != "OK":
            raise MailToolError(
                "connection_failed",
                server=config.imap_host,
                port=config.imap_port,
                reason="сервер отклонил запрос списка папок",
            )
        folders = _mailbox_names(data)
    except mail_settings.MailSettingsError as exc:
        payload = error_payload(exc.code, hint=exc.hint, **exc.params)
        payload["folder_count"] = 0
        payload["folders"] = []
        payload["elapsed_ms"] = int((time.monotonic() - started) * 1000)
        return payload
    except MailToolError as exc:
        payload = error_payload(exc.code, hint=exc.hint, **exc.params)
        payload["folder_count"] = 0
        payload["folders"] = []
        payload["elapsed_ms"] = int((time.monotonic() - started) * 1000)
        return payload
    except Exception as exc:  # noqa: BLE001 - never leak a password through a traceback
        payload = error_payload("internal_error", detail=_scrub(secret, exc.__class__.__name__))
        payload["folder_count"] = 0
        payload["folders"] = []
        payload["elapsed_ms"] = int((time.monotonic() - started) * 1000)
        return payload
    return {
        "ok": True,
        "message": f"Подключение установлено: доступно папок {len(folders)}.",
        "mailbox": config.mailbox,
        "server": f"{config.imap_host}:{config.imap_port}",
        "folder_count": len(folders),
        "folders": folders[:50],
        "elapsed_ms": int((time.monotonic() - started) * 1000),
    }


_LIST_RESPONSE_RE = re.compile(
    r'^\([^)]*\)\s+(?:"(?:\\.|[^"])*"|NIL|\S+)\s+(?P<name>.+)$', re.IGNORECASE
)


def _parse_uid_list(data: Sequence[Any] | None) -> list[str]:
    if not data:
        return []
    first = data[0]
    if isinstance(first, (bytes, bytearray)):
        raw = bytes(first)
    elif isinstance(first, str):
        raw = first.encode("ascii", "ignore")
    else:
        return []
    return [part.decode("ascii", "ignore") for part in raw.split() if part.isdigit()]


def uid_search(connection: imaplib.IMAP4, criteria: Sequence[bytes]) -> list[str]:
    try:
        typ, data = connection.uid("SEARCH", *criteria)
    except imaplib.IMAP4.error as exc:
        raise MailToolError("search_failed", detail=str(exc)[:300]) from exc
    if typ != "OK":
        detail = data[-1] if data else b""
        if isinstance(detail, bytes):
            detail = detail.decode("utf-8", "replace")
        raise MailToolError("search_failed", detail=str(detail)[:300])
    return _parse_uid_list(data)


def _first_literal(data: Sequence[Any] | None) -> tuple[bytes, bytes]:
    """Return ``(literal, meta)`` from an imaplib FETCH response."""
    for item in data or []:
        if isinstance(item, tuple) and len(item) >= 2:
            meta = item[0] if isinstance(item[0], (bytes, bytearray)) else b""
            body = item[1]
            if isinstance(body, (bytes, bytearray)):
                return bytes(body), bytes(meta)
        elif isinstance(item, (bytes, bytearray)):
            # Some servers put only the literal on the list; no meta to parse.
            return bytes(item), b""
    return b"", b""


def _flags_from_meta(meta: bytes) -> list[str]:
    match = _FLAG_RE.search(meta.decode("latin-1", "replace"))
    if not match:
        return []
    return [part for part in match.group(1).split() if part]


def _size_from_meta(meta: bytes) -> int | None:
    match = _SIZE_RE.search(meta.decode("latin-1", "replace"))
    return int(match.group(1)) if match else None


def decode_header_value(value: Any) -> str:
    """Decode RFC 2047 header chunks into one readable string."""
    if value is None:
        return ""
    try:
        chunks = decode_header(str(value))
    except Exception:
        return str(value).strip()
    parts: list[str] = []
    for chunk, charset in chunks:
        if isinstance(chunk, (bytes, bytearray)):
            encoding = charset or "utf-8"
            try:
                parts.append(bytes(chunk).decode(encoding, "replace"))
            except LookupError:
                parts.append(bytes(chunk).decode("utf-8", "replace"))
        else:
            parts.append(str(chunk))
    return "".join(parts).strip()


def _date_iso(raw: str) -> str | None:
    if not raw:
        return None
    try:
        parsed = parsedate_to_datetime(raw)
    except (TypeError, ValueError, IndexError):
        return None
    if parsed is None:
        return None
    try:
        return parsed.isoformat()
    except Exception:
        return None


def fetch_summary(connection: imaplib.IMAP4, uid: str) -> dict[str, Any] | None:
    """Fetch headers, flags and size for one uid without setting ``\\Seen``."""
    typ, data = connection.uid(
        "FETCH",
        uid,
        "(FLAGS RFC822.SIZE BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE MESSAGE-ID)])",
    )
    if typ != "OK":
        return None
    raw, meta = _first_literal(data)
    if not raw:
        return None
    message = email.message_from_bytes(raw)
    flags = _flags_from_meta(meta)
    raw_date = decode_header_value(message.get("Date"))
    return {
        "uid": uid,
        "from": decode_header_value(message.get("From")),
        "subject": decode_header_value(message.get("Subject")),
        "date": raw_date,
        "date_iso": _date_iso(raw_date),
        "message_id": decode_header_value(message.get("Message-ID")),
        "flags": flags,
        "unread": "\\Seen" not in flags,
        "size": _size_from_meta(meta),
    }


def _summaries(connection: imaplib.IMAP4, uids: Sequence[str]) -> list[dict[str, Any]]:
    messages: list[dict[str, Any]] = []
    for uid in uids:
        summary = fetch_summary(connection, uid)
        if summary is not None:
            messages.append(summary)
    return messages


# ── message body ────────────────────────────────────────────────────────────


class _HTMLTextExtractor(HTMLParser):
    """Collect visible text from HTML, one block per line (stdlib only)."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.title = ""
        self._skip_depth = 0
        self._in_title = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        lowered = tag.casefold()
        if lowered in _HTML_SKIP_TAGS:
            self._skip_depth += 1
            return
        if lowered == "title":
            self._in_title = True
            return
        if lowered in _HTML_BLOCK_TAGS:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        lowered = tag.casefold()
        if lowered in _HTML_SKIP_TAGS:
            self._skip_depth = max(0, self._skip_depth - 1)
            return
        if lowered == "title":
            self._in_title = False
            return
        if lowered in _HTML_BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title += data
        if not self._skip_depth:
            self.parts.append(data)


def normalize_lines(text: str) -> list[str]:
    """Collapse whitespace, drop empty lines and adjacent duplicates."""
    lines: list[str] = []
    for raw in str(text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = re.sub(r"[ \t\u00a0]+", " ", raw).strip()
        if not line:
            continue
        if lines and lines[-1] == line:
            continue
        lines.append(line)
    return lines


def html_to_text(html: str) -> tuple[str, str]:
    """Return ``(title, visible_text)`` for an HTML document."""
    parser = _HTMLTextExtractor()
    try:
        parser.feed(str(html or ""))
        parser.close()
    except Exception:
        pass
    return normalize_text(parser.title), normalize_text("".join(parser.parts))


def normalize_text(text: str) -> str:
    return "\n".join(normalize_lines(text))


def _decode_part(part: Message) -> str:
    payload = part.get_payload(decode=True)
    if payload is None:
        raw = part.get_payload()
        return raw if isinstance(raw, str) else ""
    charset = part.get_content_charset() or "utf-8"
    try:
        return payload.decode(charset, "replace")
    except LookupError:
        return payload.decode("utf-8", "replace")


def extract_message_body(message: Message) -> tuple[str, list[dict[str, Any]], str]:
    """Return ``(text_body, attachments, content_type)`` without attachment bytes."""
    attachments: list[dict[str, Any]] = []
    plain: list[str] = []
    rich: list[str] = []

    for part in message.walk():
        if part.is_multipart():
            continue
        content_type = part.get_content_type()
        filename = part.get_filename()
        disposition = (part.get_content_disposition() or "").casefold()
        if filename or disposition == "attachment":
            # Never decode an attachment just to report its size: the encoded
            # payload length is enough and keeps a 50 MB PDF out of memory.
            encoded = part.get_payload(decode=False)
            if isinstance(encoded, (bytes, bytearray)):
                size = len(encoded)
            elif isinstance(encoded, str) and len(encoded) <= 1_000_000:
                decoded = part.get_payload(decode=True)
                size = len(decoded) if isinstance(decoded, (bytes, bytearray)) else len(encoded)
            elif isinstance(encoded, str):
                size = max(0, len(encoded) * 3 // 4)
            else:
                size = 0
            attachments.append(
                {
                    "filename": decode_header_value(filename) or "(без имени)",
                    "content_type": content_type,
                    "size": size,
                }
            )
            continue
        if content_type == "text/plain":
            plain.append(_decode_part(part))
        elif content_type == "text/html":
            rich.append(_decode_part(part))

    body = "\n".join(plain).strip()
    if not body and rich:
        body = html_to_text("\n".join(rich))[1]
    if not body:
        body = ""
    return body, attachments, message.get_content_type()


def fetch_raw_message(connection: imaplib.IMAP4, uid: str) -> bytes | None:
    typ, data = connection.uid("FETCH", uid, "(BODY.PEEK[])")
    if typ != "OK":
        return None
    raw, _ = _first_literal(data)
    return raw or None


def fetch_body_excerpt(connection: imaplib.IMAP4, uid: str) -> str:
    """Bounded body prefix used by the local search fallback."""
    typ, data = connection.uid(
        "FETCH", uid, f"(BODY.PEEK[]<0.{SEARCH_EXCERPT_BYTES}>)"
    )
    if typ != "OK":
        return ""
    raw, _ = _first_literal(data)
    if not raw:
        return ""
    message = email.message_from_bytes(raw)
    body, _attachments, _content_type = extract_message_body(message)
    return body


# ── actions ─────────────────────────────────────────────────────────────────


def action_list(config: MailConfig, args: dict[str, Any], timeout: float) -> str:
    limit = coerce_limit(args.get("limit"))
    mailbox = _clean_mailbox(args.get("mailbox") or config.mailbox)
    with imap_session(config, timeout) as connection:
        select_mailbox(connection, mailbox)
        uids = uid_search(connection, [b"ALL"])
        chosen = list(reversed(uids[-limit:]))
        messages = _summaries(connection, chosen)
    return json.dumps(
        {
            "ok": True,
            "action": "list",
            "mailbox": mailbox,
            "count": len(messages),
            "total": len(uids),
            "limit": limit,
            "messages": messages,
        },
        ensure_ascii=False,
    )


def _search_criteria(
    sender: str, subject: str, text: str, unread: bool
) -> list[bytes]:
    criteria: list[bytes] = []
    for key, value in (("FROM", sender), ("SUBJECT", subject), ("TEXT", text)):
        if value:
            criteria.extend([key.encode("ascii"), _quote_bytes(value)])
    if unread:
        criteria.append(b"UNSEEN")
    if any(value and not value.isascii() for value in (sender, subject, text)):
        criteria = [b"CHARSET", b"UTF-8"] + criteria
    return criteria


def _local_search(
    connection: imaplib.IMAP4,
    sender: str,
    subject: str,
    text: str,
    unread: bool,
    limit: int,
) -> tuple[list[dict[str, Any]], int]:
    """Inspect the newest messages client-side when the server rejects UTF-8 SEARCH."""
    uids = uid_search(connection, [b"ALL"])
    tail = list(reversed(uids[-SEARCH_SCAN_LIMIT:]))
    sender_low = sender.casefold()
    subject_low = subject.casefold()
    text_low = text.casefold()
    found: list[dict[str, Any]] = []
    for uid in tail:
        summary = fetch_summary(connection, uid)
        if summary is None:
            continue
        if unread and not summary["unread"]:
            continue
        if sender_low and sender_low not in summary["from"].casefold():
            continue
        if subject_low and subject_low not in summary["subject"].casefold():
            continue
        if text_low:
            body = fetch_body_excerpt(connection, uid).casefold()
            if text_low not in body:
                continue
        found.append(summary)
        if len(found) >= limit:
            break
    return found, len(tail)


def action_search(config: MailConfig, args: dict[str, Any], timeout: float) -> str:
    sender = _clean_search_term(args.get("sender"), "sender")
    subject = _clean_search_term(args.get("subject"), "subject")
    text = _clean_search_term(args.get("text"), "text")
    unread = bool(args.get("unread"))
    if not any((sender, subject, text, unread)):
        raise MailToolError("search_empty")
    limit = coerce_limit(args.get("limit"))
    mailbox = _clean_mailbox(args.get("mailbox") or config.mailbox)
    mode = "server"
    scanned = 0
    with imap_session(config, timeout) as connection:
        select_mailbox(connection, mailbox)
        criteria = _search_criteria(sender, subject, text, unread)
        try:
            uids = uid_search(connection, criteria)
            chosen = list(reversed(uids[-limit:]))
            messages = _summaries(connection, chosen)
        except MailToolError as exc:
            if exc.code != "search_failed" or not any(
                value and not value.isascii() for value in (sender, subject, text)
            ):
                raise
            mode = "local_scan"
            messages, scanned = _local_search(
                connection, sender, subject, text, unread, limit
            )
            uids = messages
    return json.dumps(
        {
            "ok": True,
            "action": "search",
            "mailbox": mailbox,
            "mode": mode,
            "scanned": scanned,
            "query": {
                "sender": sender,
                "subject": subject,
                "text": text,
                "unread": unread,
            },
            "count": len(messages),
            "total": len(uids),
            "limit": limit,
            "messages": messages,
        },
        ensure_ascii=False,
    )


def _read_headers(message: Message) -> dict[str, Any]:
    raw_date = decode_header_value(message.get("Date"))
    return {
        "from": decode_header_value(message.get("From")),
        "to": decode_header_value(message.get("To")),
        "cc": decode_header_value(message.get("Cc")),
        "subject": decode_header_value(message.get("Subject")),
        "date": raw_date,
        "date_iso": _date_iso(raw_date),
        "message_id": decode_header_value(message.get("Message-ID")),
    }


def action_read(config: MailConfig, args: dict[str, Any], timeout: float) -> str:
    uid = _uid(args.get("uid"))
    mailbox = _clean_mailbox(args.get("mailbox") or config.mailbox)
    with imap_session(config, timeout) as connection:
        select_mailbox(connection, mailbox)
        raw = fetch_raw_message(connection, uid)
        if not raw:
            raise MailToolError("message_not_found", uid=uid, mailbox=mailbox)
        message = email.message_from_bytes(raw)
        body, attachments, content_type = extract_message_body(message)
        headers = _read_headers(message)
    truncated = len(body) > MAX_BODY_CHARS
    if truncated:
        body = body[:MAX_BODY_CHARS]
    return json.dumps(
        {
            "ok": True,
            "action": "read",
            "mailbox": mailbox,
            "uid": uid,
            **headers,
            "content_type": content_type,
            "body": body,
            "body_truncated": truncated,
            "attachments": attachments,
            "attachment_count": len(attachments),
        },
        ensure_ascii=False,
    )


# ── SMTP ────────────────────────────────────────────────────────────────────


def _approval(arguments: dict[str, Any], description: str) -> str | None:
    """One-time Prism confirmation for send; only called when confirm=true."""
    return require_approval("mail", arguments, description)


def _smtp_connect(config: MailConfig, timeout: float) -> smtplib.SMTP:
    if config.smtp_security == "ssl":
        return smtplib.SMTP_SSL(
            config.smtp_host,
            config.smtp_port,
            timeout=timeout,
            context=ssl.create_default_context(),
        )
    connection = smtplib.SMTP(config.smtp_host, config.smtp_port, timeout=timeout)
    if config.smtp_security == "starttls":
        try:
            connection.ehlo()
            connection.starttls(context=ssl.create_default_context())
            connection.ehlo()
        except smtplib.SMTPNotSupportedError as exc:
            try:
                connection.close()
            except Exception:
                pass
            raise MailToolError(
                "tls_required",
                server=config.smtp_host,
                port=config.smtp_port,
                reason="сервер не поддерживает STARTTLS",
            ) from exc
    return connection


def build_message(
    config: MailConfig,
    *,
    to: Sequence[str],
    cc: Sequence[str],
    bcc: Sequence[str],
    subject: str,
    body: str,
) -> EmailMessage:
    message = EmailMessage()
    message["From"] = config.from_addr
    if to:
        message["To"] = ", ".join(to)
    if cc:
        message["Cc"] = ", ".join(cc)
    message["Subject"] = subject
    message["Message-ID"] = make_msgid()
    message.set_content(body)
    return message


def send_message(
    config: MailConfig,
    message: EmailMessage,
    timeout: float,
    recipients: Sequence[str] | None = None,
) -> dict[str, Any]:
    try:
        connection = _smtp_connect(config, timeout)
    except MailToolError:
        raise
    except (ssl.SSLError, ssl.CertificateError) as exc:
        raise MailToolError(
            "tls_required",
            server=config.smtp_host,
            port=config.smtp_port,
            reason=_tls_reason(exc),
        ) from exc
    except (OSError, smtplib.SMTPException) as exc:
        raise MailToolError(
            "connection_failed",
            server=config.smtp_host,
            port=config.smtp_port,
            reason=_scrub(config.password, _connection_reason(exc)),
        ) from exc
    try:
        try:
            connection.login(config.username, config.password)
        except smtplib.SMTPAuthenticationError as exc:
            raise MailToolError(
                "auth_failed",
                username=config.username,
                server=_scrub(config.password, str(exc))[:300],
            ) from exc
        except (ssl.SSLError, ssl.CertificateError) as exc:
            raise MailToolError(
                "tls_required",
                server=config.smtp_host,
                port=config.smtp_port,
                reason=_tls_reason(exc),
            ) from exc
        except (OSError, smtplib.SMTPException) as exc:
            raise MailToolError(
                "connection_failed",
                server=config.smtp_host,
                port=config.smtp_port,
                reason=_scrub(config.password, _connection_reason(exc)),
            ) from exc
        try:
            refused = connection.send_message(
                message, to_addrs=list(recipients) if recipients else None
            )
        except smtplib.SMTPRecipientsRefused as exc:
            raise MailToolError(
                "send_failed", detail="все получатели отклонены сервером"
            ) from exc
        except (smtplib.SMTPException, OSError) as exc:
            raise MailToolError(
                "send_failed", detail=_scrub(config.password, str(exc))[:300]
            ) from exc
        return dict(refused or {})
    finally:
        try:
            connection.quit()
        except Exception:
            try:
                connection.close()
            except Exception:
                pass


def action_send(config: MailConfig, args: dict[str, Any], timeout: float) -> str:
    to = _recipients(args.get("to"), "to")
    cc = _recipients(args.get("cc"), "cc")
    bcc = _recipients(args.get("bcc"), "bcc")
    if not to and not cc and not bcc:
        raise MailToolError("send_recipient_missing")
    subject = _clean_header(args.get("subject"), "subject", MAX_SUBJECT_CHARS)
    if not subject:
        raise MailToolError("send_subject_required")
    body = str(args.get("body") or "")
    if not body.strip():
        raise MailToolError("send_body_required")
    if len(body) > MAX_BODY_CHARS:
        raise MailToolError("send_body_too_long", limit=MAX_BODY_CHARS)

    if args.get("confirm") is not True:
        raise MailToolError("confirmation_required")

    description = (
        f"Отправить письмо на {', '.join(to[:5])}"
        + ("…" if len(to) > 5 else "")
        + f": «{subject[:120]}»"
    )
    blocked = _approval(
        {"to": to, "cc": cc, "bcc": bcc, "subject": subject}, description
    )
    if blocked:
        return blocked

    message = build_message(
        config, to=to, cc=cc, bcc=bcc, subject=subject, body=body
    )
    refused = send_message(
        config,
        message,
        timeout,
        recipients=[parseaddr(addr)[1] for addr in to + cc + bcc],
    )
    refused_addresses = {str(key) for key in refused}
    accepted = [
        addr
        for addr in to + cc + bcc
        if parseaddr(addr)[1] not in refused_addresses
    ]
    if len(refused) >= len(to + cc + bcc):
        raise MailToolError("send_failed", detail="все получатели отклонены сервером")
    return json.dumps(
        {
            "ok": True,
            "action": "send",
            "from": config.from_addr,
            "to": to,
            "cc": cc,
            "bcc_count": len(bcc),
            "subject": subject,
            "message_id": str(message.get("Message-ID") or ""),
            "accepted": accepted,
            "refused": sorted(str(key) for key in refused),
            "sent_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        },
        ensure_ascii=False,
    )


# ── dispatch / registration ─────────────────────────────────────────────────

ACTIONS = {
    "list": action_list,
    "search": action_search,
    "read": action_read,
    "send": action_send,
}


def mail_tool(action: Any = "list", **kwargs: Any) -> str:
    """Run one mail action.  Never raises: every failure is a coded JSON result."""
    started = time.monotonic()
    secret = ""
    try:
        name = str(action or "list").strip().lower()
        handler = ACTIONS.get(name)
        if handler is None:
            raise MailToolError("action_invalid", action=str(action))
        timeout = coerce_timeout(kwargs.pop("timeout", None))
        kwargs.pop("action", None)
        config = load_mail_config()
        secret = config.password
        result = handler(config, kwargs, timeout)
        try:
            payload = json.loads(result)
        except ValueError:
            payload = None
        if isinstance(payload, dict):
            payload.setdefault("elapsed_ms", int((time.monotonic() - started) * 1000))
            return json.dumps(payload, ensure_ascii=False)
        return result
    except MailToolError as exc:
        return error_result(exc.code, hint=exc.hint, **exc.params)
    except Exception as exc:  # noqa: BLE001 - never leak a password through a traceback
        return error_result(
            "internal_error", detail=_scrub(secret, exc.__class__.__name__)
        )


def _handle_mail(args: dict[str, Any], **_: Any) -> str:
    return mail_tool(
        action=args.get("action", "list"),
        mailbox=args.get("mailbox"),
        limit=args.get("limit"),
        sender=args.get("sender"),
        subject=args.get("subject"),
        text=args.get("text"),
        unread=args.get("unread"),
        uid=args.get("uid"),
        to=args.get("to"),
        cc=args.get("cc"),
        bcc=args.get("bcc"),
        body=args.get("body"),
        confirm=args.get("confirm"),
        timeout=args.get("timeout"),
    )


_SCHEMA = {
    "name": "mail",
    "description": (
        "Read and send email over IMAP/SMTP using only the Python standard library. "
        "Actions: list (newest N messages in a mailbox — INBOX by default, Sent or "
        "Archive when asked — with sender, subject, date, flags and unread state), "
        "search (by sender, subject, body text and/or unread; newest N matches), read "
        "(one message by uid with headers, plain-text body and attachment names/sizes "
        "but not attachment contents) and send (one plain-text email to validated "
        "recipients). Settings come from config.yaml "
        "mail.* or PRISM_MAIL_* environment variables; the password is read from "
        "the macOS Keychain when mail.password_source is keychain (the Prism "
        "Settings → Mail form writes it there) or from PRISM_MAIL_PASSWORD (or "
        "mail.password_env), and is never accepted as an argument, logged or "
        "returned. TLS is required for every non-localhost "
        "server; a plaintext attempt fails with tls_required. Reads are passive: the "
        "mailbox is selected read-only and messages are fetched with BODY.PEEK, so "
        "listing or reading does not mark anything as read. send requires confirm=true "
        "AND a live Prism approval card; without both, no SMTP connection is opened. "
        "Transport failures return coded Russian errors (auth_failed, "
        "connection_failed, tls_required, config_missing) with a repair hint. Limits: "
        "1-50 messages, 1-60 s timeout, 100000 characters of body."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["list", "search", "read", "send"],
                "default": "list",
                "description": "list, search, read or send.",
            },
            "mailbox": {
                "type": "string",
                "description": "IMAP mailbox; default INBOX (or mail.mailbox).",
            },
            "limit": {
                "type": "integer",
                "minimum": 1,
                "maximum": MAX_LIMIT,
                "default": DEFAULT_LIMIT,
                "description": "How many newest messages to return (1-50).",
            },
            "sender": {
                "type": "string",
                "description": "search: substring of the From header.",
            },
            "subject": {
                "type": "string",
                "description": "search: substring of the Subject; send: email subject.",
            },
            "text": {
                "type": "string",
                "description": "search: substring of the message body text.",
            },
            "unread": {
                "type": "boolean",
                "default": False,
                "description": "search: only messages without the \\Seen flag.",
            },
            "uid": {
                "type": ["string", "integer"],
                "description": "read: message uid from list or search.",
            },
            "to": {
                "type": ["string", "array"],
                "items": {"type": "string"},
                "description": "send: recipient(s), comma-separated or a list.",
            },
            "cc": {
                "type": ["string", "array"],
                "items": {"type": "string"},
                "description": "send: Cc recipient(s).",
            },
            "bcc": {
                "type": ["string", "array"],
                "items": {"type": "string"},
                "description": "send: Bcc recipient(s); not written to headers.",
            },
            "body": {
                "type": "string",
                "description": "send: plain-text body.",
            },
            "confirm": {
                "type": "boolean",
                "default": False,
                "description": (
                    "send: must be true; a Prism approval card is shown before SMTP."
                ),
            },
            "timeout": {
                "type": "number",
                "minimum": 1,
                "maximum": MAX_TIMEOUT,
                "default": DEFAULT_TIMEOUT,
                "description": "Connection and command timeout in seconds (1-60).",
            },
        },
        "required": ["action"],
        "additionalProperties": False,
    },
}


registry.register(
    name="mail",
    toolset="prism_mail",
    schema=_SCHEMA,
    handler=_handle_mail,
    description="Read and send email over IMAP/SMTP; sending needs confirmation.",
    emoji="✉️",
)


__all__ = [
    "ACTIONS",
    "DEFAULT_LIMIT",
    "MAX_BODY_CHARS",
    "MAX_LIMIT",
    "MAX_TIMEOUT",
    "MailConfig",
    "MailToolError",
    "action_list",
    "action_read",
    "action_search",
    "action_send",
    "build_message",
    "coerce_limit",
    "coerce_timeout",
    "decode_header_value",
    "decode_imap_mailbox",
    "encode_imap_mailbox",
    "error_payload",
    "extract_message_body",
    "fetch_summary",
    "html_to_text",
    "imap_session",
    "load_mail_config",
    "mail_tool",
    "normalize_lines",
    "normalize_text",
    "open_imap",
    "send_message",
    "test_mail_connection",
    "uid_search",
    "_SCHEMA",
]
