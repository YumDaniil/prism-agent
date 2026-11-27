"""0.1.7.16: execute_code under Prism starts in the home folder, not the app's "/" cwd."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest

import tools.code_execution_tool as cet


@pytest.fixture(autouse=True)
def _fresh_kernel_registry():
    from tools.code_kernel import shutdown_all_kernels

    shutdown_all_kernels()
    yield
    shutdown_all_kernels()


@pytest.fixture(autouse=True)
def _force_local_terminal(monkeypatch):
    monkeypatch.setenv("TERMINAL_ENV", "local")


def test_default_prism_cwd_is_home(monkeypatch):
    monkeypatch.delenv("TERMINAL_CWD", raising=False)

    assert cet._resolve_prism_child_cwd("01616-default") == str(Path.home())


def test_disk_root_terminal_cwd_falls_through_to_home(monkeypatch):
    """Prism's default workspace "/" means whole-disk access, not a working folder."""
    monkeypatch.setenv("TERMINAL_CWD", "/")

    assert cet._resolve_prism_child_cwd("01616-root") == str(Path.home())


def test_recorded_session_cd_still_wins(monkeypatch, tmp_path):
    from tools.terminal_tool import clear_session_cwd, record_session_cwd

    monkeypatch.delenv("TERMINAL_CWD", raising=False)
    record_session_cwd("01616-cd", str(tmp_path))
    try:
        assert cet._resolve_prism_child_cwd("01616-cd") == str(tmp_path)
    finally:
        clear_session_cwd("01616-cd")


def test_prism_workspace_root_does_not_change_the_cwd(monkeypatch, tmp_path):
    """File tools anchor relative paths at home even with a project workspace selected."""
    from tools.prism_workspace import clear_workspace_scope, register_workspace_scope

    monkeypatch.delenv("TERMINAL_CWD", raising=False)
    register_workspace_scope("01616-workspace", tmp_path)
    try:
        assert cet._resolve_prism_child_cwd("01616-workspace") == str(Path.home())
    finally:
        clear_workspace_scope("01616-workspace")


def test_prism_schema_documents_the_home_folder(monkeypatch):
    monkeypatch.setattr(cet, "_is_prism_execution", lambda: True)

    description = cet.build_execute_code_schema(mode="project")["description"]

    assert "home folder" in description
    assert "os.getcwd() == Path.home()" in description
    assert "Downloads/report.csv" in description
    assert "filesystem root — '/' by default" not in description


def test_prism_project_cell_really_runs_in_home(monkeypatch):
    monkeypatch.setattr(cet, "_is_prism_execution", lambda: True)
    monkeypatch.delenv("TERMINAL_CWD", raising=False)

    with patch(
        "tools.code_execution_tool._load_config",
        return_value={"mode": "project", "timeout": 60, "max_tool_calls": 5},
    ), patch("model_tools.handle_function_call", return_value="{}"):
        raw = cet.execute_code(
            "import os\nprint(os.getcwd())",
            task_id="01616-prism-home",
            enabled_tools=list(cet.SANDBOX_ALLOWED_TOOLS),
            reset=True,
        )

    result = json.loads(raw)
    assert result["status"] == "success", result.get("error", "")
    assert result["output"].strip() == str(Path.home())
