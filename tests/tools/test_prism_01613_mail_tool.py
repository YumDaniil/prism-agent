"""0.1.6.13 mail tool: IMAP list/search/read, SMTP send, settings and secrecy."""

from __future__ import annotations

import imaplib
import json
import ssl
from typing import Any

import pytest

from tools import prism_mail_tool as mail

HEADER_ALICE = (
    b"From: Alice <alice@example.com>\r\n"
    b"Subject: =?utf-8?b?0J7RgtGH0ZHRgg==?=\r\n"
    b"Date: Tue, 10 Nov 2026 12:00:00 +0300\r\n"
    b"Message-ID: <one@example.com>\r\n\r\n"
)
HEADER_BOB = (
    b"From: Bob <bob@example.com>\r\n"
    b"Subject: Invoice\r\n"
    b"Date: Wed, 11 Nov 2026 09:30:00 +0300\r\n"
    b"Message-ID: <two@example.com>\r\n\r\n"
)
HEADER_CAROL = (
    b"From: Carol <carol@example.com>\r\n"
    b"Subject: Newsletter\r\n"
    b"Date: Thu, 12 Nov 2026 18:15:00 +0300\r\n"
    b"Message-ID: <three@example.com>\r\n\r\n"
)


def payload(result: str) -> dict[str, Any]:
    value = json.loads(result)
    assert isinstance(value, dict)
    return value


def fetch_response(uid: str, raw: bytes, flags: str = "\\Seen", size: int = 100):
    meta = (
        f"{uid} (FLAGS ({flags}) RFC822.SIZE {size} "
        f"BODY[HEADER.FIELDS (FROM SUBJECT DATE MESSAGE-ID)] {{{len(raw)}}}"
    ).encode()
    return ("OK", [(meta, raw), b")"])


class FakeIMAP:
    instances: list["FakeIMAP"] = []
    headers: dict[str, bytes] = {}
    full_messages: dict[str, bytes] = {}
    search_result: tuple[str, list[bytes]] = ("OK", [b"1 2 3"])
    search_error: BaseException | None = None
    login_error: BaseException | None = None
    connect_error: BaseException | None = None

    def __init__(self, host: str, port: int, timeout: float | None = None, **kwargs):
        if type(self).connect_error:
            raise type(self).connect_error
        self.host = host
        self.port = port
        self.timeout = timeout
        self.kwargs = kwargs
        self.calls: list[tuple[Any, ...]] = []
        self.login_args: tuple[str, str] | None = None
        self.starttls_used = False
        type(self).instances.append(self)

    def login(self, username: str, password: str):
        if type(self).login_error:
            raise type(self).login_error
        self.login_args = (username, password)
        return ("OK", [b"logged in"])

    def starttls(self, context=None):
        self.starttls_used = True
        return ("OK", [b"starttls"])

    def select(self, mailbox: str, readonly: bool = False):
        self.calls.append(("SELECT", mailbox, readonly))
        return ("OK", [b"3"])

    def uid(self, command: str, *args: Any):
        self.calls.append((command, *args))
        if command == "SEARCH":
            if type(self).search_error:
                raise type(self).search_error
            criteria = b" ".join(arg for arg in args if isinstance(arg, bytes))
            if b"CHARSET" in criteria and type(self).search_error is None:
                raise imaplib.IMAP4.error("BAD CHARSET")
            return type(self).search_result
        if command == "FETCH":
            uid = str(args[0])
            section = str(args[1]) if len(args) > 1 else ""
            if "BODY.PEEK[]" in section and "<0." not in section:
                raw = type(self).full_messages.get(uid)
                return ("OK", [(b"1 (BODY[])", raw or b""), b")"])
            if "BODY.PEEK[]" in section:
                raw = type(self).full_messages.get(uid)
                return ("OK", [(b"1 (BODY[]<0>)", raw or b""), b")"])
            raw = type(self).headers.get(uid)
            if raw is None:
                return ("OK", [b""])
            return fetch_response(uid, raw)
        raise AssertionError(f"unexpected uid command {command}")

    def logout(self):
        return ("BYE", [b"bye"])


@pytest.fixture(autouse=True)
def settings(monkeypatch):
    for name in (
        "PRISM_MAIL_HOST", "PRISM_MAIL_PORT", "PRISM_MAIL_SECURITY",
        "PRISM_MAIL_USERNAME", "PRISM_MAIL_USER", "PRISM_MAIL_PASSWORD",
        "PRISM_MAIL_PASSWORD_ENV", "PRISM_MAIL_SMTP_HOST", "PRISM_MAIL_SMTP_PORT",
        "PRISM_MAIL_SMTP_SECURITY", "PRISM_MAIL_FROM", "PRISM_MAIL_MAILBOX",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("PRISM_MAIL_HOST", "imap.example.com")
    monkeypatch.setenv("PRISM_MAIL_USERNAME", "user@example.com")
    monkeypatch.setenv("PRISM_MAIL_PASSWORD", "s3cret-pass")
    monkeypatch.setenv("PRISM_MAIL_SECURITY", "ssl")
    monkeypatch.setenv("PRISM_MAIL_SMTP_HOST", "smtp.example.com")
    monkeypatch.setenv("PRISM_MAIL_SMTP_PORT", "465")
    monkeypatch.setenv("PRISM_MAIL_SMTP_SECURITY", "ssl")
    monkeypatch.setenv("PRISM_MAIL_FROM", "user@example.com")
    monkeypatch.setattr(mail, "_mail_section", lambda: {})
    FakeIMAP.instances = []
    FakeIMAP.headers = {"1": HEADER_ALICE, "2": HEADER_BOB, "3": HEADER_CAROL}
    FakeIMAP.full_messages = {}
    FakeIMAP.search_result = ("OK", [b"1 2 3"])
    FakeIMAP.search_error = None
    FakeIMAP.login_error = None
    FakeIMAP.connect_error = None
    monkeypatch.setattr(mail.imaplib, "IMAP4_SSL", FakeIMAP)
    return FakeIMAP


# ── settings ────────────────────────────────────────────────────────────────


class TestDispatch:
    def test_unknown_action_is_reported_before_config(self):
        result = payload(mail.mail_tool("archive"))

        assert result["code"] == "action_invalid"
        assert not FakeIMAP.instances


class TestSettings:
    def test_config_missing_lists_the_environment_variables(self, monkeypatch):
        monkeypatch.delenv("PRISM_MAIL_HOST")

        result = payload(mail.mail_tool("list"))

        assert result["code"] == "config_missing"
        assert "host" in result["error"]
        assert "PRISM_MAIL_HOST" in result["hint"]
        assert "PRISM_MAIL_PASSWORD" in result["hint"]
        assert not FakeIMAP.instances

    def test_password_missing_never_echoes_a_value(self, monkeypatch):
        monkeypatch.delenv("PRISM_MAIL_PASSWORD")

        result = payload(mail.mail_tool("list"))

        assert result["code"] == "config_missing"
        assert "password" in result["error"]
        assert "PRISM_MAIL_PASSWORD" in result["hint"]

    def test_config_yaml_is_used_when_environment_is_absent(self, monkeypatch):
        for name in ("PRISM_MAIL_HOST", "PRISM_MAIL_USERNAME", "PRISM_MAIL_PASSWORD"):
            monkeypatch.delenv(name)
        monkeypatch.setattr(
            mail,
            "_mail_section",
            lambda: {
                "host": "imap.config.example",
                "username": "cfg@example.com",
                "password_env": "PRISM_MAIL_PASSWORD",
            },
        )
        monkeypatch.setenv("PRISM_MAIL_PASSWORD", "from-dotenv")

        config = mail.load_mail_config()

        assert config.imap_host == "imap.config.example"
        assert config.username == "cfg@example.com"
        assert config.password == "from-dotenv"

    def test_plaintext_remote_server_is_refused_before_connecting(self, monkeypatch):
        monkeypatch.setenv("PRISM_MAIL_SECURITY", "none")

        result = payload(mail.mail_tool("list"))

        assert result["code"] == "tls_required"
        assert "localhost" in result["hint"].lower() or "ssl" in result["hint"].lower()
        assert not FakeIMAP.instances

    def test_localhost_plaintext_is_allowed(self, monkeypatch):
        monkeypatch.setenv("PRISM_MAIL_HOST", "localhost")
        monkeypatch.setenv("PRISM_MAIL_SECURITY", "none")
        monkeypatch.setattr(mail.imaplib, "IMAP4", FakeIMAP)

        result = payload(mail.mail_tool("list", limit=1))

        assert result["ok"] is True
        assert FakeIMAP.instances[0].host == "localhost"

    def test_starttls_defaults_to_standard_ports(self, monkeypatch):
        monkeypatch.setenv("PRISM_MAIL_SECURITY", "starttls")
        monkeypatch.setenv("PRISM_MAIL_SMTP_SECURITY", "starttls")
        monkeypatch.delenv("PRISM_MAIL_PORT", raising=False)
        monkeypatch.delenv("PRISM_MAIL_SMTP_PORT", raising=False)

        config = mail.load_mail_config()

        assert (config.imap_port, config.smtp_port) == (143, 587)

    def test_starttls_is_used_on_port_143(self, monkeypatch):
        monkeypatch.setenv("PRISM_MAIL_SECURITY", "starttls")
        monkeypatch.setenv("PRISM_MAIL_PORT", "143")
        monkeypatch.setattr(mail.imaplib, "IMAP4", FakeIMAP)

        result = payload(mail.mail_tool("list", limit=1))

        assert result["ok"] is True
        assert FakeIMAP.instances[0].port == 143
        assert FakeIMAP.instances[0].starttls_used is True


# ── list ────────────────────────────────────────────────────────────────────


class TestList:
    def test_newest_messages_first_with_headers_and_flags(self):
        result = payload(mail.mail_tool("list", limit=2))

        assert result["ok"] is True
        assert result["action"] == "list"
        assert result["count"] == 2
        assert result["total"] == 3
        assert [item["uid"] for item in result["messages"]] == ["3", "2"]
        assert result["messages"][0]["from"] == "Carol <carol@example.com>"
        assert result["messages"][0]["date_iso"] == "2026-11-12T18:15:00+03:00"
        assert result["messages"][0]["flags"] == ["\\Seen"]
        assert result["messages"][0]["unread"] is False

    def test_rfc2047_subject_is_decoded(self):
        result = payload(mail.mail_tool("list", limit=3))

        subjects = {item["uid"]: item["subject"] for item in result["messages"]}
        assert subjects["1"] == "Отчёт"

    def test_mailbox_is_selected_read_only(self):
        mail.mail_tool("list", limit=1)

        connection = FakeIMAP.instances[0]
        assert ("SELECT", '"INBOX"', True) in connection.calls

    def test_headers_use_body_peek_not_rfc822(self):
        mail.mail_tool("list", limit=1)

        fetch_calls = [call for call in FakeIMAP.instances[0].calls if call[0] == "FETCH"]
        assert fetch_calls
        assert "BODY.PEEK" in fetch_calls[0][2]
        assert "RFC822 " not in fetch_calls[0][2]

    def test_cyrillic_mailbox_is_encoded_as_modified_utf7(self):
        result = payload(mail.mail_tool("list", mailbox="Входящие", limit=1))

        assert result["ok"] is True
        assert ("SELECT", '"+BBIERQQ+BDQETwRJBDgENQ-"', True) in FakeIMAP.instances[0].calls

    def test_limit_is_bounded(self):
        assert payload(mail.mail_tool("list", limit=0))["code"] == "limit_invalid"
        assert payload(mail.mail_tool("list", limit=51))["code"] == "limit_invalid"

    def test_timeout_is_bounded(self):
        assert payload(mail.mail_tool("list", timeout=0))["code"] == "timeout_invalid"
        assert payload(mail.mail_tool("list", timeout=61))["code"] == "timeout_invalid"

    def test_empty_mailbox_is_not_an_error(self, monkeypatch):
        FakeIMAP.search_result = ("OK", [b""])

        result = payload(mail.mail_tool("list"))

        assert result["ok"] is True
        assert result["count"] == 0
        assert result["messages"] == []


# ── search ──────────────────────────────────────────────────────────────────


class TestSearch:
    def test_search_builds_from_and_subject_criteria(self):
        result = payload(
            mail.mail_tool("search", sender="alice", subject="Invoice", limit=5)
        )

        assert result["ok"] is True
        assert result["mode"] == "server"
        search_call = next(
            call for call in FakeIMAP.instances[0].calls if call[0] == "SEARCH"
        )
        args = search_call[1:]
        assert b"FROM" in args and b'"alice"' in args
        assert b"SUBJECT" in args and b'"Invoice"' in args

    def test_non_ascii_search_uses_utf8_charset(self):
        # The fake rejects CHARSET, which exercises the local-scan fallback too.
        FakeIMAP.full_messages = {
            "1": (
                b"From: Alice <alice@example.com>\r\nSubject: Report\r\n"
                b"Content-Type: text/plain; charset=utf-8\r\n\r\n"
                b"\xd0\x9e\xd1\x82\xd1\x87\xd1\x91\xd1\x82 \xd0\xb3\xd0\xbe\xd1\x82\xd0\xbe\xd0\xb2\r\n"
            ),
            "2": HEADER_BOB,
            "3": HEADER_CAROL,
        }

        result = payload(mail.mail_tool("search", text="Отчёт", limit=5))

        first_search = next(
            call for call in FakeIMAP.instances[0].calls if call[0] == "SEARCH"
        )
        assert b"CHARSET" in first_search[1:]
        assert b"UTF-8" in first_search[1:]
        assert result["ok"] is True
        assert result["mode"] == "local_scan"
        assert [item["uid"] for item in result["messages"]] == ["1"]

    def test_search_without_criteria_is_refused(self):
        result = payload(mail.mail_tool("search"))

        assert result["code"] == "search_empty"
        assert not FakeIMAP.instances

    def test_search_newline_is_refused(self):
        result = payload(mail.mail_tool("search", subject="a\r\nBcc: evil@example.com"))

        assert result["code"] == "invalid_argument"
        assert not FakeIMAP.instances

    def test_unread_search_adds_unseen(self):
        mail.mail_tool("search", unread=True)

        search_call = next(
            call for call in FakeIMAP.instances[0].calls if call[0] == "SEARCH"
        )
        assert b"UNSEEN" in search_call[1:]


# ── read ────────────────────────────────────────────────────────────────────


MULTIPART = (
    b"From: Alice <alice@example.com>\r\n"
    b"To: bob@example.com\r\n"
    b"Cc: carol@example.com\r\n"
    b"Subject: Report\r\n"
    b"Date: Tue, 10 Nov 2026 12:00:00 +0300\r\n"
    b"Message-ID: <read@example.com>\r\n"
    b"MIME-Version: 1.0\r\n"
    b'Content-Type: multipart/mixed; boundary="B"\r\n\r\n'
    b"--B\r\nContent-Type: text/plain; charset=utf-8\r\n\r\nHello body\r\n"
    b"--B\r\nContent-Type: application/pdf\r\n"
    b"Content-Disposition: attachment; filename=doc.pdf\r\n\r\nPDFDATA\r\n--B--\r\n"
)


class TestRead:
    def test_body_is_text_and_attachment_content_is_not_returned(self):
        FakeIMAP.full_messages = {"7": MULTIPART}

        result = payload(mail.mail_tool("read", uid="7"))

        assert result["ok"] is True
        assert result["body"] == "Hello body"
        assert result["attachments"] == [
            {"filename": "doc.pdf", "content_type": "application/pdf", "size": 7}
        ]
        assert "PDFDATA" not in json.dumps(result)
        assert result["message_id"] == "<read@example.com>"

    def test_html_only_body_is_stripped(self):
        FakeIMAP.full_messages = {
            "8": (
                b"From: Alice <alice@example.com>\r\nSubject: HTML\r\n"
                b"Content-Type: text/html; charset=utf-8\r\n\r\n"
                b"<html><body><h1>Title</h1><p>Hello <b>world</b></p></body></html>"
            )
        }

        result = payload(mail.mail_tool("read", uid="8"))

        assert result["body"] == "Title\nHello world"

    def test_unknown_uid_is_message_not_found(self):
        result = payload(mail.mail_tool("read", uid="99"))

        assert result["code"] == "message_not_found"
        assert result["uid"] == "99"

    def test_uid_is_validated(self):
        assert payload(mail.mail_tool("read", uid="abc"))["code"] == "uid_invalid"
        assert payload(mail.mail_tool("read"))["code"] == "uid_required"

    def test_body_is_truncated_at_the_limit(self, monkeypatch):
        monkeypatch.setattr(mail, "MAX_BODY_CHARS", 5)
        FakeIMAP.full_messages = {
            "9": (
                b"From: Alice <alice@example.com>\r\nSubject: Long\r\n"
                b"Content-Type: text/plain; charset=utf-8\r\n\r\n0123456789"
            )
        }

        result = payload(mail.mail_tool("read", uid="9"))

        assert result["body"] == "01234"
        assert result["body_truncated"] is True


# ── transport errors ────────────────────────────────────────────────────────


class TestTransportErrors:
    def test_authentication_failure_is_coded_and_password_is_scrubbed(self):
        FakeIMAP.login_error = imaplib.IMAP4.error(
            "AUTHENTICATIONFAILED invalid password s3cret-pass"
        )

        result = payload(mail.mail_tool("list"))

        assert result["code"] == "auth_failed"
        assert "s3cret-pass" not in json.dumps(result)
        assert "пароль приложения" in result["hint"].lower()

    def test_connection_refused_is_connection_failed(self):
        FakeIMAP.connect_error = ConnectionRefusedError(61, "Connection refused")

        result = payload(mail.mail_tool("list"))

        assert result["code"] == "connection_failed"
        assert result["server"] == "imap.example.com"
        assert result["port"] == 993
        assert "отклонил" in result["error"]

    def test_ssl_error_is_tls_required(self):
        FakeIMAP.connect_error = ssl.SSLError("wrong version number")

        result = payload(mail.mail_tool("list"))

        assert result["code"] == "tls_required"
        assert "ssl" in result["hint"].lower()

    def test_password_never_appears_in_a_successful_result(self):
        result = mail.mail_tool("list", limit=1)

        assert "s3cret-pass" not in result

    def test_config_repr_hides_the_password(self):
        config = mail.load_mail_config()

        assert config.password == "s3cret-pass"
        assert "s3cret-pass" not in repr(config)


# ── send ────────────────────────────────────────────────────────────────────


class FakeSMTP:
    instances: list["FakeSMTP"] = []
    connect_error: BaseException | None = None
    login_error: BaseException | None = None
    send_error: BaseException | None = None
    refused: dict[str, tuple[int, bytes]] = {}

    def __init__(self, host: str, port: int, timeout: float | None = None, **kwargs):
        if type(self).connect_error:
            raise type(self).connect_error
        self.host = host
        self.port = port
        self.timeout = timeout
        self.kwargs = kwargs
        self.login_args = None
        self.message = None
        self.recipients = None
        self.starttls_used = False
        type(self).instances.append(self)

    def ehlo(self):
        return (250, b"ok")

    def starttls(self, context=None):
        self.starttls_used = True
        return (220, b"ready")

    def login(self, username: str, password: str):
        if type(self).login_error:
            raise type(self).login_error
        self.login_args = (username, password)
        return (235, b"accepted")

    def send_message(self, message, to_addrs=None):
        if type(self).send_error:
            raise type(self).send_error
        self.message = message
        self.recipients = list(to_addrs or [])
        return dict(type(self).refused)

    def quit(self):
        return (221, b"bye")

    def close(self):
        return None


@pytest.fixture
def smtp(monkeypatch):
    FakeSMTP.instances = []
    FakeSMTP.connect_error = None
    FakeSMTP.login_error = None
    FakeSMTP.send_error = None
    FakeSMTP.refused = {}
    monkeypatch.setattr(mail.smtplib, "SMTP_SSL", FakeSMTP)
    monkeypatch.setattr(mail.smtplib, "SMTP", FakeSMTP)
    monkeypatch.setattr(mail, "_approval", lambda arguments, description: None)
    return FakeSMTP


class TestSend:
    def test_without_confirm_no_connection_is_opened(self, smtp):
        result = payload(
            mail.mail_tool("send", to="bob@example.com", subject="Hi", body="Hello")
        )

        assert result["code"] == "confirmation_required"
        assert not smtp.instances

    def test_approval_refusal_stops_the_send(self, smtp, monkeypatch):
        monkeypatch.setattr(
            mail,
            "_approval",
            lambda arguments, description: json.dumps(
                {"error": "Пользователь запретил действие", "code": "approval_denied"}
            ),
        )

        result = payload(
            mail.mail_tool(
                "send", to="bob@example.com", subject="Hi", body="Hello", confirm=True
            )
        )

        assert result["code"] == "approval_denied"
        assert not smtp.instances

    def test_send_builds_and_delivers_the_message(self, smtp):
        result = payload(
            mail.mail_tool(
                "send",
                to=["Bob <bob@example.com>", "carol@example.com"],
                cc="dave@example.com",
                bcc="secret@example.com",
                subject="Привет",
                body="Текст письма",
                confirm=True,
            )
        )

        assert result["ok"] is True
        connection = smtp.instances[0]
        assert connection.host == "smtp.example.com"
        assert connection.port == 465
        assert connection.login_args == ("user@example.com", "s3cret-pass")
        message = connection.message
        assert message["To"] == "Bob <bob@example.com>, carol@example.com"
        assert message["Cc"] == "dave@example.com"
        assert message["Subject"] == "Привет"
        assert message["Bcc"] is None
        assert "Текст письма" in message.get_content()
        assert set(connection.recipients) == {
            "bob@example.com", "carol@example.com", "dave@example.com",
            "secret@example.com",
        }
        assert message["Message-ID"]
        assert result["accepted"] == [
            "Bob <bob@example.com>", "carol@example.com", "dave@example.com",
            "secret@example.com",
        ]
        assert result["bcc_count"] == 1

    def test_smtp_connect_failure_is_connection_failed(self, smtp):
        smtp.connect_error = ConnectionRefusedError(61, "Connection refused")

        result = payload(
            mail.mail_tool(
                "send", to="bob@example.com", subject="Hi", body="Hello", confirm=True
            )
        )

        assert result["code"] == "connection_failed"
        assert result["server"] == "smtp.example.com"

    def test_smtp_auth_failure_is_coded_and_scrubbed(self, smtp):
        smtp.login_error = mail.smtplib.SMTPAuthenticationError(
            535, b"bad credentials s3cret-pass"
        )

        result = payload(
            mail.mail_tool(
                "send", to="bob@example.com", subject="Hi", body="Hello", confirm=True
            )
        )

        assert result["code"] == "auth_failed"
        assert "s3cret-pass" not in json.dumps(result)

    def test_subject_header_injection_is_refused(self, smtp):
        result = payload(
            mail.mail_tool(
                "send",
                to="bob@example.com",
                subject="Hi\r\nBcc: evil@example.com",
                body="Hello",
                confirm=True,
            )
        )

        assert result["code"] == "header_invalid"
        assert not smtp.instances

    def test_recipient_is_validated(self, smtp):
        result = payload(
            mail.mail_tool(
                "send", to="not-an-address", subject="Hi", body="Hello", confirm=True
            )
        )

        assert result["code"] == "send_recipient_invalid"
        assert not smtp.instances

    def test_empty_body_is_refused(self, smtp):
        result = payload(
            mail.mail_tool(
                "send", to="bob@example.com", subject="Hi", body="  ", confirm=True
            )
        )

        assert result["code"] == "send_body_required"
        assert not smtp.instances

    def test_starttls_send_uses_starttls(self, smtp, monkeypatch):
        monkeypatch.setenv("PRISM_MAIL_SMTP_SECURITY", "starttls")
        monkeypatch.setenv("PRISM_MAIL_SMTP_PORT", "587")

        result = payload(
            mail.mail_tool(
                "send", to="bob@example.com", subject="Hi", body="Hello", confirm=True
            )
        )

        assert result["ok"] is True
        assert smtp.instances[0].port == 587
        assert smtp.instances[0].starttls_used is True
