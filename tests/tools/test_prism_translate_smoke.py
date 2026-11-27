"""Smoke test for the real PrismTranslate helper on this Mac.

The helper is compiled with the same swiftc flags ``build_bundle.py`` uses and
exercised end to end.  Apple's language packs are a user/system install, not a
repository artifact: when ru↔en is absent the test asserts the honest
``language_pack_missing`` contract instead of skipping the whole path; when the
packs are installed it asserts a real on-device translation.
"""

from __future__ import annotations

import json
import platform
import shutil
import subprocess
from pathlib import Path

import pytest

from tools.prism_translate_tool import translate_text_tool

SWIFTC = shutil.which("swiftc")
MACOS_MAJOR = int((platform.mac_ver()[0] or "0").split(".", 1)[0] or 0)

pytestmark = [
    pytest.mark.macos_only,
    pytest.mark.skipif(not SWIFTC, reason="swiftc is required to build PrismTranslate"),
    pytest.mark.skipif(MACOS_MAJOR < 15, reason="Apple Translation needs macOS 15 or newer"),
]

HELPER_SOURCE = (
    Path(__file__).resolve().parents[2]
    / "apps"
    / "macos"
    / "Sources"
    / "PrismTranslate"
    / "main.swift"
)


@pytest.fixture(scope="module")
def helper(tmp_path_factory) -> Path:
    build = tmp_path_factory.mktemp("prism-translate-helper")
    binary = build / "PrismTranslate"
    proc = subprocess.run(
        [
            SWIFTC, "-O", "-parse-as-library",
            "-target", "arm64-apple-macos14.0",
            "-o", str(binary), str(HELPER_SOURCE),
            "-Xlinker", "-weak_framework", "-Xlinker", "Translation",
        ],
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr[-4000:]
    assert binary.is_file() and binary.stat().st_size > 0
    return binary


def _run(binary: Path, args: list[str], *, text: str | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        [str(binary), *args],
        input=text,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
        check=False,
    )


def _payload(proc: subprocess.CompletedProcess) -> dict:
    value = json.loads(proc.stdout)
    assert isinstance(value, dict)
    return value


def test_status_reports_pair_and_download_capability(helper: Path):
    proc = _run(helper, ["status", "--source", "ru", "--target", "en"])

    assert proc.returncode == 0, proc.stderr
    payload = _payload(proc)
    assert payload["ok"] is True
    assert payload["source_language"] == "ru"
    assert payload["target_language"] == "en"
    assert payload["pair_status"] in {"installed", "supported", "unsupported"}
    assert payload["ready"] is (payload["pair_status"] == "installed")
    # A command-line session is not allowed to trigger Apple's download UI.
    assert payload["can_request_downloads"] is False


def test_translate_is_real_or_honestly_missing(helper: Path):
    status = _payload(_run(helper, ["status", "--source", "ru", "--target", "en"]))
    proc = _run(helper, ["translate", "--source", "ru", "--target", "en", "--stdin"],
                text="Привет, мир!")

    if MACOS_MAJOR < 26:
        assert proc.returncode == 3, proc.stderr
        payload = _payload(proc)
        assert payload["code"] == "unsupported_os"
    elif status["pair_status"] == "installed":
        assert proc.returncode == 0, proc.stderr
        payload = _payload(proc)
        assert payload["ok"] is True
        assert payload["target_text"].strip()
        assert payload["target_text"].strip() != "Привет, мир!"
        assert payload["source_language"] == "ru"
        assert payload["target_language"] == "en"
    else:
        assert proc.returncode == 4, proc.stderr
        payload = _payload(proc)
        assert payload["ok"] is False
        assert payload["code"] == "language_pack_missing"
        assert "Языки перевода" in payload["error"] or "Translation Languages" in payload["error"]


def test_python_tool_uses_the_real_helper(helper: Path, monkeypatch):
    monkeypatch.setenv("PRISM_TRANSLATE_HELPER", str(helper))
    status = _payload(_run(helper, ["status", "--source", "ru", "--target", "en"]))

    payload = json.loads(translate_text_tool("Привет", source="ru", target="en"))

    if MACOS_MAJOR < 26:
        assert payload["ok"] is False
        assert payload["code"] == "unsupported_os"
    elif status["pair_status"] == "installed":
        assert payload["ok"] is True
        assert payload["translated_text"].strip()
    else:
        assert payload["ok"] is False
        assert payload["code"] == "language_pack_missing"


def test_invalid_language_is_rejected_before_translation(helper: Path):
    proc = _run(helper, ["translate", "--source", "not a language", "--target", "en", "--text", "x"])

    assert proc.returncode == 3
    payload = _payload(proc)
    assert payload["code"] == "unsupported_language"
