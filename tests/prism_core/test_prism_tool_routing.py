"""Focused regression tests for Prism capability-to-toolset routing."""

from types import SimpleNamespace

from prism_core.contracts import Capability


def _run_backend(monkeypatch, request):
    import hermes_cli.config as config_module
    import hermes_cli.oneshot as oneshot_module
    import hermes_cli.runtime_provider as runtime_provider_module
    import run_agent
    from prism_core.adapters.hermes_compat import HermesRuntimeExecutionBackend

    observed = {}

    class FakeAgent:
        def __init__(self, **kwargs):
            observed["init"] = kwargs

        def run_conversation(self, prompt, *, stream_callback=None, task_id=None):
            return {"final_response": "routing verified"}

        def close(self):
            pass

    monkeypatch.setattr(config_module, "load_config", lambda: {})
    monkeypatch.setattr(
        oneshot_module,
        "_resolve_model_and_provider",
        lambda *_: SimpleNamespace(provider="openai-codex", model="gpt-6-luna"),
    )
    monkeypatch.setattr(runtime_provider_module, "resolve_runtime_provider", lambda **_: {})
    monkeypatch.setattr(run_agent, "AIAgent", FakeAgent)

    result = HermesRuntimeExecutionBackend().execute(request)
    assert result.answer == "routing verified"
    enabled = observed["init"]["enabled_toolsets"]
    from model_tools import get_tool_definitions
    definitions = get_tool_definitions(
        enabled_toolsets=enabled, quiet_mode=True, skip_tool_search_assembly=True
    )
    tool_names = {definition["function"]["name"] for definition in definitions}
    return enabled, tool_names


def test_research_request_exposes_only_its_requested_safe_toolsets(monkeypatch, tmp_path):
    from prism_core.adapters.hermes_compat import HermesExecutionRequest

    request = HermesExecutionRequest(
        user_input="Find sources",
        session_id="stored-session",
        workspace_context={"workspace_root": str(tmp_path)},
        mode_id="research",
        mode_version="1.0.0",
        system_prompt_fragment="research test",
        requested_capabilities=frozenset({"file_read", "web_search", "web_extract"}),
    )

    enabled, tool_names = _run_backend(monkeypatch, request)

    assert enabled == ["prism_system", "prism_file_read", "prism_web_extract", "prism_web_search"]
    assert {"current_datetime", "list_disks", "list_directory", "web_search", "web_extract"} <= tool_names
    # Prism's own search_files is a read-only file tool; the generic Hermes
    # read_file/write_file/patch/terminal surfaces stay out of Prism.
    assert "search_files" in tool_names
    assert not {"read_file", "write_file", "patch", "delete_file", "terminal", "process_manage", "browser_exec"} & tool_names


def test_scoped_local_directory_tool_is_listed_and_callable(tmp_path):
    import json
    from model_tools import get_tool_definitions, handle_function_call
    from tools.prism_workspace import clear_workspace_scope, register_workspace_scope

    (tmp_path / "inside.txt").write_text("inside", encoding="utf-8")
    enabled_toolsets = ["prism_system", "prism_file_read"]
    names = {
        definition["function"]["name"]
        for definition in get_tool_definitions(enabled_toolsets=enabled_toolsets, quiet_mode=True)
    }
    # Prism's file tools are a direct surface: no discovery round-trip, and no
    # bridge is needed when nothing in the session is deferred.
    assert "list_directory" in names
    assert "tool_search" not in names

    task_id = "prism-local-tool-chat-dispatch"
    register_workspace_scope(task_id, tmp_path)
    try:
        result = json.loads(handle_function_call(
            function_name="list_directory",
            function_args={"path": str(tmp_path)},
            task_id=task_id,
            enabled_toolsets=enabled_toolsets,
        ))
    finally:
        clear_workspace_scope(task_id)

    assert any(entry["name"] == "inside.txt" for entry in result["entries"])


def test_scoped_workspace_file_read_is_listed_and_callable(tmp_path):
    import json
    from model_tools import get_tool_definitions, handle_function_call
    from tools.prism_workspace import clear_workspace_scope, register_workspace_scope

    (tmp_path / "example.py").write_text("answer = 42\n", encoding="utf-8")
    enabled_toolsets = ["prism_system", "prism_file_read"]
    names = {
        definition["function"]["name"]
        for definition in get_tool_definitions(enabled_toolsets=enabled_toolsets, quiet_mode=True)
    }
    assert "read_workspace_file" in names

    task_id = "prism-local-read-chat-dispatch"
    register_workspace_scope(task_id, tmp_path)
    try:
        result = json.loads(handle_function_call(
            function_name="read_workspace_file",
            function_args={"path": str(tmp_path / "example.py")},
            task_id=task_id,
            enabled_toolsets=enabled_toolsets,
        ))
    finally:
        clear_workspace_scope(task_id)

    assert result["content"] == "answer = 42"
    assert "numbered_content" not in result
    assert "write_workspace_file" not in names
    assert "search_files" in names
    assert not {"read_file", "write_file", "patch"} & names


def test_file_tools_stay_disabled_without_an_explicit_workspace_root(monkeypatch):
    from prism_core.adapters.hermes_compat import HermesExecutionRequest

    request = HermesExecutionRequest(
        user_input="Search the web",
        session_id="stored-session",
        workspace_context={},
        mode_id="research",
        mode_version="1.0.0",
        system_prompt_fragment="research test",
        requested_capabilities=frozenset({"file_read", "web_search", "web_extract"}),
    )

    enabled, tool_names = _run_backend(monkeypatch, request)

    assert enabled == ["prism_system", "prism_web_extract", "prism_web_search"]
    assert {"current_datetime", "list_disks", "web_search", "web_extract"} <= tool_names
    assert not {"list_directory", "read_file", "search_files", "write_file", "patch", "delete_file"} & tool_names


def test_write_and_terminal_toolsets_require_a_live_approval_route(monkeypatch, tmp_path):
    from prism_core.adapters.hermes_compat import HermesExecutionRequest
    from tools import approval, prism_terminal_tool

    session_id = "stored-session-with-live-approval"
    approval.register_gateway_notify(session_id, lambda _data: None)
    monkeypatch.setattr(prism_terminal_tool, "sandbox_available", lambda: True)
    request = HermesExecutionRequest(
        user_input="Update the project",
        session_id=session_id,
        workspace_context={
            "workspace_root": str(tmp_path),
            "gateway_runtime_session_id": "runtime-session",
        },
        mode_id="coder",
        mode_version="1.0.0",
        system_prompt_fragment="coder test",
        requested_capabilities=frozenset({"file_write", "file_delete", "terminal_execute"}),
    )

    try:
        enabled, tool_names = _run_backend(monkeypatch, request)
    finally:
        approval.unregister_gateway_notify(session_id)

    assert enabled == ["prism_system", "prism_file_delete", "prism_file_write", "prism_terminal", "prism_media"]
    assert {"delete_file", "prism_terminal"} <= tool_names
    assert not {"write_file", "patch"} & tool_names
    assert "terminal" not in tool_names
    assert "process_manage" not in tool_names


def test_write_and_terminal_tools_stay_disabled_without_a_live_approval_route(monkeypatch, tmp_path):
    from prism_core.adapters.hermes_compat import HermesExecutionRequest

    request = HermesExecutionRequest(
        user_input="Update the project",
        session_id="stored-session-without-approval",
        workspace_context={
            "workspace_root": str(tmp_path),
            "gateway_runtime_session_id": "runtime-session-without-approval",
        },
        mode_id="coder",
        mode_version="1.0.0",
        system_prompt_fragment="coder test",
        requested_capabilities=frozenset({"file_write", "file_delete", "terminal_execute"}),
    )

    enabled, tool_names = _run_backend(monkeypatch, request)

    assert enabled == ["prism_system"]
    assert not {"write_file", "patch", "delete_file", "prism_terminal", "terminal", "process_manage"} & tool_names


def test_terminal_requires_a_workspace_before_sandbox_probe_or_exposure(monkeypatch):
    from prism_core.adapters.hermes_compat import HermesExecutionRequest
    from tools import approval, prism_terminal_tool

    session_id = "stored-terminal-without-workspace"
    approval.register_gateway_notify(session_id, lambda _data: None)
    probe_calls = []
    monkeypatch.setattr(prism_terminal_tool, "sandbox_available", lambda: probe_calls.append(True) or True)
    request = HermesExecutionRequest(
        user_input="Run a command",
        session_id=session_id,
        workspace_context={"gateway_runtime_session_id": "runtime-terminal-without-workspace"},
        mode_id="coder",
        mode_version="1.0.0",
        system_prompt_fragment="coder test",
        requested_capabilities=frozenset({"terminal_execute"}),
    )

    try:
        enabled, tool_names = _run_backend(monkeypatch, request)
    finally:
        approval.unregister_gateway_notify(session_id)

    assert enabled == ["prism_system"]
    assert probe_calls == []
    assert not {"prism_terminal", "terminal", "process_manage"} & tool_names


def test_terminal_toolset_stays_available_when_os_sandbox_probe_fails(monkeypatch, tmp_path):
    from prism_core.adapters.hermes_compat import HermesExecutionRequest
    from tools import approval, prism_terminal_tool

    session_id = "stored-session-with-approval-but-no-sandbox"
    approval.register_gateway_notify(session_id, lambda _data: None)
    monkeypatch.setattr(prism_terminal_tool, "sandbox_available", lambda: False)
    request = HermesExecutionRequest(
        user_input="Create a file and run a command",
        session_id=session_id,
        workspace_context={
            "workspace_root": str(tmp_path),
            "gateway_runtime_session_id": "runtime-session-with-approval-but-no-sandbox",
        },
        mode_id="coder",
        mode_version="1.0.0",
        system_prompt_fragment="coder test",
        requested_capabilities=frozenset({"file_write", "terminal_execute"}),
    )

    try:
        enabled, tool_names = _run_backend(monkeypatch, request)
    finally:
        approval.unregister_gateway_notify(session_id)

    # The probe gates execution, not presence: hiding the toolset made the system
    # prompt promise a terminal the session did not have.
    assert enabled == ["prism_system", "prism_file_write", "prism_terminal", "prism_media"]
    assert {"prism_terminal", "execute_code"} <= tool_names
    assert not {"write_file", "patch", "terminal", "process_manage"} & tool_names


def test_empty_capability_selection_does_not_enable_optional_integrations():
    from prism_core.adapters.hermes_compat import HermesCompatibilityAdapter
    from prism_modes.registry import PRODUCTION_MODE_REGISTRY

    definition = PRODUCTION_MODE_REGISTRY.get("research")
    request = PRODUCTION_MODE_REGISTRY.resolve_request(
        "research", "Find sources", {}, "stored-session", requested_capabilities=frozenset()
    )

    execution = HermesCompatibilityAdapter._execution_request(request, definition)

    assert definition.allowed_capabilities
    # An empty list must not open optional integrations; the mode's own terminal
    # grant is the one exception, because every production mode promises it.
    assert execution.requested_capabilities == frozenset({Capability.TERMINAL_EXECUTE})


def test_backend_clears_prism_session_context_after_execution(monkeypatch):
    from gateway.session_context import get_session_env
    from prism_core.adapters.hermes_compat import HermesExecutionRequest

    request = HermesExecutionRequest(
        user_input="No tools needed",
        session_id="stored-session-context-cleanup",
        workspace_context={"gateway_runtime_session_id": "runtime-session-context-cleanup"},
        mode_id="universal",
        mode_version="1.0.0",
        system_prompt_fragment="context cleanup test",
        requested_capabilities=frozenset(),
    )

    _run_backend(monkeypatch, request)

    assert get_session_env("HERMES_SESSION_PLATFORM", "") == ""
    assert get_session_env("HERMES_SESSION_KEY", "") == ""
    assert get_session_env("HERMES_UI_SESSION_ID", "") == ""


def test_backend_binds_workspace_and_round_trips_file_approval_to_prism_ui(monkeypatch, tmp_path):
    import hermes_cli.config as config_module
    import hermes_cli.oneshot as oneshot_module
    import hermes_cli.runtime_provider as runtime_provider_module
    import run_agent
    import tui_gateway.server as gateway_server
    from gateway.session_context import get_session_env
    from prism_core.adapters.hermes_compat import HermesExecutionRequest, HermesRuntimeExecutionBackend
    from tools import approval
    from tools.approval_context import get_current_session_key
    from tools.prism_local_tools import delete_file_tool
    from tools.prism_workspace import workspace_scope_root

    root = tmp_path / "workspace"
    root.mkdir()
    approved_file = root / "approved.txt"
    approved_file.write_text("fixture content", encoding="utf-8")
    seen = {}

    def emit(runtime_id, data):
        seen["runtime_id"] = runtime_id
        seen["approval"] = dict(data)

    def grant_once(session_key, notify, data, *, surface):
        notify(data)
        return {"resolved": True, "choice": "once"}

    monkeypatch.setattr(gateway_server, "_emit_approval_request", emit)
    monkeypatch.setattr(approval, "_await_gateway_decision", grant_once)
    monkeypatch.setattr(config_module, "load_config", lambda: {})
    monkeypatch.setattr(
        oneshot_module,
        "_resolve_model_and_provider",
        lambda *_: SimpleNamespace(provider="openai-codex", model="gpt-6-luna"),
    )
    monkeypatch.setattr(runtime_provider_module, "resolve_runtime_provider", lambda **_: {})

    class FakeAgent:
        def __init__(self, **kwargs):
            seen["enabled"] = kwargs["enabled_toolsets"]

        def run_conversation(self, prompt, *, stream_callback=None, task_id=None):
            assert task_id is not None
            seen["platform"] = get_session_env("HERMES_SESSION_PLATFORM", "")
            seen["runtime_id_in_context"] = get_session_env("HERMES_UI_SESSION_ID", "")
            seen["approval_key"] = get_current_session_key(default="")
            seen["scope"] = workspace_scope_root(task_id)
            seen["delete_result"] = delete_file_tool(str(approved_file), task_id=task_id)
            return {"final_response": "approval round trip verified"}

        def close(self):
            pass

    monkeypatch.setattr(run_agent, "AIAgent", FakeAgent)
    request = HermesExecutionRequest(
        user_input="Create approved.txt",
        session_id="stored-session",
        workspace_context={
            "workspace_root": str(root),
            "gateway_runtime_session_id": "runtime-session",
        },
        mode_id="coder",
        mode_version="1.0.0",
        system_prompt_fragment="coder test",
        requested_capabilities=frozenset({"file_write"}),
    )

    approval.register_gateway_notify(
        "stored-session",
        lambda data: gateway_server._emit_approval_request("runtime-session", data),
    )
    try:
        result = HermesRuntimeExecutionBackend().execute(request)
    finally:
        approval.unregister_gateway_notify("stored-session")

    assert result.answer == "approval round trip verified"
    assert seen["platform"] == "prism"
    assert seen["runtime_id_in_context"] == "runtime-session"
    assert seen["approval_key"] == "stored-session"
    assert seen["scope"] == root.resolve()
    assert seen["runtime_id"] == "runtime-session"
    assert seen["approval"]["tool_name"] == "delete_file"
    assert seen["approval"]["allow_session"] is False
    assert seen["approval"]["allow_permanent"] is False
    assert f"Цель: {approved_file.resolve()}" in seen["approval"]["command"]
    assert '"deleted": true' in seen["delete_result"]
    assert not approved_file.exists()
    assert "stored-session" not in approval._gateway_notify_cbs


def test_file_write_capability_does_not_expose_delete_tool(monkeypatch, tmp_path):
    from prism_core.adapters.hermes_compat import HermesExecutionRequest
    from tools import approval

    session_id = "stored-session-write-only"
    approval.register_gateway_notify(session_id, lambda _data: None)
    request = HermesExecutionRequest(
        user_input="Create a file",
        session_id=session_id,
        workspace_context={
            "workspace_root": str(tmp_path),
            "gateway_runtime_session_id": "runtime-session-write-only",
        },
        mode_id="coder",
        mode_version="1.0.0",
        system_prompt_fragment="coder test",
        requested_capabilities=frozenset({"file_write"}),
    )

    try:
        enabled, tool_names = _run_backend(monkeypatch, request)
    finally:
        approval.unregister_gateway_notify(session_id)

    assert enabled == ["prism_system", "prism_file_write", "prism_media"]
    assert "write_workspace_file" in tool_names
    assert not {"write_file", "patch", "delete_file"} & tool_names


def test_file_delete_capability_does_not_expose_write_or_patch(monkeypatch, tmp_path):
    from prism_core.adapters.hermes_compat import HermesExecutionRequest
    from tools import approval

    session_id = "stored-session-delete-only"
    approval.register_gateway_notify(session_id, lambda _data: None)
    request = HermesExecutionRequest(
        user_input="Delete one file",
        session_id=session_id,
        workspace_context={
            "workspace_root": str(tmp_path),
            "gateway_runtime_session_id": "runtime-session-delete-only",
        },
        mode_id="coder",
        mode_version="1.0.0",
        system_prompt_fragment="coder test",
        requested_capabilities=frozenset({"file_delete"}),
    )

    try:
        enabled, tool_names = _run_backend(monkeypatch, request)
    finally:
        approval.unregister_gateway_notify(session_id)

    assert enabled == ["prism_system", "prism_file_delete"]
    assert "delete_file" in tool_names
    assert not {"write_file", "write_workspace_file", "patch"} & tool_names


def test_research_browser_capability_is_available_only_with_approval_policy():
    from prism_core.contracts import AccessDecision, Capability
    from prism_modes.registry import PRODUCTION_MODE_REGISTRY

    definition = PRODUCTION_MODE_REGISTRY.get("research")
    request = PRODUCTION_MODE_REGISTRY.resolve_request(
        "research",
        "Read a dynamic page",
        {},
        "browser-consent-test",
        requested_capabilities=frozenset({Capability.BROWSER}),
    )

    assert request.requested_capabilities == frozenset({Capability.BROWSER})
    assert definition.approval_policy.decisions[Capability.BROWSER] is AccessDecision.APPROVAL_REQUIRED


def test_browser_capability_exposes_only_read_only_browser_actions():
    from prism_core.adapters.hermes_compat import _capabilities_to_toolsets
    from prism_core.contracts import Capability
    from tools import prism_browser_tools  # noqa: F401
    from toolsets import resolve_toolset

    enabled = _capabilities_to_toolsets(frozenset({Capability.BROWSER}), True, False)
    browser_tools = set(resolve_toolset("prism_browser_read"))

    assert enabled == ["prism_system", "prism_browser_read"]
    assert browser_tools == {
        "prism_browser_navigate", "prism_browser_snapshot", "prism_browser_scroll"
    }


def test_memory_and_session_search_capabilities_route_to_read_scoped_tools():
    from prism_core.adapters.hermes_compat import _capabilities_to_toolsets
    from prism_core.contracts import Capability
    from tools import prism_memory_read_tool  # noqa: F401
    from toolsets import resolve_toolset

    enabled = _capabilities_to_toolsets(
        frozenset({Capability.MEMORY_READ, Capability.SESSION_STATE_READ}), False, False
    )

    assert enabled == ["prism_system", "prism_memory_read", "session_search"]
    assert resolve_toolset("prism_memory_read") == ["prism_memory_read"]


def test_memory_write_requires_a_live_approval_route_and_session_write_is_not_faked():
    from prism_core.adapters.hermes_compat import _capabilities_to_toolsets
    from prism_core.contracts import Capability

    assert _capabilities_to_toolsets(frozenset({Capability.MEMORY_WRITE}), False, False) == ["prism_system"]
    assert _capabilities_to_toolsets(frozenset({Capability.MEMORY_WRITE}), True, False) == ["prism_system", "prism_memory_write"]
    assert _capabilities_to_toolsets(frozenset({Capability.SESSION_STATE_WRITE}), True, False) == ["prism_system"]


def test_external_and_schedule_capabilities_fail_closed_without_live_approval():
    from prism_core.adapters.hermes_compat import _capabilities_to_toolsets
    from prism_core.contracts import Capability

    for capability in (Capability.MCP_EXTERNAL, Capability.NETWORK_WRITE, Capability.PUBLISH, Capability.SCHEDULE):
        assert _capabilities_to_toolsets(frozenset({capability}), False, False) == ["prism_system"]


def test_external_capabilities_expose_only_configured_mcp_and_connector_toolsets(monkeypatch):
    from prism_core.adapters.hermes_compat import _capabilities_to_toolsets
    from prism_core.contracts import Capability
    from tools.registry import registry

    registry.register(
        name="prism_test_mcp_read",
        toolset="mcp-prism-test",
        schema={"name": "prism_test_mcp_read", "parameters": {"type": "object", "properties": {}}},
        handler=lambda _args, **_kwargs: "ok",
    )
    try:
        enabled = _capabilities_to_toolsets(frozenset({Capability.MCP_EXTERNAL}), True, False)
        assert enabled == ["prism_system", "connections", "mcp-prism-test"]
    finally:
        registry.deregister("prism_test_mcp_read")


def test_schedule_capability_routes_only_through_prism_approval_adapter():
    from prism_core.adapters.hermes_compat import _capabilities_to_toolsets
    from prism_core.contracts import Capability

    assert _capabilities_to_toolsets(frozenset({Capability.SCHEDULE}), True, False) == ["prism_system", "prism_schedule"]


def test_web_search_capability_does_not_expose_page_extraction():
    from prism_core.adapters.hermes_compat import _capabilities_to_toolsets
    from prism_core.contracts import Capability
    from toolsets import resolve_toolset

    enabled = _capabilities_to_toolsets(frozenset({Capability.WEB_SEARCH}), False, False)
    search_tools = set(resolve_toolset("prism_web_search", include_registry=False))

    assert enabled == ["prism_system", "prism_web_search"]
    assert search_tools == {"web_search"}


def test_retired_terminal_readonly_capability_no_longer_resolves():
    """Removed from the vocabulary: a stale client gets one clear validation error."""
    import pytest

    from prism_core.adapters.hermes_compat import _CAPABILITY_TO_TOOLSET
    from prism_core.contracts import Capability, ValidationError
    from prism_modes.registry import PRODUCTION_MODE_REGISTRY

    assert "terminal_readonly" not in {capability.value for capability in Capability}
    assert all(getattr(capability, "value", None) != "terminal_readonly" for capability in _CAPABILITY_TO_TOOLSET)

    with pytest.raises(ValidationError, match="unsupported capability: 'terminal_readonly'"):
        PRODUCTION_MODE_REGISTRY.resolve_request(
            "universal",
            "hello",
            {},
            "session-1",
            requested_capabilities=frozenset({"terminal_readonly"}),  # type: ignore[arg-type]
        )


def test_document_capabilities_route_to_only_validated_document_tools():
    from prism_core.adapters.hermes_compat import _capabilities_to_toolsets
    from prism_core.contracts import Capability
    from toolsets import resolve_toolset

    enabled = _capabilities_to_toolsets(
        frozenset({Capability.DOCUMENT_READ, Capability.DOCUMENT_WRITE}), True, True
    )

    assert enabled == ["prism_system", "prism_documents_read", "prism_documents_write"]
    assert set(resolve_toolset("prism_documents_read")) == {
        "document_inspect", "pdf_read", "pdf_ocr", "docx_read", "docx_review", "pptx_read", "xlsx_read",
        "data_query", "sqlite_query", "archive_read", "file_diff",
    }
    assert set(resolve_toolset("prism_documents_write")) == {
        "document_create", "document_convert", "pdf_write", "pdf_forms", "docx_write",
        "pptx_write", "pptx_edit", "xlsx_write", "data_convert", "archive_write",
    }


def test_document_capabilities_require_workspace_and_approval_for_writes():
    from prism_core.adapters.hermes_compat import _capabilities_to_toolsets
    from prism_core.contracts import Capability

    document_read = frozenset({Capability.DOCUMENT_READ})
    document_write = frozenset({Capability.DOCUMENT_WRITE})

    assert _capabilities_to_toolsets(document_read, True, False) == ["prism_system"]
    assert _capabilities_to_toolsets(document_read, True, True) == ["prism_system", "prism_documents_read"]
    assert _capabilities_to_toolsets(document_write, False, True) == ["prism_system"]
    assert _capabilities_to_toolsets(document_write, True, True) == ["prism_system", "prism_documents_write"]


def test_document_tools_register_and_dispatch_fails_closed_without_workspace():
    import json

    from model_tools import get_tool_definitions, handle_function_call

    definitions = {
        toolset: sorted(
            item["function"]["name"]
            for item in get_tool_definitions(
                enabled_toolsets=[toolset],
                quiet_mode=True,
                skip_tool_search_assembly=True,
            )
        )
        for toolset in ("prism_documents_read", "prism_documents_write")
    }
    assert definitions == {
        "prism_documents_read": [
            "archive_read", "data_query", "document_inspect", "docx_read", "docx_review",
            "file_diff", "pdf_ocr", "pdf_read", "pptx_read", "sqlite_query", "xlsx_read",
        ],
        "prism_documents_write": [
            "archive_write", "data_convert", "document_convert", "document_create",
            "docx_write", "pdf_forms", "pdf_write", "pptx_edit", "pptx_write", "xlsx_write",
        ],
    }

    result = json.loads(
        handle_function_call(
            "document_inspect",
            {"path": "never-read.md"},
            task_id="no-workspace-doc-test",
            enabled_toolsets=["prism_documents_read"],
        )
    )
    assert result["success"] is False
    assert "workspace folder" in result["error"]


def test_universal_chat_searches_then_extracts_evidence_for_its_reply(monkeypatch):
    import json

    import agent.web_search_registry as web_registry
    import hermes_cli.config as config_module
    import hermes_cli.oneshot as oneshot_module
    import hermes_cli.runtime_provider as runtime_provider_module
    import run_agent
    import tools.web_tools as web_tools
    from model_tools import get_tool_definitions, handle_function_call
    from prism_core.adapters.hermes_compat import (
        HermesCompatibilityAdapter,
        HermesRuntimeExecutionBackend,
    )
    from prism_modes.registry import PRODUCTION_MODE_REGISTRY

    evidence_url = "https://fixture.example/prism-web-access"
    evidence_text = "Fixture evidence: Universal completed its web extraction tool call."
    search_results = {
        "success": True,
        "data": {
            "web": [{
                "title": "Prism fixture source",
                "url": evidence_url,
                "description": "A deterministic source used by the offline test.",
                "position": 1,
            }]
        },
    }
    provider_calls = []

    class FixtureWebProvider:
        name = "prism-e2e-fixture"

        def is_available(self):
            return True

        def supports_search(self):
            return True

        def supports_extract(self):
            return True

    provider = FixtureWebProvider()

    def fixture_search(_provider, query, limit):
        provider_calls.append(("search", query, limit))
        return search_results

    async def fixture_extract(_provider, urls, _format):
        provider_calls.append(("extract", list(urls)))
        return [{"url": urls[0], "title": "Prism fixture source", "content": evidence_text, "error": None}]

    async def fixture_url_safety(_url):
        return True, "ok"

    monkeypatch.setattr(config_module, "load_config", lambda: {})
    monkeypatch.setattr(
        oneshot_module,
        "_resolve_model_and_provider",
        lambda *_: SimpleNamespace(provider="openai-codex", model="gpt-6-luna"),
    )
    monkeypatch.setattr(runtime_provider_module, "resolve_runtime_provider", lambda **_: {})
    monkeypatch.setattr(web_tools, "_ensure_web_plugins_loaded", lambda: None)
    monkeypatch.setattr(web_tools, "_get_search_backend", lambda: provider.name)
    monkeypatch.setattr(web_tools, "_get_extract_backend", lambda: provider.name)
    monkeypatch.setattr(web_tools, "_memoized_search", fixture_search)
    monkeypatch.setattr(web_tools, "_extract_safe_urls", fixture_extract)
    monkeypatch.setattr(web_tools, "async_url_safety_verdict", fixture_url_safety)
    monkeypatch.setattr(web_tools, "_finish_debug", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(web_registry, "get_provider", lambda _name: provider)
    monkeypatch.setattr(web_registry, "get_active_search_provider", lambda: provider)
    monkeypatch.setattr(web_registry, "get_active_extract_provider", lambda: provider)

    class ChatAgent:
        def __init__(self, **kwargs):
            self.enabled_toolsets = kwargs["enabled_toolsets"]

        def run_conversation(self, _prompt, *, stream_callback=None, task_id=None):
            assert task_id == "stored-web-e2e-session"
            names = {
                item["function"]["name"]
                for item in get_tool_definitions(
                    enabled_toolsets=self.enabled_toolsets,
                    quiet_mode=True,
                    skip_tool_search_assembly=True,
                )
            }
            assert {"web_search", "web_extract"} <= names
            search_reply = json.loads(handle_function_call(
                function_name="web_search",
                function_args={"query": "Prism web access fixture"},
                task_id=task_id,
                enabled_toolsets=self.enabled_toolsets,
            ))
            source = search_reply["data"]["web"][0]
            extract_reply = json.loads(handle_function_call(
                function_name="web_extract",
                function_args={"urls": [source["url"]]},
                task_id=task_id,
                enabled_toolsets=self.enabled_toolsets,
            ))
            extracted = extract_reply["results"][0]
            return {
                "final_response": f"{extracted['content']} Source: {source['title']} ({source['url']})"
            }

        def close(self):
            pass

    monkeypatch.setattr(run_agent, "AIAgent", ChatAgent)
    definition = PRODUCTION_MODE_REGISTRY.get("universal")
    mode_request = PRODUCTION_MODE_REGISTRY.resolve_request(
        "universal",
        "Find and summarize a web source.",
        {},
        "stored-web-e2e-session",
        requested_capabilities=frozenset({"web_search", "web_extract"}),
    )
    execution_request = HermesCompatibilityAdapter._execution_request(mode_request, definition)

    response = HermesRuntimeExecutionBackend().execute(execution_request)

    assert response.answer is not None
    assert evidence_text in response.answer
    assert "Prism fixture source" in response.answer
    assert evidence_url in response.answer
    assert provider_calls == [
        ("search", "Prism web access fixture", 5),
        ("extract", [evidence_url]),
    ]

