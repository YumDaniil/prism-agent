"""Workspace and approval boundaries for Prism's Documents tools."""

import json

import pytest


def _register(root, task_id):
    from tools.prism_workspace import register_workspace_scope

    register_workspace_scope(task_id, root)


def _clear(task_id):
    from tools.prism_workspace import clear_workspace_scope

    clear_workspace_scope(task_id)


def _prism_session(monkeypatch):
    from gateway import session_context

    monkeypatch.setattr(
        session_context,
        "get_session_env",
        lambda name, default="": "prism" if name == "HERMES_SESSION_PLATFORM" else default,
    )


def test_document_inspect_is_workspace_scoped_and_redacts_credentials(tmp_path):
    from tools.prism_documents_tool import document_inspect_tool

    task_id = "prism-doc-inspect"
    secret = "sk-1234567890abcdefghijklmnop"
    opaque_secret = "opaque-generated-secret-value"
    (tmp_path / "input.md").write_text(
        chr(10).join(("# Notes", secret, f"OPENAI_API_KEY={opaque_secret}", "")), encoding="utf-8"
    )
    _register(tmp_path, task_id)
    try:
        result = json.loads(document_inspect_tool("input.md", task_id=task_id))
        outside = json.loads(document_inspect_tool("../outside.md", task_id=task_id))
    finally:
        _clear(task_id)

    assert result["success"] is True
    assert "# Notes" in result["content"]
    assert secret not in result["content"]
    assert opaque_secret not in result["content"]
    assert outside["success"] is False


def test_document_create_does_not_write_when_prism_approval_is_denied(monkeypatch, tmp_path):
    import tools.prism_documents_tool as document_tools

    _prism_session(monkeypatch)
    monkeypatch.setattr(
        document_tools,
        "request_prism_file_mutation_approval",
        lambda *_args, **_kwargs: "BLOCKED: approval denied",
    )
    task_id = "prism-doc-deny"
    _register(tmp_path, task_id)
    try:
        result = json.loads(document_tools.document_create_tool(
            "out.md", "# Draft", task_id=task_id
        ))
    finally:
        _clear(task_id)

    assert result["success"] is False
    assert result["status"] == "blocked"
    assert not (tmp_path / "out.md").exists()


def test_document_create_requests_approval_then_verifies_output(monkeypatch, tmp_path):
    import tools.prism_documents_tool as document_tools

    _prism_session(monkeypatch)
    approvals = []

    def approve(tool_name, paths, *, task_id, preview=""):
        approvals.append((tool_name, list(paths), task_id, preview))
        return None

    monkeypatch.setattr(document_tools, "request_prism_file_mutation_approval", approve)
    task_id = "prism-doc-create"
    _register(tmp_path, task_id)
    try:
        result = json.loads(document_tools.document_create_tool(
            "out.md", "# Approved output", task_id=task_id
        ))
    finally:
        _clear(task_id)

    assert approvals == [("write_file", ["out.md"], task_id, "# Approved output")]
    assert result["success"] is True
    assert result["verification_status"] == "verified"
    assert (tmp_path / "out.md").read_text(encoding="utf-8") == "# Approved output"
    assert json.loads(result["receipt"])["verification"] == "verified"


def test_document_convert_approves_exact_preview_and_detects_changed_source(monkeypatch, tmp_path):
    import tools.prism_documents_tool as document_tools

    _prism_session(monkeypatch)
    source = tmp_path / "source.txt"
    source.write_text("before", encoding="utf-8")
    approvals = []

    def approve(tool_name, paths, *, task_id, preview=""):
        approvals.append((tool_name, list(paths), task_id, preview))
        source.write_text("changed while approval was pending", encoding="utf-8")
        return None

    monkeypatch.setattr(document_tools, "request_prism_file_mutation_approval", approve)
    task_id = "prism-doc-convert"
    _register(tmp_path, task_id)
    try:
        result = json.loads(document_tools.document_convert_tool(
            "source.txt", "target.json", task_id=task_id
        ))
    finally:
        _clear(task_id)

    assert len(approvals) == 1
    assert approvals[0][:3] == ("write_file", ["target.json"], task_id)
    preview_content = approvals[0][3].split("\n\n", 1)[1]
    assert json.loads(preview_content) == {"text": "before"}
    assert result["success"] is False
    assert result["error"] == "input_changed_since_preview"
    assert not (tmp_path / "target.json").exists()


def test_document_approval_preview_redacts_opaque_credentials(monkeypatch, tmp_path):
    from gateway import session_context
    from tools import approval
    from tools import approval_context
    from tools.prism_local_tools import request_prism_file_mutation_approval

    task_id = "prism-doc-preview-redaction"
    session_values = {
        "HERMES_SESSION_PLATFORM": "prism",
        "HERMES_UI_SESSION_ID": "runtime-doc-preview",
    }
    monkeypatch.setattr(
        session_context,
        "get_session_env",
        lambda name, default="": session_values.get(name, default),
    )
    monkeypatch.setattr(approval_context, "get_current_session_key", lambda default="": "runtime-doc-preview")
    monkeypatch.setattr(approval, "_gateway_notify_cb", lambda _session: lambda *_args, **_kwargs: None)
    captured = {}

    def resolve_once(_session, _notify, approval_data, *, surface):
        captured.update(approval_data)
        assert surface == "gateway"
        return {"resolved": True, "choice": "once"}

    monkeypatch.setattr(approval, "_await_gateway_decision", resolve_once)
    _register(tmp_path, task_id)
    try:
        result = request_prism_file_mutation_approval(
            "write_file",
            ["out.md"],
            task_id=task_id,
            preview="OPENAI_API_KEY=opaque-generated-secret-value",
        )
    finally:
        _clear(task_id)

    assert result is None
    assert "opaque-generated-secret-value" not in captured["command"]
