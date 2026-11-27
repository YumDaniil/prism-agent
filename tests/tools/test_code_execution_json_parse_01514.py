"""0.1.5.14 — json_parse contract for execute_code.

The helper is embedded in the generated ``hermes_tools.py`` sandbox module, so
these tests execute that generated source (not a copy) and exercise the exact
artifact a sandboxed script imports.
"""

from __future__ import annotations

import json

import pytest

from tools.code_execution_tool import (
    SANDBOX_ALLOWED_TOOLS,
    build_execute_code_schema,
    generate_hermes_tools_module,
)


def _load_generated_module() -> dict:
    source = generate_hermes_tools_module(sorted(SANDBOX_ALLOWED_TOOLS))
    namespace = {"__name__": "hermes_tools_under_test"}
    exec(compile(source, "<hermes_tools>", "exec"), namespace)
    return namespace


_MODULE = _load_generated_module()
json_parse = _MODULE["json_parse"]
JsonParseError = _MODULE["JsonParseError"]


def test_generated_module_exposes_the_error_type():
    assert issubclass(JsonParseError, ValueError)


def test_file_transport_generated_module_has_the_same_parser():
    source = generate_hermes_tools_module(sorted(SANDBOX_ALLOWED_TOOLS), transport="file")
    namespace = {"__name__": "hermes_tools_file_under_test"}
    exec(compile(source, "<hermes_tools_file>", "exec"), namespace)
    assert namespace["json_parse"]("{'a': [1, True,],}") == {"a": [1, True]}
    assert issubclass(namespace["JsonParseError"], ValueError)


def test_valid_json_is_unchanged():
    assert json_parse('{"a": 1, "b": [true, false, null]}') == {
        "a": 1,
        "b": [True, False, None],
    }


def test_trailing_comma_in_object():
    assert json_parse('{"a": 1,}') == {"a": 1}


def test_trailing_commas_in_nested_structures():
    assert json_parse('{"a": [1, 2,], "b": {"c": 3,},}') == {
        "a": [1, 2],
        "b": {"c": 3},
    }


def test_single_quoted_object():
    assert json_parse("{'a': 1, 'b': 'two'}") == {"a": 1, "b": "two"}


def test_python_literals_true_false_none():
    assert json_parse("{'ok': True, 'no': False, 'nothing': None}") == {
        "ok": True,
        "no": False,
        "nothing": None,
    }


def test_lowercase_json_literals_inside_single_quotes():
    assert json_parse("{'ok': true, 'no': false, 'nothing': null}") == {
        "ok": True,
        "no": False,
        "nothing": None,
    }


def test_deeply_nested_python_literals():
    text = "{'a': [1, {'b': [True, {'c': None,}],},], 'd': {'e': False}}"
    assert json_parse(text) == {
        "a": [1, {"b": [True, {"c": None}]}],
        "d": {"e": False},
    }


def test_prose_around_json_object():
    text = 'Here is the result:\n{"a": [1, 2], "b": {"c": true}}\nDone.'
    assert json_parse(text) == {"a": [1, 2], "b": {"c": True}}


def test_prose_around_single_quoted_object():
    assert json_parse("Result: {'a': 1,} -- end") == {"a": 1}


def test_first_json_value_wins():
    assert json_parse('first {"a": 1} second {"b": 2}') == {"a": 1}


def test_braces_inside_strings_do_not_break_scanning():
    assert json_parse('{"a": "} not the end", "b": [1, 2]}') == {
        "a": "} not the end",
        "b": [1, 2],
    }


def test_escaped_quote_and_apostrophe():
    assert json_parse('{"a": "he said \\"hi\\"", "b": "it\'s fine"}') == {
        "a": 'he said "hi"',
        "b": "it's fine",
    }


def test_raw_control_characters_inside_double_quoted_string():
    assert json_parse('{"a": "line1\nline2"}') == {"a": "line1\nline2"}


def test_utf8_bom_is_stripped():
    assert json_parse('\ufeff{"a": 1}') == {"a": 1}
    assert json_parse('  \n\ufeff{"a": 1}') == {"a": 1}


def test_bytes_are_decoded_as_utf8():
    assert json_parse(b'{"a": 1}') == {"a": 1}


def test_python_tuple_becomes_json_array():
    assert json_parse("(1, 2, {'a': True})") == [1, 2, {"a": True}]


def test_error_reports_position_and_fragment():
    with pytest.raises(JsonParseError) as excinfo:
        json_parse('{"a": 1, "b" 2}')
    exc = excinfo.value
    assert "json_parse:" in str(exc)
    assert "cannot parse JSON" in str(exc)
    assert isinstance(exc.position, int) and exc.position > 0
    assert '"b"' in exc.fragment
    assert "near:" in str(exc)


def test_error_on_text_without_json():
    with pytest.raises(JsonParseError) as excinfo:
        json_parse("not json at all")
    exc = excinfo.value
    assert "no JSON object or array found" in str(exc)
    assert exc.fragment == "not json at all"
    assert exc.position == 0


def test_error_on_empty_text():
    with pytest.raises(JsonParseError, match="empty text"):
        json_parse("   \n\t ")


def test_pathological_unbalanced_input_is_bounded():
    """A huge run of unmatched openers must not trigger quadratic rescanning."""
    import time

    started = time.monotonic()
    with pytest.raises(JsonParseError):
        json_parse("[" * 50_000)
    assert time.monotonic() - started < 2.0


def test_error_on_non_string_input():
    with pytest.raises(JsonParseError, match="expected a string or bytes, got NoneType"):
        json_parse(None)


def test_error_on_non_string_object_key_is_clear():
    with pytest.raises(JsonParseError, match="object keys must be strings"):
        json_parse("{1: 'a'}")


def test_tool_description_documents_the_real_contract():
    description = build_execute_code_schema()["description"]
    assert "json_parse(text)" in description
    assert "trailing commas" in description
    assert "single quotes" in description
    assert "True/False/None" in description
    assert "JsonParseError" in description
    assert "tolerant json.loads" not in description
