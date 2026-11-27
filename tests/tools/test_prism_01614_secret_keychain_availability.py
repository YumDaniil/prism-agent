"""secret_control: fail fast when the macOS Keychain is unreachable (0.1.6.14).

The regression: a broken Keychain search list made every ``security`` item call
block until the subprocess deadline, and ``list`` returned
``{"ok": true, "total": 0}`` — a false "there are no secrets".  The tool now
runs a 3 s ``security list-keychains`` probe before every action, answers
``keychain_denied`` with the real reason, and reports a genuine hang as
``command_timeout`` (0.1.6.15 raised that item deadline to 30 s so the macOS
consent dialog can be answered; the contract test lives in
``test_prism_01615_secret_keychain_contract.py``).

A real fake ``security`` executable is placed on PATH, so the probe, argv
construction and subprocess deadlines are all exercised; only the approval
gateway is stubbed.
"""

from __future__ import annotations

import json
import os
import shlex
import time
from pathlib import Path

import pytest

from tools import prism_ops_secrets as secrets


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
def keychain(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    state = tmp_path / "keychain-state"
    state.mkdir()
    log = tmp_path / "security.log"
    monkeypatch.setenv("PATH", os.pathsep.join([str(bin_dir), "/bin", "/usr/bin"]))
    monkeypatch.setenv("PRISM_SECRETS_INDEX", str(tmp_path / "secrets-index.json"))
    script = bin_dir / "security"
    script.write_text("#!/bin/sh\n" + _security_script(log, state), encoding="utf-8")
    script.chmod(0o755)
    return {"state": state, "log": log, "dir": bin_dir, "tmp": tmp_path}


def _security_script(log: Path, state: Path) -> str:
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
printf '%s\\n' "$cmd" >> "$LOG"

if [ "$cmd" = "list-keychains" ]; then
  if [ -f "$STATE/hang-probe" ]; then exec sleep 5; fi
  if [ -f "$STATE/fail-probe" ]; then
    printf '%s\\n' "security: SecKeychainCopySearchList: invalid." >&2
    exit 1
  fi
  if [ -f "$STATE/empty-probe" ]; then exit 0; fi
  printf '    "/Users/test/Library/Keychains/login.keychain-db"\\n'
  printf '    "/Library/Keychains/System.keychain"\\n'
  exit 0
fi

if [ "$cmd" = "show-keychain-info" ]; then
  printf 'Keychain "/Users/test/Library/Keychains/login.keychain-db" no-timeout\\n'
  exit 0
fi

if [ -f "$STATE/hang-item" ]; then exec sleep 5; fi

case "$cmd" in
  add-generic-password)
    if [ "$has_value" != "1" ]; then
      printf '%s\\n' "security: SecKeychainItemCreateFromContent (<default>): User canceled the operation." >&2
      exit 128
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


def commands(keychain) -> list[str]:
    return keychain["log"].read_text(encoding="utf-8").splitlines()


# ── constants ───────────────────────────────────────────────────────────────


def test_deadlines_match_the_release_contract():
    assert secrets.KEYCHAIN_PROBE_TIMEOUT == 3.0
    assert secrets.COMMAND_TIMEOUT == 30.0


# ── unavailable Keychain ────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("action", "arguments"),
    [
        ("list", {}),
        ("set", {"name": "alpha", "value": "sup3r-secret-value", "confirm": True}),
        ("get", {"name": "alpha", "confirm": True}),
        ("delete", {"name": "alpha", "confirm": True}),
    ],
)
def test_broken_search_list_fails_fast_for_every_action(keychain, action, arguments):
    (keychain["state"] / "fail-probe").touch()

    started = time.monotonic()
    data = payload(secrets.secret_control_tool(action, **arguments))
    elapsed = time.monotonic() - started

    assert data["ok"] is False
    assert data["code"] == "keychain_denied"
    assert "SecKeychainCopySearchList" in data["detail"]
    assert "sup3r-secret-value" not in json.dumps(data, ensure_ascii=False)
    assert elapsed < 3.0, f"{action} took {elapsed:.2f}s instead of failing fast"
    # The probe is the only command: no item call was attempted.
    assert commands(keychain) == ["list-keychains"]


def test_list_does_not_report_an_empty_store_when_the_keychain_is_unavailable(keychain):
    (keychain["state"] / "fail-probe").touch()

    raw = secrets.secret_control_tool("list")
    data = json.loads(raw)

    assert data["ok"] is False
    assert data["code"] == "keychain_denied"
    assert "total" not in data and "items" not in data
    assert "связк" in data["error"].lower()


def test_list_does_not_fall_back_to_the_metadata_index(keychain):
    secrets._save_index(
        {
            "version": secrets._INDEX_VERSION,
            "items": {
                "alpha": {
                    "service": "prism.secret.alpha",
                    "created_at": "2026-01-01T00:00:00+00:00",
                    "updated_at": "2026-01-01T00:00:00+00:00",
                }
            },
        }
    )
    (keychain["state"] / "fail-probe").touch()

    data = payload(secrets.secret_control_tool("list"))

    assert data["code"] == "keychain_denied"
    assert "alpha" not in json.dumps(data, ensure_ascii=False)


def test_an_empty_keychain_search_list_is_denied(keychain):
    (keychain["state"] / "empty-probe").touch()

    data = payload(secrets.secret_control_tool("list"))

    assert data["code"] == "keychain_denied"
    assert "пустой список" in data["detail"]


def test_unresponsive_probe_is_denied_within_the_probe_deadline(keychain, monkeypatch):
    monkeypatch.setattr(secrets, "KEYCHAIN_PROBE_TIMEOUT", 0.2)
    (keychain["state"] / "hang-probe").touch()

    started = time.monotonic()
    data = payload(secrets.secret_control_tool("list"))
    elapsed = time.monotonic() - started

    assert data["code"] == "keychain_denied"
    assert "не ответила" in data["detail"]
    assert elapsed < 3.0, f"probe took {elapsed:.2f}s instead of honouring 0.2s"


def test_probe_failure_never_asks_for_approval(keychain, monkeypatch):
    from tools import prism_ops_common as ops

    calls: list = []
    monkeypatch.setattr(ops, "request_ops_approval", lambda *a, **k: calls.append(a))
    (keychain["state"] / "fail-probe").touch()

    data = payload(
        secrets.secret_control_tool("set", name="alpha", value="sup3r-secret-value", confirm=True)
    )

    assert data["code"] == "keychain_denied"
    assert calls == []


# ── available Keychain ──────────────────────────────────────────────────────


def test_available_keychain_is_probed_first_and_still_lists_entries(keychain):
    written = payload(
        secrets.secret_control_tool("set", name="alpha", value="value-alpha", confirm=True)
    )
    assert written["ok"] is True, written

    data = payload(secrets.secret_control_tool("list"))

    assert data["ok"] is True
    assert data["total"] == 1
    assert data["items"][0]["name"] == "alpha"
    assert data["items"][0]["present"] is True
    assert "value-alpha" not in json.dumps(data, ensure_ascii=False)
    assert commands(keychain)[0] == "list-keychains"


def test_available_keychain_get_round_trips_after_the_probe(keychain):
    secrets.secret_control_tool("set", name="alpha", value="value-alpha", confirm=True)

    data = payload(secrets.secret_control_tool("get", name="alpha", confirm=True))

    assert data["ok"] is True
    assert data["value"] == "value-alpha"
    assert commands(keychain)[-3:] == [
        "list-keychains",
        "show-keychain-info",
        "find-generic-password",
    ]


# ── genuine hangs ───────────────────────────────────────────────────────────


def test_hung_set_reports_command_timeout_and_never_echoes_the_value(keychain, monkeypatch):
    monkeypatch.setattr(secrets, "COMMAND_TIMEOUT", 0.2)
    (keychain["state"] / "hang-item").touch()
    value = "sup3r-secret-value"

    started = time.monotonic()
    raw = secrets.secret_control_tool("set", name="alpha", value=value, confirm=True)
    elapsed = time.monotonic() - started
    data = json.loads(raw)

    assert data["ok"] is False
    assert data["code"] == "command_timeout"
    assert value not in raw
    assert elapsed < 3.0
    assert commands(keychain) == [
        "list-keychains",
        "show-keychain-info",
        "add-generic-password",
        # A timed-out item call re-runs the preflight; it is healthy here, so
        # the answer stays command_timeout.
        "list-keychains",
        "show-keychain-info",
    ]


def test_hung_get_reports_command_timeout_not_keychain_denied(keychain, monkeypatch):
    secrets.secret_control_tool("set", name="alpha", value="value-alpha", confirm=True)
    monkeypatch.setattr(secrets, "COMMAND_TIMEOUT", 0.2)
    (keychain["state"] / "hang-item").touch()

    data = payload(secrets.secret_control_tool("get", name="alpha", confirm=True))

    assert data["ok"] is False
    assert data["code"] == "command_timeout"
    assert "value-alpha" not in json.dumps(data, ensure_ascii=False)


def test_a_timed_out_set_does_not_chain_the_argv_with_the_value(keychain, monkeypatch):
    monkeypatch.setattr(secrets, "COMMAND_TIMEOUT", 0.2)
    (keychain["state"] / "hang-item").touch()
    value = "sup3r-secret-value"

    with pytest.raises(secrets.ops.OpsError) as info:
        secrets._set_secret("alpha", value, True)

    assert info.value.code == "command_timeout"
    assert info.value.__cause__ is None
    assert value not in repr(info.value)
