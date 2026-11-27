"""Regressions for the four P3 findings of the 0.1.7.19 self-test report."""

from __future__ import annotations

import json


def test_read_workspace_file_preserves_the_trailing_newline(tmp_path):
    from tools.prism_local_tools import read_workspace_file_tool
    from tools.prism_workspace import clear_workspace_scope, register_workspace_scope

    target = tmp_path / "note.txt"
    payload = "one\ntwo\nthree\n"
    target.write_text(payload, encoding="utf-8")
    register_workspace_scope("trailing-newline", tmp_path)
    try:
        result = json.loads(read_workspace_file_tool(path=str(target), task_id="trailing-newline"))
    finally:
        clear_workspace_scope("trailing-newline")

    assert result["content"] == payload
    assert len(result["content"].encode("utf-8")) == len(payload.encode("utf-8"))


def test_web_parse_names_a_page_by_its_h1_when_there_is_no_title():
    from tools.prism_web_tools import _HTMLDocument

    document = _HTMLDocument("https://example.test/")
    document.feed("<html><body><h1>Herman Melville - Moby-Dick</h1><p>text</p></body></html>")
    document.close()

    assert document.title == "Herman Melville - Moby-Dick"


def test_web_monitor_names_a_page_by_its_h1_when_there_is_no_title():
    from tools.prism_web_monitor import html_to_text

    title, _body = html_to_text("<html><body><h1>Herman Melville - Moby-Dick</h1><p>text</p></body></html>")

    assert title == "Herman Melville - Moby-Dick"


def test_title_tag_still_wins_over_the_h1():
    from tools.prism_web_tools import _HTMLDocument

    document = _HTMLDocument("https://example.test/")
    document.feed("<html><head><title>Real Title</title></head><body><h1>Heading</h1></body></html>")
    document.close()

    assert document.title == "Real Title"
