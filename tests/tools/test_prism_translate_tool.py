"""Prism translate_text: helper discovery, argv/stdin contract and errors.

The Swift helper is replaced by a Python stand-in, so every branch (success,
missing language pack, engine failure, malformed JSON, timeout marker) is
exercised without Apple Translation.  The real binary is covered by
``test_prism_translate_smoke.py``.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import tools.prism_translate_tool as translate
from tools.prism_translate_tool import translate_text_tool

pytestmark = pytest.mark.macos_only


def _payload(raw: str) -> dict:
    value = json.loads(raw)
    assert isinstance(value, dict)
    return value


FAKE_HELPER = r'''#!{python}
import json
import os
import sys
import time
from pathlib import Path

args = sys.argv[1:]


def value(name):
    if name in args:
        index = args.index(name)
        if index + 1 < len(args):
            return args[index + 1]
    return None


text = sys.stdin.read() if "--stdin" in args else (value("--text") or "")
record = os.environ.get("FAKE_TRANSLATE_RECORD")
if record:
    path = Path(record)
    calls = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    calls.append({{"argv": args, "text": text}})
    path.write_text(json.dumps(calls, ensure_ascii=False), encoding="utf-8")

mode = os.environ.get("FAKE_TRANSLATE_MODE", "ok")
if mode == "sleep":
    time.sleep(10)
    sys.exit(0)
if mode == "error":
    print(json.dumps({{
        "ok": False,
        "code": os.environ.get("FAKE_TRANSLATE_CODE", "translation_failed"),
        "error": os.environ.get("FAKE_TRANSLATE_ERROR", "boom"),
    }}, ensure_ascii=False))
    sys.exit(int(os.environ.get("FAKE_TRANSLATE_EXIT", "5")))
if mode == "garbage":
    print("warning: not json")
    sys.exit(0)
if mode == "empty":
    sys.exit(0)
if mode == "false-payload":
    print(json.dumps({{"ok": False, "code": "language_pack_missing", "error": "no pack"}}))
    sys.exit(0)

print(json.dumps({{
    "ok": True,
    "command": "translate",
    "source_language": value("--source"),
    "target_language": value("--target"),
    "target_text": os.environ.get("FAKE_TRANSLATE_PREFIX", "EN[") + text.strip() + "]",
}}, ensure_ascii=False))
'''


@pytest.fixture
def helper(tmp_path):
    script = tmp_path / "fake-translate-helper"
    script.write_text(FAKE_HELPER.format(python="/usr/bin/env python3"), encoding="utf-8")
    script.chmod(0o755)
    return script


@pytest.fixture(autouse=True)
def _clear_override(monkeypatch):
    for name in (
        "PRISM_TRANSLATE_HELPER",
        "FAKE_TRANSLATE_MODE",
        "FAKE_TRANSLATE_CODE",
        "FAKE_TRANSLATE_ERROR",
        "FAKE_TRANSLATE_EXIT",
        "FAKE_TRANSLATE_RECORD",
        "FAKE_TRANSLATE_PREFIX",
    ):
        monkeypatch.delenv(name, raising=False)


class TestHelperDiscovery:
    def test_env_override_wins(self, helper, monkeypatch):
        monkeypatch.setenv("PRISM_TRANSLATE_HELPER", str(helper))
        assert translate.translate_helper_path() == str(helper)

    def test_env_override_to_missing_file_is_a_named_error(self, tmp_path, monkeypatch):
        monkeypatch.setenv("PRISM_TRANSLATE_HELPER", str(tmp_path / "gone"))
        with pytest.raises(translate.TranslateToolError) as caught:
            translate.translate_helper_path()
        assert caught.value.code == "helper_missing"
        assert "PRISM_TRANSLATE_HELPER" in caught.value.detail

    def test_bundle_layout_is_found_from_the_runtime_executable(self, tmp_path, monkeypatch):
        resources = tmp_path / "Prism Agent.app" / "Contents" / "Resources"
        helper = resources / "PrismTranslate"
        helper.parent.mkdir(parents=True)
        helper.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        helper.chmod(0o755)
        python = resources / "PrismRuntime" / "Python" / "bin" / "python3.11"
        python.parent.mkdir(parents=True)
        python.write_text("", encoding="utf-8")

        monkeypatch.setattr(translate, "sys_executable", lambda: str(python))
        monkeypatch.setattr(translate, "sys_prefix", lambda: str(resources / "PrismRuntime" / "Python"))

        assert translate.translate_helper_path() == str(helper)


class TestTranslateText:
    def test_success_passes_argv_and_stdin(self, helper, monkeypatch, tmp_path):
        monkeypatch.setenv("PRISM_TRANSLATE_HELPER", str(helper))
        record = tmp_path / "calls.json"
        monkeypatch.setenv("FAKE_TRANSLATE_RECORD", str(record))

        payload = _payload(translate_text_tool("Привет, мир!", source="ru", target="en"))

        assert payload["ok"] is True
        assert payload["translated_text"] == "EN[Привет, мир!]"
        assert payload["source_language"] == "ru"
        assert payload["target_language"] == "en"
        assert payload["chunks"] == 1
        assert payload["verification"]["on_device"] is True
        calls = json.loads(record.read_text(encoding="utf-8"))
        assert len(calls) == 1
        assert calls[0]["argv"] == [
            "translate", "--source", "ru", "--target", "en", "--stdin",
        ]
        assert calls[0]["text"] == "Привет, мир!"

    def test_english_source_defaults_to_russian_target(self, helper, monkeypatch):
        monkeypatch.setenv("PRISM_TRANSLATE_HELPER", str(helper))

        payload = _payload(translate_text_tool("Hello", source="en"))

        assert payload["ok"] is True
        assert payload["source_language"] == "en"
        assert payload["target_language"] == "ru"
        assert payload["translated_text"] == "EN[Hello]"

    def test_language_pack_missing_is_reported_verbatim(self, helper, monkeypatch):
        monkeypatch.setenv("PRISM_TRANSLATE_HELPER", str(helper))
        monkeypatch.setenv("FAKE_TRANSLATE_MODE", "error")
        monkeypatch.setenv("FAKE_TRANSLATE_CODE", "language_pack_missing")
        monkeypatch.setenv("FAKE_TRANSLATE_EXIT", "4")
        monkeypatch.setenv("FAKE_TRANSLATE_ERROR", "pack absent")

        payload = _payload(translate_text_tool("Hello", source="en", target="ru"))

        assert payload["ok"] is False
        assert payload["code"] == "language_pack_missing"
        assert "Языки перевода" in payload["error"]
        assert "en→ru" in payload["error"]
        assert "pack absent" in payload["detail"]

    def test_translation_failed_is_reported(self, helper, monkeypatch):
        monkeypatch.setenv("PRISM_TRANSLATE_HELPER", str(helper))
        monkeypatch.setenv("FAKE_TRANSLATE_MODE", "error")
        monkeypatch.setenv("FAKE_TRANSLATE_CODE", "translation_failed")
        monkeypatch.setenv("FAKE_TRANSLATE_EXIT", "5")
        monkeypatch.setenv("FAKE_TRANSLATE_ERROR", "engine broke")

        payload = _payload(translate_text_tool("Hello"))

        assert payload["ok"] is False
        assert payload["code"] == "translation_failed"
        assert "engine broke" in payload["error"]

    def test_ok_false_payload_is_also_an_error(self, helper, monkeypatch):
        monkeypatch.setenv("PRISM_TRANSLATE_HELPER", str(helper))
        monkeypatch.setenv("FAKE_TRANSLATE_MODE", "false-payload")

        payload = _payload(translate_text_tool("Hello"))

        assert payload["ok"] is False
        assert payload["code"] == "language_pack_missing"

    def test_malformed_helper_output_is_helper_failed(self, helper, monkeypatch):
        monkeypatch.setenv("PRISM_TRANSLATE_HELPER", str(helper))
        monkeypatch.setenv("FAKE_TRANSLATE_MODE", "garbage")

        payload = _payload(translate_text_tool("Hello"))

        assert payload["ok"] is False
        assert payload["code"] == "helper_failed"

    def test_missing_helper_is_named(self, monkeypatch, tmp_path):
        monkeypatch.setenv("PRISM_TRANSLATE_HELPER", str(tmp_path / "missing"))

        payload = _payload(translate_text_tool("Hello"))

        assert payload["ok"] is False
        assert payload["code"] == "helper_missing"

    def test_empty_text_never_calls_helper(self, helper, monkeypatch, tmp_path):
        monkeypatch.setenv("PRISM_TRANSLATE_HELPER", str(helper))
        record = tmp_path / "calls.json"
        monkeypatch.setenv("FAKE_TRANSLATE_RECORD", str(record))

        payload = _payload(translate_text_tool("   \n\t "))

        assert payload["ok"] is False
        assert payload["code"] == "empty_text"
        assert not record.exists()

    def test_same_language_is_rejected(self):
        payload = _payload(translate_text_tool("Hello", source="ru-RU", target="ru"))
        assert payload["ok"] is False
        assert payload["code"] == "same_language"

    def test_invalid_language_is_rejected(self):
        payload = _payload(translate_text_tool("Hello", source="ru; rm -rf /", target="en"))
        assert payload["ok"] is False
        assert payload["code"] == "invalid_language"

    def test_text_over_limit_is_rejected(self):
        payload = _payload(translate_text_tool("x" * (translate.MAX_TEXT_CHARS + 1)))
        assert payload["ok"] is False
        assert payload["code"] == "text_too_long"

    def test_single_long_paragraph_is_split_at_word_boundaries(self, helper, monkeypatch, tmp_path):
        monkeypatch.setenv("PRISM_TRANSLATE_HELPER", str(helper))
        record = tmp_path / "calls.json"
        monkeypatch.setenv("FAKE_TRANSLATE_RECORD", str(record))
        source = ("word " * 2000).strip()

        payload = _payload(translate_text_tool(source, source="en", target="ru"))

        assert payload["ok"] is True
        calls = json.loads(record.read_text(encoding="utf-8"))
        assert len(calls) == payload["chunks"] > 1
        assert all(len(call["text"]) <= translate.CHUNK_CHARS for call in calls)
        assert all(not call["text"].endswith("wor") for call in calls)

    def test_long_text_is_chunked_in_order(self, helper, monkeypatch, tmp_path):
        monkeypatch.setenv("PRISM_TRANSLATE_HELPER", str(helper))
        record = tmp_path / "calls.json"
        monkeypatch.setenv("FAKE_TRANSLATE_RECORD", str(record))

        lines = [f"line-{index:04d}-" + ("a" * 90) for index in range(120)]
        source = "\n".join(lines)
        assert len(source) > translate.CHUNK_CHARS

        payload = _payload(translate_text_tool(source, source="en", target="ru"))

        assert payload["ok"] is True
        assert payload["chunks"] > 1
        calls = json.loads(record.read_text(encoding="utf-8"))
        assert len(calls) == payload["chunks"]
        rebuilt = [line for line in payload["translated_text"].split("\n") if line]
        assert len(rebuilt) == len(lines)
        assert rebuilt[0].startswith("EN[line-0000-")
        assert rebuilt[-1].startswith("line-0119-")
        assert rebuilt[-1].endswith("]")
        assert all(len(call["text"]) <= translate.CHUNK_CHARS for call in calls)
