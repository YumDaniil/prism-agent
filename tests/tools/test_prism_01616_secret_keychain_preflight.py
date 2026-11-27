"""secret_control preflight hardening (0.1.6.16).

The live regression this file pins down: ``secret_control set`` returned
``command_timeout`` twice (30 s each) while ``security list-keychains`` failed
with ``SecKeychainCopySearchList: invalid`` in Terminal; ``list`` answered
``total: 0``; and a modal ``SecurityAgent`` window was left waiting.  In other
words the old probe accepted an answer that was not proof of a usable Keychain,
and a timeout was reported even when the Keychain was provably broken.

The contract enforced here:

* ``list-keychains`` must exit 0, keep stderr empty, print only paths, and name
  a login Keychain;
* ``security show-keychain-info <login>`` must confirm that Keychain is
  readable;
* an empty list, any error text on stdout/stderr (even with exit 0), a missing
  login Keychain, or a failing ``show-keychain-info`` is ``keychain_denied``;
* a stuck ``SecurityAgent`` is ``keychain_dialog_pending`` with a hint to close
  the dialog;
* after any ``command_timeout`` the preflight runs again: a bad probe replaces
  the timeout with ``keychain_denied`` (or ``keychain_dialog_pending``) and
  keeps its detail.

A real fake ``security`` executable is placed on PATH (and, for the process
test, a fake ``ps``); only the approval gateway is stubbed.
"""

from __future__ import annotations

import json
import os
import shlex
import time
from pathlib import Path

import pytest

from tools import prism_ops_secrets as secrets

# Captured before the autouse fixture replaces the attribute.
_ORIGINAL_AGENT_PROBE = secrets._security_agent_processes


def payload(result: str) -> dict:
    value = json.loads(result)
    assert isinstance(value, dict)
    return value


@pytest.fixture(autouse=True)
def isolate(monkeypatch):
    from tools import prism_ops_common as ops

    monkeypatch.setattr(ops, "request_ops_approval", lambda *a, **k: None)
    # Tests that care about SecurityAgent opt back into the real probes.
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
printf '%s\n' "$cmd" >> "$LOG"

if [ "$cmd" = "list-keychains" ]; then
  COUNT_FILE="$STATE/list-count"
  COUNT=0
  if [ -f "$COUNT_FILE" ]; then COUNT=$(cat "$COUNT_FILE"); fi
  COUNT=$((COUNT + 1))
  printf '%s' "$COUNT" > "$COUNT_FILE"
  if [ -f "$STATE/probe-hang" ]; then exec sleep 5; fi
  if [ -f "$STATE/probe-fail-second" ] && [ "$COUNT" -ge 2 ]; then
    printf '%s\n' "security: SecKeychainCopySearchList: invalid." >&2
    exit 1
  fi
  if [ -f "$STATE/probe-empty" ]; then exit 0; fi
  if [ -f "$STATE/probe-stdout-error" ]; then
    printf '%s\n' "security: SecKeychainCopySearchList: invalid."
    exit 0
  fi
  if [ -f "$STATE/probe-stderr-ok" ]; then
    printf '    "/Users/test/Library/Keychains/login.keychain-db"\n'
    printf '%s\n' "security: SecKeychainCopySearchList: invalid." >&2
    exit 0
  fi
  if [ -f "$STATE/probe-mixed-error" ]; then
    printf '    "/Users/test/Library/Keychains/login.keychain-db"\n'
    printf '%s\n' "security: SecKeychainCopySearchList: invalid."
    exit 0
  fi
  if [ -f "$STATE/probe-system-only" ]; then
    printf '    "/Library/Keychains/System.keychain"\n'
    exit 0
  fi
  printf '    "/Users/test/Library/Keychains/login.keychain-db"\n'
  printf '    "/Library/Keychains/System.keychain"\n'
  exit 0
fi

if [ "$cmd" = "show-keychain-info" ]; then
  if [ -f "$STATE/info-hang" ]; then exec sleep 5; fi
  if [ -f "$STATE/info-rc1" ]; then
    printf '%s\n' "security: SecKeychainCopySettings: The specified item could not be found." >&2
    exit 1
  fi
  if [ -f "$STATE/info-empty" ]; then exit 0; fi
  if [ -f "$STATE/info-stderr" ]; then
    printf 'Keychain "/Users/test/Library/Keychains/login.keychain-db" no-timeout\n'
    printf '%s\n' "security: warning: keychain state is stale." >&2
    exit 0
  fi
  if [ -f "$STATE/info-junk" ]; then
    printf '%s\n' "this is not keychain information"
    exit 0
  fi
  if [ -f "$STATE/info-wrong-path" ]; then
    printf 'Keychain "/Library/Keychains/System.keychain" no-timeout\n'
    exit 0
  fi
  if [ -f "$STATE/info-cancel" ]; then
    printf '%s\n' "security: SecKeychainCopySettings /Users/test/Library/Keychains/login.keychain-db: User canceled the operation." >&2
    exit 128
  fi
  if [ -f "$STATE/info-stdout" ]; then
    printf 'Keychain "/Users/test/Library/Keychains/login.keychain-db" no-timeout\n'
    exit 0
  fi
  # macOS 26+ prints the answer to stderr; that is the normal channel.
  printf 'Keychain "/Users/test/Library/Keychains/login.keychain-db" no-timeout\n' >&2
  exit 0
fi

if [ -f "$STATE/item-hang" ]; then exec sleep 5; fi

case "$cmd" in
  add-generic-password)
    printf '%s' "$value" > "$STATE/item-$svc"
    printf '%s\n' "password has been added to keychain."
    ;;
  find-generic-password)
    if [ ! -f "$STATE/item-$svc" ]; then
      printf '%s\n' "security: SecKeychainSearchCopyNext: The specified item could not be found in the keychain." >&2
      exit 44
    fi
    if [ "$wants_value" = "1" ]; then
      cat "$STATE/item-$svc"
      printf '\n'
    else
      printf 'keychain: "test"\nclass: "genp"\n    "acct"<blob>="%s"\n    "svce"<blob>="%s"\n' "$acct" "$svc"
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
    return (
        template.replace("@LOG@", shlex.quote(str(log)))
        .replace("@STATE@", shlex.quote(str(state)))
    )


def commands(keychain) -> list[str]:
    log: Path = keychain["log"]
    if not log.exists():
        return []
    return log.read_text(encoding="utf-8").splitlines()


def seed_item(keychain, name: str = "alpha", value: str = "value-alpha") -> None:
    (keychain["state"] / f"item-{secrets._service_for(name)}").write_text(value, encoding="utf-8")


# ── constants and helpers ───────────────────────────────────────────────────


def test_preflight_constants():
    assert secrets.KEYCHAIN_PROBE_TIMEOUT == 3.0
    assert secrets.COMMAND_TIMEOUT == 30.0
    assert 0 < secrets.READ_TIMEOUT < secrets.COMMAND_TIMEOUT
    assert secrets.SECURITY_AGENT_MIN_AGE == 5.0
    assert secrets.PROCESS_PROBE_TIMEOUT < secrets.KEYCHAIN_PROBE_TIMEOUT


@pytest.mark.parametrize(
    ("text", "seconds"),
    [
        ("00:10", 10),
        ("01:02:03", 3723),
        ("1-03:02:26", 97346),
        ("junk", None),
        ("", None),
        ("1:2:3:4", None),
    ],
)
def test_parse_elapsed(text, seconds):
    assert secrets._parse_elapsed(text) == seconds


def test_security_agent_probe_parses_ps_and_ignores_young_processes(keychain, monkeypatch):
    monkeypatch.setattr(secrets, "_security_agent_processes", _ORIGINAL_AGENT_PROBE)
    ps = keychain["dir"] / "ps"
    ps.write_text(
        "#!/bin/sh\n"
        "cat <<'EOF'\n"
        "  111 00:03 /System/Library/CoreServices/SecurityAgent.app/Contents/MacOS/SecurityAgent\n"
        "  222 00:10 /System/Library/CoreServices/SecurityAgent.app/Contents/MacOS/SecurityAgent\n"
        "  333 1-03:02:26 /usr/libexec/not-security\n"
        "  444 2-00:00:01 /System/Library/CoreServices/SecurityAgent.app/Contents/MacOS/SecurityAgent\n"
        "EOF\n",
        encoding="utf-8",
    )
    ps.chmod(0o755)

    assert secrets._security_agent_processes() == [(222, 10), (444, 172801)]


def test_security_agent_probe_is_best_effort(keychain, monkeypatch):
    monkeypatch.setattr(secrets, "_security_agent_processes", _ORIGINAL_AGENT_PROBE)

    def boom(*_args, **_kwargs):
        raise secrets.ops.OpsError("command_timeout", seconds=2)

    monkeypatch.setattr(secrets.ops, "run_command", boom)

    assert secrets._security_agent_processes() == []


def test_dialog_pending_message_names_the_dialog_and_the_process():
    error = secrets._MESSAGES["keychain_dialog_pending"]
    assert "SecurityAgent" in error
    assert "поверх" in error and "Закройте" in error
    assert "Всегда разрешать" in error and "Разрешить" in error
    assert "Отменить" in error


# ── list-keychains: every half-broken answer is a denial ───────────────────


@pytest.mark.parametrize(
    ("state", "needle"),
    [
        ("probe-empty", "пустой список"),
        ("probe-stdout-error", "SecKeychainCopySearchList"),
        ("probe-stderr-ok", "SecKeychainCopySearchList"),
        ("probe-mixed-error", "SecKeychainCopySearchList"),
        ("probe-system-only", "login.keychain-db"),
    ],
)
def test_a_clean_search_list_with_a_login_keychain_is_required(keychain, state, needle):
    (keychain["state"] / state).touch()

    data = payload(secrets.secret_control_tool("list"))

    assert data["ok"] is False
    assert data["code"] == "keychain_denied"
    assert needle in data["detail"]
    assert "total" not in data and "items" not in data
    # The probe stopped at list-keychains: no show-keychain-info nor item call.
    assert commands(keychain) == ["list-keychains"]


def test_a_stderr_warning_with_rc0_never_reaches_show_keychain_info(keychain):
    (keychain["state"] / "probe-stderr-ok").touch()

    data = payload(secrets.secret_control_tool("list"))

    assert data["code"] == "keychain_denied"
    assert commands(keychain) == ["list-keychains"]


# ── show-keychain-info: the login Keychain must be readable ─────────────────


@pytest.mark.parametrize(
    ("state", "needle"),
    [
        ("info-rc1", "код 1"),
        ("info-empty", "пустой ответ"),
        ("info-stderr", "keychain state is stale"),
        ("info-junk", "неожиданный ответ"),
        ("info-wrong-path", "не содержит путь"),
        ("info-cancel", "User canceled"),
    ],
)
def test_show_keychain_info_failures_are_keychain_denied(keychain, state, needle):
    (keychain["state"] / state).touch()

    started = time.monotonic()
    data = payload(secrets.secret_control_tool("list"))
    elapsed = time.monotonic() - started

    assert data["ok"] is False
    assert data["code"] == "keychain_denied"
    assert needle in data["detail"]
    assert "total" not in data
    assert commands(keychain) == ["list-keychains", "show-keychain-info"]
    assert elapsed < 3.0


def test_a_missing_value_is_never_read_when_show_keychain_info_fails(keychain):
    seed_item(keychain)
    (keychain["state"] / "info-rc1").touch()

    data = payload(secrets.secret_control_tool("get", name="alpha", confirm=True))

    assert data["code"] == "keychain_denied"
    assert "value" not in data
    assert "value-alpha" not in json.dumps(data, ensure_ascii=False)
    assert commands(keychain) == ["list-keychains", "show-keychain-info"]


def test_show_keychain_info_receives_the_login_path_with_the_probe_deadline(monkeypatch):
    calls: list[tuple[list[str], float]] = []

    def fake(argv, *, timeout=None, **kwargs):
        import subprocess

        argv = list(argv)
        calls.append((argv, timeout))
        if argv[1] == "list-keychains":
            return subprocess.CompletedProcess(
                argv,
                0,
                stdout='    "/Users/test/Library/Keychains/login.keychain-db"\n'
                '    "/Library/Keychains/System.keychain"\n',
                stderr="",
            )
        if argv[1] == "show-keychain-info":
            return subprocess.CompletedProcess(
                argv,
                0,
                stdout="",
                stderr='Keychain "/Users/test/Library/Keychains/login.keychain-db" no-timeout\n',
            )
        raise AssertionError(argv)

    monkeypatch.setattr(
        secrets.shutil,
        "which",
        lambda name: "/usr/bin/security" if name == "security" else None,
    )
    monkeypatch.setattr(secrets.ops, "run_command", fake)

    assert secrets._ensure_keychain() == [
        "/Users/test/Library/Keychains/login.keychain-db",
        "/Library/Keychains/System.keychain",
    ]
    assert calls[1][0][1:] == [
        "show-keychain-info",
        "/Users/test/Library/Keychains/login.keychain-db",
    ]
    assert calls[1][1] == secrets.KEYCHAIN_PROBE_TIMEOUT


def test_show_keychain_info_answer_on_either_stream_is_accepted(keychain):
    # Live macOS 26+: the answer goes to stderr; older releases use stdout.
    for state in (None, "info-stdout"):
        log = keychain["log"]
        if log.exists():
            log.unlink()
        if state:
            (keychain["state"] / state).touch()

        data = payload(secrets.secret_control_tool("list"))

        assert data["ok"] is True, (state, data)
        assert commands(keychain) == ["list-keychains", "show-keychain-info"]
        if state:
            (keychain["state"] / state).unlink()


def test_show_keychain_info_timeout_is_denied_not_a_timeout(keychain, monkeypatch):
    # 0.5 s is long enough for the healthy list-keychains call on a busy host,
    # while the fake show-keychain-info sleeps 5 s.
    monkeypatch.setattr(secrets, "KEYCHAIN_PROBE_TIMEOUT", 0.5)
    (keychain["state"] / "info-hang").touch()

    started = time.monotonic()
    data = payload(secrets.secret_control_tool("list"))
    elapsed = time.monotonic() - started

    assert data["code"] == "keychain_denied"
    assert "show-keychain-info" in data["detail"]
    assert "не ответила" in data["detail"]
    assert elapsed < 2.0


def test_probe_timeout_with_a_stuck_agent_is_dialog_pending(keychain, monkeypatch):
    monkeypatch.setattr(secrets, "KEYCHAIN_PROBE_TIMEOUT", 0.5)
    # No visible window was caught, but the modal agent is still resident: the
    # timeout is its symptom, not a healthy-but-slow Keychain.
    monkeypatch.setattr(secrets, "_security_agent_processes", lambda: [(4242, 41)])
    (keychain["state"] / "probe-hang").touch()

    started = time.monotonic()
    data = payload(secrets.secret_control_tool("list"))
    elapsed = time.monotonic() - started

    assert data["code"] == "keychain_dialog_pending"
    assert "4242" in data["detail"]
    assert "Закройте" in data["error"]
    assert elapsed < 2.0


def test_a_stuck_agent_blocks_before_any_security_call(keychain, monkeypatch):
    monkeypatch.setattr(
        secrets,
        "_security_agent_dialogs",
        lambda: [{"owner": "SecurityAgent", "number": 42, "pid": 777, "layer": 1000}],
    )

    data = payload(secrets.secret_control_tool("set", name="alpha", value="v", confirm=True))

    assert data["ok"] is False
    assert data["code"] == "keychain_dialog_pending"
    assert "777" in data["detail"]
    assert "окно #42" in data["detail"]
    assert "Закройте" in data["error"]
    assert commands(keychain) == []


def test_a_healthy_preflight_lists_then_checks_the_login_keychain(keychain):
    data = payload(secrets.secret_control_tool("list"))

    assert data["ok"] is True and data["total"] == 0
    assert commands(keychain) == ["list-keychains", "show-keychain-info"]
    assert secrets._ensure_keychain() == [
        "/Users/test/Library/Keychains/login.keychain-db",
        "/Library/Keychains/System.keychain",
    ]


@pytest.mark.parametrize(
    ("action", "arguments"),
    [
        ("list", {}),
        ("set", {"name": "alpha", "value": "sup3r-secret-value", "confirm": True}),
        ("get", {"name": "alpha", "confirm": True}),
        ("delete", {"name": "alpha", "confirm": True}),
    ],
)
def test_every_action_stops_on_a_bad_preflight(keychain, monkeypatch, action, arguments):
    from tools import prism_ops_common as ops

    approvals: list = []
    monkeypatch.setattr(ops, "request_ops_approval", lambda *a, **k: approvals.append(a))
    seed_item(keychain)
    (keychain["state"] / "probe-stdout-error").touch()

    raw = secrets.secret_control_tool(action, **arguments)

    data = payload(raw)
    assert data["code"] == "keychain_denied"
    assert "sup3r-secret-value" not in raw and "value-alpha" not in raw
    assert approvals == []
    assert commands(keychain) == ["list-keychains"]


# ── a timeout is re-checked against the preflight ───────────────────────────


def test_item_timeout_with_a_broken_preflight_becomes_keychain_denied(keychain, monkeypatch):
    monkeypatch.setattr(secrets, "COMMAND_TIMEOUT", 0.2)
    (keychain["state"] / "item-hang").touch()
    (keychain["state"] / "probe-fail-second").touch()
    value = "sup3r-secret-value"

    started = time.monotonic()
    raw = secrets.secret_control_tool("set", name="alpha", value=value, confirm=True)
    elapsed = time.monotonic() - started
    data = json.loads(raw)

    assert data["ok"] is False
    assert data["code"] == "keychain_denied"
    assert "проверка связки ключей не прошла" in data["detail"]
    assert "SecKeychainCopySearchList" in data["detail"]
    assert "0.2" in data["detail"]
    assert value not in raw
    assert elapsed < 3.0
    assert commands(keychain) == [
        "list-keychains",
        "show-keychain-info",
        "add-generic-password",
        "list-keychains",
    ]


def test_item_timeout_with_a_stuck_agent_becomes_dialog_pending(keychain, monkeypatch):
    monkeypatch.setattr(secrets, "COMMAND_TIMEOUT", 0.2)
    (keychain["state"] / "item-hang").touch()
    # The window probe missed it (hidden Space), but the resident modal agent
    # is enough to explain the timeout.
    monkeypatch.setattr(secrets, "_security_agent_processes", lambda: [(555, 35)])

    data = payload(secrets.secret_control_tool("set", name="alpha", value="v", confirm=True))

    assert data["code"] == "keychain_dialog_pending"
    assert "555" in data["detail"]
    assert "Закройте" in data["error"]


def test_item_timeout_with_a_healthy_preflight_stays_command_timeout(keychain, monkeypatch):
    monkeypatch.setattr(secrets, "COMMAND_TIMEOUT", 0.2)
    (keychain["state"] / "item-hang").touch()

    data = payload(secrets.secret_control_tool("get", name="alpha", confirm=True))

    assert data["code"] == "command_timeout"
    assert commands(keychain) == [
        "list-keychains",
        "show-keychain-info",
        "find-generic-password",
        "list-keychains",
        "show-keychain-info",
    ]


def test_item_timeout_with_a_vanished_cli_is_security_unavailable(keychain, monkeypatch):
    monkeypatch.setattr(secrets, "COMMAND_TIMEOUT", 0.2)
    (keychain["state"] / "item-hang").touch()
    original_which = secrets.shutil.which
    calls = {"count": 0}

    def which(name):
        if name == "security":
            calls["count"] += 1
            # initial preflight + the item call resolve; the re-probe does not.
            if calls["count"] > 2:
                return None
        return original_which(name)

    monkeypatch.setattr(secrets.shutil, "which", which)

    data = payload(secrets.secret_control_tool("set", name="alpha", value="v", confirm=True))

    assert data["code"] == "security_unavailable"


def test_the_timeout_denial_chain_never_carries_the_value(keychain, monkeypatch):
    monkeypatch.setattr(secrets, "COMMAND_TIMEOUT", 0.2)
    (keychain["state"] / "item-hang").touch()
    (keychain["state"] / "probe-fail-second").touch()
    value = "sup3r-secret-value"

    with pytest.raises(secrets.ops.OpsError) as info:
        secrets._set_secret("alpha", value, True)

    node = info.value
    chain = []
    while node is not None and node not in chain:
        chain.append(node)
        node = node.__cause__ or node.__context__

    assert info.value.code == "keychain_denied"
    assert info.value.__cause__ is None
    assert all(value not in repr(item) for item in chain)
