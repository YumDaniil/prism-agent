"""secret_control: the Keychain probe is a hard gate for every answer (0.1.6.15).

Two live regressions this file pins down:

* ``list`` answered ``{"ok": true, "total": 0}`` while ``security list-keychains``
  exited 1 — an empty (or missing) metadata index must never be reported as a
  healthy, empty store.  The probe runs first, for every index state, and any
  probe failure becomes ``ok: false`` with ``keychain_denied``.
* an item call that was blocked on the macOS consent dialog was killed by a
  10 s deadline and reported as ``command_timeout``; the second attempt showed
  ``User canceled``.  Item calls now get 30 s, and the cancel text
  (``User canceled`` / ``SecKeychainItemCreateFromContent``) is mapped to
  ``keychain_denied`` with the original detail — never to a timeout.

A real fake ``security`` executable is placed on PATH, so argv, exit codes,
stderr and subprocess deadlines are all exercised; only the approval gateway is
stubbed.
"""

from __future__ import annotations

import json
import logging
import os
import shlex
import subprocess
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
    index = tmp_path / "secrets-index.json"
    monkeypatch.setenv("PATH", os.pathsep.join([str(bin_dir), "/bin", "/usr/bin"]))
    monkeypatch.setenv("PRISM_SECRETS_INDEX", str(index))
    script = bin_dir / "security"
    script.write_text("#!/bin/sh\n" + _security_script(log, state), encoding="utf-8")
    script.chmod(0o755)
    return {"state": state, "log": log, "index": index, "dir": bin_dir, "tmp": tmp_path}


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
  if [ -f "$STATE/probe-hang" ]; then exec sleep 5; fi
  if [ -f "$STATE/probe-rc1" ]; then
    printf '%s\\n' "security: SecKeychainCopySearchList: invalid." >&2
    exit 1
  fi
  if [ -f "$STATE/probe-rc1-with-list" ]; then
    # A real broken search list can still print stale paths before failing.
    printf '    "/Users/test/Library/Keychains/login.keychain-db"\\n'
    printf '%s\\n' "security: SecKeychainCopySearchList: invalid." >&2
    exit 1
  fi
  if [ -f "$STATE/probe-rc1-silent" ]; then exit 1; fi
  if [ -f "$STATE/probe-empty" ]; then exit 0; fi
  printf '    "/Users/test/Library/Keychains/login.keychain-db"\\n'
  printf '    "/Library/Keychains/System.keychain"\\n'
  exit 0
fi

if [ "$cmd" = "show-keychain-info" ]; then
  printf 'Keychain "/Users/test/Library/Keychains/login.keychain-db" no-timeout\\n'
  exit 0
fi

if [ -f "$STATE/item-hang" ]; then exec sleep 5; fi
if [ -f "$STATE/cancel-upper" ]; then
  printf '%s\\n' "security: SecKeychainItemCreateFromContent (<default>): User canceled the operation." >&2
  exit 128
fi
if [ -f "$STATE/cancel-lower" ]; then
  printf '%s\\n' "security: user canceled" >&2
  exit 128
fi
if [ -f "$STATE/create-only" ]; then
  printf '%s\\n' "security: SecKeychainItemCreateFromContent (<default>): interaction failed." >&2
  exit 1
fi
if [ -f "$STATE/cancel-echo" ]; then
  printf 'security: User canceled while saving %s\\n' "$value" >&2
  exit 128
fi

case "$cmd" in
  add-generic-password)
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


def write_index(keychain, payload_dict) -> None:
    keychain["index"].write_text(json.dumps(payload_dict), encoding="utf-8")


def prepare_index(keychain, state: str) -> None:
    """Build every index shape list can meet: missing, empty, corrupt, seeded, dir."""
    index: Path = keychain["index"]
    if state == "missing":
        return
    if state == "empty":
        write_index(keychain, {"version": secrets._INDEX_VERSION, "items": {}})
    elif state == "corrupt":
        index.write_text("{not json", encoding="utf-8")
    elif state == "seeded":
        write_index(
            keychain,
            {
                "version": secrets._INDEX_VERSION,
                "items": {
                    "alpha": {
                        "service": "prism.secret.alpha",
                        "created_at": "2026-01-01T00:00:00+00:00",
                        "updated_at": "2026-01-01T00:00:00+00:00",
                    }
                },
            },
        )
    elif state == "directory":
        # read_text() on a directory raises IsADirectoryError (an OSError the
        # loader treats as "no index"), so the file can never be read.
        index.mkdir()
    else:  # pragma: no cover - guards the parametrization itself
        raise AssertionError(state)


def seed_item(keychain, name: str = "alpha", value: str = "value-alpha") -> None:
    (keychain["state"] / f"item-{secrets._service_for(name)}").write_text(value, encoding="utf-8")


# ── constants ───────────────────────────────────────────────────────────────


def test_deadlines_are_30s_for_items_and_3s_for_the_probe():
    assert secrets.COMMAND_TIMEOUT == 30.0
    assert secrets.KEYCHAIN_PROBE_TIMEOUT == 3.0


def test_item_calls_receive_the_30_second_deadline(monkeypatch):
    seen: dict = {}

    def fake_run(argv, *, timeout=None, **kwargs):
        seen["argv"] = list(argv)
        seen["timeout"] = timeout
        return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

    monkeypatch.setattr(secrets.shutil, "which", lambda _name: "/usr/bin/security")
    monkeypatch.setattr(secrets.ops, "run_command", fake_run)

    secrets._run_security(["find-generic-password", "-s", "prism.secret.alpha"])

    assert seen["timeout"] == 30.0
    assert seen["argv"][0] == "/usr/bin/security"


# ── list: the probe always runs, every index shape ─────────────────────────


@pytest.mark.parametrize("index_state", ["missing", "empty", "corrupt", "seeded", "directory"])
def test_a_broken_probe_never_yields_an_empty_ok(keychain, index_state):
    prepare_index(keychain, index_state)
    (keychain["state"] / "probe-rc1").touch()

    data = payload(secrets.secret_control_tool("list"))

    assert data["ok"] is False
    assert data["code"] == "keychain_denied"
    assert "SecKeychainCopySearchList" in data["detail"]
    # No shape of the success payload survives: an empty store is never claimed.
    for key in ("total", "items", "returned", "truncated"):
        assert key not in data
    assert "alpha" not in json.dumps(data, ensure_ascii=False)
    # Only the probe ran: no item call was attempted.
    assert commands(keychain) == ["list-keychains"]


def test_list_probes_before_it_reads_the_index(keychain, monkeypatch):
    order: list[str] = []

    def probe():
        order.append("probe")

    def load():
        order.append("index")
        return {"version": secrets._INDEX_VERSION, "items": {}}

    monkeypatch.setattr(secrets, "_ensure_keychain", probe)
    monkeypatch.setattr(secrets, "_load_index", load)

    data = payload(secrets.secret_control_tool("list"))

    assert data["ok"] is True and data["total"] == 0
    assert order == ["probe", "index"]


def test_list_never_reads_the_index_when_the_probe_fails(keychain, monkeypatch):
    def probe():
        raise secrets.ops.OpsError("keychain_denied", detail="search list is broken")

    def load():  # pragma: no cover - must never run
        raise AssertionError("the metadata index must not be read before the probe")

    monkeypatch.setattr(secrets, "_ensure_keychain", probe)
    monkeypatch.setattr(secrets, "_load_index", load)

    data = payload(secrets.secret_control_tool("list"))

    assert data["ok"] is False
    assert data["code"] == "keychain_denied"


def test_list_secrets_itself_refuses_to_build_a_payload_without_a_probe(monkeypatch):
    def probe():
        raise secrets.ops.OpsError("keychain_denied", detail="down")

    monkeypatch.setattr(secrets, "_ensure_keychain", probe)

    with pytest.raises(secrets.ops.OpsError) as info:
        secrets._list_secrets(10)

    assert info.value.code == "keychain_denied"


@pytest.mark.parametrize(
    ("state", "needle"),
    [
        ("probe-rc1", "SecKeychainCopySearchList"),
        ("probe-rc1-with-list", "SecKeychainCopySearchList"),
        ("probe-rc1-silent", "кодом 1"),
        ("probe-empty", "пустой список"),
    ],
)
def test_probe_failures_are_always_keychain_denied(keychain, state, needle):
    prepare_index(keychain, "empty")
    (keychain["state"] / state).touch()

    data = payload(secrets.secret_control_tool("list"))

    assert data["ok"] is False
    assert data["code"] == "keychain_denied"
    assert needle in data["detail"]
    assert "total" not in data


def test_unresponsive_probe_is_denied_not_a_timeout(keychain, monkeypatch):
    monkeypatch.setattr(secrets, "KEYCHAIN_PROBE_TIMEOUT", 0.2)
    prepare_index(keychain, "empty")
    (keychain["state"] / "probe-hang").touch()

    started = time.monotonic()
    data = payload(secrets.secret_control_tool("list"))
    elapsed = time.monotonic() - started

    assert data["ok"] is False
    assert data["code"] == "keychain_denied"
    assert "не ответила" in data["detail"]
    assert elapsed < 3.0


def test_probe_oserror_is_keychain_denied_not_an_internal_error(keychain, monkeypatch):
    prepare_index(keychain, "empty")

    def boom(*_args, **_kwargs):
        raise OSError("exec format error")

    monkeypatch.setattr(secrets.ops, "run_command", boom)

    data = payload(secrets.secret_control_tool("list"))

    assert data["ok"] is False
    assert data["code"] == "keychain_denied"
    assert "exec format error" in data["detail"]


def test_probe_permission_denied_is_keychain_denied(keychain, monkeypatch):
    prepare_index(keychain, "empty")

    def boom(*_args, **_kwargs):
        raise secrets.ops.OpsError("permission_denied", detail="operation not permitted")

    monkeypatch.setattr(secrets.ops, "run_command", boom)

    data = payload(secrets.secret_control_tool("list"))

    assert data["code"] == "keychain_denied"
    assert "permission_denied" in data["detail"]
    assert "total" not in data


def test_a_missing_cli_fails_closed_with_its_own_code(keychain, monkeypatch):
    prepare_index(keychain, "empty")
    monkeypatch.setattr(secrets.shutil, "which", lambda _name: None)

    data = payload(secrets.secret_control_tool("list"))

    assert data["ok"] is False
    assert data["code"] == "security_unavailable"
    assert "total" not in data


def test_probe_returns_the_parsed_search_list(keychain):
    assert secrets._ensure_keychain() == [
        "/Users/test/Library/Keychains/login.keychain-db",
        "/Library/Keychains/System.keychain",
    ]


# ── list: a healthy Keychain still reports an honest empty store ────────────


@pytest.mark.parametrize("index_state", ["missing", "empty", "directory"])
def test_a_healthy_keychain_with_no_readable_index_is_an_honest_empty_store(keychain, index_state):
    prepare_index(keychain, index_state)

    data = payload(secrets.secret_control_tool("list"))

    assert data["ok"] is True
    assert data["total"] == 0
    assert data["items"] == []
    assert data["truncated"] is False
    assert commands(keychain)[0] == "list-keychains"


def test_a_seeded_index_is_listed_only_after_a_successful_probe(keychain):
    prepare_index(keychain, "seeded")
    seed_item(keychain)

    data = payload(secrets.secret_control_tool("list"))

    assert data["ok"] is True
    assert data["total"] == 1
    assert data["items"][0]["name"] == "alpha"
    assert data["items"][0]["present"] is True
    assert commands(keychain) == [
        "list-keychains",
        "show-keychain-info",
        "find-generic-password",
    ]


# ── cancellation is a denial, not a timeout ────────────────────────────────


@pytest.mark.parametrize(
    ("state", "needle"),
    [
        ("cancel-upper", "User canceled"),
        ("cancel-lower", "user canceled"),
        ("create-only", "SecKeychainItemCreateFromContent"),
    ],
)
def test_a_cancelled_dialog_is_keychain_denied_with_the_reason(keychain, state, needle):
    prepare_index(keychain, "empty")
    (keychain["state"] / state).touch()
    value = "sup3r-secret-value"

    started = time.monotonic()
    raw = secrets.secret_control_tool("set", name="alpha", value=value, confirm=True)
    elapsed = time.monotonic() - started
    data = json.loads(raw)

    assert data["ok"] is False
    assert data["code"] == "keychain_denied"
    assert needle in data["detail"]
    assert "command_timeout" not in raw
    assert value not in raw
    assert elapsed < 3.0


def test_a_cancelled_get_is_keychain_denied(keychain):
    seed_item(keychain)
    (keychain["state"] / "cancel-upper").touch()

    data = payload(secrets.secret_control_tool("get", name="alpha", confirm=True))

    assert data["code"] == "keychain_denied"
    assert "User canceled" in data["detail"]
    assert "value" not in data


def test_a_cancelled_delete_is_keychain_denied(keychain):
    seed_item(keychain)
    (keychain["state"] / "cancel-upper").touch()

    data = payload(secrets.secret_control_tool("delete", name="alpha", confirm=True))

    assert data["code"] == "keychain_denied"
    assert "User canceled" in data["detail"]


def test_cancellation_detail_keeps_the_reason_and_scrubs_the_value(keychain):
    (keychain["state"] / "cancel-echo").touch()
    value = "sup3r-secret-value"

    raw = secrets.secret_control_tool("set", name="alpha", value=value, confirm=True)
    data = json.loads(raw)

    assert data["code"] == "keychain_denied"
    assert "User canceled" in data["detail"]
    assert value not in raw
    assert "***" in data["detail"]


def test_a_genuine_hang_is_still_command_timeout(keychain, monkeypatch):
    monkeypatch.setattr(secrets, "COMMAND_TIMEOUT", 0.2)
    prepare_index(keychain, "empty")
    (keychain["state"] / "item-hang").touch()
    value = "sup3r-secret-value"

    started = time.monotonic()
    raw = secrets.secret_control_tool("set", name="alpha", value=value, confirm=True)
    elapsed = time.monotonic() - started
    data = json.loads(raw)

    assert data["code"] == "command_timeout"
    assert value not in raw
    assert elapsed < 3.0
    assert commands(keychain) == [
        "list-keychains",
        "show-keychain-info",
        "add-generic-password",
        # The item call timed out, so the preflight ran again to decide whether
        # the Keychain itself is broken; it is healthy, hence command_timeout.
        "list-keychains",
        "show-keychain-info",
    ]


def test_a_timed_out_set_leaves_no_argv_with_the_value_in_the_exception_chain(keychain, monkeypatch):
    monkeypatch.setattr(secrets, "COMMAND_TIMEOUT", 0.2)
    (keychain["state"] / "item-hang").touch()
    value = "sup3r-secret-value"

    with pytest.raises(secrets.ops.OpsError) as info:
        secrets._set_secret("alpha", value, True)

    node: BaseException | None = info.value
    chain: list[BaseException] = []
    while node is not None and node not in chain:
        chain.append(node)
        node = node.__cause__ or node.__context__

    assert info.value.code == "command_timeout"
    assert info.value.__cause__ is None
    assert not any(isinstance(item, subprocess.TimeoutExpired) for item in chain)
    assert all(value not in repr(item) for item in chain)


# ── values never reach logs, metadata or envelopes ─────────────────────────


def test_the_value_never_reaches_logs_the_index_or_an_envelope(keychain, caplog):
    caplog.set_level(logging.DEBUG)
    value = "sk-live-0123456789"

    written = secrets.secret_control_tool("set", name="alpha", value=value, confirm=True)
    index_text = keychain["index"].read_text(encoding="utf-8")
    listed = secrets.secret_control_tool("list")
    deleted = secrets.secret_control_tool("delete", name="alpha", confirm=True)

    assert payload(written)["ok"] is True
    assert payload(listed)["ok"] is True
    assert payload(deleted)["ok"] is True
    assert value not in caplog.text
    assert value not in written
    assert value not in listed
    assert value not in index_text
    assert "value" not in payload(written)
    assert all("value" not in item for item in payload(listed)["items"])


def test_a_generic_failure_scrubs_an_echoed_value(keychain, monkeypatch):
    original = secrets.ops.run_command

    def routed(argv, **kwargs):
        if list(argv)[1:2] == ["add-generic-password"]:
            return subprocess.CompletedProcess(
                argv, 1, stdout="", stderr="security: bad input sk-live-0123456789"
            )
        return original(argv, **kwargs)

    monkeypatch.setattr(secrets.ops, "run_command", routed)

    raw = secrets.secret_control_tool(
        "set", name="alpha", value="sk-live-0123456789", confirm=True
    )
    data = json.loads(raw)

    assert data["ok"] is False
    assert data["code"] == "keychain_error"
    assert "sk-live-0123456789" not in raw
    assert "***" in data["detail"]
