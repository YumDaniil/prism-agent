"""SecurityAgent dialog handling for ``secret_control`` (0.1.7.1).

The live regression this file pins down: ``set`` opened a macOS Keychain
password sheet for the stale default Keychain ``/private/tmp/prism-live`` and
the sheet could not be answered.  It outlived the killed ``security`` process,
and afterwards every action — including read-only ``list`` — answered
``keychain_dialog_pending`` until the window was closed by hand, because the
tool gated on a resident ``SecurityAgent`` *process* instead of a visible
*window*.

The contract enforced here:

* a dialog is a window owned by ``SecurityAgent`` (Core Graphics probe), not a
  process: a resident agent without a window never blocks anything;
* ``set`` checks the window before the approval card and again before the
  write, so it returns ``keychain_dialog_pending`` without starting a second
  sheet and without asking for approval;
* ``list``/``get``/``delete`` return the same code immediately while a window
  is up and work again as soon as it disappears, with no process to kill;
* the error text names the window and the buttons to press;
* every mutating item call passes the login Keychain as the last positional
  argument, so ``security`` never falls back to a stale default Keychain;
* ``get``/``list`` also target the login Keychain explicitly.

The live test at the bottom is opt-in (``PRISM_KEYCHAIN_LIVE=1``): it writes a
random ``prism-selftest-<hex>`` item to the real login Keychain, proves no
SecurityAgent window appeared, reads it back and deletes it in ``finally``.
"""

from __future__ import annotations

import json
import os
import secrets as pysecrets
import shlex
import subprocess
import time
from pathlib import Path

import pytest

from tools import prism_ops_secrets as secrets

# Captured before the autouse fixture replaces the attributes.
_ORIGINAL_AGENT_PROBE = secrets._security_agent_processes
_ORIGINAL_DIALOG_PROBE = secrets._security_agent_dialogs
_LOGIN = "/Users/test/Library/Keychains/login.keychain-db"


def payload(result: str) -> dict:
    value = json.loads(result)
    assert isinstance(value, dict)
    return value


def dialog(number: int = 28365, pid: int = 91473) -> dict:
    return {"owner": "SecurityAgent", "number": number, "pid": pid, "layer": 1000.0}


@pytest.fixture(autouse=True)
def isolate(monkeypatch):
    from tools import prism_ops_common as ops

    monkeypatch.setattr(ops, "request_ops_approval", lambda *a, **k: None)
    monkeypatch.setattr(secrets, "_security_agent_processes", lambda: [])
    monkeypatch.setattr(secrets, "_security_agent_dialogs", lambda: [])


@pytest.fixture
def keychain(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    state = tmp_path / "keychain-state"
    state.mkdir()
    log = tmp_path / "security.log"
    index = tmp_path / "secrets-index.json"
    monkeypatch.setenv("PATH", os.pathsep.join([str(bin_dir), "/bin", "/usr/bin"]))
    monkeypatch.setenv("PRISM_SECRETS_INDEX", str(index))
    script = bin_dir / "security"
    script.write_text("#!/bin/sh\n" + _security_script(log, state), encoding="utf-8")
    script.chmod(0o755)
    return {"state": state, "log": log, "index": index, "dir": bin_dir, "tmp": tmp_path}


def _security_script(log: Path, state: Path) -> str:
    template = r"""
LOG=@LOG@
STATE=@STATE@
cmd="$1"
shift
svc=""
acct=""
value=""
wants=0
last=""
printf '%s' "$cmd" >> "$LOG"
for arg in "$@"; do printf '\t%s' "$arg" >> "$LOG"; done
printf '\n' >> "$LOG"

while [ $# -gt 0 ]; do
  case "$1" in
    -s) svc="$2"; shift 2 ;;
    -a) acct="$2"; shift 2 ;;
    -w)
      if [ "$cmd" = "find-generic-password" ]; then wants=1; shift
      else value="$2"; shift 2; fi
      ;;
    -U) shift ;;
    *) last="$1"; shift ;;
  esac
done

if [ "$cmd" = "list-keychains" ]; then
  printf '    "/Users/test/Library/Keychains/login.keychain-db"\n'
  printf '    "/Library/Keychains/System.keychain"\n'
  exit 0
fi

if [ "$cmd" = "show-keychain-info" ]; then
  if [ "$last" != "/Users/test/Library/Keychains/login.keychain-db" ]; then
    printf 'Keychain "%s" no-timeout\n' "$last" >&2
  else
    printf 'Keychain "/Users/test/Library/Keychains/login.keychain-db" no-timeout\n' >&2
  fi
  exit 0
fi

if [ "$cmd" = "default-keychain" ]; then
  printf '    "/private/tmp/prism-live.keychain-db"\n'
  exit 0
fi

if [ -f "$STATE/item-hang" ]; then exec sleep 5; fi

case "$cmd" in
  add-generic-password)
    if [ -f "$STATE/deny" ]; then
      printf '%s\n' "security: SecKeychainItemCreateFromContent (<default>): User canceled the operation." >&2
      exit 128
    fi
    printf '%s' "$value" > "$STATE/item-$svc"
    printf '%s\n' "password has been added to keychain."
    ;;
  find-generic-password)
    if [ ! -f "$STATE/item-$svc" ]; then
      printf '%s\n' "security: SecKeychainSearchCopyNext: The specified item could not be found in the keychain." >&2
      exit 44
    fi
    if [ "$wants" = "1" ]; then
      cat "$STATE/item-$svc"
      printf '\n'
    else
      printf 'keychain: "%s"\nclass: "genp"\n    "acct"<blob>="%s"\n    "svce"<blob>="%s"\n' "$last" "$acct" "$svc"
    fi
    ;;
  delete-generic-password)
    if [ ! -f "$STATE/item-$svc" ]; then
      printf '%s\n' "security: SecKeychainSearchCopyNext: The specified item could not be found in the keychain." >&2
      exit 44
    fi
    rm -f "$STATE/item-$svc"
    printf '%s\n' "password has been deleted."
    ;;
  *)
    printf 'fake security: unsupported %s\n' "$cmd" >&2
    exit 2
    ;;
esac
"""
    return template.replace("@LOG@", shlex.quote(str(log))).replace(
        "@STATE@", shlex.quote(str(state))
    )


def calls(keychain) -> list[list[str]]:
    log: Path = keychain["log"]
    if not log.exists():
        return []
    return [line.split("\t") for line in log.read_text(encoding="utf-8").splitlines()]


def commands(keychain) -> list[str]:
    return [call[0] for call in calls(keychain)]


def seed_item(keychain, name: str = "alpha", value: str = "value-alpha") -> None:
    (keychain["state"] / f"item-{secrets._service_for(name)}").write_text(
        value, encoding="utf-8"
    )


# ── window probe ────────────────────────────────────────────────────────────


def test_only_security_agent_windows_are_dialogs(monkeypatch):
    monkeypatch.setattr(secrets, "_security_agent_dialogs", _ORIGINAL_DIALOG_PROBE)
    monkeypatch.setattr(
        secrets,
        "_cg_windows",
        lambda: [
            {"owner": "SecurityAgent", "layer": 1000.0, "pid": 1, "number": 11},
            {"owner": "SecurityAgentHelper", "layer": 8.0, "pid": 2, "number": 12},
            {"owner": "SecurityAgent", "layer": 0.0, "pid": 3, "number": 13},
            {"owner": "Prism Agent", "layer": 0.0, "pid": 4, "number": 14},
            {"owner": None, "layer": 1000.0, "pid": 5, "number": 15},
        ],
    )

    found = secrets._security_agent_dialogs()

    assert [window["number"] for window in found] == [11, 12]


def test_window_probe_failure_is_an_empty_list_not_an_error(monkeypatch):
    monkeypatch.setattr(secrets, "_cg_load", lambda: False)
    assert secrets._cg_windows() == []


def test_login_path_is_extracted_from_a_search_list():
    search = secrets._KeychainSearchList(
        ["/a/login.keychain-db", "/b/System.keychain"], _LOGIN
    )
    assert secrets._login_of(search) == _LOGIN
    assert secrets._login_of(["/a/login.keychain-db"]) == "/a/login.keychain-db"
    assert secrets._login_of(None) is None


def test_dialog_detail_formats_core_graphics_numbers_as_integers():
    error = secrets._window_dialog_pending(
        [{"number": 28365.0, "pid": 91473.0}], context="preflight"
    )
    assert "окно #28365 (pid 91473)" in error.detail
    assert "28365.0" not in error.detail


# ── the message says what to press and where ────────────────────────────────


def test_dialog_error_names_the_window_and_every_button():
    error = secrets._MESSAGES["keychain_dialog_pending"]

    assert "SecurityAgent" in error
    assert "поверх всех окон" in error
    assert "иконкой замка" in error
    assert "Всегда разрешать" in error and "Always Allow" in error
    assert "Разрешить" in error and "Allow" in error
    assert "Отменить" in error and "Cancel" in error
    assert "Закройте окно и повторите" in error


# ── set never stacks a second sheet ─────────────────────────────────────────


def test_set_with_a_visible_dialog_runs_nothing_and_asks_for_no_approval(
    keychain, monkeypatch
):
    from tools import prism_ops_common as ops

    approvals: list = []
    monkeypatch.setattr(
        ops, "request_ops_approval", lambda *a, **k: approvals.append(a)
    )
    monkeypatch.setattr(secrets, "_security_agent_dialogs", lambda: [dialog()])

    data = payload(
        secrets.secret_control_tool(
            "set", name="alpha", value="sup3r-secret", confirm=True
        )
    )

    assert data["ok"] is False
    assert data["code"] == "keychain_dialog_pending"
    assert "окно #28365" in data["detail"] and "pid 91473" in data["detail"]
    assert "Всегда разрешать" in data["error"]
    assert commands(keychain) == []
    assert approvals == []


def test_a_dialog_that_appears_during_the_approval_card_stops_set(
    keychain, monkeypatch
):
    from tools import prism_ops_common as ops

    shown = {"value": False}
    monkeypatch.setattr(
        secrets, "_security_agent_dialogs", lambda: [dialog()] if shown["value"] else []
    )

    def approve(*_args, **_kwargs):
        # The person took long enough for another app to open a Keychain sheet.
        shown["value"] = True
        return None

    monkeypatch.setattr(ops, "request_ops_approval", approve)

    data = payload(
        secrets.secret_control_tool(
            "set", name="alpha", value="sup3r-secret", confirm=True
        )
    )

    assert data["code"] == "keychain_dialog_pending"
    # Only the preflight ran; add-generic-password never started.
    assert commands(keychain) == ["list-keychains", "show-keychain-info"]
    assert "sup3r-secret" not in json.dumps(data, ensure_ascii=False)


@pytest.mark.parametrize(
    ("action", "arguments"),
    [
        ("list", {}),
        ("get", {"name": "alpha", "confirm": True}),
        ("delete", {"name": "alpha", "confirm": True}),
    ],
)
def test_read_only_actions_fail_fast_while_a_dialog_is_up(
    keychain, monkeypatch, action, arguments
):
    seed_item(keychain)
    monkeypatch.setattr(secrets, "_security_agent_dialogs", lambda: [dialog()])

    started = time.monotonic()
    data = payload(secrets.secret_control_tool(action, **arguments))
    elapsed = time.monotonic() - started

    assert data["ok"] is False
    assert data["code"] == "keychain_dialog_pending"
    assert "Всегда разрешать" in data["error"]
    assert commands(keychain) == []
    assert elapsed < 1.0


def test_list_works_again_as_soon_as_the_window_is_gone(keychain, monkeypatch):
    """Regression: a dismissed sheet must release list without killing an agent."""
    seed_item(keychain)
    keychain["index"].write_text(
        json.dumps({
            "version": 1,
            "items": {
                "alpha": {
                    "service": secrets._service_for("alpha"),
                    "created_at": "2026-01-01T00:00:00+00:00",
                    "updated_at": "2026-01-01T00:00:00+00:00",
                }
            },
        }),
        encoding="utf-8",
    )
    state = {"window": True}
    monkeypatch.setattr(
        secrets,
        "_security_agent_dialogs",
        lambda: [dialog()] if state["window"] else [],
    )
    # A resident process would have kept the old gate closed forever.
    monkeypatch.setattr(secrets, "_security_agent_processes", lambda: [(91473, 600)])

    blocked = payload(secrets.secret_control_tool("list"))
    assert blocked["code"] == "keychain_dialog_pending"

    state["window"] = False
    allowed = payload(secrets.secret_control_tool("list"))

    assert allowed["ok"] is True
    assert allowed["total"] == 1
    assert allowed["items"][0]["present"] is True


# ── the login Keychain is named explicitly on every item call ───────────────


def test_set_pins_add_generic_password_to_the_login_keychain(keychain):
    value = "sup3r secret value"

    data = payload(
        secrets.secret_control_tool("set", name="alpha", value=value, confirm=True)
    )

    assert data["ok"] is True
    assert data["keychain"] == _LOGIN
    add = next(call for call in calls(keychain) if call[0] == "add-generic-password")
    assert add[1:] == [
        "-U",
        "-a",
        "prism-agent",
        "-s",
        "prism.secret.alpha",
        "-w",
        value,
        _LOGIN,
    ]
    # The stale default Keychain is never consulted, so it cannot prompt.
    assert "default-keychain" not in commands(keychain)


def test_get_list_and_delete_also_pin_the_login_keychain(keychain):
    seed_item(keychain, "alpha", "value-alpha")

    assert payload(secrets.secret_control_tool("list"))["ok"] is True
    assert (
        payload(secrets.secret_control_tool("get", name="alpha", confirm=True))["ok"]
        is True
    )
    assert (
        payload(secrets.secret_control_tool("delete", name="alpha", confirm=True))["ok"]
        is True
    )

    for call in calls(keychain):
        if call[0] in {"find-generic-password", "delete-generic-password"}:
            assert call[-1] == _LOGIN, call


def test_the_secret_value_never_reaches_the_keychain_path_argument(keychain):
    value = "value with spaces"
    payload(secrets.secret_control_tool("set", name="alpha", value=value, confirm=True))

    add = next(call for call in calls(keychain) if call[0] == "add-generic-password")
    assert add[-1] == _LOGIN
    assert add[-2] == value


# ── a dialog found only after the deadline ─────────────────────────────────


def test_read_only_calls_are_capped_well_below_the_dialog_budget(keychain, monkeypatch):
    """list/get/delete must not wait 30 s for a sheet the window probe missed."""
    monkeypatch.setattr(secrets, "COMMAND_TIMEOUT", 30.0)
    monkeypatch.setattr(secrets, "READ_TIMEOUT", 1.0)
    (keychain["state"] / "item-hang").touch()

    started = time.monotonic()
    data = payload(secrets.secret_control_tool("get", name="alpha", confirm=True))
    elapsed = time.monotonic() - started

    assert data["code"] == "command_timeout"
    assert data["error"] == "Команда не завершилась за 1 с; действие прервано"
    assert elapsed < 3.0


def test_post_timeout_dialog_beats_a_generic_timeout(keychain, monkeypatch):
    monkeypatch.setattr(secrets, "COMMAND_TIMEOUT", 0.2)
    (keychain["state"] / "item-hang").touch()
    seen = {"count": 0}

    def probe():
        seen["count"] += 1
        # Two preflight checks ran before add; the sheet is caught afterwards.
        return [] if seen["count"] < 3 else [dialog(number=99, pid=7)]

    monkeypatch.setattr(secrets, "_security_agent_dialogs", probe)

    started = time.monotonic()
    data = payload(
        secrets.secret_control_tool("set", name="alpha", value="v", confirm=True)
    )
    elapsed = time.monotonic() - started

    assert data["code"] == "keychain_dialog_pending"
    assert "окно #99" in data["detail"]
    assert elapsed < 2.0


# ── live proof on the real login Keychain ──────────────────────────────────


@pytest.mark.macos_only
@pytest.mark.skipif(
    os.environ.get("PRISM_KEYCHAIN_LIVE") != "1",
    reason="set PRISM_KEYCHAIN_LIVE=1 to exercise the real macOS Keychain",
)
def test_live_set_does_not_leave_a_security_agent_window(tmp_path, monkeypatch):
    """Write a random test item, prove no sheet appeared, read and remove it."""
    real_login = Path.home() / "Library" / "Keychains" / "login.keychain-db"
    if not real_login.exists():
        pytest.skip(f"no login Keychain at {real_login}")

    monkeypatch.setattr(secrets, "_security_agent_dialogs", _ORIGINAL_DIALOG_PROBE)
    monkeypatch.setattr(secrets, "_security_agent_processes", _ORIGINAL_AGENT_PROBE)
    monkeypatch.setenv("PRISM_SECRETS_INDEX", str(tmp_path / "secrets-index.json"))

    name = f"selftest-{pysecrets.token_hex(6)}"
    value = f"selftest-{pysecrets.token_hex(8)}"
    service = secrets._service_for(name)

    def cleanup() -> None:
        subprocess.run(
            [
                "/usr/bin/security",
                "delete-generic-password",
                "-s",
                service,
                "-a",
                "prism-agent",
                str(real_login),
            ],
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        )

    cleanup()
    try:
        assert secrets._security_agent_dialogs() == []

        written = payload(
            secrets.secret_control_tool("set", name=name, value=value, confirm=True)
        )
        assert written["ok"] is True, written
        assert written["keychain"] == str(real_login)

        # The prompt used to appear within ~0.6 s; give it a full second.
        deadline = time.monotonic() + 1.0
        while time.monotonic() < deadline:
            assert secrets._security_agent_dialogs() == []
            time.sleep(0.1)

        read = payload(secrets.secret_control_tool("get", name=name, confirm=True))
        assert read["ok"] is True, read
        assert read["value"] == value

        listed = payload(secrets.secret_control_tool("list"))
        assert listed["ok"] is True
        assert any(item["name"] == name and item["present"] for item in listed["items"])

        removed = payload(
            secrets.secret_control_tool("delete", name=name, confirm=True)
        )
        assert removed["ok"] is True, removed
        missing = payload(secrets.secret_control_tool("get", name=name, confirm=True))
        assert missing["code"] == "not_found"
        assert secrets._security_agent_dialogs() == []
    finally:
        cleanup()
