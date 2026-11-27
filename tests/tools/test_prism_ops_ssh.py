"""ssh_control: config parsing, argv hardening, confirmation gates and coded failures.

Every test replaces the real ``ssh`` executable with a small script in tmp_path,
so no network connection is ever made; the script records the exact argv it was
given and returns a scripted stdout/stderr/exit code.
"""

from __future__ import annotations

import json
import shlex
from pathlib import Path

import pytest

from tools import prism_ops_ssh as ssh


def payload(result: str) -> dict:
    value = json.loads(result)
    assert isinstance(value, dict)
    return value


@pytest.fixture
def config(tmp_path, monkeypatch):
    path = tmp_path / "ssh_config"
    path.write_text(
        "# personal hosts\n"
        "Host web-1 db-1\n"
        "    HostName 10.0.0.10\n"
        "    User deploy\n"
        "    Port 2222\n"
        "    IdentityFile ~/.ssh/id_web\n"
        "\n"
        "Host *.internal\n"
        "    User admin\n"
        "\n"
        "Host bastion\n"
        "    HostName bastion.example.com\n"
        "\n"
        "Host *\n"
        "    ServerAliveInterval 30\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(ssh, "_config_path", lambda: path)
    return path


def fake_ssh(
    tmp_path: Path,
    *,
    stdout: str = "",
    stderr: str = "",
    exit_code: int = 0,
    sleep: float = 0.0,
    name: str = "ssh",
) -> tuple[Path, Path]:
    binary = tmp_path / name
    log = tmp_path / f"{name}.argv"
    lines = [
        "#!/bin/sh",
        f": > {shlex.quote(str(log))}",
        'for arg in "$@"; do',
        f"  printf '%s\\n' \"$arg\" >> {shlex.quote(str(log))}",
        "done",
    ]
    if sleep:
        lines.append(f"sleep {sleep}")
    if stdout:
        lines.append(f"printf '%s' {shlex.quote(stdout)}")
    if stderr:
        lines.append(f"printf '%s' {shlex.quote(stderr)} >&2")
    lines.append(f"exit {exit_code}")
    binary.write_text("\n".join(lines) + "\n", encoding="utf-8")
    binary.chmod(0o755)
    return binary, log


def argv_of(log: Path) -> list[str]:
    return log.read_text(encoding="utf-8").splitlines() if log.exists() else []


def run(monkeypatch, binary: Path | tuple[Path, Path], **kwargs) -> dict:
    path = binary[0] if isinstance(binary, tuple) else binary
    monkeypatch.setattr(ssh, "_ssh_binary", lambda: str(path))
    return payload(ssh.ssh_control_tool("run", **kwargs))


@pytest.fixture
def no_approval(monkeypatch):
    def forbid(*_args, **_kwargs):
        pytest.fail("a read-only SSH call must not ask for approval")

    monkeypatch.setattr(ssh.ops, "request_ops_approval", forbid)


@pytest.fixture
def approve(monkeypatch):
    calls: list[dict] = []

    def fake(tool_name, arguments, *, subject=None, description=None):
        calls.append({"tool": tool_name, "arguments": dict(arguments), "subject": subject})
        return None

    monkeypatch.setattr(ssh.ops, "request_ops_approval", fake)
    return calls


# ---------------------------------------------------------------------------
# registration and schema
# ---------------------------------------------------------------------------


def test_ssh_is_registered_in_the_always_available_system_toolset():
    from tools.registry import registry
    from toolsets import resolve_toolset

    entry = registry.get_entry("ssh_control")
    assert entry is not None
    assert entry.toolset == "prism_system"
    assert "ssh_control" in set(resolve_toolset("prism_system"))


def test_schema_is_closed_and_documents_the_safety_contract():
    parameters = ssh._SCHEMA["parameters"]
    assert parameters["required"] == ["action"]
    assert parameters["additionalProperties"] is False
    assert parameters["properties"]["action"]["enum"] == ["list", "run"]
    assert parameters["properties"]["timeout"]["maximum"] == ssh.MAX_TIMEOUT
    assert parameters["properties"]["confirm"]["default"] is False
    description = ssh._SCHEMA["description"].lower()
    assert "batchmode=yes" in description
    assert "stricthostkeychecking=yes" in description
    assert "known" in description  # known_hosts requirement is stated
    assert "password" in description


def test_password_and_batch_mode_options_are_always_in_the_argv(config, tmp_path, monkeypatch):
    binary, log = fake_ssh(tmp_path, stdout="ok\n")
    data = run(monkeypatch, binary, host="web-1", command="uptime")

    assert data["ok"] is True, data
    argv = argv_of(log)
    assert argv[-2:] == ["web-1", "uptime"]
    joined = " ".join(argv)
    assert "BatchMode=yes" in joined
    assert "StrictHostKeyChecking=yes" in joined
    assert "PasswordAuthentication=no" in joined
    assert "KbdInteractiveAuthentication=no" in joined
    assert "-T" in argv
    assert data["returncode"] == 0
    assert data["read_only"] is True
    assert data["confirmed"] is False


# ---------------------------------------------------------------------------
# list
# ---------------------------------------------------------------------------


def test_list_reads_aliases_and_settings_from_the_config(config):
    data = payload(ssh.ssh_control_tool("list"))

    assert data["ok"] is True
    assert data["config_exists"] is True
    aliases = {row["alias"]: row for row in data["hosts"]}
    assert set(aliases) == {"web-1", "db-1", "*.internal", "bastion", "*"}
    assert aliases["web-1"]["hostname"] == "10.0.0.10"
    assert aliases["web-1"]["user"] == "deploy"
    assert aliases["web-1"]["port"] == 2222
    assert aliases["web-1"]["identity_file"] == "~/.ssh/id_web"
    assert aliases["web-1"]["selectable"] is True
    assert aliases["*.internal"]["selectable"] is False
    assert aliases["*"]["selectable"] is False
    assert data["total"] == 5


def test_list_filter_is_case_insensitive(config):
    data = payload(ssh.ssh_control_tool("list", filter_text="WEB"))

    assert [row["alias"] for row in data["hosts"]] == ["web-1"]


def test_list_without_a_config_reports_an_empty_set(tmp_path, monkeypatch):
    missing = tmp_path / "no-such-config"
    monkeypatch.setattr(ssh, "_config_path", lambda: missing)

    data = payload(ssh.ssh_control_tool("list"))

    assert data["ok"] is True
    assert data["config_exists"] is False
    assert data["hosts"] == []
    assert data["total"] == 0


def test_list_follows_an_include(tmp_path, monkeypatch):
    main = tmp_path / "config"
    extra = tmp_path / "config.d"
    extra.mkdir()
    (extra / "work").write_text("Host staging\n    HostName staging.example.com\n", encoding="utf-8")
    main.write_text("Include config.d/*\n\nHost local\n    HostName 127.0.0.1\n", encoding="utf-8")
    monkeypatch.setattr(ssh, "_config_path", lambda: main)

    data = payload(ssh.ssh_control_tool("list"))

    aliases = {row["alias"]: row for row in data["hosts"]}
    assert {"local", "staging"} <= set(aliases)
    assert aliases["staging"]["hostname"] == "staging.example.com"


# ---------------------------------------------------------------------------
# host and command validation
# ---------------------------------------------------------------------------


def test_unknown_host_is_refused_before_ssh_runs(config, tmp_path, monkeypatch):
    binary, log = fake_ssh(tmp_path)
    data = run(monkeypatch, binary, host="nope", command="ls")

    assert data["code"] == "host_not_found"
    assert "web-1" in data["error"] and "nope" in data["error"]
    assert argv_of(log) == []


def test_wildcard_alias_cannot_be_targeted(config, tmp_path, monkeypatch):
    binary, log = fake_ssh(tmp_path)
    data = run(monkeypatch, binary, host="*.internal", command="ls")

    assert data["code"] == "ssh_host_wildcard"
    assert argv_of(log) == []


@pytest.mark.parametrize("host", ["user@example.com", "-oProxyCommand=evil", "two words", ""])
def test_host_must_be_a_bare_alias(config, tmp_path, monkeypatch, host):
    binary, log = fake_ssh(tmp_path)
    data = run(monkeypatch, binary, host=host, command="ls")

    assert data["code"] in {"ssh_host_invalid", "ssh_host_required"}
    assert argv_of(log) == []


def test_empty_command_is_refused(config, tmp_path, monkeypatch):
    binary, log = fake_ssh(tmp_path)
    data = run(monkeypatch, binary, host="web-1", command="   ")

    assert data["code"] == "ssh_command_required"
    assert argv_of(log) == []


def test_overlong_command_is_refused(config, tmp_path, monkeypatch):
    binary, log = fake_ssh(tmp_path)
    data = run(monkeypatch, binary, host="web-1", command="x" * (ssh.MAX_COMMAND_CHARS + 1))

    assert data["code"] == "ssh_command_too_long"
    assert argv_of(log) == []


@pytest.mark.parametrize(
    "command",
    [
        "echo password=hunter2",
        "echo passwd=hunter2",
        "mysql --password hunter2",
        "sshpass -p hunter2 ssh host uptime",
        "SSHPASS=hunter2 ssh host uptime",
        "PGPASSWORD=hunter2 psql -h db",
        "mysql -udeploy -phunter2 app",
    ],
)
def test_passwords_in_arguments_are_refused(config, tmp_path, monkeypatch, command):
    binary, log = fake_ssh(tmp_path)
    data = run(monkeypatch, binary, host="web-1", command=command)

    assert data["code"] == "ssh_password_in_arguments"
    assert "ssh-agent" in data["error"]
    assert argv_of(log) == []


@pytest.mark.parametrize("value", [0, 601, "10", True])
def test_invalid_timeout_is_refused(config, tmp_path, monkeypatch, value):
    binary, log = fake_ssh(tmp_path)
    data = run(monkeypatch, binary, host="web-1", command="uptime", timeout=value)

    assert data["code"] == "ssh_timeout_invalid"
    assert argv_of(log) == []


# ---------------------------------------------------------------------------
# read-only vs mutating
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "command",
    [
        "uptime",
        "df -h /",
        "ls -la /var/log",
        "systemctl status nginx",
        "docker ps",
        "git log --oneline -5",
        "date -u",
        "env",
        "grep -c error /var/log/syslog",
    ],
)
def test_read_only_commands_run_without_confirmation(config, tmp_path, monkeypatch, no_approval, command):
    binary, log = fake_ssh(tmp_path, stdout="ok\n")
    data = run(monkeypatch, binary, host="web-1", command=command)

    assert data["ok"] is True, data
    assert data["read_only"] is True
    assert data["confirmed"] is False
    assert argv_of(log)[-1] == command


@pytest.mark.parametrize(
    "command",
    [
        "systemctl restart nginx",
        "rm -rf /tmp/cache",
        "ls; rm -rf /tmp/cache",
        "ls && reboot",
        "echo ok > /etc/motd",
        "sudo ls",
        "env rm -rf /tmp/cache",
        "date 010100002030",
        "find . -delete",
        "journalctl --vacuum-size=1G",
        "git diff --output=/tmp/x",
    ],
)
def test_mutating_commands_require_confirmation(config, tmp_path, monkeypatch, command):
    binary, log = fake_ssh(tmp_path)
    data = run(monkeypatch, binary, host="web-1", command=command)

    assert data["code"] == "confirmation_required"
    assert argv_of(log) == []


def test_confirmed_mutating_command_runs_after_approval(config, tmp_path, monkeypatch, approve):
    binary, log = fake_ssh(tmp_path, stdout="restarted\n")
    data = run(
        monkeypatch,
        binary,
        host="web-1",
        command="systemctl restart nginx",
        confirm=True,
    )

    assert data["ok"] is True, data
    assert data["read_only"] is False
    assert data["confirmed"] is True
    assert data["classification"] == "mutating_subcommand"
    assert argv_of(log)[-1] == "systemctl restart nginx"
    assert len(approve) == 1
    assert approve[0]["tool"] == "ssh_control"
    assert approve[0]["arguments"]["host"] == "web-1"


def test_denied_approval_stops_the_command(config, tmp_path, monkeypatch):
    binary, log = fake_ssh(tmp_path)

    def deny(*_args, **_kwargs):
        return "BLOCKED: пользователь запретил действие"

    monkeypatch.setattr(ssh.ops, "request_ops_approval", deny)
    data = run(
        monkeypatch,
        binary,
        host="web-1",
        command="systemctl restart nginx",
        confirm=True,
    )

    assert data["code"] == "approval_denied"
    assert argv_of(log) == []


# ---------------------------------------------------------------------------
# transport failures
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("stderr", "code"),
    [
        ("deploy@10.0.0.10: Permission denied (publickey).\n", "auth_failed"),
        ("Received disconnect: Too many authentication failures\n", "auth_failed"),
        ("Host key verification failed.\n", "ssh_host_key_unverified"),
        ("ssh: Could not resolve hostname 10.0.0.10: Name or service not known\n", "ssh_host_unresolvable"),
        ("ssh: connect to host 10.0.0.10 port 2222: Connection refused\n", "ssh_connection_refused"),
    ],
)
def test_transport_failures_are_coded(config, tmp_path, monkeypatch, stderr, code):
    binary, _log = fake_ssh(tmp_path, stderr=stderr, exit_code=255)
    data = run(monkeypatch, binary, host="web-1", command="uptime")

    assert data["ok"] is False
    assert data["code"] == code
    assert "web-1" in data["error"]


def test_timeout_is_coded_and_bounded(config, tmp_path, monkeypatch):
    binary, _log = fake_ssh(tmp_path, sleep=5)
    data = run(monkeypatch, binary, host="web-1", command="uptime", timeout=1)

    assert data["code"] == "timeout"
    assert "1" in data["error"]


def test_missing_ssh_binary_is_coded(config, tmp_path, monkeypatch):
    monkeypatch.setattr(ssh.shutil, "which", lambda _name: None)
    monkeypatch.setattr(ssh, "_SSH_FALLBACKS", ())
    data = payload(ssh.ssh_control_tool("run", host="web-1", command="uptime"))

    assert data["code"] == "ssh_unavailable"


def test_remote_non_zero_exit_is_a_result_not_a_tool_failure(config, tmp_path, monkeypatch):
    binary, _log = fake_ssh(tmp_path, stdout="", stderr="boom\n", exit_code=3)
    data = run(monkeypatch, binary, host="web-1", command="grep -c x /missing")

    assert data["ok"] is True, data
    assert data["returncode"] == 3
    assert data["failed"] is True
    assert "boom" in data["stderr"]
    assert "результат" in data["note"]


def test_large_output_is_truncated(config, tmp_path, monkeypatch):
    binary, _log = fake_ssh(tmp_path, stdout="line\n" * 500)
    data = run(monkeypatch, binary, host="web-1", command="cat /var/log/system.log")

    assert data["ok"] is True
    assert data["stdout_truncated"] is True
    assert len(data["stdout"].splitlines()) == ssh.MAX_OUTPUT_LINES


def test_command_is_passed_as_one_argument(config, tmp_path, monkeypatch):
    binary, log = fake_ssh(tmp_path, stdout="ok\n")
    command = "grep -E error /var/log/system.log"
    run(monkeypatch, binary, host="web-1", command=command)

    argv = argv_of(log)
    assert argv.count(command) == 1
    assert argv[-1] == command


# ---------------------------------------------------------------------------
# tool_search
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("ssh", "ssh_control"),
        ("список ssh хостов", "ssh_control"),
        ("выполнить команду на сервере", "ssh_control"),
        ("подключиться к серверу", "ssh_control"),
        ("команда по ssh", "ssh_control"),
        ("удалённый сервер команда", "ssh_control"),
        ("ssh run command timeout", "ssh_control"),
    ],
)
def test_russian_and_english_queries_find_the_ssh_tool(query, expected):
    from tools.registry import registry
    from tools.tool_search_catalog import build_catalog, search_catalog

    names = [
        "git", "system_snapshot", "process_control", "port_control",
        "service_control", "package_control", "backup_control", "ssh_control",
        "archive_write",
    ]
    catalog = build_catalog(registry.get_definitions(set(names)))
    hits = [entry.name for entry in search_catalog(catalog, query, limit=5)]
    assert hits and hits[0] == expected, (query, hits)
