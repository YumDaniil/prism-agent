"""``prism.mail.*`` RPCs: config round-trip, Keychain write and the IMAP probe."""

from __future__ import annotations

import copy

import pytest

from prism_cli.main import register_prism_gateway_handlers
from tools import prism_mail_settings, prism_mail_tool
from tui_gateway import server

register_prism_gateway_handlers(server)

_REAL_LOAD_CFG = server._load_cfg_raw
_REAL_SAVE_CFG = server._save_cfg


@pytest.fixture(autouse=True)
def config_store(monkeypatch):
    state = {
        "mail": {
            "host": "imap.example.com",
            "port": 993,
            "username": "user@example.com",
            "smtp_host": "smtp.example.com",
            "smtp_port": 465,
            "from": "user@example.com",
            "mailbox": "INBOX",
            "password_source": "keychain",
        }
    }

    monkeypatch.setattr(server, "_load_cfg_raw", lambda: copy.deepcopy(state))
    monkeypatch.setattr(
        server,
        "_save_cfg",
        lambda cfg: (state.clear(), state.update(copy.deepcopy(cfg))),
    )
    monkeypatch.setattr(prism_mail_settings, "has_password", lambda: True)
    monkeypatch.setattr(prism_mail_settings, "save_password", lambda password: None)
    monkeypatch.setattr(prism_mail_settings, "delete_password", lambda: None)
    return state


def handler(name: str):
    return server._methods[name]


class TestGetConfig:
    def test_returns_fields_without_any_password(self, config_store):
        config_store["mail"]["password"] = "plaintext-legacy"

        response = handler("prism.mail.get_config")(1, {})

        result = response["result"]
        assert result["host"] == "imap.example.com"
        assert result["smtp_host"] == "smtp.example.com"
        assert result["password_saved"] is True
        assert "plaintext-legacy" not in str(result)
        assert "password" not in result

    def test_empty_config_is_a_valid_empty_payload(self, monkeypatch):
        monkeypatch.setattr(server, "_load_cfg_raw", lambda: {})
        monkeypatch.setattr(prism_mail_settings, "has_password", lambda: False)

        result = handler("prism.mail.get_config")(1, {})["result"]

        assert result["host"] == ""
        assert result["port"] == 993
        assert result["smtp_port"] == 465
        assert result["password_saved"] is False
        assert result["configured"] is False


class TestSetConfig:
    def test_saves_the_account_and_writes_the_password_only_to_keychain(
        self, config_store, monkeypatch
    ):
        saved_passwords: list[str] = []
        monkeypatch.setattr(
            prism_mail_settings, "save_password", saved_passwords.append
        )

        response = handler("prism.mail.set_config")(
            1,
            {
                "host": "imap.new.example",
                "port": 143,
                "username": "new@example.com",
                "smtp_host": "smtp.new.example",
                "smtp_port": 587,
                "from": "Prism <new@example.com>",
                "mailbox": "Archive",
                "password": "app-specific-secret",
            },
        )

        assert response["result"]["host"] == "imap.new.example"
        assert response["result"]["port"] == 143
        assert response["result"]["smtp_port"] == 587
        assert response["result"]["password_saved"] is True
        assert saved_passwords == ["app-specific-secret"]
        assert config_store["mail"]["password_source"] == "keychain"
        assert "password" not in config_store["mail"]
        assert "app-specific-secret" not in str(config_store)

    def test_empty_password_preserves_the_stored_password(
        self, config_store, monkeypatch
    ):
        saved: list[str] = []
        monkeypatch.setattr(prism_mail_settings, "save_password", saved.append)

        handler("prism.mail.set_config")(
            1,
            {
                "host": "imap.example.com",
                "username": "user@example.com",
                "password": "",
            },
        )

        assert saved == []
        assert config_store["mail"]["password_source"] == "keychain"

    def test_clear_password_removes_the_keychain_item(self, config_store, monkeypatch):
        deleted: list[bool] = []
        monkeypatch.setattr(
            prism_mail_settings, "delete_password", lambda: deleted.append(True)
        )
        monkeypatch.setattr(prism_mail_settings, "has_password", lambda: False)

        response = handler("prism.mail.set_config")(
            1,
            {
                "host": "imap.example.com",
                "username": "user@example.com",
                "clear_password": True,
            },
        )

        assert deleted == [True]
        assert response["result"]["password_saved"] is False
        assert config_store["mail"]["password_source"] == "env"

    def test_invalid_settings_are_rejected_before_keychain_or_config(
        self, config_store, monkeypatch
    ):
        saved: list[str] = []
        monkeypatch.setattr(prism_mail_settings, "save_password", saved.append)
        before = copy.deepcopy(config_store)

        response = handler("prism.mail.set_config")(
            1,
            {"host": "https://imap.example.com", "username": "user@example.com"},
        )

        assert response["error"]["code"] == 4002
        assert "host" in response["error"]["message"]
        assert saved == []
        assert config_store == before

    def test_keychain_failure_leaves_the_config_untouched(
        self, config_store, monkeypatch
    ):
        def deny(password):
            raise prism_mail_settings.MailKeychainError("keychain_denied")

        monkeypatch.setattr(prism_mail_settings, "save_password", deny)
        before = copy.deepcopy(config_store)

        response = handler("prism.mail.set_config")(
            1,
            {
                "host": "imap.example.com",
                "username": "user@example.com",
                "password": "secret",
            },
        )

        assert response["error"]["code"] == 5021
        assert (
            "Связк" in response["error"]["message"]
            or "keychain" in response["error"]["message"].lower()
        )
        assert config_store == before

    def test_non_string_password_is_rejected(self):
        response = handler("prism.mail.set_config")(
            1,
            {"host": "imap.example.com", "username": "u", "password": 123},
        )

        assert response["error"]["code"] == 4002
        assert "password" in response["error"]["message"]

    def test_real_save_writes_the_section_to_config_yaml_without_a_password(
        self, tmp_path, monkeypatch
    ):
        from hermes_cli.config import read_user_config_raw

        monkeypatch.setattr(server, "_hermes_home", tmp_path)
        monkeypatch.setattr(server, "_cfg_cache", None)
        monkeypatch.setattr(server, "_cfg_path", None)
        monkeypatch.setattr(server, "_cfg_sig", None)
        monkeypatch.setattr(server, "_load_cfg_raw", _REAL_LOAD_CFG)
        monkeypatch.setattr(server, "_save_cfg", _REAL_SAVE_CFG)
        monkeypatch.setattr(prism_mail_settings, "save_password", lambda password: None)
        monkeypatch.setattr(prism_mail_settings, "has_password", lambda: True)
        (tmp_path / "config.yaml").write_text(
            "# keep this comment\nmodel:\n  provider: commandcode\n", encoding="utf-8"
        )

        response = handler("prism.mail.set_config")(
            1,
            {
                "host": "imap.persisted.example",
                "port": 143,
                "username": "saved@example.com",
                "smtp_host": "smtp.persisted.example",
                "smtp_port": 587,
                "from": "saved@example.com",
                "mailbox": "Archive",
                "password": "persisted-secret",
            },
        )

        assert "error" not in response, response
        raw = read_user_config_raw(tmp_path / "config.yaml")
        assert raw["mail"]["host"] == "imap.persisted.example"
        assert raw["mail"]["port"] == 143
        assert raw["mail"]["smtp_port"] == 587
        assert raw["mail"]["password_source"] == "keychain"
        assert "password" not in raw["mail"]
        assert raw["model"]["provider"] == "commandcode"
        saved_text = (tmp_path / "config.yaml").read_text()
        assert "# keep this comment" in saved_text
        assert "persisted-secret" not in saved_text


class TestDispatchContract:
    def test_get_config_dispatches_through_the_wire_contract(self, config_store):
        response = server.handle_request(
            {"jsonrpc": "2.0", "id": 1, "method": "prism.mail.get_config", "params": {}}
        )

        assert response["result"]["host"] == "imap.example.com"
        assert "password" not in response["result"]

    def test_set_config_dispatches_through_the_wire_contract(self, config_store, monkeypatch):
        monkeypatch.setattr(prism_mail_settings, "save_password", lambda password: None)

        response = server.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "prism.mail.set_config",
                "params": {
                    "host": "imap.example.com",
                    "port": 993,
                    "username": "user@example.com",
                    "smtp_host": "smtp.example.com",
                    "smtp_port": 465,
                    "from": "user@example.com",
                    "mailbox": "INBOX",
                    "password": "dispatch-secret",
                },
            }
        )

        assert "error" not in response, response
        assert response["result"]["host"] == "imap.example.com"
        assert "dispatch-secret" not in str(response)

    def test_test_connection_dispatches_through_the_wire_contract(self, monkeypatch):
        monkeypatch.setattr(
            prism_mail_tool,
            "test_mail_connection",
            lambda params: {
                "ok": True,
                "message": "ok",
                "folder_count": 1,
                "folders": ["INBOX"],
                "elapsed_ms": 5,
            },
        )

        response = server.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "prism.mail.test",
                "params": {
                    "host": "imap.example.com",
                    "port": 993,
                    "username": "user@example.com",
                    "smtp_host": "smtp.example.com",
                    "smtp_port": 465,
                    "from": "user@example.com",
                    "mailbox": "INBOX",
                    "timeout": 15,
                },
            }
        )

        assert "error" not in response, response
        assert response["result"]["folder_count"] == 1


    def test_failed_probe_result_still_matches_the_wire_contract(self, monkeypatch):
        monkeypatch.setattr(
            prism_mail_tool,
            "test_mail_connection",
            lambda params: {
                "ok": False,
                "error": "Сервер отклонил вход",
                "message": "Сервер отклонил вход",
                "code": "auth_failed",
                "hint": "Проверьте пароль",
                "folder_count": 0,
                "folders": [],
                "elapsed_ms": 12,
                "server": "imap.example.com",
                "port": 993,
            },
        )

        response = server.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "prism.mail.test",
                "params": {"host": "imap.example.com", "username": "user@example.com"},
            }
        )

        assert "error" not in response, response
        assert response["result"]["ok"] is False
        assert response["result"]["code"] == "auth_failed"


class TestTestConnection:
    def test_delegates_to_the_probe_and_returns_its_payload(self, monkeypatch):
        observed: list[dict] = []

        def fake_probe(params):
            observed.append(params)
            return {
                "ok": True,
                "folder_count": 2,
                "folders": ["INBOX", "Sent"],
                "message": "Подключение установлено: доступно папок 2.",
            }

        monkeypatch.setattr(prism_mail_tool, "test_mail_connection", fake_probe)

        response = handler("prism.mail.test")(
            1,
            {
                "host": "imap.example.com",
                "username": "user@example.com",
                "password": "draft-secret",
            },
        )

        assert response["result"]["ok"] is True
        assert response["result"]["folder_count"] == 2
        assert observed[0]["password"] == "draft-secret"
        assert "draft-secret" not in str(response["result"])

    def test_probe_failure_is_a_normal_result_not_an_rpc_error(self, monkeypatch):
        monkeypatch.setattr(
            prism_mail_tool,
            "test_mail_connection",
            lambda params: {
                "ok": False,
                "code": "auth_failed",
                "message": "Сервер отклонил вход",
                "folder_count": 0,
                "folders": [],
            },
        )

        response = handler("prism.mail.test")(1, {})

        assert "error" not in response
        assert response["result"]["ok"] is False
        assert response["result"]["code"] == "auth_failed"
