"""brew/uv/npm package tool: parsing, validation, dry-run and consent gates.

The tests substitute real fake binaries for brew, uv and npm on PATH: the tool's
``which`` lookup, argv construction, stdin dry-run and subprocess calls are all
exercised, while the approval gateway is the only mocked seam.
"""

from __future__ import annotations

import json
import os
import shlex

import pytest

from tools import prism_ops_packages as packages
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
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    # Keep the shell utilities the fake scripts call, but deliberately drop the
    # directories where real brew/uv/npm live so "missing manager" is testable.
    monkeypatch.setenv(
        "PATH", os.pathsep.join([str(bin_dir), "/bin", "/usr/bin"])
    )
    return bin_dir


def write_binary(bin_dir, name: str, body: str):
    path = bin_dir / name
    path.write_text("#!/bin/sh\n" + body, encoding="utf-8")
    path.chmod(0o755)
    return path


def brew_body(log, state) -> str:
    return f"""
LOG={shlex.quote(str(log))}
STATE={shlex.quote(str(state))}
printf '%s\\n' "brew $*" >> "$LOG"
if [ "$1" = "list" ] && [ "$2" = "--versions" ]; then
  if [ -n "$3" ]; then
    printf '%s\\n' "$3 9.9.9"
  else
    printf '%s\\n' 'jq 1.7.1' 'curl 8.4.0'
  fi
  exit 0
fi
if [ "$1" = "list" ] && [ "$2" = "--cask" ]; then
  printf '%s\\n' 'codexbar 0.44.0'
  exit 0
fi
if [ "$1" = "outdated" ]; then
  printf '%s\\n' '{{"formulae":[{{"name":"jq","installed_versions":["1.7.1"],"current_version":"1.8.0","pinned":false}}],"casks":[]}}'
  exit 0
fi
if [ "$1" = "install" ] && [ "$2" = "--dry-run" ]; then
  printf 'Would install %s\\n' "$3"
  exit 0
fi
if [ "$1" = "install" ]; then
  printf 'Installed %s\\n' "$2"
  exit 0
fi
exit 2
"""


def npm_body(log, state) -> str:
    return f"""
LOG={shlex.quote(str(log))}
STATE={shlex.quote(str(state))}
printf '%s\\n' "npm $*" >> "$LOG"
if [ "$1" = "ls" ]; then
  if [ -f "$STATE/left-pad" ]; then
    printf '%s\\n' '{{"dependencies":{{"npm":{{"version":"11.20.0"}},"left-pad":{{"version":"1.3.0"}}}}}}'
  else
    printf '%s\\n' '{{"dependencies":{{"npm":{{"version":"11.20.0"}}}}}}'
  fi
  exit 0
fi
if [ "$1" = "outdated" ]; then
  printf '%s\\n' '{{"npm":{{"current":"11.20.0","wanted":"11.21.0","latest":"11.21.0"}}}}'
  exit 1
fi
if [ "$1" = "install" ] && [ "$2" = "-g" ] && [ "$3" = "--dry-run" ]; then
  printf 'would add %s\\n' "$4"
  exit 0
fi
if [ "$1" = "install" ]; then
  package="${{4:-$3}}"
  : > "$STATE/$package"
  printf 'added %s\\n' "$package"
  exit 0
fi
exit 2
"""


def uv_body(log, state) -> str:
    return f"""
LOG={shlex.quote(str(log))}
STATE={shlex.quote(str(state))}
printf '%s\\n' "uv $*" >> "$LOG"
if [ "$1" = "tool" ] && [ "$2" = "list" ]; then
  if [ "$3" = "--outdated" ]; then
    printf '%s\\n' 'ruff v0.6.0 [latest: 0.7.0]'
  else
    printf '%s\\n' 'ruff v0.6.0' '- ruff'
  fi
  exit 0
fi
if [ "$1" = "pip" ] && [ "$2" = "compile" ]; then
  cat > "$STATE/uv-stdin.txt"
  printf '%s\\n' 'ruff==0.7.0'
  exit 0
fi
if [ "$1" = "tool" ] && [ "$2" = "install" ]; then
  printf 'Installed %s\\n' "$3"
  exit 0
fi
exit 2
"""


@pytest.fixture
def managers(fake_bin, tmp_path):
    log = tmp_path / "calls.log"
    state = tmp_path / "state"
    state.mkdir()
    write_binary(fake_bin, "brew", brew_body(log, state))
    write_binary(fake_bin, "npm", npm_body(log, state))
    write_binary(fake_bin, "uv", uv_body(log, state))
    return {"log": log, "state": state, "dir": fake_bin}


def calls(log) -> list[str]:
    if not log.exists():
        return []
    return [line for line in log.read_text(encoding="utf-8").splitlines() if line.strip()]


# ── list ─────────────────────────────────────────────────────────────────────


def test_list_all_reports_formulae_casks_npm_and_uv_tools(managers):
    data = payload(packages.package_control_tool("list", manager="all", limit=10))

    assert data["ok"] is True
    assert data["count"] == 5
    assert data["unavailable"] == []
    brew = data["managers"]["brew"]
    assert brew["casks_included"] is True
    assert {item["name"] for item in brew["packages"]} == {"jq", "curl", "codexbar"}
    assert {item["type"] for item in brew["packages"]} == {"formula", "cask"}
    assert data["managers"]["npm"]["packages"][0] == {
        "name": "npm",
        "version": "11.20.0",
        "versions": ["11.20.0"],
        "type": "npm-global",
    }
    assert data["managers"]["uv"]["packages"][0]["name"] == "ruff"
    assert all(item["manager"] for item in data["packages"])


def test_list_applies_the_limit_per_manager(managers):
    data = payload(packages.package_control_tool("list", manager="brew", limit=1))
    brew = data["managers"]["brew"]
    assert brew["count"] == 3
    assert brew["returned"] == 1
    assert brew["truncated"] is True


def test_list_of_one_manager_returns_a_flat_package_table(managers):
    data = payload(packages.package_control_tool("list", manager="npm"))
    assert data["ok"] is True
    assert data["count"] == 1
    assert data["packages"][0]["manager"] == "npm"


def test_newer_brew_listing_that_already_contains_casks_is_not_duplicated(fake_bin):
    write_binary(
        fake_bin,
        "brew",
        """
if [ "$1" = "list" ] && [ "$2" = "--versions" ]; then
  printf '%s\\n' 'jq 1.7.1' 'codexbar 0.44.0'
  exit 0
fi
if [ "$1" = "list" ] && [ "$2" = "--cask" ]; then
  printf '%s\\n' 'codexbar 0.44.0'
  exit 0
fi
exit 2
""",
    )
    data = payload(packages.package_control_tool("list", manager="brew"))
    assert data["count"] == 2
    by_name = {item["name"]: item for item in data["packages"]}
    assert by_name["codexbar"]["type"] == "cask"
    assert by_name["jq"]["type"] == "formula"


def test_missing_manager_does_not_hide_the_others(fake_bin, tmp_path):
    log = tmp_path / "calls.log"
    state = tmp_path / "state"
    state.mkdir()
    write_binary(fake_bin, "brew", brew_body(log, state))
    write_binary(fake_bin, "npm", npm_body(log, state))

    data = payload(packages.package_control_tool("list", manager="all"))
    assert data["ok"] is True
    assert [entry["manager"] for entry in data["unavailable"]] == ["uv"]
    assert data["unavailable"][0]["code"] == "package_manager_missing"
    assert data["managers"]["uv"]["ok"] is False


def test_all_managers_missing_is_a_coded_error(fake_bin):
    data = payload(packages.package_control_tool("list", manager="all"))
    assert data["ok"] is False
    assert data["code"] == "package_manager_missing"


def test_single_missing_manager_is_a_coded_error(fake_bin):
    data = payload(packages.package_control_tool("list", manager="brew"))
    assert data["code"] == "package_manager_missing"
    assert "brew" in data["error"]


# ── outdated ─────────────────────────────────────────────────────────────────


def test_outdated_reads_brew_json(managers):
    data = payload(packages.package_control_tool("outdated", manager="brew"))
    item = data["packages"][0]
    assert item["name"] == "jq"
    assert item["installed"] == ["1.7.1"]
    assert item["current"] == "1.8.0"
    assert item["type"] == "formula"


def test_outdated_accepts_npm_exit_code_one_and_latest_version(managers):
    data = payload(packages.package_control_tool("outdated", manager="npm"))
    assert data["ok"] is True
    assert data["packages"][0]["current"] == "11.21.0"
    assert data["packages"][0]["wanted"] == "11.21.0"


def test_outdated_parses_uv_latest_marker(managers):
    data = payload(packages.package_control_tool("outdated", manager="uv"))
    assert data["packages"][0] == {
        "name": "ruff",
        "installed": ["0.6.0"],
        "current": "0.7.0",
        "type": "uv-tool",
        "manager": "uv",
    }


def test_outdated_reports_a_failing_manager(fake_bin):
    write_binary(fake_bin, "brew", 'echo "index unavailable" >&2\nexit 1\n')
    data = payload(packages.package_control_tool("outdated", manager="brew"))
    assert data["code"] == "package_outdated_failed"
    assert "index unavailable" in data["detail"]


def test_uv_no_tools_installed_is_empty_not_a_bogus_package(fake_bin):
    write_binary(
        fake_bin,
        "uv",
        'if [ "$1" = "tool" ]; then printf "%s\\n" "No tools installed"; exit 0; fi\nexit 2\n',
    )
    listed = payload(packages.package_control_tool("list", manager="uv"))
    outdated = payload(packages.package_control_tool("outdated", manager="uv"))
    assert listed["count"] == 0 and listed["packages"] == []
    assert outdated["count"] == 0 and outdated["packages"] == []


# ── install: dry-run and consent ─────────────────────────────────────────────


def test_install_defaults_to_dry_run_and_never_installs(managers):
    data = payload(packages.package_control_tool("install", manager="brew", package="jq"))

    assert data["ok"] is True
    assert data["dry_run"] is True
    assert data["installed"] is False
    assert data["planned"] is True
    assert data["command"][-2:] == ["--dry-run", "jq"]
    log = calls(managers["log"])
    assert any("install --dry-run jq" in line for line in log)
    assert not any(line.endswith("install jq") for line in log)


def test_install_without_confirm_stops_after_the_dry_run(managers):
    data = payload(
        packages.package_control_tool(
            "install", manager="brew", package="jq", dry_run=False
        )
    )
    assert data["code"] == "confirmation_required"
    log = calls(managers["log"])
    assert any("install --dry-run jq" in line for line in log)
    assert not any(line.endswith("install jq") for line in log)


def test_install_with_confirm_runs_dry_run_then_install_and_verifies(managers):
    data = payload(
        packages.package_control_tool(
            "install", manager="brew", package="jq", dry_run=False, confirm=True
        )
    )

    assert data["ok"] is True
    assert data["installed"] is True
    assert data["verified"] is True
    log = calls(managers["log"])
    assert log.index("brew install --dry-run jq") < log.index("brew install jq")


def test_npm_install_is_verified_through_the_global_tree(managers):
    data = payload(
        packages.package_control_tool(
            "install", manager="npm", package="left-pad", dry_run=False, confirm=True
        )
    )
    assert data["installed"] is True
    assert data["verified"] is True
    assert (managers["state"] / "left-pad").exists()


def test_uv_dry_run_resolves_through_stdin_without_installing(managers):
    data = payload(
        packages.package_control_tool("install", manager="uv", package="ruff==0.7.0")
    )
    assert data["dry_run"] is True
    assert data["plan"] == "ruff==0.7.0"
    assert (managers["state"] / "uv-stdin.txt").read_text(encoding="utf-8") == "ruff==0.7.0\n"
    assert not any("tool install" in line for line in calls(managers["log"]))


def test_failed_dry_run_aborts_before_the_confirmation_card(managers, monkeypatch):
    write_binary(
        managers["dir"],
        "brew",
        "printf '%s\\n' \"brew $*\" >> \"$LOG\"\necho 'cannot resolve' >&2\nexit 1\n",
    )
    # The replacement script has no LOG variable; give it one via the environment.
    monkeypatch.setenv("LOG", str(managers["log"]))

    data = payload(
        packages.package_control_tool(
            "install", manager="brew", package="jq", dry_run=False, confirm=True
        )
    )
    assert data["code"] == "package_dry_run_failed"
    assert "cannot resolve" in data["detail"]
    assert not any(line.endswith("install jq") for line in calls(managers["log"]))


def test_approval_denial_blocks_the_install(managers, monkeypatch):
    from tools import prism_ops_common as ops

    monkeypatch.setattr(
        ops, "request_ops_approval", lambda *a, **k: "Пользователь запретил действие"
    )
    data = payload(
        packages.package_control_tool(
            "install", manager="brew", package="jq", dry_run=False, confirm=True
        )
    )
    assert data["code"] == "approval_denied"
    assert not any(line.endswith("install jq") for line in calls(managers["log"]))


@pytest.mark.parametrize(
    "package",
    ["--force", "jq; rm -rf /", "$(whoami)", "a b", "../../etc/passwd", ""],
)
def test_invalid_package_names_are_refused(managers, package):
    data = payload(packages.package_control_tool("install", manager="brew", package=package))
    assert data["code"] in {"package_name_invalid", "package_name_required"}
    assert calls(managers["log"]) == []


def test_install_requires_exactly_one_manager(managers):
    data = payload(packages.package_control_tool("install", package="jq", manager="all"))
    assert data["code"] == "package_manager_required"
    assert calls(managers["log"]) == []


def test_unknown_manager_is_typed(managers):
    data = payload(packages.package_control_tool("list", manager="pip"))
    assert data["code"] == "package_manager_invalid"


def test_unknown_action_is_typed(managers):
    data = payload(packages.package_control_tool("upgrade", manager="brew"))
    assert data["code"] == "package_action_invalid"
    assert "install" in data["error"]


def test_timeout_during_install_says_it_may_be_partial(managers, monkeypatch):
    write_binary(
        managers["dir"],
        "brew",
        "if [ \"$1\" = \"install\" ] && [ \"$2\" = \"--dry-run\" ]; then echo plan; exit 0; fi\n"
        "sleep 5\n",
    )
    monkeypatch.setattr(packages, "_INSTALL_TIMEOUT", 0.2)

    data = payload(
        packages.package_control_tool(
            "install", manager="brew", package="jq", dry_run=False, confirm=True
        )
    )
    assert data["code"] == "package_install_timeout"
    assert "проверьте" in data["error"].lower()


# ── registration, toolset and tool_search ────────────────────────────────────


class TestRegistration:
    def test_tool_is_registered_in_prism_system(self):
        entry = registry.get_entry("package_control")
        assert entry is not None
        assert entry.toolset == "prism_system"
        assert entry.schema["name"] == "package_control"
        assert "dry_run" in entry.schema["parameters"]["properties"]
        assert "confirm=true" in entry.schema["description"]

    def test_module_is_auto_discovered(self):
        from tools.registry import discover_builtin_tools

        assert "tools.prism_ops_packages" in set(discover_builtin_tools())

    def test_toolset_resolves_package_control(self):
        assert "package_control" in set(resolve_toolset("prism_system"))

    def test_schema_is_closed_with_action_enum(self):
        definition = next(
            item["function"]
            for item in registry.get_definitions({"package_control"})
        )
        params = definition["parameters"]
        assert params["properties"]["action"]["enum"] == ["list", "outdated", "install"]
        assert params["properties"]["manager"]["enum"] == ["brew", "uv", "npm", "all"]
        assert params["properties"]["dry_run"]["default"] is True
        assert params["additionalProperties"] is False


@pytest.fixture(scope="module")
def catalog():
    from tools.registry import discover_builtin_tools

    discover_builtin_tools()
    names = set(registry.get_all_tool_names())
    names.update({"package_control", "service_control", "process_control"})
    return build_catalog(registry.get_definitions(names))


class TestToolSearchDiscovery:
    @pytest.mark.parametrize(
        "query",
        [
            "обновления пакетов",
            "установленные пакеты",
            "проверить обновления brew",
            "установить пакет npm",
            "outdated packages",
        ],
    )
    def test_queries_reach_package_control(self, catalog, query):
        hits = [entry.name for entry in search_catalog(catalog, query, limit=5)]
        assert hits, f"query {query!r} returned nothing"
        assert hits[0] == "package_control", hits
