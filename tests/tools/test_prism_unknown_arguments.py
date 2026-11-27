"""0.1.7.10 — a misspelled tool argument must be visible, not silently defaulted.

Field report: ``web_paginate(url=..., snipet_chars=900)`` returned a normal
success whose snippets used the 400-character default.  The handler read
``args.get("snippet_chars")``, found nothing and the typo vanished.

Contract pinned here:

* a read tool still runs, and its JSON result carries ``ignored_arguments``
  (the unknown keys) plus a ``warning`` naming the nearest declared parameter
  (``difflib``), so the model can correct itself;
* a critical write tool refuses with ``ok=false`` / ``code="unknown_argument"``
  and its handler never runs — a write must not guess what was meant;
* a free-form schema (``{"type": "object"}``, common for MCP tools) is never
  second-guessed.
"""

from __future__ import annotations

import json

import pytest

import model_tools
from tools import prism_web_common as common
from tools import prism_web_paginate as paginate
from tools.prism_web_common import Fetched
from tools.registry import registry

PAGE_TEXT = "x" * 900


@pytest.fixture(autouse=True)
def _offline_transport(monkeypatch):
    """web_paginate runs on a fake local transport; no test reaches the network."""
    monkeypatch.setattr(common, "ensure_safe_url", lambda url: None)

    def fake_fetch(url: str, **kwargs) -> Fetched:
        body = f"<html><head><title>List</title></head><body><p>{PAGE_TEXT}</p></body></html>"
        return Fetched(
            status=200,
            headers={"content-type": "text/html; charset=utf-8"},
            body=body.encode("utf-8"),
            final_url=url,
        )

    monkeypatch.setattr(paginate, "fetch", fake_fetch)


def call(name: str, arguments: dict) -> dict:
    result = json.loads(model_tools.handle_function_call(name, arguments))
    assert isinstance(result, dict)
    return result


class TestReadToolTypo:
    def test_web_paginate_typo_is_surfaced_and_the_default_is_used(self):
        result = call(
            "web_paginate",
            {"url": "https://site.test/list", "snipet_chars": 900},
        )

        assert result["ok"] is True
        assert result["ignored_arguments"] == ["snipet_chars"]
        assert "snipet_chars" in result["warning"]
        assert "snippet_chars" in result["warning"], "the nearest declared parameter is named"
        # The typo fell back to the default, which is exactly what must be visible.
        assert len(result["pages"][0]["text_snippet"]) == paginate.DEFAULT_SNIPPET_CHARS

    def test_a_correct_call_is_not_annotated(self):
        result = call(
            "web_paginate",
            {"url": "https://site.test/list", "snippet_chars": 500},
        )

        assert result["ok"] is True
        assert "ignored_arguments" not in result
        assert "warning" not in result
        assert len(result["pages"][0]["text_snippet"]) == 500

    def test_an_unrelated_key_warns_without_inventing_a_match(self):
        result = call("web_paginate", {"url": "https://site.test/list", "banana": 1})

        assert result["ignored_arguments"] == ["banana"]
        assert "banana" in result["warning"]
        assert "возможно" not in result["warning"]
        assert "snippet_chars" in result["warning"], "the schema is still listed"


class TestCriticalWriteRefusal:
    def test_write_workspace_file_typo_is_refused_before_the_handler(self, tmp_path):
        target = tmp_path / "out.txt"

        result = call(
            "write_workspace_file",
            {"path": str(target), "contnet": "hello"},
        )

        assert result["ok"] is False
        assert result["code"] == "unknown_argument"
        assert result["unknown_arguments"] == ["contnet"]
        assert "content" in result["error"], "the suggestion names the intended parameter"
        assert result["suggestions"] == {"contnet": "content"}
        assert not target.exists(), "the handler must not run with a defaulted content"

    def test_a_write_file_typo_is_refused_too(self):
        result = call("write_file", {"path": "/tmp/prism-never.txt", "contnet": "x"})

        assert result["ok"] is False
        assert result["code"] == "unknown_argument"
        assert result["unknown_arguments"] == ["contnet"]

    def test_the_hidden_write_file_argument_is_not_a_typo(self, tmp_path):
        """``cross_profile`` is accepted without being advertised in the schema."""
        target = tmp_path / "ok.txt"
        result = call(
            "write_file",
            {"path": str(target), "content": "x", "cross_profile": True},
        )

        assert "unknown_argument" not in str(result.get("code", ""))
        assert target.read_text() == "x"


class TestSchemaEdges:
    def test_a_free_form_schema_is_never_flagged(self, monkeypatch):
        registry.register(
            name="prism_test_freeform",
            toolset="test-arg-guard",
            schema={
                "name": "prism_test_freeform",
                "description": "free-form test tool",
                "parameters": {"type": "object"},
            },
            handler=lambda args, **_: json.dumps({"echo": args}),
        )
        try:
            result = call("prism_test_freeform", {"anything": 1, "goes": True})
        finally:
            registry.deregister("prism_test_freeform")

        assert result["echo"] == {"anything": 1, "goes": True}
        assert "ignored_arguments" not in result

    def test_a_plain_text_result_gets_an_appended_warning(self):
        registry.register(
            name="prism_test_text_result",
            toolset="test-arg-guard",
            schema={
                "name": "prism_test_text_result",
                "description": "text test tool",
                "parameters": {
                    "type": "object",
                    "properties": {"value": {"type": "string"}},
                    "required": ["value"],
                },
            },
            handler=lambda args, **_: "done",
        )
        try:
            result = model_tools.handle_function_call(
                "prism_test_text_result", {"value": "a", "valuee": "b"}
            )
        finally:
            registry.deregister("prism_test_text_result")

        assert result.startswith("done")
        assert "valuee" in result
        assert "«value»" in result
