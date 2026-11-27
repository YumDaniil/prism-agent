"""Stale private-beta model-route migration (openai-codex/gpt-6-luna → commandcode)."""

from prism_cli.config_migration import (
    TARGET_API_MODE,
    TARGET_MODEL,
    TARGET_PROVIDER,
    migrate_legacy_model_route,
)


def _write(tmp_path, text):
    path = tmp_path / "config.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def test_rewrites_exact_retired_route_and_preserves_other_keys(tmp_path):
    path = _write(
        tmp_path,
        "# user comment\n"
        "model:\n"
        "  provider: openai-codex  # old default\n"
        "  default: gpt-6-luna\n"
        "  api_mode: codex_responses\n"
        "terminal:\n"
        "  backend: local\n"
        "  cwd: .\n",
    )
    assert migrate_legacy_model_route(path, environ={"PRISM_PRIVATE_BETA_BUILD": "1"}) is True
    text = path.read_text(encoding="utf-8")
    assert f"provider: {TARGET_PROVIDER}" in text
    assert f"default: {TARGET_MODEL}" in text
    assert f"api_mode: {TARGET_API_MODE}" in text
    assert "openai-codex" not in text
    assert "gpt-6-luna" not in text
    assert "# user comment" in text
    assert "terminal:\n  backend: local\n  cwd: ." in text


def test_leaves_a_user_selected_route_alone(tmp_path):
    text = (
        "model:\n"
        "  provider: openai-codex\n"
        "  default: gpt-5.5\n"
        "  api_mode: codex_responses\n"
    )
    path = _write(tmp_path, text)
    assert migrate_legacy_model_route(path, environ={"PRISM_PRIVATE_BETA_BUILD": "1"}) is False
    assert path.read_text(encoding="utf-8") == text


def test_noop_outside_private_beta(tmp_path):
    text = (
        "model:\n"
        "  provider: openai-codex\n"
        "  default: gpt-6-luna\n"
        "  api_mode: codex_responses\n"
    )
    path = _write(tmp_path, text)
    assert migrate_legacy_model_route(path, environ={}) is False
    assert path.read_text(encoding="utf-8") == text


def test_inserts_missing_api_mode(tmp_path):
    path = _write(
        tmp_path,
        "model:\n"
        "  provider: openai-codex\n"
        "  default: gpt-6-luna\n"
        "terminal:\n"
        "  backend: local\n",
    )
    assert migrate_legacy_model_route(path, environ={"PRISM_PRIVATE_BETA_BUILD": "1"}) is True
    lines = path.read_text(encoding="utf-8").splitlines()
    assert lines[1:4] == [
        f"  provider: {TARGET_PROVIDER}",
        f"  default: {TARGET_MODEL}",
        f"  api_mode: {TARGET_API_MODE}",
    ]
    assert lines[4] == "terminal:"


def test_missing_file_is_a_noop(tmp_path):
    assert migrate_legacy_model_route(
        tmp_path / "missing.yaml", environ={"PRISM_PRIVATE_BETA_BUILD": "1"}
    ) is False
