"""docker_control: parsing, coding, consent and registration (0.1.6.13).

Every test substitutes a real fake ``docker`` executable on PATH, so the tool's
own ``shutil.which`` lookup, argv construction and subprocess calls are
exercised; only the approval gateway is stubbed.
"""

from __future__ import annotations

import json
import os
import shlex

import pytest

from tools import prism_ops_docker as docker
from tools.registry import registry
from tools.tool_search_catalog import build_catalog, search_catalog
from toolsets import resolve_toolset

WEB_ID = "a" * 64
DB_ID = "b" * 64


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
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    # No /usr/local/bin: a real Docker install must not leak into the test.
    monkeypatch.setenv("PATH", os.pathsep.join([str(bin_dir), "/bin", "/usr/bin"]))
    return bin_dir


def write_binary(bin_dir, name: str, body: str):
    path = bin_dir / name
    path.write_text("#!/bin/sh\n" + body, encoding="utf-8")
    path.chmod(0o755)
    return path


def docker_script(log, state) -> str:
    return f"""
LOG={shlex.quote(str(log))}
STATE={shlex.quote(str(state))}
printf '%s\\n' "$*" >> "$LOG"
cmd="$1"
shift
case "$cmd" in
  ps)
    if [ -f "$STATE/daemon-down" ]; then
      printf '%s\\n' "Cannot connect to the Docker daemon at unix:///var/run/docker.sock. Is the docker daemon running?" >&2
      exit 1
    fi
    cat "$STATE/ps.jsonl"
    ;;
  images)
    cat "$STATE/images.jsonl"
    ;;
  info)
    if [ -f "$STATE/daemon-down" ]; then
      printf '%s\\n' "Cannot connect to the Docker daemon at unix:///var/run/docker.sock. Is the docker daemon running?" >&2
      exit 1
    fi
    cat "$STATE/info.json"
    ;;
  inspect)
    target="$3"
    if [ ! -f "$STATE/$target.id" ]; then
      printf 'Error: No such object: %s\\n' "$target" >&2
      exit 1
    fi
    printf '%s|%s\\n' "$(cat "$STATE/$target.id")" "$(cat "$STATE/$target.state")"
    ;;
  logs)
    target="$3"
    if [ ! -f "$STATE/$target.id" ]; then
      printf 'Error: No such container: %s\\n' "$target" >&2
      exit 1
    fi
    printf 'line one\\nline two\\n'
    printf 'warn: container says hi\\n' >&2
    ;;
  start|stop|restart)
    target="$1"
    if [ ! -f "$STATE/$target.id" ]; then
      printf 'Error response from daemon: No such container: %s\\n' "$target" >&2
      exit 1
    fi
    if [ "$cmd" = "stop" ]; then
      printf '%s' '{{"Status":"exited","Running":false,"Paused":false,"Restarting":false,"ExitCode":0}}' > "$STATE/$target.state"
    else
      printf '%s' '{{"Status":"running","Running":true,"Paused":false,"Restarting":false,"ExitCode":0}}' > "$STATE/$target.state"
    fi
    printf '%s\\n' "$target"
    ;;
  *)
    printf 'fake docker: unsupported %s\\n' "$cmd" >&2
    exit 2
    ;;
esac
"""


@pytest.fixture
def docker_bin(fake_bin, tmp_path):
    state = tmp_path / "docker-state"
    state.mkdir()
    log = tmp_path / "docker.log"
    write_binary(fake_bin, "docker", docker_script(log, state))
    (state / "ps.jsonl").write_text(
        "\n".join(
            [
                json.dumps(
                    {
                        "ID": WEB_ID,
                        "Image": "nginx:latest",
                        "Command": "nginx -g 'daemon off;'",
                        "CreatedAt": "2026-11-01 10:00:00 +0300 MSK",
                        "RunningFor": "2 hours ago",
                        "Ports": "0.0.0.0:8080->80/tcp",
                        "Status": "Up 2 hours",
                        "State": "running",
                        "Names": "web",
                    }
                ),
                json.dumps(
                    {
                        "ID": DB_ID,
                        "Image": "postgres:16",
                        "Command": "postgres",
                        "CreatedAt": "2026-11-01 09:00:00 +0300 MSK",
                        "RunningFor": "3 hours ago",
                        "Ports": "",
                        "Status": "Exited (0) 3 hours ago",
                        "State": "exited",
                        "Names": "db",
                    }
                ),
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    (state / "images.jsonl").write_text(
        "\n".join(
            [
                json.dumps(
                    {
                        "Repository": "nginx",
                        "Tag": "latest",
                        "ID": "sha256:" + "c" * 64,
                        "CreatedSince": "2 weeks ago",
                        "Size": "187MB",
                    }
                ),
                json.dumps(
                    {
                        "Repository": "postgres",
                        "Tag": "16",
                        "ID": "sha256:" + "d" * 64,
                        "CreatedSince": "3 weeks ago",
                        "Size": "432MB",
                    }
                ),
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    (state / "info.json").write_text(
        json.dumps(
            {
                "ServerVersion": "27.1.1",
                "OperatingSystem": "Docker Desktop",
                "Architecture": "aarch64",
                "Driver": "overlayfs",
                "NCPU": 8,
                "MemTotal": 8589934592,
                "Containers": 2,
                "ContainersRunning": 1,
                "ContainersPaused": 0,
                "ContainersStopped": 1,
                "Images": 5,
            }
        ),
        encoding="utf-8",
    )
    running = json.dumps(
        {"Status": "running", "Running": True, "Paused": False, "Restarting": False, "ExitCode": 0}
    )
    exited = json.dumps(
        {"Status": "exited", "Running": False, "Paused": False, "Restarting": False, "ExitCode": 0}
    )
    (state / "web.id").write_text(WEB_ID, encoding="utf-8")
    (state / "web.state").write_text(running, encoding="utf-8")
    (state / "db.id").write_text(DB_ID, encoding="utf-8")
    (state / "db.state").write_text(exited, encoding="utf-8")
    return {"state": state, "log": log, "dir": fake_bin}


def lines(log) -> list[str]:
    if not log.exists():
        return []
    return [line for line in log.read_text(encoding="utf-8").splitlines() if line.strip()]


# ── containers and images ───────────────────────────────────────────────────


def test_list_parses_containers_and_marks_running(docker_bin):
    data = payload(docker.docker_control_tool("list", limit=10))

    assert data["ok"] is True
    assert data["action"] == "list"
    assert data["total"] == 2
    assert data["returned"] == 2
    assert data["truncated"] is False
    by_name = {item["name"]: item for item in data["items"]}
    assert by_name["web"]["id"] == WEB_ID[:12]
    assert by_name["web"]["running"] is True
    assert by_name["web"]["state"] == "running"
    assert by_name["web"]["ports"] == "0.0.0.0:8080->80/tcp"
    assert by_name["db"]["running"] is False
    assert by_name["db"]["status"].startswith("Exited")


def test_list_filters_by_name_or_image(docker_bin):
    data = payload(docker.docker_control_tool("list", filter_text="postgres", limit=10))

    assert data["filter"] == "postgres"
    assert [item["name"] for item in data["items"]] == ["db"]
    assert data["total"] == 1


def test_list_limit_is_bounded_and_reported(docker_bin):
    data = payload(docker.docker_control_tool("list", limit=1))

    assert data["returned"] == 1
    assert data["truncated"] is True


def test_list_rejects_an_invalid_limit(docker_bin):
    assert payload(docker.docker_control_tool("list", limit=0))["code"] == "field_invalid"
    assert payload(docker.docker_control_tool("list", limit=501))["code"] == "field_invalid"


def test_malformed_listing_is_not_reported_as_empty(docker_bin):
    (docker_bin["state"] / "ps.jsonl").write_text("this is not json\n", encoding="utf-8")

    data = payload(docker.docker_control_tool("list"))

    assert data["ok"] is False
    assert data["code"] == "docker_output_invalid"


def test_images_parse_and_filter(docker_bin):
    data = payload(docker.docker_control_tool("images", limit=10))

    assert data["ok"] is True
    assert data["action"] == "images"
    assert data["total"] == 2
    by_repo = {item["repository"]: item for item in data["items"]}
    assert by_repo["nginx"]["tag"] == "latest"
    assert by_repo["nginx"]["id"] == "c" * 12
    assert by_repo["nginx"]["dangling"] is False
    filtered = payload(docker.docker_control_tool("images", filter_text="postgres"))
    assert [item["repository"] for item in filtered["items"]] == ["postgres"]


# ── status, logs and unavailability ─────────────────────────────────────────


def test_status_reports_engine_and_counts(docker_bin):
    data = payload(docker.docker_control_tool("status"))

    assert data["ok"] is True
    assert data["engine"]["version"] == "27.1.1"
    assert data["engine"]["cpus"] == 8
    assert data["containers"] == {"total": 2, "running": 1, "paused": 0, "stopped": 1}
    assert data["images"] == 5


def test_status_reports_a_stopped_daemon(docker_bin):
    (docker_bin["state"] / "daemon-down").touch()

    data = payload(docker.docker_control_tool("status"))

    assert data["ok"] is False
    assert data["code"] == "docker_daemon_unavailable"
    assert "демон" in data["error"].lower()


def test_list_without_the_cli_is_docker_unavailable(monkeypatch):
    # Patch the lookup itself: a CI host may have a real docker in /usr/bin.
    monkeypatch.setattr(docker.shutil, "which", lambda _name: None)
    data = payload(docker.docker_control_tool("list"))

    assert data["ok"] is False
    assert data["code"] == "docker_unavailable"
    assert "Docker CLI" in data["error"]


def test_logs_returns_stdout_and_stderr(docker_bin):
    data = payload(docker.docker_control_tool("logs", container="web", tail=100))

    assert data["ok"] is True
    assert data["container"] == "web"
    assert data["tail"] == 100
    assert "line one" in data["stdout"] and "line two" in data["stdout"]
    assert "warn: container says hi" in data["stderr"]
    assert data["empty"] is False


@pytest.mark.parametrize("tail", [0, 2001, "10", True])
def test_logs_rejects_an_invalid_tail(docker_bin, tail):
    assert (
        payload(docker.docker_control_tool("logs", container="web", tail=tail))["code"]
        == "field_invalid"
    )


def test_logs_of_a_missing_container_is_coded(docker_bin):
    data = payload(docker.docker_control_tool("logs", container="ghost"))

    assert data["code"] == "container_not_found"
    assert "ghost" in data["error"]


# ── lifecycle and consent ───────────────────────────────────────────────────


def test_start_requires_explicit_confirmation(docker_bin):
    data = payload(docker.docker_control_tool("start", container="db"))

    assert data["code"] == "confirmation_required"
    assert not any(line.startswith("start db") for line in lines(docker_bin["log"]))
    assert json.loads((docker_bin["state"] / "db.state").read_text())["Running"] is False


def test_start_runs_after_consent_and_is_verified(docker_bin):
    data = payload(docker.docker_control_tool("start", container="db", confirm=True))

    assert data["ok"] is True, data
    assert data["action"] == "start"
    assert data["state_before"] == "exited"
    assert data["state_after"] == "running"
    assert data["running"] is True
    assert data["verified"] is True
    assert data["id"] == DB_ID[:12]
    assert any(line.startswith("start db") for line in lines(docker_bin["log"]))
    assert json.loads((docker_bin["state"] / "db.state").read_text())["Running"] is True


def test_stop_and_restart_report_the_resulting_state(docker_bin):
    stopped = payload(docker.docker_control_tool("stop", container="web", confirm=True))
    assert stopped["ok"] is True, stopped
    assert stopped["state_after"] == "exited"
    assert stopped["running"] is False

    restarted = payload(docker.docker_control_tool("restart", container="web", confirm=True))
    assert restarted["ok"] is True, restarted
    assert restarted["state_after"] == "running"
    assert restarted["running"] is True


def test_start_respects_an_approval_denial(docker_bin, monkeypatch):
    from tools import prism_ops_common as ops

    monkeypatch.setattr(ops, "request_ops_approval", lambda *a, **k: "Пользователь запретил действие")

    data = payload(docker.docker_control_tool("start", container="db", confirm=True))

    assert data["code"] == "approval_denied"
    assert not any(line.startswith("start db") for line in lines(docker_bin["log"]))
    assert json.loads((docker_bin["state"] / "db.state").read_text())["Running"] is False


def test_start_of_a_missing_container_fails_before_the_card(docker_bin, monkeypatch):
    from tools import prism_ops_common as ops

    calls: list[str] = []
    monkeypatch.setattr(ops, "request_ops_approval", lambda *a, **k: calls.append("asked") or None)

    data = payload(docker.docker_control_tool("start", container="ghost", confirm=True))

    assert data["code"] == "container_not_found"
    assert calls == []


def test_a_container_replaced_during_confirmation_is_not_touched(docker_bin, monkeypatch):
    from tools import prism_ops_common as ops

    def replace(*_args, **_kwargs):
        # A different workload now owns the approved name.
        (docker_bin["state"] / "db.id").write_text("e" * 64, encoding="utf-8")
        return None

    monkeypatch.setattr(ops, "request_ops_approval", replace)

    data = payload(docker.docker_control_tool("start", container="db", confirm=True))

    assert data["code"] == "container_replaced"
    assert not any(line.startswith("start db") for line in lines(docker_bin["log"]))


@pytest.mark.parametrize(
    ("container", "code"),
    [
        ("", "container_required"),
        (None, "container_required"),
        ("--help", "container_invalid"),
        ("-x", "container_invalid"),
        ("web; rm -rf /", "container_invalid"),
        ("a b", "container_invalid"),
        ("web/../db", "container_invalid"),
    ],
)
def test_container_identifiers_are_validated(docker_bin, container, code):
    assert payload(docker.docker_control_tool("start", container=container, confirm=True))["code"] == code


def test_unknown_action_is_a_coded_error(docker_bin):
    data = payload(docker.docker_control_tool("prune"))

    assert data["code"] == "docker_action_invalid"
    assert "prune" in data["error"]


# ── registration and discovery ──────────────────────────────────────────────


def test_registered_in_the_prism_system_toolset():
    entry = registry.get_entry("docker_control")
    assert entry is not None
    assert entry.toolset == "prism_system"
    assert "docker_control" in set(resolve_toolset("prism_system"))


def test_module_is_discovered_by_the_builtin_loader():
    from tools.registry import discover_builtin_tools

    assert "tools.prism_ops_docker" in discover_builtin_tools()


def test_schema_is_json_serializable_and_documents_the_consent_gate():
    schema = docker._SCHEMA
    assert schema["name"] == "docker_control"
    assert set(schema["parameters"]["properties"]) >= {"action", "container", "confirm"}
    assert "confirm=true" in schema["description"]
    assert "docker_unavailable" in schema["description"]
    json.dumps(schema)


@pytest.fixture(scope="module")
def catalog():
    return build_catalog(
        [
            {"type": "function", "function": docker._SCHEMA},
        ]
    )


@pytest.mark.parametrize(
    "query",
    [
        "докер контейнеры",
        "список контейнеров",
        "образы докера",
        "логи контейнера",
        "перезапусти контейнер",
        "docker status",
    ],
)
def test_searches_reach_docker_control(catalog, query):
    hits = [entry.name for entry in search_catalog(catalog, query, limit=5)]
    assert "docker_control" in hits, (query, hits)
