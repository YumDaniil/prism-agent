"""0.1.5.11: the terminal must survive the desktop capability filter.

The desktop tool picker predates the five-mode terminal grant: only Automation
renders a "Run commands" row, so the other four clients send an explicit
capability list without ``terminal_execute``.  The gateway used to honour that
list verbatim and the mode lost both ``prism_terminal`` and the
``execute_code`` that rides in its toolset.

These tests do not mock the toolset resolver, the registry, or the model-facing
catalog builder.  They drive the real ``prism.execute`` gateway, take the
capability list the backend actually receives, and build the catalog with the
same ``get_tool_definitions`` call ``AIAgent`` uses.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from prism_cli.main import register_prism_gateway_handlers
from prism_core.adapters import hermes_compat
from prism_core.contracts import Capability
from tui_gateway import server

register_prism_gateway_handlers(server)

# Exact `PrismToolCapabilityOption.options(for:)` lists from the macOS client:
# the explicit capability array `prism.execute` receives from a new chat.
DESKTOP_CAPABILITIES = {
    "universal": [
        "file_read", "file_write", "file_delete", "web_search", "web_extract",
        "memory_read", "memory_write", "session_state_read", "delegate",
    ],
    "coder": [
        "file_read", "file_write", "file_delete", "memory_read",
        "session_state_read", "delegate",
    ],
    "research": [
        "file_read", "file_write", "file_delete", "web_search", "web_extract",
        "browser", "memory_read", "memory_write", "session_state_read",
    ],
    "automation": [
        "file_read", "file_write", "file_delete", "terminal_execute",
        "memory_read", "memory_write", "session_state_read", "mcp_external",
        "network_write", "publish", "schedule",
    ],
    "documents": [
        "file_read", "file_write", "file_delete", "document_read", "document_write",
    ],
}


class RecordingBackend:
    """The provider boundary, recording what Core would actually send."""

    def __init__(self) -> None:
        self.requests = []

    def execute(self, request, *, on_delta=None, on_agent=None, is_cancelled=None):
        self.requests.append(request)
        return hermes_compat.HermesExecutionResponse(answer="offline answer")

    def stream(self, request):  # pragma: no cover - prism.execute never streams
        raise AssertionError("prism.execute must not run a second provider request")


def _execute(monkeypatch, backend, *, mode: str, capabilities: list[str], session_id: str, workspace_root):
    monkeypatch.setattr(
        hermes_compat,
        "create_hermes_execution_backend",
        lambda runtime: backend if runtime == "live" else None,
    )
    response = server._methods["prism.execute"](
        f"rpc-terminal-{mode}",
        {
            "mode_id": mode,
            "input": "run pwd and date",
            "session_id": session_id,
            "capabilities": capabilities,
            "workspace": {"workspace_root": str(workspace_root)},
        },
    )
    assert "result" in response, response
    assert response["result"]["status"] == "success"
    assert len(backend.requests) == 1
    return backend.requests[0]


@pytest.mark.parametrize("mode", tuple(DESKTOP_CAPABILITIES))
def test_desktop_capability_list_cannot_remove_the_mode_terminal(monkeypatch, tmp_path, mode):
    backend = RecordingBackend()
    sent = _execute(
        monkeypatch,
        backend,
        mode=mode,
        capabilities=DESKTOP_CAPABILITIES[mode],
        session_id=f"stored-terminal-{mode}",
        workspace_root=tmp_path,
    )

    # The adapter, not the client, guarantees the mode contract grant.
    assert Capability.TERMINAL_EXECUTE.value in sent.requested_capabilities


@pytest.mark.parametrize("mode", tuple(DESKTOP_CAPABILITIES))
def test_real_tool_catalog_exposes_prism_terminal_and_execute_code(monkeypatch, tmp_path, mode):
    """Build the catalog exactly as AIAgent does, from the real gateway request."""
    backend = RecordingBackend()
    sent = _execute(
        monkeypatch,
        backend,
        mode=mode,
        capabilities=DESKTOP_CAPABILITIES[mode],
        session_id=f"stored-catalog-{mode}",
        workspace_root=tmp_path,
    )

    capabilities = frozenset(Capability(item) for item in sent.requested_capabilities)
    enabled_toolsets = hermes_compat._capabilities_to_toolsets(capabilities, True, True)
    assert "prism_terminal" in enabled_toolsets

    # No mocked resolver, no mocked catalog: the same call AIAgent._load_tools
    # makes with this turn's toolsets.
    import model_tools

    definitions = model_tools.get_tool_definitions(
        enabled_toolsets=enabled_toolsets, disabled_toolsets=None, quiet_mode=True
    )
    names = {definition["function"]["name"] for definition in definitions}
    assert {"prism_terminal", "execute_code"} <= names
    # The desktop's stale list still controls the optional integrations.
    if "web_search" not in DESKTOP_CAPABILITIES[mode]:
        assert "web_search" not in names


def test_mode_terminal_grant_is_independent_of_the_requested_list():
    from prism_modes.registry import PRODUCTION_MODE_REGISTRY

    for mode in DESKTOP_CAPABILITIES:
        definition = PRODUCTION_MODE_REGISTRY.get(mode)
        granted = hermes_compat._with_mode_guarantees(definition, frozenset())
        assert Capability.TERMINAL_EXECUTE in granted


def test_model_tool_catalog_log_names_the_terminal(caplog):
    request = SimpleNamespace(mode_id="universal", session_id="stored-log")
    with caplog.at_level("INFO", logger="prism.tools"):
        hermes_compat._log_model_tool_catalog(
            request,
            ["prism_system", "prism_terminal"],
            frozenset({Capability.TERMINAL_EXECUTE}),
            has_approval=True,
            has_workspace_root=True,
            tool_names=["current_datetime", "execute_code", "prism_terminal"],
        )

    message = next(record.message for record in caplog.records if "Prism model tools" in record.message)
    assert "mode=universal" in message
    assert "count=3" in message
    assert "prism_terminal" in message
    assert "execute_code" in message


def test_model_tool_catalog_log_flags_a_withheld_terminal(caplog):
    request = SimpleNamespace(mode_id="universal", session_id="stored-log")
    with caplog.at_level("WARNING", logger="prism.tools"):
        hermes_compat._log_model_tool_catalog(
            request,
            ["prism_system"],
            frozenset({Capability.TERMINAL_EXECUTE}),
            has_approval=False,
            has_workspace_root=True,
            tool_names=["current_datetime"],
        )

    warning = next(record for record in caplog.records if "withheld" in record.message)
    assert warning.levelname == "WARNING"
    assert "has_approval=False" in warning.message
