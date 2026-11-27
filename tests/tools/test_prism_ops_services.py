"""launchd user-service tool: parsing, domain confinement, protection and consent.

Every test substitutes a real fake ``launchctl`` executable on PATH, so the
tool's own ``shutil.which`` lookup, argv construction and subprocess call are all
exercised — nothing inside the module is mocked except the approval gateway.
"""

from __future__ import annotations

import json
import os
import shlex

import pytest

from tools import prism_ops_services as services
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


@pytest.fixture
def fake_bin(tmp_path, monkeypatch):
    """A PATH whose first entry is a directory for fake manager binaries."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    monkeypatch.setenv("PATH", os.pathsep.join([str(bin_dir), os.environ.get("PATH", "")]))
    return bin_dir


def write_binary(bin_dir, name: str, body: str):
    path = bin_dir / name
    path.write_text("#!/bin/sh\n" + body, encoding="utf-8")
    path.chmod(0o755)
    return path


def launchctl_script(log, state) -> str:
    """A fake launchctl with a real list table, print output and state changes."""
    return f"""
LOG={shlex.quote(str(log))}
STATE={shlex.quote(str(state))}
printf '%s\\n' "$*" >> "$LOG"
if [ "$1" = "list" ]; then
  printf '%s\\t%s\\t%s\\n' PID Status Label
  printf '%s\\t%s\\t%s\\n' 450 0 com.example.agent
  printf '%s\\t%s\\t%s\\n' - 0 com.apple.Finder
  printf '%s\\t%s\\t%s\\n' - 78 com.example.dead
  exit 0
fi
if [ "$1" = "print" ]; then
  case "$2" in
    gui/*/*) label="${{2##*/}}" ;;
    *) printf '%s\\n' "gui/domain = {{" "type = login" "}}"; exit 0 ;;
  esac
  if [ "$label" = "com.example.dead" ]; then
    printf '%s\\n' "state = not running" "path = /Users/test/Library/LaunchAgents/$label.plist" \
      "last exit code = 78" "runs = 3"
    exit 0
  fi
  if [ -f "$STATE/$label" ]; then
    printf '%s\\n' "state = running" "pid = 450" "path = /Users/test/Library/LaunchAgents/$label.plist" \
      "program = /usr/bin/true" "last exit code = 0" "runs = 7"
    exit 0
  fi
  if [ "$label" = "com.example.agent" ] || [ "$label" = "com.example.idle" ]; then
    printf '%s\\n' "state = not running" "path = /Users/test/Library/LaunchAgents/$label.plist" \
      "last exit code = 0" "runs = 0"
    exit 0
  fi
  printf '%s\\n' "Could not find service \\"$label\\" in domain for user gui: 502"
  exit 0
fi
if [ "$1" = "kickstart" ]; then
  label="${{2##*/}}"
  : > "$STATE/$label"
  exit 0
fi
if [ "$1" = "kill" ]; then
  label="${{3##*/}}"
  rm -f "$STATE/$label"
  exit 0
fi
exit 2
"""


@pytest.fixture
def launchctl(fake_bin, tmp_path):
    log = tmp_path / "launchctl.log"
    state = tmp_path / "state"
    state.mkdir()
    (state / "com.example.agent").touch()
    write_binary(fake_bin, "launchctl", launchctl_script(log, state))
    return {"log": log, "state": state, "dir": fake_bin}


def lines(log) -> list[str]:
    if not log.exists():
        return []
    return [line for line in log.read_text(encoding="utf-8").splitlines() if line.strip()]


# ── list ─────────────────────────────────────────────────────────────────────


def test_list_parses_pid_status_and_marks_protected(launchctl):
    data = payload(services.service_control_tool("list", limit=10))

    assert data["ok"] is True
    assert data["domain"] == f"gui/{os.getuid()}"
    assert data["total"] == 3
    assert data["returned"] == 3
    items = {item["label"]: item for item in data["items"]}
    assert items["com.example.agent"] == {
        "label": "com.example.agent",
        "pid": 450,
        "running": True,
        # A running job has no exit status: `launchctl list` prints 0 there for
        # "running", and `launchctl print` says "(never exited)". Both views now
        # report null so they cannot contradict each other.
        "last_exit_status": None,
        "protected": False,
    }
    assert items["com.example.dead"]["pid"] is None
    assert items["com.example.dead"]["last_exit_status"] == 78
    assert items["com.apple.Finder"]["protected"] is True


def test_list_sorts_running_first_and_applies_limit(launchctl):
    data = payload(services.service_control_tool("list", limit=1))

    assert data["total"] == 3
    assert data["returned"] == 1
    assert data["truncated"] is True
    assert data["items"][0]["label"] == "com.example.agent"


def test_list_filters_by_substring_and_can_hide_protected(launchctl):
    data = payload(
        services.service_control_tool("list", filter_text="EXAMPLE", include_protected=False)
    )
    assert [item["label"] for item in data["items"]] == [
        "com.example.agent",
        "com.example.dead",
    ]
    assert data["filter"] == "EXAMPLE"


def test_list_rejects_an_out_of_range_limit(launchctl):
    assert payload(services.service_control_tool("list", limit=0))["code"] == "field_invalid"


def test_list_reports_a_failing_launchctl(fake_bin):
    write_binary(fake_bin, "launchctl", 'echo "boom" >&2\nexit 1\n')
    data = payload(services.service_control_tool("list"))
    assert data["code"] == "service_list_failed"
    assert "boom" in data["detail"]


def test_missing_launchctl_is_typed_and_does_not_run_anything(tmp_path, monkeypatch):
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))

    data = payload(services.service_control_tool("list"))
    assert data["code"] == "launchctl_missing"
    assert "launchctl" in data["error"]


# ── info ─────────────────────────────────────────────────────────────────────


def test_info_parses_state_pid_and_plist(launchctl):
    data = payload(services.service_control_tool("info", label="com.example.agent"))

    assert data["ok"] is True
    assert data["protected"] is False
    assert data["info"]["state"] == "running"
    assert data["info"]["running"] is True
    assert data["info"]["pid"] == 450
    assert data["info"]["program"] == "/usr/bin/true"
    assert data["info"]["plist_path"].endswith("com.example.agent.plist")
    assert data["info"]["last_exit_code"] == 0
    assert data["info"]["runs"] == 7
    # The raw dump is opt-in: a plain info call must not spend context on it.
    assert "raw" not in data
    assert "truncated" not in data


BIG_PRINT = """gui/501/com.example.agent = {
\tactive count = 1
\tpath = /Users/test/Library/LaunchAgents/com.example.agent.plist
\ttype = LaunchAgent
\tstate = running
\tprogram = /Applications/Test.app/Contents/MacOS/Test
\tpid = 450
\truns = 12
\tlast exit code = 0

\tinherited environment = {
\t\tSSH_AUTH_SOCK => /var/run/com.apple.launchd.abc/Listeners
\t}

\tdefault environment = {
\t\tPATH => /usr/bin:/bin:/usr/sbin:/sbin
\t}

\tenvironment = {
\t\tPATH => /Applications/Prism Agent 0.1.7.5.app/Contents/Resources/PrismRuntime/Python/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin
\t\tHERMES_HOME => /Users/test/Library/Application Support/Prism Agent/Private Beta/Runtime
\t\tHERMES_SESSION_ID => 20261116_202955_cec47b
\t\tTERMINAL_ENV => local
\t\tTERMINAL_TIMEOUT => 180
\t\tCOMMANDCODE_API_KEY => user_4pAdgEWiF4cH7jhkstqy1XtLxGb3bSX53xGFRPpfLtrrz4nTQa1Q91Hy1GArnf7dsUk7DVttJz4BvYjGhuzicxMu
\t\tHERMES_DASHBOARD_SESSION_TOKEN => D0CF08DB-9209-408A-877A-A79B363589D72B0D56AE
\t\tAWS_SECRET_ACCESS_KEY => wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY
\t\tDB_PASSWORD => hunter2
\t}

\tAPI_TOKEN = tok_live_9f8e7d
\tSESSION_SECRET => ses_secret_value
\tkeyboard = qwerty

\tendpoints = {
\t\t"com.example.agent" = {
\t\t\tport = 0x118633
\t\t\tactive = 0
\t\t}
\t}
}
"""


def print_only(bin_dir, text: str):
    """A launchctl whose ``print`` returns one fixed block and whose domain check succeeds."""
    return write_binary(
        bin_dir,
        "launchctl",
        "if [ \"$1\" = \"print\" ]; then\n"
        f"  cat <<'EOF'\n{text}EOF\n"
        "  exit 0\n"
        "fi\n"
        "exit 2\n",
    )


def test_info_without_include_raw_has_no_raw_and_is_under_one_kilobyte(fake_bin):
    print_only(fake_bin, BIG_PRINT)

    result = services.service_control_tool("info", label="com.example.agent")
    data = payload(result)

    assert data["ok"] is True
    assert "raw" not in data
    assert "truncated" not in data
    assert data["info"] == {
        "state": "running",
        "running": True,
        "pid": 450,
        "program": "/Applications/Test.app/Contents/MacOS/Test",
        "plist_path": "/Users/test/Library/LaunchAgents/com.example.agent.plist",
        "keep_alive": None,
        "last_exit_code": 0,
        "runs": 12,
    }
    assert len(result.encode("utf-8")) < 1024, len(result.encode("utf-8"))


def test_info_include_raw_drops_environment_and_masks_secrets(fake_bin):
    print_only(fake_bin, BIG_PRINT)

    result = services.service_control_tool(
        "info", label="com.example.agent", include_raw=True
    )
    data = payload(result)

    assert data["ok"] is True
    assert data["truncated"] is False
    raw = data["raw"]
    # Structure survives.
    assert "state = running" in raw
    assert "last exit code = 0" in raw
    assert "port = 0x118633" in raw
    assert "окружение скрыто" in raw
    # No environment junk from any of the three environment blocks.
    assert "PATH =>" not in raw
    assert "SSH_AUTH_SOCK" not in raw
    assert "HERMES_" not in raw
    assert "TERMINAL_" not in raw
    assert "COMMANDCODE_API_KEY" not in raw
    assert "AWS_SECRET_ACCESS_KEY" not in raw
    assert "20261116_202955_cec47b" not in raw
    assert "user_4pAdgEWiF4cH7" not in raw
    assert "D0CF08DB-9209-408A" not in raw
    assert "wJalrXUtnFEMI" not in raw
    assert "hunter2" not in raw
    # Secret-looking values outside the environment are masked, names stay.
    assert "API_TOKEN = ***" in raw
    assert "SESSION_SECRET => ***" in raw
    assert "tok_live_9f8e7d" not in raw
    assert "ses_secret_value" not in raw
    # ...without eating ordinary keys that merely contain "key".
    assert "keyboard = qwerty" in raw
    # Even opt-in, the answer is far smaller than the original dump.
    assert len(result.encode("utf-8")) < 4096, len(result.encode("utf-8"))


def test_handler_forwards_include_raw(fake_bin):
    print_only(fake_bin, BIG_PRINT)
    entry = registry.get_entry("service_control")
    assert entry is not None

    without = payload(entry.handler({"action": "info", "label": "com.example.agent"}))
    assert "raw" not in without

    with_raw = payload(
        entry.handler({"action": "info", "label": "com.example.agent", "include_raw": True})
    )
    assert "raw" in with_raw
    assert "PATH =>" not in with_raw["raw"]


def test_info_for_a_missing_service_is_typed_even_though_launchctl_exits_zero(launchctl):
    data = payload(services.service_control_tool("info", label="com.example.ghost"))
    assert data["code"] == "service_not_found"
    assert data["uid"] == os.getuid()


def test_an_unavailable_gui_domain_is_distinguished_from_a_missing_service(fake_bin):
    write_binary(
        fake_bin,
        "launchctl",
        'echo "Could not find domain for user gui: 502" >&2\nexit 1\n',
    )
    data = payload(services.service_control_tool("info", label="com.example.agent"))
    assert data["code"] == "service_domain_unavailable"
    assert "gui/" in data["error"]


def test_info_requires_a_label(launchctl):
    assert payload(services.service_control_tool("info"))["code"] == "service_label_required"


@pytest.mark.parametrize(
    "label",
    [
        "com.example/evil",
        "../system/com.apple.Finder",
        "-com.example",
        "com example",
        "a\tb",
        "com.example..evil",
    ],
)
def test_label_cannot_escape_the_domain(launchctl, label):
    data = payload(services.service_control_tool("info", label=label))
    assert data["code"] == "service_label_invalid"
    assert lines(launchctl["log"]) == []


# ── start / stop consent ─────────────────────────────────────────────────────


def test_start_requires_confirm_before_any_change(launchctl):
    data = payload(services.service_control_tool("start", label="com.example.idle"))
    assert data["code"] == "confirmation_required"
    assert "confirm=true" in data["error"]
    # The read-only existence check may run, but nothing may be started.
    assert not any("kickstart" in line for line in lines(launchctl["log"]))
    assert not (launchctl["state"] / "com.example.idle").exists()


def test_start_runs_kickstart_in_the_user_domain_and_verifies(launchctl):
    data = payload(
        services.service_control_tool("start", label="com.example.idle", confirm=True)
    )

    assert data["ok"] is True
    assert data["started"] is True
    assert data["state_before"] == "not running"
    assert data["state_after"] == "running"
    assert data["pid"] == 450
    command = f"kickstart gui/{os.getuid()}/com.example.idle"
    assert command in lines(launchctl["log"])
    assert (launchctl["state"] / "com.example.idle").exists()


def test_start_of_a_running_service_is_a_reported_no_op(launchctl):
    data = payload(
        services.service_control_tool("start", label="com.example.agent", confirm=True)
    )
    assert data["ok"] is True
    assert data["started"] is False
    assert data["already_running"] is True
    assert not any("kickstart" in line for line in lines(launchctl["log"]))


def test_stop_sends_sigterm_and_verifies(launchctl):
    (launchctl["state"] / "com.example.agent").touch()
    data = payload(
        services.service_control_tool("stop", label="com.example.agent", confirm=True)
    )

    assert data["ok"] is True
    assert data["stopped"] is True
    assert data["state_after"] == "not running"
    assert f"kill SIGTERM gui/{os.getuid()}/com.example.agent" in lines(launchctl["log"])


def test_stop_of_a_stopped_service_is_a_reported_no_op(launchctl):
    data = payload(
        services.service_control_tool("stop", label="com.example.dead", confirm=True)
    )
    assert data["ok"] is True
    assert data["stopped"] is False
    assert data["already_stopped"] is True
    assert not any(line.startswith("kill ") for line in lines(launchctl["log"]))


def test_approval_denial_stops_before_launchctl(launchctl, monkeypatch):
    from tools import prism_ops_common as ops

    monkeypatch.setattr(
        ops,
        "request_ops_approval",
        lambda *a, **k: "Пользователь запретил выполнение действия",
    )
    data = payload(
        services.service_control_tool("start", label="com.example.idle", confirm=True)
    )
    assert data["code"] == "approval_denied"
    assert not any("kickstart" in line for line in lines(launchctl["log"]))


@pytest.mark.parametrize(
    "label",
    [
        "com.apple.Finder",
        "com.apple.controlcenter",
        "system.agent",
        "com.prism.agent",
        "ai.hermes.gateway",
        "application.com.apple.Notes.123.456",
    ],
)
def test_protected_services_are_refused_before_consent(launchctl, label):
    data = payload(services.service_control_tool("stop", label=label, confirm=True))
    assert data["code"] in {"service_label_invalid", "service_system_protected"}
    assert not any("kill " in line for line in lines(launchctl["log"]))


def test_unknown_service_is_refused_before_the_confirmation_card(launchctl, monkeypatch):
    calls = []
    from tools import prism_ops_common as ops

    monkeypatch.setattr(ops, "request_ops_approval", lambda *a, **k: calls.append(a) or None)

    data = payload(
        services.service_control_tool("start", label="com.example.ghost", confirm=True)
    )
    assert data["code"] == "service_not_found"
    assert calls == []


def test_timeout_is_reported_in_russian(launchctl, monkeypatch):
    write_binary(launchctl["dir"], "launchctl", "sleep 5\n")
    monkeypatch.setattr(services, "COMMAND_TIMEOUT", 0.2)

    data = payload(services.service_control_tool("list"))
    assert data["code"] == "command_timeout"
    assert "с" in data["error"]


def test_unknown_action_is_typed(launchctl):
    data = payload(services.service_control_tool("restart", label="com.example.agent"))
    assert data["code"] == "service_action_invalid"
    assert "list" in data["error"]


# ── registration, toolset and tool_search ────────────────────────────────────


class TestRegistration:
    def test_tool_is_registered_in_prism_system(self):
        entry = registry.get_entry("service_control")
        assert entry is not None
        assert entry.toolset == "prism_system"
        assert entry.schema["name"] == "service_control"
        assert "confirm=true" in entry.schema["description"]

    def test_module_is_auto_discovered(self):
        from tools.registry import discover_builtin_tools

        assert "tools.prism_ops_services" in set(discover_builtin_tools())

    def test_toolset_resolves_service_control(self):
        assert "service_control" in set(resolve_toolset("prism_system"))

    def test_schema_is_closed_with_action_enum(self):
        definition = next(
            item["function"]
            for item in registry.get_definitions({"service_control"})
        )
        params = definition["parameters"]
        assert params["properties"]["action"]["enum"] == ["list", "info", "start", "stop"]
        assert params["properties"]["include_raw"] == {
            "type": "boolean",
            "default": False,
            "description": (
                "info: also return the raw launchctl print text. Environment blocks are "
                "removed and secret-looking values (KEY/TOKEN/SECRET/PASSWORD) are masked."
            ),
        }
        assert params["additionalProperties"] is False
        assert params["required"] == ["action"]


@pytest.fixture(scope="module")
def catalog():
    from tools.registry import discover_builtin_tools

    discover_builtin_tools()
    names = set(registry.get_all_tool_names())
    names.update({"service_control", "package_control", "process_control"})
    return build_catalog(registry.get_definitions(names))


class TestToolSearchDiscovery:
    @pytest.mark.parametrize(
        "query",
        [
            "службы launchd",
            "список сервисов",
            "запущенные демоны",
            "автозапуск агент",
            "launchd services",
        ],
    )
    def test_queries_reach_service_control(self, catalog, query):
        hits = [entry.name for entry in search_catalog(catalog, query, limit=5)]
        assert hits, f"query {query!r} returned nothing"
        assert hits[0] == "service_control", hits
