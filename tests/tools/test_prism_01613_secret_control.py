"""secret_control: Keychain round-trips, consent, scrubbing and discovery (0.1.6.13).

A real fake ``security`` executable is placed on PATH, so the tool's
``shutil.which`` lookup, argv construction, value pipe and subprocess calls are
all exercised; only the approval gateway is stubbed.  The fake stores values in
a state directory the way the Keychain would and never in the tool's index.
"""

from __future__ import annotations

import json
import os
import shlex
from pathlib import Path

import pytest

from tools import prism_ops_secrets as secrets
from tools.registry import registry
from tools.tool_search_catalog import build_catalog, search_catalog
from toolsets import resolve_toolset


def payload(result: str) -> dict:
    value = json.loads(result)
    assert isinstance(value, dict)
    return value


@pytest.fixture(autouse=True)
def approve(monkeypatch):
    from tools import prism_ops_common as ops

    monkeypatch.setattr(ops, "request_ops_approval", lambda *a, **k: None)
    # These contract tests are about argv/probe behaviour, not the desktop:
    # never let a real SecurityAgent dialog on the developer's Mac turn them red.
    monkeypatch.setattr(secrets, "_security_agent_processes", lambda: [])
    monkeypatch.setattr(secrets, "_security_agent_dialogs", lambda: [])


@pytest.fixture
def fake_bin(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    monkeypatch.setenv("PATH", os.pathsep.join([str(bin_dir), "/bin", "/usr/bin"]))
    monkeypatch.setenv("PRISM_SECRETS_INDEX", str(tmp_path / "secrets-index.json"))
    return bin_dir


def write_binary(bin_dir, name: str, body: str):
    path = bin_dir / name
    path.write_text("#!/bin/sh\n" + body, encoding="utf-8")
    path.chmod(0o755)
    return path


def security_script(log, state) -> str:
    return f"""
LOG={shlex.quote(str(log))}
STATE={shlex.quote(str(state))}
cmd="$1"
shift
svc=""
acct=""
value=""
has_value=0
wants_value=0
while [ $# -gt 0 ]; do
  case "$1" in
    -s) svc="$2"; shift 2 ;;
    -a) acct="$2"; shift 2 ;;
    -w)
      if [ "$cmd" = "find-generic-password" ]; then wants_value=1; shift
      elif [ $# -ge 2 ]; then value="$2"; has_value=1; shift 2
      else wants_value=1; shift; fi
      ;;
    -U) shift ;;
    *) shift ;;
  esac
done
printf '%s %s\\n' "$cmd" "$svc" >> "$LOG"
if [ -f "$STATE/deny" ] && [ "$cmd" != "add-generic-password" ]; then
  printf '%s\\n' "security: SecKeychainSearchCopyNext: User interaction is not allowed." >&2
  exit 51
fi
case "$cmd" in
  list-keychains)
    printf '    "/Users/test/Library/Keychains/login.keychain-db"\\n'
    printf '    "/Library/Keychains/System.keychain"\\n'
    ;;
  show-keychain-info)
    printf 'Keychain "/Users/test/Library/Keychains/login.keychain-db" no-timeout\\n'
    ;;
  add-generic-password)
    if [ -f "$STATE/deny" ]; then
      printf '%s\\n' "security: SecKeychainItemCreateFromContent (<default>): User canceled the operation." >&2
      exit 128
    fi
    if [ "$has_value" != "1" ]; then
      printf '%s\\n' "security: SecKeychainItemCreateFromContent (<default>): User canceled the operation." >&2
      exit 128
    fi
    if [ -f "$STATE/echo-error" ]; then
      printf 'security: bad item %s\\n' "$value" >&2
      exit 1
    fi
    printf '%s' "$value" > "$STATE/item-$svc"
    printf '%s\\n' "password has been added to keychain."
    ;;
  find-generic-password)
    if [ ! -f "$STATE/item-$svc" ]; then
      printf '%s\\n' "security: SecKeychainSearchCopyNext: The specified item could not be found in the keychain." >&2
      exit 44
    fi
    if [ "$wants_value" = "1" ]; then
      cat "$STATE/item-$svc"
      printf '\\n'
    else
      printf 'keychain: "test"\\nclass: "genp"\\n    "acct"<blob>="%s"\\n    "svce"<blob>="%s"\\n' "$acct" "$svc"
    fi
    ;;
  delete-generic-password)
    if [ ! -f "$STATE/item-$svc" ]; then
      printf '%s\\n' "security: SecKeychainSearchCopyNext: The specified item could not be found in the keychain." >&2
      exit 44
    fi
    rm -f "$STATE/item-$svc"
    printf '%s\\n' "password has been deleted."
    ;;
  *)
    printf 'fake security: unsupported %s\\n' "$cmd" >&2
    exit 2
    ;;
esac
"""


@pytest.fixture
def keychain(fake_bin, tmp_path):
    state = tmp_path / "keychain-state"
    state.mkdir()
    log = tmp_path / "security.log"
    write_binary(fake_bin, "security", security_script(log, state))
    return {"state": state, "log": log, "dir": fake_bin}


def stored(keychain, name: str) -> str:
    return str(keychain["state"] / f"item-{secrets._service_for(name)}")


# ── set / get ───────────────────────────────────────────────────────────────


def test_set_then_get_round_trips_the_value_and_hides_it_from_metadata(keychain, tmp_path):
    value = "sk-test 123 é"
    written = payload(
        secrets.secret_control_tool("set", name="openai_api_key", value=value, confirm=True)
    )

    assert written["ok"] is True, written
    assert written["action"] == "set"
    assert written["name"] == "openai_api_key"
    assert written["service"] == "prism.secret.openai_api_key"
    assert written["created"] is True and written["updated"] is False
    assert written["length"] == len(value)
    assert "value" not in written
    # The value is in the fake Keychain and nowhere in the metadata index.
    assert Path(stored(keychain, "openai_api_key")).read_text(encoding="utf-8") == value
    index_text = (tmp_path / "secrets-index.json").read_text(encoding="utf-8")
    assert value not in index_text

    read = payload(secrets.secret_control_tool("get", name="openai_api_key", confirm=True))
    assert read["ok"] is True, read
    assert read["value"] == value
    assert read["length"] == len(value)


def test_set_preserves_spaces_and_unicode_exactly(keychain):
    value = "  пароль с пробелами  "
    assert payload(
        secrets.secret_control_tool("set", name="vpn", value=value, confirm=True)
    )["ok"] is True

    assert payload(secrets.secret_control_tool("get", name="vpn", confirm=True))["value"] == value


def test_set_reports_update_for_an_existing_name(keychain):
    first = payload(secrets.secret_control_tool("set", name="token", value="one", confirm=True))
    second = payload(secrets.secret_control_tool("set", name="token", value="two", confirm=True))

    assert first["created"] is True and first["updated"] is False
    assert second["created"] is False and second["updated"] is True
    assert payload(secrets.secret_control_tool("get", name="token", confirm=True))["value"] == "two"


def test_get_never_returns_the_value_without_confirm(keychain):
    secrets.secret_control_tool("set", name="openai_api_key", value="sk-hidden", confirm=True)

    for confirm in (False, None, "true", 1):
        data = payload(
            secrets.secret_control_tool("get", name="openai_api_key", confirm=confirm)
        )
        assert data["ok"] is False
        assert data["code"] == "confirmation_required"
        assert "sk-hidden" not in json.dumps(data, ensure_ascii=False)


def test_set_requires_confirm_before_touching_the_keychain(keychain):
    data = payload(secrets.secret_control_tool("set", name="openai_api_key", value="sk-secret"))

    assert data["code"] == "confirmation_required"
    assert not os.path.exists(stored(keychain, "openai_api_key"))


def test_set_respects_an_approval_denial(keychain, monkeypatch):
    from tools import prism_ops_common as ops

    monkeypatch.setattr(ops, "request_ops_approval", lambda *a, **k: "Пользователь запретил действие")

    data = payload(
        secrets.secret_control_tool("set", name="openai_api_key", value="sk-secret", confirm=True)
    )

    assert data["code"] == "approval_denied"
    assert not os.path.exists(stored(keychain, "openai_api_key"))


def test_approval_card_arguments_mask_the_secret(keychain, monkeypatch):
    from tools import prism_ops_common as ops

    seen: dict = {}

    def capture(_tool, arguments, **_kwargs):
        seen.update(arguments)
        return None

    monkeypatch.setattr(ops, "request_ops_approval", capture)

    secrets.secret_control_tool("set", name="openai_api_key", value="sk-very-secret", confirm=True)

    assert seen["value"] == "***"
    assert seen["length"] == len("sk-very-secret")
    assert "sk-very-secret" not in json.dumps(seen, ensure_ascii=False)


def test_a_value_echoed_by_a_failing_cli_is_scrubbed(keychain):
    (keychain["state"] / "echo-error").touch()

    raw = secrets.secret_control_tool(
        "set", name="openai_api_key", value="sk-echoed-secret", confirm=True
    )
    data = json.loads(raw)

    assert data["ok"] is False
    assert data["code"] == "keychain_error"
    assert "sk-echoed-secret" not in raw
    assert "***" in data["detail"]


# ── list ────────────────────────────────────────────────────────────────────


def test_list_returns_names_and_presence_but_never_values(keychain):
    secrets.secret_control_tool("set", name="alpha", value="value-alpha", confirm=True)
    secrets.secret_control_tool("set", name="beta", value="value-beta", confirm=True)

    raw = secrets.secret_control_tool("list")
    data = json.loads(raw)

    assert data["ok"] is True
    assert data["total"] == 2
    assert [item["name"] for item in data["items"]] == ["alpha", "beta"]
    assert all(item["present"] is True for item in data["items"])
    assert all("value" not in item for item in data["items"])
    assert "value-alpha" not in raw and "value-beta" not in raw


def test_list_marks_an_item_removed_outside_prism_as_absent(keychain):
    secrets.secret_control_tool("set", name="alpha", value="value-alpha", confirm=True)
    os.unlink(stored(keychain, "alpha"))

    data = payload(secrets.secret_control_tool("list"))

    assert data["total"] == 1
    assert data["items"][0]["present"] is False


def test_list_limit_is_bounded_and_reported(keychain):
    for name in ("alpha", "beta", "gamma"):
        secrets.secret_control_tool("set", name=name, value="v", confirm=True)

    data = payload(secrets.secret_control_tool("list", limit=2))

    assert data["total"] == 3
    assert data["returned"] == 2
    assert data["truncated"] is True
    assert payload(secrets.secret_control_tool("list", limit=0))["code"] == "field_invalid"


# ── delete and Keychain failures ────────────────────────────────────────────


def test_delete_removes_the_item_and_the_registry_entry(keychain):
    secrets.secret_control_tool("set", name="alpha", value="value-alpha", confirm=True)

    deleted = payload(secrets.secret_control_tool("delete", name="alpha", confirm=True))

    assert deleted["ok"] is True, deleted
    assert deleted["deleted"] is True
    assert not os.path.exists(stored(keychain, "alpha"))
    assert payload(secrets.secret_control_tool("get", name="alpha", confirm=True))["code"] == "not_found"
    assert payload(secrets.secret_control_tool("list"))["total"] == 0


def test_delete_requires_confirm(keychain):
    secrets.secret_control_tool("set", name="alpha", value="value-alpha", confirm=True)

    data = payload(secrets.secret_control_tool("delete", name="alpha"))

    assert data["code"] == "confirmation_required"
    assert os.path.exists(stored(keychain, "alpha"))


def test_delete_of_a_missing_item_is_not_found_and_clears_a_stale_entry(keychain):
    secrets.secret_control_tool("set", name="alpha", value="value-alpha", confirm=True)
    os.unlink(stored(keychain, "alpha"))

    data = payload(secrets.secret_control_tool("delete", name="alpha", confirm=True))

    assert data["code"] == "not_found"
    assert payload(secrets.secret_control_tool("list"))["total"] == 0


def test_keychain_denied_is_its_own_code(keychain):
    (keychain["state"] / "deny").touch()

    written = payload(
        secrets.secret_control_tool("set", name="alpha", value="value-alpha", confirm=True)
    )
    read = payload(secrets.secret_control_tool("get", name="alpha", confirm=True))

    assert written["code"] == "keychain_denied"
    assert read["code"] == "keychain_denied"
    assert "связк" in written["error"].lower()


def test_missing_security_cli_is_reported(monkeypatch):
    monkeypatch.setattr(secrets.shutil, "which", lambda _name: None)

    data = payload(secrets.secret_control_tool("get", name="alpha", confirm=True))
    listing = payload(secrets.secret_control_tool("list"))

    assert data["code"] == "security_unavailable"
    assert "macOS" in data["error"]
    assert listing["code"] == "security_unavailable"


# ── validation ──────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("name", "code"),
    [
        ("", "secret_name_required"),
        ("   ", "secret_name_required"),
        (None, "secret_name_required"),
        ("-x", "secret_name_invalid"),
        ("--help", "secret_name_invalid"),
        ("a b", "secret_name_invalid"),
        ("a/b", "secret_name_invalid"),
        ("x" * 129, "secret_name_invalid"),
    ],
)
def test_secret_names_are_validated(keychain, name, code):
    assert payload(secrets.secret_control_tool("set", name=name, value="v", confirm=True))["code"] == code


@pytest.mark.parametrize(
    ("value", "code"),
    [
        ("", "secret_value_required"),
        (None, "secret_value_required"),
        ("bad\x00value", "secret_value_invalid"),
        ("x" * 8193, "secret_value_too_long"),
    ],
)
def test_secret_values_are_validated(keychain, value, code):
    assert (
        payload(secrets.secret_control_tool("set", name="alpha", value=value, confirm=True))["code"]
        == code
    )


def test_unknown_action_is_a_coded_error(keychain):
    data = payload(secrets.secret_control_tool("rotate", name="alpha"))

    assert data["code"] == "secret_action_invalid"
    assert "rotate" in data["error"]


# ── registration and discovery ──────────────────────────────────────────────


def test_registered_in_the_prism_system_toolset():
    entry = registry.get_entry("secret_control")
    assert entry is not None
    assert entry.toolset == "prism_system"
    assert "secret_control" in set(resolve_toolset("prism_system"))


def test_module_is_discovered_by_the_builtin_loader():
    from tools.registry import discover_builtin_tools

    assert "tools.prism_ops_secrets" in discover_builtin_tools()


def test_schema_is_json_serializable_and_documents_the_gates():
    schema = secrets._SCHEMA
    assert schema["name"] == "secret_control"
    assert set(schema["parameters"]["properties"]) >= {"action", "name", "value", "confirm"}
    assert "confirm=true" in schema["description"]
    assert "not_found" in schema["description"]
    assert "keychain_denied" in schema["description"]
    json.dumps(schema)


@pytest.fixture(scope="module")
def catalog():
    return build_catalog(
        [
            {"type": "function", "function": secrets._SCHEMA},
        ]
    )


@pytest.mark.parametrize(
    "query",
    [
        "секрет",
        "список секретов",
        "удали секрет",
        "сохрани секрет",
        "секрет в ключницу",
        "токен",
        "keychain secret",
        "api key",
    ],
)
def test_searches_reach_secret_control(catalog, query):
    hits = [entry.name for entry in search_catalog(catalog, query, limit=5)]
    assert "secret_control" in hits, (query, hits)


def test_password_generation_does_not_become_a_secret_lookup():
    generate = {
        "name": "generate_password",
        "description": "Generate a random password with letters, digits and symbols.",
        "parameters": {
            "type": "object",
            "properties": {"length": {"type": "integer"}},
            "required": [],
        },
    }
    catalog = build_catalog(
        [
            {"type": "function", "function": secrets._SCHEMA},
            {"type": "function", "function": generate},
        ]
    )

    hits = [
        entry.name
        for entry in search_catalog(catalog, "сгенерируй пароль", limit=5)
    ]

    assert "generate_password" in hits, hits
