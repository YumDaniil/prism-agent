"""0.1.7.2 Mail settings: validation, Keychain storage and the IMAP probe."""

from __future__ import annotations

import imaplib
import json
import subprocess
from typing import Any

import pytest

from tools import prism_mail_settings as settings
from tools import prism_mail_tool as mail


def payload(result: str) -> dict[str, Any]:
    value = json.loads(result)
    assert isinstance(value, dict)
    return value


class FakeIMAP:
    instances: list["FakeIMAP"] = []
    login_error: BaseException | None = None
    list_error: BaseException | None = None
    list_result: tuple[str, list[bytes]] = (
        "OK",
        [
            b'(\\HasNoChildren) "/" "INBOX"',
            b'(\\HasNoChildren) "/" "&BB4EQgQ,BEAEMAQyBDsENQQ9BD0ESwQ1-"',
        ],
    )

    def __init__(self, host: str, port: int, timeout: float | None = None, **kwargs):
        self.host = host
        self.port = port
        self.timeout = timeout
        self.login_args: tuple[str, str] | None = None
        type(self).instances.append(self)

    def login(self, username: str, password: str):
        if type(self).login_error:
            raise type(self).login_error
        self.login_args = (username, password)
        return ("OK", [b"logged in"])

    def list(self):
        if type(self).list_error:
            raise type(self).list_error
        return type(self).list_result

    def logout(self):
        return ("BYE", [b"bye"])


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    for name in (
        "PRISM_MAIL_HOST",
        "PRISM_MAIL_PORT",
        "PRISM_MAIL_SECURITY",
        "PRISM_MAIL_USERNAME",
        "PRISM_MAIL_USER",
        "PRISM_MAIL_PASSWORD",
        "PRISM_MAIL_PASSWORD_ENV",
        "PRISM_MAIL_PASSWORD_SOURCE",
        "PRISM_MAIL_SMTP_HOST",
        "PRISM_MAIL_SMTP_PORT",
        "PRISM_MAIL_SMTP_SECURITY",
        "PRISM_MAIL_FROM",
        "PRISM_MAIL_MAILBOX",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(mail, "_mail_section", lambda: {})
    monkeypatch.setattr(settings, "_login_keychain", lambda: None)
    FakeIMAP.instances = []
    FakeIMAP.login_error = None
    FakeIMAP.list_error = None
    monkeypatch.setattr(mail.imaplib, "IMAP4_SSL", FakeIMAP)
    return monkeypatch


# ── validation and payload ──────────────────────────────────────────────────


class TestNormalizeSettings:
    def test_defaults_fill_smtp_from_and_mailbox(self):
        normalized = settings.normalize_settings({
            "host": "imap.example.com",
            "username": "user@example.com",
        })

        assert normalized == {
            "host": "imap.example.com",
            "port": 993,
            "username": "user@example.com",
            "smtp_host": "imap.example.com",
            "smtp_port": 465,
            "from": "user@example.com",
            "mailbox": "INBOX",
        }

    def test_explicit_values_are_preserved(self):
        normalized = settings.normalize_settings({
            "host": "imap.example.com",
            "port": "143",
            "username": "user@example.com",
            "smtp_host": "smtp.example.com",
            "smtp_port": "587",
            "from": "Prism <prism@example.com>",
            "mailbox": "Archive",
        })

        assert normalized["port"] == 143
        assert normalized["smtp_port"] == 587
        assert normalized["from"] == "Prism <prism@example.com>"
        assert normalized["mailbox"] == "Archive"

    def test_scheme_in_host_is_rejected(self):
        with pytest.raises(settings.MailSettingsError) as error:
            settings.normalize_settings({
                "host": "https://imap.example.com",
                "username": "u",
            })

        assert error.value.code == "config_invalid"
        assert "host" in str(error.value)

    def test_header_injection_is_rejected(self):
        with pytest.raises(settings.MailSettingsError) as error:
            settings.normalize_settings({
                "host": "imap.example.com",
                "username": "u\r\nBcc: evil@example.com",
            })

        assert error.value.code == "config_invalid"
        assert "\r" not in str(error.value)

    @pytest.mark.parametrize("port", [0, 65536, "abc", True])
    def test_invalid_port_is_rejected(self, port):
        with pytest.raises(settings.MailSettingsError) as error:
            settings.normalize_settings({
                "host": "imap.example.com",
                "username": "u",
                "port": port,
            })

        assert error.value.code == "config_invalid"

    def test_config_payload_never_contains_a_password(self):
        result = settings.config_payload(
            {
                "host": "imap.example.com",
                "username": "user@example.com",
                "password": "super-secret",
                "password_source": "keychain",
            },
            password_saved=True,
        )

        assert result["password_saved"] is True
        assert result["configured"] is True
        assert "super-secret" not in json.dumps(result)
        assert "password" not in {
            key
            for key in result
            if key != "password_saved" and key != "password_source"
        }


# ── Keychain ────────────────────────────────────────────────────────────────


def completed(returncode=0, stdout=b"", stderr=b"") -> subprocess.CompletedProcess:
    return subprocess.CompletedProcess(["security"], returncode, stdout, stderr)


class TestKeychain:
    def test_save_uses_the_mail_service_and_account(self, monkeypatch):
        calls: list[tuple[list[str], float]] = []

        def fake_run(args, *, timeout):
            calls.append((args, timeout))
            return completed()

        monkeypatch.setattr(settings, "_run_security", fake_run)

        settings.save_password("app-pass")

        args, _timeout = calls[0]
        assert args[:3] == ["add-generic-password", "-U", "-s"]
        assert settings.KEYCHAIN_SERVICE in args
        assert settings.KEYCHAIN_ACCOUNT in args
        assert "-w" in args and "app-pass" in args

    def test_load_returns_the_value_without_the_trailing_newline(self, monkeypatch):
        monkeypatch.setattr(
            settings,
            "_run_security",
            lambda args, *, timeout: completed(stdout=b"app-pass\n"),
        )

        assert settings.load_password() == "app-pass"

    def test_missing_item_is_none_not_an_error(self, monkeypatch):
        monkeypatch.setattr(
            settings,
            "_run_security",
            lambda args, *, timeout: completed(
                returncode=44,
                stderr=b"The specified item could not be found in the keychain.",
            ),
        )

        assert settings.load_password() is None

    def test_cancelled_dialog_is_keychain_denied(self, monkeypatch):
        monkeypatch.setattr(
            settings,
            "_run_security",
            lambda args, *, timeout: completed(
                returncode=1, stderr=b"User canceled the operation."
            ),
        )

        with pytest.raises(settings.MailKeychainError) as error:
            settings.load_password()

        assert error.value.code == "keychain_denied"

    def test_empty_password_is_refused_before_security(self, monkeypatch):
        called = False

        def fake_run(args, *, timeout):
            nonlocal called
            called = True
            return completed()

        monkeypatch.setattr(settings, "_run_security", fake_run)

        with pytest.raises(settings.MailSettingsError):
            settings.save_password("")

        assert called is False

    def test_save_failure_scrubs_the_password_from_stderr(self, monkeypatch):
        monkeypatch.setattr(
            settings,
            "_run_security",
            lambda args, *, timeout: completed(
                returncode=1, stderr=b"failed to store app-pass"
            ),
        )

        with pytest.raises(settings.MailKeychainError) as error:
            settings.save_password("app-pass")

        assert "app-pass" not in str(error.value)

    def test_has_password_reads_attributes_only(self, monkeypatch):
        calls: list[list[str]] = []

        def fake_run(args, *, timeout):
            calls.append(args)
            return completed()

        monkeypatch.setattr(settings, "_run_security", fake_run)

        assert settings.has_password() is True
        assert "-w" not in calls[0]


# ── mail tool password source ───────────────────────────────────────────────


class TestKeychainPasswordSource:
    def test_keychain_source_is_used_when_env_is_absent(self, monkeypatch):
        monkeypatch.setattr(
            mail,
            "_mail_section",
            lambda: {
                "host": "imap.example.com",
                "username": "user@example.com",
                "password_source": "keychain",
            },
        )
        monkeypatch.setattr(settings, "load_password", lambda: "keychain-pass")

        config = mail.load_mail_config()

        assert config.password == "keychain-pass"

    def test_missing_keychain_item_is_config_missing(self, monkeypatch):
        monkeypatch.setattr(
            mail,
            "_mail_section",
            lambda: {
                "host": "imap.example.com",
                "username": "user@example.com",
                "password_source": "keychain",
            },
        )
        monkeypatch.setattr(settings, "load_password", lambda: None)

        result = payload(mail.mail_tool("list"))

        assert result["code"] == "config_missing"
        assert "Связка ключей" in result["error"]
        assert not FakeIMAP.instances

    def test_keychain_denied_is_reported_without_connecting(self, monkeypatch):
        monkeypatch.setattr(
            mail,
            "_mail_section",
            lambda: {
                "host": "imap.example.com",
                "username": "user@example.com",
                "password_source": "keychain",
            },
        )

        def deny():
            raise settings.MailKeychainError("keychain_denied")

        monkeypatch.setattr(settings, "load_password", deny)

        result = payload(mail.mail_tool("list"))

        assert result["code"] == "keychain_denied"
        assert result["hint"]
        assert not FakeIMAP.instances

    def test_config_repr_still_hides_the_keychain_password(self, monkeypatch):
        monkeypatch.setattr(
            mail,
            "_mail_section",
            lambda: {
                "host": "imap.example.com",
                "username": "user@example.com",
                "password_source": "keychain",
            },
        )
        monkeypatch.setattr(settings, "load_password", lambda: "keychain-pass")

        assert "keychain-pass" not in repr(mail.load_mail_config())


# ── IMAP probe ──────────────────────────────────────────────────────────────


class TestMailConnectionProbe:
    def test_login_and_list_return_decoded_folders(self, monkeypatch):
        result = mail.test_mail_connection({
            "host": "imap.example.com",
            "port": 993,
            "username": "user@example.com",
            "smtp_host": "smtp.example.com",
            "smtp_port": 465,
            "from": "user@example.com",
            "password": "draft-secret",
        })

        assert result["ok"] is True
        assert result["folder_count"] == 2
        assert result["folders"][0] == "INBOX"
        assert "Отправленные" in result["folders"][1]
        assert FakeIMAP.instances[0].login_args == ("user@example.com", "draft-secret")
        assert "draft-secret" not in json.dumps(result, ensure_ascii=False)

    def test_auth_failure_is_coded_and_scrubbed(self, monkeypatch):
        FakeIMAP.login_error = imaplib.IMAP4.error(
            "AUTHENTICATIONFAILED wrong password draft-secret"
        )

        result = mail.test_mail_connection({
            "host": "imap.example.com",
            "port": 993,
            "username": "user@example.com",
            "password": "draft-secret",
        })

        assert result["ok"] is False
        assert result["code"] == "auth_failed"
        assert "draft-secret" not in json.dumps(result, ensure_ascii=False)
        assert result["folders"] == []

    def test_missing_password_is_reported_without_connecting(self):
        result = mail.test_mail_connection({
            "host": "imap.example.com",
            "username": "user@example.com",
        })

        assert result["ok"] is False
        assert result["code"] == "config_missing"
        assert not FakeIMAP.instances

    def test_empty_list_is_a_success_not_an_error(self, monkeypatch):
        FakeIMAP.list_result = ("OK", [])

        result = mail.test_mail_connection({
            "host": "imap.example.com",
            "username": "user@example.com",
            "password": "secret",
        })

        assert result["ok"] is True
        assert result["folder_count"] == 0
        assert result["folders"] == []

    def test_keychain_password_is_used_when_the_draft_is_empty(self, monkeypatch):
        monkeypatch.setattr(
            mail,
            "_mail_section",
            lambda: {
                "host": "imap.example.com",
                "username": "user@example.com",
                "password_source": "keychain",
            },
        )
        monkeypatch.setattr(settings, "load_password", lambda: "stored-pass")

        result = mail.test_mail_connection({
            "host": "imap.example.com",
            "username": "user@example.com",
        })

        assert result["ok"] is True
        assert FakeIMAP.instances[0].login_args == ("user@example.com", "stored-pass")

    def test_list_failure_is_a_coded_connection_error(self):
        FakeIMAP.list_error = imaplib.IMAP4.error("LIST rejected for draft-secret")

        result = mail.test_mail_connection({
            "host": "imap.example.com",
            "username": "user@example.com",
            "password": "draft-secret",
        })

        assert result["ok"] is False
        assert result["code"] == "connection_failed"
        assert "draft-secret" not in json.dumps(result, ensure_ascii=False)

    def test_plaintext_remote_probe_is_refused_before_connecting(self, monkeypatch):
        monkeypatch.setattr(
            mail,
            "_mail_section",
            lambda: {
                "host": "imap.example.com",
                "username": "user@example.com",
                "security": "none",
            },
        )

        result = mail.test_mail_connection({
            "host": "imap.example.com",
            "username": "user@example.com",
            "password": "secret",
        })

        assert result["ok"] is False
        assert result["code"] == "tls_required"
        assert not FakeIMAP.instances


# ── decoding helpers ────────────────────────────────────────────────────────


def test_modified_utf7_round_trip_for_a_cyrillic_folder():
    # RFC 3501 modified UTF-7 uses '&'…'-'; this is the exact wire form a
    # server returns in a LIST response for «Входящие».
    encoded = "&BBIERQQ+BDQETwRJBDgENQ-"

    assert mail.decode_imap_mailbox(encoded) == "Входящие"
    assert (
        mail.decode_imap_mailbox("&BB4EQgQ,BEAEMAQyBDsENQQ9BD0ESwQ1-") == "Отправленные"
    )


def test_decode_keeps_ascii_and_ampersand():
    assert mail.decode_imap_mailbox("INBOX") == "INBOX"
    assert mail.decode_imap_mailbox("A&-B") == "A&B"
